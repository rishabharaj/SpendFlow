from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from spendflow.database import get_db
from spendflow.models import PurchaseOrder
from spendflow.schemas import PurchaseOrderCreateIn, PurchaseOrderOut

router = APIRouter(prefix="/api/pos", tags=["purchase_orders"])


@router.get("", response_model=list[PurchaseOrderOut])
def list_purchase_orders(db: Session = Depends(get_db)) -> list[PurchaseOrder]:
    return list(db.scalars(select(PurchaseOrder).order_by(PurchaseOrder.po_number)).all())


@router.post("", response_model=PurchaseOrderOut, status_code=status.HTTP_201_CREATED)
def create_purchase_order(
    payload: PurchaseOrderCreateIn,
    db: Session = Depends(get_db),
) -> PurchaseOrder:
    po_num = payload.po_number.strip().upper()
    existing = db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_number == po_num))
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"PO '{po_num}' already exists")

    po = PurchaseOrder(
        po_number=po_num,
        vendor_name=payload.vendor_name.strip(),
        vendor_gstin=payload.vendor_gstin.strip().upper() if payload.vendor_gstin else None,
        category=payload.category.strip(),
        total_amount=payload.total_amount,
        billed_amount=payload.billed_amount,
        tolerance_pct=payload.tolerance_pct,
        status=payload.status.strip().upper(),
    )
    db.add(po)
    db.commit()
    db.refresh(po)
    return po


@router.delete("/{po_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_purchase_order(po_id: int, db: Session = Depends(get_db)) -> None:
    po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.id == po_id))
    if po is None:
        raise HTTPException(status_code=404, detail="Purchase Order not found")
    db.delete(po)
    db.commit()
