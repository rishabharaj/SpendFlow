# SpendFlow AI — Project Specification

## Vision
Build **SpendFlow AI**, an automated expense & invoice intelligence platform in Python (**FastAPI + Tailwind UI**). Users upload a receipt/invoice photo (or PDF), which flows through a **3-agent Google ADK pipeline**:
1. **Document Agent**: Hybrid extraction (**Vision LLM** via Gemini/OpenAI when configured, or cross-platform **RapidOCR -> Tesseract** local OCR fallback + Indian GST parser) + **Scikit-Learn (TF-IDF + Logistic Regression)** categorization (tracked in **MLflow**).
2. **Policy Agent**: Deterministic **Indian GST validation**, **Policy checks**, **Duplicate detection**, and **2-Way PO matching**.
3. **Approval Agent**: Routes **clean** submissions to **`AUTO_APPROVED`** (updating PO balances) or flagged submissions to **`NEEDS_REVIEW`** for the **Manager Split-Pane Review Queue**, while aggregating all spend on the **Spend Dashboard**.

## Technical Stack
- **Backend**: Python 3.13, FastAPI, SQLAlchemy 2.x, Pydantic v2, Jinja2
- **Database**: SQLite (local dev default) & PostgreSQL (`postgresql+psycopg2://...` via `DATABASE_URL`)
- **UI**: FastAPI + Tailwind CSS + Chart.js + Built-in Role Switcher (`Employee` / `Manager` / `Admin`)
- **Agents**: Google ADK (`SequentialAgent` + `BaseAgent`) with deterministic `SpendFlowAgent` fallback interface
- **OCR / Extraction**: Hybrid Vision LLM (`google-genai`, `openai`) + Cross-platform Local OCR (`RapidOCR` primary -> `Tesseract` fallback, optional Windows OCR local-dev fallback only) + PyMuPDF
- **ML**: Scikit-Learn (`TfidfVectorizer` + `LogisticRegression`) tracked in MLflow
- **Evaluation**: SROIE 2019 field-level F1 (`vendor`, `date`, `total`)
- **Deployment**: Docker, Docker Compose (App + PostgreSQL), Google Cloud Build (`cloudbuild.yaml` -> Cloud Run)
