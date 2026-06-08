from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SpendFlow AI"
    database_url: str = "sqlite:///./data/spendflow.db"
    extraction_mode: str = "hybrid"  # "hybrid" | "local" | "vision"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    mlflow_tracking_uri: str = "sqlite:///./data/mlflow.db"
    upload_dir: str = "./data/uploads"
    sample_dir: str = "./data/samples"
    model_artifact_path: str = "./spendflow/ml/artifacts/expense_categorizer.joblib"

    def ensure_directories(self) -> None:
        Path(self.upload_dir).mkdir(parents=True, exist_ok=True)
        Path(self.sample_dir).mkdir(parents=True, exist_ok=True)
        Path(self.model_artifact_path).parent.mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite:///"):
            db_path = self.database_url.removeprefix("sqlite:///")
            if db_path and db_path != ":memory:":
                Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    @property
    def has_vision_api_key(self) -> bool:
        return bool(self.gemini_api_key.strip() or self.openai_api_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
