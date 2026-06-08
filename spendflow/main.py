from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from spendflow.agents.orchestrator import ADK_AVAILABLE
from spendflow.config import get_settings
from spendflow.database import SessionLocal, engine, init_db
from spendflow.ml.categorizer import get_model_metrics_summary
from spendflow.routers import dashboard, expenses, policies, purchase_orders, reviews
from spendflow.services.seed import seed_initial_data

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(PACKAGE_DIR / "templates"))


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    settings.ensure_directories()
    init_db()
    with SessionLocal() as db:
        seed_initial_data(db, settings=settings)
    yield
    engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="SpendFlow AI — Indian GST Expense & Invoice Intelligence Platform",
        lifespan=lifespan,
    )

    static_dir = PACKAGE_DIR / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    app.include_router(expenses.router)
    app.include_router(reviews.router)
    app.include_router(purchase_orders.router)
    app.include_router(policies.router)
    app.include_router(dashboard.router)

    @app.get("/health")
    def health() -> dict[str, Any]:
        cfg = get_settings()
        ml_meta = get_model_metrics_summary(cfg.model_artifact_path)
        return {
            "status": "ok",
            "adk_available": ADK_AVAILABLE,
            "vision_llm_configured": cfg.has_vision_api_key,
            "ml_model_ready": Path(cfg.model_artifact_path).exists(),
            "ml_val_accuracy": ml_meta.get("val_accuracy") if ml_meta else None,
            "database_dialect": "sqlite" if cfg.database_url.startswith("sqlite") else "postgresql",
        }

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> HTMLResponse:
        cfg = get_settings()
        return TEMPLATES.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "app_name": cfg.app_name,
                "adk_available": ADK_AVAILABLE,
                "vision_configured": cfg.has_vision_api_key,
            },
        )

    return app


app = create_app()
