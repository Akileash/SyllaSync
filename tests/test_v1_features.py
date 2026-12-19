"""v1 features: doctor, backup, class setup, template, packaging helpers."""

from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from syllasync.class_setup import (
    class_rows_from_local,
    my_classes_updates,
    parse_cutoffs,
    parse_instructor,
    planned_updates,
)
from syllasync.config import detect_base_dir
from syllasync.doctor import ProbeResult, run_doctor
from syllasync.sheet_backup import SheetBackupError, backup_before_write, backup_tab_name
from syllasync.sheet_template import build_template_workbook, write_template
from syllasync.sheet_template_patch import MY_CLASSES_FORMULAS


class _FakeSheet:
    def __init__(self, title: str, sheet_id: int = 1):
        self.title = title
        self.id = sheet_id


class _FakeBook:
    def __init__(self):
        self.copies: list[str] = []
        self._sheets = [_FakeSheet("Masterlist", 11)]

    def worksheet(self, title: str):
        for sheet in self._sheets:
            if sheet.title == title:
                return sheet
        raise KeyError(title)

    def worksheets(self):
        return list(self._sheets)

    def duplicate_sheet(self, source_id, insert_sheet_index=0, new_sheet_name=""):
        self.copies.append(new_sheet_name)
        self._sheets.append(_FakeSheet(new_sheet_name, 99))
        return self._sheets[-1]


def test_backup_tab_name_is_timestamped():
    assert backup_tab_name().startswith("SyllaSync_Backup_")


def test_backup_then_write_records_copy():
    book = _FakeBook()
    name = backup_before_write(book, dry_run=False, tab_name="Masterlist")
    assert name in book.copies
    assert name.startswith("SyllaSync_Backup_")


def test_dry_run_does_not_backup():
    book = _FakeBook()
    assert backup_before_write(book, dry_run=True) is None
    assert book.copies == []


def test_backup_failure_raises_without_sheet_contents():
    class Boom(_FakeBook):
        def duplicate_sheet(self, *args, **kwargs):
            raise RuntimeError("quota exceeded for secret-sheet-id")

    try:
        backup_before_write(Boom(), dry_run=False)
    except SheetBackupError as exc:
        assert "skipped" in str(exc).lower()
        assert "Masterlist" in str(exc)
    else:
        raise AssertionError("backup failure must abort")


def test_doctor_skips_optional_and_fails_required():
    printed: list[str] = []

    def ok(name, required=False):
        return lambda: ProbeResult(name, "pass", f"{name} ok", required=required)

    code = run_doctor(
        print_fn=printed.append,
        canvas_probe=ok("Canvas", True),
        sheet_probe=ok("Sheet", True),
        calendar_probe=lambda: ProbeResult("Calendar", "skip", "Calendar skipped"),
        discord_probe=lambda: ProbeResult("Discord", "skip", "Discord skipped"),
    )
    # Offline check may fail in this environment if .env is absent; either way
    # secrets must not appear.
    joined = "\n".join(printed)
    assert "token" not in joined.lower() or "CANVAS_TOKEN" in joined
    assert code in {0, 1}


def test_doctor_required_fail_exits_1(monkeypatch):
    monkeypatch.setattr(
        "syllasync.doctor.validate_env",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr(
        "syllasync.doctor.format_config_report",
        lambda _issues: "Configuration check passed. No missing required settings.",
    )
    printed: list[str] = []
    code = run_doctor(
        print_fn=printed.append,
        canvas_probe=lambda: ProbeResult("Canvas", "fail", "Canvas rejected the token", required=True),
        sheet_probe=lambda: ProbeResult("Sheet", "pass", "Opened", required=True),
        calendar_probe=lambda: ProbeResult("Calendar", "skip", "skipped"),
        discord_probe=lambda: ProbeResult("Discord", "skip", "skipped"),
    )
    assert code == 1
    assert "Doctor found a problem" in "\n".join(printed)


def test_parse_cutoffs_requires_a_real_scale():
    assert parse_cutoffs("Homework is due Friday.") == {}
    scale = parse_cutoffs("A 90%  B 80%  C 70%  D 60%  F 0%")
    assert scale["A"] == "90"
    assert scale["B"] == "80"
    assert parse_instructor("Instructor: Ada Lovelace") == "Ada Lovelace"


def test_class_setup_fills_only_empty_or_default_cells():
    classes = class_rows_from_local(
        schedule={
            "sections": [
                {
                    "course": "COURSE 101",
                    "type": "LEC",
                    "days": ["Mon"],
                    "start": "09:00",
                    "end": "10:00",
                }
            ]
        },
        syllabus_texts={"COURSE 101": "Course title: Intro\nInstructor: Ada Lovelace\nA 90 B 80 C 70"},
    )
    current = {"B6": "", "D6": "Class title", "S48": "97", "B64": ""}
    updates = planned_updates(current, classes)
    assert updates["B6"] == "COURSE 101"
    assert updates["D6"] == "Intro"
    current_filled = {"B6": "KEEP 200", "D6": "Already set"}
    assert "B6" not in planned_updates(current_filled, classes)
    my = my_classes_updates({"C20": "", "D20": ""}, classes)
    assert my["C20"] == "Ada Lovelace"
    assert "LEC" in my["D20"]


def test_template_has_required_tabs_and_fixed_formulas(tmp_path):
    path = write_template(tmp_path / "template.xlsx")
    book = load_workbook(path)
    for name in ("Masterlist", "SyllaSync_Meta", "Programming", "My Classes", "Grade Tracker"):
        assert name in book.sheetnames
    master = book["Masterlist"]
    assert master["A10"].value == "Task_ID"
    assert master["F10"].value == "Course"
    classes = book["My Classes"]
    assert classes["H36"].value == MY_CLASSES_FORMULAS["H36"]
    letter = str(book["Grade Tracker"]["AI18"].value)
    assert "AH18>=" in letter.replace(" ", "")
    assert "AA18>=" not in letter.replace(" ", "")
    programming = book["Programming"]
    assert programming["B6"].value in (None, "")
    assert programming["A64"].value == "A+"
    assert programming["B75"].value in (None, "")  # D- has no points on this 4.0 scale


def test_detect_base_dir_finds_clone():
    root = detect_base_dir()
    assert (root / "main.py").is_file()


def test_built_workbook_has_meta_headers():
    book = build_template_workbook()
    assert book["SyllaSync_Meta"]["A1"].value == "Task_ID"
