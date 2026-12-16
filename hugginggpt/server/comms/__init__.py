"""How ORION writes to and calls Tomáš's iPhone, and how Tomáš answers. See KOMUNIKACE_NAVOD.md.

- Telegram bot (free): two-way chat; text and voice messages, ORION answers in text and voice.
- ntfy (free, from the modes): pushes, including "📞 ORION volá" with a link to the call page.
- Call page (free): a hands-free voice conversation in Safari, through Tailscale.
- Phone call through Twilio (paid, off): ORION rings the real phone number and speaks.
- Proactive: the morning briefing, calendar reminders, important e-mails, PC alerts, and
  reminders or calls Tomáš asks for ("zavolej mi v 6:45").

The modes decide where each message goes and whether ORION may call (school, work, night,
games: only urgent things call).
"""
import datetime as dt
import json
import os
import re
import secrets
import tempfile

from apps.common import StateStore, timezone

from . import commands
from .calls import Calls, CallSessions, LiveSettings, TwilioCaller
from .proactive import Proactive
from .speech import Speech
from .telegram import TelegramBot, TelegramPhone

YES_WORDS = {"ano", "jo", "jasne", "jasně", "jojo", "ok", "okej", "dobre", "dobře", "udelej to", "proved", "souhlasim",
             "do toho", "zavri", "zavri to", "zavri je", "vypni", "vypni to", "yes", "sure", "do it"}
NO_WORDS = {"ne", "nee", "nech", "nech to", "nedelej to", "nechej to", "zrus", "zrus to", "nezavirej", "no", "dont"}
CODE = re.compile(r"[„\"](?:ano|yes) (\d{4,6})[“\"]")
PUBLIC_MEDIA = re.compile(r"(?<![\w/])/(images|audios|videos)/[\w.-]+\.(?:png|jpg|jpeg|gif|webp)")


class PhoneFanout:
    """The modes' "phone" destination: ntfy and/or Telegram (`comms.phone_channels`)."""

    def __init__(self, ntfy, telegram=None, use=("telegram", "ntfy")):
        self.ntfy = ntfy
        self.channels = {"ntfy": ntfy, "telegram": telegram}
        self.use = [u for u in use if self.channels.get(u) is not None]

    def __getattr__(self, item):  # topic, server, subscribe_url, save_topic of ntfy
        return getattr(self.__dict__["ntfy"], item)

    @property
    def configured(self):
        return any(self.channels[u].configured for u in self.use)

    def send(self, title, text, priority="default", tags=None, click=None, actions=None):
        errors, sent = [], 0
        for name in self.use:
            channel = self.channels[name]
            if not channel.configured:
                continue
            try:
                channel.send(title, text, priority, tags=tags, click=click, actions=actions)
                sent += 1
            except Exception as e:
                errors.append(f"{name}: {e}")
        if not sent:
            raise RuntimeError("; ".join(errors) or "no phone channel is set up")


class Comms:
    def __init__(self, settings, logger, *, modes=None, ask=None, calendar_source=None, mail_sources=None,
                 public_dir="public", now=None, telegram=None, speech=None, pc_probe=None, weather=None,
                 config_path=None, twilio_session=None):
        """ask(text, history) -> ORION' answer (the whole JARVIS pipeline). config_path: the
        config file, read again for `comms.calls.phone` when Jarvis Hub changes it."""
        self.s = dict(settings or {})
        self.logger = logger
        self.name = str(self.s.get("assistant_name") or "ORION")
        self.owner_name = str(self.s.get("owner_name") or "")
        self.tz = timezone(self.s)
        self.now = now or (lambda: dt.datetime.now(self.tz))
        self.data_dir = self.s.get("data_dir") or "data/comms"
        os.makedirs(self.data_dir, exist_ok=True)
        self.state = StateStore(f"{self.data_dir}/state.json")
        self.modes = modes
        self.ask = ask
        self.public_dir = public_dir
        self.history = []
        self.proposal = None  # the last question ORION asked on the phone ({"code", "at", ...})

        tg = self.s.get("telegram") or {}
        self.telegram = telegram if telegram is not None else (
            TelegramBot(tg, logger, f"{self.data_dir}/telegram.json") if tg.get("enabled", True) else None)
        self.speech = speech or Speech(self.s, logger, self.s.get("language", "cs"),
                                       gpu_busy=modes.blocks_gpu if modes is not None else None,
                                       out_dir=f"{self.data_dir}/audio")
        self.ntfy = modes.phone if modes is not None else None
        if modes is not None and self.telegram is not None:
            use = self.s.get("phone_channels") or ["telegram", "ntfy"]
            modes.phone = PhoneFanout(self.ntfy, TelegramPhone(self.telegram), use)

        calls_cfg = dict(self.s.get("calls") or {})
        self.sessions = CallSessions()
        twilio = TwilioCaller(LiveSettings(calls_cfg.get("phone") or {}, config_path), logger, self.state, self.now,
                              session=twilio_session)
        self.calls = Calls(calls_cfg, logger, self.name, self.now, self.state, self.notify, self.current_mode,
                           phone=self.ntfy, telegram=self.telegram, speech=self.speech, sessions=self.sessions,
                           twilio=twilio)
        self.calls.saved_public_url = lambda: self._call_file().get("public_url")
        self.proactive = Proactive(self.s.get("proactive") or {}, logger, self.name, self.tz, self.now, self.state,
                                   self.notify, ring=self.calls.ring, calendar_source=calendar_source,
                                   mail_sources=mail_sources, pc_probe=pc_probe, weather=weather,
                                   paused=modes.background_paused if modes is not None else None,
                                   mode=self.current_mode, speak=self.speak, owner=self.owner_name)

    # --- shared ---
    def current_mode(self):
        if self.modes is None:
            return "normal"
        if self.modes.current is None:
            self.modes.tick()
        return self.modes.current

    def notify(self, category, title, text, priority="default"):
        """Through the modes; without modes straight to the phone channels."""
        if self.modes is not None:
            return self.modes.notify(category, title, text, priority)
        title = title if str(title).startswith(self.name) else f"{self.name}: {title}"
        if self.telegram is not None and self.telegram.configured:
            self.telegram.send_text(f"{title}\n{text}")
            return "phone"
        self.logger.info(f"comms: no phone channel for: {title}")
        return "off"

    def speak(self, text):
        """Also send `text` as a voice message to Telegram."""
        if self.telegram is None or not self.telegram.configured:
            return False
        self.speech.cleanup()
        path = self.speech.synthesize(text, fmt="ogg") or self.speech.synthesize(text, fmt="mp3")
        if path:
            self.telegram.send_voice(path)
        return bool(path)

    def _call_file(self):
        try:
            with open(f"{self.data_dir}/call.json", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def owner_key(self):
        return self._call_file().get("key")

    def save_call_settings(self, key=None, public_url=None):
        data = self._call_file()
        if key:
            data["key"] = key
        if public_url:
            data["public_url"] = public_url.rstrip("/")
        with open(f"{self.data_dir}/call.json", "w", encoding="utf-8") as f:
            json.dump(data, f)
        return data

    def new_owner_key(self):
        return self.save_call_settings(key=secrets.token_urlsafe(32))["key"]

    def public_url(self):
        return str((self.s.get("calls") or {}).get("public_url") or self._call_file().get("public_url") or "").rstrip("/")

    def owner_call_url(self):
        base = self.public_url()
        key = self.owner_key()
        return f"{base}/call#k={key}" if base and key else None

    def status(self):
        """Everything Jarvis Hub shows in "Zprávy a volání" (no secrets)."""
        tg = self.telegram
        return {
            "assistant_name": self.name,
            "mode": self.current_mode(),
            "telegram": {"enabled": tg is not None, "token": bool(tg is not None and tg.token),
                         "paired": bool(tg is not None and tg.configured)},
            "ntfy": {"configured": bool(self.ntfy is not None and self.ntfy.configured)},
            "call_page": {"public_url": self.public_url() or None, "key": bool(self.owner_key()),
                          "port": int(((self.s.get("calls") or {}).get("page") or {}).get("port", 8020))},
            "policy": {m: self.calls.policy(m) for m in ("normal", "game", "school", "work", "night")},
            "phone": self.calls.twilio.status(),
            "reminders": len(self.proactive.list_reminders()),
            "last_call": self.state.get("calls", "last"),
        }

    def test_call(self, kind="phone"):
        """The test button: kind "phone" = one real Twilio call (paid, even while the switch is
        off, because pressing it is the owner's request); "ring" = the free call (push + Telegram)."""
        if kind == "phone":
            return self.calls.twilio.test_call(self.name)
        result = self.calls.ring(f"Tady {self.name}. Tohle je zkušební hovor.", "Zkouška", False, True)
        return {"ok": bool(result.get("called")), **{k: v for k, v in result.items() if k != "token"}}

    # --- proposals: ORION suggests a step aloud and Tomáš answers "ano" or "ne" on the phone ---
    def propose(self, title, text, priority="high", category="system"):
        """A suggestion that waits for Tomáš's yes (e.g. PC control: "close the frozen app?", with
        "ano 1234" in the text). Goes where the mode sends `category`; on the phone it comes with
        ✅/❌ buttons and as a voice message, and a bare "ano"/"ne" (typed, spoken, or in the call)
        answers it. In school/work/night it waits like other notifications unless it is urgent."""
        code = (CODE.search(str(text)) or [None, None])[1]
        cfg = self.s.get("proposals") or {}
        dest = self.modes.route("urgent" if priority == "urgent" else category) if self.modes is not None else "phone"
        tg = self.telegram if self.telegram is not None and self.telegram.configured else None
        if dest in ("later", "off") or tg is None or not code:
            return self.notify(category, title, text, priority)
        self.proposal = {"code": code, "at": self.now(), "title": title}
        sent = []
        if dest in ("pc", "both") and self.modes is not None and self.modes._send_pc(f"{self.name}: {title}", text):
            sent.append("pc")
        if dest in ("phone", "both") and self.ntfy is not None and self.ntfy.configured and cfg.get("ntfy", True):
            try:
                self.ntfy.send(f"{self.name}: {title}", text, priority)
                sent.append("ntfy")
            except Exception as e:
                self.logger.warning(f"comms: proposal push: {e}")
        # The phone with answer buttons whatever the mode says, because the answer is needed there too.
        tg.send_text(f"❓ {self.name}: {title}\n{text}", choices=[("✅ Ano", f"ano {code}"), ("❌ Ne", f"ne {code}")])
        sent.append("telegram")
        spoken = self.spoken_proposal(title, text)
        if cfg.get("voice", True):
            try:
                self.speak(spoken)
            except Exception as e:
                self.logger.warning(f"comms: proposal voice: {e}")
        if cfg.get("call") and self.calls.allowed(priority == "urgent"):
            self.calls.ring(spoken, title, priority == "urgent")
            sent.append("call")
        return "+".join(sent)

    def spoken_proposal(self, title, text):
        lines = [l for l in str(text).splitlines() if not CODE.search(l)]
        body = " ".join(l.strip(" •⚠️-") for l in lines if l.strip())
        return f"{title}. {body} Mám to udělat? Řekni ano, nebo ne."

    def answer_proposal(self, text):
        """ "ano" -> "ano 1234" for the proposal ORION asked in the last few minutes on the phone."""
        p = self.proposal
        if not p:
            return text
        minutes = float((self.s.get("proposals") or {}).get("answer_minutes", 10))
        if (self.now() - p["at"]).total_seconds() > minutes * 60:
            self.proposal = None
            return text
        words = re.sub(r"[^\w ]+", " ", commands.fold(text)).split()
        if not words or len(words) > 5:
            return text
        phrase2, first = " ".join(words[:2]), words[0]
        if phrase2 in NO_WORDS or first in NO_WORDS:
            self.proposal = None
            return f"ne {p['code']}"
        if phrase2 in YES_WORDS or first in YES_WORDS:
            self.proposal = None
            return f"ano {p['code']}"
        return text

    def call_ask(self, text, history):
        """The call page's ask: a bare "ano"/"ne" answers ORION's proposal."""
        return self.ask(self.answer_proposal(text), history)

    # --- commands from any channel ("zavolej mi", "připomeň mi v 17:00 ...", "ranní přehled") ---
    def quick(self, text):
        command = commands.parse(text, self.now())
        return self.handle(command) if command else None

    def handle(self, command):
        action = command["action"]
        if action == "briefing":
            return {"generated text": self.proactive.briefing_text(self.now())}
        if action == "list":
            items = self.proactive.list_reminders()
            if not items:
                return {"generated text": "Nemáš žádné připomínky."}
            lines = [f"• {self._when(r['at'])} {'📞 ' if r['kind'] == 'call' else ''}{r['text'] or '(hovor)'}" for r in items]
            return {"generated text": "Připomínky:\n" + "\n".join(lines)}
        if action == "clear":
            return {"generated text": f"Zrušeno připomínek: {self.proactive.clear_reminders()}."}
        if action == "schedule":
            self.proactive.add_reminder(command["at"], command.get("text") or "", command["kind"])
            what = "Zavolám ti" if command["kind"] == "call" else "Připomenu ti to"
            extra = f": {command['text']}" if command.get("text") else ""
            return {"generated text": f"{what} {self._when(command['at'].isoformat())}{extra}."}
        if action == "call_now":
            result = self.calls.ring(command.get("text") or f"Tady {self.name}. Co potřebuješ?", "Hovor", False, True)
            if result.get("called"):
                return {"generated text": "Volám ti, přijmi hovor na iPhonu.", "call_url": result.get("url")}
            url = self.owner_call_url()
            return {"generated text": "Na iPhone se mi nepodařilo zavolat."
                    + (f" Hovor otevřeš tady: {url}" if url else " Nastav hovor: python comms_setup.py call")}
        return None

    def _when(self, iso):
        when = dt.datetime.fromisoformat(iso)
        today = self.now().date()
        day = {today: "dnes", today + dt.timedelta(days=1): "zítra"}.get(when.date(), f"{when:%d.%m.}")
        return f"{day} v {when:%H:%M}"

    # --- Telegram ---
    def handle_telegram(self, message, paired=False):
        bot = self.telegram
        if paired:
            bot.send_text(f"Spárováno. Jsem {self.name} a odteď ti budu psát sem. Můžeš mi psát i posílat hlasovky.\n"
                          + self.help_text())
            return
        text = (message.get("text") or "").strip()
        voice = message.get("voice") or message.get("audio") or message.get("video_note")
        spoken_in = False
        if voice:
            bot.typing("record_voice")
            suffix = ".ogg" if message.get("voice") else ".m4a"
            fd, path = tempfile.mkstemp(suffix=suffix)
            os.close(fd)
            try:
                bot.download(voice["file_id"], path)
                text = self.speech.transcribe(path)
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass
            if not text:
                bot.send_text("Nic jsem neslyšel, zkus to znovu.")
                return
            spoken_in = True
            bot.send_text(f"🎙 {text}", silent=True)
        if not text:
            return
        if message.get("button") and self.proposal and self.proposal["code"] in text:
            self.proposal = None
        text = self.answer_proposal(text)
        answer = self.command(text)
        if answer is None:
            bot.typing()
            answer = self.chat(text)
        bot.send_text(answer["text"], button=answer.get("button"))
        for image in answer.get("images", []):
            try:
                bot.send_photo(image)
            except Exception as e:
                self.logger.warning(f"comms: photo: {e}")
        mode = str((self.s.get("telegram") or {}).get("reply_voice", "auto"))
        if answer.get("speak", True) and (mode == "always" or (mode == "auto" and spoken_in)):
            try:
                self.speak(answer["text"])
            except Exception as e:
                self.logger.warning(f"comms: voice reply: {e}")

    def command(self, text):
        """Telegram's /commands and the quick commands; None for anything else."""
        word = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
        if word in ("/start", "/pomoc", "/help"):
            return {"text": self.help_text(), "speak": False}
        if word in ("/prehled", "/briefing"):
            return {"text": self.proactive.briefing_text(self.now())}
        if word in ("/zavolej", "/call"):
            text = "zavolej mi " + text[len(text.split()[0]):].strip()
        if word in ("/rezim", "/mode"):
            if self.modes is None:
                return {"text": "Režimy jsou vypnuté.", "speak": False}
            self.modes.tick()
            return {"text": self.modes.status_text()}
        if word in ("/pripominky", "/reminders"):
            text = "připomínky"
        if word == "/hovor":
            url = self.owner_call_url()
            return {"text": "Hovor s tebou:" if url else "Hovor není nastavený (python comms_setup.py call).",
                    "button": ("📞 Otevřít hovor", url) if url else None, "speak": False}
        result = self.quick(text)
        if result is None and self.modes is not None:
            result = self.modes.quick(text)
        if result is None:
            return None
        reply = result.get("generated text") or f"Nepodařilo se: {result.get('error')}"
        button = ("📞 Přijmout hovor", result["call_url"]) if result.get("call_url") else None
        return {"text": reply, "button": button, "speak": False}

    def chat(self, text):
        if self.ask is None:
            return {"text": "JARVIS teď neběží."}
        self.history.append({"role": "user", "content": text})
        try:
            reply = self.ask(text, self.history[:-1][-12:])
        except Exception as e:
            self.history.pop()
            return {"text": f"Promiň, nepovedlo se to: {e}", "speak": False}
        self.history.append({"role": "assistant", "content": reply})
        self.history = self.history[-24:]
        images = []
        for match in PUBLIC_MEDIA.finditer(reply or ""):
            path = os.path.join(self.public_dir, match.group(0).lstrip("/"))
            if os.path.isfile(path):
                images.append(path)
        return {"text": reply or "…", "images": images[:5]}

    def help_text(self):
        return ("Co umím:\n"
                "• Napiš nebo nahraj hlasovku, cokoli jako na PC.\n"
                "• „zavolej mi“ nebo /zavolej: hlasový hovor hned.\n"
                "• „zavolej mi v 6:45 ať vstanu“, „připomeň mi za 20 minut vyndat prádlo“.\n"
                "• /prehled ranní přehled, /rezim aktuální režim, /pripominky, /hovor odkaz na hovor.")

    # --- start ---
    def start(self, serve_call_page=True):
        if self.telegram is not None and self.telegram.token:
            self.telegram.start(self.handle_telegram)
        self.proactive.start()
        calls = self.s.get("calls") or {}
        page = calls.get("page") or {}
        if serve_call_page and page.get("enabled", True) and self.ask is not None:
            from .call_server import create_app, serve
            app = create_app(owner_key=self.owner_key, sessions=self.sessions, speech=self.speech,
                             ask=self.call_ask, name=self.name, logger=self.logger)
            serve(app, page.get("host", "127.0.0.1"), int(page.get("port", 8020)), self.logger)
