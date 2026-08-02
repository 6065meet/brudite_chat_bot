"""Tests for streak logic and parse_sleep_time — pure unit tests, no AWS needed."""
from datetime import date

from src.services.habits import next_streak
from src.services.onboarding import parse_sleep_time


def test_first_log_starts_at_one():
    assert next_streak(None, 0, "2026-07-30") == 1


def test_consecutive_day_increments():
    assert next_streak("2026-07-29", 3, "2026-07-30") == 4


def test_same_day_duplicate_does_not_increment():
    assert next_streak("2026-07-30", 3, "2026-07-30") == 3


def test_same_day_duplicate_with_zero_streak_gives_one():
    assert next_streak("2026-07-30", 0, "2026-07-30") == 1


def test_gap_resets_to_one():
    assert next_streak("2026-07-27", 12, "2026-07-30") == 1


def test_month_boundary_is_consecutive():
    assert next_streak("2026-06-30", 5, "2026-07-01") == 6


def test_year_boundary_is_consecutive():
    assert next_streak("2025-12-31", 9, "2026-01-01") == 10


def test_parse_sleep_time_24h():
    t = parse_sleep_time("23:30")
    assert t == "23:30"


def test_parse_sleep_time_12h_pm():
    t = parse_sleep_time("11:30 pm")
    assert t == "23:30"


def test_parse_sleep_time_midnight_variants():
    assert parse_sleep_time("12:00 am") == "00:00"
    assert parse_sleep_time("12:00 pm") == "12:00"


def test_parse_sleep_time_rejects_garbage():
    assert parse_sleep_time("soon") is None
    assert parse_sleep_time("25:00") is None
    assert parse_sleep_time("") is None
