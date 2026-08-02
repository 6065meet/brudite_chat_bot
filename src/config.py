"""Environment-derived settings. Loads .env locally (for dev) and reads
Lambda environment variables in production. Uses os.environ.get() so
Lambda env vars are picked up automatically — no .env file needed.
"""
import os

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_naming_convention="snake", env_file=".env")

    groq_api_key: str = ""
    groq_model: str = "llama-3.1-8b-instant"
    database_url: str = "postgresql+psycopg2://chatbot:chatbot@localhost:5432/chatbot"
    google_project_number: str = ""
    google_application_credentials: str = "/secrets/sa.json"
    verify_chat_tokens: bool = True
    admin_secret: str = "change-me"
    admin_email: str = ""
    reminder_hours_before_sleep: int = 2


settings = Settings()
