"""Copy the Google Sheet data tab before a live write.

Uses the Sheets scope already requested by SyllaSync. Does not create a
Drive copy and does not print cell contents. Dry-run never calls this.
"""

from __future__ import annotations

import logging
from datetime import datetime

from .config import SHEET_BACKUP, SHEET_TAB_NAME
from .safe_text import redact_text

logger = logging.getLogger(__name__)

BACKUP_PREFIX = "SyllaSync_Backup_"


class SheetBackupError(RuntimeError):
    """Raised when a required backup cannot be created. Message has no sheet data."""


def backup_tab_name(now: datetime | None = None) -> str:
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    return f"{BACKUP_PREFIX}{stamp}"


def backup_data_tab(spreadsheet, *, tab_name: str | None = None, now: datetime | None = None) -> str:
    """Duplicate the data tab. Returns the backup tab title.

    Raises SheetBackupError when the copy cannot be made. The error text
    names the tab only; it does not include cell values.
    """
    title = tab_name or SHEET_TAB_NAME
    backup_name = backup_tab_name(now)
    try:
        source = spreadsheet.worksheet(title)
        spreadsheet.duplicate_sheet(
            source.id,
            insert_sheet_index=len(spreadsheet.worksheets()),
            new_sheet_name=backup_name,
        )
    except Exception as exc:  # noqa: BLE001
        raise SheetBackupError(
            f"Could not back up tab {title!r} before writing. "
            "The live write was skipped. "
            f"{redact_text(exc)}"
        ) from exc
    logger.info("Backed up tab %s to %s.", title, backup_name)
    return backup_name


def backup_before_write(spreadsheet, *, dry_run: bool, tab_name: str | None = None) -> str | None:
    """Create a backup unless this is a dry run or SHEET_BACKUP is off.

    Returns the backup tab name, or None when no backup was made.
    """
    if dry_run or not SHEET_BACKUP:
        return None
    return backup_data_tab(spreadsheet, tab_name=tab_name)
