"""JARVIS app connectors: music, calendar, e-mail, Microsoft 365 (OneDrive, To Do, Excel, Word, PowerPoint),
Google Workspace (Drive, Docs, Sheets, Slides) and opening apps on Windows.

They plug into HuggingGPT as extra tasks. The planner (Claude, stage `parse_task`) puts the
user's request for an app into a task such as {"task": "calendar", "args": {"text": "..."}};
`AppHub.run` then asks the LLM (stage `app_command`, Claude by default, local answers are
checked by Claude like every other stage) to turn that text into a strict JSON command,
and the connector carries it out through the app's API and reports what it did.
"""
import re
import time
import traceback

from .common import AppError, StateStore, assistant_name, set_assistant_name, set_language, timezone, tr

TASKS = {
    "music-control": "play, pause, skip, volume, play a song/artist/playlist on Spotify, what is playing",
    "calendar": "show, add, move or cancel events in the user's calendar",
    "email-to-calendar": "create calendar events from a spreadsheet (xlsx/csv) attached to an e-mail",
    "email": "read or search the user's e-mail (read only)",
    "onedrive": "search, open, download or upload files on OneDrive",
    "todo": "list, add or complete tasks in Microsoft To Do",
    "excel": "read an Excel sheet, write a cell or add a row (file on the PC or on OneDrive)",
    "word": "create (with content), read, open or add text to a Microsoft Word document (PC or OneDrive)",
    "powerpoint": "create (with content), read or open a Microsoft PowerPoint presentation (PC or OneDrive)",
    "google-drive": "search, open, download or upload files on Google Drive",
    "google-sheets": "read, write, add rows to or create a Google Sheets spreadsheet",
    "google-docs": "create, read, open or add text to a Google Docs document",
    "google-slides": "create (with content), read or open a Google Slides presentation",
    "open-app": "open an app, folder or web page on the PC",
    "icloud-photos": "show, count or open the user's iPhone photos and videos (iCloud Photos)",
    "icloud-drive": "find or open files in iCloud Drive, or send a PC file to the iPhone through iCloud Drive",
    "contacts": "look up a phone number, e-mail or birthday in the user's iPhone contacts (iCloud)",
    "iphone-notifications": "what came to the iPhone: texts/iMessages, calls, missed calls, app notifications (who wrote, what)",
    "iphone-send": "send a text/iMessage from the iPhone to someone, or confirm/cancel a message JARVIS prepared",
    "phone-call": "call someone from the iPhone",
}
ICLOUD_ONLY = {"contacts"}
MICROSOFT_ONLY = {"onedrive", "todo"}
GOOGLE_ONLY = {"google-drive", "google-sheets", "google-docs", "google-slides"}


class AppHub:
    def __init__(self, settings, logger):
        self.settings = dict(settings or {})
        self.settings.setdefault("data_dir", "data/apps")
        set_language(self.settings.get("language") or "cs")  # cs (default) or en
        set_assistant_name(self.settings.get("assistant_name"))
        self.logger = logger
        self.tz = timezone(self.settings)
        self.state = StateStore(f"{self.settings['data_dir']}/state.json")
        self.microsoft = bool((self.settings.get("microsoft") or {}).get("client_id"))
        self.google = bool((self.settings.get("google") or {}).get("enabled", True))
        self.icloud = bool((self.settings.get("icloud") or {}).get("enabled", False))
        wanted = self.settings.get("tasks") or list(TASKS)
        self.tasks = [t for t in wanted if t in TASKS and (t not in MICROSOFT_ONLY or self.microsoft)
                      and (t not in GOOGLE_ONLY or self.google) and (t not in ICLOUD_ONLY or self.icloud)]
        self._parts = {}
        self.pending = None  # an irreversible step waiting for the user's "yes": {"run", "until"}
        # Other parts of JARVIS (e.g. notification modes) can add a callback(item) for each new iPhone item.
        self.notification_hooks = []

    # Connectors are built on first use, so a missing sign-in only affects that app.
    def part(self, name):
        if name not in self._parts:
            if name == "calendars":
                from .calendars import make_calendars
                self._parts[name] = make_calendars(self.settings, self.tz)
            elif name == "music-control":
                from .music import Music
                self._parts[name] = Music(self.settings, self.logger)
            elif name == "calendar":
                from .calendar_actions import CalendarActions
                self._parts[name] = CalendarActions(self.settings, self.part("calendars"), self.tz)
            elif name == "email-to-calendar":
                from .email_calendar import EmailToCalendar
                self._parts[name] = EmailToCalendar(self.settings, self.part("calendars"), self.state, self.tz, self.logger)
            elif name == "email":
                from .mail import SOURCES, MailReader
                names = (self.settings.get("mail") or {}).get("providers") or ["google"]
                self._parts[name] = MailReader({n: SOURCES[n](self.settings) for n in names if n in SOURCES})
            elif name == "onedrive":
                from .m365 import OneDrive
                self._parts[name] = OneDrive(self.settings, self.logger)
            elif name == "todo":
                from .m365 import ToDo
                self._parts[name] = ToDo(self.settings, self.tz)
            elif name == "excel":
                from .excel import Excel
                self._parts[name] = Excel(self.settings, self.microsoft)
            elif name in GOOGLE_ONLY:
                from . import google_workspace as gw
                cls = {"google-drive": gw.GoogleDrive, "google-sheets": gw.GoogleSheets,
                       "google-docs": gw.GoogleDocs, "google-slides": gw.GoogleSlides}[name]
                self._parts[name] = cls(self.settings)
            elif name in ("word", "powerpoint"):
                from .office_docs import PowerPoint, Word
                self._parts[name] = (Word if name == "word" else PowerPoint)(self.settings)
            elif name == "icloud-contacts":
                from .icloud import ICloudContacts
                self._parts[name] = ICloudContacts(self.settings)
            elif name == "contacts":
                from .icloud import ContactsTask
                self._parts[name] = ContactsTask(self.part("icloud-contacts"))
            elif name == "icloud-photos":
                from .icloud_files import Photos
                self._parts[name] = Photos(self.settings, self.tz)
            elif name == "icloud-drive":
                from .icloud_files import Drive
                self._parts[name] = Drive(self.settings)
            elif name == "iphone-inbox":
                from .phone import Inbox
                self._parts[name] = Inbox(self.settings, self.tz)
            elif name == "iphone-reader":
                import jarvis_platform
                if jarvis_platform.is_mac():  # the Mac's own Messages and call history
                    from .mac_messages import MacMessagesReader
                    self._parts[name] = MacMessagesReader(self.settings, self.tz)
                else:  # Windows: Phone Link notifications
                    from .phone import NotificationReader
                    self._parts[name] = NotificationReader(self.settings, self.tz)
            elif name == "iphone-outbox":
                from .phone import Outbox
                self._parts[name] = Outbox(self.settings)
            elif name == "iphone-notifications":
                from .phone import Notifications
                self._parts[name] = Notifications(self.settings, self.tz, self.part("iphone-reader"), self.part("iphone-inbox"))
            elif name == "iphone-send":
                from .phone import Messages
                contacts = self.part("icloud-contacts") if self.icloud else None
                self._parts[name] = Messages(self.settings, self.tz, self.state, contacts, self.part("iphone-outbox"))
            elif name == "phone-call":
                from .phone import Calls
                self._parts[name] = Calls(self.part("iphone-send"))
            elif name == "open-app":
                from .windows_apps import Launcher
                self._parts[name] = Launcher(self.settings)
        return self._parts[name]

    def planner_note(self):
        """Text added to the task-planning prompt so the planner knows the app tasks."""
        if not self.tasks:
            return ""
        lines = "; ".join(f'"{t}" ({TASKS[t]})' for t in self.tasks)
        return (" The AI assistant can also use the user's apps on this PC with these tasks: " + lines + ". "
                'For an app task, put the user\'s whole instruction for that app, in the user\'s own words and language, '
                'into args "text" (one task per app action; never split one app action into several tasks). '
                "Prefer an app task over a model task whenever the request is about music, the calendar, e-mail, files, "
                "tasks, Excel, Word, PowerPoint, Google Drive/Docs/Sheets/Slides or opening something on the PC. "
                "When the user names Word, PowerPoint, Excel or OneDrive use the Microsoft tasks; when they name Google, use the Google tasks. "
                "The iPhone tasks: messages, calls and notifications that came to the phone -> iphone-notifications; writing a text -> iphone-send "
                "(also when the user only answers \"pošli\"/\"ano\"/\"zruš\" to a message JARVIS prepared); iPhone photos -> icloud-photos; "
                "the iPhone (iCloud) calendar is the calendar task.")

    def planner_demos(self):
        demos = []
        if "iphone-notifications" in self.tasks:
            demos += [{"role": "user", "content": "co mi psala máma?"},
                      {"role": "assistant", "content": '[{"task": "iphone-notifications", "id": 0, "dep": [-1], "args": {"text": "co mi psala máma?"}}]'}]
        if "iphone-send" in self.tasks:
            demos += [{"role": "user", "content": "napiš Petrovi, že přijdu o 10 minut později"},
                      {"role": "assistant", "content": '[{"task": "iphone-send", "id": 0, "dep": [-1], "args": {"text": "napiš Petrovi, že přijdu o 10 minut později"}}]'}]
        if "music-control" in self.tasks:
            demos += [{"role": "user", "content": "pusť něco od Queen"},
                      {"role": "assistant", "content": '[{"task": "music-control", "id": 0, "dep": [-1], "args": {"text": "pusť něco od Queen"}}]'}]
        if "email-to-calendar" in self.tasks and "calendar" in self.tasks:
            demos += [{"role": "user", "content": "Z tabulky v posledním mailu od Petra udělej události v kalendáři a řekni mi, co mám zítra"},
                      {"role": "assistant", "content": '[{"task": "email-to-calendar", "id": 0, "dep": [-1], "args": {"text": "Z tabulky v posledním mailu od Petra udělej události v kalendáři"}}, '
                                                       '{"task": "calendar", "id": 1, "dep": [0], "args": {"text": "co mám zítra v kalendáři"}}]'}]
        if "calendar" in self.tasks:
            demos += [{"role": "user", "content": "what's on my calendar tomorrow?"},
                      {"role": "assistant", "content": '[{"task": "calendar", "id": 0, "dep": [-1], "args": {"text": "what\'s on my calendar tomorrow?"}}]'}]
        return demos

    def quick(self, text):
        """Short music commands ("další", "pauza") and "pošli"/"zruš" for a prepared text run at once, without any LLM call."""
        if "iphone-send" in self.tasks and self.state.get("iphone", "pending"):
            from .calendars import _fold
            folded = _fold(text).strip(" .!").replace(",", "")
            confirm = folded in ("posli", "posli to", "ano", "jo", "ano posli", "ano posli to", "odesli", "odesli to",
                                 "send", "send it", "yes", "yes send")
            cancel = folded in ("zrus", "zrus to", "ne", "neposilej", "neposilej to", "cancel", "no", "don't send", "dont send")
            if not (confirm or cancel):
                # A prepared text is sent only on a clear answer right after the question.
                self.state.put("iphone", "pending", None)
            else:
                part = self.part("iphone-send")
                if confirm:
                    try:
                        return part.confirm()
                    except AppError as e:
                        return {"error": str(e)}
                self.state.put("iphone", "pending", None)
                return {"generated text": tr("Dobře, zprávu neposílám.", "OK, I won't send the message.")}
        if "music-control" not in self.tasks or len(text.split()) > 4:
            return None
        from .music import quick_action
        action = quick_action(text)
        if not action:
            return None
        return self.run("music-control", text, llm=None)

    YES = re.compile(r"^(ano|jo|jj|jasně|jasne|potvrzuji|potvrzuju|smaž|smaz|zruš|zrus|ano,? .*|yes|yep|sure|confirm|do it|ok|okay)[.!]*$", re.IGNORECASE)
    NO = re.compile(r"^(ne|nee|nech to|nechat|nemaž|nemaz|storno|zrušit to ne|no|nope|cancel|don't|dont)[.!]*$", re.IGNORECASE)

    def answer_pending(self, text):
        """The user's answer to a confirmation question (e.g. deleting an event). Returns the
        result, or None when nothing is waiting or the message is something else (then the
        waiting step is dropped: it only runs on a clear yes right after the question)."""
        pending, self.pending = self.pending, None
        if not pending or time.time() > pending["until"]:
            return None
        answer = str(text or "").strip()
        if self.NO.match(answer):
            return {"generated text": tr("Dobře, nic jsem nezměnil.", "OK, I changed nothing.")}
        if self.YES.match(answer):
            try:
                return pending["run"]()
            except AppError as e:
                return {"error": str(e)}
            except Exception as e:
                self.logger.error(f"confirmed step failed: {traceback.format_exc()}")
                return {"error": tr(f"Nepodařilo se: {e}", f"Failed: {e}")}
        return None

    def run(self, task, text, llm):
        if task not in self.tasks:
            return {"error": tr(f"Aplikace {task} není zapnutá (apps.tasks v configu).", f"The app {task} is not enabled (apps.tasks in the config).")}
        if not str(text or "").strip():
            return {"error": tr("Chybí zadání pro aplikaci.", "The request for the app is empty.")}
        try:
            result = self.part(task).run(text, llm)
            confirm = result.pop("confirm", None)
            if confirm is not None:  # irreversible: wait for the user's yes (5 minutes)
                self.pending = {"run": confirm, "until": time.time() + 300}
            self.logger.info(f"app {task}: {result.get('generated text', '')[:500]}")
            return result
        except AppError as e:
            self.logger.warning(f"app {task}: {e}")
            return {"error": str(e)}
        except ImportError as e:
            return {"error": tr(f"Chybí balíček pro {task}: {e}. Spusť: pip install -r requirements.txt",
                                f"A package for {task} is missing: {e}. Run: pip install -r requirements.txt")}
        except Exception as e:
            self.logger.error(f"app {task} failed: {traceback.format_exc()}")
            return {"error": tr(f"{task} selhalo: {e}", f"{task} failed: {e}")}

    def start_background(self, llm_factory, notify=None, paused=None):
        """notify(category, title, text): where to report what the watcher did (the modes
        decide PC or iPhone); paused(): True while background work should wait (game mode)."""
        watchers = []
        phone = self.settings.get("iphone") or {}
        if "iphone-notifications" in self.tasks and phone.get("watch", True):
            import sys
            import jarvis_platform
            if sys.platform == "win32" or jarvis_platform.is_mac():
                try:
                    from .phone import PhoneWatcher
                    watcher = PhoneWatcher(self.part("iphone-reader"), self.part("iphone-inbox"),
                                           float(phone.get("poll_seconds", 15)), self.logger, self.notification_hooks)
                    watcher.start()
                    watchers.append(watcher)
                except Exception as e:
                    self.logger.warning(f"iPhone watcher did not start: {e}")
        email_watcher = self._start_email_watcher(llm_factory, notify, paused)
        return [w for w in watchers + [email_watcher] if w is not None] or None

    def _start_email_watcher(self, llm_factory, notify=None, paused=None):
        if "email-to-calendar" in self.tasks and ((self.settings.get("email_to_calendar") or {}).get("watch") or {}).get("enabled"):
            try:
                return self.part("email-to-calendar").start_watcher(llm_factory, notify=notify, paused=paused)
            except Exception as e:
                self.logger.warning(f"e-mail watcher did not start: {e}")
        return None
