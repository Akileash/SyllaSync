"""LOCAL_TIMEZONE: explicit config wins, otherwise the system zone."""

from __future__ import annotations

import sys

import pytest

from syllasync import config


def test_unset_timezone_uses_system_zone(monkeypatch):
    monkeypatch.delenv("LOCAL_TIMEZONE", raising=False)
    monkeypatch.setattr(config, "system_timezone_name", lambda: "Pacific/Auckland")
    assert config.resolve_local_timezone() == "Pacific/Auckland"


def test_explicit_timezone_wins_over_system_zone(monkeypatch):
    monkeypatch.setenv("LOCAL_TIMEZONE", "Europe/Berlin")
    monkeypatch.setattr(config, "system_timezone_name", lambda: "Pacific/Auckland")
    assert config.resolve_local_timezone() == "Europe/Berlin"
    assert config.resolve_local_timezone("America/Chicago") == "America/Chicago"


def test_blank_explicit_timezone_falls_through_to_system(monkeypatch):
    monkeypatch.setattr(config, "system_timezone_name", lambda: "Pacific/Auckland")
    assert config.resolve_local_timezone("  ") == "Pacific/Auckland"


def test_unknown_system_zone_does_not_default_to_edmonton(monkeypatch):
    monkeypatch.delenv("LOCAL_TIMEZONE", raising=False)
    monkeypatch.setattr(config, "system_timezone_name", lambda: None)
    assert config.resolve_local_timezone() == ""


def test_tzdata_warning_only_for_alberta_zones(monkeypatch):
    monkeypatch.setattr(config, "tzdata_is_old", lambda installed=None: True)
    monkeypatch.setattr(config, "installed_tzdata_version", lambda: "2024.1")
    monkeypatch.setattr(config, "LOCAL_TIMEZONE", "Europe/Berlin")
    assert config.tzdata_warning_message() is None

    monkeypatch.setattr(config, "LOCAL_TIMEZONE", "America/Edmonton")
    message = config.tzdata_warning_message()
    assert message is not None
    assert "America/Edmonton" in message
    assert "2026.5" in message

    monkeypatch.setattr(config, "LOCAL_TIMEZONE", "Canada/Mountain")
    assert config.tzdata_warning_message() is not None

    monkeypatch.setattr(config, "tzdata_is_old", lambda installed=None: False)
    assert config.tzdata_warning_message() is None


@pytest.mark.skipif(sys.platform == "win32", reason="IANA name is read from /etc/localtime")
def test_system_timezone_name_is_a_real_zone():
    from zoneinfo import ZoneInfo

    name = config.system_timezone_name()
    assert name
    ZoneInfo(name)
