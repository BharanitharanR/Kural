from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Kural API"
    app_env: str = "development"
    api_prefix: str = "/v1"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_live_model: str = "gemini-3.1-flash-live-preview"
    planner_provider: str = "auto"  # auto | adk | google-adk | mock
    request_timeout_seconds: float = 30.0
    max_input_chars: int = 4000

    exotel_api_key: str | None = None
    exotel_api_token: str | None = None
    exotel_account_sid: str | None = None
    exotel_number: str | None = None
    kural_public_url: str | None = None

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
