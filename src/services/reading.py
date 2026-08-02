import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import ReadingLog, User
from src.services import habits, llm

log = logging.getLogger(__name__)


def _store(
    session: Session,
    user: User,
    evaluation: dict,
    space_name: str,
    thread_name: str,
) -> ReadingLog:
    log_date = habits.user_now(user.timezone).date()
    entry = ReadingLog(
        user_id=user.id,
        book_title=evaluation["book_title"],
        chapter=evaluation["chapter"],
        summary_text=evaluation["summary"],
        quality_score=evaluation["quality_score"],
        is_vague=evaluation["is_vague"],
        space_id=space_name,
        thread_name=thread_name or "",
        log_date=log_date,
    )
    session.add(entry)
    session.commit()
    return entry


def log_reading(
    session: Session,
    user: User,
    text: str,
    space_name: str,
    thread_name: str,
    fields: dict | None = None,
) -> str:
    """Evaluate + store a reading log; return the thread reply text."""
    # Reject empty submissions
    if not text and (not fields or all(not v.strip() for v in fields.values())):
        return "Please fill in at least one field — book title, chapter, or summary."

    # Validate fields before calling the LLM
    if fields:
        missing = []
        if not (fields.get("book_title") or "").strip():
            missing.append("book title")
        if not (fields.get("chapter") or "").strip():
            missing.append("chapter")
        if not (fields.get("summary") or "").strip():
            missing.append("summary")
        if missing:
            return (
                "Looks like some fields are missing: "
                + ", ".join(missing)
                + ". Please fill them in and try again."
            )

    evaluation = llm.evaluate_reading_summary(text, fields)
    if evaluation is None:
        return "Couldn't evaluate your reading log right now — try again in a moment."

    book = evaluation["book_title"] or "your book"
    chapter = f" ({evaluation['chapter']})" if evaluation["chapter"] else ""

    # Always store the log — even vague ones — so the log count is never 0.
    # Vague logs are flagged is_vague=True; try_improve_vague_log() can upgrade them later.
    _store(session, user, evaluation, space_name, thread_name)

    if evaluation["is_vague"]:
        return (
            f"📖 {book}{chapter} — logged, but this reads a bit vague.\n"
            f"{evaluation['feedback']}\n\n"
            "Reply in this thread with more specific details and I'll upgrade your log! 💪"
        )

    # Build the reply with quality score and feedback
    score = f"{evaluation['quality_score']}/5" if evaluation["quality_score"] else "—"
    parts = [f"📖 {book}{chapter} — logged! Quality: {score}.", evaluation["feedback"]]

    # Add reflective questions
    questions = llm.generate_reflective_questions(evaluation["summary"])
    if questions:
        parts.append("🤔 Reflect on these:")
        for q in questions:
            parts.append(f"  • {q}")

    return "\n".join(parts)


def try_improve_vague_log(
    session: Session, user: User, text: str, thread_name: str
) -> str | None:
    """If this user has a vague reading log in this thread, re-evaluate the
    combined content and update it. Returns reply text, or None if not applicable."""
    if not thread_name:
        return None
    entry = session.scalar(
        select(ReadingLog)
        .where(
            ReadingLog.thread_name == thread_name,
            ReadingLog.user_id == user.id,
            ReadingLog.is_vague.is_(True),
        )
        .order_by(ReadingLog.created_at.desc())
    )
    if entry is None:
        return None

    combined = (
        f"Original summary: {entry.summary_text}\n"
        f"Follow-up detail: {text}"
    )
    evaluation = llm.evaluate_reading_summary(combined)
    if evaluation is None:
        return None
    entry.book_title = evaluation["book_title"] or entry.book_title
    entry.chapter = evaluation["chapter"] or entry.chapter
    entry.summary_text = evaluation["summary"] or entry.summary_text
    entry.quality_score = evaluation["quality_score"]
    entry.is_vague = evaluation["is_vague"]
    if entry.log_date is None:
        entry.log_date = habits.user_now(user.timezone).date()
    session.commit()

    if evaluation["is_vague"]:
        return f"Still feels a bit thin — {evaluation['feedback']}"
    score = f"{evaluation['quality_score']}/5" if evaluation["quality_score"] else "—"
    return f"Updated ✅ Now that's a proper log — quality {score}. {evaluation['feedback']}"
