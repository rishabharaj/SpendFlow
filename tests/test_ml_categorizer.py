from __future__ import annotations

from pathlib import Path

from spendflow.ml.categorizer import CATEGORIES, categorize_expense, get_model_metrics_summary


def test_ml_artifact_exists_and_predicts_categories() -> None:
    artifact = Path("spendflow/ml/artifacts/expense_categorizer.joblib")
    assert artifact.exists(), "Trained ML categorizer joblib artifact must exist"

    metrics = get_model_metrics_summary(str(artifact))
    assert metrics is not None
    assert metrics["val_accuracy"] > 0.60

    cases = [
        ("Amazon Web Services India", "AWS EC2 compute instances S3 storage RDS Postgres cloud", "Cloud & Infra"),
        ("Zoho Corporation Pvt Ltd", "Zoho Books CRM annual SaaS subscription license", "Software & SaaS"),
        ("InterGlobe Aviation IndiGo", "Flight ticket DEL to BLR PNR airfare", "Travel"),
        ("Third Wave Coffee Roasters", "Cappuccino croissant cafe lunch meal", "Meals"),
        ("Apple India Authorised", "MacBook Pro 14 laptop workstation monitor", "Hardware"),
        ("Khaitan & Partners LLP", "Legal advisory MSA contract review GST audit", "Professional Services"),
    ]
    for vendor, text, expected in cases:
        cat, conf, source = categorize_expense(vendor, text, artifact_path=str(artifact))
        assert cat in CATEGORIES
        assert cat == expected
        assert conf > 0.25
        assert source == "sklearn_tfidf_logreg"


def test_ml_missing_artifact_graceful_backup(tmp_path: Path) -> None:
    missing = tmp_path / "nonexistent.joblib"
    cat, conf, source = categorize_expense(
        "Third Wave Coffee",
        "Latte and restaurant lunch",
        artifact_path=str(missing),
    )
    assert cat == "Meals"
    assert source == "keyword_backup"
    assert conf > 0.3
