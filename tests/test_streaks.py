from datetime import date

from src.services.habits import next_streak
from src.services.onboarding import parse_sleep_time


def test_first_log_starts_at_one():
    assert next_streak(None, 0, date(2026, 7, 30)) == 1


def test_consecutive_day_increments():
    assert next_streak(date(2026, 7, 29), 3, date(2026, 7, 30)) == 4


def test_same_day_duplicate_does_not_increment():
    assert next_streak(date(2026, 7, 30), 3, date(2026, 7, 30)) == 3


def test_same_day_duplicate_with_zero_streak_gives_one():
    assert next_streak(date(2026, 7, 30), 0, date(2026, 7, 30)) == 1


def test_gap_resets_to_one():
    assert next_streak(date(2026, 7, 27), 12, date(2026, 7, 30)) == 1


def test_month_boundary_is_consecutive():
    assert next_streak(date(2026, 6, 30), 5, date(2026, 7, 1)) == 6


def test_year_boundary_is_consecutive():
    assert next_streak(date(2025, 12, 31), 9, date(2026, 1, 1)) == 10


def test_parse_sleep_time_24h():
    t = parse_sleep_time("23:30")
    assert (t.hour, t.minute) == (23, 30)


def test_parse_sleep_time_12h_pm():
    t = parse_sleep_time("11:30 pm")
    assert (t.hour, t.minute) == (23, 30)


def test_parse_sleep_time_midnight_variants():
    assert parse_sleep_time("12:00 am").hour == 0
    assert parse_sleep_time("12:00 pm").hour == 12


def test_parse_sleep_time_rejects_garbage():
    assert parse_sleep_time("soon") is None
    assert parse_sleep_time("25:00") is None
    assert parse_sleep_time("") is None
