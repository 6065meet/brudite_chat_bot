from datetime import date, datetime, time

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    google_user_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(256), default="")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    sleep_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    dm_space_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    habits: Mapped[list["Habit"]] = relationship(back_populates="user")


class Space(Base):
    __tablename__ = "spaces"

    space_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    space_type: Mapped[str] = mapped_column(String(32), default="SPACE")
    display_name: Mapped[str] = mapped_column(String(256), default="")
    admin_email: Mapped[str | None] = mapped_column(String(256), nullable=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Habit(Base):
    __tablename__ = "habits"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(256))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    user: Mapped[User] = relationship(back_populates="habits")
    streak: Mapped["Streak | None"] = relationship(back_populates="habit", uselist=False)


class HabitLog(Base):
    __tablename__ = "habit_logs"
    __table_args__ = (UniqueConstraint("habit_id", "log_date", name="uq_habit_log_day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    habit_id: Mapped[int] = mapped_column(ForeignKey("habits.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    log_date: Mapped[date] = mapped_column(Date)
    raw_text: Mapped[str] = mapped_column(Text, default="")
    llm_note: Mapped[str] = mapped_column(Text, default="")
    space_id: Mapped[str] = mapped_column(String(128), default="")
    thread_name: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Streak(Base):
    __tablename__ = "streaks"

    habit_id: Mapped[int] = mapped_column(ForeignKey("habits.id"), primary_key=True)
    current_streak: Mapped[int] = mapped_column(Integer, default=0)
    longest_streak: Mapped[int] = mapped_column(Integer, default=0)
    last_log_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    habit: Mapped[Habit] = relationship(back_populates="streak")


class ReadingLog(Base):
    __tablename__ = "reading_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    book_title: Mapped[str] = mapped_column(String(512), default="")
    chapter: Mapped[str] = mapped_column(String(256), default="")
    summary_text: Mapped[str] = mapped_column(Text, default="")
    application_text: Mapped[str] = mapped_column(Text, default="")
    quality_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_vague: Mapped[bool] = mapped_column(Boolean, default=False)
    space_id: Mapped[str] = mapped_column(String(128), default="")
    thread_name: Mapped[str] = mapped_column(String(256), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    log_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)


class ReminderSent(Base):
    __tablename__ = "reminders_sent"
    __table_args__ = (UniqueConstraint("user_id", "date", "kind", name="uq_reminder_day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    date: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(32), default="habit_miss")


class ConversationState(Base):
    __tablename__ = "conversation_state"

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    space_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    flow: Mapped[str] = mapped_column(String(64), default="")
    step: Mapped[str] = mapped_column(String(64), default="")
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
