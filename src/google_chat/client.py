import logging
from functools import lru_cache

from google.apps import chat_v1 as chat
from google.oauth2 import service_account

from src.config import settings

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/chat.bot"]


@lru_cache
def _get_client() -> chat.ChatServiceClient | None:
    try:
        import json
        creds_var = settings.google_application_credentials
        if creds_var.strip().startswith("{"):
            # It's a raw JSON string
            creds = service_account.Credentials.from_service_account_info(
                json.loads(creds_var), scopes=SCOPES
            )
        else:
            # It's a file path
            creds = service_account.Credentials.from_service_account_file(
                creds_var, scopes=SCOPES
            )
        return chat.ChatServiceClient(credentials=creds)
    except Exception:
        log.error("Could not initialise ChatServiceClient", exc_info=True)
        return None


def send_space_message(space_name: str, text: str) -> str | None:
    """Post a message to a space. Returns the message name."""
    client = _get_client()
    if not client:
        return None
    request = chat.CreateMessageRequest(
        parent=space_name, message=chat.Message(text=text)
    )
    try:
        return client.create_message(request=request).name
    except Exception:
        log.exception("Failed to post message to %s", space_name)
        return None


def send_thread_reply(space_name: str, thread_name: str | None, text: str) -> str | None:
    """Reply inside a thread (falls back to a new thread if the name is stale)."""
    client = _get_client()
    if not client:
        return None
    message = chat.Message(text=text)
    request_kwargs: dict = {"parent": space_name, "message": message}
    if thread_name:
        message.thread = chat.Thread(name=thread_name)
        request_kwargs["message_reply_option"] = (
            "REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD"
        )
    try:
        return client.create_message(
            request=chat.CreateMessageRequest(**request_kwargs)
        ).name
    except Exception:
        log.exception("Failed to reply in thread of %s", space_name)
        return None


def send_dm(user_google_name: str, text: str) -> str | None:
    """Find-or-create the DM space with a user and message them.

    user_google_name: the 'users/XXXX' resource name from Chat events.
    Returns the DM space name ('spaces/YYYY').
    """
    client = _get_client()
    if not client:
        return None
    try:
        space = client.set_up_space(
            request=chat.SetUpSpaceRequest(
                space=chat.Space(
                    space_type=chat.Space.SpaceType.DIRECT_MESSAGE
                ),
                memberships=[
                    chat.Membership(
                        member=chat.User(
                            name=user_google_name,
                            type=chat.User.Type.HUMAN,
                        )
                    )
                ],
            )
        )
    except Exception:
        log.exception("Failed to set up DM space with %s", user_google_name)
        return None
    if send_space_message(space.name, text) is None:
        return None
    return space.name


def list_space_members(space_name: str) -> list[dict]:
    """Return human members of a space.

    Each dict has google_user_id, display_name, and email.
    Falls back to an empty list on any API error.
    """
    client = _get_client()
    if not client:
        return []
    try:
        request = chat.ListMembershipsRequest(parent=space_name)
        members: list[dict] = []
        for membership in client.list_memberships(request=request):
            user = membership.member
            if not user:
                continue
            user_type = getattr(user, "type_", getattr(user, "type", None))
            if user_type != chat.User.Type.HUMAN:
                continue
            user_id = (user.name or "").removeprefix("users/")
            members.append(
                {
                    "google_user_id": user_id,
                    "display_name": getattr(user, "display_name", ""),
                    "email": "",
                }
            )
        return members
    except Exception:
        log.exception("Failed to list members of %s", space_name)
        return []


def user_mention(google_user_id: str) -> str:
    return f"<users/{google_user_id}>"
