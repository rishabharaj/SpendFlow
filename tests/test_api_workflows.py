from __future__ import annotations

from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient

from spendflow.services.gst_utils import make_valid_gstin


def test_health_and_ui_rendered(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["ml_model_ready"] is True

    home = client.get("/")
    assert home.status_code == 200
    assert "SpendFlow AI" in home.text
    assert "Employee" in home.text and "Manager" in home.text and "Admin" in home.text
    # Active dashboard tab must use dark background + white text without hover:bg-slate-100 override
    assert 'data-tab="dashboard"' in home.text
    assert 'class="tab-btn active px-4 py-1.5 rounded-lg text-sm font-medium bg-slate-900 text-white transition"' in home.text


def test_all_5_sample_fixtures_end_to_end(client: TestClient) -> None:
    samples_res = client.get("/api/expenses/samples")
    assert samples_res.status_code == 200
    assert len(samples_res.json()) == 5

    # 1. Clean SaaS (<= ₹10k) -> AUTO_APPROVED
    r1 = client.post("/api/expenses/sample/clean_saas")
    assert r1.status_code == 201, r1.text
    d1 = r1.json()
    assert d1["status"] == "AUTO_APPROVED"
    assert float(d1["total_amount"]) == 8260.0
    assert d1["gst_valid"] is True

    # 2. Clean PO (> ₹10k + PO-2026-101 + valid GST) -> AUTO_APPROVED & PO billed increases
    pos_before = {p["po_number"]: float(p["billed_amount"]) for p in client.get("/api/pos").json()}
    r2 = client.post("/api/expenses/sample/clean_po")
    assert r2.status_code == 201, r2.text
    d2 = r2.json()
    assert d2["status"] == "AUTO_APPROVED"
    assert d2["po_match_status"] == "MATCHED"
    assert d2["vendor_name"] == "Amazon Web Services India Pvt Ltd"
    assert "Invoice Date" in d2["raw_ocr_text"]
    assert float(d2["total_amount"]) == 23600.0
    pos_after = {p["po_number"]: float(p["billed_amount"]) for p in client.get("/api/pos").json()}
    assert pos_after["PO-2026-101"] == pos_before["PO-2026-101"] + 23600.0

    # 3. Policy Breach Meal -> NEEDS_REVIEW (must fail BOTH category cap AND restricted items)
    r3 = client.post("/api/expenses/sample/policy_breach")
    assert r3.status_code == 201, r3.text
    d3 = r3.json()
    assert d3["status"] == "NEEDS_REVIEW"
    assert d3["policy_status"] == "FAIL"
    assert "Craft Beer Pitcher & Wine Selection" in d3["raw_ocr_text"]
    checks_r3 = {c["check_type"]: c for c in d3["checks"]}
    assert checks_r3["POLICY_CATEGORY_CAP"]["status"] == "FAIL"
    assert checks_r3["POLICY_RESTRICTED_ITEMS"]["status"] == "FAIL"

    # 4. Duplicate Invoice -> NEEDS_REVIEW
    r4 = client.post("/api/expenses/sample/duplicate_invoice")
    assert r4.status_code == 201, r4.text
    d4 = r4.json()
    assert d4["status"] == "NEEDS_REVIEW"
    assert d4["duplicate_status"] == "DUPLICATE"

    # 5. PO Mismatch Hardware -> NEEDS_REVIEW
    r5 = client.post("/api/expenses/sample/po_mismatch")
    assert r5.status_code == 201, r5.text
    d5 = r5.json()
    assert d5["status"] == "NEEDS_REVIEW"
    assert d5["po_match_status"] == "MISMATCH"


def test_pdf_upload_preview_and_manager_review_flow(client: TestClient, tmp_path: Path) -> None:
    pdf_path = tmp_path / "office_supplies.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    gstin = make_valid_gstin("27AAACS6621H1Z")
    lines = [
        "TAX INVOICE",
        "Staples Office India",
        f"GSTIN: {gstin}",
        "Invoice No: INV-STP-2026-991",
        "Invoice Date: 05/03/2026",
        "JK Copier Paper A4 Boxes    4,000.00",
        "Sub Total:                  4,000.00",
        "CGST @ 9%:                    360.00",
        "SGST @ 9%:                    360.00",
        "Grand Total:                4,720.00",
    ]
    y = 72
    for ln in lines:
        page.insert_text((60, y), ln, fontsize=12)
        y += 22
    doc.save(str(pdf_path))
    doc.close()

    with open(pdf_path, "rb") as f:
        up = client.post(
            "/api/expenses/upload",
            files={"file": ("office_supplies.pdf", f, "application/pdf")},
            data={"submitted_by": "Aarav Mehta (Employee)", "extraction_mode": "local"},
        )
    assert up.status_code == 201, up.text
    exp = up.json()
    assert exp["extraction_method"] == "pdf_text"
    assert float(exp["total_amount"]) == 4720.0

    # Preview PNG should be served cleanly for PDF
    prev = client.get(f"/api/expenses/{exp['id']}/preview")
    assert prev.status_code == 200
    assert prev.headers["content-type"].startswith("image/png")

    # Unsupported upload extension fails with 400
    bad_up = client.post(
        "/api/expenses/upload",
        files={"file": ("bad.txt", b"hello", "text/plain")},
    )
    assert bad_up.status_code == 400

    # Manager review queue & edit/approve/reject
    queue = client.get("/api/reviews/queue").json()
    assert len(queue) >= 1
    target_id = queue[0]["id"]

    patched = client.patch(
        f"/api/reviews/{target_id}",
        json={"vendor_name": "Updated Vendor Name", "reviewer_name": "Priya Nair (Manager)"},
    )
    assert patched.status_code == 200
    assert patched.json()["vendor_name"] == "Updated Vendor Name"

    if patched.json()["status"] == "NEEDS_REVIEW":
        approved = client.post(
            f"/api/reviews/{target_id}/approve",
            json={"reviewer_name": "Priya Nair (Manager)", "notes": "Verified exception"},
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "APPROVED"

    # Admin Policy update & PO creation + Dashboard summary
    pol_get = client.get("/api/policies")
    assert pol_get.status_code == 200
    assert float(pol_get.json()["auto_approve_max_amount"]) == 10000.0

    pol_put = client.put("/api/policies", json={"max_receipt_age_days": 120})
    assert pol_put.status_code == 200
    assert pol_put.json()["max_receipt_age_days"] == 120

    po_create = client.post(
        "/api/pos",
        json={
            "po_number": "PO-2026-999",
            "vendor_name": "Zoho Corporation Pvt Ltd",
            "total_amount": 50000.0,
        },
    )
    assert po_create.status_code == 201

    dash = client.get("/api/dashboard/summary")
    assert dash.status_code == 200
    assert dash.json()["total_expenses_count"] >= 5

    ml_st = client.get("/api/dashboard/ml-status")
    assert ml_st.status_code == 200
    assert ml_st.json()["model_loaded"] is True


def test_po_billing_idempotency_and_manager_edit_reconciliation(client: TestClient) -> None:
    pos_0 = {p["po_number"]: float(p["billed_amount"]) for p in client.get("/api/pos").json()}
    baseline_billed = pos_0["PO-2026-101"]

    # 1. Auto-approve clean_po (₹23,600) -> PO-2026-101 increments once
    r_po = client.post("/api/expenses/sample/clean_po")
    assert r_po.status_code == 201
    exp_po = r_po.json()
    exp_id = exp_po["id"]
    assert exp_po["status"] == "AUTO_APPROVED"
    pos_1 = {p["po_number"]: float(p["billed_amount"]) for p in client.get("/api/pos").json()}
    assert pos_1["PO-2026-101"] == baseline_billed + 23600.0

    # 2. Re-validating via PATCH must NOT double-bill PO-2026-101
    reval = client.patch(f"/api/reviews/{exp_id}", json={"vendor_name": "Amazon Web Services India Pvt Ltd"})
    assert reval.status_code == 200
    assert reval.json()["status"] == "AUTO_APPROVED"
    pos_2 = {p["po_number"]: float(p["billed_amount"]) for p in client.get("/api/pos").json()}
    assert pos_2["PO-2026-101"] == baseline_billed + 23600.0

    # 3. Rejecting must reverse the PO billing cleanly
    rej = client.post(f"/api/reviews/{exp_id}/reject", json={"notes": "Reversing for check"})
    assert rej.status_code == 200
    assert rej.json()["status"] == "REJECTED"
    pos_3 = {p["po_number"]: float(p["billed_amount"]) for p in client.get("/api/pos").json()}
    assert pos_3["PO-2026-101"] == baseline_billed

    # 4. Re-approving must bill once (not double)
    app = client.post(f"/api/reviews/{exp_id}/approve", json={"notes": "Verified valid"})
    assert app.status_code == 200
    assert app.json()["status"] == "APPROVED"
    pos_4 = {p["po_number"]: float(p["billed_amount"]) for p in client.get("/api/pos").json()}
    assert pos_4["PO-2026-101"] == baseline_billed + 23600.0

    # 5. Deleting an approved PO expense reverses PO billing
    del_res = client.delete(f"/api/expenses/{exp_id}")
    assert del_res.status_code == 204
    pos_5 = {p["po_number"]: float(p["billed_amount"]) for p in client.get("/api/pos").json()}
    assert pos_5["PO-2026-101"] == baseline_billed

    # 6. Manager editing subtotal/tax/total without explicit cgst/sgst reconciles GST_MATH cleanly
    r_meal = client.post("/api/expenses/sample/policy_breach")
    assert r_meal.status_code == 201
    meal_id = r_meal.json()["id"]
    patched = client.patch(
        f"/api/reviews/{meal_id}",
        json={
            "subtotal_amount": 4000.0,
            "tax_amount": 200.0,
            "total_amount": 4200.0,
        },
    )
    assert patched.status_code == 200
    p_data = patched.json()
    checks_by_type = {c["check_type"]: c for c in p_data["checks"]}
    assert checks_by_type["GST_MATH"]["status"] == "PASS"
    assert float(p_data["cgst_amount"]) == 100.0
    assert float(p_data["sgst_amount"]) == 100.0
    assert checks_by_type["POLICY_CATEGORY_CAP"]["status"] == "PASS"


def test_corrupt_upload_and_invalid_po_rejected(client: TestClient) -> None:
    bad_png = client.post(
        "/api/expenses/upload",
        files={"file": ("corrupt.png", b"not-a-real-png-image", "image/png")},
    )
    assert bad_png.status_code == 400

    bad_pdf = client.post(
        "/api/expenses/upload",
        files={"file": ("corrupt.pdf", b"%PDF-1.4 broken bytes", "application/pdf")},
    )
    assert bad_pdf.status_code == 400

    bad_po = client.post(
        "/api/pos",
        json={"po_number": "PO-BAD-1", "vendor_name": "Test Co", "total_amount": -100.0},
    )
    assert bad_po.status_code == 422
