"""Groq-backed intelligence: classification, extraction, evaluation, digests.

Every public function degrades gracefully — on API or parse failure it returns
None (or a safe default) so a user's log is never dropped because the LLM
hiccuped.
"""

import json
import logging
import re
from functools import lru_cache

from src.config import settings

log = logging.getLogger(__name__)


@lru_cache
def _client():
    if not settings.groq_api_key:
        log.warning("GROQ_API_KEY not set — LLM features disabled")
        return None
    from groq import Groq

    return Groq(api_key=settings.groq_api_key)


def extract_json(text: str) -> dict | None:
    """Parse a JSON object from LLM output, tolerating prose around it."""
    try:
        return json.loads(text)
    except (TypeError, json.JSONDecodeError):
        pass
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
    return None


def _chat_json(system: str, user: str) -> dict | None:
    client = _client()
    if not client:
        return None
    try:
        resp = client.chat.completions.create(
            model=settings.groq_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
            max_tokens=800,
        )
        return extract_json(resp.choices[0].message.content)
    except Exception:
        log.exception("Groq chat call failed")
        return None


def _chat_text(system: str, user: str, max_tokens: int = 500) -> str | None:
    client = _client()
    if not client:
        return None
    try:
        resp = client.chat.completions.create(
            model=settings.groq_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.7,
            max_tokens=max_tokens,
        )
        return (resp.choices[0].message.content or "").strip()
    except Exception:
        log.exception("Groq chat call failed")
        return None


def classify_message(text: str) -> str:
    """Return 'habit', 'reading' or 'other' for a free-text channel message."""
    data = _chat_json(
        "You classify community chat messages for a habit/reading tracker bot. "
        'Reply with JSON {"kind": "habit" | "reading" | "other"}. '
        "'habit' = someone reporting progress on a personal habit (woke up early, "
        "worked out, meditated, 'day 3 done'). 'reading' = someone sharing they "
        "finished a book chapter with a summary or takeaways. Anything else = 'other'.",
        text,
    )
    kind = (data or {}).get("kind", "other")
    return kind if kind in {"habit", "reading", "other"} else "other"


def parse_habit_log(text: str, habit_names: list[str]) -> dict | None:
    """Map a progress message to one of the user's habits + a short note."""
    data = _chat_json(
        "You extract habit check-ins from chat messages. The user's active habits "
        f"are: {json.dumps(habit_names)}. Reply with JSON "
        '{"habit_name": "<exact name from the list>", "note": "<one short phrase '
        'summarising the progress they reported>"}. If the message clearly does '
        'not check in any listed habit, reply {"habit_name": null, "note": null}.',
        text,
    )
    if not data or not data.get("habit_name"):
        return None
    name = str(data["habit_name"])
    if name not in habit_names:
        lower = {h.lower(): h for h in habit_names}
        name = lower.get(name.lower())
        if not name:
            return None
    return {"habit_name": name, "note": str(data.get("note") or "")}


def evaluate_reading_summary(text: str, fields: dict | None = None) -> dict | None:
    """Evaluate a reading log. Returns book/chapter/summary/score/vague."""
    if fields:
        source = (
            f"Book: {fields.get('book_title', '')}\n"
            f"Chapter: {fields.get('chapter', '')}\n"
            f"Summary: {fields.get('summary', '')}"
        )
    else:
        source = text
    data = _chat_json(
        "You evaluate reading logs for a book club. From the message extract and "
        'judge it. Reply with JSON {"book_title": str, "chapter": str, "summary": '
        'str, "quality_score": int 1-5, "is_vague": bool, '
        '"feedback": str}. '
        "A log is vague or gibberish if ANY of these are true: "
        "the summary is shorter than 10 words, OR the summary is generic with no specific idea "
        "from the book (e.g. 'it was good', 'nice chapter', 'my dad beats me'), OR the summary doesn't make logical sense, "
        "OR it reads as random/unrelated text, OR the summary contains "
        "no book-related content at all. quality_score: 1 = vague/gibberish, "
        "2 = some detail but weak, "
        "3 = decent summary with some specific ideas, "
        "4 = good specific ideas, "
        "5 = excellent depth with strong personal reflection tied to the summary. "
        "feedback: if vague/gibberish or weak, one warm question asking for the "
        "specific idea from the book; if good, one sentence "
        "highlighting what was strong.",
        source,
    )
    if not data or "book_title" not in data:
        return None
    try:
        score = int(data.get("quality_score") or 0)
    except (TypeError, ValueError):
        score = 0
    return {
        "book_title": str(data.get("book_title") or "").strip(),
        "chapter": str(data.get("chapter") or "").strip(),
        "summary": str(data.get("summary") or "").strip(),
        "quality_score": score if 1 <= score <= 5 else None,
        "is_vague": bool(data.get("is_vague")),
        "feedback": str(data.get("feedback") or "").strip(),
    }


def generate_reflective_questions(summary: str) -> list[str]:
    """Generate 2 very short reflective questions to help the user connect
    the summary to their own life. Returns a list of question strings."""
    data = _chat_json(
        "You are a reflective reading coach. Based on the user's book summary, "
        "generate exactly 2 very short reflective questions (max 6 words each) "
        "that help them connect the reading to their daily life. The questions should be personal "
        "and introspective.\n"
        "Reply with JSON {\"questions\": [\"question 1\", \"question 2\"]}. "
        "Only include questions that are genuinely reflective, not generic. "
        "Keep each question under 6 words.",
        f"Summary: {summary}",
    )
    if not data or "questions" not in data:
        return []
    questions = data["questions"]
    if not isinstance(questions, list):
        return []
    return [str(q).strip() for q in questions if str(q).strip()]


def habit_encouragement(habit_name: str, streak: int, note: str) -> str:
    fallback = f"Logged ✅ — {streak}-day streak on '{habit_name}'. Keep it going!"
    text = _chat_text(
        "You are a concise, warm habit coach. Reply with ONE short sentence (max "
        "20 words) acknowledging today's progress note and the streak. No emoji "
        "overload, at most one emoji.",
        f"Habit: {habit_name}\nStreak: {streak} days\nToday's note: {note or '(none)'}",
        max_tokens=60,
    )
    return text or fallback


def weekly_digest_text(user_name: str, stats: dict) -> str:
    fallback = (
        f"{user_name}: {stats['days_logged']}/7 days on '{stats['habit_name']}' "
        f"(streak {stats['current_streak']}, best {stats['longest_streak']}), "
        f"{stats['chapters_read']} chapter(s) read."
    )
    text = _chat_text(
        "Write a friendly weekly recap (2-3 sentences) for one member of a habit "
        "+ reading community. Mention concrete numbers, celebrate wins, and if "
        "they missed days give one gentle nudge. Plain text, at most 2 emoji.",
        f"Member: {user_name}\nWeekly stats: {json.dumps(stats)}",
        max_tokens=150,
    )
    return text or fallback
