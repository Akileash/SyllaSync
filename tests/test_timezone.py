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


def test_system_timezone_name_is_a_real_zone():
    from zoneinfo import ZoneInfo

    name = config.system_timezone_name()
    assert name
    ZoneInfo(name)


def test_windows_alberta_id_maps_to_edmonton():
    from syllasync.windows_tz import iana_from_windows_id

    assert iana_from_windows_id("Alberta Standard Time") == "America/Edmonton"
    assert iana_from_windows_id("Pacific Standard Time") == "America/Los_Angeles"
    assert iana_from_windows_id("Not A Real Zone") is None


def test_windows_mapping_fills_in_when_iana_sources_are_missing(monkeypatch):
    monkeypatch.setattr(config, "_windows_iana_timezone", lambda: "America/Edmonton")
    monkeypatch.delenv("TZ", raising=False)

    class _NoKey:
        tzinfo = None

    monkeypatch.setattr(config, "_valid_iana_zone", lambda name: name == "America/Edmonton")
    # Pretend tzlocal and /etc/localtime are unavailable, as on a stock Windows PC.
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "tzlocal":
            raise ImportError("tzlocal is not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setattr(config.Path, "resolve", lambda self: (_ for _ in ()).throw(OSError("no localtime")))
    assert config.system_timezone_name() == "America/Edmonton"
