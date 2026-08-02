import logging

from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from src.config import settings

log = logging.getLogger(__name__)


def verify_bearer(authorization: str | None) -> bool:
    """Verify the OIDC bearer token Google Chat sends with each event."""
    if not settings.verify_chat_tokens:
        return True
    if not authorization or not authorization.startswith("Bearer "):
        return False
    token = authorization.removeprefix("Bearer ").strip()
    try:
        id_token.verify_token(
            token,
            google_requests.Request(),
            audience=settings.google_project_number,
            certs_url="https://www.googleapis.com/service_accounts/v1/metadata/jwk/chat@system.gserviceaccount.com"
        )
        return True
    except Exception:
        log.warning("Chat event token verification failed", exc_info=True)
        return False
