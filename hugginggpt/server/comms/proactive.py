"""Jarvis speaks first: the morning briefing, calendar reminders, important e-mails and PC alerts.

Everything goes through the modes' notify(), so the mode decides where it lands (iPhone, PC,
a summary later). Calls go through Calls.ring(), which asks the mode whether calling is OK.
No LLM is used here, so none of it spends the Claude Pro limit.
"""
import datetime as dt
import hashlib
import shutil
import subprocess
import threading
import time
import unicodedata

import requests

WEATHER = {0: "jasno", 1: "skoro jasno", 2: "polojasno", 3: "zataženo", 45: "mlha", 48: "mlha s námrazou",
           51: "slabé mrholení", 53: "mrholení", 55: "silné mrholení", 56: "mrznoucí mrholení", 57: "mrznoucí mrholení",
           61: "slabý déšť", 63: "déšť", 65: "silný déšť", 66: "mrznoucí déšť", 67: "mrznoucí déšť",
           71: "slabé sněžení", 73: "sněžení", 75: "silné sněžení", 77: "sněhová zrna", 80: "přeháňky",
           81: "přeháňky", 82: "silné přeháňky", 85: "sněhové přeháňky", 86: "sněhové přeháňky", 95: "bouřky",
           96: "bouřky s kroupami", 99: "bouřky s kroupami"}
DAYS = ["pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle"]
MONTHS = ["ledna", "února", "března", "dubna", "května", "června", "července", "srpna", "září", "října",
          "listopadu", "prosince"]
DEFAULT_KEYWORDS = ["urgent", "urgentní", "důležité", "dulezite", "asap", "naléhavé", "ihned", "okamžitě"]


def fold(text):
    text = unicodedata.normalize("NFKD", str(text or "")).casefold()
    return "".join(c for c in text if not unicodedata.combining(c))


def hhmm(value):
    hours, _, minutes = str(value).replace(".", ":").partition(":")
    return dt.time(int(hours) % 24, int(minutes or 0))


def czech_date(day):
    return f"{DAYS[day.weekday()]} {day.day}. {MONTHS[day.month - 1]}"


def open_meteo(lat, lon, tz_name, session=requests):
    """Today's weather from Open-Meteo (free, no key)."""
    response = session.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": lat, "longitude": lon, "timezone": tz_name, "forecast_days": 1,
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}, timeout=10)
    response.raise_for_status()
    daily = response.json()["daily"]
    return {"code": daily["weather_code"][0], "max": daily["temperature_2m_max"][0], "min": daily["temperature_2m_min"][0],
            "rain": daily.get("precipitation_probability_max", [None])[0]}


def windows_pc_probe():
    """Disk space, RAM and GPU temperature of this PC."""
    import psutil
    disks = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        disks.append({"mount": part.mountpoint, "free_percent": 100 - usage.percent, "free_gb": usage.free / 2**30})
    gpu = None
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            out = subprocess.run([smi, "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=10).stdout.strip().splitlines()
            gpu = int(out[0]) if out else None
        except (OSError, ValueError, subprocess.SubprocessError):
            gpu = None
    return {"disks": disks, "ram_percent": psutil.virtual_memory().percent, "gpu_temp": gpu}


class Proactive:
    def __init__(self, settings, logger, name, tz, now, state, notify, ring=None, calendar_source=None,
                 mail_sources=None, pc_probe=None, weather=None, paused=None, mode=None, speak=None, owner=None):
        """notify(category, title, text, priority) -> where it went; ring(text, reason, urgent) -> dict;
        calendar_source(start, end) -> events; mail_sources() -> {name: source with recent()};
        speak(text): also send it as a voice message (morning briefing)."""
        self.s = dict(settings or {})
        self.logger = logger
        self.name = name
        self.owner = owner or ""
        self.tz = tz
        self.now = now
        self.state = state
        self.notify = notify
        self.ring = ring
        self.calendar_source = calendar_source
        self.mail_sources = mail_sources
        self.pc_probe = pc_probe or windows_pc_probe
        self.weather = weather
        self.paused = paused or (lambda: False)
        self.mode = mode or (lambda: None)
        self.speak = speak
        self.events, self.events_at = [], None
        self.last_run = {}
        self.thread = None

    def cfg(self, part):
        value = self.s.get(part)
        return {} if value is False else dict(value or {})

    def on(self, part):
        return self.s.get(part) is not False and self.cfg(part).get("enabled", True)

    def due(self, job, minutes, now):
        last = self.last_run.get(job)
        if last is None or (now - last).total_seconds() >= minutes * 60 - 1:
            self.last_run[job] = now
            return True
        return False

    # --- one round ---
    def tick(self):
        now = self.now()
        for job in (self.reminders, self.morning_briefing, self.calendar_reminders, self.important_emails, self.pc_alerts):
            try:
                job(now)
            except Exception as e:
                self.logger.warning(f"comms: {job.__name__}: {e}")

    def start(self, interval=30):
        if self.thread:
            return self.thread

        def loop():
            while True:
                self.tick()
                time.sleep(interval)

        self.thread = threading.Thread(target=loop, name="jarvis-proactive", daemon=True)
        self.thread.start()
        return self.thread

    # --- reminders and calls Tomáš asked for ("zavolej mi v 6:45", "připomeň mi v 17:00 ...") ---
    def add_reminder(self, at, text, kind="message"):
        items = self.state.get("proactive", "reminders") or []
        items.append({"at": at.isoformat(), "text": text, "kind": kind})
        items.sort(key=lambda r: r["at"])
        self.state.put("proactive", "reminders", items[-100:])

    def list_reminders(self):
        return self.state.get("proactive", "reminders") or []

    def clear_reminders(self):
        count = len(self.list_reminders())
        self.state.put("proactive", "reminders", [])
        return count

    def reminders(self, now):
        items = self.list_reminders()
        due = [r for r in items if dt.datetime.fromisoformat(r["at"]) <= now]
        if not due:
            return
        self.state.put("proactive", "reminders", [r for r in items if r not in due])
        for r in due:
            late = (now - dt.datetime.fromisoformat(r["at"])).total_seconds() > 6 * 3600
            text = r["text"] or "Chtěl jsi, abych se ozval."
            if late:  # the PC was off: say it late rather than never, but do not call
                self.notify("reminder", "Zmeškaná připomínka", f"{text} (mělo to být {r['at'][11:16]})", "high")
            elif r["kind"] == "call" and self.ring:
                # he asked for this call himself, so the mode does not stop it
                self.ring(text if r["text"] else f"Tady {self.name}. Volám, jak sis přál.", "Připomínka", False, True)
            else:
                self.notify("reminder", "Připomínka", text, "high")

    # --- morning briefing ---
    def briefing_time(self, day):
        cfg = self.cfg("briefing")
        if day.weekday() >= 5 and cfg.get("weekend_time") is not None:
            return None if cfg["weekend_time"] in (False, "off") else hhmm(cfg["weekend_time"])
        return hhmm(cfg.get("time", "07:00"))

    def morning_briefing(self, now):
        if not self.on("briefing"):
            return
        at = self.briefing_time(now.date())
        if at is None or now.time() < at or self.state.get("proactive", "briefing_date") == now.date().isoformat():
            return
        if now - dt.datetime.combine(now.date(), at, now.tzinfo) > dt.timedelta(hours=3):
            # the PC was off in the morning: no briefing at noon, just mark the day
            self.state.put("proactive", "briefing_date", now.date().isoformat())
            return
        self.state.put("proactive", "briefing_date", now.date().isoformat())
        self.send_briefing(now)

    def send_briefing(self, now=None, force_call=False):
        now = now or self.now()
        text = self.briefing_text(now)
        title = "Ranní přehled" if now.hour < 12 else "Přehled dne"
        cfg = self.cfg("briefing")
        if (cfg.get("as_call") or force_call) and self.ring:
            result = self.ring(text, title, False, force_call)
            if result.get("called"):
                return text
        dest = self.notify("briefing", title, text, "default")
        if self.speak and cfg.get("voice", True) and "phone" in str(dest):
            try:
                self.speak(text)
            except Exception as e:
                self.logger.warning(f"comms: briefing voice: {e}")
        return text

    def briefing_text(self, now):
        hello = "Dobré ráno" if now.hour < 10 else "Ahoj"
        who = f", {self.owner}" if self.owner else ""
        lines = [f"{hello}{who}. Dnes je {czech_date(now.date())}."]
        weather = self._weather()
        if weather:
            what = WEATHER.get(int(weather["code"]), "")
            line = f"Počasí: {what}, {round(weather['min'])} až {round(weather['max'])} °C"
            if weather.get("rain") is not None and weather["rain"] >= 30:
                line += f", déšť {int(weather['rain'])} %, vezmi si deštník"
            lines.append(line + ".")
        events = self._today_events(now)
        if events is not None:
            if events:
                parts = []
                for e in events[:8]:
                    parts.append(("celý den" if e.get("all_day") else e["start"].astimezone(self.tz).strftime("%H:%M"))
                                 + " " + e["title"])
                lines.append(f"V kalendáři ({len(events)}): " + "; ".join(parts) + ".")
            else:
                lines.append("V kalendáři dnes nic nemáš.")
        unread = self._unread_count()
        if unread:
            lines.append(f"Nepřečtené e-maily za poslední den: {unread}.")
        mode = self.mode()
        if mode and mode != "normal":
            from modes.manager import label
            lines.append(f"Režim: {label(mode)}.")
        return "\n".join(lines)

    def _weather(self):
        cfg = self.cfg("briefing")
        if cfg.get("weather") is False:
            return None
        loc = cfg.get("location") or {}
        try:
            getter = self.weather or (lambda: open_meteo(loc.get("lat", 50.08), loc.get("lon", 14.42), str(self.tz)))
            return getter()
        except Exception as e:
            self.logger.info(f"comms: weather unavailable: {e}")
            return None

    def _today_events(self, now):
        if self.calendar_source is None:
            return None
        start = dt.datetime.combine(now.date(), dt.time(0), self.tz)
        try:
            events = self.calendar_source(start, start + dt.timedelta(days=1))
        except Exception as e:
            self.logger.info(f"comms: calendar unavailable: {e}")
            return None
        return sorted(events, key=lambda e: (not e.get("all_day"), e["start"]))

    def _unread_count(self):
        if self.mail_sources is None:
            return 0
        count = 0
        for source in (self.mail_sources() or {}).values():
            try:
                count += len(source.recent(days=1, limit=25, unread_only=True))
            except Exception as e:
                self.logger.info(f"comms: mail unavailable: {e}")
        return count

    # --- calendar reminders ---
    def calendar_reminders(self, now):
        if not self.on("calendar") or self.calendar_source is None:
            return
        cfg = self.cfg("calendar")
        lead = int(cfg.get("minutes_before", 15))
        if self.events_at is None or (now - self.events_at).total_seconds() >= int(cfg.get("refresh_minutes", 5)) * 60:
            try:
                self.events = self.calendar_source(now, now + dt.timedelta(hours=12))
                self.events_at = now
            except Exception as e:
                self.logger.info(f"comms: calendar unavailable: {e}")
        done = self.state.get("proactive", "reminded") or []
        keywords = [fold(k) for k in cfg.get("call_keywords") or []]
        for event in self.events:
            if event.get("all_day"):
                continue
            start = event["start"]
            minutes = (start - now).total_seconds() / 60
            key = f"{event.get('provider', '')}:{event.get('id', event['title'])}:{start.isoformat()}"
            if not (-1 <= minutes <= lead) or key in done:
                continue
            done.append(key)
            self.state.put("proactive", "reminded", done[-300:])
            local = start.astimezone(self.tz)
            when = "teď" if minutes < 1 else f"za {int(round(minutes))} min"
            text = f"{event['title']} {when} ({local:%H:%M}"
            if event.get("end"):
                text += f"–{event['end'].astimezone(self.tz):%H:%M}"
            text += ")" + (f", {event['location']}" if event.get("location") else "")
            if self.ring and keywords and any(k in fold(event["title"]) for k in keywords):
                self.ring(f"Připomínám: {text}.", "Připomínka", False)
            else:
                self.notify("calendar", "Připomínka", text, "high")

    # --- important e-mails ---
    def important_emails(self, now):
        if not self.on("email") or self.mail_sources is None:
            return
        cfg = self.cfg("email")
        if self.paused() or not self.due("email", float(cfg.get("check_minutes", 5)), now):
            return
        seen = self.state.get("proactive", "mail_seen")
        first = seen is None
        seen = list(seen or [])
        vip = [fold(v) for v in cfg.get("vip") or []]
        urgent_from = [fold(v) for v in cfg.get("urgent_senders") or []]
        keywords = [fold(k) for k in (cfg.get("keywords") if cfg.get("keywords") is not None else DEFAULT_KEYWORDS)]
        for name, source in (self.mail_sources() or {}).items():
            try:
                messages = source.recent(days=1, limit=20, unread_only=True)
            except Exception as e:
                self.logger.info(f"comms: mail {name}: {e}")
                continue
            for m in messages:
                key = hashlib.sha1(f"{name}|{m.get('from')}|{m.get('subject')}|{m.get('date')}".encode()).hexdigest()[:16]
                if key in seen:
                    continue
                seen.append(key)
                if first:
                    continue  # the first run only learns what is already there
                sender, words = fold(m.get("from")), fold(f"{m.get('subject')} {m.get('preview')}")
                urgent = any(u in sender for u in urgent_from)
                important = urgent or any(v in sender for v in vip) or any(k in words for k in keywords)
                if not important and not cfg.get("all_unread"):
                    continue
                who = str(m.get("from") or "").split("<")[0].strip().strip('"') or m.get("from")
                text = f"Od {who}: {m.get('subject') or '(bez předmětu)'}\n{str(m.get('preview') or '')[:200]}"
                if urgent and cfg.get("call_urgent") and self.ring:
                    self.ring(f"Přišel urgentní e-mail od {who}: {m.get('subject')}.", "Urgentní e-mail", True)
                else:
                    self.notify("email", "Důležitý e-mail", text, "urgent" if urgent else "high")
        self.state.put("proactive", "mail_seen", seen[-500:])

    # --- PC alerts ---
    def pc_alerts(self, now):
        if not self.on("pc"):
            return
        cfg = self.cfg("pc")
        if not self.due("pc", float(cfg.get("check_minutes", 2)), now):
            return
        info = self.pc_probe()
        alerts = []
        min_free = float(cfg.get("disk_free_percent", 10))
        for disk in info.get("disks") or []:
            if disk["free_percent"] < min_free:
                alerts.append((f"disk:{disk['mount']}", f"Na disku {disk['mount']} zbývá jen {disk['free_gb']:.1f} GB "
                                                        f"({disk['free_percent']:.0f} %).", "default"))
        if info.get("ram_percent") is not None and info["ram_percent"] >= float(cfg.get("ram_percent", 92)):
            alerts.append(("ram", f"Paměť RAM je plná na {info['ram_percent']:.0f} %.", "default"))
        gpu = info.get("gpu_temp")
        if gpu is not None and gpu >= float(cfg.get("gpu_temp_c", 85)):
            alerts.append(("gpu", f"Grafická karta má {gpu} °C.", "high"))
        cooldown = float(cfg.get("cooldown_minutes", 120)) * 60
        last = self.state.get("proactive", "pc_alerts") or {}
        sent = False
        for key, text, priority in alerts:
            at = last.get(key)
            if at and (now - dt.datetime.fromisoformat(at)).total_seconds() < cooldown:
                continue
            last[key] = now.isoformat()
            sent = True
            self.notify("system", "Stav PC", text, priority)
        if sent:
            self.state.put("proactive", "pc_alerts", last)
