"""Ismail — real PDF redaction and safe scanned-page rebuilding.

Boxes passed to redact_pdf are in rendered-page pixels at the selected DPI.
Text PDFs receive PyMuPDF redaction annotations and apply_redactions. Scanned
pages are rebuilt from redacted raster pages, so the old page objects/text
layers are not copied into the output.
"""
from __future__ import annotations

from pathlib import Path
import math
import unicodedata
import re

import numpy as np

DEFAULT_DPI = 200
_TEXT_MIN_CHARS = 20


def _fitz():
    import pymupdf
    return pymupdf


def _check_dpi(dpi):
    if not isinstance(dpi, (int, float)) or not math.isfinite(dpi) or not 1 <= dpi <= 1200:
        raise ValueError("DPI must be between 1 and 1200")


def _open(path):
    doc = (_fitz().open(stream=path, filetype="pdf") if isinstance(path, bytes)
           else _fitz().open(str(path)))
    if doc.needs_pass:
        doc.close()
        raise ValueError("Password-protected PDF is not supported")
    if not doc.is_pdf:
        doc.close()
        raise ValueError("Expected a PDF file")
    return doc


def render_page(input_path: str | Path | bytes, page_index: int, dpi: int = DEFAULT_DPI) -> np.ndarray:
    _check_dpi(dpi)
    fitz = _fitz()
    with _open(input_path) as document:
        page = document[page_index]
        pixmap = page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), alpha=False)
        array = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
            pixmap.height, pixmap.width, pixmap.n
        )
        if pixmap.n == 3:
            return array[:, :, ::-1].copy()
        return array[:, :, :1].repeat(3, axis=2).copy()


def page_count(input_path: str | Path | bytes) -> int:
    with _open(input_path) as document:
        return len(document)


def page_has_text(input_path: str | Path | bytes, page_index: int) -> bool:
    with _open(input_path) as document:
        return bool(document[page_index].get_text().strip())


def native_text_entries(input_path: str | Path | bytes, page_index: int,
                        dpi: int = DEFAULT_DPI) -> list[dict]:
    """Return exact text-layer word entries in rendered-page pixel coordinates."""
    _check_dpi(dpi)
    scale = dpi / 72
    entries = []
    fitz = _fitz()
    with _open(input_path) as document:
        page = document[page_index]
        def pixel_box(coords):
            rect = fitz.Rect(coords) * page.rotation_matrix & page.rect
            return [max(0, math.floor(rect.x0*scale)), max(0, math.floor(rect.y0*scale)),
                    math.ceil(rect.x1*scale), math.ceil(rect.y1*scale)]
        for block in page.get_text("rawdict", flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]:
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    chars = span.get("chars", [])
                    text = "".join(c["c"] for c in chars)
                    if len(text) != len(chars):
                        continue
                    for match in re.finditer(r"\S+", text):
                        boxes = [pixel_box(c["bbox"]) for c in chars[match.start():match.end()]]
                        if any(b[2] <= b[0] or b[3] <= b[1] for b in boxes):
                            continue
                        box = [min(b[0] for b in boxes), min(b[1] for b in boxes),
                               max(b[2] for b in boxes), max(b[3] for b in boxes)]
                        entries.append({"text":match.group(), "box":box, "char_boxes":boxes,
                                        "confidence":1.0, "ocr_source":"pdf_native"})
    return entries


def redact_pdf(input_path: str | Path | bytes, output_path: str | Path, detections_by_page: dict,
               dpi: int = DEFAULT_DPI, pad_px: int = 3) -> None:
    """Write a new PDF with selected areas irreversibly redacted.

    detections_by_page: {zero_based_page_index: [[x1,y1,x2,y2], ...]}.
    Coordinates are pixels of render_page(..., dpi=dpi).
    """
    _check_dpi(dpi)
    if not isinstance(pad_px, int) or pad_px < 0:
        raise ValueError("pad_px must be a nonnegative integer")
    fitz = _fitz()
    scale = 72.0 / float(dpi)

    output_path = Path(output_path)
    if not isinstance(input_path, bytes) and Path(input_path).resolve() == output_path.resolve():
        raise ValueError("Output PDF must be different from the source PDF")

    source = _open(input_path)
    output = fitz.open()
    try:
        if any(not isinstance(i, int) or not 0 <= i < len(source) for i in detections_by_page):
            raise ValueError("invalid PDF page index")
        for page_index in range(len(source)):
            page = source[page_index]
            boxes = detections_by_page.get(page_index, [])
            has_text = bool(page.get_text().strip())

            for box in boxes:
                if len(box) != 4:
                    raise ValueError("PDF box must have four coordinates")
                x1, y1, x2, y2 = [float(v) for v in box]
                if not all(math.isfinite(v) for v in (x1,y1,x2,y2)) or x2 <= x1 or y2 <= y1:
                    raise ValueError("invalid PDF box")
                rendered_rect = fitz.Rect(
                    (x1 - pad_px) * scale,
                    (y1 - pad_px) * scale,
                    (x2 + pad_px) * scale,
                    (y2 + pad_px) * scale,
                ) & page.rect
                # Redaction annotations are specified in unrotated page
                # coordinates, while app boxes are in the displayed render.
                rect = rendered_rect * page.derotation_matrix
                rect = rect & (page.rect * page.derotation_matrix)
                if not rect.is_empty and rect.is_valid:
                    page.add_redact_annot(rect, fill=(0, 0, 0), cross_out=False)

            if boxes:
                page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)

            if has_text:
                output.insert_pdf(source, from_page=page_index, to_page=page_index, links=False, annots=False, widgets=False)
            else:
                # Rebuild scanned/image-only pages from the current redacted pixels.
                pixmap = page.get_pixmap(
                    matrix=fitz.Matrix(dpi / 72, dpi / 72), alpha=False
                )
                new_page = output.new_page(width=page.rect.width, height=page.rect.height)
                new_page.insert_image(new_page.rect, stream=pixmap.tobytes("png"))

        output.set_metadata({})
        try:
            output.scrub(
                metadata=True, xml_metadata=True, attached_files=True,
                embedded_files=True, javascript=True,
            )
        except (AttributeError, TypeError) as exc:
            raise RuntimeError("PDF metadata scrub failed; update PyMuPDF") from exc
        output.save(str(output_path), garbage=4, deflate=True, clean=True)
    finally:
        output.close()
        source.close()


def verify_no_text(pdf_path: str | Path, forbidden: list[str]) -> list[str]:
    """Check whether exact forbidden strings remain in the output text layer."""
    leaked = []
    with _open(pdf_path) as document:
        full_text = "".join(page.get_text() for page in document)
    def normalize(text):
        return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text if not c.isspace())
    compact_text = normalize(full_text)
    for secret in forbidden:
        compact_secret = normalize(str(secret))
        if compact_secret and compact_secret in compact_text:
            leaked.append(str(secret))
    return leaked


def verify_visible_numbers(pdf_path, dpi=DEFAULT_DPI):
    """Optional post-export OCR audit, not proof of absence. Returns page/box hits."""
    from .text_detection import detect_text
    from .sensitive_detector import detect_sensitive
    hits = []
    for index in range(page_count(pdf_path)):
        entries = native_text_entries(pdf_path, index, dpi) + detect_text(render_page(pdf_path, index, dpi))
        hits.extend({**e, "page":index} for e in detect_sensitive(entries, mask_emails=False, automatic=True) if e["sensitive"])
    return hits
