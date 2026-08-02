"""Single source of truth for boto3 DynamoDB tables and plain-Python dataclasses.

Uses Single-Table Design pattern:
  - Table: rbot-data
  - Partition Key: pk
  - Sort Key: sk
  - GSI 1: gsi1pk, gsi1sk
  - GSI 2: gsi2pk, gsi2sk
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

import boto3
from dotenv import load_dotenv

load_dotenv()

DATA_TABLE = os.environ.get("DATA_TABLE", "rbot-data")

_kwargs: dict = {}
_endpoint = os.environ.get("AWS_ENDPOINT_URL")
if _endpoint:
    _kwargs["endpoint_url"] = _endpoint

dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "ap-south-1"), **_kwargs)

data_tbl = dynamodb.Table(DATA_TABLE)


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
            google_user_id=item["pk"].replace("USER#", ""),
            display_name=item.get("display_name", ""),
            timezone=item.get("timezone", "Asia/Kolkata"),
            sleep_time=item.get("sleep_time"),
            dm_space_id=item.get("dm_space_id"),
            created_at=item.get("created_at", ""),
        )

    def to_item(self) -> dict:
        item: dict = {
            "pk": f"USER#{self.google_user_id}",
            "sk": "PROFILE",
            "display_name": self.display_name,
            "timezone": self.timezone,
        }
        if self.sleep_time:
            item["sleep_time"] = self.sleep_time
            item["gsi1pk"] = f"SLEEPTIME#{self.sleep_time}" # For sleep time queries
            item["gsi1sk"] = f"USER#{self.google_user_id}"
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
            space_id=item["pk"].replace("SPACE#", ""),
            space_type=item.get("space_type", "SPACE"),
            display_name=item.get("display_name", ""),
            admin_email=item.get("admin_email"),
            added_at=item.get("added_at", ""),
        )

    def to_item(self) -> dict:
        item: dict = {
            "pk": f"SPACE#{self.space_id}",
            "sk": "METADATA",
            "space_type": self.space_type,
            "display_name": self.display_name,
        }
        if self.space_type:
            item["gsi1pk"] = f"TYPE#{self.space_type}"
            item["gsi1sk"] = f"SPACE#{self.space_id}"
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
            user_id=item["pk"].replace("USER#", ""),
            sk=item["sk"].replace("READ#", ""),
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
            "pk": f"USER#{self.user_id}",
            "sk": f"READ#{self.sk}",
            "log_date": self.log_date,
            "book_title": self.book_title,
            "chapter": self.chapter,
            "summary_text": self.summary_text,
            "is_vague": self.is_vague,
            "space_id": self.space_id,
            "thread_name": self.thread_name,
            "created_at": self.created_at,
        }
        if self.space_id:
            item["gsi1pk"] = f"SPACE#{self.space_id}"
            item["gsi1sk"] = f"DATE#{self.log_date}"
        if self.quality_score is not None:
            item["quality_score"] = self.quality_score
        if self.thread_name:
            item["gsi2pk"] = f"THREAD#{self.thread_name}"
            item["gsi2sk"] = f"USER#{self.user_id}"
        return item


@dataclass
class Habit:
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
            user_id=item["pk"].replace("USER#", ""),
            name=item.get("name", "reading"),
            active=bool(item.get("active", True)),
            current_streak=int(item.get("current_streak", 0)),
            longest_streak=int(item.get("longest_streak", 0)),
            last_log_date=item.get("last_log_date"),
            created_at=item.get("created_at", ""),
        )

    def to_item(self) -> dict:
        item: dict = {
            "pk": f"USER#{self.user_id}",
            "sk": f"HABIT#{self.name}",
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
    user_id: str
    log_date: str                        # "YYYY-MM-DD"
    raw_text: str = ""
    llm_note: str = ""
    space_id: str = ""
    thread_name: str = ""

    @staticmethod
    def from_item(item: dict) -> "HabitLog":
        return HabitLog(
            user_id=item["pk"].replace("USER#", ""),
            log_date=item["sk"].replace("HLOG#", ""),
            raw_text=item.get("raw_text", ""),
            llm_note=item.get("llm_note", ""),
            space_id=item.get("space_id", ""),
            thread_name=item.get("thread_name", ""),
        )

    def to_item(self) -> dict:
        return {
            "pk": f"USER#{self.user_id}",
            "sk": f"HLOG#{self.log_date}",
            "log_date": self.log_date,
            "raw_text": self.raw_text,
            "llm_note": self.llm_note,
            "space_id": self.space_id,
            "thread_name": self.thread_name,
        }


@dataclass
class ReminderSent:
    date_str: str
    user_id: str
    
    @staticmethod
    def from_item(item: dict) -> "ReminderSent":
        return ReminderSent(
            date_str=item["pk"].replace("REMIND#", ""),
            user_id=item["sk"].replace("USER#", ""),
        )
        
    def to_item(self) -> dict:
        return {
            "pk": f"REMIND#{self.date_str}",
            "sk": f"USER#{self.user_id}",
        }
