# Habit & Reading Bot for Google Chat

A Python (FastAPI) Google Chat app that:

1. **Builds reading habits** — onboarding dialog collects timezone and sleep time. Users @mention the bot in DMs to log daily reading progress; streaks are tracked automatically.
2. **Logs reading summaries** — parses book/chapter/summary posts via an LLM, scores quality, auto-detects wague/gibberish/unrelated content (short summaries, no book reference, generic text) and asks the user to rewrite, asks short reflective questions to connect reading to daily life.
3. **Sends DM nudges** — if a user hasn't logged before their stated sleep time, the bot DMs them to keep their streak alive.
4. **Weekly digest** — every Sunday evening (user-local time) the bot posts a per-member recap of habits, streaks, and reading quality to the space.

## Key design decisions

- **User-level data isolation** — each user sees only their own stats. Admins can see everyone's stats with `/stats`.
- **Per-space admin** — use `/admin email@domain.com` to set the admin for a space. Admins see everyone's stats.
- **Motivating reminders** — daily DM reminders with emojis and streak tracking until day 21.
- **Reading habits** — habit tracking is scoped to reading habits for now, with extensibility for more habit types in the future.
- **Simple architecture** — webhook endpoint → backend → database + LLM, no Redis or separate AI microservice.

## Quick start

```bash
# 1. Copy env template and fill in real values
cp .env.example .env
# Edit .env: set GROQ_API_KEY, GOOGLE_PROJECT_NUMBER, GOOGLE_APPLICATION_CREDENTIALS

# 2. Start Postgres
docker compose up -d db

# 3. Run locally (VERIFY_CHAT_TOKENS=false skips Google token checks)
.venv/bin/uvicorn src.main:app --host 127.0.0.1 --port 8000

# 4. Expose a public HTTPS URL (for Google Chat to reach you)
#    e.g. ngrok http 8000
#    Set that URL as the Google Chat app's endpoint in the GCP console.
```

## Google Cloud / Chat console setup

1. Create a GCP project (or use an existing one).
2. Enable the **Google Chat API**.
3. Create a **service account** with the `chat.bot` scope, download the JSON key, and mount it into the container at `/secrets/sa.json` (see `GOOGLE_APPLICATION_CREDENTIALS`).
4. In the Chat API configuration:
   - **App name**: Habit & Reading Bot
   - **Hosting**: HTTP endpoint → `https://<your-url>/chat/events`
   - **Slash commands**: `/start` (id `1`), `/habit` (id `2`), `/reading` (id `3`), `/stats` (id `4`)
   - **Enable DMs**: on
5. Add the app to the community space where members will log habits.

## Docker

```bash
# Build and run (Postgres + app)
docker compose up --build
```

The app is available at `http://localhost:8000` (healthz: `/healthz`).

## Admin / force-run endpoints

For testing reminders and digests without waiting for the scheduler:

```bash
curl -X POST 'http://localhost:8000/admin/reminders?key=<ADMIN_SECRET>'
curl -X POST 'http://localhost:8000/admin/digest?key=<ADMIN_SECRET>'
```

## Tests

```bash
.venv/bin/python -m pytest tests/ -q
```

## Tech decisions

| Concern | Choice |
|---|---|
| Platform | Google Chat (HTTP endpoint app) |
| Language | Python 3.12, FastAPI + Uvicorn |
| LLM | Groq API (`GROQ_API_KEY` + `GROQ_MODEL=llama-3.1-8b-instant`) |
| DB | PostgreSQL 16 via `docker compose` |
| Chat client | `google-apps-chat` (ChatServiceClient) with a service account |
| Scheduler | APScheduler (same process) |
| Storage | `.env` + gitignored; never commit secrets |
