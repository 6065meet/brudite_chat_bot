"""Single source of truth for boto3 DynamoDB tables and plain-Python dataclasses.

Follows the same pattern as the Brudite-webapp aws_clients.py:
  - boto3.resource("dynamodb") at module level
  - One Table handle per DynamoDB table, each name read from env/config
  - Plain @dataclass objects replace SQLAlchemy ORM models

Local dev: set AWS_ENDPOINT_URL=http://localhost:8001 in .env to hit DynamoDB Local.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

import boto3

# ── Table name constants (set as env vars; defaults match template.yaml) ──────

USERS_TABLE      = os.environ.get("USERS_TABLE",        "rbot-users")
SPACES_TABLE     = os.environ.get("SPACES_TABLE",       "rbot-spaces")
READING_TABLE    = os.environ.get("READING_TABLE",      "rbot-reading-logs")
HABITS_TABLE     = os.environ.get("HABITS_TABLE",       "rbot-habits")
HABIT_LOGS_TABLE = os.environ.get("HABIT_LOGS_TABLE",   "rbot-habit-logs")
REMINDERS_TABLE  = os.environ.get("REMINDERS_TABLE",    "rbot-reminders-sent")

# ── boto3 resource + table handles ────────────────────────────────────────────

_kwargs: dict = {}
_endpoint = os.environ.get("AWS_ENDPOINT_URL")
if _endpoint:
    _kwargs["endpoint_url"] = _endpoint

dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "ap-south-1"), **_kwargs)

users_tbl      = dynamodb.Table(USERS_TABLE)
spaces_tbl     = dynamodb.Table(SPACES_TABLE)
reading_tbl    = dynamodb.Table(READING_TABLE)
habits_tbl     = dynamodb.Table(HABITS_TABLE)
habit_logs_tbl = dynamodb.Table(HABIT_LOGS_TABLE)
reminders_tbl  = dynamodb.Table(REMINDERS_TABLE)


# ── Dataclasses (replace SQLAlchemy ORM models) ───────────────────────────────

@dataclass
class User:
    google_user_id: str
    display_name: str = ""
    timezone: str = "Asia/Kolkata"
    sleep_time: str | None = None        # "HH:MM" string
    dm_space_id: str | None = None
    created_at: str = ""

    @staticmethod
    def from_item(item: dict) -> "User":
        return User(
            google_user_id=item["google_user_id"],
            display_name=item.get("display_name", ""),
            timezone=item.get("timezone", "Asia/Kolkata"),
            sleep_time=item.get("sleep_time"),
            dm_space_id=item.get("dm_space_id"),
            created_at=item.get("created_at", ""),
        )

    def to_item(self) -> dict:
        item: dict = {
            "google_user_id": self.google_user_id,
            "display_name": self.display_name,
            "timezone": self.timezone,
        }
        if self.sleep_time:
            item["sleep_time"] = self.sleep_time
            item["has_sleep_time"] = "yes"   # GSI partition key
        if self.dm_space_id:
            item["dm_space_id"] = self.dm_space_id
        if self.created_at:
            item["created_at"] = self.created_at
        return item


@dataclass
class Space:
    space_id: str
    space_type: str = "SPACE"
    display_name: str = ""
    admin_email: str | None = None
    added_at: str = ""

    @staticmethod
    def from_item(item: dict) -> "Space":
        return Space(
            space_id=item["space_id"],
            space_type=item.get("space_type", "SPACE"),
            display_name=item.get("display_name", ""),
            admin_email=item.get("admin_email"),
            added_at=item.get("added_at", ""),
        )

    def to_item(self) -> dict:
        item: dict = {
            "space_id": self.space_id,
            "space_type": self.space_type,
            "display_name": self.display_name,
        }
        if self.admin_email:
            item["admin_email"] = self.admin_email
        if self.added_at:
            item["added_at"] = self.added_at
        return item


@dataclass
class ReadingLog:
    user_id: str
    sk: str                              # "YYYY-MM-DD#<ulid>" — sort key
    log_date: str = ""                   # "YYYY-MM-DD"
    book_title: str = ""
    chapter: str = ""
    summary_text: str = ""
    quality_score: int | None = None
    is_vague: bool = False
    space_id: str = ""
    thread_name: str = ""
    created_at: str = ""

    @staticmethod
    def from_item(item: dict) -> "ReadingLog":
        return ReadingLog(
            user_id=item["user_id"],
            sk=item["sk"],
            log_date=item.get("log_date", ""),
            book_title=item.get("book_title", ""),
            chapter=item.get("chapter", ""),
            summary_text=item.get("summary_text", ""),
            quality_score=int(item["quality_score"]) if item.get("quality_score") is not None else None,
            is_vague=bool(item.get("is_vague", False)),
            space_id=item.get("space_id", ""),
            thread_name=item.get("thread_name", ""),
            created_at=item.get("created_at", ""),
        )

    def to_item(self) -> dict:
        item: dict = {
            "user_id": self.user_id,
            "sk": self.sk,
            "log_date": self.log_date,
            "book_title": self.book_title,
            "chapter": self.chapter,
            "summary_text": self.summary_text,
            "is_vague": self.is_vague,
            "space_id": self.space_id,
            "thread_name": self.thread_name,
            "created_at": self.created_at,
        }
        if self.quality_score is not None:
            item["quality_score"] = self.quality_score
        if self.thread_name:
            item["thread_name_idx"] = self.thread_name  # copied for GSI
        return item


@dataclass
class Habit:
    """One reading habit per user. user_id is the PK."""
    user_id: str
    name: str = "reading"
    active: bool = True
    current_streak: int = 0
    longest_streak: int = 0
    last_log_date: str | None = None     # "YYYY-MM-DD"
    created_at: str = ""

    @staticmethod
    def from_item(item: dict) -> "Habit":
        return Habit(
            user_id=item["user_id"],
            name=item.get("name", "reading"),
            active=bool(item.get("active", True)),
            current_streak=int(item.get("current_streak", 0)),
            longest_streak=int(item.get("longest_streak", 0)),
            last_log_date=item.get("last_log_date"),
            created_at=item.get("created_at", ""),
        )

    def to_item(self) -> dict:
        item: dict = {
            "user_id": self.user_id,
            "name": self.name,
            "active": self.active,
            "current_streak": self.current_streak,
            "longest_streak": self.longest_streak,
        }
        if self.last_log_date:
            item["last_log_date"] = self.last_log_date
        if self.created_at:
            item["created_at"] = self.created_at
        return item


@dataclass
class HabitLog:
    """One log per user per day. PK=user_id, SK=log_date."""
    user_id: str
    log_date: str                        # "YYYY-MM-DD"
    raw_text: str = ""
    llm_note: str = ""
    space_id: str = ""
    thread_name: str = ""

    @staticmethod
    def from_item(item: dict) -> "HabitLog":
        return HabitLog(
            user_id=item["user_id"],
            log_date=item["log_date"],
            raw_text=item.get("raw_text", ""),
            llm_note=item.get("llm_note", ""),
            space_id=item.get("space_id", ""),
            thread_name=item.get("thread_name", ""),
        )

    def to_item(self) -> dict:
        return {
            "user_id": self.user_id,
            "log_date": self.log_date,
            "raw_text": self.raw_text,
            "llm_note": self.llm_note,
            "space_id": self.space_id,
            "thread_name": self.thread_name,
        }
