"""Google Workspace: Drive, Sheets, Docs and Slides, with the same Google sign-in as Gmail
and Google Calendar (google_auth.py).

JARVIS never deletes or shares files. Writing into an existing Sheet or Doc is reported
with the previous value / position, and Google keeps a version history of every file
(File > Version history), so any change can be undone there.
"""
import io
import mimetypes
import os
import re
import uuid
import webbrowser

from . import google_auth
from .calendars import title_matches
from .common import AppError, ask_json

FOLDER = "application/vnd.google-apps.folder"
DOC = "application/vnd.google-apps.document"
SHEET = "application/vnd.google-apps.spreadsheet"
SLIDES = "application/vnd.google-apps.presentation"
# Google files have no bytes of their own; download exports them to Office formats.
EXPORTS = {DOC: ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
           SHEET: ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
           SLIDES: ("application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx"),
           "application/vnd.google-apps.drawing": ("application/pdf", ".pdf")}
KIND_NAMES = {DOC: "Dokument", SHEET: "Tabulka", SLIDES: "Prezentace", FOLDER: "Složka"}


def _q(text):
    return str(text).replace("\\", "\\\\").replace("'", "\\'")


class _Google:
    def __init__(self, settings):
        self.settings = settings

    def api(self, name, version):
        return google_auth.service(self.settings, name, version)

    def find(self, name, mime=None, limit=10):
        """Files whose name contains the words, newest first; exact names first."""
        if not str(name or "").strip():
            raise AppError("Jaký soubor na Google Disku?")
        base = os.path.splitext(str(name).strip())[0] if mime else str(name).strip()
        q = f"name contains '{_q(base)}' and trashed = false"
        if mime:
            q += f" and mimeType = '{mime}'"
        files = self.api("drive", "v3").files().list(
            q=q, orderBy="modifiedTime desc", pageSize=25, spaces="drive",
            fields="files(id,name,mimeType,webViewLink,modifiedTime,size)").execute().get("files", [])
        if not files:  # "contains" matches whole words only: try a looser match on recent files
            q = "trashed = false" + (f" and mimeType = '{mime}'" if mime else "")
            files = [f for f in self.api("drive", "v3").files().list(
                q=q, orderBy="modifiedTime desc", pageSize=100,
                fields="files(id,name,mimeType,webViewLink,modifiedTime,size)").execute().get("files", [])
                if title_matches(base, os.path.splitext(f["name"])[0])]
        exact = [f for f in files if os.path.splitext(f["name"])[0].casefold() == base.casefold() or f["name"].casefold() == base.casefold()]
        return (exact + [f for f in files if f not in exact])[:limit]

    def find_one(self, name, mime, what):
        files = self.find(name, mime, limit=1)
        if not files:
            raise AppError(f"{what} „{name}“ jsem na Google Disku nenašel.")
        return files[0]


DRIVE_SYSTEM = """You work with the user's Google Drive. Turn the request (Czech or English) into ONLY a JSON object:
{"action": "search" | "recent" | "open" | "download" | "upload",
 "query": file name words, or "", "path": local file path for upload, or "", "folder": Drive folder name for upload, or ""}
"open" opens the file in the browser. "download" saves it to the PC's Downloads folder (Google files as Office files)."""


class GoogleDrive(_Google):
    def __init__(self, settings):
        super().__init__(settings)
        self.download_dir = (settings.get("google") or {}).get("download_dir") or os.path.join(os.path.expanduser("~"), "Downloads")

    @staticmethod
    def describe(f):
        kind = KIND_NAMES.get(f["mimeType"], "")
        return f"{f['name']}" + (f" ({kind})" if kind else "") + f", změněno {f.get('modifiedTime', '')[:10]}"

    def run(self, text, llm):
        command = ask_json(llm, DRIVE_SYSTEM, text)
        action = command.get("action")
        if action == "recent":
            files = self.api("drive", "v3").files().list(
                q="trashed = false", orderBy="viewedByMeTime desc", pageSize=10,
                fields="files(id,name,mimeType,webViewLink,modifiedTime)").execute().get("files", [])
            return {"generated text": "Naposledy otevřené na Google Disku:\n" + "\n".join(f"- {self.describe(f)}" for f in files)}
        if action == "upload":
            return self.upload(command.get("path"), command.get("folder"))
        files = self.find(command.get("query"))
        if not files:
            raise AppError(f"Na Google Disku jsem nenašel „{command.get('query')}“.")
        if action == "search":
            return {"generated text": f"Na Google Disku ({len(files)}):\n" + "\n".join(f"- {self.describe(f)}: {f.get('webViewLink')}" for f in files)}
        if action == "open":
            webbrowser.open(files[0]["webViewLink"])
            return {"generated text": f"Otevírám {self.describe(files[0])}.", "url": files[0]["webViewLink"]}
        if action == "download":
            return self.download(files[0])
        raise AppError(f"Neznámá akce Google Disku: {action}")

    def download(self, f):
        from googleapiclient.http import MediaIoBaseDownload
        files = self.api("drive", "v3").files()
        name = f["name"]
        if f["mimeType"] == FOLDER:
            raise AppError("Stáhnout umím jen soubor, ne složku.")
        if f["mimeType"] in EXPORTS:
            mime, ext = EXPORTS[f["mimeType"]]
            request = files.export_media(fileId=f["id"], mimeType=mime)
            name += ext
        elif f["mimeType"].startswith("application/vnd.google-apps."):
            raise AppError(f"Soubor typu {f['mimeType']} stáhnout neumím.")
        else:
            request = files.get_media(fileId=f["id"])
        os.makedirs(self.download_dir, exist_ok=True)
        target = os.path.join(self.download_dir, re.sub(r'[<>:"/\\|?*]', "_", name))
        base, ext = os.path.splitext(target)
        n = 1
        while os.path.exists(target):  # never overwrite a file on the PC
            target, n = f"{base} ({n}){ext}", n + 1
        buffer = io.FileIO(target, "wb")
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        buffer.close()
        return {"generated text": f"Staženo do {target}.", "path": target}

    def upload(self, path, folder=None):
        from googleapiclient.http import MediaFileUpload
        path = os.path.expandvars(os.path.expanduser(str(path or "").strip('"')))
        if not path or not os.path.isfile(path):
            raise AppError(f"Soubor {path or '(bez cesty)'} na PC neexistuje.")
        body = {"name": os.path.basename(path)}
        where = "Můj disk"
        if folder:
            folders = self.find(folder, FOLDER, limit=1)
            if not folders:
                raise AppError(f"Složku „{folder}“ na Google Disku jsem nenašel.")
            body["parents"] = [folders[0]["id"]]
            where = folders[0]["name"]
        media = MediaFileUpload(path, mimetype=mimetypes.guess_type(path)[0] or "application/octet-stream", resumable=True)
        created = self.api("drive", "v3").files().create(body=body, media_body=media, fields="id,name,webViewLink").execute()
        return {"generated text": f"Nahráno na Google Disk ({where}): {created['name']}.", "url": created.get("webViewLink")}


SHEETS_SYSTEM = """You work with the user's Google Sheets. Turn the request (Czech or English) into ONLY a JSON object:
{"action": "read" | "write" | "append" | "create",
 "file": spreadsheet name, "sheet": sheet (tab) name or null for the first one,
 "range": for read, e.g. "A1:F30", or null (whole sheet), "cell": for write, e.g. "B4",
 "value": for write (number, text, or a formula starting with "="),
 "values": for append: the new row as a list; for create: list of rows (first row = header), or []}
Numbers must be JSON numbers. For "create", "file" is the new spreadsheet's name."""

A1 = re.compile(r"^[A-Z]{1,3}[0-9]{0,7}(:[A-Z]{1,3}[0-9]{0,7})?$")


class GoogleSheets(_Google):
    def _sheet_name(self, spreadsheet_id, sheet):
        meta = self.api("sheets", "v4").spreadsheets().get(spreadsheetId=spreadsheet_id, fields="sheets.properties.title").execute()
        names = [s["properties"]["title"] for s in meta.get("sheets", [])]
        if not sheet:
            return names[0]
        for name in names:
            if title_matches(sheet, name):
                return name
        raise AppError(f"List „{sheet}“ v tabulce není. Listy: " + ", ".join(names))

    @staticmethod
    def _range(sheet, cells=None):
        quoted = "'" + sheet.replace("'", "''") + "'"
        return f"{quoted}!{cells}" if cells else quoted

    def run(self, text, llm):
        command = ask_json(llm, SHEETS_SYSTEM, text)
        action = command.get("action")
        values = self.api("sheets", "v4").spreadsheets().values()
        if action == "create":
            name = str(command.get("file") or "").strip() or "Nová tabulka"
            created = self.api("sheets", "v4").spreadsheets().create(
                body={"properties": {"title": name}}, fields="spreadsheetId,spreadsheetUrl,sheets.properties.title").execute()
            rows = command.get("values") or []
            if rows and isinstance(rows, list) and all(isinstance(r, list) for r in rows):
                first = created["sheets"][0]["properties"]["title"]
                values.update(spreadsheetId=created["spreadsheetId"], range=self._range(first, "A1"),
                              valueInputOption="USER_ENTERED", body={"values": rows}).execute()
            return {"generated text": f"Vytvořena Google tabulka „{name}“ ({len(rows)} řádků): {created['spreadsheetUrl']}",
                    "url": created["spreadsheetUrl"]}
        f = self.find_one(command.get("file"), SHEET, "Tabulku")
        sheet = self._sheet_name(f["id"], command.get("sheet"))
        if action == "read":
            cells = (command.get("range") or "").upper().replace("$", "") or None
            if cells and not A1.match(cells):
                raise AppError(f"Neplatná oblast buněk: {cells}")
            rows = values.get(spreadsheetId=f["id"], range=self._range(sheet, cells)).execute().get("values", [])
            if not rows:
                return {"generated text": f"List {sheet} v tabulce {f['name']} je prázdný."}
            shown = "\n".join("\t".join(str(c) for c in r) for r in rows[:60])
            more = f"\n… a dalších {len(rows) - 60} řádků" if len(rows) > 60 else ""
            return {"generated text": f"Google tabulka {f['name']}, list {sheet} ({len(rows)} řádků):\n{shown}{more}"}
        if action == "write":
            cell = str(command.get("cell") or "").upper().replace("$", "")
            if not re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]{0,6}", cell):
                raise AppError(f"Neplatná buňka: {cell or '(žádná)'}")
            if "value" not in command:
                raise AppError("Co mám do buňky zapsat?")
            old = values.get(spreadsheetId=f["id"], range=self._range(sheet, cell)).execute().get("values", [[""]])
            values.update(spreadsheetId=f["id"], range=self._range(sheet, cell), valueInputOption="USER_ENTERED",
                          body={"values": [[command["value"]]]}).execute()
            before = old[0][0] if old and old[0] else "prázdné"
            return {"generated text": f"Zapsáno do {f['name']}, list {sheet}, {cell}: {command['value']} (předtím: {before})."}
        if action == "append":
            row = command.get("values")
            if not isinstance(row, list) or not row:
                raise AppError("Co má být v novém řádku?")
            if all(isinstance(r, list) for r in row):
                rows = row
            else:
                rows = [row]
            result = values.append(spreadsheetId=f["id"], range=self._range(sheet), valueInputOption="USER_ENTERED",
                                   insertDataOption="INSERT_ROWS", body={"values": rows}).execute()
            where = (result.get("updates") or {}).get("updatedRange", sheet)
            return {"generated text": f"Přidáno do {f['name']} ({where}): " + "; ".join(", ".join(str(c) for c in r) for r in rows)}
        raise AppError(f"Neznámá akce Google Tabulek: {action}")


DOCS_SYSTEM = """You work with the user's Google Docs. Turn the request (Czech or English) into ONLY a JSON object:
{"action": "create" | "read" | "append" | "open",
 "file": document name (for create: the new name), "content": for create/append, the full text to write
 (write it yourself in the user's language when they ask for a text, e.g. a letter or notes; plain text, paragraphs separated by blank lines), or ""}"""


class GoogleDocs(_Google):
    @staticmethod
    def text_of(document):
        parts = []
        for block in document.get("body", {}).get("content", []):
            for element in (block.get("paragraph") or {}).get("elements", []):
                parts.append((element.get("textRun") or {}).get("content", ""))
            if "table" in block:
                for row in block["table"].get("tableRows", []):
                    cells = []
                    for cell in row.get("tableCells", []):
                        cells.append("".join(e.get("textRun", {}).get("content", "") for c in cell.get("content", [])
                                             for e in (c.get("paragraph") or {}).get("elements", [])).strip())
                    parts.append("\t".join(cells) + "\n")
        return "".join(parts)

    def run(self, text, llm):
        command = ask_json(llm, DOCS_SYSTEM, text)
        action = command.get("action")
        docs = self.api("docs", "v1").documents()
        if action == "create":
            name = str(command.get("file") or "").strip() or "Nový dokument"
            document = docs.create(body={"title": name}).execute()
            content = str(command.get("content") or "")
            if content:
                docs.batchUpdate(documentId=document["documentId"],
                                 body={"requests": [{"insertText": {"location": {"index": 1}, "text": content}}]}).execute()
            url = f"https://docs.google.com/document/d/{document['documentId']}/edit"
            return {"generated text": f"Vytvořen Google dokument „{name}“ ({len(content)} znaků): {url}", "url": url}
        f = self.find_one(command.get("file"), DOC, "Dokument")
        if action == "open":
            webbrowser.open(f["webViewLink"])
            return {"generated text": f"Otevírám dokument {f['name']}.", "url": f["webViewLink"]}
        if action == "read":
            body = self.text_of(docs.get(documentId=f["id"]).execute())
            if len(body) > 20000:
                body = body[:20000] + "\n… (zkráceno)"
            return {"generated text": f"Dokument {f['name']}:\n{body}"}
        if action == "append":
            content = str(command.get("content") or "")
            if not content:
                raise AppError("Co mám do dokumentu připsat?")
            docs.batchUpdate(documentId=f["id"], body={"requests": [
                {"insertText": {"endOfSegmentLocation": {}, "text": "\n" + content}}]}).execute()
            return {"generated text": f"Připsáno na konec dokumentu {f['name']} ({len(content)} znaků): {f['webViewLink']}"}
        raise AppError(f"Neznámá akce Google Dokumentů: {action}")


SLIDES_SYSTEM = """You work with the user's Google Slides. Turn the request (Czech or English) into ONLY a JSON object:
{"action": "create" | "read" | "open",
 "file": presentation name (for create: the new name), "subtitle": subtitle of the title slide or "",
 "slides": for create, a list of {"title": str, "bullets": [str]} (write the content yourself in the user's language
 when they ask for a presentation about a topic; 3-10 slides, at most 6 short bullets each), or []}"""


class GoogleSlides(_Google):
    def run(self, text, llm):
        command = ask_json(llm, SLIDES_SYSTEM, text)
        action = command.get("action")
        api = self.api("slides", "v1").presentations()
        if action == "create":
            return self.create(api, command)
        f = self.find_one(command.get("file"), SLIDES, "Prezentaci")
        if action == "open":
            webbrowser.open(f["webViewLink"])
            return {"generated text": f"Otevírám prezentaci {f['name']}.", "url": f["webViewLink"]}
        if action == "read":
            presentation = api.get(presentationId=f["id"]).execute()
            lines = []
            for number, slide in enumerate(presentation.get("slides", []), start=1):
                texts = []
                for element in slide.get("pageElements", []):
                    content = ((element.get("shape") or {}).get("text") or {}).get("textElements", [])
                    t = "".join((e.get("textRun") or {}).get("content", "") for e in content).strip()
                    if t:
                        texts.append(t.replace("\n", " / "))
                lines.append(f"{number}. " + " | ".join(texts))
            return {"generated text": f"Prezentace {f['name']} ({len(lines)} snímků):\n" + "\n".join(lines)}
        raise AppError(f"Neznámá akce Google Prezentací: {action}")

    def create(self, api, command):
        name = str(command.get("file") or "").strip() or "Nová prezentace"
        slides = [s for s in (command.get("slides") or []) if isinstance(s, dict)]
        presentation = api.create(body={"title": name}).execute()
        pid = presentation["presentationId"]
        requests = []
        # The new presentation starts with one title slide: fill in its title and subtitle.
        first = presentation.get("slides", [{}])[0]
        for element in first.get("pageElements", []):
            kind = ((element.get("shape") or {}).get("placeholder") or {}).get("type")
            if kind in ("CENTERED_TITLE", "TITLE"):
                requests.append({"insertText": {"objectId": element["objectId"], "text": name}})
            elif kind == "SUBTITLE" and command.get("subtitle"):
                requests.append({"insertText": {"objectId": element["objectId"], "text": str(command["subtitle"])}})
        for index, slide in enumerate(slides[:30], start=1):
            sid, tid, bid = (f"jarvis_{uuid.uuid4().hex[:12]}" for _ in range(3))
            requests.append({"createSlide": {"objectId": sid, "insertionIndex": index,
                                             "slideLayoutReference": {"predefinedLayout": "TITLE_AND_BODY"},
                                             "placeholderIdMappings": [
                                                 {"layoutPlaceholder": {"type": "TITLE"}, "objectId": tid},
                                                 {"layoutPlaceholder": {"type": "BODY"}, "objectId": bid}]}})
            if slide.get("title"):
                requests.append({"insertText": {"objectId": tid, "text": str(slide["title"])}})
            bullets = [str(b) for b in (slide.get("bullets") or []) if str(b).strip()]
            if bullets:
                requests.append({"insertText": {"objectId": bid, "text": "\n".join(bullets)}})
        if requests:
            api.batchUpdate(presentationId=pid, body={"requests": requests}).execute()
        url = f"https://docs.google.com/presentation/d/{pid}/edit"
        return {"generated text": f"Vytvořena Google prezentace „{name}“ ({len(slides) + 1} snímků): {url}", "url": url}
