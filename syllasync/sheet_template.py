"""Build the blank SyllaSync Google Sheet template workbook."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.worksheet.datavalidation import DataValidation

from .class_setup import DEFAULT_CUTOFFS, UA_GPA_POINTS
from .sheet_template_patch import (
    COURSE_RANGE,
    LETTER_GRADE_FIRST_ROW,
    LETTER_GRADE_LAST_ROW,
    MY_CLASSES_FORMULAS,
    STATUS_RANGE,
)

TEMPLATE_NAME = "syllasync-sheet-template.xlsx"


def _letter_formula(percent_col: str, row: int) -> str:
    parts = []
    letters = [letter for letter, _pct in DEFAULT_CUTOFFS]
    for offset, letter in enumerate(letters):
        cutoff_row = 48 + offset
        if letter == "F":
            continue
        parts.append(f'{percent_col}{row}>=Programming!$S${cutoff_row},"{letter}"')
    inner = ",".join(parts) + ',"F"'
    return f'=IF(ISBLANK({percent_col}{row}),"",IFS({inner}))'


def build_template_workbook() -> Workbook:
    book = Workbook()
    master = book.active
    master.title = "Masterlist"
    master["A9"] = "SyllaSync assignment tracker"
    headers = [
        "Task_ID",
        "Status",
        "Day",
        "Due Date",
        "Due Time",
        "Course",
        "Type",
        "Assignment",
        "Days Until Due",
        "To Do",
        "Points Earned",
        "Points Possible",
        "Grade",
    ]
    for col, header in enumerate(headers, start=1):
        master.cell(10, col, header)
    for row in range(11, 41):
        master.cell(row, 9, f'=IF(D{row}="","",D{row}-TODAY())')
        master.cell(row, 3, f'=IF(D{row}="","",TEXT(D{row},"DDD"))')

    meta = book.create_sheet("SyllaSync_Meta")
    meta.append(["Task_ID", "Course", "Assessment title", "Due Date"])

    programming = book.create_sheet("Programming")
    programming["A1"] = "Programming"
    programming["A5"] = "Classes"
    programming["B5"] = "Code"
    programming["D5"] = "Title"
    for index, row in enumerate(range(6, 14), start=1):
        programming.cell(row, 1, f"Class {index}")
        programming.cell(row, 2, "")
        programming.cell(row, 4, "")
    programming["A16"] = "Assignment types"
    for offset, name in enumerate(
        ["Reading", "Homework", "Prelab", "Lab Report", "Presentation", "Project", "Paper", "Quiz", "Exam"]
    ):
        programming.cell(17 + offset, 2, name)
    programming["A28"] = "Status options"
    for offset, name in enumerate(["Not Started", "In Progress", "Complete", "Submitted", "N/A"]):
        programming.cell(29 + offset, 2, name)
    programming["R47"] = "Letter"
    programming["S47"] = "Cutoff"
    for offset, (letter, cutoff) in enumerate(DEFAULT_CUTOFFS):
        programming.cell(48 + offset, 18, letter)
        programming.cell(48 + offset, 19, int(cutoff) if cutoff.isdigit() else cutoff)
    programming["A63"] = "GPA points (U of A 4.0, no D-)"
    for offset, (letter, points) in enumerate(UA_GPA_POINTS):
        programming.cell(64 + offset, 1, letter)
        if points:
            programming.cell(64 + offset, 2, float(points))

    classes = book.create_sheet("My Classes")
    classes["A1"] = "My Classes"
    classes["B5"] = '=IF(Programming!B6="","",Programming!B6)'
    classes["B7"] = '=IF(Programming!B11="","",Programming!B11)'
    classes["B8"] = '=IF(Programming!B12="","",Programming!B12)'
    classes["B9"] = '=IF(Programming!B13="","",Programming!B13)'
    for cell, formula in MY_CLASSES_FORMULAS.items():
        classes[cell] = formula
    classes["D28"] = 0
    classes["D28"].number_format = "0.00%"
    classes["A19"] = "Instructor and schedule (filled by setup when empty)"
    for index in range(8):
        classes.cell(20 + index, 1, f"Class {index + 1}")
        classes.cell(20 + index, 2, f'=IF(Programming!B{6 + index}="","",Programming!B{6 + index})')

    grades = book.create_sheet("Grade Tracker")
    grades["A1"] = "Grade Tracker"
    grades["A17"] = "Do not type over formula cells."
    # Class 4 percent is column AA (27). Class 5 percent is AH (34), letters AI (35).
    # Each class uses 7 columns, starting at column F (6) for class 1 percent.
    for class_index in range(8):
        percent_col_idx = 6 + class_index * 7
        letter_col_idx = percent_col_idx + 1
        percent_col = _col_letter(percent_col_idx)
        letter_col = _col_letter(letter_col_idx)
        grades.cell(16, percent_col_idx, f"Class {class_index + 1} %")
        grades.cell(16, letter_col_idx, f"Class {class_index + 1} letter")
        for row in range(LETTER_GRADE_FIRST_ROW, LETTER_GRADE_LAST_ROW + 1):
            grades.cell(row, letter_col_idx, _letter_formula(percent_col, row))

    # Keep unused imports referenced so the template stays aligned with the patch.
    _ = (COURSE_RANGE, STATUS_RANGE, DataValidation)
    return book


def _col_letter(index: int) -> str:
    letters = ""
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def write_template(path: str | Path) -> Path:
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    build_template_workbook().save(dest)
    return dest
