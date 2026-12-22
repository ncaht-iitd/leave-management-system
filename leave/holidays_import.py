"""Read a holiday list from an uploaded .xlsx or .csv file."""
import csv
import io
from datetime import date, datetime

from openpyxl import load_workbook

DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y", "%B %d, %Y", "%b %d, %Y", "%B, %d %Y"]


def parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip().replace("  ", " ")
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def read_rows(uploaded) -> list:
    name = uploaded.name.lower()
    if name.endswith(".xlsx"):
        wb = load_workbook(uploaded, read_only=True, data_only=True)
        ws = wb.active
        return [list(row) for row in ws.iter_rows(values_only=True)]
    if name.endswith(".csv"):
        text = uploaded.read().decode("utf-8-sig", errors="replace")
        return list(csv.reader(io.StringIO(text)))
    raise ValueError("Please upload an .xlsx or .csv file.")


def parse_holidays(uploaded):
    """Returns (holidays as [(date, name)], problems as [str])."""
    holidays, problems = [], []
    for number, row in enumerate(read_rows(uploaded), start=1):
        cells = [c for c in row if c not in (None, "")]
        if len(cells) < 2:
            continue
        first_date = parse_date(cells[0])
        name = str(cells[1]).strip()
        if first_date is None:
            # maybe a serial-number column first: try the next pair
            if len(cells) >= 3 and parse_date(cells[2]):
                first_date, name = parse_date(cells[2]), str(cells[1]).strip()
            elif number == 1:
                continue  # header row
            else:
                problems.append(f"Row {number}: could not read a date in “{cells[0]}”.")
                continue
        holidays.append((first_date, name[:120]))
    return holidays, problems
