"""Replay a real OCR recording for one bundled synthetic example."""
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

from .pipeline import advance_page, new_page

SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "synthetic_demo.png"
FINGERPRINT = "c690a8e05c89773d094fce30a8db87b09cbe5f3063122ef36dd9e3f28651fe5b"


def demo_page():
    raw = SAMPLE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FINGERPRINT:
        raise ValueError("The sample changed. Restore the bundled image to replay its OCR.")
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    page = advance_page(new_page(image), 1)
    page["ocr"] = json.loads(SAMPLE.with_name("demo_ocr.json").read_text(encoding="utf-8"))
    page["completed"] = 2
    return advance_page(page, 4)
