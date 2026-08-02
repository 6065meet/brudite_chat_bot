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
    # ── rbot-data (Single-Table Design) ─────────────────────────────────────
    {
        "TableName": os.environ.get("DATA_TABLE", "rbot-data"),
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [
            {"AttributeName": "pk", "AttributeType": "S"},
            {"AttributeName": "sk", "AttributeType": "S"},
            {"AttributeName": "gsi1pk", "AttributeType": "S"},
            {"AttributeName": "gsi1sk", "AttributeType": "S"},
            {"AttributeName": "gsi2pk", "AttributeType": "S"},
            {"AttributeName": "gsi2sk", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "pk", "KeyType": "HASH"},
            {"AttributeName": "sk", "KeyType": "RANGE"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "gsi1",
                "KeySchema": [
                    {"AttributeName": "gsi1pk", "KeyType": "HASH"},
                    {"AttributeName": "gsi1sk", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "gsi2",
                "KeySchema": [
                    {"AttributeName": "gsi2pk", "KeyType": "HASH"},
                    {"AttributeName": "gsi2sk", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
    },
]


def create_tables() -> None:
    existing = set(client.list_tables()["TableNames"])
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
