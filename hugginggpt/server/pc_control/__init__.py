"""JARVIS controls the PC: files and folders, apps and processes, Windows settings (sound,
brightness, Wi-Fi, power, display), clipboard, screenshots, commands, and any app through the
screen (mouse and keyboard), with safety rules.

How a request runs (task "pc-control"):
1. The LLM (stage `pc_command`, Claude by default) turns the request into steps from CATALOG.
   When the local model or ChatGPT wrote them, Claude always checks them (see awesome_chat.py);
   if Claude could not check them, every step that changes something waits for a confirmation.
2. policy.py gives each step a risk in code; risky steps wait for "ano <kód>" from Tomáš (in the
   chat on the PC or on the iPhone), forbidden ones never run.
3. Each step is logged (data/pc/actions.jsonl) and what can be undone is remembered ("vrať to").
"""
import os
import threading
import traceback

from apps.common import AppError, ask_json, set_language, tr

from . import policy as P
from .actions import CATALOG, Actions
from .confirm import Confirmations
from .journal import Journal
from .monitor import Monitor
from .policy import Policy, fold
from .screen_agent import ScreenAgent

TASK = "pc-control"
MAX_STEPS = 12

UNDO_WORDS = {"vrat to", "vrat zpet", "vrat to zpet", "vrat to zpatky", "vrat zpatky", "vrat posledni akci",
              "vrat posledni zmenu", "zpet", "undo", "undo that", "odvolej to", "vezmi to zpet"}
STOP_WORDS = {"stop", "zastav", "zastav se", "zastav to", "prestan", "stuj", "dost", "abort", "stop it"}
STATUS_WORDS = {"stav pc", "jak je na tom pc", "jak je na tom pocitac", "vykon", "vykon pc", "teploty", "jak se ma pc",
                "pc status", "performance", "how is the pc"}
LOG_WORDS = {"co jsi delal", "co jsi udelal", "co jsi delal na pc", "co jsi udelal na pc", "historie akci",
             "log akci", "what did you do", "what did you do on the pc", "action log"}

PLAN_SYSTEM = """You control the user's Windows PC. Turn the request into steps. Reply with ONLY a JSON object:
{"steps": [{"action": name, "args": {...}}, ...]}  or, when the request is unclear or impossible, {"steps": [], "question": "a short question or explanation for the user in LANGUAGE"}.
Actions and their args:
CATALOG
Known folders on this PC: FOLDERS
Rules:
- Use full Windows paths. Use the fewest steps (at most 12). Never invent files: when the exact path is unknown,
  use find_files first and nothing else; the user will then say which one.
- Prefer a specific action over run_command; use run_command only when nothing else fits, with a single safe command.
- For working inside an app (writing in it, clicking its buttons, filling a form), use ui_task with the whole goal.
- delete only what the user clearly asked to delete. Never touch Windows or program folders.
- Do exactly what was asked, nothing extra.
- Never ask the user to confirm: steps that can be undone just run, and the assistant itself asks before
  irreversible ones (deleting, sending, paying, installing). Ask a question only when the request is unclear."""


def toast(title, text):
    """A Windows notification (no extra package): PowerShell with the built-in toast API."""
    import subprocess
    import sys
    if sys.platform != "win32":
        return False
    script = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
              "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
              "$t = $x.GetElementsByTagName('text'); $t.Item(0).AppendChild($x.CreateTextNode($env:JT)) > $null;"
              "$t.Item(1).AppendChild($x.CreateTextNode($env:JB)) > $null;"
              "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
              "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show([Windows.UI.Notifications.ToastNotification]::new($x))")
    env = dict(os.environ, JT=str(title)[:200], JB=str(text)[:800])
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", script], env=env, timeout=20, capture_output=True, creationflags=0x08000000)
        return True
    except Exception:
        return False


def known_folders():
    home = os.path.expanduser("~")
    names = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads", "pictures": "Pictures",
             "music": "Music", "videos": "Videos"}
    out = {k: os.path.join(home, v) for k, v in names.items()}
    try:  # real locations (OneDrive can move Desktop and Documents, e.g. to OneDrive\Plocha)
        import ctypes
        import uuid
        from ctypes import wintypes
        guids = {"desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
                 "downloads": "374DE290-123F-4565-9164-39C4925E467B", "pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
                 "music": "4BD8D571-6D19-48D3-BE97-422220080E43", "videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC"}

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", wintypes.BYTE * 8)]

        for key, g in guids.items():
            u = uuid.UUID(g)
            guid = GUID(u.fields[0], u.fields[1], u.fields[2], (wintypes.BYTE * 8).from_buffer_copy(u.bytes[8:]))
            ptr = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr)) == 0:
                out[key] = ptr.value
                ctypes.windll.ole32.CoTaskMemFree(ptr)
    except Exception:
        pass
    onedrive = os.environ.get("OneDrive")
    if onedrive:
        out["onedrive"] = onedrive
    return out


class PCControl:
    def __init__(self, settings, logger, jarvis_dir, public_dir="public", system=None, launcher=None):
        self.settings = dict(settings or {})
        self.name = self.settings.get("assistant_name") or "ORION"
        set_language(self.settings.get("language") or "cs")
        self.logger = logger
        data_dir = self.settings.get("data_dir") or os.path.join(jarvis_dir, "data", "pc")
        if not os.path.isabs(data_dir):
            data_dir = os.path.join(jarvis_dir, data_dir)
        self.policy = Policy(self.settings, jarvis_dir)
        self.journal = Journal(data_dir, trash_days=int((self.settings.get("files") or {}).get("trash_days", 30)))
        c = self.settings.get("confirmation") or {}
        self.confirm = Confirmations(c.get("timeout_minutes", 10), c.get("max_attempts", 3), c.get("code_digits", 4))
        self._system = system
        self._system_lock = threading.Lock()
        self.actions = Actions(self.settings, self.policy, self.journal, self.get_system, launcher, public_dir)
        self.agent = ScreenAgent(self.settings.get("screen"), self.get_system, data_dir, self.confirm.active_codes, logger)
        self.agent.journal_log = self.journal.log
        self.actions.screen_agent = self.agent
        self.folders = known_folders()
        # Performance monitor (pc_control.monitor); notify and mode_signal are set by awesome_chat
        # (notifications and game mode come from the modes, when they are on).
        self.monitor = Monitor({"jarvis_dir": jarvis_dir, **(self.settings.get("monitor") or {})}, self.get_system, self, logger,
                               ollama_url=self.settings.get("ollama_url"))
        self.restore_points = set()  # batches that already have one
        voice = self.settings.get("voice")
        self.monitor.speak = lambda text: self.get_system().speak(text, voice)

    def get_system(self):
        with self._system_lock:
            if self._system is None:
                from .system_windows import WindowsSystem
                self._system = WindowsSystem()
                admin = self._system.is_admin()
                if admin and not self.policy.full_access:
                    self.logger.warning("The assistant runs as administrator without system_access: full. Run it as a normal user, or set full access.")
                if self.policy.full_access and not admin:
                    self.logger.info("system_access is full, but the assistant is not administrator: run start_as_admin.ps1 once for system changes.")
            return self._system

    # --- planner --------------------------------------------------------------------------------
    def planner_note(self):
        return (f' Task "{TASK}" controls this Windows PC: find, read, create, copy, move, rename, sort or delete files and folders; '
                "list or close running programs; volume, brightness, Wi-Fi, lock/sleep/shutdown, display, dark mode and "
                "Windows settings; clipboard; screenshots and reading the screen; typing and key presses; running a command; "
                "installing apps; and operating any app through its screen (clicking, filling in, writing in it). "
                f'Put the user\'s whole instruction into args "text" of one "{TASK}" task. '
                'Use "open-app" only to just open an app, folder or web page.')

    def planner_demos(self):
        return [{"role": "user", "content": "smaž ze stažených souborů všechny .tmp soubory a ztlum zvuk"},
                {"role": "assistant", "content": f'[{{"task": "{TASK}", "id": 0, "dep": [-1], "args": {{"text": "smaž ze stažených souborů všechny .tmp soubory a ztlum zvuk"}}}}]'}]

    # --- quick commands: confirmations, undo, stop, log (no LLM) ----------------------------------
    def quick(self, text, vision=None):
        if not isinstance(text, str):
            return None
        t = fold(text).strip(" .!?")
        answer = self.confirm.parse(text)
        if answer is not None and (answer[0] == "yes" or self.confirm.has_pending()):
            kind, code = answer
            if kind == "yes":
                return {"generated text": self.approve(code, vision)}
            if code or t in ("ne", "nee", "no", "zrus", "zrus to", "zrusit", "cancel", "storno", "nedelej to", "nepotvrzuji", "stop"):
                items = self.confirm.cancel(code)
                for item in items:
                    self.journal.log(batch=item["payload"].get("batch"), action=item["kind"], summary=item["summary"], status="cancelled")
                if t == "stop":
                    self.agent.stop()
                return {"generated text": tr("Dobře, nic nedělám.", "OK, I won't do it.") if items else tr("Ten kód nic nečeká.", "Nothing waits for that code.")}
        if t in STOP_WORDS:
            self.agent.stop()
            self.confirm.cancel()
            return {"generated text": tr("Zastavuji ovládání PC.", "Stopping PC control.")}
        if t in UNDO_WORDS:
            return {"generated text": self.undo_last()}
        if t in STATUS_WORDS:
            return {"generated text": self.actions.do_performance_status({}, None, {"monitor": self.monitor})["text"]}
        if t in LOG_WORDS:
            return {"generated text": self.actions.do_show_log({"count": 15}, None, {})["text"]}
        return None

    # --- running a request --------------------------------------------------------------------------
    def run(self, text, llm, vision=None):
        before = set(self.confirm.active_codes())
        try:
            result = {"generated text": self.handle(text, llm, vision)}
            if set(self.confirm.active_codes()) - before:
                result["waiting"] = True  # the answer holds a confirmation code: pass it on word for word
            return result
        except AppError as e:
            return {"error": str(e)}
        except Exception as e:
            self.logger.error(f"pc-control failed: {traceback.format_exc()}")
            return {"error": tr(f"Ovládání PC selhalo: {e}", f"PC control failed: {e}")}

    def plan(self, text, llm):
        system = (PLAN_SYSTEM.replace("CATALOG", "\n".join(f"- {k}: {v}" for k, v in CATALOG.items()))
                  .replace("FOLDERS", ", ".join(f"{k}={v}" for k, v in self.folders.items()))
                  .replace("LANGUAGE", tr("Czech", "English")))
        plan = ask_json(llm, system, text)
        verified = bool(getattr(llm, "verified", False))
        if isinstance(plan, list):
            plan = {"steps": plan}
        steps = plan.get("steps") or []
        if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
            raise AppError(tr("Jazykový model vrátil neplatné kroky.", "The language model returned invalid steps."))
        return steps[:MAX_STEPS], plan.get("question"), verified

    def handle(self, text, llm, vision):
        steps, question, verified = self.plan(text, llm)
        if not steps:
            return str(question or tr("Nevím, co mám na PC udělat.", "I don't know what to do on the PC."))
        batch = self.journal.new_id()
        return self.execute(batch, text, steps, verified, confirmed=False, vision=vision)

    def check(self, steps, verified, lenient=True):
        checked = []
        self.actions.lenient = lenient
        try:
            for step in steps:
                checked.append(self.check_one(step, verified))
        finally:
            self.actions.lenient = False
        return checked

    def check_one(self, step, verified):
        try:
            risk, reason = self.actions.assess(step)
        except AppError as e:
            risk, reason = P.FORBIDDEN, str(e)
        return step, risk, reason, self.policy.decide(step.get("action"), risk, verified)

    def execute(self, batch, request, steps, verified, confirmed, vision, done_before=None):
        checked = self.check(steps, verified)
        denied = [c for c in checked if c[3] == P.DENY]
        if denied:
            for step, risk, reason, decision in checked:
                self.journal.log(batch=batch, action=step.get("action"), args=step.get("args"), risk=P.RISK_NAMES[risk],
                                 status="refused" if decision == P.DENY else "not run", reason=reason, verified=verified, request=request)
            lines = []
            for step, risk, reason, _ in denied:
                why = reason or (tr("jen čtení je povolené (permission_level: read_only)", "read only is allowed (permission_level: read_only)")
                                 if self.policy.level == "read_only" else "")
                lines.append(f"• {self.describe(step)}" + (f" – {why}" if why else ""))
            return tr("Tohle neudělám, nic jsem nespustil:\n", "I won't do this; nothing was run:\n") + "\n".join(lines)
        to_confirm = [c for c in checked if c[3] == P.CONFIRM]
        if to_confirm and not confirmed:
            return self.ask(batch, "plan", {"batch": batch, "request": request, "steps": steps, "verified": verified},
                            checked, verified)
        return self.run_steps(batch, request, checked, verified, confirmed, vision, done_before or [])

    def run_steps(self, batch, request, checked, verified, confirmed, vision, texts):
        undo, texts = [], list(texts)
        ctx = {"vision": vision, "monitor": self.monitor}
        for i, (step, risk, reason, decision) in enumerate(checked):
            summary = self.describe(step)
            # check again now that earlier steps ran (files may exist now, or no longer)
            _, risk, reason, now = self.check_one(step, verified)
            if now == P.DENY:
                self.journal.log(batch=batch, action=step["action"], args=step["args"], risk=P.RISK_NAMES[risk], status="refused",
                                 reason=reason, summary=summary, verified=verified, confirmed=confirmed)
                texts.append(tr("Nepovedlo se: ", "Failed: ") + (reason or summary))
                break
            if now == P.CONFIRM and decision != P.CONFIRM and not confirmed:
                self.journal.push_undo(batch, request, undo)
                rest = [c[0] for c in checked[i:]]
                return "\n".join(texts + [self.ask(batch + "-rest", "plan", {"batch": batch + "-rest", "request": request,
                                                                              "steps": rest, "verified": verified},
                                                     self.check(rest, verified), verified)])
            note = self.restore_point_before(batch, step)
            if note:
                texts.append(note)
            try:
                result = self.actions.execute(step, batch, ctx)
            except PermissionError:
                msg = tr("Na tohle potřebuju práva správce. Spusť jednou start_as_admin.ps1 (pak se spouštím jako správce bez dotazů).",
                         "This needs administrator rights. Run start_as_admin.ps1 once (I then start as administrator without prompts).")
                self.journal.log(batch=batch, action=step["action"], args=step["args"], risk=P.RISK_NAMES[risk], status="failed",
                                 error="needs administrator", summary=summary, verified=verified, confirmed=confirmed)
                texts.append(msg)
                break
            except AppError as e:
                self.journal.log(batch=batch, action=step["action"], args=step["args"], risk=P.RISK_NAMES[risk], status="failed",
                                 error=str(e), summary=summary, verified=verified, confirmed=confirmed)
                texts.append(tr("Nepovedlo se: ", "Failed: ") + str(e))
                break
            except Exception as e:
                self.logger.error(f"pc step {step['action']} failed: {traceback.format_exc()}")
                self.journal.log(batch=batch, action=step["action"], args=step["args"], risk=P.RISK_NAMES[risk], status="failed",
                                 error=repr(e), summary=summary, verified=verified, confirmed=confirmed)
                texts.append(tr(f"Nepovedlo se ({step['action']}): {e}", f"Failed ({step['action']}): {e}"))
                break
            if result.get("needs_confirmation"):  # a sensitive click inside ui_task
                self.journal.push_undo(batch, request, undo)
                need = result["needs_confirmation"]
                payload = dict(need["payload"], batch=batch, request=request, rest=[c[0] for c in checked[i + 1:]],
                               verified=verified, texts=texts)
                code = self.confirm.create("ui", payload, need["summary"])
                self.journal.log(batch=batch, action="ui_step", summary=need["summary"], status="waiting for confirmation",
                                 reason="; ".join(need["reasons"]))
                return (tr(f"V aplikaci chci {need['summary']}.\nProč se ptám: ", f"In the app I want to {need['summary']}.\nWhy I ask: ")
                        + "; ".join(need["reasons"]) + "\n" + self.code_line(code))
            undo += result.get("undo") or []
            self.journal.log(batch=batch, action=step["action"], args=step["args"], risk=P.RISK_NAMES[risk], status="done",
                             summary=summary, verified=verified, confirmed=confirmed, undo=bool(result.get("undo")))
            texts.append(result["text"])
        self.journal.push_undo(batch, request, undo)
        return "\n".join(t for t in texts if t) or tr("Hotovo.", "Done.")

    def restore_point_before(self, batch, step):
        """With full access, a restore point before the first change of Windows itself in a batch."""
        if not self.policy.full_access or batch in self.restore_points:
            return None
        try:
            if not self.actions.is_system_change(step):
                return None
        except Exception:
            return None
        self.restore_points.add(batch)
        try:
            self.get_system().create_restore_point(self.name + ": " + self.describe(step)[:50])
            self.journal.log(batch=batch, action="create_restore_point", status="done", summary="before a system change")
            return None
        except Exception as e:  # e.g. System Protection off, or one already made in the last 24 h
            self.journal.log(batch=batch, action="create_restore_point", status="failed", error=str(e))
            return tr(f"(Bod obnovení nevznikl: {str(e)[:120]}. Pokračuji, změny registru a služeb jdou vrátit přes „vrať to“.)",
                      f"(No restore point: {str(e)[:120]}. Continuing; registry and service changes can be undone with \"undo\".)")

    def describe(self, step):
        try:
            return self.actions.describe(step)
        except Exception:
            return str(step.get("action"))

    def code_line(self, code):
        minutes = self.confirm.timeout // 60
        return tr(f"Potvrď odpovědí „ano {code}“ (platí {minutes} min), nebo „ne“.",
                  f"Confirm by replying \"yes {code}\" (valid {minutes} min), or \"no\".")

    def ask(self, batch, kind, payload, checked, verified):
        lines = []
        for step, risk, reason, decision in checked:
            mark = "⚠️ " if decision == P.CONFIRM else "• "
            lines.append(mark + self.describe(step) + (f" – {reason}" if reason and decision == P.CONFIRM else ""))
        summary = "; ".join(self.describe(c[0]) for c in checked)
        code = self.confirm.create(kind, payload, summary)
        for step, risk, reason, decision in checked:
            self.journal.log(batch=batch, action=step["action"], args=step["args"], risk=P.RISK_NAMES[risk],
                             status="waiting for confirmation" if decision == P.CONFIRM else "planned", reason=reason,
                             verified=verified, request=payload.get("request"))
        head = tr("Než to udělám, potřebuju tvoje potvrzení:", "I need your confirmation before I do this:")
        if not verified:
            head += tr(" (kroky navrhl lokální model a Claude je nemohl zkontrolovat)",
                       " (the local model proposed the steps and Claude could not check them)")
        return head + "\n" + "\n".join(lines) + "\n" + self.code_line(code)

    def approve(self, code, vision):
        item = self.confirm.take(code)
        if item == "wrong":
            return tr("Kód nesedí. Zkontroluj ho a pošli znovu.", "The code does not match. Check it and send it again.")
        if item == "locked":
            return tr("Třikrát špatný kód – čekající akce jsem zrušil.", "Three wrong codes – I cancelled the waiting actions.")
        if item == "none" or not isinstance(item, dict):
            return tr("Nic nečeká na potvrzení (možná už vypršelo).", "Nothing is waiting for a confirmation (it may have expired).")
        p = item["payload"]
        self.journal.log(batch=p.get("batch"), action=item["kind"], summary=item["summary"], status="confirmed by user")
        try:
            if item["kind"] == "plan":
                return self.execute(p["batch"], p["request"], p["steps"], p["verified"], confirmed=True, vision=vision)
            # a sensitive step inside ui_task: do it, then continue the app task and the remaining steps
            result = self.agent.run(p["goal"], p["batch"], {"vision": vision}, history=p["history"], approved=p["approved"],
                                    steps_used=p["steps_used"])
            if result.get("needs_confirmation"):
                need = result["needs_confirmation"]
                payload = dict(need["payload"], batch=p["batch"], request=p["request"], rest=p["rest"], verified=p["verified"], texts=p.get("texts", []))
                new_code = self.confirm.create("ui", payload, need["summary"])
                return (tr(f"Další citlivý krok: {need['summary']}.\nProč se ptám: ", f"Another sensitive step: {need['summary']}.\nWhy I ask: ")
                        + "; ".join(need["reasons"]) + "\n" + self.code_line(new_code))
            texts = list(p.get("texts") or []) + [result["text"]]
            if p.get("rest"):
                return self.execute(p["batch"] + "-rest", p["request"], p["rest"], p["verified"], confirmed=False, vision=vision, done_before=texts)
            return "\n".join(texts)
        except AppError as e:
            return tr("Nepovedlo se: ", "Failed: ") + str(e)
        except Exception as e:
            self.logger.error(f"pc confirmation failed: {traceback.format_exc()}")
            return tr(f"Nepovedlo se: {e}", f"Failed: {e}")

    def undo_last(self):
        batch = self.journal.pop_undo()
        if not batch:
            return tr("Není co vracet.", "There is nothing to undo.")
        done, failed = [], []
        for item in reversed(batch["items"]):
            try:
                done.append(self.actions.undo(item))
            except Exception as e:
                failed.append(f"{item.get('type')}: {e}")
        self.journal.log(batch=batch["batch"], action="undo", summary=batch.get("request"), status="undone" if not failed else "partly undone",
                         error="; ".join(failed) or None)
        text = tr(f"Vráceno ({batch.get('request')}): ", f"Undone ({batch.get('request')}): ") + "; ".join(done)
        if failed:
            text += "\n" + tr("Nepovedlo se vrátit: ", "Could not undo: ") + "; ".join(failed)
        return text
