"""Idempotent fixes for the assignment-tracker Google Sheet template.

The workbook is not in this repo. It lives in Google Sheets (the copy link
in docs/google-sheet-instructions/). ``python main.py --setup`` applies the
corrections below to the user's copy and skips cells that are already right.

Grade Tracker column AI (rows 18-301, 284 class-5 letter grades) compares
the "C" cutoff to column AA (class 4 percent) instead of AH (class 5 percent).
My Classes H36/H37 use the wrong columns, so the completed counter does not
require Status "Submitted" on Masterlist column B. H27, D47, H46, and H47
also miss Masterlist course rows. Those counters use F11:F1240 (and the
matching status rows B11:B1240). D28 is formatted 0.00%.
"""

from __future__ import annotations

import re
from pathlib import Path

from .config import is_placeholder
from .google_auth import AUTH_OAUTH, AUTH_SERVICE_ACCOUNT, credentials_kind, load_credentials_dict

GRADE_TRACKER_TAB = "Grade Tracker"
MY_CLASSES_TAB = "My Classes"
LETTER_GRADE_FIRST_ROW = 18
LETTER_GRADE_LAST_ROW = 301  # inclusive; 284 formulas

COURSE_RANGE = "Masterlist!F11:F1240"
STATUS_RANGE = "Masterlist!B11:B1240"
PERCENT_PATTERN = "0.00%"

MY_CLASSES_FORMULAS = {
    "H27": f"=COUNTIF({COURSE_RANGE},B5)",
    "H36": (
        f'=COUNTIFS({COURSE_RANGE},B7,{STATUS_RANGE},"Submitted")'
    ),
    "H37": f"=COUNTIF({COURSE_RANGE},B7)",
    "D47": f"=COUNTIF({COURSE_RANGE},B8)",
    "H46": (
        f'=COUNTIFS({COURSE_RANGE},B9,{STATUS_RANGE},"Submitted")'
    ),
    "H47": f"=COUNTIF({COURSE_RANGE},B9)",
}

_SKIP_UNCHANGED = "Sheet template formulas already match; no changes written."
_SKIP_OPEN = "Sheet formula patch skipped (could not update the spreadsheet)."


def _norm_formula(formula: str) -> str:
    text = str(formula or "").strip()
    if text.startswith("="):
        text = text[1:]
    return re.sub(r"\s+", "", text)


def fix_class5_letter_formula(formula: str, row: int) -> str | None:
    """Return the formula with the class-5 "C" cutoff pointed at column AH.

    Returns None when the cell is empty or does not have the AA bug.
    """
    text = str(formula or "").strip()
    if not text:
        return None
    body = text[1:] if text.startswith("=") else text
    pattern = re.compile(
        rf'AA{row}(\s*)>=(\s*)Programming!\$S\$55(\s*),(\s*)"C"',
        re.IGNORECASE,
    )
    updated, count = pattern.subn(
        rf'AH{row}\1>=\2Programming!$S$55\3,\4"C"',
        body,
        count=1,
    )
    if count != 1 or updated == body:
        return None
    return "=" + updated


def letter_updates(current: dict[str, str]) -> dict[str, str]:
    """Cells in AI18:AI301 whose class-5 letter formula still reads column AA."""
    updates: dict[str, str] = {}
    for row in range(LETTER_GRADE_FIRST_ROW, LETTER_GRADE_LAST_ROW + 1):
        cell = f"AI{row}"
        fixed = fix_class5_letter_formula(current.get(cell, ""), row)
        if fixed is None:
            continue
        if _norm_formula(fixed) != _norm_formula(current.get(cell, "")):
            updates[cell] = fixed
    return updates


def formula_updates(current: dict[str, str], desired: dict[str, str]) -> dict[str, str]:
    """Desired formulas that differ from the current cell text."""
    updates: dict[str, str] = {}
    for cell, want in desired.items():
        target = want if str(want).startswith("=") else f"={want}"
        if _norm_formula(current.get(cell, "")) != _norm_formula(target):
            updates[cell] = target
    return updates


def d28_needs_percent(pattern: str | None) -> bool:
    """True when D28 is not already formatted as 0.00%."""
    text = str(pattern or "").strip().replace("\\", "")
    return text != PERCENT_PATTERN


def pattern_from_grid_metadata(meta: dict) -> str | None:
    """Pull a number-format pattern out of a spreadsheets.get grid payload."""
    try:
        value = meta["sheets"][0]["data"][0]["rowData"][0]["values"][0]
    except (KeyError, IndexError, TypeError):
        return None
    if not isinstance(value, dict):
        return None
    entered = value.get("userEnteredFormat") or {}
    number_format = entered.get("numberFormat") or {}
    pattern = number_format.get("pattern")
    if pattern:
        return str(pattern)
    return None


def _grid_first(grid: object) -> str:
    if not grid or not isinstance(grid, list) or not grid:
        return ""
    row = grid[0]
    if not isinstance(row, list) or not row:
        return ""
    return str(row[0] or "")


def _read_column_formulas(worksheet, column: str, first: int, last: int) -> dict[str, str]:
    rows = worksheet.get(
        f"{column}{first}:{column}{last}",
        value_render_option="FORMULA",
    ) or []
    current: dict[str, str] = {}
    for offset in range(last - first + 1):
        row_number = first + offset
        value = ""
        if offset < len(rows) and rows[offset]:
            value = str(rows[offset][0] or "")
        current[f"{column}{row_number}"] = value
    return current


def _read_cells(worksheet, cells: list[str]) -> dict[str, str]:
    grids = list(worksheet.batch_get(cells, value_render_option="FORMULA") or [])
    while len(grids) < len(cells):
        grids.append([])
    return {cell: _grid_first(grid) for cell, grid in zip(cells, grids)}


def _write_formulas(worksheet, updates: dict[str, str]) -> None:
    payload = [
        {"range": cell, "values": [[formula]]}
        for cell, formula in updates.items()
    ]
    worksheet.batch_update(payload, value_input_option="USER_ENTERED")


def _write_percent(worksheet, a1: str) -> None:
    worksheet.format(
        a1,
        {"numberFormat": {"type": "PERCENT", "pattern": PERCENT_PATTERN}},
    )


def _cell_number_pattern(worksheet, a1: str) -> str | None:
    reader = getattr(worksheet, "number_format_pattern", None)
    if callable(reader):
        return reader(a1)
    return _gspread_number_pattern(worksheet, a1)


def _gspread_number_pattern(worksheet, a1: str) -> str | None:
    title = str(getattr(worksheet, "title", "") or "").replace("'", "''")
    meta = worksheet.spreadsheet.fetch_sheet_metadata(
        params={
            "includeGridData": "true",
            "ranges": [f"'{title}'!{a1}"],
            "fields": "sheets.data.rowData.values.userEnteredFormat.numberFormat",
        }
    )
    return pattern_from_grid_metadata(meta)


def _worksheet(spreadsheet, title: str):
    try:
        return spreadsheet.worksheet(title)
    except Exception as exc:
        if type(exc).__name__ == "WorksheetNotFound":
            return None
        raise


def apply_to_spreadsheet(spreadsheet) -> tuple[list[str], list[str]]:
    """Patch one spreadsheet. Returns (changes, skip notes). Writes only diffs."""
    changes: list[str] = []
    skipped: list[str] = []

    grade = _worksheet(spreadsheet, GRADE_TRACKER_TAB)
    if grade is None:
        skipped.append("Grade Tracker tab not found; letter grades were left unchanged.")
    else:
        current = _read_column_formulas(
            grade, "AI", LETTER_GRADE_FIRST_ROW, LETTER_GRADE_LAST_ROW
        )
        updates = letter_updates(current)
        if updates:
            _write_formulas(grade, updates)
            changes.append(f"Grade Tracker column AI ({len(updates)} letter-grade cells)")

    classes = _worksheet(spreadsheet, MY_CLASSES_TAB)
    if classes is None:
        skipped.append("My Classes tab not found; counters were left unchanged.")
    else:
        current = _read_cells(classes, list(MY_CLASSES_FORMULAS))
        updates = formula_updates(current, MY_CLASSES_FORMULAS)
        if updates:
            _write_formulas(classes, updates)
            changes.append("My Classes " + ", ".join(updates))
        if d28_needs_percent(_cell_number_pattern(classes, "D28")):
            _write_percent(classes, "D28")
            changes.append("My Classes D28 format 0.00%")

    return changes, skipped


def _status(changes: list[str], skipped: list[str]) -> str:
    if changes:
        text = "Updated sheet template formulas: " + "; ".join(changes) + "."
    elif skipped:
        text = "Sheet formula patch made no edits."
    else:
        text = _SKIP_UNCHANGED
    if skipped:
        text = text.rstrip(".") + ". " + " ".join(skipped)
    return text


def _open_spreadsheet(credentials_path: Path, sheet_id: str):
    import gspread

    from .google_auth import load_google_credentials

    def _no_browser(_credentials_path: Path, _scopes: object) -> None:
        raise RuntimeError("formula patch does not start a browser sign-in")

    creds = load_google_credentials(
        scopes=["https://www.googleapis.com/auth/spreadsheets"],
        credentials_path=credentials_path,
        token_path=credentials_path.parent / "token.json",
        flow_fn=_no_browser,
    )
    return gspread.authorize(creds).open_by_key(sheet_id)


def patch_user_sheet(credentials_path: Path, sheet_id: str) -> str:
    """Patch the user's sheet. Never includes secret values in the result."""
    sheet_id = str(sheet_id or "").strip()
    if not sheet_id or is_placeholder(sheet_id):
        return "Sheet formula patch skipped (GOOGLE_SHEET_ID is not set)."
    if not credentials_path.is_file():
        return "Sheet formula patch skipped (credentials.json is not in the project folder)."
    try:
        data = load_credentials_dict(credentials_path)
        kind = credentials_kind(data)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError):
        return "Sheet formula patch skipped (credentials.json could not be read)."
    if kind not in {AUTH_SERVICE_ACCOUNT, AUTH_OAUTH}:
        return "Sheet formula patch skipped (credentials.json is not a recognized Google client)."
    token_path = credentials_path.parent / "token.json"
    if kind == AUTH_OAUTH and not token_path.is_file():
        return (
            "Sheet formula patch skipped until Google sign-in has saved token.json. "
            "Run a Sheets sync once, then python main.py --setup again."
        )
    try:
        spreadsheet = _open_spreadsheet(credentials_path, sheet_id)
        from .sheet_backup import SheetBackupError, backup_before_write

        try:
            backup_before_write(spreadsheet, dry_run=False)
        except SheetBackupError as exc:
            return str(exc)
        changes, skipped = apply_to_spreadsheet(spreadsheet)
    except Exception:
        return _SKIP_OPEN
    return _status(changes, skipped)
