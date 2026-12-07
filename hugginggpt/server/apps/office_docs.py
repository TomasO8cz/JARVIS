"""Word and PowerPoint (the Microsoft counterparts of Google Docs and Slides): create,
read, add text, open. Files on the PC (python-docx, python-pptx) or on OneDrive (Microsoft
Graph, same sign-in as Outlook).

Safety: a new file never overwrites an existing one. Before text is added to a file on
the PC, a backup goes to `.jarvis-backup` next to it. A file on OneDrive is replaced only
if nobody changed it since JARVIS read it (eTag check), and OneDrive keeps its version
history, so every change can be undone there.
"""
import datetime as dt
import glob
import io
import os
import re
import shutil
import sys
import webbrowser
from urllib.parse import quote

import requests

from . import ms_auth
from .calendars import title_matches
from .common import AppError, ask_json, assistant_name, tr

WORD_SYSTEM = """You work with the user's Microsoft Word documents. Turn the request (Czech or English) into ONLY a JSON object:
{"action": "create" | "read" | "append" | "open",
 "file": document name (for create: the new name, without .docx), "location": "onedrive", "pc" or null if not said,
 "content": for create/append, the full text to write (write it yourself in the user's language when they ask for a text), or ""}
Content format: one paragraph per line; "# ", "## ", "### " start headings, "- " starts a bullet item; no other markup.
Do not repeat the document name as the first heading."""

POWERPOINT_SYSTEM = """You work with the user's Microsoft PowerPoint presentations. Turn the request (Czech or English) into ONLY a JSON object:
{"action": "create" | "read" | "open",
 "file": presentation name (for create: the new name, without .pptx), "location": "onedrive", "pc" or null if not said,
 "subtitle": subtitle of the title slide or "",
 "slides": for create, a list of {"title": str, "bullets": [str]} (write the content yourself in the user's language
 when they ask for a presentation about a topic; 3-10 slides, at most 6 short bullets each), or []}"""

MAX_TEXT = 20000


def _clean_name(name, fallback):
    name = re.sub(r'[<>:"/\\|?*]', "_", str(name or "").strip()) or fallback
    return os.path.splitext(name)[0] if name.lower().endswith((".docx", ".pptx")) else name


def _unique(path):
    base, ext = os.path.splitext(path)
    n = 1
    while os.path.exists(path):
        path, n = f"{base} ({n}){ext}", n + 1
    return path


def parse_content(content):
    """'# Title' / '- item' / text lines -> [(kind, text)], kind HEADING_1..3, BULLET or NORMAL."""
    result = []
    for line in str(content or "").replace("\r\n", "\n").split("\n"):
        line = line.rstrip()
        if not line.strip():
            continue
        kind = "NORMAL"
        for marker, style in (("### ", "HEADING_3"), ("## ", "HEADING_2"), ("# ", "HEADING_1")):
            if line.startswith(marker):
                kind, line = style, line[len(marker):]
                break
        else:
            if line.startswith(("- ", "* ", "• ")):
                kind, line = "BULLET", line[2:]
        result.append((kind, line.strip()))
    return result


def add_paragraphs(document, content):
    """Real Word styles (Heading 1-3, List Bullet), not bold or larger normal text."""
    styles = {"HEADING_1": "Heading 1", "HEADING_2": "Heading 2", "HEADING_3": "Heading 3",
              "BULLET": "List Bullet", "NORMAL": None}
    count = 0
    for kind, text in parse_content(content):
        if styles[kind]:
            try:
                document.add_paragraph(text, style=styles[kind])
            except KeyError:  # a template without that style
                document.add_paragraph(text)
        else:
            document.add_paragraph(text)
        count += 1
    return count


def docx_text(data):
    import docx
    document = docx.Document(io.BytesIO(data))
    parts = []
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = "".join(t.text or "" for t in child.iter() if t.tag.endswith("}t"))
            if text.strip():
                parts.append(text)
        elif tag == "tbl":
            for row in child.iter():
                if row.tag.endswith("}tr"):
                    cells = []
                    for cell in row.iterchildren():
                        if cell.tag.endswith("}tc"):
                            cells.append(" ".join("".join(t.text or "" for t in p.iter() if t.tag.endswith("}t"))
                                                  for p in cell.iter() if p.tag.endswith("}p")).strip())
                    parts.append("\t".join(cells))
    return "\n".join(parts)


def pptx_text(data):
    import pptx
    presentation = pptx.Presentation(io.BytesIO(data))
    lines = []
    for number, slide in enumerate(presentation.slides, start=1):
        texts = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                texts.append(shape.text_frame.text.strip().replace("\n", " / "))
        lines.append(f"{number}. " + " | ".join(texts))
    return lines


def build_pptx(name, subtitle, slides):
    """A presentation from the default template: placeholders take the theme's fonts, a slide
    without bullets has no empty body box, and more than 6 bullets continue on the next slide."""
    import pptx
    presentation = pptx.Presentation()
    title_slide = presentation.slides.add_slide(presentation.slide_layouts[0])
    title_slide.shapes.title.text = name
    subtitle_box = title_slide.placeholders[1]
    if subtitle:
        subtitle_box.text = subtitle
    else:  # an empty placeholder shows "Click to add subtitle"
        subtitle_box.element.getparent().remove(subtitle_box.element)
    count = 1
    for slide in slides[:30]:
        if not isinstance(slide, dict):
            continue
        title = str(slide.get("title") or "").strip() or name
        bullets = [str(b).strip() for b in (slide.get("bullets") or []) if str(b).strip()]
        chunks = [bullets[i:i + 6] for i in range(0, len(bullets), 6)] or [[]]
        for n, chunk in enumerate(chunks):
            layout = presentation.slide_layouts[1 if chunk else 5]  # Title and Content / Title Only
            page = presentation.slides.add_slide(layout)
            page.shapes.title.text = title + (tr(" (pokračování)", " (continued)") if n else "")
            if chunk:
                frame = page.placeholders[1].text_frame
                frame.text = chunk[0]
                for bullet in chunk[1:]:
                    frame.add_paragraph().text = bullet
            count += 1
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue(), count


class OfficeFiles:
    """Finds, reads and saves .docx/.pptx files on the PC or OneDrive."""

    def __init__(self, settings):
        self.settings = settings
        office = settings.get("office") or {}
        home = os.path.expanduser("~")
        default = [os.path.join(home, d) for d in ("Documents", "Dokumenty", "Desktop", "Plocha", "Downloads")]
        if os.environ.get("OneDrive"):
            default.append(os.environ["OneDrive"])
        excel_folders = (settings.get("excel") or {}).get("folders")
        self.folders = [os.path.expandvars(os.path.expanduser(f)) for f in (office.get("folders") or excel_folders or default)]
        self.save_folder = os.path.expandvars(os.path.expanduser(office.get("save_folder") or os.path.join(home, "Documents", assistant_name())))
        self.onedrive_folder = office.get("onedrive_folder") or assistant_name()
        self.microsoft = bool((settings.get("microsoft") or {}).get("client_id"))

    def where(self, location):
        if location == "onedrive":
            if not self.microsoft:
                raise AppError(tr("OneDrive není připojený (apps.microsoft.client_id).", "OneDrive is not connected (apps.microsoft.client_id)."))
            return "onedrive"
        if location == "pc":
            return "pc"
        return "onedrive" if self.microsoft else "pc"

    # --- find -------------------------------------------------------------------------
    def find_local(self, name, ext):
        path = os.path.expandvars(os.path.expanduser(str(name or "").strip().strip('"')))
        if os.path.isabs(path) and os.path.isfile(path):
            return path
        wanted = os.path.splitext(os.path.basename(path))[0]
        hits = []
        for folder in self.folders + [self.save_folder]:
            if os.path.isdir(folder):
                for depth in ("*", "*/*", "*/*/*", "*/*/*/*"):
                    hits += [p for p in glob.glob(os.path.join(folder, depth + ext))
                             if ".jarvis-backup" not in p and not os.path.basename(p).startswith("~$")]
        hits = sorted(set(hits), key=os.path.getmtime, reverse=True)
        exact = [p for p in hits if os.path.splitext(os.path.basename(p))[0].casefold() == wanted.casefold()]
        close = [p for p in hits if title_matches(wanted, os.path.splitext(os.path.basename(p))[0])]
        return (exact or close or [None])[0]

    def find_onedrive(self, name, ext):
        wanted = os.path.splitext(os.path.basename(str(name or "")))[0]
        q = quote(wanted.replace("'", "''"))
        items = ms_auth.graph(self.settings, "GET", f"/me/drive/root/search(q='{q}')", params={"$top": "25"}).get("value", [])
        items = [i for i in items if "file" in i and i["name"].lower().endswith(ext)]
        items.sort(key=lambda i: str(i.get("lastModifiedDateTime")), reverse=True)
        exact = [i for i in items if os.path.splitext(i["name"])[0].casefold() == wanted.casefold()]
        close = [i for i in items if title_matches(wanted, os.path.splitext(i["name"])[0])]
        return (exact or close or [None])[0]

    def find(self, name, ext, location):
        """('pc', path) or ('onedrive', item); the PC first unless OneDrive was named."""
        if not str(name or "").strip():
            raise AppError(tr("Který soubor?", "Which file?"))
        if location != "onedrive":
            path = self.find_local(name, ext)
            if path:
                return "pc", path
        if self.microsoft and location != "pc":
            item = self.find_onedrive(name, ext)
            if item:
                return "onedrive", item
        raise AppError(tr(f"Soubor „{name}“ ({ext}) jsem nenašel.", f"I couldn't find \"{name}\" ({ext})."))

    # --- bytes ------------------------------------------------------------------------
    def read_bytes(self, place, ref):
        if place == "pc":
            with open(ref, "rb") as f:
                return f.read(), None
        info = ms_auth.graph(self.settings, "GET", f"/me/drive/items/{ref['id']}",
                             params={"$select": "id,name,eTag,webUrl,@microsoft.graph.downloadUrl"})
        response = requests.get(info["@microsoft.graph.downloadUrl"], timeout=60)
        response.raise_for_status()
        return response.content, info.get("eTag")

    def save_new(self, place, filename, data):
        """Save a new file; never overwrite. Returns (where it is, link or path)."""
        if place == "pc":
            os.makedirs(self.save_folder, exist_ok=True)
            path = _unique(os.path.join(self.save_folder, filename))
            with open(path, "wb") as f:
                f.write(data)
            return path, path
        target = "/".join(p for p in [self.onedrive_folder.strip("/"), filename] if p)
        item = ms_auth.graph(self.settings, "PUT", f"/me/drive/root:/{quote(target)}:/content",
                             params={"@microsoft.graph.conflictBehavior": "rename"}, data=data,
                             headers={"Content-Type": "application/octet-stream"})
        return f"OneDrive: {item.get('name', filename)}", item.get("webUrl")

    def replace(self, place, ref, data, etag):
        """Write a changed file back. PC: backup first. OneDrive: only if unchanged since read."""
        if place == "pc":
            backup_dir = os.path.join(os.path.dirname(ref), ".jarvis-backup")
            os.makedirs(backup_dir, exist_ok=True)
            backup = os.path.join(backup_dir, f"{dt.datetime.now():%Y%m%d-%H%M%S-%f}-{os.path.basename(ref)}")
            shutil.copy2(ref, backup)
            try:
                with open(ref, "wb") as f:
                    f.write(data)
            except PermissionError:
                raise AppError(tr(f"Soubor {os.path.basename(ref)} je otevřený. Zavři ho a zkus to znovu.",
                                  f"{os.path.basename(ref)} is open. Close it and try again."))
            return backup
        headers = {"Authorization": "Bearer " + ms_auth.access_token(self.settings), "Content-Type": "application/octet-stream"}
        if etag:
            headers["If-Match"] = etag
        response = requests.put(f"{ms_auth.GRAPH}/me/drive/items/{ref['id']}/content", data=data, headers=headers, timeout=120)
        if response.status_code == 412:
            raise AppError(tr("Soubor se mezitím na OneDrivu změnil (možná je otevřený ve Wordu). Nic jsem nepřepsal, zkus to znovu.",
                              "The file changed on OneDrive in the meantime (maybe it is open in Word). I overwrote nothing; try again."))
        if response.status_code >= 400:
            raise AppError(tr(f"OneDrive odmítl uložení ({response.status_code}).", f"OneDrive refused the save ({response.status_code})."))
        return None

    @staticmethod
    def open(place, ref):
        if place == "onedrive":
            webbrowser.open(ref["webUrl"])
        elif sys.platform == "win32":
            os.startfile(ref)
        else:
            raise AppError(tr("Otevření souboru funguje jen ve Windows.", "Opening files works on Windows only."))


class Word:
    def __init__(self, settings):
        self.files = OfficeFiles(settings)

    def run(self, text, llm):
        import docx
        command = ask_json(llm, WORD_SYSTEM, text)
        action = command.get("action")
        if action == "create":
            name = _clean_name(command.get("file"), tr("Nový dokument", "New document"))
            document = docx.Document()
            paragraphs = add_paragraphs(document, command.get("content"))
            buffer = io.BytesIO()
            document.save(buffer)
            where, link = self.files.save_new(self.files.where(command.get("location")), name + ".docx", buffer.getvalue())
            return {"generated text": tr(f"Vytvořen dokument Word „{name}“ ({paragraphs} odstavců): {link}",
                                         f"Created the Word document \"{name}\" ({paragraphs} paragraphs): {link}"), "path": link}
        place, ref = self.files.find(command.get("file"), ".docx", command.get("location"))
        label = ref if place == "pc" else f"OneDrive: {ref['name']}"
        if action == "open":
            self.files.open(place, ref)
            return {"generated text": tr(f"Otevírám {label}.", f"Opening {label}.")}
        data, etag = self.files.read_bytes(place, ref)
        if action == "read":
            body = docx_text(data)
            if len(body) > MAX_TEXT:
                body = body[:MAX_TEXT] + tr("\n… (zkráceno)", "\n… (shortened)")
            return {"generated text": f"{label}:\n{body}"}
        if action == "append":
            if not parse_content(command.get("content")):
                raise AppError(tr("Co mám do dokumentu připsat?", "What should I add to the document?"))
            document = docx.Document(io.BytesIO(data))
            count = add_paragraphs(document, command.get("content"))
            buffer = io.BytesIO()
            document.save(buffer)
            backup = self.files.replace(place, ref, buffer.getvalue(), etag)
            note = tr(f" Záloha: {backup}", f" Backup: {backup}") if backup else tr(" (předchozí verze je v historii verzí OneDrivu)", " (the previous version is in the OneDrive version history)")
            return {"generated text": tr(f"Připsáno na konec {label}: {count} odstavců.{note}", f"Added to the end of {label}: {count} paragraphs.{note}")}
        raise AppError(tr(f"Neznámá akce Wordu: {action}", f"Unknown Word action: {action}"))


class PowerPoint:
    def __init__(self, settings):
        self.files = OfficeFiles(settings)

    def run(self, text, llm):
        command = ask_json(llm, POWERPOINT_SYSTEM, text)
        action = command.get("action")
        if action == "create":
            name = _clean_name(command.get("file"), tr("Nová prezentace", "New presentation"))
            data, count = build_pptx(name, str(command.get("subtitle") or "").strip(), command.get("slides") or [])
            where, link = self.files.save_new(self.files.where(command.get("location")), name + ".pptx", data)
            return {"generated text": tr(f"Vytvořena prezentace PowerPoint „{name}“ ({count} snímků): {link}",
                                         f"Created the PowerPoint presentation \"{name}\" ({count} slides): {link}"), "path": link}
        place, ref = self.files.find(command.get("file"), ".pptx", command.get("location"))
        label = ref if place == "pc" else f"OneDrive: {ref['name']}"
        if action == "open":
            self.files.open(place, ref)
            return {"generated text": tr(f"Otevírám {label}.", f"Opening {label}.")}
        if action == "read":
            data, _ = self.files.read_bytes(place, ref)
            lines = pptx_text(data)
            return {"generated text": tr(f"{label} ({len(lines)} snímků):\n", f"{label} ({len(lines)} slides):\n") + "\n".join(lines)}
        raise AppError(tr(f"Neznámá akce PowerPointu: {action}", f"Unknown PowerPoint action: {action}"))
