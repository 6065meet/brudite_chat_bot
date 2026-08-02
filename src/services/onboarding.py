import logging
import re
from datetime import time
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from src.db.models import Space, User
from src.services import habits

log = logging.getLogger(__name__)


def register_space(session: Session, space_name: str, space_type: str, display: str) -> None:
    session.merge(
        Space(space_id=space_name, space_type=space_type, display_name=display or "")
    )
    session.commit()


def set_space_admin(session: Session, space_name: str, admin_email: str) -> None:
    """Set the admin email for a space."""
    space = session.scalar(
        select(Space).where(Space.space_id == space_name)
    )
    if space:
        space.admin_email = admin_email
        session.commit()


def parse_sleep_time(raw: str) -> time | None:
    raw = (raw or "").strip().lower()
    match = re.fullmatch(r"(\d{1,2})[:.](\d{2})\s*(am|pm)?", raw)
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
    return time(hour, minute)


def submit_habit_onboarding(
    session: Session, user: User, form: dict
) -> tuple[bool, str]:
    """Validate the onboarding dialog form; create the reading habit."""
    timezone = (form.get("timezone") or "").strip()
    sleep = parse_sleep_time(form.get("sleep_time") or "")

    try:
        ZoneInfo(timezone)
    except Exception:
        return False, f"'{timezone}' isn't a valid timezone — pick one from the list."
    if sleep is None:
        return False, "Sleep time should look like 23:30 or 11:30 pm."

    habits.create_habit(session, user, timezone, sleep)
    return True, (
        f"📖 Reading habit is live! Post your daily reading progress in the space "
        f"and @mention me — I'll count it and track your streak. If you haven't logged "
        f"by {sleep.strftime('%H:%M')} {timezone}, I'll DM you a nudge."
    )
