#!/usr/bin/env python3
"""Create all DynamoDB tables locally (DynamoDB Local) or in AWS.

Usage:
  # Local dev (DynamoDB Local must be running on port 8001)
  AWS_ENDPOINT_URL=http://localhost:8001 python scripts/create_dynamo_tables.py

  # Real AWS (uses your configured credentials)
  python scripts/create_dynamo_tables.py
"""
import os
import sys

import boto3

REGION = os.environ.get("AWS_REGION", "ap-south-1")
ENDPOINT = os.environ.get("AWS_ENDPOINT_URL")

kwargs: dict = {"region_name": REGION}
if ENDPOINT:
    kwargs["endpoint_url"] = ENDPOINT
    # DynamoDB Local needs dummy creds
    kwargs.setdefault("aws_access_key_id", os.environ.get("AWS_ACCESS_KEY_ID", "local"))
    kwargs.setdefault("aws_secret_access_key", os.environ.get("AWS_SECRET_ACCESS_KEY", "local"))

client = boto3.client("dynamodb", **kwargs)

TABLES = [
    # ── rbot-users ──────────────────────────────────────────────────────────
    {
        "TableName": os.environ.get("USERS_TABLE", "rbot-users"),
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [
            {"AttributeName": "google_user_id", "AttributeType": "S"},
            {"AttributeName": "has_sleep_time",  "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "google_user_id", "KeyType": "HASH"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "has_sleep_time-index",
                "KeySchema": [{"AttributeName": "has_sleep_time", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    },
    # ── rbot-spaces ─────────────────────────────────────────────────────────
    {
        "TableName": os.environ.get("SPACES_TABLE", "rbot-spaces"),
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [
            {"AttributeName": "space_id",   "AttributeType": "S"},
            {"AttributeName": "space_type", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "space_id", "KeyType": "HASH"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "space_type-index",
                "KeySchema": [{"AttributeName": "space_type", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    },
    # ── rbot-reading-logs ───────────────────────────────────────────────────
    {
        "TableName": os.environ.get("READING_TABLE", "rbot-reading-logs"),
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [
            {"AttributeName": "user_id",        "AttributeType": "S"},
            {"AttributeName": "sk",             "AttributeType": "S"},
            {"AttributeName": "space_id",       "AttributeType": "S"},
            {"AttributeName": "log_date",       "AttributeType": "S"},
            {"AttributeName": "thread_name_idx","AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "user_id", "KeyType": "HASH"},
            {"AttributeName": "sk",      "KeyType": "RANGE"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "space_id-log_date-index",
                "KeySchema": [
                    {"AttributeName": "space_id",  "KeyType": "HASH"},
                    {"AttributeName": "log_date",  "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "thread_name-index",
                "KeySchema": [{"AttributeName": "thread_name_idx", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
    },
    # ── rbot-habits ─────────────────────────────────────────────────────────
    {
        "TableName": os.environ.get("HABITS_TABLE", "rbot-habits"),
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [
            {"AttributeName": "user_id", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "user_id", "KeyType": "HASH"},
        ],
    },
    # ── rbot-habit-logs ─────────────────────────────────────────────────────
    {
        "TableName": os.environ.get("HABIT_LOGS_TABLE", "rbot-habit-logs"),
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [
            {"AttributeName": "user_id",  "AttributeType": "S"},
            {"AttributeName": "log_date", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "user_id",  "KeyType": "HASH"},
            {"AttributeName": "log_date", "KeyType": "RANGE"},
        ],
    },
    # ── rbot-reminders-sent ─────────────────────────────────────────────────
    {
        "TableName": os.environ.get("REMINDERS_TABLE", "rbot-reminders-sent"),
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [
            {"AttributeName": "user_id",   "AttributeType": "S"},
            {"AttributeName": "date_kind", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "user_id",   "KeyType": "HASH"},
            {"AttributeName": "date_kind", "KeyType": "RANGE"},
        ],
    },
]


def create_tables() -> None:
    existing = {t["TableName"] for t in client.list_tables()["TableNames"]}
    created = 0
    for spec in TABLES:
        name = spec["TableName"]
        if name in existing:
            print(f"  ✓ {name} (already exists)")
            continue
        client.create_table(**spec)
        print(f"  ✅ Created {name}")
        created += 1
    print(f"\nDone. {created} table(s) created, {len(TABLES) - created} already existed.")


if __name__ == "__main__":
    target = ENDPOINT or f"AWS ({REGION})"
    print(f"Creating DynamoDB tables on: {target}\n")
    try:
        create_tables()
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
