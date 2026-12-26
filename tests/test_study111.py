import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import study111 as s


def test_clean_skips_halted_days():
    assert s.clean([{"date": "a", "adjusted_close": 1, "volume": 5}, {"date": "b", "adjusted_close": 1, "volume": 0},
                    {"date": "c", "adjusted_close": None, "volume": 5}]) == [("a", 1)]


def test_week_change_needs_both_days():
    assert round(s.week_change({"a": 100, "b": 99}, "a", "b"), 6) == -1
    assert s.week_change({"a": 100}, "a", "b") is None


def test_compare():
    assert s.compare(-0.97, -0.975, 0.06) == "OK"
    assert s.compare(1, None, 0.06) == "NO DATA"
    assert s.compare(1, 2, 0.06).startswith("DIFF")


def test_week_change_short_week():
    # 2026-12-26: Christmas week ends on Thursday; base must be the previous Friday, not "last - 7 days"
    assert round(s.week_change({"2026-12-18": 100, "2026-12-24": 102.72}, "2026-12-18", "2026-12-24"), 2) == 2.72
