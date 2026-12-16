"""Microsoft 365 through Microsoft Graph: OneDrive files and Microsoft To Do tasks.

Uses the same Microsoft sign-in as the Outlook calendar (ms_auth.py). JARVIS never deletes
or shares files and never deletes tasks.
"""
import os
import webbrowser
from urllib.parse import quote

from .calendars import title_matches
from .common import AppError, ask_json, now, parse_date, tr
from .ms_auth import graph

ONEDRIVE_SYSTEM = """You work with the user's OneDrive files. Turn the request (Czech or English) into ONLY a JSON object:
{"action": "search" | "recent" | "open" | "download" | "upload",
 "query": file name words for search/open/download, or "",
 "path": local file path for upload, or "",
 "folder": OneDrive folder for upload (e.g. "Dokumenty/Faktury"), or ""}
"open" opens the file in the browser (Office online). "download" saves it to the PC's Downloads folder."""

TODO_SYSTEM = """You manage the user's Microsoft To Do tasks. Now is {now}. Turn the request into ONLY a JSON object:
{{"action": "list" | "add" | "complete", "title": task title for add, or words of the task for complete,
 "due": "YYYY-MM-DD" or null, "list": name of the To Do list or null (default list), "note": text or ""}}"""


def _size(n):
    for unit in ("B", "kB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


class OneDrive:
    def __init__(self, settings, logger):
        self.settings = settings
        self.logger = logger
        self.download_dir = (settings.get("microsoft") or {}).get("download_dir") or os.path.join(os.path.expanduser("~"), "Downloads")

    def _g(self, method, path, **kwargs):
        return graph(self.settings, method, path, **kwargs)

    def search(self, query, limit=10):
        if not query:
            raise AppError(tr("Co mám na OneDrivu hledat?", "What should I search for on OneDrive?"))
        q = quote(query.replace("'", "''"))
        items = self._g("GET", f"/me/drive/root/search(q='{q}')", params={"$top": "25"}).get("value", [])
        items = [i for i in items if "file" in i or "folder" in i]
        # Best match first: names that contain the query, then the newest.
        items.sort(key=lambda i: str(i.get("lastModifiedDateTime")), reverse=True)
        exact = [i for i in items if title_matches(query, os.path.splitext(i["name"])[0])]
        return (exact or items)[:limit]

    @staticmethod
    def describe(item):
        where = (item.get("parentReference") or {}).get("path", "").split("root:")[-1] or "/"
        changed = str(item.get("lastModifiedDateTime", ""))[:10]
        size = f", {_size(item['size'])}" if "file" in item and item.get("size") is not None else ""
        return tr(f"{item['name']} (v {where}, změněno {changed}{size})", f"{item['name']} (in {where}, changed {changed}{size})")

    def run(self, text, llm):
        command = ask_json(llm, ONEDRIVE_SYSTEM, text)
        action = command.get("action")
        if action == "recent":
            items = self._g("GET", "/me/drive/recent", params={"$top": "10"}).get("value", [])
            return {"generated text": tr("Naposledy použité soubory:\n", "Recently used files:\n") + "\n".join(f"- {self.describe(i)}" for i in items) if items else tr("Žádné nedávné soubory.", "No recent files.")}
        if action == "upload":
            return self.upload(command.get("path"), command.get("folder") or "")
        items = self.search(command.get("query"))
        if not items:
            raise AppError(tr(f"Na OneDrivu jsem nenašel „{command.get('query')}“.", f"I found nothing for \"{command.get('query')}\" on OneDrive."))
        if action == "search":
            return {"generated text": tr(f"Na OneDrivu jsem našel ({len(items)}):\n", f"Found on OneDrive ({len(items)}):\n") + "\n".join(f"- {self.describe(i)}: {i.get('webUrl')}" for i in items),
                    "files": [{"name": i["name"], "url": i.get("webUrl")} for i in items]}
        item = items[0]
        if action == "open":
            webbrowser.open(item["webUrl"])
            return {"generated text": tr(f"Otevírám {self.describe(item)} v prohlížeči.", f"Opening {self.describe(item)} in the browser."), "url": item["webUrl"]}
        if action == "download":
            if "file" not in item:
                raise AppError(tr(f"{item['name']} je složka, stáhnout umím jen soubor.", f"{item['name']} is a folder; I can only download files."))
            return self.download(item)
        raise AppError(tr(f"Neznámá akce OneDrivu: {action}", f"Unknown OneDrive action: {action}"))

    def download(self, item):
        import requests
        info = self._g("GET", f"/me/drive/items/{item['id']}", params={"$select": "id,name,@microsoft.graph.downloadUrl"})
        url = info.get("@microsoft.graph.downloadUrl")
        if not url:
            raise AppError(tr("OneDrive nevrátil odkaz ke stažení.", "OneDrive returned no download link."))
        os.makedirs(self.download_dir, exist_ok=True)
        target = os.path.join(self.download_dir, item["name"])
        base, ext = os.path.splitext(target)
        n = 1
        while os.path.exists(target):  # never overwrite a file on the PC
            target = f"{base} ({n}){ext}"
            n += 1
        with requests.get(url, stream=True, timeout=60) as response:
            response.raise_for_status()
            with open(target, "wb") as f:
                for chunk in response.iter_content(1 << 20):
                    f.write(chunk)
        return {"generated text": tr(f"Staženo do {target}.", f"Downloaded to {target}."), "path": target}

    def upload(self, path, folder=""):
        path = os.path.expandvars(os.path.expanduser(str(path or "").strip('"')))
        if not path or not os.path.isfile(path):
            raise AppError(f"Soubor {path or '(bez cesty)'} na PC neexistuje.")
        size = os.path.getsize(path)
        name = os.path.basename(path)
        target = "/".join(p for p in [folder.strip("/"), name] if p)
        # conflictBehavior=rename: an existing file on OneDrive is never overwritten.
        if size <= 4 * 1024 * 1024:
            with open(path, "rb") as f:
                item = self._g("PUT", f"/me/drive/root:/{quote(target)}:/content", params={"@microsoft.graph.conflictBehavior": "rename"},
                               data=f.read(), headers={"Content-Type": "application/octet-stream"})
        else:
            import requests
            session = self._g("POST", f"/me/drive/root:/{quote(target)}:/createUploadSession",
                              json={"item": {"@microsoft.graph.conflictBehavior": "rename"}})
            chunk_size = 10 * 320 * 1024  # a multiple of 320 KiB, as Graph requires
            with open(path, "rb") as f:
                offset = 0
                while offset < size:
                    chunk = f.read(chunk_size)
                    end = offset + len(chunk) - 1
                    response = requests.put(session["uploadUrl"], data=chunk, timeout=120,
                                            headers={"Content-Range": f"bytes {offset}-{end}/{size}"})
                    if response.status_code >= 400:
                        raise AppError(tr(f"Nahrání na OneDrive selhalo: {response.text[:200]}", f"Upload to OneDrive failed: {response.text[:200]}"))
                    offset = end + 1
                item = response.json()
        return {"generated text": tr(f"Nahráno na OneDrive: {item.get('name', name)} ({_size(size)}).", f"Uploaded to OneDrive: {item.get('name', name)} ({_size(size)})."), "url": item.get("webUrl")}


class ToDo:
    def __init__(self, settings, tz):
        self.settings = settings
        self.tz = tz

    def _g(self, method, path, **kwargs):
        return graph(self.settings, method, path, **kwargs)

    def _list(self, name=None):
        lists = self._g("GET", "/me/todo/lists").get("value", [])
        if not lists:
            raise AppError(tr("V Microsoft To Do nemáš žádný seznam úkolů.", "You have no task list in Microsoft To Do."))
        if name:
            for item in lists:
                if title_matches(name, item["displayName"]):
                    return item
            raise AppError(tr(f"Seznam úkolů „{name}“ v To Do není. Máš: ", f"There is no To Do list \"{name}\". You have: ") + ", ".join(i["displayName"] for i in lists))
        default = [i for i in lists if i.get("wellknownListName") == "defaultList"]
        return (default or lists)[0]

    def _open_tasks(self, todo_list):
        params = {"$filter": "status ne 'completed'", "$top": "100"}
        return self._g("GET", f"/me/todo/lists/{todo_list['id']}/tasks", params=params).get("value", [])

    def run(self, text, llm):
        command = ask_json(llm, TODO_SYSTEM.format(now=now(self.tz).strftime("%Y-%m-%d %A")), text)
        action = command.get("action")
        todo_list = self._list(command.get("list"))
        if action == "list":
            tasks = self._open_tasks(todo_list)
            if not tasks:
                return {"generated text": tr(f"V seznamu {todo_list['displayName']} nemáš žádné nesplněné úkoly.", f"No open tasks in {todo_list['displayName']}.")}
            lines = []
            for t in tasks:
                due = (t.get("dueDateTime") or {}).get("dateTime", "")[:10]
                lines.append(f"- {t['title']}" + (tr(f" (do {due})", f" (due {due})") if due else ""))
            return {"generated text": tr(f"Úkoly v {todo_list['displayName']} ({len(tasks)}):\n", f"Tasks in {todo_list['displayName']} ({len(tasks)}):\n") + "\n".join(lines)}
        if action == "add":
            title = str(command.get("title") or "").strip()
            if not title:
                raise AppError(tr("Chybí název úkolu.", "The task has no title."))
            body = {"title": title}
            if command.get("due"):
                body["dueDateTime"] = {"dateTime": parse_date(command["due"]).isoformat() + "T00:00:00", "timeZone": "UTC"}  # To Do keeps only the date
            if command.get("note"):
                body["body"] = {"content": command["note"], "contentType": "text"}
            self._g("POST", f"/me/todo/lists/{todo_list['id']}/tasks", json=body)
            due = tr(f" do {parse_date(command['due']):%d. %m. %Y}", f" due {parse_date(command['due']):%Y-%m-%d}") if command.get("due") else ""
            return {"generated text": tr(f"Přidán úkol do {todo_list['displayName']}: {title}{due}.", f"Task added to {todo_list['displayName']}: {title}{due}.")}
        if action == "complete":
            matches = [t for t in self._open_tasks(todo_list) if title_matches(command.get("title"), t["title"])]
            if not matches:
                raise AppError(tr(f"Nesplněný úkol „{command.get('title')}“ jsem nenašel.", f"I found no open task \"{command.get('title')}\"."))
            if len(matches) > 1:
                return {"generated text": tr("Takových úkolů je víc, upřesni který:\n", "Several tasks match, which one?\n") + "\n".join(f"- {t['title']}" for t in matches[:10]),
                        "needs clarification": True}
            self._g("PATCH", f"/me/todo/lists/{todo_list['id']}/tasks/{matches[0]['id']}", json={"status": "completed"})
            return {"generated text": f"Hotovo: {matches[0]['title']}."}
        raise AppError(tr(f"Neznámá akce To Do: {action}", f"Unknown To Do action: {action}"))
