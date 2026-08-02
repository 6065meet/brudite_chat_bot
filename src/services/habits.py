"""Habit tracking service — DynamoDB backend.

Replaces all SQLAlchemy session calls with direct boto3 put_item / get_item / query.
Table handles come from src.db.dynamo; dataclasses replace ORM models.
"""
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from boto3.dynamodb.conditions import Attr, Key

from src.db.dynamo import (
    Habit,
    HabitLog,
    User,
    habits_tbl,
    habit_logs_tbl,
    reading_tbl,
    reminders_tbl,
    users_tbl,
)
from src.services import llm

log = logging.getLogger(__name__)

DEFAULT_TZ = "Asia/Kolkata"


# ── Time helpers ──────────────────────────────────────────────────────────────

def user_now(tz_name: str) -> datetime:
    try:
        return datetime.now(ZoneInfo(tz_name))
    except Exception:
        return datetime.now(ZoneInfo(DEFAULT_TZ))


def _today(tz_name: str) -> str:
    """Return today's date as 'YYYY-MM-DD' in the user's timezone."""
    return user_now(tz_name).strftime("%Y-%m-%d")


# ── Streak logic (pure, unchanged) ───────────────────────────────────────────

def next_streak(last_log_date: str | None, current: int, log_date: str) -> int:
    """Pure streak transition — unit-tested."""
    if last_log_date is None:
        return 1
    if log_date == last_log_date:
        return max(current, 1)
    last = date.fromisoformat(last_log_date)
    today = date.fromisoformat(log_date)
    if today - last == timedelta(days=1):
        return max(current, 0) + 1
    return 1


# ── User CRUD ─────────────────────────────────────────────────────────────────

def get_or_create_user(google_user_id: str, display_name: str) -> User:
    resp = users_tbl.get_item(Key={"google_user_id": google_user_id})
    item = resp.get("Item")
    if item:
        user = User.from_item(item)
        if display_name and user.display_name != display_name:
            user.display_name = display_name
            users_tbl.put_item(Item=user.to_item())
        return user
    # Create new user
    now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    user = User(google_user_id=google_user_id, display_name=display_name, created_at=now)
    users_tbl.put_item(Item=user.to_item())
    return user


def save_user(user: User) -> None:
    users_tbl.put_item(Item=user.to_item())


# ── Habit CRUD ────────────────────────────────────────────────────────────────

def get_habit(user_id: str) -> Habit | None:
    resp = habits_tbl.get_item(Key={"user_id": user_id})
    item = resp.get("Item")
    return Habit.from_item(item) if item else None


def create_habit(user: User, timezone: str, sleep_time_str: str) -> Habit:
    """Create the reading habit and persist user timezone + sleep_time."""
    ZoneInfo(timezone)  # raises if invalid
    user.timezone = timezone
    user.sleep_time = sleep_time_str
    save_user(user)

    now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    habit = Habit(user_id=user.google_user_id, name="reading", active=True, created_at=now)
    habits_tbl.put_item(Item=habit.to_item())
    return habit


def active_habits(user: User) -> list[Habit]:
    habit = get_habit(user.google_user_id)
    if habit and habit.active:
        return [habit]
    return []


# ── Habit log + streak ────────────────────────────────────────────────────────

def _get_habit_log(user_id: str, log_date: str) -> HabitLog | None:
    resp = habit_logs_tbl.get_item(Key={"user_id": user_id, "log_date": log_date})
    item = resp.get("Item")
    return HabitLog.from_item(item) if item else None


def log_progress(
    user: User,
    text: str,
    space_name: str,
    thread_name: str,
) -> str:
    """Record a habit check-in and return the reply text."""
    habits = active_habits(user)
    if not habits:
        return (
            "You don't have an active habit yet — use /habit or the '🌱 Build a "
            "habit' button to start one first."
        )

    habit = habits[0]
    names = [habit.name]
    parsed = llm.parse_habit_log(text, names)
    if parsed is None:
        parsed = {"habit_name": habit.name, "note": text}

    today = _today(user.timezone)

    existing = _get_habit_log(user.google_user_id, today)
    if existing:
        existing.raw_text = text
        existing.llm_note = parsed["note"]
        habit_logs_tbl.put_item(Item=existing.to_item())
        return (
            f"Already counted '{habit.name}' for today — updated your note. "
            f"Streak stands at {habit.current_streak} day(s). 🔁"
        )

    # New log
    log_entry = HabitLog(
        user_id=user.google_user_id,
        log_date=today,
        raw_text=text,
        llm_note=parsed["note"],
        space_id=space_name,
        thread_name=thread_name or "",
    )
    habit_logs_tbl.put_item(Item=log_entry.to_item())

    # Update streak
    new_streak = next_streak(habit.last_log_date, habit.current_streak, today)
    habit.current_streak = new_streak
    habit.longest_streak = max(habit.longest_streak, new_streak)
    habit.last_log_date = today
    habits_tbl.put_item(Item=habit.to_item())

    return llm.habit_encouragement(habit.name, new_streak, parsed["note"])


# ── Reminder helpers ──────────────────────────────────────────────────────────

def find_users_needing_reminder(hours_before_sleep: int) -> list[tuple[User, Habit, int, int]]:
    """Users inside their pre-sleep window with an unlogged reading habit today.
    Returns (user, habit, habit_streak, reading_streak).
    """
    from src.services.digest import _current_reading_streak

    # Query GSI for users who have set a sleep time
    resp = users_tbl.query(
        IndexName="has_sleep_time-index",
        KeyConditionExpression=Key("has_sleep_time").eq("yes"),
    )
    items = resp.get("Items", [])

    due: list[tuple[User, Habit, int, int]] = []
    for item in items:
        user = User.from_item(item)
        now = user_now(user.timezone)
        today_str = now.strftime("%Y-%m-%d")

        if not user.sleep_time:
            continue

        # Parse sleep time
        try:
            h, m = map(int, user.sleep_time.split(":"))
        except Exception:
            continue

        sleep_dt = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if sleep_dt < now:
            sleep_dt += timedelta(days=1)
        window_start = sleep_dt - timedelta(hours=hours_before_sleep)
        if not (window_start <= now <= sleep_dt):
            continue

        # Check reminder already sent today
        reminder_resp = reminders_tbl.get_item(
            Key={"user_id": user.google_user_id, "date_kind": f"{today_str}#habit_miss"}
        )
        if reminder_resp.get("Item"):
            continue

        # Check if logged today
        habit = get_habit(user.google_user_id)
        if not habit or not habit.active:
            continue

        logged_today = _get_habit_log(user.google_user_id, today_str)
        if logged_today:
            continue

        # Compute reading streak
        reading_logs = _get_all_reading_logs_for_user(user.google_user_id)
        reading_streak = _current_reading_streak(reading_logs)

        due.append((user, habit, habit.current_streak, reading_streak))

    return due


def mark_reminder_sent(user: User, day: str) -> None:
    reminders_tbl.put_item(Item={
        "user_id": user.google_user_id,
        "date_kind": f"{day}#habit_miss",
    })


def _get_all_reading_logs_for_user(user_id: str) -> list:
    """Fetch all reading log items for a user (used for streak calc)."""
    resp = reading_tbl.query(
        KeyConditionExpression=Key("user_id").eq(user_id)
    )
    from src.db.dynamo import ReadingLog as RL
    return [RL.from_item(i) for i in resp.get("Items", [])]


# ── Reminder message (unchanged logic) ───────────────────────────────────────

def reminder_message(user: User, habit: Habit, streak: int, reading_streak: int = 0) -> str:
    """Build a motivating DM reminder that shows both habit and reading streaks."""
    day_count = streak + 1
    reading_note = (
        f" Your reading streak is at {reading_streak} day(s)! 📖"
        if reading_streak > 0
        else ""
    )
    if day_count == 1:
        return (
            f"📖 Hey {user.display_name or 'there'}! 👋\n"
            f"Your reading habit '{habit.name}' is waiting — and it's a fresh start!{reading_note}\n"
            f"Even one chapter today counts. Just @mention me with your book and chapter "
            f"to keep your streak alive. 🚀"
        )
    if day_count < 7:
        return (
            f"📖 Hey {user.display_name or 'there'}! 🔥\n"
            f"Day {day_count} of your '{habit.name}' streak — {streak} day(s) strong!{reading_note}\n"
            f"You're building a habit that compounds. Don't break the chain — "
            f"@mention me with what you read today. 📚"
        )
    if day_count < 21:
        emojis = ["💪", "⭐", "🌟", "🎯", "🚀", "💎", "🏆"]
        emoji = emojis[day_count % len(emojis)]
        return (
            f"📖 Hey {user.display_name or 'there'}! {emoji}\n"
            f"Day {day_count} of your '{habit.name}' streak! 📚{reading_note}\n"
            f"Current streak: {streak} day(s) — you're proving it's possible. "
            f"Keep going — @mention me with your book & chapter. 💪"
        )
    return (
        f"📖 Hey {user.display_name or 'there'}! 🎉🎉\n"
        f"Day {day_count} of your '{habit.name}' streak! 📚🔥{reading_note}\n"
        f"Current streak: {streak} day(s) — you're on fire!\n"
        f"You've built something real. Keep this momentum going — "
        f"@mention me now and let's keep the streak alive! 💪📚"
    )
