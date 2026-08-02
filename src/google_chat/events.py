"""FastAPI router for Google Chat events."""

import logging

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from src.db.models import Space
from src.db.session import get_session
from src.google_chat import cards
from src.google_chat.auth import verify_bearer
from src.google_chat.client import send_space_message
from src.services import digest, habits, llm, onboarding, reading
from src.config import settings

log = logging.getLogger(__name__)

router = APIRouter()

# Slash command IDs configured in the Google Cloud console (see README).
CMD_START = "1"
CMD_HABIT = "2"
CMD_READING = "3"
CMD_STATS = "4"
CMD_ADMIN = "5"

ADMIN_EMAIL = getattr(settings, "admin_email", "")


def _user_id(event: dict) -> str:
    return (event.get("user") or {}).get("name", "").removeprefix("users/")


def _display_name(event: dict) -> str:
    return (event.get("user") or {}).get("displayName", "")


def _user_email(event: dict) -> str:
    return (event.get("user") or {}).get("email", "")


def _space_name(event: dict) -> str:
    return (event.get("space") or {}).get("name", "")


def _is_admin(user_email: str, space_name: str, session) -> bool:
    if user_email and ADMIN_EMAIL and user_email == ADMIN_EMAIL:
        return True
    space = session.scalar(
        select(Space).where(Space.space_id == space_name)
    )
    if space and space.admin_email and user_email and user_email == space.admin_email:
        return True
    return False


def _form_values(event: dict) -> dict:
    inputs = (event.get("common") or {}).get("formInputs") or {}
    out = {}
    for name, value in inputs.items():
        values = (value.get("stringInputs") or {}).get("value") or []
        out[name] = values[0] if values else ""
    return out


def _message_text(event: dict) -> str:
    message = event.get("message") or {}
    return (message.get("argumentText") or message.get("text") or "").strip()


def _thread_name(event: dict) -> str:
    return ((event.get("message") or {}).get("thread") or {}).get("name", "")


def _handle_added_to_space(event: dict) -> dict:
    session = get_session()
    try:
        space = event.get("space") or {}
        onboarding.register_space(
            session,
            space.get("name", ""),
            space.get("type", "SPACE"),
            space.get("displayName", ""),
        )
        user_id = _user_id(event)
        if user_id:
            user = habits.get_or_create_user(session, user_id, _display_name(event))
            if space.get("type") == "DM":
                user.dm_space_id = space.get("name", "")
            session.commit()
    finally:
        session.close()
    return cards.option_picker_response()


def _handle_slash(command_id: str, event: dict) -> dict:
    session = get_session()
    try:
        user = habits.get_or_create_user(session, _user_id(event), _display_name(event))
        session.commit()
        user_email = _user_email(event)
        space_name = _space_name(event)
        is_admin = _is_admin(user_email, space_name, session)
        if command_id == CMD_START:
            return cards.option_picker_response()
        if command_id == CMD_HABIT:
            # Habit onboarding is personal — DM only
            space = event.get("space") or {}
            if space.get("type") != "DM":
                return {
                    "text": (
                        "🌱 Habit setup is personal! Open a DM with me and use "
                        "/habit there to set up your reading habit."
                    )
                }
            return cards.habit_onboarding_dialog()
        if command_id == CMD_READING:
            return cards.reading_dialog()
        if command_id == CMD_STATS:
            args = _message_text(event).strip().lower()
            period = None
            if args in ("day", "today"):
                period = "day"
            elif args in ("week", "this week"):
                period = "week"
            elif args in ("month", "this month"):
                period = "month"
            if not period:
                return cards.stats_period_card()
            if is_admin:
                data = digest.admin_stats_data(
                    session, period, space_name, user_email, user.timezone
                )
                return cards.admin_stats_card(data)
            return cards.user_stats_card(
                digest.user_stats_data(session, user, period)
            )
        if command_id == CMD_ADMIN:
            if not is_admin:
                return {"text": "Only admins can set space admins."}
            text = _message_text(event)
            if not text or "@" not in text:
                return {"text": "Usage: /admin meetraj.s@brudite.com — sets the admin for this space."}
            admin_email = text.strip().split()[-1]
            onboarding.set_space_admin(session, space_name, admin_email)
            return {"text": f"✅ Admin set to {admin_email} for this space."}
    finally:
        session.close()
    return {"text": "Unknown command — try /start."}


def _handle_message(event: dict) -> dict:
    session = get_session()
    try:
        user = habits.get_or_create_user(session, _user_id(event), _display_name(event))
        space_name = _space_name(event)
        thread_name = _thread_name(event)
        text = _message_text(event)
        session.commit()

        if not text:
            return cards.option_picker_response()

        improved = reading.try_improve_vague_log(session, user, text, thread_name)
        if improved:
            return {"text": improved}

        kind = llm.classify_message(text)
        if kind == "reading":
            reply = reading.log_reading(session, user, text, space_name, thread_name)
        elif kind == "habit":
            reply = habits.log_progress(session, user, text, space_name, thread_name)
        else:
            return cards.option_picker_response()
        return {"text": reply}
    finally:
        session.close()


def _handle_card_clicked(event: dict) -> dict:
    invoked = (event.get("common") or {}).get("invokedFunction", "")
    if invoked == "open_habit_onboarding":
        return cards.habit_onboarding_dialog()
    if invoked == "open_reading_dialog":
        return cards.reading_dialog()
    if invoked in ("stats_day", "stats_week", "stats_month"):
        session = get_session()
        try:
            user = habits.get_or_create_user(session, _user_id(event), _display_name(event))
            session.commit()
            user_email = _user_email(event)
            space_name = _space_name(event)
            is_admin = _is_admin(user_email, space_name, session)
            period_map = {
                "stats_day": "day",
                "stats_week": "week",
                "stats_month": "month",
            }
            period = period_map[invoked]
            if is_admin:
                data = digest.admin_stats_data(
                    session, period, space_name, user_email, user.timezone
                )
                return cards.admin_stats_card(data)
            return cards.user_stats_card(
                digest.user_stats_data(session, user, period)
            )
        except Exception as e:
            log.exception("Error handling stats period card click")
            return {"text": f"Sorry, something went wrong loading stats: {e}"}
        finally:
            session.close()

    session = get_session()
    try:
        user = habits.get_or_create_user(session, _user_id(event), _display_name(event))
        session.commit()
        form = _form_values(event)

        if invoked == "submit_habit_onboarding":
            ok, message = onboarding.submit_habit_onboarding(session, user, form)
            if not ok:
                return {"action": {"notification": {"text": message}}}
            return {"text": message}

        if invoked == "submit_reading_log":
            space_name = _space_name(event)
            reply = reading.log_reading(
                session,
                user,
                text="",
                space_name=space_name,
                thread_name=_thread_name(event),
                fields=form,
            )
            # In group spaces, post the reply publicly so all members can see it.
            # Fall back to an ephemeral response if the Chat client isn't configured
            # (e.g. no service account during local dev).
            space_event = event.get("space") or {}
            if space_event.get("type") != "DM" and space_name:
                posted = send_space_message(space_name, reply)
                if posted:
                    # Public message sent — close the dialog silently
                    return {
                        "action": {
                            "navigations": [{"endNavigation": {"action": "CLOSE_DIALOG"}}]
                        }
                    }
            # Fallback: return as ephemeral text (DM context or SA not configured)
            return {"text": reply}

    finally:
        session.close()
    return {"text": "Hmm, I don't know that action — try /start."}


@router.post("/chat/events")
async def chat_events(
    request: Request, authorization: str | None = Header(default=None)
) -> JSONResponse:
    if not verify_bearer(authorization):
        raise HTTPException(status_code=401, detail="Invalid event token")
    event = await request.json()
    event_type = event.get("type")
    log.info("Chat event %s from %s", event_type, _space_name(event))

    if event_type == "ADDED_TO_SPACE":
        response = _handle_added_to_space(event)
    elif event_type == "REMOVED_FROM_SPACE":
        response = {}
    elif event_type == "CARD_CLICKED":
        response = _handle_card_clicked(event)
    elif event_type == "MESSAGE":
        message = event.get("message") or {}
        if message.get("slashCommand"):
            response = _handle_slash(
                str(message["slashCommand"].get("commandId", "")), event
            )
        else:
            response = _handle_message(event)
    else:
        response = {}
    return JSONResponse(response or {})
