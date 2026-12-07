"""Microsoft 365 through Microsoft Graph: OneDrive files and Microsoft To Do tasks.

Uses the same Microsoft sign-in as the Outlook calendar (ms_auth.py). JARVIS never deletes
or shares files and never deletes tasks.
"""
import os
import webbrowser
from urllib.parse import quote

from .calendars import title_matches
from .common import AppError, ask_json, now, parse_date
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
            raise AppError("Co mám na OneDrivu hledat?")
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
        return f"{item['name']} (v {where}, změněno {changed}{size})"

    def run(self, text, llm):
        command = ask_json(llm, ONEDRIVE_SYSTEM, text)
        action = command.get("action")
        if action == "recent":
            items = self._g("GET", "/me/drive/recent", params={"$top": "10"}).get("value", [])
            return {"generated text": "Naposledy použité soubory:\n" + "\n".join(f"- {self.describe(i)}" for i in items) if items else "Žádné nedávné soubory."}
        if action == "upload":
            return self.upload(command.get("path"), command.get("folder") or "")
        items = self.search(command.get("query"))
        if not items:
            raise AppError(f"Na OneDrivu jsem nenašel „{command.get('query')}“.")
        if action == "search":
            return {"generated text": f"Na OneDrivu jsem našel ({len(items)}):\n" + "\n".join(f"- {self.describe(i)}: {i.get('webUrl')}" for i in items),
                    "files": [{"name": i["name"], "url": i.get("webUrl")} for i in items]}
        item = items[0]
        if action == "open":
            webbrowser.open(item["webUrl"])
            return {"generated text": f"Otevírám {self.describe(item)} v prohlížeči.", "url": item["webUrl"]}
        if action == "download":
            if "file" not in item:
                raise AppError(f"{item['name']} je složka, stáhnout umím jen soubor.")
            return self.download(item)
        raise AppError(f"Neznámá akce OneDrivu: {action}")

    def download(self, item):
        import requests
        info = self._g("GET", f"/me/drive/items/{item['id']}", params={"$select": "id,name,@microsoft.graph.downloadUrl"})
        url = info.get("@microsoft.graph.downloadUrl")
        if not url:
            raise AppError("OneDrive nevrátil odkaz ke stažení.")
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
        return {"generated text": f"Staženo do {target}.", "path": target}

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
                        raise AppError(f"Nahrání na OneDrive selhalo: {response.text[:200]}")
                    offset = end + 1
                item = response.json()
        return {"generated text": f"Nahráno na OneDrive: {item.get('name', name)} ({_size(size)}).", "url": item.get("webUrl")}


class ToDo:
    def __init__(self, settings, tz):
        self.settings = settings
        self.tz = tz

    def _g(self, method, path, **kwargs):
        return graph(self.settings, method, path, **kwargs)

    def _list(self, name=None):
        lists = self._g("GET", "/me/todo/lists").get("value", [])
        if not lists:
            raise AppError("V Microsoft To Do nemáš žádný seznam úkolů.")
        if name:
            for item in lists:
                if title_matches(name, item["displayName"]):
                    return item
            raise AppError(f"Seznam úkolů „{name}“ v To Do není. Máš: " + ", ".join(i["displayName"] for i in lists))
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
                return {"generated text": f"V seznamu {todo_list['displayName']} nemáš žádné nesplněné úkoly."}
            lines = []
            for t in tasks:
                due = (t.get("dueDateTime") or {}).get("dateTime", "")[:10]
                lines.append(f"- {t['title']}" + (f" (do {due})" if due else ""))
            return {"generated text": f"Úkoly v {todo_list['displayName']} ({len(tasks)}):\n" + "\n".join(lines)}
        if action == "add":
            title = str(command.get("title") or "").strip()
            if not title:
                raise AppError("Chybí název úkolu.")
            body = {"title": title}
            if command.get("due"):
                body["dueDateTime"] = {"dateTime": parse_date(command["due"]).isoformat() + "T00:00:00", "timeZone": "UTC"}  # To Do keeps only the date
            if command.get("note"):
                body["body"] = {"content": command["note"], "contentType": "text"}
            self._g("POST", f"/me/todo/lists/{todo_list['id']}/tasks", json=body)
            due = f" do {parse_date(command['due']):%d. %m. %Y}" if command.get("due") else ""
            return {"generated text": f"Přidán úkol do {todo_list['displayName']}: {title}{due}."}
        if action == "complete":
            matches = [t for t in self._open_tasks(todo_list) if title_matches(command.get("title"), t["title"])]
            if not matches:
                raise AppError(f"Nesplněný úkol „{command.get('title')}“ jsem nenašel.")
            if len(matches) > 1:
                return {"generated text": "Takových úkolů je víc, upřesni který:\n" + "\n".join(f"- {t['title']}" for t in matches[:10]),
                        "needs clarification": True}
            self._g("PATCH", f"/me/todo/lists/{todo_list['id']}/tasks/{matches[0]['id']}", json={"status": "completed"})
            return {"generated text": f"Hotovo: {matches[0]['title']}."}
        raise AppError(f"Neznámá akce To Do: {action}")
