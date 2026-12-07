"""Read spreadsheet attachments (xlsx, xlsm, csv, tsv; xls and ods if their readers are installed)
into plain tables: a list of (sheet name, rows), each row a list of cell values."""
import csv
import io
import os

from .common import AppError, tr

EXTENSIONS = (".xlsx", ".xlsm", ".xls", ".csv", ".tsv", ".ods")
MAX_ROWS = 2000


def is_spreadsheet(filename):
    return os.path.splitext(filename or "")[1].lower() in EXTENSIONS


def read_tables(filename, data):
    ext = os.path.splitext(filename)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return _read_xlsx(data)
    if ext in (".csv", ".tsv"):
        return [(os.path.basename(filename), _read_csv(data, "\t" if ext == ".tsv" else None))]
    if ext in (".xls", ".ods"):
        return _read_pandas(data, ext)
    raise AppError(tr(f"Soubor {filename} není podporovaná tabulka.", f"{filename} is not a supported spreadsheet."))


def _trim(rows):
    # Empty rows stay (only trailing ones go), so row numbers match what the user sees in Excel.
    rows = [list(r) for r in rows][:MAX_ROWS]
    while rows and not any(c not in (None, "") and str(c).strip() for c in rows[-1]):
        rows.pop()
    width = max((max((i + 1 for i, c in enumerate(r) if c not in (None, "") and str(c).strip()), default=0) for r in rows), default=0)
    return [(r + [None] * width)[:width] for r in rows]


def _read_xlsx(data):
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    tables = []
    for sheet in book.worksheets:
        rows = _trim(sheet.iter_rows(values_only=True))
        if rows:
            tables.append((sheet.title, rows))
    book.close()
    return tables


def _decode(data):
    for encoding in ("utf-8-sig", "cp1250", "latin-1"):  # Czech Excel saves CSV in cp1250
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _read_csv(data, delimiter=None):
    text = _decode(data)
    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(text[:5000], delimiters=";,\t|").delimiter
        except csv.Error:
            delimiter = ";" if text.count(";") > text.count(",") else ","
    return _trim(csv.reader(io.StringIO(text), delimiter=delimiter))


def _read_pandas(data, ext):
    try:
        import pandas as pd
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=object,
                               engine="odf" if ext == ".ods" else "xlrd")
    except ImportError:
        package = "odfpy" if ext == ".ods" else "xlrd"
        raise AppError(tr(f"Pro soubory {ext} doinstaluj: pip install pandas {package}", f"For {ext} files install: pip install pandas {package}"))
    tables = []
    for name, frame in sheets.items():
        rows = _trim([[None if (isinstance(v, float) and v != v) else v for v in row] for row in frame.values.tolist()])
        if rows:
            tables.append((str(name), rows))
    return tables
