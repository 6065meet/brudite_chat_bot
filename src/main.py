import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException

from src import scheduler
from src.config import settings
from src.db.models import Base
from src.db.session import engine
from src.google_chat.events import router as chat_router

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    log.info("Database tables ready")
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="Habit & Reading Bot", lifespan=lifespan)
app.include_router(chat_router)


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
