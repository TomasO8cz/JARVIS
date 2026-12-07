"""iCloud Photos and iCloud Drive through the folders of the official "iCloud for Windows" app,
or on a Mac natively: the Photos library (~/Pictures/Photos Library.photoslibrary, read through a
copy of its database) and iCloud Drive (~/Library/Mobile Documents/com~apple~CloudDocs).

iCloud for Windows (Microsoft Store) syncs the iPhone's photos to
%USERPROFILE%\\Pictures\\iCloud Photos and iCloud Drive to %USERPROFILE%\\iCloudDrive.
JARVIS only works with those folders, so the Apple ID is never used by JARVIS itself.

Files there may be "online only" (a cloud icon in Explorer). Listing and searching use only
names and dates, which does not download anything; a photo is downloaded only when JARVIS
shows it or a file is opened. JARVIS never deletes or moves anything in iCloud.
"""
import datetime as dt
import hashlib
import os
import shutil
import sqlite3
import sys

import jarvis_platform as plat

from .calendars import _fold
from .common import AppError, ask_json, assistant_name, describe_when, now, parse_datetime, tr

PHOTO_EXT = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".gif", ".webp", ".dng"}
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".hevc"}


def _home():
    return os.environ.get("USERPROFILE") or os.path.expanduser("~")


def photos_folder(settings):
    icloud = settings.get("icloud") or {}
    if icloud.get("photos_folder"):
        path = os.path.expandvars(os.path.expanduser(icloud["photos_folder"]))
        if os.path.isdir(path):
            return path
        raise AppError(tr(f"Složka iCloud Fotek {path} neexistuje (apps.icloud.photos_folder).",
                          f"The iCloud Photos folder {path} does not exist (apps.icloud.photos_folder)."))
    if plat.is_mac():
        library = mac_photos_library(settings)
        if library and os.path.isdir(os.path.join(library, "originals")):
            return os.path.join(library, "originals")
        raise AppError(tr("Nenašel jsem knihovnu Fotek. Otevři na Macu Fotky, zapni Nastavení → iCloud → Fotky na iCloudu "
                          "a povol Terminálu Plný přístup k disku; nebo nastav apps.icloud.photos_folder.",
                          "I couldn't find the Photos library. Open Photos on the Mac, turn on Settings → iCloud → iCloud Photos "
                          "and give Terminal Full Disk Access; or set apps.icloud.photos_folder."))
    for candidate in (os.path.join(_home(), "Pictures", "iCloud Photos", "Photos"),
                      os.path.join(_home(), "Pictures", "iCloud Photos"),
                      os.path.join(_home(), "Obrázky", "iCloud Photos")):
        if os.path.isdir(candidate):
            return candidate
    raise AppError(tr("Nenašel jsem složku iCloud Fotky. Nainstaluj iCloud pro Windows (Microsoft Store), zapni Fotky, "
                      "nebo nastav apps.icloud.photos_folder.",
                      "I couldn't find the iCloud Photos folder. Install iCloud for Windows (Microsoft Store), turn on Photos, "
                      "or set apps.icloud.photos_folder."))


MAC_ICLOUD_DRIVE = os.path.join("~", "Library", "Mobile Documents", "com~apple~CloudDocs")


def mac_photos_library(settings):
    icloud = settings.get("icloud") or {}
    path = os.path.expanduser(icloud.get("photos_library") or os.path.join("~", "Pictures", "Photos Library.photoslibrary"))
    return path if os.path.isdir(path) else None


def mac_photo_assets(library, tz, kind="any", start=None, end=None):
    """(taken, path) from the Photos database (a copy): real capture dates, no trashed items.
    Only files stored on this Mac are returned (with "Optimize Mac Storage" the rest stay in iCloud)."""
    from .mac_messages import _copy_and_query, apple_time
    sql = ("SELECT ZDATECREATED, ZDIRECTORY, ZFILENAME, ZKIND FROM ZASSET "
           "WHERE ZTRASHEDSTATE = 0 AND ZFILENAME IS NOT NULL")
    try:
        rows = _copy_and_query(os.path.join(library, "database", "Photos.sqlite"), sql)
    except (sqlite3.Error, OSError):
        return None
    found = []
    for created, directory, filename, asset_kind in rows:
        if kind == "photo" and asset_kind != 0 or kind == "video" and asset_kind != 1:
            continue
        taken = apple_time(created, tz)
        if taken is None or (start and taken < start) or (end and taken > end):
            continue
        path = os.path.join(library, "originals", directory or "", filename)
        if os.path.exists(path):
            found.append((taken, path))
    found.sort(reverse=True)
    return found


def drive_folder(settings):
    icloud = settings.get("icloud") or {}
    default = MAC_ICLOUD_DRIVE if plat.is_mac() else os.path.join(_home(), "iCloudDrive")
    path = os.path.expandvars(os.path.expanduser(icloud.get("drive_folder") or default))
    if not os.path.isdir(path):
        raise AppError(tr("Nenašel jsem složku iCloud Drive. V iCloudu pro Windows zapni iCloud Drive, nebo nastav apps.icloud.drive_folder.",
                          "I couldn't find the iCloud Drive folder. Turn on iCloud Drive in iCloud for Windows, or set apps.icloud.drive_folder."))
    return path


def _walk(root, limit=200000):
    count = 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            count += 1
            if count > limit:
                return
            yield os.path.join(folder, name)


def _open(path):
    if plat.is_mac():
        try:
            return plat.open_target(path)  # Preview, Photos, Finder...
        except plat.CommandError as e:
            raise AppError(str(e))
    if sys.platform != "win32":
        raise AppError(tr("Otevírání funguje jen ve Windows.", "Opening works on Windows only."))
    os.startfile(path)  # noqa: the default app (Photos, Word, Explorer, ...)


# --- Photos ---------------------------------------------------------------------------

SYSTEM_PHOTOS = """The user asks about photos from their iPhone (iCloud Photos on the PC). Now is {now} ({weekday}).
Reply with ONLY a JSON object:
{{"action": "show" | "count" | "open_folder" | "open", "kind": "photo" | "video" | "any", "count": number of items to show (default 4, max 12),
  "start": ISO date-time or null, "end": ISO date-time or null}}
"show" = show the newest matching photos; "open" = open the newest matching one in the Photos app; "count" = how many there are.
"start"/"end" limit the time ("dnešní fotky" = today 00:00 to now; "z víkendu", "včera", "v létě" ...); null when no time is said.
Dates are ISO "YYYY-MM-DDTHH:MM", local time."""


class Photos:
    def __init__(self, settings, tz, public_dir="public"):
        self.settings = settings
        self.tz = tz
        self.public_dir = (settings.get("icloud") or {}).get("public_dir") or public_dir

    def items(self, kind="any", start=None, end=None):
        root = photos_folder(self.settings)
        if plat.is_mac() and not (self.settings.get("icloud") or {}).get("photos_folder"):
            assets = mac_photo_assets(os.path.dirname(root), self.tz, kind, start, end)
            if assets is not None:
                return assets
        wanted = PHOTO_EXT if kind == "photo" else VIDEO_EXT if kind == "video" else PHOTO_EXT | VIDEO_EXT
        found = []
        for path in _walk(root):
            if os.path.splitext(path)[1].lower() not in wanted:
                continue
            try:
                taken = dt.datetime.fromtimestamp(os.stat(path).st_mtime, self.tz)  # no download: metadata only
            except OSError:
                continue
            if (start and taken < start) or (end and taken > end):
                continue
            found.append((taken, path))
        found.sort(reverse=True)
        return found

    def preview(self, path):
        """A JPEG copy (max 1600 px) under public/images for the chat; None if it can't be read."""
        os.makedirs(os.path.join(self.public_dir, "images"), exist_ok=True)
        key = hashlib.sha1(path.encode("utf-8")).hexdigest()[:12]
        target = os.path.join(self.public_dir, "images", f"icloud_{key}.jpg")
        if os.path.exists(target):
            return f"/images/icloud_{key}.jpg"
        try:
            from PIL import Image, ImageOps
            if path.lower().endswith((".heic", ".heif")):
                try:
                    import pillow_heif
                    pillow_heif.register_heif_opener()
                except ImportError:
                    return None
            with Image.open(path) as img:
                img = ImageOps.exif_transpose(img).convert("RGB")
                img.thumbnail((1600, 1600))
                img.save(target, "JPEG", quality=85)
        except Exception:
            return None
        return f"/images/icloud_{key}.jpg"

    def run(self, text, llm):
        moment = now(self.tz)
        command = ask_json(llm, SYSTEM_PHOTOS.format(now=moment.strftime("%Y-%m-%dT%H:%M"), weekday=moment.strftime("%A")), text)
        return self.execute(command)

    def execute(self, command):
        action = command.get("action") or "show"
        kind = command.get("kind") if command.get("kind") in ("photo", "video") else "any"
        start = parse_datetime(command["start"], self.tz) if command.get("start") else None
        end = parse_datetime(command["end"], self.tz) if command.get("end") else None
        if action == "open_folder":
            _open(photos_folder(self.settings))
            return {"generated text": tr("Otevírám složku iCloud Fotky.", "Opening the iCloud Photos folder.")}
        items = self.items(kind, start, end)
        period = ""
        if start or end:
            period = " (" + (describe_when(start) if start else "…") + " – " + (describe_when(end) if end else tr("teď", "now")) + ")"
        if action == "count":
            return {"generated text": tr(f"V iCloud Fotkách je {len(items)} položek{period}.", f"There are {len(items)} items in iCloud Photos{period}.")}
        if not items:
            return {"generated text": tr(f"V iCloud Fotkách jsem nic nenašel{period}.", f"I found nothing in iCloud Photos{period}.")}
        if action == "open":
            _open(items[0][1])
            return {"generated text": tr(f"Otevírám {os.path.basename(items[0][1])}.", f"Opening {os.path.basename(items[0][1])}.")}
        count = max(1, min(int(command.get("count") or 4), 12))
        shown, lines = [], []
        for taken, path in items[:count]:
            url = self.preview(path) if os.path.splitext(path)[1].lower() in PHOTO_EXT else None
            if url:
                shown.append(url)
            lines.append(f"- {describe_when(taken)}: {os.path.basename(path)}" + (f" {url}" if url else ""))
        result = {"generated text": tr(f"Nejnovější z iCloud Fotek ({min(count, len(items))} z {len(items)}){period}:\n",
                                       f"Newest from iCloud Photos ({min(count, len(items))} of {len(items)}){period}:\n") + "\n".join(lines)}
        if shown:
            result["generated image"] = shown[0]
            result["images"] = shown
        if len(shown) < min(count, len(items)):
            result["generated text"] += tr("\n(Videa a fotky HEIC bez balíčku pillow-heif ukážu jen jménem.)",
                                           "\n(Videos, and HEIC photos without the pillow-heif package, are listed by name only.)")
        return result


# --- iCloud Drive ---------------------------------------------------------------------

SYSTEM_DRIVE = """The user asks about files in iCloud Drive (synced to the PC), or wants to send a PC file to the iPhone through iCloud Drive.
Reply with ONLY a JSON object:
{"action": "search" | "open" | "send" | "open_folder", "query": words of the file name to look for (search/open/send), "folder": optional sub-folder of iCloud Drive}
"send" = copy a file from the PC (Documents, Desktop, Downloads) into iCloud Drive so it appears in the Files app on the iPhone."""


class Drive:
    def __init__(self, settings):
        self.settings = settings
        office = settings.get("excel") or {}
        self.pc_folders = [os.path.expandvars(f) for f in (office.get("folders") or [])] or [
            os.path.join(_home(), d) for d in ("Documents", "Desktop", "Downloads")]

    @staticmethod
    def _search(roots, query, limit=10):
        words = _fold(query).split()
        hits = []
        for root in roots:
            if not os.path.isdir(root):
                continue
            for path in _walk(root, limit=100000):
                name = _fold(os.path.basename(path))
                if words and all(w in name for w in words):
                    try:
                        hits.append((os.stat(path).st_mtime, path))
                    except OSError:
                        continue
        hits.sort(reverse=True)
        return [p for _, p in hits[:limit]]

    def run(self, text, llm):
        return self.execute(ask_json(llm, SYSTEM_DRIVE, text))

    def execute(self, command):
        action = command.get("action") or "search"
        root = drive_folder(self.settings)
        if command.get("folder"):
            sub = os.path.normpath(os.path.join(root, str(command["folder"])))
            if os.path.commonpath([sub, root]) == root and os.path.isdir(sub):
                root = sub
        if action == "open_folder":
            _open(root)
            return {"generated text": tr("Otevírám iCloud Drive.", "Opening iCloud Drive.")}
        query = str(command.get("query") or "").strip()
        if not query:
            raise AppError(tr("Jaký soubor mám hledat?", "Which file should I look for?"))
        if action == "send":
            found = self._search(self.pc_folders, query, limit=5)
            if not found:
                raise AppError(tr(f"Soubor „{query}“ jsem na PC (Dokumenty, Plocha, Stažené) nenašel.",
                                  f"I couldn't find \"{query}\" on the PC (Documents, Desktop, Downloads)."))
            if len(found) > 1 and _fold(os.path.basename(found[0])) != _fold(query):
                names = "\n".join(f"- {p}" for p in found)
                return {"generated text": tr(f"Našel jsem víc souborů, který mám poslat?\n{names}", f"I found several files, which one should I send?\n{names}"),
                        "needs clarification": True}
            folder = (self.settings.get("icloud") or {}).get("send_folder") or assistant_name()
            target_dir = os.path.join(drive_folder(self.settings), folder)
            os.makedirs(target_dir, exist_ok=True)
            target = os.path.join(target_dir, os.path.basename(found[0]))
            shutil.copy2(found[0], target)
            return {"generated text": tr(f"Zkopírováno do iCloud Drive/{folder}: {os.path.basename(target)}. V iPhonu ho najdeš v aplikaci Soubory → iCloud Drive → {folder}.",
                                         f"Copied to iCloud Drive/{folder}: {os.path.basename(target)}. On the iPhone it is in Files → iCloud Drive → {folder}.")}
        found = self._search([root], query)
        if not found:
            return {"generated text": tr(f"V iCloud Drive jsem „{query}“ nenašel.", f"I didn't find \"{query}\" in iCloud Drive.")}
        if action == "open":
            _open(found[0])
            return {"generated text": tr(f"Otevírám {os.path.relpath(found[0], drive_folder(self.settings))}.", f"Opening {os.path.relpath(found[0], drive_folder(self.settings))}.")}
        base = drive_folder(self.settings)
        lines = "\n".join(f"- {os.path.relpath(p, base)}" for p in found)
        return {"generated text": tr(f"V iCloud Drive ({len(found)}):\n{lines}", f"In iCloud Drive ({len(found)}):\n{lines}"), "files": found}
