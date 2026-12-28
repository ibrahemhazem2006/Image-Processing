"""Commit a new copy only after rendering and PDF text checks succeed."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .pdf_processor import DEFAULT_DPI, redact_pdf, verify_no_text
from .pipeline import active_boxes
from .privacy_masking import encode_clean_png, mask_image


def save_copy(source, destination, pages, *, pdf_snapshot=None):
    source, destination = Path(source), Path(destination)
    if (destination.resolve() == source.resolve()
            or (destination.exists() and destination.samefile(source))):
        raise ValueError("Choose a different file. The original cannot be overwritten.")
    suffix = ".pdf" if pdf_snapshot is not None else ".png"
    if destination.suffix.lower() != suffix:
        raise ValueError(f"Please use a {suffix} filename.")
    if not pages or any(p["completed"] < 4 for p in pages):
        raise ValueError("Finish masking every page first.")
    boxes = {i: active_boxes(page) for i, page in enumerate(pages)}
    if not any(boxes.values()):
        raise ValueError("No masks are enabled. Select or draw a region in Detection first.")
    if pdf_snapshot is not None:
        with source.open("rb") as handle:
            if handle.read(len(pdf_snapshot) + 1) != pdf_snapshot:
                raise ValueError("The source PDF changed. Reopen it and review the regions again.")
    with NamedTemporaryFile(dir=destination.parent, suffix=suffix, delete=False) as handle:
        pending = Path(handle.name)
    try:
        if pdf_snapshot is None:
            redacted = mask_image(pages[0]["img"], boxes[0], style="black", pad=3)
            pending.write_bytes(encode_clean_png(redacted))
        else:
            redact_pdf(pdf_snapshot, pending, boxes, dpi=DEFAULT_DPI, pad_px=3)
            selected = [item["text"] for page in pages for item in page["items"]
                        if item["on"] and item.get("text")]
            if verify_no_text(pending, selected):
                raise ValueError("Selected text still occurs in the PDF. Check all pages for "
                                 "repeated values. The destination was left unchanged.")
        os.replace(pending, destination)
    finally:
        pending.unlink(missing_ok=True)
