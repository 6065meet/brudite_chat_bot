import logging
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import HabitLog, ReadingLog, Space, Streak, User
from src.google_chat.client import list_space_members, send_space_message, user_mention
from src.services import habits, llm

log = logging.getLogger(__name__)


def _date_range(period: str | None, tz_name: str | None = None) -> tuple[date | None, date | None]:
    now = habits.user_now(tz_name).date() if tz_name else date.today()
    if period == "day":
        return now, now
    if period == "week":
        monday = now - timedelta(days=now.weekday())
        return monday, monday + timedelta(days=6)
    if period == "month":
        first = now.replace(day=1)
        if now.month == 12:
            last = now.replace(year=now.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            last = now.replace(month=now.month + 1, day=1) - timedelta(days=1)
        return first, last
    return None, None


def _period_title(period: str | None) -> str:
    if period == "day":
        return "Today"
    if period == "week":
        return "This Week"
    if period == "month":
        return "This Month"
    return "All Time"


def _user_week_stats(session: Session, user: User, habit, week_start) -> dict:
    logs = list(
        session.scalars(
            select(HabitLog).where(
                HabitLog.habit_id == habit.id,
                HabitLog.log_date >= week_start,
                HabitLog.log_date <= week_start + timedelta(days=6),
            )
        )
    )
    streak = session.get(Streak, habit.id)
    return {
        "habit_name": habit.name,
        "days_logged": len({l.log_date for l in logs}),
        "current_streak": streak.current_streak if streak else 0,
        "longest_streak": streak.longest_streak if streak else 0,
        "notes": [l.llm_note for l in logs if l.llm_note][:7],
    }


def _user_reading_stats(session: Session, user: User, week_start) -> dict:
    rows = list(
        session.scalars(
            select(ReadingLog).where(
                ReadingLog.user_id == user.id,
                ReadingLog.log_date >= week_start,
                ReadingLog.log_date <= week_start + timedelta(days=6),
            )
        )
    )
    scores = [r.quality_score for r in rows if r.quality_score]
    return {
        "chapters_read": sum(1 for r in rows if not r.is_vague),
        "vague_logs": sum(1 for r in rows if r.is_vague),
        "avg_quality": round(sum(scores) / len(scores), 1) if scores else None,
        "books": sorted({r.book_title for r in rows if r.book_title}),
    }


def _reading_logs_for_user(session: Session, user: User) -> list[ReadingLog]:
    return list(session.scalars(select(ReadingLog).where(ReadingLog.user_id == user.id)))


def _reading_logs_for_space(session: Session, space_name: str) -> list[ReadingLog]:
    return list(
        session.scalars(
            select(ReadingLog).where(ReadingLog.space_id == space_name)
        )
    )


def _day_statuses(
    logs: list[ReadingLog], start: date | None, end: date | None
) -> dict:
    """Map each day in the range to logged/vague/missed.

    Returns dict with keys: statuses, total_logs, days_logged,
    days_non_vague, missed_dates, period_dates.
    """
    if start and end:
        dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    else:
        # All-time view: show from earliest log up to today.
        log_dates = [r.log_date for r in logs if r.log_date]
        if not log_dates:
            return {
                "statuses": {},
                "total_logs": 0,
                "days_logged": 0,
                "days_non_vague": 0,
                "missed_dates": [],
                "period_dates": [],
            }
        today = date.today()
        first = min(log_dates)
        last = max(max(log_dates), today)
        dates = [first + timedelta(days=i) for i in range((last - first).days + 1)]

    statuses: dict[date, str] = {d: "missed" for d in dates}
    for r in logs:
        d = r.log_date
        if d is None or d not in statuses:
            continue
        if statuses[d] == "missed" and r.is_vague:
            statuses[d] = "vague"
        elif not r.is_vague:
            statuses[d] = "logged"

    total_logs = len([r for r in logs if r.log_date and start <= r.log_date <= end]) if start and end else len(logs)
    days_logged = sum(1 for s in statuses.values() if s in ("logged", "vague"))
    days_non_vague = sum(1 for s in statuses.values() if s == "logged")
    missed_dates = [d for d in dates if statuses[d] == "missed"]

    return {
        "statuses": statuses,
        "total_logs": total_logs,
        "days_logged": days_logged,
        "days_non_vague": days_non_vague,
        "missed_dates": missed_dates,
        "period_dates": dates,
    }


def _current_reading_streak(logs: list[ReadingLog]) -> int:
    """Count consecutive logged days back from the most recent non-vague log.

    A user's first valid log starts the streak at 1, even if they haven't
    logged today yet.
    """
    non_vague_dates = {r.log_date for r in logs if r.log_date and not r.is_vague}
    if not non_vague_dates:
        return 0
    streak = 0
    d = max(non_vague_dates)
    while d in non_vague_dates:
        streak += 1
        d -= timedelta(days=1)
    return streak


def _longest_streak_from_logs(logs: list[ReadingLog]) -> int:
    """All-time longest run of consecutive non-vague logged days."""
    non_vague_dates = sorted({r.log_date for r in logs if r.log_date and not r.is_vague})
    if not non_vague_dates:
        return 0
    max_run = 1
    run = 1
    for i in range(1, len(non_vague_dates)):
        if (non_vague_dates[i] - non_vague_dates[i - 1]).days == 1:
            run += 1
            max_run = max(max_run, run)
        else:
            run = 1
    return max_run


def _longest_streak_in_period(statuses: dict[date, str]) -> int:
    """Longest run of consecutive non-missed days inside the period."""
    if not statuses:
        return 0
    max_run = 0
    run = 0
    for d in sorted(statuses):
        if statuses[d] in ("logged", "vague"):
            run += 1
            max_run = max(max_run, run)
        else:
            run = 0
    return max_run


def _status_grid(statuses: dict[date, str], period: str | None) -> list[str]:
    emoji = {"logged": "✅", "vague": "⚠️", "missed": "❌"}
    dates = sorted(statuses)
    if not dates:
        return []

    pairs = [(d.strftime("%a %d"), emoji[statuses[d]]) for d in dates]

    if period == "day":
        return [f"{pairs[0][0]}: {pairs[0][1]}"]

    if period == "week":
        return [
            " · ".join(p[0] for p in pairs),
            " · ".join(p[1] for p in pairs),
        ]

    # Month / all-time: chunk into week-ish rows so the card isn't too wide.
    rows: list[str] = []
    chunk_size = 7
    for i in range(0, len(pairs), chunk_size):
        chunk = pairs[i : i + chunk_size]
        rows.append(" · ".join(p[0] for p in chunk))
        rows.append(" · ".join(p[1] for p in chunk))
    return rows


def _format_missed_dates(dates: list[date]) -> str:
    if not dates:
        return "None"
    return ", ".join(d.strftime("%a %d") for d in dates)


def user_stats_data(session: Session, user: User, period: str | None) -> dict:
    """Personal reading stats for the given period."""
    start, end = _date_range(period, user.timezone)
    all_logs = _reading_logs_for_user(session, user)
    period_logs = [
        r for r in all_logs if r.log_date and (not start or start <= r.log_date <= end)
    ]
    statuses = _day_statuses(period_logs, start, end)
    books = sorted({r.book_title for r in period_logs if r.book_title})

    return {
        "period": period,
        "period_label": _period_title(period),
        "start": start,
        "end": end,
        "name": user.display_name or user.google_user_id,
        "total_logs": statuses["total_logs"],
        "days_logged": statuses["days_logged"],
        "days_non_vague": statuses["days_non_vague"],
        "current_streak": _current_reading_streak(all_logs),
        "longest_streak": _longest_streak_in_period(statuses["statuses"]),
        "missed_dates": _format_missed_dates(statuses["missed_dates"]),
        "grid": _status_grid(statuses["statuses"], period),
        "books": books,
        "is_admin": False,
    }


def admin_stats_data(
    session: Session,
    period: str | None,
    space_name: str,
    admin_email: str,
    admin_tz: str,
) -> dict:
    """Admin reading stats for every member of the current space."""
    start, end = _date_range(period, admin_tz)
    members = list_space_members(space_name)

    # Load all reading logs in this space once, then group by user.
    all_space_logs = _reading_logs_for_space(session, space_name)
    logs_by_user: dict[int, list[ReadingLog]] = defaultdict(list)
    for r in all_space_logs:
        logs_by_user[r.user_id].append(r)

    # Resolve member google ids to DB users.
    google_ids = [m["google_user_id"] for m in members]
    db_users = {
        u.google_user_id: u
        for u in session.scalars(
            select(User).where(User.google_user_id.in_(google_ids))
        )
    }

    # Fallback: if the Chat API didn't return members, show users we know about.
    if not members and logs_by_user:
        extra_users = session.scalars(
            select(User).where(User.id.in_(logs_by_user.keys()))
        ).all()
        for u in extra_users:
            if u.google_user_id not in db_users:
                db_users[u.google_user_id] = u
                members.append(
                    {
                        "google_user_id": u.google_user_id,
                        "display_name": u.display_name or "",
                        "email": "",
                    }
                )

    logged_rows: list[dict] = []
    not_logged_rows: list[dict] = []

    for member in members:
        google_id = member["google_user_id"]
        user = db_users.get(google_id)
        user_logs = logs_by_user.get(user.id if user else -1, [])
        period_logs = [
            r
            for r in user_logs
            if r.log_date and (not start or start <= r.log_date <= end)
        ]
        name = (user.display_name if user else member["display_name"]) or member["email"] or google_id

        if not period_logs:
            not_logged_rows.append(
                {
                    "google_user_id": google_id,
                    "name": name,
                    "email": member["email"],
                }
            )
        else:
            statuses = _day_statuses(period_logs, start, end)
            logged_rows.append(
                {
                    "google_user_id": google_id,
                    "name": name,
                    "email": member["email"],
                    "total_logs": statuses["total_logs"],
                    "days_logged": statuses["days_logged"],
                    "missed_count": len(statuses["missed_dates"]),
                    "current_streak": _current_reading_streak(user_logs),
                    "longest_streak": _longest_streak_in_period(statuses["statuses"]),
                    "missed_dates": _format_missed_dates(statuses["missed_dates"]),
                    "grid": _status_grid(statuses["statuses"], period),
                }
            )

    logged_rows.sort(key=lambda r: (-r["current_streak"], r["name"].lower()))
    not_logged_rows.sort(key=lambda r: r["name"].lower())
    top = logged_rows[0] if logged_rows else None

    return {
        "period": period,
        "period_label": _period_title(period),
        "start": start,
        "end": end,
        "space_name": space_name,
        "logged": logged_rows,
        "not_logged": not_logged_rows,
        "top_streak_user": top["name"] if top else "",
        "top_streak_val": top["current_streak"] if top else 0,
        "member_count": len(logged_rows) + len(not_logged_rows),
    }


def find_not_logged_today(
    session: Session, space_name: str
) -> list[dict]:
    """Return a list of space members (google_user_id, display_name) who have not
    logged a reading today. Used by the 11 PM accountability reminder."""
    from src.services import habits as _habits
    today = _habits.user_now("Asia/Kolkata").date()
    members = list_space_members(space_name)
    if not members:
        return []

    google_ids = [m["google_user_id"] for m in members]
    db_users = {
        u.google_user_id: u
        for u in session.scalars(
            select(User).where(User.google_user_id.in_(google_ids))
        )
    }

    result: list[dict] = []
    for member in members:
        gid = member["google_user_id"]
        user = db_users.get(gid)
        if user is None:
            # User has never interacted with the bot — still count as not logged
            result.append(
                {"google_user_id": gid, "display_name": member["display_name"] or member["email"] or gid}
            )
            continue
        logged_today = session.scalar(
            select(ReadingLog).where(
                ReadingLog.user_id == user.id,
                ReadingLog.log_date == today,
            )
        )
        if not logged_today:
            result.append(
                {"google_user_id": gid, "display_name": user.display_name or member["display_name"] or gid}
            )
    return result


def build_user_digest(session: Session, user: User) -> str | None:
    """One member's recap text, or None if they had no activity this week."""
    now = habits.user_now(user.timezone)
    week_start = (now - timedelta(days=now.weekday())).date()  # Monday
    user_habits = habits.active_habits(session, user)
    if not user_habits:
        return None

    stats = _user_week_stats(session, user, user_habits[0], week_start)
    stats.update(_user_reading_stats(session, user, week_start))
    if stats["days_logged"] == 0 and stats["chapters_read"] == 0 and stats["vague_logs"] == 0:
        return None
    return llm.weekly_digest_text(user.display_name or "there", stats)


def post_weekly_digests(session: Session) -> int:
    """Post digests for users whose local time is Sunday 18:00–18:59. Returns count posted."""
    posted = 0
    spaces = {s.space_id: s for s in session.scalars(select(Space)).all()}
    if not spaces:
        return 0
    for user in session.scalars(select(User)).all():
        now = habits.user_now(user.timezone)
        if now.weekday() != 6 or now.hour != 18:
            continue
        text = build_user_digest(session, user)
        if not text:
            continue
        message = f"{user_mention(user.google_user_id)} {text}"
        for space_id, space in spaces.items():
            if space.space_type != "DM":
                send_space_message(space_id, message)
        posted += 1
    return posted
