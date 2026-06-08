from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from spendflow.services.gst_utils import make_valid_gstin


@dataclass(frozen=True)
class SampleFixtureSpec:
    id: str
    file_name: str
    title: str
    subtitle: str
    expected_outcome: str
    badge_color: str


SAMPLE_SPECS: tuple[SampleFixtureSpec, ...] = (
    SampleFixtureSpec(
        id="clean_saas",
        file_name="clean_saas_invoice.png",
        title="Clean SaaS Invoice (₹8,260)",
        subtitle="≤ ₹10,000 cap, valid GSTIN + 18% CGST/SGST -> Auto-Approved",
        expected_outcome="AUTO_APPROVED",
        badge_color="emerald",
    ),
    SampleFixtureSpec(
        id="clean_po",
        file_name="clean_po_invoice.png",
        title="Clean PO Invoice (₹23,600)",
        subtitle="> ₹10,000 with matched PO-2026-101 + valid GST -> Auto-Approved",
        expected_outcome="AUTO_APPROVED",
        badge_color="emerald",
    ),
    SampleFixtureSpec(
        id="policy_breach",
        file_name="policy_breach_meal.png",
        title="Policy Breach Meal (₹9,440)",
        subtitle="Exceeds ₹5,000 Meals cap + restricted alcohol items -> Manager Review",
        expected_outcome="NEEDS_REVIEW",
        badge_color="amber",
    ),
    SampleFixtureSpec(
        id="duplicate_invoice",
        file_name="duplicate_invoice.png",
        title="Duplicate Receipt (₹1,575)",
        subtitle="Matches seeded INV-TWC-2026-1042 -> Flagged Duplicate",
        expected_outcome="NEEDS_REVIEW",
        badge_color="rose",
    ),
    SampleFixtureSpec(
        id="po_mismatch",
        file_name="po_mismatch_hardware.png",
        title="PO Mismatch Hardware (₹29,500)",
        subtitle="PO-2026-103 vendor & balance mismatch -> Manager Review",
        expected_outcome="NEEDS_REVIEW",
        badge_color="rose",
    ),
)


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibrib.ttf" if bold else "C:/Windows/Fonts/calibri.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _draw_spaced_text(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    *,
    fill: tuple[int, int, int] = (15, 23, 42),
    extra_word_gap: float = 6.0,
) -> None:
    if extra_word_gap <= 0 or " " not in text:
        draw.text((x, y), text, fill=fill, font=font)
        return

    cursor_x = x
    base_space = draw.textlength(" ", font=font)
    words = text.split(" ")
    for idx, word in enumerate(words):
        if word:
            draw.text((cursor_x, y), word, fill=fill, font=font)
            cursor_x += draw.textlength(word, font=font)
        if idx < len(words) - 1:
            next_word = words[idx + 1]
            # Keep punctuation symbols like '@' close enough that OCR reads them as normal tokens
            if word == "@" or next_word == "@":
                cursor_x += base_space + 2.0
            else:
                cursor_x += base_space + extra_word_gap


def _render_invoice_image(out_path: Path, lines: list[tuple[str, bool]]) -> None:
    width = 1280
    line_height = 52
    padding_x = 72
    padding_y = 64
    height = max(960, padding_y * 2 + len(lines) * line_height + 40)

    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)

    # Outer receipt border & top banner bar
    draw.rectangle([28, 28, width - 28, height - 28], outline=(203, 213, 225), width=3)
    draw.rectangle([28, 28, width - 28, 44], fill=(15, 23, 42))

    font_regular = _load_font(30, bold=False)
    font_bold = _load_font(32, bold=True)

    y = padding_y + 12
    for text, is_bold in lines:
        if text == "---":
            draw.line([padding_x, y + 14, width - padding_x, y + 14], fill=(148, 163, 184), width=2)
            y += 32
            continue
        font_use = font_bold if is_bold else font_regular
        word_gap = 10.0 if is_bold else 6.0
        if "  " in text and not text.startswith(("GSTIN", "Invoice", "PO No", "Currency")):
            parts = [p.strip() for p in text.rsplit("  ", 1)]
            left_txt = parts[0]
            right_txt = parts[1] if len(parts) > 1 else ""
            if "@" in left_txt or len(left_txt) <= 16:
                draw.text((padding_x, y), left_txt, fill=(15, 23, 42), font=font_use)
            else:
                _draw_spaced_text(draw, padding_x, y, left_txt, font_use, extra_word_gap=word_gap)
            if right_txt:
                rw = draw.textlength(right_txt, font=font_use)
                draw.text((width - padding_x - rw, y), right_txt, fill=(15, 23, 42), font=font_use)
        elif text.startswith(("GSTIN:", "Invoice No:", "Invoice Date:", "PO No:", "Currency:")):
            label, val = text.split(":", 1)
            _draw_spaced_text(draw, padding_x, y, f"{label}:", font_use, extra_word_gap=word_gap)
            draw.text((padding_x + 250, y), val.strip(), fill=(15, 23, 42), font=font_use)
        else:
            _draw_spaced_text(draw, padding_x, y, text, font_use, extra_word_gap=word_gap)
        y += line_height

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")


def ensure_sample_fixtures(sample_dir: str | Path, force: bool = False) -> dict[str, Path]:
    base = Path(sample_dir)
    base.mkdir(parents=True, exist_ok=True)

    today = date.today()
    d_saas = (today - timedelta(days=5)).strftime("%d/%m/%Y")
    d_po = (today - timedelta(days=3)).strftime("%d/%m/%Y")
    d_meal = (today - timedelta(days=2)).strftime("%d/%m/%Y")
    d_dup = (today - timedelta(days=6)).strftime("%d/%m/%Y")
    d_hw = (today - timedelta(days=4)).strftime("%d/%m/%Y")

    fixtures: dict[str, list[tuple[str, bool]]] = {
        "clean_saas_invoice.png": [
            ("TAX INVOICE", True),
            ("Zoho Corporation Pvt Ltd", True),
            ("Estancia IT Park, Vallancheri, Chennai 603202", False),
            (f"GSTIN: {make_valid_gstin('33AAACZ1234A1Z')}", False),
            ("---", False),
            ("Invoice No: INV-ZOHO-2026-8841", False),
            (f"Invoice Date: {d_saas}", False),
            ("Currency: INR", False),
            ("---", False),
            ("Description                       Amount (INR)", True),
            ("Zoho Books Annual Standard Plan        7,000.00", False),
            ("---", False),
            ("Sub Total:                             7,000.00", False),
            ("CGST @ 9%:                               630.00", False),
            ("SGST @ 9%:                               630.00", False),
            ("Grand Total:                           8,260.00", True),
        ],
        "clean_po_invoice.png": [
            ("TAX INVOICE", True),
            ("Amazon Web Services India Pvt Ltd", True),
            ("Bandra Kurla Complex, Mumbai 400051", False),
            (f"GSTIN: {make_valid_gstin('27AAICA3891C1Z')}", False),
            ("---", False),
            ("Invoice No: INV-AWS-2026-9920", False),
            (f"Invoice Date: {d_po}", False),
            ("PO No: PO-2026-101", True),
            ("Currency: INR", False),
            ("---", False),
            ("Description                       Amount (INR)", True),
            ("AWS EC2 & RDS Cloud Infra Usage       20,000.00", False),
            ("---", False),
            ("Sub Total:                            20,000.00", False),
            ("IGST @ 18%:                            3,600.00", False),
            ("Grand Total:                          23,600.00", True),
        ],
        "policy_breach_meal.png": [
            ("TAX INVOICE", True),
            ("Social Kitchen & Bar Bengaluru", True),
            ("Church Street, Bengaluru 560001", False),
            (f"GSTIN: {make_valid_gstin('29AABCS4512D1Z')}", False),
            ("---", False),
            ("Invoice No: INV-SOC-2026-4410", False),
            (f"Invoice Date: {d_meal}", False),
            ("Currency: INR", False),
            ("---", False),
            ("Description                       Amount (INR)", True),
            ("Executive Team Dinner Platter          5,800.00", False),
            ("Craft Beer Pitcher & Wine Selection    2,200.00", False),
            ("---", False),
            ("Sub Total:                             8,000.00", False),
            ("CGST @ 9%:                               720.00", False),
            ("SGST @ 9%:                               720.00", False),
            ("Grand Total:                           9,440.00", True),
        ],
        "duplicate_invoice.png": [
            ("TAX INVOICE", True),
            ("Third Wave Coffee Roasters", True),
            ("Indiranagar 100ft Road, Bengaluru 560038", False),
            (f"GSTIN: {make_valid_gstin('29AAACT7712M1Z')}", False),
            ("---", False),
            ("Invoice No: INV-TWC-2026-1042", False),
            (f"Invoice Date: {d_dup}", False),
            ("Currency: INR", False),
            ("---", False),
            ("Description                       Amount (INR)", True),
            ("Client Coffee Meeting & Pastries       1,500.00", False),
            ("---", False),
            ("Sub Total:                             1,500.00", False),
            ("CGST @ 2.5%:                              37.50", False),
            ("SGST @ 2.5%:                              37.50", False),
            ("Grand Total:                           1,575.00", True),
        ],
        "po_mismatch_hardware.png": [
            ("TAX INVOICE", True),
            ("Dell Technologies India Pvt Ltd", True),
            ("Divyasree Greens, Bengaluru 560071", False),
            (f"GSTIN: {make_valid_gstin('29AAACD1928K1Z')}", False),
            ("---", False),
            ("Invoice No: INV-DELL-2026-7731", False),
            (f"Invoice Date: {d_hw}", False),
            ("PO No: PO-2026-103", True),
            ("Currency: INR", False),
            ("---", False),
            ("Description                       Amount (INR)", True),
            ("Dell UltraSharp 27 Monitor & Dock     25,000.00", False),
            ("---", False),
            ("Sub Total:                            25,000.00", False),
            ("IGST @ 18%:                            4,500.00", False),
            ("Grand Total:                          29,500.00", True),
        ],
    }

    generated: dict[str, Path] = {}
    for fname, lines in fixtures.items():
        fpath = base / fname
        if force or not fpath.exists():
            _render_invoice_image(fpath, lines)
        generated[fname] = fpath

    return generated
