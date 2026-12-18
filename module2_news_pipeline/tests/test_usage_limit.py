import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "llm_review"))

import usage_limit as mod

NOW = datetime(2026, 12, 17, 18, 50, tzinfo=timezone.utc)
MARGIN = mod.MARGIN_SECONDS


def test_session_limit_same_day():
    text = "You've hit your session limit · resets 11:30pm (UTC)"
    assert mod.wait_seconds(text, NOW) == (4 * 3600 + 40 * 60) + MARGIN


def test_limit_without_minutes():
    text = "You've hit your session limit · resets 11pm (UTC)"
    assert mod.wait_seconds(text, NOW) == (4 * 3600 + 10 * 60) + MARGIN


def test_reset_time_already_passed_today_means_tomorrow():
    text = "You've hit your session limit · resets 6pm (UTC)"
    assert mod.wait_seconds(text, NOW) == (23 * 3600 + 10 * 60) + MARGIN


def test_reset_in_named_timezone():
    # 03:50 KST에 걸려 08:30 KST에 풀린다.
    text = "You've hit your session limit · resets 8:30am (Asia/Seoul)"
    assert mod.wait_seconds(text, NOW) == (4 * 3600 + 40 * 60) + MARGIN


def test_twelve_am_and_pm():
    assert mod.wait_seconds("You've hit your session limit · resets 12am (UTC)", NOW) == (5 * 3600 + 10 * 60) + MARGIN
    noon = datetime(2026, 12, 17, 11, 0, tzinfo=timezone.utc)
    assert mod.wait_seconds("You've hit your session limit · resets 12pm (UTC)", noon) == 3600 + MARGIN


def test_weekly_limit_with_date_is_long_wait():
    text = "You've hit your weekly limit · resets Dec 21, 9am (UTC)"
    assert mod.wait_seconds(text, NOW) > 3 * 24 * 3600


def test_not_a_limit_message():
    assert mod.wait_seconds("API Error: 529 overloaded", NOW) is None
    assert mod.wait_seconds("", NOW) is None
    assert mod.wait_seconds("resets 11pm (UTC)", NOW) is None


def test_limit_without_reset_time():
    assert mod.wait_seconds("You've hit your session limit", NOW) is None


def test_cli_takes_longest_wait(tmp_path, capsys, monkeypatch):
    class FixedNow(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(mod, "datetime", FixedNow)
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    c = tmp_path / "c.json"
    a.write_text(json.dumps({"result": "You've hit your session limit · resets 11pm (UTC)"}))
    b.write_text(json.dumps({"result": "You've hit your session limit · resets 11:30pm (UTC)"}))
    c.write_text(json.dumps({"result": "done", "is_error": False}))
    assert mod.main(["wait-seconds", str(a), str(b), str(c), str(tmp_path / "missing.json")]) == 0
    assert int(capsys.readouterr().out) == 4 * 3600 + 40 * 60 + MARGIN


def test_cli_no_limit(tmp_path):
    c = tmp_path / "c.json"
    c.write_text(json.dumps({"result": "done"}))
    assert mod.main(["wait-seconds", str(c)]) == 1
