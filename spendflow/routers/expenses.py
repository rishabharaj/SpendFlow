from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pymupdf
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from spendflow.agents.base import AgentPipelineContext
from spendflow.agents.orchestrator import run_expense_pipeline
from spendflow.config import get_settings
from spendflow.database import get_db
from spendflow.models import Expense
from spendflow.schemas import ExpenseOut
from spendflow.services.po_matcher import reverse_expense_po_billing
from spendflow.services.sample_receipts import SAMPLE_SPECS, ensure_sample_fixtures
from spendflow.services.seed import get_or_create_default_policy

router = APIRouter(prefix="/api/expenses", tags=["expenses"])

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}


@router.get("", response_model=list[ExpenseOut])
def list_expenses(
    status_filter: str | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Expense]:
    stmt = (
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .order_by(Expense.id.desc())
    )
    if status_filter and status_filter != "ALL":
        stmt = stmt.where(Expense.status == status_filter)
    if category and category != "ALL":
        stmt = stmt.where(Expense.category == category)
    rows = list(db.scalars(stmt).all())
    if search and search.strip():
        q = search.strip().lower()
        rows = [
            r
            for r in rows
            if q in (r.vendor_name or "").lower()
            or q in (r.invoice_number or "").lower()
            or q in (r.po_number or "").lower()
            or q in (r.vendor_gstin or "").lower()
        ]
    return rows


@router.get("/samples")
def list_sample_fixtures() -> list[dict[str, str]]:
    settings = get_settings()
    ensure_sample_fixtures(settings.sample_dir)
    return [
        {
            "id": s.id,
            "file_name": s.file_name,
            "title": s.title,
            "subtitle": s.subtitle,
            "expected_outcome": s.expected_outcome,
            "badge_color": s.badge_color,
        }
        for s in SAMPLE_SPECS
    ]


@router.post("/upload", response_model=ExpenseOut, status_code=status.HTTP_201_CREATED)
def upload_expense(
    file: UploadFile = File(...),
    submitted_by: str = Form(default="Aarav Mehta (Employee)"),
    extraction_mode: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Expense:
    settings = get_settings()
    orig_name = Path(file.filename or "receipt.png").name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{ext}'. Allowed: JPG, PNG, WEBP, PDF.",
        )

    upload_dir = Path(settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    saved_name = f"{uuid.uuid4().hex[:10]}_{orig_name}"
    saved_path = upload_dir / saved_name

    with open(saved_path, "wb") as out_f:
        shutil.copyfileobj(file.file, out_f)

    # Validate file integrity cleanly before launching pipeline
    try:
        if ext == ".pdf":
            with pymupdf.open(stream=saved_path.read_bytes(), filetype="pdf") as doc:
                if doc.page_count < 1:
                    raise ValueError("PDF has zero pages")
        else:
            with Image.open(saved_path) as img:
                img.verify()
    except (UnidentifiedImageError, OSError, ValueError, pymupdf.FileDataError) as exc:
        try:
            saved_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid or corrupted {ext.upper()} receipt file: {exc}",
        ) from exc

    policy = get_or_create_default_policy(db)
    ctx = AgentPipelineContext(
        db=db,
        settings=settings,
        policy=policy,
        submitted_by=submitted_by,
        file_path=str(saved_path),
        extraction_mode_override=extraction_mode,
    )
    result_ctx = run_expense_pipeline(ctx)
    if result_ctx.expense is None:
        raise HTTPException(status_code=500, detail="Expense processing pipeline failed")

    exp = db.scalar(
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .where(Expense.id == result_ctx.expense.id)
    )
    if exp is None:
        raise HTTPException(status_code=500, detail="Processed expense not found")
    return exp


@router.post("/sample/{sample_id}", response_model=ExpenseOut, status_code=status.HTTP_201_CREATED)
def process_sample_fixture(
    sample_id: str,
    submitted_by: str = Query(default="Aarav Mehta (Employee)"),
    db: Session = Depends(get_db),
) -> Expense:
    settings = get_settings()
    generated = ensure_sample_fixtures(settings.sample_dir)
    spec = next((s for s in SAMPLE_SPECS if s.id == sample_id), None)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Unknown sample fixture '{sample_id}'")

    src_path = generated[spec.file_name]
    upload_dir = Path(settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest_path = upload_dir / f"{uuid.uuid4().hex[:8]}_{spec.file_name}"
    shutil.copy2(src_path, dest_path)

    policy = get_or_create_default_policy(db)
    ctx = AgentPipelineContext(
        db=db,
        settings=settings,
        policy=policy,
        submitted_by=submitted_by,
        file_path=str(dest_path),
    )
    result_ctx = run_expense_pipeline(ctx)
    if result_ctx.expense is None:
        raise HTTPException(status_code=500, detail="Sample fixture processing failed")

    exp = db.scalar(
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .where(Expense.id == result_ctx.expense.id)
    )
    if exp is None:
        raise HTTPException(status_code=500, detail="Processed sample expense not found")
    return exp


@router.get("/{expense_id}", response_model=ExpenseOut)
def get_expense(expense_id: int, db: Session = Depends(get_db)) -> Expense:
    exp = db.scalar(
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .where(Expense.id == expense_id)
    )
    if exp is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    return exp


@router.get("/{expense_id}/preview")
def get_expense_preview(expense_id: int, db: Session = Depends(get_db)) -> FileResponse:
    exp = db.scalar(select(Expense).where(Expense.id == expense_id))
    if exp is None:
        raise HTTPException(status_code=404, detail="Expense not found")

    candidate = Path(exp.preview_image_path or exp.file_path)
    if not candidate.exists():
        raise HTTPException(status_code=404, detail="Preview file not found on disk")
    return FileResponse(path=str(candidate))


@router.delete("/{expense_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_expense(expense_id: int, db: Session = Depends(get_db)) -> None:
    exp = db.scalar(select(Expense).where(Expense.id == expense_id))
    if exp is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    reverse_expense_po_billing(db, exp)
    db.delete(exp)
    db.commit()
