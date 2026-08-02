from collections import Counter
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from src.db.models import Base, ReadingLog, User
from src.google_chat import cards
from src.services import digest, habits


FIXED_TODAY = date(2026, 8, 3)  # Monday


@pytest.fixture
def fixed_today(monkeypatch):
    """Freeze digest's idea of 'now' to a known Monday."""

    def fake_now(tz_name: str | None = None) -> datetime:
        return datetime.combine(FIXED_TODAY, datetime.min.time())

    monkeypatch.setattr(habits, "user_now", fake_now)
    monkeypatch.setattr(digest.habits, "user_now", fake_now)


@pytest.fixture
def db_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src.config import settings
    from src.db.session import engine

    # Use the configured DB so JSONB/PostgreSQL-specific types work.
    Base.metadata.create_all(engine)
    connection = engine.connect()
    transaction = connection.begin()
    Session = sessionmaker(bind=connection, autoflush=False, expire_on_commit=False)
    session = Session()
    yield session
    session.close()
    transaction.rollback()
    connection.close()


def make_log(log_date, is_vague=False, book="Book"):
    return ReadingLog(
        user_id=1,
        book_title=book,
        chapter="ch1",
        summary_text="summary",
        quality_score=4 if not is_vague else 1,
        is_vague=is_vague,
        space_id="spaces/TEST",
        log_date=log_date,
    )


# ---------------------------------------------------------------------------
# Date range helpers
# ---------------------------------------------------------------------------

def test_date_range_day(fixed_today):
    start, end = digest._date_range("day", "Asia/Kolkata")
    assert start == end == FIXED_TODAY


def test_date_range_week(fixed_today):
    start, end = digest._date_range("week", "Asia/Kolkata")
    assert start.weekday() == 0  # Monday
    assert (end - start).days == 6
    assert start == FIXED_TODAY


def test_date_range_month(fixed_today):
    start, end = digest._date_range("month", "Asia/Kolkata")
    assert start == date(2026, 8, 1)
    assert end == date(2026, 8, 31)


def test_period_title():
    assert digest._period_title("day") == "Today"
    assert digest._period_title("week") == "This Week"
    assert digest._period_title("month") == "This Month"
    assert digest._period_title(None) == "All Time"


# ---------------------------------------------------------------------------
# Day statuses and grid
# ---------------------------------------------------------------------------

def test_day_statuses_counts_vague_and_logged():
    logs = [
        make_log(date(2026, 8, 1), is_vague=False),
        make_log(date(2026, 8, 1), is_vague=True),
        make_log(date(2026, 8, 2), is_vague=True),
    ]
    result = digest._day_statuses(logs, date(2026, 8, 1), date(2026, 8, 3))
    assert result["total_logs"] == 3
    assert result["days_logged"] == 2
    assert result["days_non_vague"] == 1
    assert result["statuses"][date(2026, 8, 1)] == "logged"
    assert result["statuses"][date(2026, 8, 2)] == "vague"
    assert result["statuses"][date(2026, 8, 3)] == "missed"
    assert result["missed_dates"] == [date(2026, 8, 3)]


def test_status_grid_week():
    statuses = {
        date(2026, 8, 3): "logged",
        date(2026, 8, 4): "missed",
        date(2026, 8, 5): "logged",
        date(2026, 8, 6): "logged",
        date(2026, 8, 7): "missed",
        date(2026, 8, 8): "logged",
        date(2026, 8, 9): "missed",
    }
    grid = digest._status_grid(statuses, "week")
    assert len(grid) == 2
    assert "✅" in grid[1] and "❌" in grid[1]


def test_status_grid_day():
    statuses = {date(2026, 8, 3): "logged"}
    grid = digest._status_grid(statuses, "day")
    assert grid == ["Mon 03: ✅"]


# ---------------------------------------------------------------------------
# Streak helpers
# ---------------------------------------------------------------------------

def test_current_reading_streak_counts_back_from_most_recent_log():
    logs = [
        make_log(FIXED_TODAY),
        make_log(FIXED_TODAY - timedelta(days=1)),
        make_log(FIXED_TODAY - timedelta(days=2)),
        make_log(FIXED_TODAY - timedelta(days=4)),
    ]
    assert digest._current_reading_streak(logs) == 3


def test_current_reading_streak_starts_at_one_from_a_single_log():
    logs = [make_log(FIXED_TODAY - timedelta(days=1))]
    assert digest._current_reading_streak(logs) == 1


def test_longest_streak_in_period():
    statuses = {
        date(2026, 8, 1): "logged",
        date(2026, 8, 2): "logged",
        date(2026, 8, 3): "missed",
        date(2026, 8, 4): "logged",
        date(2026, 8, 5): "vague",
    }
    assert digest._longest_streak_in_period(statuses) == 2


# ---------------------------------------------------------------------------
# User stats data
# ---------------------------------------------------------------------------

def test_user_stats_data_is_isolated(fixed_today, db_session):
    alice = User(google_user_id="alice", display_name="Alice", timezone="Asia/Kolkata")
    bob = User(google_user_id="bob", display_name="Bob", timezone="Asia/Kolkata")
    db_session.add_all([alice, bob])
    db_session.flush()

    alice_log = ReadingLog(
        user_id=alice.id,
        book_title="Book",
        chapter="ch1",
        summary_text="ok",
        quality_score=4,
        is_vague=False,
        space_id="spaces/TEST",
        log_date=FIXED_TODAY,
    )
    bob_log = ReadingLog(
        user_id=bob.id,
        book_title="Other",
        chapter="ch2",
        summary_text="ok",
        quality_score=4,
        is_vague=False,
        space_id="spaces/TEST",
        log_date=FIXED_TODAY,
    )
    db_session.add_all([alice_log, bob_log])
    db_session.commit()

    data = digest.user_stats_data(db_session, alice, "week")
    assert data["name"] == "Alice"
    assert data["total_logs"] == 1
    assert data["books"] == ["Book"]


# ---------------------------------------------------------------------------
# Admin stats data
# ---------------------------------------------------------------------------

def test_admin_stats_data_includes_zero_log_members(fixed_today, db_session, monkeypatch):
    alice = User(google_user_id="alice", display_name="Alice", timezone="Asia/Kolkata")
    db_session.add(alice)
    db_session.flush()

    db_session.add(
        ReadingLog(
            user_id=alice.id,
            book_title="Book",
            chapter="ch1",
            summary_text="ok",
            quality_score=4,
            is_vague=False,
            space_id="spaces/TEST",
            log_date=FIXED_TODAY,
        )
    )
    db_session.commit()

    def fake_members(space_name):
        return [
            {"google_user_id": "alice", "display_name": "Alice", "email": ""},
            {"google_user_id": "bob", "display_name": "Bob", "email": "bob@example.com"},
        ]

    monkeypatch.setattr(digest, "list_space_members", fake_members)

    data = digest.admin_stats_data(
        db_session, "week", "spaces/TEST", "admin@example.com", "Asia/Kolkata"
    )
    names_logged = {r["name"] for r in data["logged"]}
    names_not_logged = {r["name"] for r in data["not_logged"]}
    assert names_logged == {"Alice"}
    assert names_not_logged == {"Bob"}

    alice_row = next(r for r in data["logged"] if r["name"] == "Alice")
    assert alice_row["total_logs"] == 1
    assert alice_row["current_streak"] >= 0
    # Bob has no logs so he is in not_logged
    bob_row = next(r for r in data["not_logged"] if r["name"] == "Bob")
    assert bob_row["name"] == "Bob"


# ---------------------------------------------------------------------------
# Card rendering
# ---------------------------------------------------------------------------

def _find_widgets(card: dict) -> list[dict]:
    widgets = []
    for section in card.get("card", {}).get("sections", []):
        widgets.extend(section.get("widgets", []))
    return widgets


def test_user_stats_card_has_no_table_widgets():
    data = {
        "period_label": "This Week",
        "start": date(2026, 8, 3),
        "end": date(2026, 8, 9),
        "name": "Alice",
        "total_logs": 3,
        "days_logged": 2,
        "days_non_vague": 2,
        "current_streak": 1,
        "longest_streak": 2,
        "missed_dates": "Tue 04",
        "grid": ["Mon 03 · Tue 04", "✅ · ❌"],
        "books": ["Book"],
        "is_admin": False,
    }
    response = cards.user_stats_card(data)
    widgets = _find_widgets(response["cardsV2"][0])
    assert any("table" not in w for w in widgets)
    assert any(w.get("textParagraph", {}).get("text", "") == "✅ · ❌" for w in widgets)


def test_admin_stats_card_has_no_table_widgets():
    data = {
        "period_label": "This Week",
        "start": date(2026, 8, 3),
        "end": date(2026, 8, 9),
        "logged": [
            {
                "name": "Alice",
                "total_logs": 2,
                "days_logged": 2,
                "missed_count": 0,
                "current_streak": 2,
                "longest_streak": 2,
                "missed_dates": "None",
                "grid": ["Mon 03 · Tue 04", "✅ · ✅"],
            }
        ],
        "not_logged": [],
        "top_streak_user": "Alice",
        "top_streak_val": 2,
        "member_count": 1,
    }
    response = cards.admin_stats_card(data)
    widgets = _find_widgets(response["cardsV2"][0])
    assert all("table" not in w for w in widgets)
    assert any("Alice" in w.get("textParagraph", {}).get("text", "") for w in widgets)


def test_no_table_widget_in_period_card():
    response = cards.stats_period_card()
    widgets = _find_widgets(response["cardsV2"][0])
    assert all("table" not in w for w in widgets)
