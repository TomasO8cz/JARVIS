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
from .common import AppError, ask_json, tr

FOLDER = "application/vnd.google-apps.folder"
DOC = "application/vnd.google-apps.document"
SHEET = "application/vnd.google-apps.spreadsheet"
SLIDES = "application/vnd.google-apps.presentation"
# Google files have no bytes of their own; download exports them to Office formats.
EXPORTS = {DOC: ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
           SHEET: ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
           SLIDES: ("application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx"),
           "application/vnd.google-apps.drawing": ("application/pdf", ".pdf")}
KIND_NAMES = {DOC: ("Dokument", "Doc"), SHEET: ("Tabulka", "Sheet"), SLIDES: ("Prezentace", "Slides"), FOLDER: ("Složka", "Folder")}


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
            raise AppError(tr("Jaký soubor na Google Disku?", "Which file on Google Drive?"))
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
            cs, en = what
            raise AppError(tr(f"{cs} „{name}“ jsem na Google Disku nenašel.", f"I couldn't find the {en} \"{name}\" on Google Drive."))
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
        kind = tr(*KIND_NAMES[f["mimeType"]]) if f["mimeType"] in KIND_NAMES else ""
        return f"{f['name']}" + (f" ({kind})" if kind else "") + tr(", změněno ", ", changed ") + f.get('modifiedTime', '')[:10]

    def run(self, text, llm):
        command = ask_json(llm, DRIVE_SYSTEM, text)
        action = command.get("action")
        if action == "recent":
            files = self.api("drive", "v3").files().list(
                q="trashed = false", orderBy="viewedByMeTime desc", pageSize=10,
                fields="files(id,name,mimeType,webViewLink,modifiedTime)").execute().get("files", [])
            return {"generated text": tr("Naposledy otevřené na Google Disku:\n", "Recently opened on Google Drive:\n") + "\n".join(f"- {self.describe(f)}" for f in files)}
        if action == "upload":
            return self.upload(command.get("path"), command.get("folder"))
        files = self.find(command.get("query"))
        if not files:
            raise AppError(tr(f"Na Google Disku jsem nenašel „{command.get('query')}“.", f"I found nothing for \"{command.get('query')}\" on Google Drive."))
        if action == "search":
            return {"generated text": f"Na Google Disku ({len(files)}):\n" + "\n".join(f"- {self.describe(f)}: {f.get('webViewLink')}" for f in files)}
        if action == "open":
            webbrowser.open(files[0]["webViewLink"])
            return {"generated text": tr(f"Otevírám {self.describe(files[0])}.", f"Opening {self.describe(files[0])}."), "url": files[0]["webViewLink"]}
        if action == "download":
            return self.download(files[0])
        raise AppError(tr(f"Neznámá akce Google Disku: {action}", f"Unknown Google Drive action: {action}"))

    def download(self, f):
        from googleapiclient.http import MediaIoBaseDownload
        files = self.api("drive", "v3").files()
        name = f["name"]
        if f["mimeType"] == FOLDER:
            raise AppError(tr("Stáhnout umím jen soubor, ne složku.", "I can download files only, not folders."))
        if f["mimeType"] in EXPORTS:
            mime, ext = EXPORTS[f["mimeType"]]
            request = files.export_media(fileId=f["id"], mimeType=mime)
            name += ext
        elif f["mimeType"].startswith("application/vnd.google-apps."):
            raise AppError(tr(f"Soubor typu {f['mimeType']} stáhnout neumím.", f"I can't download files of type {f['mimeType']}."))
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
        return {"generated text": tr(f"Staženo do {target}.", f"Downloaded to {target}."), "path": target}

    def upload(self, path, folder=None):
        from googleapiclient.http import MediaFileUpload
        path = os.path.expandvars(os.path.expanduser(str(path or "").strip('"')))
        if not path or not os.path.isfile(path):
            raise AppError(f"Soubor {path or '(bez cesty)'} na PC neexistuje.")
        body = {"name": os.path.basename(path)}
        where = tr("Můj disk", "My Drive")
        if folder:
            folders = self.find(folder, FOLDER, limit=1)
            if not folders:
                raise AppError(tr(f"Složku „{folder}“ na Google Disku jsem nenašel.", f"I couldn't find the folder \"{folder}\" on Google Drive."))
            body["parents"] = [folders[0]["id"]]
            where = folders[0]["name"]
        media = MediaFileUpload(path, mimetype=mimetypes.guess_type(path)[0] or "application/octet-stream", resumable=True)
        created = self.api("drive", "v3").files().create(body=body, media_body=media, fields="id,name,webViewLink").execute()
        return {"generated text": tr(f"Nahráno na Google Disk ({where}): {created['name']}.", f"Uploaded to Google Drive ({where}): {created['name']}."), "url": created.get("webViewLink")}


SHEETS_SYSTEM = """You work with the user's Google Sheets. Turn the request (Czech or English) into ONLY a JSON object:
{"action": "read" | "write" | "append" | "create",
 "file": spreadsheet name, "sheet": sheet (tab) name or null for the first one,
 "range": for read, e.g. "A1:F30", or null (whole sheet), "cell": for write, e.g. "B4",
 "value": for write (number, text, or a formula starting with "="),
 "values": for append: the new row as a list; for create: list of rows (first row = header), or []}
Numbers must be JSON numbers. For "create", "file" is the new spreadsheet's name."""

# Sheets parses written values like its UI ("00123" -> 123, "1/2" -> a date). Text that
# looks like a number or a date gets a leading apostrophe so it stays exactly as given.
LOOKS_PARSED = re.compile(r"^\s*([+-]?[\d\s.,/:%€$-]+|0\d+|\d{1,2}\.\s*\d{1,2}\.?(\s*\d{2,4})?|[A-Za-z]{3,9}\.? \d{1,4})\s*$")


def sheet_value(value):
    """A value from the LLM, ready for valueInputOption USER_ENTERED."""
    if not isinstance(value, str):
        return value
    if value.startswith("="):
        return value  # a formula, on purpose
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return value.strip()  # an ISO date the LLM was asked to give: let Sheets make it a date
    if re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?", value.strip()):
        return float(value) if "." in value else int(value)  # a plain number sent as text
    if LOOKS_PARSED.match(value) or value.startswith("'"):
        return "'" + value
    return value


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
        raise AppError(tr(f"List „{sheet}“ v tabulce není. Listy: ", f"The spreadsheet has no sheet \"{sheet}\". Sheets: ") + ", ".join(names))

    @staticmethod
    def _range(sheet, cells=None):
        quoted = "'" + sheet.replace("'", "''") + "'"
        return f"{quoted}!{cells}" if cells else quoted

    def run(self, text, llm):
        command = ask_json(llm, SHEETS_SYSTEM, text)
        action = command.get("action")
        values = self.api("sheets", "v4").spreadsheets().values()
        if action == "create":
            name = str(command.get("file") or "").strip() or tr("Nová tabulka", "New spreadsheet")
            created = self.api("sheets", "v4").spreadsheets().create(
                body={"properties": {"title": name}}, fields="spreadsheetId,spreadsheetUrl,sheets.properties.title").execute()
            rows = command.get("values") or []
            if rows and isinstance(rows, list) and all(isinstance(r, list) for r in rows):
                first = created["sheets"][0]["properties"]["title"]
                values.update(spreadsheetId=created["spreadsheetId"], range=self._range(first, "A1"),
                              valueInputOption="USER_ENTERED", body={"values": [[sheet_value(c) for c in r] for r in rows]}).execute()
            return {"generated text": tr(f"Vytvořena Google tabulka „{name}“ ({len(rows)} řádků): {created['spreadsheetUrl']}", f"Created the Google Sheet \"{name}\" ({len(rows)} rows): {created['spreadsheetUrl']}"),
                    "url": created["spreadsheetUrl"]}
        f = self.find_one(command.get("file"), SHEET, ("Tabulku", "spreadsheet"))
        sheet = self._sheet_name(f["id"], command.get("sheet"))
        if action == "read":
            cells = (command.get("range") or "").upper().replace("$", "") or None
            if cells and not A1.match(cells):
                raise AppError(tr(f"Neplatná oblast buněk: {cells}", f"Invalid cell range: {cells}"))
            rows = values.get(spreadsheetId=f["id"], range=self._range(sheet, cells)).execute().get("values", [])
            if not rows:
                return {"generated text": tr(f"List {sheet} v tabulce {f['name']} je prázdný.", f"Sheet {sheet} in {f['name']} is empty.")}
            shown = "\n".join("\t".join(str(c) for c in r) for r in rows[:60])
            more = tr(f"\n… a dalších {len(rows) - 60} řádků", f"\n… and {len(rows) - 60} more rows") if len(rows) > 60 else ""
            return {"generated text": tr(f"Google tabulka {f['name']}, list {sheet} ({len(rows)} řádků):\n{shown}{more}", f"Google Sheet {f['name']}, sheet {sheet} ({len(rows)} rows):\n{shown}{more}")}
        if action == "write":
            cell = str(command.get("cell") or "").upper().replace("$", "")
            if not re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]{0,6}", cell):
                raise AppError(tr(f"Neplatná buňka: {cell or '(žádná)'}", f"Invalid cell: {cell or '(none)'}"))
            if "value" not in command:
                raise AppError(tr("Co mám do buňky zapsat?", "What should I write into the cell?"))
            old = values.get(spreadsheetId=f["id"], range=self._range(sheet, cell)).execute().get("values", [[""]])
            result = values.update(spreadsheetId=f["id"], range=self._range(sheet, cell), valueInputOption="USER_ENTERED",
                                   body={"values": [[sheet_value(command["value"])]]}, includeValuesInResponse=True,
                                   responseValueRenderOption="FORMATTED_VALUE").execute()
            before = old[0][0] if old and old[0] else tr("prázdné", "empty")
            shown = ((result.get("updatedData") or {}).get("values") or [[command["value"]]])[0][0]  # what the cell shows now
            return {"generated text": tr(f"Zapsáno do {f['name']}, list {sheet}, {cell}: {shown} (předtím: {before}).", f"Written to {f['name']}, sheet {sheet}, {cell}: {shown} (before: {before}).")}
        if action == "append":
            row = command.get("values")
            if not isinstance(row, list) or not row:
                raise AppError(tr("Co má být v novém řádku?", "What should the new row contain?"))
            rows = row if all(isinstance(r, list) for r in row) else [row]
            rows = [[sheet_value(c) for c in r] for r in rows]
            result = values.append(spreadsheetId=f["id"], range=self._range(sheet), valueInputOption="USER_ENTERED",
                                   insertDataOption="INSERT_ROWS", body={"values": rows}).execute()
            where = (result.get("updates") or {}).get("updatedRange", sheet)
            return {"generated text": f"Přidáno do {f['name']} ({where}): " + "; ".join(", ".join(str(c).lstrip("'") for c in r) for r in rows)}
        raise AppError(tr(f"Neznámá akce Google Tabulek: {action}", f"Unknown Google Sheets action: {action}"))


DOCS_SYSTEM = """You work with the user's Google Docs. Turn the request (Czech or English) into ONLY a JSON object:
{"action": "create" | "read" | "append" | "open",
 "file": document name (for create: the new name), "content": for create/append, the full text to write
 (write it yourself in the user's language when they ask for a text, e.g. a letter or notes), or ""}
Content format: one paragraph per line; "# ", "## ", "### " start headings, "- " starts a bullet item; no other markup.
Do not repeat the document name as the first heading."""


def utf16(text):
    """Docs indexes count UTF-16 code units (an emoji outside the BMP counts as 2)."""
    return len(text.encode("utf-16-le")) // 2


def doc_requests(content, start, new_doc):
    """Requests that insert `content` at index `start` as real headings, lists and body
    paragraphs (named styles, not bold text), with space below body paragraphs."""
    lines = [line.rstrip() for line in str(content).replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    lines = [l for i, l in enumerate(lines) if l or (i and lines[i - 1])]  # at most one blank line in a row
    paragraphs = []
    for line in lines:
        kind = "NORMAL_TEXT"
        for marker, style in (("### ", "HEADING_3"), ("## ", "HEADING_2"), ("# ", "HEADING_1")):
            if line.startswith(marker):
                kind, line = style, line[len(marker):]
                break
        else:
            if line.startswith(("- ", "* ", "• ")):
                kind, line = "BULLET", line[2:]
        if not line.strip():  # blank lines only separated paragraphs; spacing comes from the style
            continue
        paragraphs.append((kind, line))
    if not paragraphs:
        return []
    text = "\n".join(line for _, line in paragraphs)
    # On append, start a new paragraph after the existing last one.
    requests = [{"insertText": {"location": {"index": start}, "text": text if new_doc else "\n" + text}}]
    position = start if new_doc else start + 1
    ranges = []
    for kind, line in paragraphs:
        end = position + utf16(line) + 1
        ranges.append((kind, position, end))
        position = end
    for kind, a, b in ranges:
        style = "NORMAL_TEXT" if kind == "BULLET" else kind
        requests.append({"updateParagraphStyle": {"range": {"startIndex": a, "endIndex": b},
                                                  "paragraphStyle": {"namedStyleType": style}, "fields": "namedStyleType"}})
    body = [(a, b) for kind, a, b in ranges if not kind.startswith("HEADING")]
    for a, b in body:  # inserted text takes the style of the text before it: no stray bold or italic
        requests.append({"updateTextStyle": {"range": {"startIndex": a, "endIndex": b}, "textStyle": {}, "fields": "bold,italic"}})
    i = 0
    while i < len(ranges):  # each run of bullet lines becomes one list
        if ranges[i][0] != "BULLET":
            i += 1
            continue
        j = i
        while j + 1 < len(ranges) and ranges[j + 1][0] == "BULLET":
            j += 1
        requests.append({"createParagraphBullets": {"range": {"startIndex": ranges[i][1], "endIndex": ranges[j][2]},
                                                    "bulletPreset": "BULLET_DISC_CIRCLE_SQUARE"}})
        i = j + 1
    for n, (kind, a, b) in enumerate(ranges):  # space last: a NORMAL_TEXT reset can clear it
        last_of_list = kind == "BULLET" and (n + 1 == len(ranges) or ranges[n + 1][0] != "BULLET")
        if kind == "NORMAL_TEXT" or last_of_list:
            requests.append({"updateParagraphStyle": {"range": {"startIndex": a, "endIndex": b},
                                                      "paragraphStyle": {"spaceBelow": {"magnitude": 8, "unit": "PT"}},
                                                      "fields": "spaceBelow"}})
    return requests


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
            name = str(command.get("file") or "").strip() or tr("Nový dokument", "New document")
            document = docs.create(body={"title": name}).execute()
            content = str(command.get("content") or "")
            requests = doc_requests(content, 1, new_doc=True)
            if requests:
                docs.batchUpdate(documentId=document["documentId"], body={
                    "requests": requests, "writeControl": {"requiredRevisionId": document["revisionId"]}}).execute()
            url = f"https://docs.google.com/document/d/{document['documentId']}/edit"
            return {"generated text": tr(f"Vytvořen Google dokument „{name}“ ({len(content)} znaků): {url}", f"Created the Google Doc \"{name}\" ({len(content)} characters): {url}"), "url": url}
        f = self.find_one(command.get("file"), DOC, ("Dokument", "document"))
        if action == "open":
            webbrowser.open(f["webViewLink"])
            return {"generated text": tr(f"Otevírám dokument {f['name']}.", f"Opening the document {f['name']}."), "url": f["webViewLink"]}
        if action == "read":
            body = self.text_of(docs.get(documentId=f["id"]).execute())
            if len(body) > 20000:
                body = body[:20000] + tr("\n… (zkráceno)", "\n… (shortened)")
            return {"generated text": f"Dokument {f['name']}:\n{body}"}
        if action == "append":
            content = str(command.get("content") or "")
            if not content:
                raise AppError(tr("Co mám do dokumentu připsat?", "What should I add to the document?"))
            # Read first, append before the body's final newline, and guard the write with the
            # revision: if the document changed in between, Google rejects it instead of
            # writing at a stale position.
            document = docs.get(documentId=f["id"], fields="revisionId,body.content(endIndex)").execute()
            end = document["body"]["content"][-1]["endIndex"] - 1
            docs.batchUpdate(documentId=f["id"], body={"requests": doc_requests(content, end, new_doc=False),
                                                       "writeControl": {"requiredRevisionId": document["revisionId"]}}).execute()
            return {"generated text": tr(f"Připsáno na konec dokumentu {f['name']} ({len(content)} znaků): {f['webViewLink']}", f"Added to the end of {f['name']} ({len(content)} characters): {f['webViewLink']}")}
        raise AppError(tr(f"Neznámá akce Google Dokumentů: {action}", f"Unknown Google Docs action: {action}"))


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
        f = self.find_one(command.get("file"), SLIDES, ("Prezentaci", "presentation"))
        if action == "open":
            webbrowser.open(f["webViewLink"])
            return {"generated text": tr(f"Otevírám prezentaci {f['name']}.", f"Opening the presentation {f['name']}."), "url": f["webViewLink"]}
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
            return {"generated text": tr(f"Prezentace {f['name']} ({len(lines)} snímků):\n", f"Presentation {f['name']} ({len(lines)} slides):\n") + "\n".join(lines)}
        raise AppError(tr(f"Neznámá akce Google Prezentací: {action}", f"Unknown Google Slides action: {action}"))

    def create(self, api, command):
        name = str(command.get("file") or "").strip() or tr("Nová prezentace", "New presentation")
        slides = [s for s in (command.get("slides") or []) if isinstance(s, dict)]
        presentation = api.create(body={"title": name}).execute()
        pid = presentation["presentationId"]
        requests = []
        # Slides never shrinks text: a slide with more than 6 bullets continues on the next one.
        split = []
        for slide in slides[:30]:
            bullets = [str(b).strip() for b in (slide.get("bullets") or []) if str(b).strip()]
            title = str(slide.get("title") or "").strip()
            chunks = [bullets[i:i + 6] for i in range(0, len(bullets), 6)] or [[]]
            for n, chunk in enumerate(chunks):
                split.append({"title": title + (tr(" (pokračování)", " (continued)") if n else ""), "bullets": chunk})
        slides = split
        # The new presentation starts with one title slide: fill in its title and subtitle.
        first = presentation.get("slides", [{}])[0]
        for element in first.get("pageElements", []):
            kind = ((element.get("shape") or {}).get("placeholder") or {}).get("type")
            if kind in ("CENTERED_TITLE", "TITLE"):
                requests.append({"insertText": {"objectId": element["objectId"], "text": name}})
            elif kind == "SUBTITLE":
                if command.get("subtitle"):
                    requests.append({"insertText": {"objectId": element["objectId"], "text": str(command["subtitle"])}})
                else:  # an empty placeholder shows "Click to add subtitle"
                    requests.append({"deleteObject": {"objectId": element["objectId"]}})
        for index, slide in enumerate(slides, start=1):
            sid, tid, bid = (f"jarvis_{uuid.uuid4().hex[:12]}" for _ in range(3))
            # Placeholders take the theme's fonts; a slide without bullets gets no empty body box.
            layout = "TITLE_AND_BODY" if slide["bullets"] else "TITLE_ONLY"
            mappings = [{"layoutPlaceholder": {"type": "TITLE", "index": 0}, "objectId": tid}]
            if slide["bullets"]:
                mappings.append({"layoutPlaceholder": {"type": "BODY", "index": 0}, "objectId": bid})
            requests.append({"createSlide": {"objectId": sid, "insertionIndex": index,
                                             "slideLayoutReference": {"predefinedLayout": layout},
                                             "placeholderIdMappings": mappings}})
            requests.append({"insertText": {"objectId": tid, "text": slide["title"] or name}})
            if slide["bullets"]:
                requests.append({"insertText": {"objectId": bid, "text": "\n".join(slide["bullets"])}})
        if requests:
            api.batchUpdate(presentationId=pid, body={"requests": requests,
                                                      "writeControl": {"requiredRevisionId": presentation["revisionId"]}}).execute()
        url = f"https://docs.google.com/presentation/d/{pid}/edit"
        return {"generated text": tr(f"Vytvořena Google prezentace „{name}“ ({len(slides) + 1} snímků): {url}", f"Created the Google Slides presentation \"{name}\" ({len(slides) + 1} slides): {url}"), "url": url}
