# SpendFlow AI — Roadmap

- **Phase 1: Bootstrap, Database & Core Domain**
  - Project manifest (`pyproject.toml`, `.env.example`, `.planning/`), dialect-aware SQLAlchemy models (`SQLite` + `PostgreSQL`), `gst_utils.py` (Mod-36), `schemas.py`.
- **Phase 2: Cross-Platform Extraction & ML Categorization**
  - `local_ocr.py` (`RapidOCR -> Tesseract`), `vision_llm.py`, `gst_parser.py`, `train_categorizer.py` (Scikit-Learn + MLflow), `categorizer.py`.
- **Phase 3: Policy, Duplicate, PO Match & 3-Agent ADK Pipeline**
  - `policy_engine.py`, `duplicate_check.py`, `po_matcher.py`, `DocumentAgent`, `PolicyAgent`, `ApprovalAgent`, `orchestrator.py` (Google ADK + Local Fallback).
- **Phase 4: FastAPI Application, Sample Fixtures & Tailwind UI**
  - `sample_receipts.py` (5 fixtures), `seed.py`, `dashboard_service.py`, API routers, Tailwind + Chart.js + Role Switcher UI.
- **Phase 5: Evaluation, Deployment & Verification**
  - `scripts/evaluate_sroie.py`, `Dockerfile`, `docker-compose.yml`, `cloudbuild.yaml`, `README.md`, 5-tier verification & full `pytest` suite.
