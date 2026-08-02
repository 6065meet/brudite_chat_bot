import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import Habit, HabitLog, ReminderSent, Streak, User
from src.services import llm

log = logging.getLogger(__name__)

DEFAULT_TZ = "Asia/Kolkata"


def user_now(tz_name: str) -> datetime:
    try:
        return datetime.now(ZoneInfo(tz_name))
    except Exception:
        return datetime.now(ZoneInfo(DEFAULT_TZ))


def next_streak(last_log_date: date | None, current: int, log_date: date) -> int:
    """Pure streak transition — unit-tested."""
    if last_log_date is None:
        return 1
    if log_date == last_log_date:
        return max(current, 1)
    if log_date - last_log_date == timedelta(days=1):
        return max(current, 0) + 1
    return 1


def get_or_create_user(
    session: Session, google_user_id: str, display_name: str
) -> User:
    user = session.scalar(select(User).where(User.google_user_id == google_user_id))
    if user is None:
        user = User(google_user_id=google_user_id, display_name=display_name)
        session.add(user)
        session.flush()
    elif display_name and user.display_name != display_name:
        user.display_name = display_name
    return user


def create_habit(
    session: Session, user: User, timezone: str, sleep_time: time
) -> Habit:
    ZoneInfo(timezone)  # raises if invalid
    user.timezone = timezone
    user.sleep_time = sleep_time
    habit = Habit(user_id=user.id, name="reading", active=True)
    session.add(habit)
    session.flush()
    session.add(Streak(habit_id=habit.id))
    session.commit()
    return habit


def active_habits(session: Session, user: User) -> list[Habit]:
    return list(
        session.scalars(
            select(Habit).where(Habit.user_id == user.id, Habit.active.is_(True))
        )
    )


def log_progress(
    session: Session,
    user: User,
    text: str,
    space_name: str,
    thread_name: str,
) -> str:
    """Record a habit check-in and return the reply text."""
    habits = active_habits(session, user)
    if not habits:
        return (
            "You don't have an active habit yet — use /habit or the '🌱 Build a "
            "habit' button to start one first."
        )

    names = [h.name for h in habits]
    parsed = llm.parse_habit_log(text, names)
    if parsed is None and len(habits) == 1:
        parsed = {"habit_name": names[0], "note": text}
    if parsed is None:
        return (
            "I couldn't tell which habit that's for. You have: "
            + ", ".join(f"'{n}'" for n in names)
            + " — mention one by name."
        )

    habit = next(h for h in habits if h.name == parsed["habit_name"])
    today = user_now(user.timezone).date()

    existing = session.scalar(
        select(HabitLog).where(
            HabitLog.habit_id == habit.id, HabitLog.log_date == today
        )
    )
    if existing:
        existing.raw_text = text
        existing.llm_note = parsed["note"]
        session.commit()
        streak = session.get(Streak, habit.id)
        return (
            f"Already counted '{habit.name}' for today — updated your note. "
            f"Streak stands at {streak.current_streak if streak else 1} day(s). 🔁"
        )

    session.add(
        HabitLog(
            habit_id=habit.id,
            user_id=user.id,
            log_date=today,
            raw_text=text,
            llm_note=parsed["note"],
            space_id=space_name,
            thread_name=thread_name or "",
        )
    )
    streak = session.get(Streak, habit.id) or Streak(habit_id=habit.id)
    streak.current_streak = next_streak(
        streak.last_log_date, streak.current_streak, today
    )
    streak.longest_streak = max(streak.longest_streak, streak.current_streak)
    streak.last_log_date = today
    session.merge(streak)
    session.commit()

    return llm.habit_encouragement(habit.name, streak.current_streak, parsed["note"])


def find_users_needing_reminder(
    session: Session, hours_before_sleep: int
) -> list[tuple["User", "Habit", int, int]]:
    """Users inside their pre-sleep window with an unlogged reading habit today.
    Returns tuples of (user, habit, habit_streak, reading_streak).
    """
    from src.db.models import ReadingLog
    from src.services.digest import _current_reading_streak

    due: list[tuple[User, Habit, int, int]] = []
    users = list(session.scalars(select(User).where(User.sleep_time.is_not(None))))
    for user in users:
        now = user_now(user.timezone)
        today = now.date()
        sleep_today = datetime.combine(today, user.sleep_time, tzinfo=now.tzinfo)
        sleep_tomorrow = sleep_today + timedelta(days=1)
        window = timedelta(hours=hours_before_sleep)
        in_window = any(
            candidate - window <= now <= candidate
            for candidate in (sleep_today, sleep_tomorrow)
        )
        if not in_window:
            continue
        already_sent = session.scalar(
            select(ReminderSent).where(
                ReminderSent.user_id == user.id,
                ReminderSent.date == today,
                ReminderSent.kind == "habit_miss",
            )
        )
        if already_sent:
            continue
        # Compute reading streak for this user
        reading_logs = list(session.scalars(
            select(ReadingLog).where(ReadingLog.user_id == user.id)
        ))
        reading_streak = _current_reading_streak(reading_logs)
        for habit in active_habits(session, user):
            logged = session.scalar(
                select(HabitLog).where(
                    HabitLog.habit_id == habit.id, HabitLog.log_date == today
                )
            )
            if not logged:
                streak = session.get(Streak, habit.id)
                due.append((user, habit, streak.current_streak if streak else 0, reading_streak))
    return due


def mark_reminder_sent(session: Session, user: User, day: date) -> None:
    session.merge(ReminderSent(user_id=user.id, date=day, kind="habit_miss"))
    session.commit()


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
