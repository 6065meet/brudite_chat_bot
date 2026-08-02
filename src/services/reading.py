"""Reading log service — DynamoDB backend."""
import logging
from datetime import datetime

from boto3.dynamodb.conditions import Key

from src.db.dynamo import ReadingLog, data_tbl
from src.services import habits, llm

log = logging.getLogger(__name__)


def _make_sk(log_date: str) -> str:
    """Sort key: 'YYYY-MM-DD#<microsecond-timestamp>' ensures uniqueness and date ordering."""
    ts = datetime.utcnow().strftime("%Y%m%d%H%M%S%f")
    return f"{log_date}#{ts}"


def _store(
    user,
    evaluation: dict,
    space_name: str,
    thread_name: str,
) -> ReadingLog:
    log_date = habits.user_now(user.timezone).strftime("%Y-%m-%d")
    sk = _make_sk(log_date)
    now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    entry = ReadingLog(
        user_id=user.google_user_id,
        sk=sk,
        log_date=log_date,
        book_title=evaluation["book_title"],
        chapter=evaluation["chapter"],
        summary_text=evaluation["summary"],
        quality_score=evaluation["quality_score"],
        is_vague=evaluation["is_vague"],
        space_id=space_name,
        thread_name=thread_name or "",
        created_at=now,
    )
    data_tbl.put_item(Item=entry.to_item())
    return entry


def log_reading(
    user,
    text: str,
    space_name: str,
    thread_name: str,
    fields: dict | None = None,
) -> str:
    """Evaluate + store a reading log; return the thread reply text."""
    if not text and (not fields or all(not v.strip() for v in fields.values())):
        return "Please fill in at least one field — book title, chapter, or summary."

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

    # Always store — even vague logs — so the count is never 0.
    _store(user, evaluation, space_name, thread_name)

    if evaluation["is_vague"]:
        return (
            f"👤 {user.display_name}\n"
            f"📖 Book: {book}\n"
            f"🔖 Chapter: {evaluation['chapter'] or 'N/A'}\n"
            f"📝 Summary: {evaluation['summary']}\n\n"
            f"⚠️ This reads a bit vague.\n"
            f"{evaluation['feedback']}\n\n"
            "Reply in this thread with more specific details and I'll upgrade your log! 💪"
        )

    score = f"{evaluation['quality_score']}/5" if evaluation["quality_score"] else "—"
    parts = [
        f"👤 {user.display_name}",
        f"📖 Book: {book}",
        f"🔖 Chapter: {evaluation['chapter'] or 'N/A'}",
        f"📝 Summary: {evaluation['summary']}",
        f"⭐ Quality: {score}",
        "",
        evaluation["feedback"]
    ]

    questions = llm.generate_reflective_questions(evaluation["summary"])
    if questions:
        parts.append("🤔 Reflect on these:")
        for q in questions:
            parts.append(f"  • {q}")

    return "\n".join(parts)


def try_improve_vague_log(user, text: str, thread_name: str) -> str | None:
    """If this user has a vague reading log in this thread, re-evaluate and update it."""
    if not thread_name:
        return None

    # Query GSI by thread_name
    resp = data_tbl.query(
        IndexName="gsi2",
        KeyConditionExpression=Key("gsi2pk").eq(f"THREAD#{thread_name}") & Key("gsi2sk").eq(f"USER#{user.google_user_id}"),
        FilterExpression="is_vague = :v",
        ExpressionAttributeValues={
            ":v": True,
        },
    )
    items = resp.get("Items", [])
    if not items:
        return None

    # Pick the most recent vague log in this thread
    items.sort(key=lambda i: i.get("created_at", ""), reverse=True)
    entry = ReadingLog.from_item(items[0])

    combined = (
        f"Original summary: {entry.summary_text}\n"
        f"Follow-up detail: {text}"
    )
    evaluation = llm.evaluate_reading_summary(combined)
    if evaluation is None:
        return None

    # Update in place
    entry.book_title = evaluation["book_title"] or entry.book_title
    entry.chapter = evaluation["chapter"] or entry.chapter
    entry.summary_text = evaluation["summary"] or entry.summary_text
    entry.quality_score = evaluation["quality_score"]
    entry.is_vague = evaluation["is_vague"]
    data_tbl.put_item(Item=entry.to_item())

    if evaluation["is_vague"]:
        return f"Still feels a bit thin — {evaluation['feedback']}"
    score = f"{evaluation['quality_score']}/5" if evaluation["quality_score"] else "—"
    return f"Updated ✅ Now that's a proper log — quality {score}. {evaluation['feedback']}"
