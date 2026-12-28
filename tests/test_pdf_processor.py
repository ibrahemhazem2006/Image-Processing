from pathlib import Path

import pymupdf as fitz
import numpy as np
from PIL import Image, ImageDraw

from src.pdf_processor import (
    DEFAULT_DPI, native_text_entries, page_count, redact_pdf,
    render_page, verify_no_text,
)


def test_text_pdf_redaction_removes_searchable_text(tmp_path):
    source = tmp_path / "source_text.pdf"
    output = tmp_path / "safe_text.pdf"
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((40, 80), "Phone 01012345678", fontsize=20)
    doc.save(source)
    doc.close()

    entries = native_text_entries(source, 0, dpi=DEFAULT_DPI)
    target = next(item for item in entries if "01012345678" in item["text"])
    redact_pdf(source, output, {0: [target["box"]]}, dpi=DEFAULT_DPI, pad_px=5)

    assert output.exists()
    assert page_count(output) == 1
    assert verify_no_text(output, ["01012345678"]) == []


def test_scanned_pdf_is_rebuilt_without_text_layer(tmp_path):
    source = tmp_path / "source_scan.pdf"
    output = tmp_path / "safe_scan.pdf"

    image = Image.new("RGB", (800, 500), "white")
    draw = ImageDraw.Draw(image)
    draw.text((100, 180), "01012345678", fill="black")
    image_path = tmp_path / "scan.png"
    image.save(image_path)

    doc = fitz.open()
    page = doc.new_page(width=400, height=250)
    page.insert_image(page.rect, filename=str(image_path))
    doc.save(source)
    doc.close()

    rendered = render_page(source, 0, dpi=DEFAULT_DPI)
    # Text occupies the central area of the page; this test checks the
    # scanned-page rebuild path and that the output remains a valid PDF.
    h, w = rendered.shape[:2]
    box = [int(w * 0.10), int(h * 0.34), int(w * 0.48), int(h * 0.50)]
    redact_pdf(source, output, {0: [box]}, dpi=DEFAULT_DPI, pad_px=2)

    assert output.exists()
    assert page_count(output) == 1
    with fitz.open(output) as result:
        assert result[0].get_text().strip() == ""


def test_rotated_text_pdf_redaction_uses_rendered_coordinates(tmp_path):
    source = tmp_path / "source_rotated.pdf"
    output = tmp_path / "safe_rotated.pdf"
    doc = fitz.open()
    page = doc.new_page(width=420, height=300)
    page.insert_text((45, 90), "Phone 01012345678", fontsize=22)
    page.set_rotation(90)
    doc.save(source)
    doc.close()

    entries = native_text_entries(source, 0, dpi=DEFAULT_DPI)
    target = next(item for item in entries if "01012345678" in item["text"])
    rendered = render_page(source, 0, dpi=DEFAULT_DPI)
    assert rendered.shape[0] > rendered.shape[1]
    redact_pdf(source, output, {0: [target["box"]]}, dpi=DEFAULT_DPI, pad_px=6)
    assert verify_no_text(output, ["01012345678"]) == []
