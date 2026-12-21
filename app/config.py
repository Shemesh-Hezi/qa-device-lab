"""App settings, read from environment variables or a .env file."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"                      # dev / test / ci
    database_url: str = "sqlite:///./data/lab.db"
    session_hours: int = 12                   # how long a login session lasts
    max_devices_per_user: int = 3             # BR-2
    seed_demo_data: bool = True               # load demo users/devices into an empty DB
    display_timezone: str = "Asia/Jerusalem"  # Audit Report dates and times, when the browser sends none


@lru_cache
def get_settings() -> Settings:
    return Settings()
