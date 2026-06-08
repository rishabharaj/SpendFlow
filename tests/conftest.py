from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from spendflow.config import Settings, get_settings
from spendflow.database import Base, create_engine_for_url, get_db
from spendflow.main import create_app
from spendflow.services.seed import seed_initial_data


@pytest.fixture()
def test_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    db_file = tmp_path / "test_spendflow.db"
    upload_dir = tmp_path / "uploads"
    sample_dir = tmp_path / "samples"
    upload_dir.mkdir(parents=True, exist_ok=True)
    sample_dir.mkdir(parents=True, exist_ok=True)

    artifact = Path("spendflow/ml/artifacts/expense_categorizer.joblib").resolve()
    settings = Settings(
        database_url=f"sqlite:///{db_file.as_posix()}",
        extraction_mode="local",
        gemini_api_key="",
        openai_api_key="",
        upload_dir=str(upload_dir),
        sample_dir=str(sample_dir),
        model_artifact_path=str(artifact),
        mlflow_tracking_uri=f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}",
    )
    get_settings.cache_clear()
    monkeypatch.setattr("spendflow.config.get_settings", lambda: settings)
    monkeypatch.setattr("spendflow.main.get_settings", lambda: settings)
    monkeypatch.setattr("spendflow.routers.expenses.get_settings", lambda: settings)
    monkeypatch.setattr("spendflow.routers.reviews.get_settings", lambda: settings)
    monkeypatch.setattr("spendflow.services.extraction.pipeline.get_settings", lambda: settings)
    monkeypatch.setattr("spendflow.ml.categorizer.get_settings", lambda: settings)
    return settings


@pytest.fixture()
def db_session(test_settings: Settings) -> Generator[Session, None, None]:
    engine = create_engine_for_url(test_settings.database_url)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with TestingSession() as session:
        seed_initial_data(session, settings=test_settings)
        yield session
    engine.dispose()


@pytest.fixture()
def client(
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    engine = create_engine_for_url(test_settings.database_url)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with TestingSession() as s:
        seed_initial_data(s, settings=test_settings)

    monkeypatch.setattr("spendflow.main.engine", engine, raising=False)
    monkeypatch.setattr("spendflow.main.SessionLocal", TestingSession)
    monkeypatch.setattr("spendflow.main.init_db", lambda target_engine=None: Base.metadata.create_all(bind=engine))

    app = create_app()

    def override_get_db() -> Generator[Session, None, None]:
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()
    engine.dispose()
    get_settings.cache_clear()


def pretty_json(obj: object) -> str:
    return json.dumps(obj, indent=2, default=str)
