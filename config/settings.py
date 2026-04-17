from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Project-wide configuration loaded from environment variables and .env file.
    """
    # Alpha Vantage API key (required)
    ALPHA_VANTAGE_API_KEY: str

    # Application settings
    LOG_LEVEL: str = "INFO"
    DATA_PATH: Path = Path("data/")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

# Ensure the data directory exists
settings.DATA_PATH.mkdir(parents=True, exist_ok=True)
