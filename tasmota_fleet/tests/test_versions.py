from datetime import datetime, timedelta, timezone

from tasmota_fleet.config import Options, password_problem
from tasmota_fleet.fleet import Fleet, same_value
from tasmota_fleet.store import flatten_sensors
from tasmota_fleet.versions import (Release, auto_update_reason, in_window, is_older, parse_version,
                                    release_ota_url)

NOW = datetime(2026, 12, 19, 5, 30, tzinfo=timezone.utc)  # a Saturday


def rel(age_h):
    return Release("16.0.0", NOW - timedelta(hours=age_h), "u")


def test_parse_and_compare():
    assert parse_version("15.4.0.2(release-tasmota)") == (15, 4, 0, 2)
    assert parse_version("16.0.0") == (16, 0, 0, 0)
    assert is_older("15.4.0.2", "16.0.0")
    assert not is_older("16.0.0", "16.0.0")
    assert not is_older("16.0.0.1", "16.0.0")
    assert not is_older("", "16.0.0")


def test_release_ota_url():
    assert release_ota_url("http://ota.tasmota.com/tasmota/tasmota.bin.gz") == \
        "http://ota.tasmota.com/tasmota/release/tasmota.bin.gz"
    assert release_ota_url("http://ota.tasmota.com/tasmota/release/tasmota-sensors.bin.gz") == \
        "http://ota.tasmota.com/tasmota/release/tasmota-sensors.bin.gz"
    assert release_ota_url("https://ota.tasmota.com/tasmota32/development/tasmota32.bin") == \
        "https://ota.tasmota.com/tasmota32/release/tasmota32.bin"
    assert release_ota_url("http://192.168.1.5/my.bin") is None


def test_policy():
    kw = dict(now=NOW, min_age_h=48, online=True, flag="")
    assert auto_update_reason(installed="15.4.0", release=rel(72), **kw) is None
    assert auto_update_reason(installed="15.4.0", release=rel(10), **kw) == "too_new"
    assert auto_update_reason(installed="16.0.0", release=rel(72), **kw) == "current"
    assert auto_update_reason(installed="11.1.0", release=rel(72), **kw) == "migration_path"
    assert auto_update_reason(installed="15.4.0", release=rel(72), **{**kw, "flag": "skip"}) == "skip"
    assert auto_update_reason(installed="15.4.0", release=rel(72), **{**kw, "online": False}) == "offline"
    # winter devices are updated when they are online
    assert auto_update_reason(installed="15.4.0", release=rel(72), **{**kw, "flag": "winter"}) is None


def test_window():
    sat = datetime(2026, 12, 19, 5, 30)
    assert in_window(sat, ["sat"], "05:00", "07:00")
    assert not in_window(sat, ["sun"], "05:00", "07:00")
    assert not in_window(sat.replace(hour=7), ["sat"], "05:00", "07:00")
    assert in_window(sat.replace(hour=23), ["sat"], "22:00", "02:00")


def test_fill_and_compare():
    dev = {"name": "Pumpe", "mac": "aabbccddeeff", "ip": "1.2.3.4"}
    assert Fleet.fill("tas-{{mac6}} {{name}} {{x}}", dev) == "tas-ddeeff Pumpe {{x}}"
    assert same_value("SetOption19", "1", "ON")
    assert same_value("PowerOnState", "3", 3)
    assert not same_value("Sleep", "50", 10)
    assert same_value("Rule1", "on a do b endon", {"Rules": "ON a DO b ENDON", "State": "OFF"})
    assert same_value("Rule1", "1", {"Rules": "x", "State": "ON"})


def test_sensors_and_options(tmp_path):
    assert flatten_sensors({"Time": "t", "AM2301": {"Temperature": 21.5, "Id": "x"}, "TempUnit": "C"}) == \
        {"AM2301.Temperature": 21.5}
    p = tmp_path / "options.json"
    p.write_text('{"ota_days": ["sat", "xyz"], "unknown": 1, "backup_keep": 5}')
    o = Options.load(p)
    assert o.ota_days == ["sat"] and o.backup_keep == 5
    assert password_problem("a;b") and password_problem("x" * 33) and not password_problem("geheim123")
