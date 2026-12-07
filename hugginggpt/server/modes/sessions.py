"""Save and close apps for a game, remember what was open, and open it again afterwards.

Nothing is ever lost:
- Word, Excel and PowerPoint are driven through their own COM interface: every open
  document is saved (a new, never saved one goes to Documents\\<assistant name>\\Uloženo před hrou),
  and the app quits only when all of them were saved. A read-only or failed document
  keeps the app open.
- Any other app is asked to close like clicking X (no force). If it has unsaved work it
  asks "Save?" and stays open; JARVIS then leaves it alone and says so.
- Browsers (Chrome, Edge, Brave, Opera) are reopened with their last session (tabs).
"""
import datetime as dt
import os
import re
import subprocess
import sys
import time

OFFICE = {
    "winword.exe": {"prog": "Word.Application", "docs": "Documents", "ext": ".docx", "label": "Word"},
    "excel.exe": {"prog": "Excel.Application", "docs": "Workbooks", "ext": ".xlsx", "label": "Excel"},
    "powerpnt.exe": {"prog": "PowerPoint.Application", "docs": "Presentations", "ext": ".pptx", "label": "PowerPoint"},
}
RESTORE_SESSION_FLAG = {"chrome.exe": "--restore-last-session", "msedge.exe": "--restore-last-session",
                        "brave.exe": "--restore-last-session", "opera.exe": "--restore-last-session"}
SAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def default_save_folder(assistant_name="ORION"):
    return os.path.join(os.path.expanduser("~"), "Documents", assistant_name, "Uloženo před hrou")


def _is_true(value):
    return value is True or value == -1  # PowerPoint's msoTrue is -1


def save_office(exe_name, save_folder=None, quit_app=True):
    """Save every open document of Word/Excel/PowerPoint and quit it.
    Returns {"closed": bool, "files": [paths], "problem": str or None}."""
    info = OFFICE[exe_name.lower()]
    import comtypes.client  # Windows only (in requirements.txt)
    try:
        app = comtypes.client.GetActiveObject(info["prog"])
    except OSError:
        return {"closed": False, "files": [], "problem": "not running"}
    files, problems = [], []
    collection = getattr(app, info["docs"])
    for index in range(1, collection.Count + 1):
        doc = collection.Item(index)
        try:
            if getattr(doc, "ReadOnly", False) and not _is_true(doc.Saved):
                problems.append(f"{doc.Name}: read only")
                continue
            if not doc.Path:  # never saved: give it a name in the save folder
                folder = save_folder or default_save_folder()
                os.makedirs(folder, exist_ok=True)
                stamp = dt.datetime.now().strftime("%Y-%m-%d %H-%M")
                path = os.path.join(folder, f"{SAFE_NAME.sub('_', doc.Name)} {stamp}{info['ext']}")
                (doc.SaveAs2 if exe_name.lower() == "winword.exe" else doc.SaveAs)(path)
            elif not _is_true(doc.Saved):
                doc.Save()
            files.append(doc.FullName)
        except Exception as e:  # noqa: BLE001 - a COM error; keep the app open
            problems.append(f"{getattr(doc, 'Name', '?')}: {e}")
    if problems:
        return {"closed": False, "files": files, "problem": "; ".join(problems)}
    if quit_app:
        app.Quit()
    return {"closed": True, "files": files, "problem": None}


def wait_closed(is_running, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not is_running():
            return True
        time.sleep(0.5)
    return not is_running()


def reopen(entry, start=None):
    """Open again what one closed app had open. entry: {name, exe, cmdline, files}."""
    start = start or _start
    name = entry["name"].lower()
    if entry.get("files"):
        for path in entry["files"]:
            if os.path.exists(path) or str(path).startswith("https://"):  # OneDrive documents have a URL
                start([path], shell_open=True)
        return
    if not entry.get("exe"):
        return
    args = [entry["exe"]]
    if name in RESTORE_SESSION_FLAG:
        args.append(RESTORE_SESSION_FLAG[name])
    else:  # the files it was started with, e.g. notepad.exe C:\\notes.txt
        args += [a for a in (entry.get("cmdline") or [])[1:] if os.path.exists(str(a))]
    start(args)


def _start(args, shell_open=False):
    if shell_open and sys.platform == "win32":
        os.startfile(args[0])  # noqa: S606 - a file JARVIS saved itself
    else:
        subprocess.Popen(args, close_fds=True)
