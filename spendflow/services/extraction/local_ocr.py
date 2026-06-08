from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OCROutput:
    text: str
    confidence: float
    method: str  # rapidocr | tesseract | pdf_text | windows_ocr | fallback_empty
    preview_image_path: str | None = None
    lines: tuple[str, ...] = ()


@lru_cache(maxsize=1)
def _get_rapidocr_engine() -> Any:
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def preprocess_pil_image(image: Image.Image) -> np.ndarray:
    """Normalize PIL image to BGR uint8 array with safe upscaling for small receipts."""
    rgb = ImageOps.exif_transpose(image).convert("RGB")
    arr = np.array(rgb)
    height, width = arr.shape[:2]
    if width < 1100 and width > 0:
        scale = min(2.2, 1200.0 / float(width))
        new_w = max(1, int(width * scale))
        new_h = max(1, int(height * scale))
        arr = cv2.resize(arr, (new_w, new_h), interpolation=cv2.INTER_CUBIC)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def _group_rapidocr_boxes(detections: list[Any]) -> tuple[list[str], float]:
    """Group RapidOCR detections into visually ordered horizontal rows."""
    if not detections:
        return [], 0.0

    items: list[tuple[float, float, float, str, float]] = []
    scores: list[float] = []
    for det in detections:
        if not det or len(det) < 3:
            continue
        box, text, score = det[0], str(det[1]).strip(), float(det[2])
        if not text:
            continue
        ys = [float(pt[1]) for pt in box]
        xs = [float(pt[0]) for pt in box]
        y_center = sum(ys) / len(ys)
        x_left = min(xs)
        height = max(1.0, max(ys) - min(ys))
        items.append((y_center, x_left, height, text, score))
        scores.append(score)

    if not items:
        return [], 0.0

    items.sort(key=lambda it: (it[0], it[1]))
    avg_h = sum(it[2] for it in items) / len(items)
    row_thresh = max(10.0, avg_h * 0.55)

    rows: list[list[tuple[float, float, float, str, float]]] = []
    for item in items:
        if not rows:
            rows.append([item])
            continue
        last_row_y = sum(r[0] for r in rows[-1]) / len(rows[-1])
        if abs(item[0] - last_row_y) <= row_thresh:
            rows[-1].append(item)
        else:
            rows.append([item])

    lines: list[str] = []
    for row in rows:
        row.sort(key=lambda r: r[1])
        lines.append("  ".join(r[3] for r in row))

    mean_conf = sum(scores) / len(scores) if scores else 0.0
    return lines, round(mean_conf, 4)


def run_rapidocr_on_image(image: Image.Image) -> OCROutput | None:
    """Primary cross-platform OCR using RapidOCR (ONNX Runtime)."""
    try:
        engine = _get_rapidocr_engine()
        img_bgr = preprocess_pil_image(image)
        detections, _elapse = engine(img_bgr)
        if not detections:
            return None
        lines, mean_conf = _group_rapidocr_boxes(detections)
        joined = "\n".join(lines).strip()
        if not joined:
            return None
        return OCROutput(
            text=joined,
            confidence=mean_conf,
            method="rapidocr",
            lines=tuple(lines),
        )
    except Exception as exc:
        logger.warning("RapidOCR failed: %s", exc)
        return None


def _is_tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def run_tesseract_on_image(image: Image.Image) -> OCROutput | None:
    """Cross-platform fallback OCR using pytesseract + tesseract-ocr binary."""
    if not _is_tesseract_available():
        return None
    try:
        import pytesseract

        img_bgr = preprocess_pil_image(image)
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        data = pytesseract.image_to_data(
            gray,
            output_type=pytesseract.Output.DICT,
            config="--psm 6",
        )
        line_map: dict[tuple[int, int, int], list[str]] = {}
        confs: list[float] = []
        n_boxes = len(data.get("text", []))
        for idx in range(n_boxes):
            word = str(data["text"][idx] or "").strip()
            if not word:
                continue
            key = (
                int(data["block_num"][idx]),
                int(data["par_num"][idx]),
                int(data["line_num"][idx]),
            )
            line_map.setdefault(key, []).append(word)
            try:
                conf = float(data["conf"][idx])
                if conf >= 0:
                    confs.append(conf / 100.0)
            except (TypeError, ValueError):
                pass

        lines = [" ".join(words) for words in line_map.values() if words]
        joined = "\n".join(lines).strip()
        if not joined:
            joined = pytesseract.image_to_string(gray, config="--psm 6").strip()
            lines = [ln.strip() for ln in joined.splitlines() if ln.strip()]
        if not joined:
            return None
        mean_conf = round(sum(confs) / len(confs), 4) if confs else 0.72
        return OCROutput(
            text=joined,
            confidence=mean_conf,
            method="tesseract",
            lines=tuple(lines),
        )
    except Exception as exc:
        logger.warning("Tesseract OCR failed: %s", exc)
        return None


def run_windows_ocr_optional(image_path: Path) -> OCROutput | None:
    """
    Optional local-dev-only Windows OCR fallback.
    Only invoked on Windows when BOTH RapidOCR and Tesseract are unavailable/empty.
    Never used on Linux / Docker / Cloud Run.
    """
    if sys.platform != "win32":
        return None
    try:
        escaped_path = str(image_path.resolve()).replace("'", "''")
        ps_script = (
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
            "[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]|Out-Null; "
            "[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]|Out-Null; "
            "[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]|Out-Null; "
            "$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | "
            "Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
            "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
            "function Await($WinRtTask, $ResultType) { "
            "$asTask = $asTaskGeneric.MakeGenericMethod($ResultType); "
            "$netTask = $asTask.Invoke($null, @($WinRtTask)); "
            "$netTask.Wait(-1) | Out-Null; $netTask.Result }; "
            f"$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{escaped_path}')) "
            "([Windows.Storage.StorageFile]); "
            "$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) "
            "([Windows.Storage.Streams.IRandomAccessStream]); "
            "$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) "
            "([Windows.Graphics.Imaging.BitmapDecoder]); "
            "$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) "
            "([Windows.Graphics.Imaging.SoftwareBitmap]); "
            "$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); "
            "$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult]); "
            "$res.Lines | ForEach-Object { $_.Text }"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        text = proc.stdout.strip()
        if proc.returncode != 0 or not text:
            return None
        lines = tuple(ln.strip() for ln in text.splitlines() if ln.strip())
        return OCROutput(
            text="\n".join(lines),
            confidence=0.70,
            method="windows_ocr",
            lines=lines,
        )
    except Exception as exc:
        logger.debug("Optional Windows OCR fallback skipped/failed: %s", exc)
        return None


def extract_ocr_from_image(image: Image.Image, source_path: Path | None = None) -> OCROutput:
    """Cross-platform local OCR chain: RapidOCR -> Tesseract -> optional Windows fallback."""
    rapid = run_rapidocr_on_image(image)
    if rapid is not None and rapid.text.strip():
        return rapid

    tess = run_tesseract_on_image(image)
    if tess is not None and tess.text.strip():
        return tess

    if source_path is not None and sys.platform == "win32":
        win_ocr = run_windows_ocr_optional(source_path)
        if win_ocr is not None and win_ocr.text.strip():
            return win_ocr

    return OCROutput(text="", confidence=0.0, method="fallback_empty", lines=())


def extract_local_ocr(file_path: str | Path, preview_dir: str | Path | None = None) -> OCROutput:
    """Extract text & preview image from receipt/invoice JPG, PNG, WEBP, or PDF."""
    path = Path(file_path)
    suffix = path.suffix.lower()

    if suffix == ".pdf":
        doc = pymupdf.open(path)
        try:
            preview_path: str | None = None
            page_texts: list[str] = []
            rendered_images: list[Image.Image] = []

            for page_idx in range(doc.page_count):
                page = doc.load_page(page_idx)
                txt = page.get_text("text").strip()
                if txt:
                    page_texts.append(txt)
                if page_idx == 0:
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
                    if preview_dir is not None:
                        pdir = Path(preview_dir)
                        pdir.mkdir(parents=True, exist_ok=True)
                        pfile = pdir / f"{path.stem}_preview.png"
                        pix.save(str(pfile))
                        preview_path = str(pfile)
                    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    rendered_images.append(img)
                elif page_idx < 3 and not txt:
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
                    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    rendered_images.append(img)

            combined_pdf_text = "\n".join(page_texts).strip()
            if len(combined_pdf_text) >= 25:
                lines = tuple(ln.strip() for ln in combined_pdf_text.splitlines() if ln.strip())
                return OCROutput(
                    text=combined_pdf_text,
                    confidence=0.94,
                    method="pdf_text",
                    preview_image_path=preview_path,
                    lines=lines,
                )

            # Scanned PDF fallback through RapidOCR -> Tesseract
            ocr_texts: list[str] = []
            confs: list[float] = []
            method_used = "rapidocr"
            for img in rendered_images:
                res = extract_ocr_from_image(img, source_path=Path(preview_path) if preview_path else None)
                if res.text:
                    ocr_texts.append(res.text)
                    confs.append(res.confidence)
                    method_used = res.method

            joined = "\n".join(ocr_texts).strip()
            lines = tuple(ln.strip() for ln in joined.splitlines() if ln.strip())
            return OCROutput(
                text=joined,
                confidence=round(sum(confs) / len(confs), 4) if confs else 0.0,
                method=method_used if joined else "fallback_empty",
                preview_image_path=preview_path,
                lines=lines,
            )
        finally:
            doc.close()

    with Image.open(path) as img:
        out = extract_ocr_from_image(img, source_path=path)
        return OCROutput(
            text=out.text,
            confidence=out.confidence,
            method=out.method,
            preview_image_path=str(path),
            lines=out.lines,
        )
