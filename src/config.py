"""Environment-derived settings. Loads .env locally (for dev) and reads
Lambda environment variables in production.
DynamoDB table names are read from env vars; table handles live in src/db/dynamo.py.
"""
import os

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_naming_convention="snake", env_file=".env", extra="ignore")


    groq_api_key: str = ""
    groq_model: str = "llama-3.1-8b-instant"
    google_project_number: str = ""
    google_application_credentials: str = "/tmp/sa.json"
    verify_chat_tokens: bool = True
    admin_secret: str = "change-me"
    admin_email: str = ""
    reminder_hours_before_sleep: int = 2

    # DynamoDB table names (also set in src/db/dynamo.py via os.environ directly)
    users_table: str = "rbot-users"
    spaces_table: str = "rbot-spaces"
    reading_table: str = "rbot-reading-logs"
    habits_table: str = "rbot-habits"
    habit_logs_table: str = "rbot-habit-logs"
    reminders_table: str = "rbot-reminders-sent"


settings = Settings()
