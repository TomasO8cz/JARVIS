"""Excel: read a sheet, write a cell, add a row. Files on OneDrive (Microsoft Graph, Excel
online keeps everything) or on the PC (openpyxl).

Safety on the PC: before every write a backup copy is saved next to the file
(`.jarvis-backup` folder), and a workbook with charts, pictures or pivot tables is not
written at all, because openpyxl would drop them. Such files can be edited on OneDrive.
"""
import datetime as dt
import glob
import io
import os
import re
import shutil
from urllib.parse import quote

from .calendars import title_matches
from .common import AppError, ask_json, tr
from .sheets import read_tables
from .google_workspace import sheet_value  # Excel online parses input like Google Sheets

SYSTEM = """You work with the user's Excel files. Turn the request (Czech or English) into ONLY a JSON object:
{"action": "read" | "write" | "append",
 "file": file name (without folders) or a full path on the PC,
 "location": "onedrive", "pc" or null if not said,
 "sheet": sheet name or null (first sheet),
 "range": for read, e.g. "A1:F30", or null (whole sheet),
 "cell": for write, e.g. "B4",
 "value": for write: a number, text, or a formula starting with "=",
 "values": for append: list of cell values of the new row, in column order}
Numbers must be JSON numbers (use a dot for decimals), dates as "YYYY-MM-DD"."""

CELL = re.compile(r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")
RANGE = re.compile(r"^[A-Z]{1,3}[1-9][0-9]{0,6}(:[A-Z]{1,3}[1-9][0-9]{0,6})?$")
MAX_ROWS_SHOWN = 60
EXCEL_EXT = (".xlsx", ".xlsm")


def _value(value):
    """JSON value from the LLM -> cell value (dates as dates, '=…' stays a formula)."""
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return dt.date.fromisoformat(value.strip())
    return value


def _show(rows, total=None):
    def text(c):
        if c is None:
            return ""
        if isinstance(c, dt.datetime):
            return c.strftime("%Y-%m-%d %H:%M") if c.time() != dt.time(0) else c.strftime("%Y-%m-%d")
        if isinstance(c, float) and c.is_integer():
            return str(int(c))
        return str(c)
    lines = ["\t".join(text(c) for c in row) for row in rows[:MAX_ROWS_SHOWN]]
    total = total if total is not None else len(rows)
    if total > MAX_ROWS_SHOWN:
        lines.append(tr(f"… a dalších {total - MAX_ROWS_SHOWN} řádků", f"… and {total - MAX_ROWS_SHOWN} more rows"))
    return "\n".join(lines)


class LocalExcel:
    label = "PC"

    def __init__(self, settings):
        excel = settings.get("excel") or {}
        home = os.path.expanduser("~")
        default = [os.path.join(home, d) for d in ("Documents", "Dokumenty", "Desktop", "Plocha", "Downloads")]
        if os.environ.get("OneDrive"):
            default.append(os.environ["OneDrive"])
        self.folders = [os.path.expandvars(os.path.expanduser(f)) for f in (excel.get("folders") or default)]

    def find(self, name):
        name = str(name or "").strip().strip('"')
        path = os.path.expandvars(os.path.expanduser(name))
        if os.path.isabs(path):
            if os.path.isfile(path):
                return path
            raise AppError(f"Soubor {path} neexistuje.")
        wanted = os.path.splitext(os.path.basename(name))[0]
        hits = []
        for folder in self.folders:
            if not os.path.isdir(folder):
                continue
            for ext in EXCEL_EXT + (".csv",):
                for depth in ("*", "*/*", "*/*/*", "*/*/*/*"):
                    hits += [p for p in glob.glob(os.path.join(folder, depth + ext))
                             if ".jarvis-backup" not in p and not os.path.basename(p).startswith("~$")]
        hits = sorted(set(hits), key=os.path.getmtime, reverse=True)
        exact = [p for p in hits if os.path.splitext(os.path.basename(p))[0].casefold() == wanted.casefold()]
        close = [p for p in hits if title_matches(wanted, os.path.splitext(os.path.basename(p))[0])]
        return (exact or close or [None])[0]

    def read(self, path, sheet=None, cell_range=None):
        with open(path, "rb") as f:
            data = f.read()
        if cell_range and path.lower().endswith(EXCEL_EXT):
            import openpyxl
            book = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
            ws = self._sheet(book, sheet)
            rows = [list(r) for r in ws[cell_range]] if ":" in cell_range else [[ws[cell_range]]]
            rows = [[c.value for c in r] for r in rows]
            return ws.title, rows
        tables = read_tables(path, data)
        if not tables:
            return sheet or "", []
        if sheet:
            for name, rows in tables:
                if title_matches(sheet, name):
                    return name, rows
            raise AppError(tr(f"List „{sheet}“ v souboru není. Listy: ", f"The file has no sheet \"{sheet}\". Sheets: ") + ", ".join(n for n, _ in tables))
        return tables[0]

    @staticmethod
    def _sheet(book, sheet):
        if not sheet:
            return book.worksheets[0]
        for ws in book.worksheets:
            if title_matches(sheet, ws.title):
                return ws
        raise AppError(tr(f"List „{sheet}“ v souboru není. Listy: ", f"The file has no sheet \"{sheet}\". Sheets: ") + ", ".join(ws.title for ws in book.worksheets))

    def _open_for_write(self, path):
        if not path.lower().endswith(EXCEL_EXT):
            raise AppError(tr("Zapisovat umím jen do .xlsx a .xlsm.", "I can only write to .xlsx and .xlsm files."))
        import openpyxl
        book = openpyxl.load_workbook(path, keep_vba=path.lower().endswith(".xlsm"))
        for ws in book.worksheets:
            if getattr(ws, "_charts", None) or getattr(ws, "_images", None) or getattr(ws, "_pivots", None):
                raise AppError(tr("Tenhle sešit má grafy, obrázky nebo kontingenční tabulky, které by se zápisem na PC ztratily. "
                               "Nahraj ho na OneDrive a zapíšu do něj tam.", "This workbook has charts, pictures or pivot tables that writing on the PC would lose. "
                               "Upload it to OneDrive and I will write to it there."))
        return book

    def _save(self, book, path):
        backup_dir = os.path.join(os.path.dirname(path), ".jarvis-backup")
        os.makedirs(backup_dir, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = os.path.join(backup_dir, f"{stamp}-{os.path.basename(path)}")
        shutil.copy2(path, backup)
        try:
            book.save(path)
        except PermissionError:
            raise AppError(tr(f"Soubor {os.path.basename(path)} je otevřený v Excelu. Zavři ho a zkus to znovu.", f"{os.path.basename(path)} is open in Excel. Close it and try again."))
        return backup

    def write(self, path, sheet, cell, value):
        book = self._open_for_write(path)
        ws = self._sheet(book, sheet)
        old = ws[cell].value
        ws[cell] = _value(value)
        backup = self._save(book, path)
        return ws.title, old, backup

    def append(self, path, sheet, values):
        book = self._open_for_write(path)
        ws = self._sheet(book, sheet)
        last = 0
        for row in ws.iter_rows():
            if any(c.value not in (None, "") for c in row):
                last = row[0].row
        for col, value in enumerate(values, start=1):
            ws.cell(row=last + 1, column=col, value=_value(value))
        backup = self._save(book, path)
        return ws.title, last + 1, backup


class OneDriveExcel:
    label = "OneDrive"

    def __init__(self, settings):
        from .ms_auth import graph
        self.settings = settings
        self.graph = lambda method, path, **kw: graph(settings, method, path, **kw)

    def find(self, name):
        wanted = os.path.splitext(os.path.basename(str(name or "")))[0]
        q = quote(wanted.replace("'", "''"))
        items = self.graph("GET", f"/me/drive/root/search(q='{q}')", params={"$top": "25"}).get("value", [])
        items = [i for i in items if "file" in i and i["name"].lower().endswith(EXCEL_EXT)]
        items.sort(key=lambda i: str(i.get("lastModifiedDateTime")), reverse=True)
        exact = [i for i in items if os.path.splitext(i["name"])[0].casefold() == wanted.casefold()]
        close = [i for i in items if title_matches(wanted, os.path.splitext(i["name"])[0])]
        return (exact or close or [None])[0]

    def _sheet(self, item, sheet):
        sheets = self.graph("GET", f"/me/drive/items/{item['id']}/workbook/worksheets").get("value", [])
        if not sheets:
            raise AppError(tr("Sešit nemá žádný list.", "The workbook has no sheet."))
        if not sheet:
            return sheets[0]["name"]
        for s in sheets:
            if title_matches(sheet, s["name"]):
                return s["name"]
        raise AppError(tr(f"List „{sheet}“ v souboru není. Listy: ", f"The file has no sheet \"{sheet}\". Sheets: ") + ", ".join(s["name"] for s in sheets))

    def _ws(self, item, sheet_name):
        return f"/me/drive/items/{item['id']}/workbook/worksheets('{quote(sheet_name.replace(chr(39), chr(39) * 2))}')"

    def read(self, item, sheet=None, cell_range=None):
        name = self._sheet(item, sheet)
        path = self._ws(item, name) + (f"/range(address='{cell_range}')" if cell_range else "/usedRange(valuesOnly=true)")
        body = self.graph("GET", path, params={"$select": "address,values,text"})
        rows = body.get("text") or body.get("values") or []
        return name, [[c if c != "" else None for c in r] for r in rows]

    def write(self, item, sheet, cell, value):
        name = self._sheet(item, sheet)
        rng = self._ws(item, name) + f"/range(address='{cell}')"
        old = (self.graph("GET", rng, params={"$select": "values"}).get("values") or [[None]])[0][0]
        key = "formulas" if isinstance(value, str) and value.startswith("=") else "values"
        self.graph("PATCH", rng, json={key: [[sheet_value(value)]]})
        return name, old, None

    def append(self, item, sheet, values):
        name = self._sheet(item, sheet)
        used = self.graph("GET", self._ws(item, name) + "/usedRange(valuesOnly=true)", params={"$select": "address,rowCount,rowIndex,values"})
        is_empty = not any(c not in (None, "") for r in used.get("values") or [] for c in r)
        next_row = 1 if is_empty else used.get("rowIndex", 0) + used.get("rowCount", 0) + 1
        end_col = _column_name(len(values))
        address = f"A{next_row}:{end_col}{next_row}"
        self.graph("PATCH", self._ws(item, name) + f"/range(address='{address}')", json={"values": [[sheet_value(v) for v in values]]})
        return name, next_row, None


def _column_name(n):
    name = ""
    while n:
        n, r = divmod(n - 1, 26)
        name = chr(65 + r) + name
    return name or "A"


class Excel:
    def __init__(self, settings, microsoft_enabled):
        self.local = LocalExcel(settings)
        self.onedrive = OneDriveExcel(settings) if microsoft_enabled else None

    def _resolve(self, command):
        name, location = command.get("file"), command.get("location")
        if not name:
            raise AppError(tr("Který soubor Excelu?", "Which Excel file?"))
        if location != "onedrive":
            path = self.local.find(name)
            if path:
                return self.local, path, path
            if location == "pc":
                raise AppError(tr(f"Na PC jsem soubor „{name}“ nenašel (hledám v {', '.join(self.local.folders)}).", f"I couldn't find \"{name}\" on the PC (looking in {', '.join(self.local.folders)})."))
        if self.onedrive is None:
            raise AppError(tr(f"Soubor „{name}“ jsem na PC nenašel a OneDrive není připojený.", f"I couldn't find \"{name}\" on the PC and OneDrive is not connected."))
        item = self.onedrive.find(name)
        if not item:
            raise AppError(tr(f"Soubor „{name}“ jsem nenašel na PC ani na OneDrivu.", f"I couldn't find \"{name}\" on the PC or on OneDrive."))
        return self.onedrive, item, f"OneDrive: {item['name']}"

    def run(self, text, llm):
        command = ask_json(llm, SYSTEM, text)
        action = command.get("action")
        backend, ref, label = self._resolve(command)
        if action == "read":
            cell_range = (command.get("range") or "").upper().replace("$", "") or None
            if cell_range and not RANGE.match(cell_range):
                raise AppError(tr(f"Neplatná oblast buněk: {cell_range}", f"Invalid cell range: {cell_range}"))
            sheet, rows = backend.read(ref, command.get("sheet"), cell_range)
            if not rows:
                return {"generated text": tr(f"List {sheet} v {label} je prázdný.", f"Sheet {sheet} in {label} is empty.")}
            return {"generated text": tr(f"{label}, list {sheet} ({len(rows)} řádků):\n{_show(rows)}", f"{label}, sheet {sheet} ({len(rows)} rows):\n{_show(rows)}")}
        if action == "write":
            cell = str(command.get("cell") or "").upper().replace("$", "")
            if not CELL.match(cell):
                raise AppError(tr(f"Neplatná buňka: {cell or '(žádná)'}", f"Invalid cell: {cell or '(none)'}"))
            if "value" not in command:
                raise AppError(tr("Co mám do buňky zapsat?", "What should I write into the cell?"))
            sheet, old, backup = backend.write(ref, command.get("sheet"), cell, command["value"])
            note = tr(f" Záloha: {backup}", f" Backup: {backup}") if backup else ""
            before = old if old not in (None, '') else tr('prázdné', 'empty')
            return {"generated text": tr(f"Zapsáno do {label}, list {sheet}, {cell}: {command['value']} (předtím: {before}).{note}",
                                         f"Written to {label}, sheet {sheet}, {cell}: {command['value']} (before: {before}).{note}")}
        if action == "append":
            values = command.get("values")
            if not isinstance(values, list) or not values:
                raise AppError(tr("Co má být v novém řádku?", "What should the new row contain?"))
            sheet, row, backup = backend.append(ref, command.get("sheet"), values)
            note = tr(f" Záloha: {backup}", f" Backup: {backup}") if backup else ""
            shown = ', '.join(str(v) for v in values)
            return {"generated text": tr(f"Přidán řádek {row} do {label}, list {sheet}: {shown}.{note}",
                                         f"Added row {row} to {label}, sheet {sheet}: {shown}.{note}")}
        raise AppError(tr(f"Neznámá akce Excelu: {action}", f"Unknown Excel action: {action}"))
