"""Fill empty class-setup cells on the assignment tracker Sheet.

Writes only cells that are empty or still at the template default.
Grade cutoffs are copied only when a syllabus actually lists them.
Never invents percentages. Backs up the data tab before writing.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .config import BASE_DIR
from .course_utils import normalize_course_code
from .schedule_module import enrolled_courses, load_schedule, sections_for_course
from .sheet_backup import SheetBackupError, backup_before_write
from .syllabus_module import _extract_pdf_text, is_usable_pdf_text

PROGRAMMING_TAB = "Programming"
MY_CLASSES_TAB = "My Classes"
CLASS_FIRST_ROW = 6
CLASS_LAST_ROW = 13  # 8 slots
CODE_COL = "B"
TITLE_COL = "D"
CUTOFF_FIRST_ROW = 48
GPA_FIRST_ROW = 64

# Default 4.0 GPA scale used by the Sheet template. There is no D-.
UA_GPA_POINTS: tuple[tuple[str, str], ...] = (
    ("A+", "4.0"),
    ("A", "4.0"),
    ("A-", "3.7"),
    ("B+", "3.3"),
    ("B", "3.0"),
    ("B-", "2.7"),
    ("C+", "2.3"),
    ("C", "2.0"),
    ("C-", "1.7"),
    ("D+", "1.3"),
    ("D", "1.0"),
    ("D-", ""),
    ("F", "0.0"),
)

DEFAULT_CUTOFFS: tuple[tuple[str, str], ...] = (
    ("A+", "97"),
    ("A", "93"),
    ("A-", "90"),
    ("B+", "87"),
    ("B", "83"),
    ("B-", "80"),
    ("C+", "77"),
    ("C", "73"),
    ("C-", "70"),
    ("D+", "67"),
    ("D", "63"),
    ("D-", "60"),
    ("F", "0"),
)

TEMPLATE_CODE_MARKERS = frozenset({"", "class 1", "class 2", "class 3", "class 4", "class 5", "class 6", "class 7", "class 8", "course 101"})
TEMPLATE_TITLE_MARKERS = frozenset({"", "class title", "course title"})

_CUTOFF_RE = re.compile(
    r"\b(A\+|A-|A|B\+|B-|B|C\+|C-|C|D\+|D-|D|F)\b"
    r"[^0-9%]{0,12}"
    r"(\d{1,3}(?:\.\d+)?)\s*%?",
    re.IGNORECASE,
)
_INSTRUCTOR_RE = re.compile(
    r"(?:instructor|professor|prof\.?)\s*[:\-]\s*([A-Z][A-Za-z .'-]{2,60})",
    re.IGNORECASE,
)
_TITLE_RE = re.compile(
    r"(?:course\s+title|title)\s*[:\-]\s*(.+)",
    re.IGNORECASE,
)


def _norm(value: object) -> str:
    return str(value or "").strip()


def is_template_code(value: object) -> bool:
    return _norm(value).lower() in TEMPLATE_CODE_MARKERS


def is_template_title(value: object) -> bool:
    return _norm(value).lower() in TEMPLATE_TITLE_MARKERS


def parse_cutoffs(text: str) -> dict[str, str]:
    """Return letter -> percent when the syllabus lists a grading scale."""
    found: dict[str, str] = {}
    for match in _CUTOFF_RE.finditer(text or ""):
        letter = match.group(1).upper().replace("A+", "A+")
        letter = match.group(1)
        if letter.lower() == "a+":
            letter = "A+"
        elif letter.lower() == "a-":
            letter = "A-"
        elif letter.lower() == "b+":
            letter = "B+"
        elif letter.lower() == "b-":
            letter = "B-"
        elif letter.lower() == "c+":
            letter = "C+"
        elif letter.lower() == "c-":
            letter = "C-"
        elif letter.lower() == "d+":
            letter = "D+"
        elif letter.lower() == "d-":
            letter = "D-"
        else:
            letter = letter.upper()
        percent = match.group(2)
        try:
            number = float(percent)
        except ValueError:
            continue
        if 0 <= number <= 100:
            found[letter] = str(int(number) if number.is_integer() else number)
    # A real scale names several letters, not a single accidental match.
    if len(found) < 3:
        return {}
    return found


def parse_instructor(text: str) -> str:
    match = _INSTRUCTOR_RE.search(text or "")
    if not match:
        return ""
    return match.group(1).strip().rstrip(".")


def parse_course_title(text: str, course_code: str) -> str:
    match = _TITLE_RE.search(text or "")
    if match:
        return match.group(1).strip()
    code = re.escape(course_code)
    headed = re.search(rf"{code}\s*[:\-]\s*(.+)", text or "", re.IGNORECASE)
    if headed:
        return headed.group(1).strip().splitlines()[0][:80]
    return ""


def _syllabus_texts(syllabi_dir: Path) -> dict[str, str]:
    texts: dict[str, str] = {}
    if not syllabi_dir.is_dir():
        return texts
    for pdf in sorted(syllabi_dir.rglob("*.pdf")):
        try:
            text = _extract_pdf_text(pdf)
        except Exception:
            continue
        if not is_usable_pdf_text(text):
            continue
        code = normalize_course_code(pdf.stem) or normalize_course_code(text[:400])
        if code:
            texts[code] = text
    return texts


def class_rows_from_local(
    *,
    schedule: dict[str, Any] | None = None,
    syllabus_texts: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    """Build up to 8 class rows from schedule.json and syllabus text."""
    data = schedule if schedule is not None else load_schedule()
    texts = syllabus_texts if syllabus_texts is not None else _syllabus_texts(BASE_DIR / "syllabi")
    courses = enrolled_courses() if schedule is None else []
    if schedule is not None:
        seen: set[str] = set()
        courses = []
        for section in data.get("sections") or []:
            course = str(section.get("course") or "").strip()
            if course and course not in seen:
                seen.add(course)
                courses.append(course)
    for code in texts:
        if code not in courses:
            courses.append(code)
    rows: list[dict[str, str]] = []
    for course in courses[:8]:
        sections = (
            sections_for_course(course)
            if schedule is None
            else [s for s in (data.get("sections") or []) if str(s.get("course") or "").strip() == course]
        )
        schedule_bits = []
        for section in sections:
            days = ",".join(section.get("days") or [])
            start = str(section.get("start") or "")
            end = str(section.get("end") or "")
            kind = str(section.get("type") or "")
            schedule_bits.append(" ".join(part for part in (kind, days, start, end) if part).strip())
        text = texts.get(course, "")
        rows.append(
            {
                "code": course,
                "title": parse_course_title(text, course),
                "instructor": parse_instructor(text),
                "schedule": "; ".join(bit for bit in schedule_bits if bit),
                "cutoffs": parse_cutoffs(text),
            }
        )
    return rows


def _cell(grid: dict[str, str], a1: str) -> str:
    return _norm(grid.get(a1, ""))


def planned_updates(
    current: dict[str, str],
    classes: list[dict[str, str]],
) -> dict[str, str]:
    """Return A1 -> value for cells that are empty or still template defaults."""
    updates: dict[str, str] = {}
    for index, row in enumerate(classes):
        sheet_row = CLASS_FIRST_ROW + index
        code_cell = f"{CODE_COL}{sheet_row}"
        title_cell = f"{TITLE_COL}{sheet_row}"
        if row.get("code") and is_template_code(_cell(current, code_cell)):
            updates[code_cell] = row["code"]
        if row.get("title") and is_template_title(_cell(current, title_cell)):
            updates[title_cell] = row["title"]
        # My Classes: instructor in C, schedule in D, for class blocks.
        # Class 1 uses row 5 area in the original tracker; keep a simple map:
        # instructor C{20+index}, schedule D{20+index} on My Classes via caller.
    gpa_defaults = {letter: "" for letter, _points in UA_GPA_POINTS}
    for offset, (letter, points) in enumerate(UA_GPA_POINTS):
        cell = f"B{GPA_FIRST_ROW + offset}"
        existing = _cell(current, cell)
        if points and existing in {"", gpa_defaults.get(letter, ""), "0", "0.0"}:
            # Fill GPA points when empty. Do not overwrite a custom scale.
            if existing == "":
                updates[cell] = points
        if letter == "D-" and existing not in {"", "0", "0.0"}:
            continue
    # Shared cutoffs: only when every class that listed a scale agrees,
    # or when exactly one syllabus listed a scale.
    scales = [row["cutoffs"] for row in classes if row.get("cutoffs")]
    chosen: dict[str, str] = {}
    if len(scales) == 1:
        chosen = scales[0]
    elif scales and all(scale == scales[0] for scale in scales):
        chosen = scales[0]
    if chosen:
        default_map = dict(DEFAULT_CUTOFFS)
        for offset, (letter, _default) in enumerate(DEFAULT_CUTOFFS):
            cell = f"S{CUTOFF_FIRST_ROW + offset}"
            existing = _cell(current, cell)
            if letter in chosen and existing in {"", default_map[letter]}:
                updates[cell] = chosen[letter]
    return updates


def my_classes_updates(current: dict[str, str], classes: list[dict[str, str]]) -> dict[str, str]:
    updates: dict[str, str] = {}
    for index, row in enumerate(classes):
        instructor_cell = f"C{20 + index}"
        schedule_cell = f"D{20 + index}"
        if row.get("instructor") and _cell(current, instructor_cell) == "":
            updates[instructor_cell] = row["instructor"]
        if row.get("schedule") and _cell(current, schedule_cell) == "":
            updates[schedule_cell] = row["schedule"]
    return updates


def _read_map(worksheet, cells: list[str]) -> dict[str, str]:
    grids = list(worksheet.batch_get(cells) or [])
    while len(grids) < len(cells):
        grids.append([])
    values: dict[str, str] = {}
    for cell, grid in zip(cells, grids):
        text = ""
        if grid and grid[0]:
            text = str(grid[0][0] or "")
        values[cell] = text
    return values


def apply_class_setup(spreadsheet, classes: list[dict[str, str]] | None = None) -> str:
    """Backup, then fill empty class-setup cells. Returns a short status line."""
    rows = classes if classes is not None else class_rows_from_local()
    if not rows:
        return "Class setup skipped (no courses in schedule.json or syllabi/)."
    try:
        backup_before_write(spreadsheet, dry_run=False)
    except SheetBackupError as exc:
        return str(exc)
    changes = 0
    try:
        programming = spreadsheet.worksheet(PROGRAMMING_TAB)
    except Exception:
        programming = None
    if programming is not None:
        cells = (
            [f"{CODE_COL}{row}" for row in range(CLASS_FIRST_ROW, CLASS_LAST_ROW + 1)]
            + [f"{TITLE_COL}{row}" for row in range(CLASS_FIRST_ROW, CLASS_LAST_ROW + 1)]
            + [f"S{CUTOFF_FIRST_ROW + offset}" for offset in range(len(DEFAULT_CUTOFFS))]
            + [f"B{GPA_FIRST_ROW + offset}" for offset in range(len(UA_GPA_POINTS))]
        )
        current = _read_map(programming, cells)
        updates = planned_updates(current, rows)
        if updates:
            programming.batch_update(
                [{"range": cell, "values": [[value]]} for cell, value in updates.items()],
                value_input_option="USER_ENTERED",
            )
            changes += len(updates)
    try:
        my_classes = spreadsheet.worksheet(MY_CLASSES_TAB)
    except Exception:
        my_classes = None
    if my_classes is not None:
        cells = [f"C{20 + i}" for i in range(len(rows))] + [f"D{20 + i}" for i in range(len(rows))]
        current = _read_map(my_classes, cells)
        updates = my_classes_updates(current, rows)
        if updates:
            my_classes.batch_update(
                [{"range": cell, "values": [[value]]} for cell, value in updates.items()],
                value_input_option="USER_ENTERED",
            )
            changes += len(updates)
    if changes:
        return f"Filled {changes} empty class-setup cell(s). Existing values were left alone."
    return "Class setup cells already filled or still at values that were left unchanged."
