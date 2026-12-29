import datetime as dt
import json
import re
from pathlib import Path

import pytest

from macmon_core import phone


class Fake:
    """A phone: settings in a dict, and optionally keys it refuses to change."""
    def __init__(self, **kv):
        self.s = {k.replace("__", "/"): v for k, v in kv.items()}
        self.stuck, self.cmds = set(), []

    def __call__(self, cmd):
        self.cmds.append(cmd)
        w = cmd.split()
        if w[:2] == ["settings", "get"]:
            return self.s.get(f"{w[2]}/{w[3]}", "null") + "\n"
        if w[:2] == ["settings", "put"] and f"{w[2]}/{w[3]}" not in self.stuck:
            self.s[f"{w[2]}/{w[3]}"] = w[4]
        if w[:2] == ["settings", "delete"]:
            self.s.pop(f"{w[2]}/{w[3]}", None)
        return ""


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setattr(phone, "MACMON_DIR", tmp_path)


def steps(f, brand="samsung"):
    return {s["id"]: s for s in phone.plan(f, brand)}


def test_the_app_ships_the_same_list():
    app = Path(__file__).parents[1] / "apps/android/app/src/main/assets/phone_settings.json"
    assert json.loads(app.read_text("utf-8")) == json.loads(phone.CATALOG.read_text("utf-8"))


def test_catalog_is_complete_and_bilingual():
    seen = set()
    for it in phone.catalog():
        assert it["id"] not in seen
        seen.add(it["id"])
        assert it["title"]["en"] and it["title"]["fr"] and it["why"]["en"] and it["why"]["fr"]
        assert ("ok" in it) != ("max" in it)
        assert it["absent"] in ("ok", "skip", "unset")
        assert "\u2014" not in json.dumps(it, ensure_ascii=False)
        if "target" in it:      # the value we write must be one we call good
            assert phone._good(it, it["target"]) is True


def test_plan_only_reads():
    f = Fake(global__stay_on_while_plugged_in="15", system__screen_off_timeout="600000")
    got = steps(f)
    assert got["stay_awake"]["state"] == "fix" and got["screen_timeout"]["state"] == "fix"
    assert all(c.startswith("settings get") for c in f.cmds)


def test_missing_setting_is_left_out_and_default_is_fine():
    got = steps(Fake())
    assert "charge_limit" not in got            # not on this phone
    assert got["adaptive_battery"]["state"] == "ok"  # never touched = Android's default, on


def test_samsung_only_settings_stay_on_samsung():
    assert "charge_limit" not in steps(Fake(global__protect_battery="0"), brand="google")
    assert steps(Fake(global__protect_battery="0"))["charge_limit"]["state"] == "manual"


def test_apply_verifies_saves_and_undoes():
    f = Fake(global__stay_on_while_plugged_in="15", global__wifi_scan_always_enabled="1")
    res = phone.apply("X1", f, phone.plan(f, "samsung"))
    assert [r["id"] for r in res if r["ok"]] == ["stay_awake"]
    assert f.s["global/wifi_scan_always_enabled"] == "1"    # a choice is never applied by itself
    phone.apply("X1", f, phone.plan(f, "samsung"), also=["wifi_scan", "animations"])
    assert f.s["global/window_animation_scale"] == "0.5"
    assert all(r["ok"] for r in phone.undo("X1", f))
    assert f.s == {"global/stay_on_while_plugged_in": "15", "global/wifi_scan_always_enabled": "1"}
    assert phone.undo("X1", f) == []


def test_a_phone_that_keeps_its_value_is_not_reported_as_done():
    f = Fake(global__stay_on_while_plugged_in="15")
    f.stuck.add("global/stay_on_while_plugged_in")
    (res,) = phone.apply("X1", f, phone.plan(f, "samsung"))
    assert res["ok"] is False and res["error"]


def test_the_first_original_is_kept_on_a_second_run():
    f = Fake(global__stay_on_while_plugged_in="15")
    phone.apply("X1", f, phone.plan(f, "samsung"))
    f.s["global/stay_on_while_plugged_in"] = "3"
    phone.apply("X1", f, phone.plan(f, "samsung"))
    phone.undo("X1", f)
    assert f.s["global/stay_on_while_plugged_in"] == "15"


def test_journal_name_hides_the_serial():
    assert "SERIAL42" not in str(phone._journal("SERIAL42"))


def test_odd_value_never_reaches_the_phone():
    f = Fake()
    assert phone._write(f, "global", "x", "1; reboot") is False
    assert not f.cmds


@pytest.mark.parametrize("bad", ["a b", "x;y", "$(id)"])
def test_serial_is_checked(bad):
    with pytest.raises(phone.PhoneError):
        phone.pick(bad)


def test_two_phones_is_a_question_not_a_guess(monkeypatch):
    monkeypatch.setattr(phone, "devices", lambda: [
        {"serial": "A", "state": "device", "model": ""}, {"serial": "B", "state": "device", "model": ""}])
    with pytest.raises(phone.PhoneError, match="--serial"):
        phone.pick(None)


def test_battery_reading_and_unknowns():
    b = phone.battery(lambda c: "  USB powered: true\n  status: 2\n  health: 2\n  level: 58\n"
                                "  temperature: 311\n  mSavedBatteryAsoc: [96]\n")
    assert (b["level"], b["temp_c"], b["charging"], b["health"], b["capacity_left_pct"]) == (58, 31.1, True, "good", 96)
    assert b["cycles"] is None and b["voltage_mv"] is None
    assert phone.battery(lambda c: "")["level"] is None


def test_patch_age():
    assert phone.patch_age_days("2026-12-05", dt.date(2026, 12, 29)) == 24
    assert phone.patch_age_days("") is None


def test_no_adb_is_said_plainly(monkeypatch, capsys):
    monkeypatch.setattr(phone, "adb_path", lambda: None)
    assert phone.run_phone(json_out=True) == 2
    assert re.search("adb is not installed", capsys.readouterr().out)
