"""Template formula fixes. No network and no live spreadsheet."""

from __future__ import annotations

import json
from pathlib import Path

from syllasync.sheet_template_patch import (
    LETTER_GRADE_FIRST_ROW,
    LETTER_GRADE_LAST_ROW,
    MY_CLASSES_FORMULAS,
    apply_to_spreadsheet,
    d28_needs_percent,
    fix_class5_letter_formula,
    letter_updates,
    patch_user_sheet,
    pattern_from_grid_metadata,
)

_AI18 = (
    'IF(ISBLANK(AF18)=TRUE,"",IFS(AH18>=Programming!$S$48,"A+",'
    'AH18>=Programming!$S$49,"A",AH18>=Programming!$S$50,"A-",'
    'AH18>=Programming!$S$51,"B+",AH18>=Programming!$S$52,"B",'
    'AH18>=Programming!$S$53,"B-",AH18>=Programming!$S$54,"C+",'
    'AA18>=Programming!$S$55,"C",AH18>=Programming!$S$56,"C-",'
    'AH18>=Programming!$S$57,"D+",AH18>=Programming!$S$58,"D",'
    'AH18>=Programming!$S$59,"D-",AH18>Programming!$S$60,"F"))'
)


class _Sheet:
    def __init__(self, title: str, formulas: dict[str, str], pattern: str | None = None):
        self.title = title
        self.formulas = dict(formulas)
        self.pattern = pattern
        self.writes: list[dict[str, str]] = []
        self.formats: list[tuple[str, dict]] = []

    def get(self, a1_range: str, value_render_option: str | None = None):
        assert value_render_option == "FORMULA"
        start, end = a1_range.split(":")
        column = "".join(ch for ch in start if ch.isalpha())
        first = int("".join(ch for ch in start if ch.isdigit()))
        last = int("".join(ch for ch in end if ch.isdigit()))
        rows = []
        for row in range(first, last + 1):
            rows.append([self.formulas.get(f"{column}{row}", "")])
        return rows

    def batch_get(self, cells, value_render_option: str | None = None):
        assert value_render_option == "FORMULA"
        return [[[self.formulas.get(cell, "")]] for cell in cells]

    def batch_update(self, payload, value_input_option: str | None = None):
        assert value_input_option == "USER_ENTERED"
        for item in payload:
            formula = item["values"][0][0]
            self.formulas[item["range"]] = formula
            self.writes.append({item["range"]: formula})

    def format(self, a1: str, fmt: dict):
        self.formats.append((a1, fmt))
        self.pattern = fmt["numberFormat"]["pattern"]

    def number_format_pattern(self, _a1: str) -> str | None:
        return self.pattern


class _Book:
    def __init__(self, sheets: dict[str, _Sheet]):
        self.sheets = sheets

    def worksheet(self, title: str):
        if title not in self.sheets:
            raise type("WorksheetNotFound", (Exception,), {})(title)
        return self.sheets[title]


def _broken_letters() -> dict[str, str]:
    formulas = {}
    for row in range(LETTER_GRADE_FIRST_ROW, LETTER_GRADE_LAST_ROW + 1):
        formulas[f"AI{row}"] = (
            _AI18.replace("AA18", f"AA{row}")
            .replace("AF18", f"AF{row}")
            .replace("AH18", f"AH{row}")
        )
    return formulas


def test_letter_span_is_284_class5_rows():
    assert LETTER_GRADE_LAST_ROW - LETTER_GRADE_FIRST_ROW + 1 == 284


def test_class5_letter_formula_points_at_ah_not_aa():
    fixed = fix_class5_letter_formula(_AI18, 18)
    assert fixed is not None
    assert 'AH18>=Programming!$S$55,"C"' in fixed
    assert "AA18" not in fixed
    assert fix_class5_letter_formula(fixed, 18) is None


def test_letter_updates_cover_every_broken_row_and_are_idempotent():
    current = _broken_letters()
    updates = letter_updates(current)
    assert len(updates) == 284
    assert "AA301" not in updates["AI301"]
    assert 'AH301>=Programming!$S$55,"C"' in updates["AI301"]
    assert letter_updates(updates) == {}


def test_apply_patches_counters_and_percent_then_stops():
    grade = _Sheet("Grade Tracker", _broken_letters())
    classes = _Sheet(
        "My Classes",
        {
            "H27": "=COUNTIF(Masterlist!F11:F250,B5)",
            "H36": '=COUNTIFS(Masterlist!J11:J1251,F7,Masterlist!F11:F1251,"Submitted")',
            "H37": "=COUNTIF(Masterlist!J11:J1251,F7)",
            "D47": "=COUNTIF(Masterlist!B11:B1251,B8)",
            "H46": '=COUNTIFS(Masterlist!J11:J1251,B9,Masterlist!F11:F1251,"Submitted")',
            "H47": "=COUNTIF(Masterlist!J11:J1251,B9)",
        },
        pattern="General",
    )
    changes, skipped = apply_to_spreadsheet(_Book({"Grade Tracker": grade, "My Classes": classes}))
    assert skipped == []
    assert any("284" in note for note in changes)
    assert classes.formulas["H36"] == MY_CLASSES_FORMULAS["H36"]
    assert "Submitted" in classes.formulas["H36"]
    assert "F11:F1240" in classes.formulas["H27"]
    assert "F11:F1240" in classes.formulas["H37"]
    assert "F11:F1240" in classes.formulas["D47"]
    assert "F11:F1240" in classes.formulas["H46"]
    assert "F11:F1240" in classes.formulas["H47"]
    assert classes.formulas["H37"] == "=COUNTIF(Masterlist!F11:F1240,B7)"
    assert classes.pattern == "0.00%"
    assert d28_needs_percent("0.00%") is False

    again, skipped_again = apply_to_spreadsheet(_Book({"Grade Tracker": grade, "My Classes": classes}))
    assert again == []
    assert skipped_again == []
    assert classes.formats  # first pass formatted D28
    written_after = len(classes.writes)
    apply_to_spreadsheet(_Book({"Grade Tracker": grade, "My Classes": classes}))
    assert len(classes.writes) == written_after


def test_missing_tabs_are_not_created():
    changes, skipped = apply_to_spreadsheet(_Book({}))
    assert changes == []
    assert any("Grade Tracker" in note for note in skipped)
    assert any("My Classes" in note for note in skipped)


def test_pattern_parser_reads_user_entered_format():
    meta = {
        "sheets": [
            {
                "data": [
                    {
                        "rowData": [
                            {"values": [{"userEnteredFormat": {"numberFormat": {"pattern": "0.00%"}}}]}
                        ]
                    }
                ]
            }
        ]
    }
    assert pattern_from_grid_metadata(meta) == "0.00%"
    assert pattern_from_grid_metadata({}) is None


def test_patch_skips_do_not_echo_secrets(tmp_path: Path, capsys):
    secret = "test-only-oauth-client-secret"
    payload = {
        "installed": {
            "client_id": "100000000000-testonly.apps.googleusercontent.com",
            "client_secret": secret,
        }
    }
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    message = patch_user_sheet(path, "sheet-id-not-live")
    captured = capsys.readouterr()
    assert "token.json" in message
    assert secret not in message
    assert secret not in captured.out
    assert secret not in captured.err
    assert patch_user_sheet(tmp_path / "missing.json", "your_google_sheet_id").startswith(
        "Sheet formula patch skipped"
    )
