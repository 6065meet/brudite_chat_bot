import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select

from src.config import settings
from src.db.models import Space
from src.db.session import get_session
from src.google_chat.client import send_dm, send_space_message, user_mention
from src.services import digest, habits

log = logging.getLogger(__name__)

scheduler = BackgroundScheduler()

# IST timezone string used for cron triggers so times are always in Indian time.
_IST = "Asia/Kolkata"


def reminder_job() -> int:
    """DM users who are inside their pre-sleep window without logging today."""
    session = get_session()
    sent = 0
    try:
        due = habits.find_users_needing_reminder(
            session, settings.reminder_hours_before_sleep
        )
        for user, habit, streak, reading_streak in due:
            message = habits.reminder_message(user, habit, streak, reading_streak)
            space = send_dm(
                f"users/{user.google_user_id}",
                message,
            )
            if space:
                user.dm_space_id = space
                habits.mark_reminder_sent(
                    session, user, habits.user_now(user.timezone).date()
                )
                sent += 1
            else:
                log.warning("DM failed for user %s", user.google_user_id)
    finally:
        session.close()
    log.info("reminder_job: %s DM(s) sent", sent)
    return sent


def digest_job() -> int:
    session = get_session()
    try:
        return digest.post_weekly_digests(session)
    finally:
        session.close()


def reading_reminder_6pm_job() -> int:
    """6 PM IST — general daily nudge in all group spaces."""
    session = get_session()
    sent = 0
    try:
        spaces = session.scalars(
            select(Space).where(Space.space_type == "SPACE")
        ).all()
        for space in spaces:
            message = (
                "📚 <b>Reading Reminder 📖</b>\n"
                "Hey everyone! Don't forget to log your reading summary for today. "
                "Use /reading or @mention me with your book, chapter, and summary. "
                "Keep the streak alive! 🔥"
            )
            if send_space_message(space.space_id, message):
                sent += 1
    finally:
        session.close()
    log.info("reading_reminder_6pm_job: %s message(s) sent", sent)
    return sent


def reading_reminder_11pm_job() -> int:
    """11 PM IST — accountability reminder listing members who haven't logged today."""
    session = get_session()
    sent = 0
    try:
        spaces = session.scalars(
            select(Space).where(Space.space_type == "SPACE")
        ).all()
        for space in spaces:
            not_logged = digest.find_not_logged_today(session, space.space_id)
            if not not_logged:
                # Everyone has logged — send a congratulations message
                message = (
                    "🎉 <b>Amazing!</b> Everyone in the space has logged their "
                    "reading today. Keep it up! 🔥📚"
                )
            else:
                mentions = " ".join(
                    user_mention(m["google_user_id"]) for m in not_logged
                )
                names = ", ".join(m["display_name"] for m in not_logged)
                message = (
                    f"⏰ <b>Last Call — 11 PM Reading Reminder!</b>\n"
                    f"These members haven't logged their reading yet today:\n"
                    f"{mentions}\n\n"
                    f"📋 {names}\n\n"
                    f"Log now with /reading or @mention me — don't break your streak! 💪"
                )
            if send_space_message(space.space_id, message):
                sent += 1
    finally:
        session.close()
    log.info("reading_reminder_11pm_job: %s message(s) sent", sent)
    return sent


def start() -> None:
    if scheduler.running:
        return
    # Personal DM reminders — runs every 30 min, checks each user's sleep window
    scheduler.add_job(reminder_job, "interval", minutes=30, id="reminders")
    # Weekly digest — checks every hour, only fires Sunday 18:00 user-local time
    scheduler.add_job(digest_job, "interval", hours=1, id="weekly_digest")
    # 6 PM IST — general group reading nudge
    scheduler.add_job(
        reading_reminder_6pm_job,
        CronTrigger(hour=18, minute=0, timezone=_IST),
        id="reading_reminder_6pm",
    )
    # 11 PM IST — accountability reminder with list of non-logged members
    scheduler.add_job(
        reading_reminder_11pm_job,
        CronTrigger(hour=23, minute=0, timezone=_IST),
        id="reading_reminder_11pm",
    )
    scheduler.start()
    log.info(
        "Scheduler started: DM reminders every 30m · digest check hourly · "
        "group nudge at 6 PM IST · accountability reminder at 11 PM IST"
    )


def stop() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
