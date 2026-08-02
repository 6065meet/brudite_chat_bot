import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from mangum import Mangum

from src import scheduler
from src.config import settings
from src.google_chat.events import router as chat_router

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # DynamoDB tables are created via AWS Console / template.yaml — no migration needed here.
    # Scheduler only runs on uvicorn (local dev / always-on server).
    # On Lambda, APScheduler is a no-op — use Google Cloud Scheduler + /admin endpoints instead.
    scheduler.start()
    log.info("Application startup complete.")
    yield
    scheduler.stop()


app = FastAPI(title="Habit & Reading Bot", lifespan=lifespan)
app.include_router(chat_router)

# Mangum wraps FastAPI for AWS Lambda + API Gateway
handler = Mangum(app)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.post("/admin/reminders")
def admin_reminders(key: str = "") -> dict:
    if key != settings.admin_secret:
        raise HTTPException(status_code=403, detail="Bad key")
    return {"sent": scheduler.reminder_job()}


@app.post("/admin/digest")
def admin_digest(key: str = "") -> dict:
    if key != settings.admin_secret:
        raise HTTPException(status_code=403, detail="Bad key")
    return {"posted": scheduler.digest_job()}


@app.post("/admin/reading-reminder-6pm")
def admin_reading_reminder_6pm(key: str = "") -> dict:
    if key != settings.admin_secret:
        raise HTTPException(status_code=403, detail="Bad key")
    return {"sent": scheduler.reading_reminder_6pm_job()}


@app.post("/admin/reading-reminder-11pm")
def admin_reading_reminder_11pm(key: str = "") -> dict:
    if key != settings.admin_secret:
        raise HTTPException(status_code=403, detail="Bad key")
    return {"sent": scheduler.reading_reminder_11pm_job()}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
