<div align="center">

# SpendFlow AI

*Automated Corporate Expense Auditing, Multi-Agent Compliance & Indian GST Intelligence Platform*

`Python 3.11+` • `FastAPI` • `Google ADK 2.16.0` • `Scikit-Learn` • `MLflow` • `RapidOCR / Tesseract` • `Docker`

[Architecture](#️-architecture-3-agent-pipeline-google-adk--deterministic-fallback) •
[Policy & GST Rules](#-policy--indian-gst-business-rules) •
[ML & Benchmarks](#-ml-expense-categorization-scikit-learn--mlflow) •
[Demo Fixtures](#-5-built-in-demo-sample-fixtures) •
[Quick Start](#-local-development-sqlite) •
[Docker & Cloud Run](#-docker-compose-linux--postgresql--cloud-run)

</div>

---

**SpendFlow AI** is an automated expense and invoice processing platform built with **FastAPI**, **Tailwind CSS**, **Chart.js**, **Scikit-Learn + MLflow**, **Cross-Platform OCR (RapidOCR → Tesseract)**, **Hybrid Vision LLM**, and a **3-Agent Google ADK Pipeline**.

---

## 🏗️ Architecture: 3-Agent Pipeline (Google ADK + Deterministic Fallback)

Every uploaded receipt or invoice (JPG, PNG, WEBP, PDF) flows sequentially through three single-responsibility agents:

1. **`DocumentAgent`** (`spendflow/agents/document_agent.py`) — *Extraction Only*
   - Computes SHA-256 hash, renders PDF page-1 PNG previews via `PyMuPDF`, runs Hybrid Vision LLM (`gemini-2.5-flash` / `gpt-4o-mini` when configured) or cross-platform local OCR (`RapidOCR` primary → `Tesseract` fallback; optional Windows OCR only as local-dev fallback on `win32`), parses Indian GST fields (`gst_parser.py`), and predicts the spend category using the trained **Scikit-Learn** model.
2. **`PolicyAgent`** (`spendflow/agents/policy_agent.py`) — *Compliance & Verification Only*
   - Runs Indian GSTIN & GST math validation (`gst_utils.py`), 3-layer duplicate detection (`duplicate_check.py`), 2-way Purchase Order matching (`po_matcher.py`), and policy rules (`policy_engine.py`).
3. **`ApprovalAgent`** (`spendflow/agents/approval_agent.py`) — *Final Routing Only*
   - Routes clean expenses to **AUTO_APPROVED** (incrementing PO `billed_amount` when matched) or flagged expenses to **NEEDS_REVIEW** with full `AuditCheck` diagnostics and `AuditLog` entries.

### Google ADK & Windows Compatibility

- `spendflow/agents/orchestrator.py` wraps `DocumentAgent`, `PolicyAgent`, and `ApprovalAgent` in Google ADK `BaseAgent` subclasses orchestrated by `google.adk.agents.SequentialAgent` + `Runner` + `InMemorySessionService` (`google-adk==2.16.0`, verified working natively on Windows Python 3.13 and Linux).
- Every agent also implements the identical Python interface (`SpendFlowAgent.run(context: AgentPipelineContext)`). If `google-adk` is unavailable or raises at runtime, `LocalSequentialOrchestrator` executes the exact same 3 agent classes with identical behavior. Both modes are verified in `tests/test_agents_pipeline.py`.

---

## 📜 Policy & Indian GST Business Rules

- **Global Non-PO Auto-Approve Cap (`₹10,000.00`)**:
  - Expenses ≤ ₹10,000 can auto-approve without a PO (unless a PO# is explicitly present on the invoice, in which case it must match) if category caps, GST, duplicate, and policy checks pass.
  - Invoices **> ₹10,000** can auto-approve **ONLY** if they have **both** a **valid matched PO** (`MATCHED`) **and** **valid GST** (valid 15-char Mod-36 GSTIN + verified GST math/slab), while obeying category caps; otherwise they route to **Manager Review**.
- **Category Caps (INR)**:
  - `Meals`: ₹5,000 | `Travel`: ₹20,000 | `Office Supplies`: ₹10,000 | `Software & SaaS`: ₹25,000 | `Cloud & Infra`: ₹50,000 | `Hardware`: ₹35,000 | `Marketing`: ₹25,000 | `Professional Services`: ₹25,000 | `Other`: ₹10,000.
- **GSTIN Validation Rule**:
  - GSTIN is **required** only when `total_amount > ₹10,000`. Missing GSTIN ≤ ₹10,000 does **not** fail the expense.
  - Whenever a GSTIN **is** present (at any amount), it is **always** validated against the 15-character structure, Indian state codes, and **Mod-36 check digit**; an invalid GSTIN fails the check and routes to **Manager Review**.

---

## 📊 ML Expense Categorization (Scikit-Learn + MLflow)

Trained via `python -m spendflow.ml.train_categorizer` using `TfidfVectorizer(ngram_range=(1, 2), max_features=6000, sublinear_tf=True)` + `LogisticRegression(C=3.0, class_weight="balanced")` on a combined dataset of curated Indian GST invoices and balanced real SROIE 2019 receipts (`rth/sroie-2019-v2` train split), tracked in **MLflow** (`sqlite:///./data/mlflow.db`):

| Metric | Value (Measured) |
| :--- | :--- |
| Dataset Composition | 416 samples (`216` synthetic Indian GST + `200` balanced SROIE receipts) |
| Train / Held-Out Validation Split | 312 train / 104 stratified validation |
| **Train Accuracy** | **99.04%** (`0.9904`) |
| **Validation Accuracy** | **87.50%** (`0.8750`) |
| **Validation Macro F1** | **89.61%** (`0.8961`) |
| **Validation Weighted F1** | **87.73%** (`0.8773`) |
| MLflow Run ID | `7e6a38dbd7c4473584df59b78187bc51` |

---

## 🔍 SROIE 2019 Field-Level Evaluation

Measured directly via `python scripts/evaluate_sroie.py --limit 100` on 100 / 347 receipts from the public SROIE 2019 test split (`rth/sroie-2019-v2`, output saved in [`reports/sroie_evaluation.json`](reports/sroie_evaluation.json)):

| Field | Baseline (Flat OCR + Basic Regex) `P / R / F1` | SpendFlow Pipeline (Spatial OCR + GST/Receipt Parser + Validation) `P / R / F1` | Hybrid Vision LLM + Validation |
| :--- | :--- | :--- | :--- |
| **Vendor** | `0.8200 / 0.8200 / 0.8200` | `0.8500 / 0.8500 / 0.8500` (`+0.0300`) | *Not evaluated (API key not configured)* |
| **Date** | `0.9111 / 0.4100 / 0.5655` | `0.9551 / 0.8500 / 0.8995` (`+0.3340`) | *Not evaluated (API key not configured)* |
| **Total** | `0.5000 / 0.3600 / 0.4186` | `0.7500 / 0.7500 / 0.7500` (`+0.3314`) | *Not evaluated (API key not configured)* |

To benchmark the Vision LLM column with your own Gemini or OpenAI key, set `GEMINI_API_KEY` or `OPENAI_API_KEY` in `.env` and re-run `python scripts/evaluate_sroie.py`.

---

## 🧪 5 Built-in Demo Sample Fixtures

1. **`clean_saas_invoice.png`** (`₹8,260.00`) — Zoho Books (`≤ ₹10,000`, valid GSTIN & 18% CGST/SGST) → `AUTO_APPROVED`
2. **`clean_po_invoice.png`** (`₹23,600.00`) — AWS India (`> ₹10,000`, matched `PO-2026-101` + valid GSTIN & 18% IGST) → `AUTO_APPROVED`
3. **`policy_breach_meal.png`** (`₹9,440.00`) — Social Kitchen & Bar (exceeds Meals ₹5,000 cap + restricted items) → `NEEDS_REVIEW`
4. **`duplicate_invoice.png`** (`₹1,575.00`) — Third Wave Coffee (matches seeded `INV-TWC-2026-1042`) → `NEEDS_REVIEW`
5. **`po_mismatch_hardware.png`** (`₹29,500.00`) — Dell Technologies (`PO-2026-103` vendor & balance mismatch) → `NEEDS_REVIEW`

Use the **Role Switcher** (`Employee` / `Manager` / `Admin`) in the top navigation bar to walk through upload, split-pane manager review/edit/approve/reject, and admin PO & policy configuration.

---

## 🚀 Local Development (SQLite)

```bash
# 1. Create virtual environment & install dependencies
uv venv .venv
.venv\Scripts\activate          # On Linux/macOS: source .venv/bin/activate
uv pip install -e ".[dev]"

# 2. Configure environment (optional API keys for Vision LLM)
cp .env.example .env

# 3. (Optional) Re-train Scikit-Learn + MLflow categorizer
python -m spendflow.ml.train_categorizer

# 4. Run the FastAPI server
uvicorn spendflow.main:app --host 0.0.0.0 --port 8000 --reload
```

Open `http://localhost:8000` in your browser.

---

## 🐳 Docker Compose (Linux + PostgreSQL) & Cloud Run

```bash
# Run SpendFlow AI + PostgreSQL 16 (with tesseract-ocr & RapidOCR installed)
docker compose up --build
```

For Google Cloud Run deployment, configure Artifact Registry variables (`_REGION`, `_REPO`, `_SERVICE`) and submit [`cloudbuild.yaml`](cloudbuild.yaml):

```bash
gcloud builds submit --config cloudbuild.yaml
```

---

## ✅ Verification & Tests

```bash
python -m compileall spendflow tests scripts
python -m ruff check spendflow tests scripts
python -m mypy spendflow
python -m pytest -v
```
