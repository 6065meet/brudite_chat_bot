"""Backfill reading_logs.log_date from created_at.

Run this once after the column is added to the table. Safe to rerun: it only
updates rows where log_date is NULL.
"""
import logging

from sqlalchemy import text

from src.db.session import engine

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger(__name__)


def migrate() -> None:
    with engine.begin() as conn:
        log.info("Adding log_date column if it doesn't exist...")
        conn.execute(
            text(
                "ALTER TABLE reading_logs ADD COLUMN IF NOT EXISTS log_date DATE;"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS idx_reading_logs_log_date ON reading_logs(log_date);"
            )
        )
        log.info("Backfilling log_date from created_at...")
        result = conn.execute(
            text(
                "UPDATE reading_logs SET log_date = created_at::date WHERE log_date IS NULL;"
            )
        )
        log.info("Updated %s row(s).", result.rowcount)


if __name__ == "__main__":
    migrate()
