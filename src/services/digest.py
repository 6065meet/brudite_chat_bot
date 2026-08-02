"""Reading statistics — DynamoDB backend.

All SQLAlchemy sessions replaced with direct boto3 query/scan calls.
Streak logic and stat computation are unchanged.
"""
import logging
from collections import defaultdict
from datetime import date, timedelta

from boto3.dynamodb.conditions import Key

from src.db.dynamo import ReadingLog, data_tbl
from src.google_chat.client import list_space_members, send_space_message, user_mention
from src.services import habits, llm

log = logging.getLogger(__name__)


# ── Date helpers (unchanged) ──────────────────────────────────────────────────

def _date_range(period: str | None, tz_name: str | None = None) -> tuple[date | None, date | None]:
    now = habits.user_now(tz_name).date() if tz_name else date.today()
    if period == "day":
        return now, now
    if period == "week":
        monday = now - timedelta(days=now.weekday())
        last = monday + timedelta(days=6)
        return monday, min(last, now)
    if period == "month":
        first = now.replace(day=1)
        if now.month == 12:
            last = now.replace(year=now.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            last = now.replace(month=now.month + 1, day=1) - timedelta(days=1)
        return first, min(last, now)
    return None, None


def _period_title(period: str | None) -> str:
    if period == "day":
        return "Today"
    if period == "week":
        return "This Week"
    if period == "month":
        return "This Month"
    return "All Time"


# ── DynamoDB data fetchers ────────────────────────────────────────────────────

def _get_all_spaces(space_type: str = "SPACE") -> list[dict]:
    """Return all spaces of a given type from DynamoDB."""
    resp = data_tbl.query(
        IndexName="gsi1",
        KeyConditionExpression=Key("gsi1pk").eq(f"TYPE#{space_type}") & Key("gsi1sk").begins_with("SPACE#"),
    )
    return resp.get("Items", [])


def _reading_logs_for_user(user_id: str) -> list[ReadingLog]:
    """All reading logs for a user, queried by PK."""
    resp = data_tbl.query(
        KeyConditionExpression=Key("pk").eq(f"USER#{user_id}") & Key("sk").begins_with("READ#")
    )
    return [ReadingLog.from_item(i) for i in resp.get("Items", [])]


def _reading_logs_for_space(space_id: str) -> list[ReadingLog]:
    """All reading logs for a space, queried via GSI."""
    resp = data_tbl.query(
        IndexName="gsi1",
        KeyConditionExpression=Key("gsi1pk").eq(f"SPACE#{space_id}") & Key("gsi1sk").begins_with("DATE#"),
    )
    return [ReadingLog.from_item(i) for i in resp.get("Items", [])]


def _reading_logs_for_space_in_range(
    space_id: str, start: date | None, end: date | None
) -> list[ReadingLog]:
    """Reading logs for a space filtered to a date range via GSI."""
    if start and end:
        resp = data_tbl.query(
            IndexName="gsi1",
            KeyConditionExpression=(
                Key("gsi1pk").eq(f"SPACE#{space_id}")
                & Key("gsi1sk").between(f"DATE#{start.isoformat()}", f"DATE#{end.isoformat()}")
            ),
        )
    else:
        resp = data_tbl.query(
            IndexName="gsi1",
            KeyConditionExpression=Key("gsi1pk").eq(f"SPACE#{space_id}") & Key("gsi1sk").begins_with("DATE#"),
        )
    return [ReadingLog.from_item(i) for i in resp.get("Items", [])]


# ── Stat helpers (unchanged logic, adapted to ReadingLog dataclass) ───────────

def _day_statuses(logs: list[ReadingLog], start: date | None, end: date | None) -> dict:
    if start and end:
        dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    else:
        log_dates = [date.fromisoformat(r.log_date) for r in logs if r.log_date]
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
        if not r.log_date:
            continue
        d = date.fromisoformat(r.log_date)
        if d not in statuses:
            continue
        if statuses[d] == "missed" and r.is_vague:
            statuses[d] = "vague"
        elif not r.is_vague:
            statuses[d] = "logged"

    total_logs = (
        len([r for r in logs if r.log_date and start <= date.fromisoformat(r.log_date) <= end])
        if start and end
        else len(logs)
    )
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
    non_vague_dates = {date.fromisoformat(r.log_date) for r in logs if r.log_date and not r.is_vague}
    if not non_vague_dates:
        return 0
    streak = 0
    d = max(non_vague_dates)
    while d in non_vague_dates:
        streak += 1
        d -= timedelta(days=1)
    return streak


def _longest_streak_from_logs(logs: list[ReadingLog]) -> int:
    non_vague_dates = sorted({date.fromisoformat(r.log_date) for r in logs if r.log_date and not r.is_vague})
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
    rows: list[str] = []
    chunk_size = 7
    for i in range(0, len(pairs), chunk_size):
        chunk = pairs[i: i + chunk_size]
        rows.append(" · ".join(p[0] for p in chunk))
        rows.append(" · ".join(p[1] for p in chunk))
    return rows


def _format_missed_dates(dates: list[date]) -> str:
    if not dates:
        return "None"
    return ", ".join(d.strftime("%a %d") for d in dates)


# ── Public stat builders ──────────────────────────────────────────────────────

def user_stats_data(user, period: str | None) -> dict:
    """Personal reading stats for the given period."""
    start, end = _date_range(period, user.timezone)
    all_logs = _reading_logs_for_user(user.google_user_id)
    period_logs = [
        r for r in all_logs
        if r.log_date and (not start or start <= date.fromisoformat(r.log_date) <= end)
    ]
    statuses = _day_statuses(period_logs, start, end)
    book_chapters = {}
    for r in period_logs:
        if r.book_title:
            if r.book_title not in book_chapters:
                book_chapters[r.book_title] = set()
            if r.chapter:
                book_chapters[r.book_title].add(r.chapter)
    
    books = []
    for title in sorted(book_chapters):
        chaps = sorted(book_chapters[title])
        if chaps:
            books.append(f"{title} ({', '.join(chaps)})")
        else:
            books.append(title)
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
    period: str | None,
    space_name: str,
    admin_email: str,
    admin_tz: str,
) -> dict:
    """Admin reading stats for every member of the current space."""
    start, end = _date_range(period, admin_tz)
    members = list_space_members(space_name)

    # Fetch all logs for this space in the date range (one GSI call)
    all_space_logs = _reading_logs_for_space_in_range(space_name, start, end)
    logs_by_user: dict[str, list[ReadingLog]] = defaultdict(list)
    for r in all_space_logs:
        logs_by_user[r.user_id].append(r)

    # Also fetch all-time logs per user for streak computation
    user_ids_with_logs = set(logs_by_user.keys())

    # Resolve members to DB user records
    google_ids = [m["google_user_id"] for m in members]
    db_users: dict[str, object] = {}
    for gid in google_ids:
        resp = data_tbl.get_item(Key={"pk": f"USER#{gid}", "sk": "PROFILE"})
        item = resp.get("Item")
        if item:
            from src.db.dynamo import User as DUser
            db_users[gid] = DUser.from_item(item)

    # Fallback: if Chat API returned no members, use users we know from logs
    if not members and logs_by_user:
        for uid in user_ids_with_logs:
            resp = data_tbl.get_item(Key={"pk": f"USER#{uid}", "sk": "PROFILE"})
            item = resp.get("Item")
            if item:
                from src.db.dynamo import User as DUser
                u = DUser.from_item(item)
                db_users[uid] = u
                members.append({
                    "google_user_id": uid,
                    "display_name": u.display_name,
                    "email": "",
                })

    logged_rows: list[dict] = []
    not_logged_rows: list[dict] = []

    for member in members:
        gid = member["google_user_id"]
        user = db_users.get(gid)
        period_logs = logs_by_user.get(gid, [])
        name = (
            (user.display_name if user else member["display_name"])
            or member["email"]
            or gid
        )

        if not period_logs:
            not_logged_rows.append({
                "google_user_id": gid,
                "name": name,
                "email": member["email"],
            })
        else:
            # All-time logs for streak
            all_user_logs = _reading_logs_for_user(gid)
            statuses = _day_statuses(period_logs, start, end)
            
            book_chapters = {}
            for r in period_logs:
                if r.book_title:
                    if r.book_title not in book_chapters:
                        book_chapters[r.book_title] = set()
                    if r.chapter:
                        book_chapters[r.book_title].add(r.chapter)
            
            books = []
            for title in sorted(book_chapters):
                chaps = sorted(book_chapters[title])
                if chaps:
                    books.append(f"{title} ({', '.join(chaps)})")
                else:
                    books.append(title)
            
            logged_rows.append({
                "google_user_id": gid,
                "name": name,
                "email": member["email"],
                "total_logs": statuses["total_logs"],
                "days_logged": statuses["days_logged"],
                "missed_count": len(statuses["missed_dates"]),
                "current_streak": _current_reading_streak(all_user_logs),
                "longest_streak": _longest_streak_in_period(statuses["statuses"]),
                "missed_dates": _format_missed_dates(statuses["missed_dates"]),
                "grid": _status_grid(statuses["statuses"], period),
                "books": books,
            })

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


def find_not_logged_today(space_name: str) -> list[dict]:
    """Return space members who have not logged a reading today (for 11 PM reminder)."""
    today = habits.user_now("Asia/Kolkata").strftime("%Y-%m-%d")
    members = list_space_members(space_name)
    if not members:
        return []

    result: list[dict] = []
    for member in members:
        gid = member["google_user_id"]
        # Query reading logs for today
        resp = data_tbl.query(
            KeyConditionExpression=(
                Key("pk").eq(f"USER#{gid}") & Key("sk").begins_with(f"READ#{today}")
            ),
            Limit=1,
        )
        if not resp.get("Items"):
            result.append({
                "google_user_id": gid,
                "display_name": member["display_name"] or member["email"] or gid,
            })
    return result


# ── Weekly digest ─────────────────────────────────────────────────────────────

def build_user_digest(user) -> str | None:
    """One member's recap text, or None if no activity this week."""
    now = habits.user_now(user.timezone)
    week_start = (now - timedelta(days=now.weekday())).date()

    user_habits = habits.active_habits(user)
    if not user_habits:
        return None

    habit = user_habits[0]
    all_logs = _reading_logs_for_user(user.google_user_id)
    week_logs = [
        r for r in all_logs
        if r.log_date and date.fromisoformat(r.log_date) >= week_start
    ]

    scores = [r.quality_score for r in week_logs if r.quality_score]
    stats = {
        "habit_name": habit.name,
        "days_logged": len({r.log_date for r in week_logs}),
        "current_streak": habit.current_streak,
        "longest_streak": habit.longest_streak,
        "chapters_read": sum(1 for r in week_logs if not r.is_vague),
        "vague_logs": sum(1 for r in week_logs if r.is_vague),
        "avg_quality": round(sum(scores) / len(scores), 1) if scores else None,
        "books": sorted({r.book_title for r in week_logs if r.book_title}),
    }

    if stats["days_logged"] == 0 and stats["chapters_read"] == 0:
        return None
    return llm.weekly_digest_text(user.display_name or "there", stats)


def post_weekly_digests() -> int:
    """Post digests for users whose local time is Sunday 18:00–18:59."""
    posted = 0
    spaces = _get_all_spaces("SPACE")
    if not spaces:
        return 0

    # Get all users with sleep_time (they're active users)
    resp = data_tbl.query(
        IndexName="gsi1",
        KeyConditionExpression=Key("gsi1pk").begins_with("SLEEPTIME#") & Key("gsi1sk").begins_with("USER#"),
    )
    from src.db.dynamo import User as DUser
    all_users = [DUser.from_item(i) for i in resp.get("Items", [])]

    for user in all_users:
        now = habits.user_now(user.timezone)
        if now.weekday() != 6 or now.hour != 18:
            continue
        text = build_user_digest(user)
        if not text:
            continue
        message = f"{user_mention(user.google_user_id)} {text}"
        for space in spaces:
            if space.get("space_type") != "DM":
                send_space_message(space["space_id"], message)
        posted += 1
    return posted
