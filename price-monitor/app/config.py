from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/price_monitor"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/0"

    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str = "noreply@example.com"
    smtp_password: str = ""
    from_email: str = "noreply@example.com"

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    external_price_api_url: str = "http://localhost:8080/api/prices"
    price_check_interval_minutes: int = 5

    secret_key: str = "change-me-in-production"

    class Config:
        env_file = ".env"


@lru_cache()
def get_settings() -> Settings:
    return Settings()