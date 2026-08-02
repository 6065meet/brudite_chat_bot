"""Space and habit onboarding — DynamoDB backend."""
import logging
import re
from zoneinfo import ZoneInfo

from src.db.dynamo import Space, data_tbl
from src.services import habits

log = logging.getLogger(__name__)


def register_space(space_name: str, space_type: str, display: str) -> None:
    from datetime import datetime
    space = Space(
        space_id=space_name,
        space_type=space_type,
        display_name=display or "",
        added_at=datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    data_tbl.put_item(Item=space.to_item())


def set_space_admin(space_name: str, admin_email: str) -> None:
    data_tbl.update_item(
        Key={"pk": f"SPACE#{space_name}", "sk": "METADATA"},
        UpdateExpression="SET admin_email = :e",
        ExpressionAttributeValues={":e": admin_email},
    )


def parse_sleep_time(raw: str) -> str | None:
    """Parse a sleep time string and return 'HH:MM' or None."""
    raw = (raw or "").strip().lower()
    match = re.fullmatch(r"(\d{1,2})[:.]([\d]{2})\s*(am|pm)?", raw)
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    meridiem = match.group(3)
    if meridiem:
        if hour == 12:
            hour = 0
        if meridiem == "pm":
            hour += 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


def submit_habit_onboarding(user, form: dict) -> tuple[bool, str]:
    """Validate the onboarding dialog form; create the reading habit."""
    timezone = (form.get("timezone") or "").strip()
    sleep = parse_sleep_time(form.get("sleep_time") or "")

    try:
        ZoneInfo(timezone)
    except Exception:
        return False, f"'{timezone}' isn't a valid timezone — pick one from the list."
    if sleep is None:
        return False, "Sleep time should look like 23:30 or 11:30 pm."

    habits.create_habit(user, timezone, sleep)
    return True, (
        f"📖 Reading habit is live! Post your daily reading progress in the space "
        f"and @mention me — I'll count it and track your streak. If you haven't logged "
        f"by {sleep} {timezone}, I'll DM you a nudge."
    )
