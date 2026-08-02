"""Validate Google Chat credentials before deploying.

Usage:
    GROQ_API_KEY=... GOOGLE_PROJECT_NUMBER=123 GOOGLE_APPLICATION_CREDENTIALS=/path/to/sa.json python scripts/check_creds.py
"""

import json
import sys
from pathlib import Path

# Ensure the project root is on the path when run from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import settings

errors: list[str] = []

# 1. Project number
if not settings.google_project_number:
    errors.append("GOOGLE_PROJECT_NUMBER is not set — needed for token verification audience.")
else:
    print(f"GOOGLE_PROJECT_NUMBER: {settings.google_project_number} OK")

# 2. Credentials file
cred_path = Path(settings.google_application_credentials)
if not cred_path.exists():
    errors.append(f"GOOGLE_APPLICATION_CREDENTIALS file not found: {cred_path}")
else:
    try:
        data = json.loads(cred_path.read_text())
        for field in ("client_email", "private_key", "project_id"):
            if field not in data:
                errors.append(f"Service account JSON missing '{field}'")
        print(f"GOOGLE_APPLICATION_CREDENTIALS: {cred_path} OK ({data.get('client_email', '?')})")
    except (json.JSONDecodeError, OSError) as e:
        errors.append(f"Cannot parse service account JSON: {e}")

# 3. ChatServiceClient creation
try:
    from src.google_chat.client import _get_client
    client = _get_client()
    if client is None:
        errors.append("ChatServiceClient is None — check that the service account JSON is valid and has the chat.bot scope.")
    else:
        print("ChatServiceClient: OK")
except Exception as e:
    errors.append(f"ChatServiceClient creation failed: {e}")

# 4. Groq key
if not settings.groq_api_key:
    errors.append("GROQ_API_KEY is not set — LLM features (vague detection, digests, encouragement) will be disabled.")
else:
    print("GROQ_API_KEY: set OK")

# 5. DynamoDB configuration
import os
region = os.environ.get("AWS_REGION")
endpoint = os.environ.get("AWS_ENDPOINT_URL")
if not region and not endpoint:
    errors.append("Neither AWS_REGION nor AWS_ENDPOINT_URL is set.")
else:
    target = f"Local ({endpoint})" if endpoint else f"AWS ({region})"
    print(f"DynamoDB Target: {target} OK")

print()
if errors:
    print("ERRORS:")
    for e in errors:
        print(f"  ✗ {e}")
    sys.exit(1)
print("All checks passed.")
