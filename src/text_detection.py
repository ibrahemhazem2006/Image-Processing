"""Hoor — Arabic/English OCR with original-image pixel coordinates.

The public interface remains detect_text(image) -> list[dict].
This module deliberately avoids converting ordinary letters into digits. OCR
look-alikes such as O/0 or ه/5 are not silently guessed: that behaviour caused
false positives on names, patterns and textured backgrounds.

A strict plausibility filter removes very weak/degenerate recognitions. Low
confidence numeric candidates are not silently treated as confirmed secrets;
the sensitive detector can route them to manual review.
"""
from __future__ import annotations

from functools import lru_cache
import math
from .image_preprocessing import _validate

import cv2
import numpy as np

MAX_SIDE = 1400

_AR = "٠١٢٣٤٥٦٧٨٩"
_FA = "۰۱۲۳۴۵۶۷۸۹"
_TO_ASCII = {ord(c): str(i) for i, c in enumerate(_AR)}
_TO_ASCII.update({ord(c): str(i) for i, c in enumerate(_FA)})
_DIGITS_ALLOW = "0123456789" + _AR + _FA + "+-./:٫٬"


@lru_cache(maxsize=1)
def get_reader():
    """Load EasyOCR only when the first scan is requested."""
    import easyocr
    try:
        import torch
        use_gpu = bool(torch.cuda.is_available())
    except Exception:
        use_gpu = False
    return easyocr.Reader(["ar", "en"], gpu=use_gpu, verbose=False)


def _box(poly, w: int, h: int, scale: float) -> list[int]:
    sx, sy = scale if isinstance(scale, tuple) else (scale, scale)
    xs = [float(p[0]) for p in poly]
    ys = [float(p[1]) for p in poly]
    x1 = max(0, int(min(xs) / sx))
    y1 = max(0, int(min(ys) / sy))
    x2 = min(w, int(np.ceil(max(xs) / sx)))
    y2 = min(h, int(np.ceil(max(ys) / sy)))
    return [x1, y1, x2, y2]


def _digit_count(text: str) -> int:
    return sum(ch.isdecimal() for ch in text.translate(_TO_ASCII))


def _looks_numeric(text: str, confidence: float) -> bool:
    compact = "".join(ch for ch in text if not ch.isspace())
    digits = _digit_count(compact)
    if digits >= 2:
        return digits / max(1, len(compact)) >= 0.65 and confidence >= 0.45
    return digits == 1 and compact.isdigit() and confidence >= 0.92


def _plausible_recognition(text: str, confidence: float, box: list[int]) -> bool:
    """Keep weak numeric evidence for review, not arbitrary OCR noise."""
    compact = "".join(text.split())
    if not compact or not math.isfinite(confidence) or not 0 <= confidence <= 1:
        return False
    x1, y1, x2, y2 = box
    if x2-x1 < 5 or y2-y1 < 6:
        return False
    digits = _digit_count(compact)
    letters = sum(ch.isalpha() for ch in compact)
    if digits:
        # Single glyphs are particularly easy to hallucinate on textured surfaces.
        return confidence >= (0.12 if digits >= 2 else 0.20)
    return letters >= 2 and confidence >= 0.48


def _overlap_ratio(a: list[int], b: list[int]) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    if not inter:
        return 0.0
    area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / min(area_a, area_b)


def _iou(a, b):
    inter = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    union = (a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1])-inter
    return inter / max(1, union)


def _numeric_only(text):
    compact = "".join(text.translate(_TO_ASCII).split())
    return bool(_digit_count(compact)) and not any(c.isalpha() for c in compact)


def _deduplicate(entries: list[dict]) -> list[dict]:
    """Suppress equivalent regions, not a number nested in a longer line."""
    kept = []
    for item in sorted(entries, key=lambda d: (d.get("auto_eligible", True), d["confidence"]), reverse=True):
        duplicate = any(
            _iou(item["box"], old["box"]) >= 0.78 and
            (item["text"].translate(_TO_ASCII).casefold() == old["text"].translate(_TO_ASCII).casefold()
             or (_numeric_only(item["text"]) and _numeric_only(old["text"])))
            for old in kept)
        if not duplicate:
            kept.append(item)
    return sorted(kept, key=lambda d: (d["box"][1], d["box"][0]))


def _recognize(reader, rgb, horizontal, free, w, h, scale, allowlist=None) -> list[dict]:
    kwargs = {"allowlist": allowlist} if allowlist else {}
    results = []
    for polygon, text, confidence in reader.recognize(rgb, horizontal, free, **kwargs):
        text = str(text).strip()
        confidence = float(confidence)
        if not text:
            continue
        box = _box(polygon, w, h, scale)
        if _plausible_recognition(text, confidence, box):
            count = _digit_count(text)
            results.append({"text": text, "box": box, "confidence": confidence,
                            "normalized_text": text.translate(_TO_ASCII),
                            "review_required": bool(count and (confidence < .62 or (count == 1 and confidence < .92))),
                            "auto_eligible": bool(not count or (confidence >= .35 and (count >= 2 or confidence >= .80))),
                            "ocr_source": "numeric" if allowlist else "text"})
    return _deduplicate(results)


def _combine(text_results: list[dict], numeric_results: list[dict]) -> list[dict]:
    """Recover supported numbers; never blindly convert a recognized name.

    Unmatched digit-only guesses are review candidates, not automatic masks.
    A strong unrestricted word is a veto for the same region.
    """
    output = [dict(x) for x in text_results]
    for n in numeric_results:
        count = _digit_count(n["text"])
        if not _numeric_only(n["text"]) or count == 0:
            continue
        overlaps = [t for t in text_results if _overlap_ratio(t["box"], n["box"]) >= .65]
        same = [t for t in overlaps if _iou(t["box"], n["box"]) >= .65]
        if any(any(c.isalpha() for c in t["text"]) and t["confidence"] >= .55 for t in same):
            continue
        if any(_numeric_only(t["text"]) and _iou(t["box"],n["box"]) >= .78 for t in overlaps):
            # Existing normal-pass number already covers these pixels.
            continue
        if any(_digit_count(t["text"]) for t in same):
            continue
        if count >= 4 and n["confidence"] >= .50:
            output.append({**n, "review_required": True, "auto_eligible": False,
                           "ocr_source": "numeric_unconfirmed",
                           "normalized_text": n["text"].translate(_TO_ASCII)})
    return _deduplicate(output)


def _detect_upright(image: np.ndarray) -> list[dict]:
    """Return OCR entries with boxes in the original image's pixel coordinates."""
    if not isinstance(image, np.ndarray) or image.ndim not in (2, 3):
        raise TypeError("image must be a numpy array")
    h, w = image.shape[:2]
    if h < 8 or w < 8:
        return []
    image = _validate(image)

    scale = min(1.0, MAX_SIDE / max(h, w))
    working = cv2.resize(image, (max(1, round(w*scale)), max(1, round(h*scale))), interpolation=cv2.INTER_AREA) if scale < 1 else image
    scale = (working.shape[1] / w, working.shape[0] / h)
    rgb = working  # EasyOCR accepts OpenCV BGR arrays.
    reader = get_reader()

    magnification = 1.5 if max(working.shape[:2]) < 1000 else 1.0
    horizontal, free = reader.detect(
        rgb,
        canvas_size=int(max(working.shape[:2]) * magnification) + 1,
        mag_ratio=magnification,
    )
    horizontal, free = horizontal[0], free[0]
    if not horizontal and not free:
        return []

    text_results = _recognize(reader, rgb, horizontal, free, w, h, scale)
    number_results = _recognize(
        reader, rgb, horizontal, free, w, h, scale, allowlist=_DIGITS_ALLOW
    )
    return _combine(text_results, number_results)


def detect_text(image: np.ndarray) -> list[dict]:
    """Run standard OCR and retry rotated images when no reliable text exists."""
    results = _detect_upright(image)
    if min(image.shape[:2]) < 8 or any(e["confidence"] >= .55 and e.get("auto_eligible", True) for e in results):
        return results
    h, w = image.shape[:2]
    for k in (1, 2, 3):
        rotated = np.ascontiguousarray(np.rot90(image, k))
        trial = _detect_upright(rotated)
        if not any(e["confidence"] >= .55 and e.get("auto_eligible", True) for e in trial):
            continue
        for e in trial:
            a,b,c,d = e["box"]
            e["box"] = {1:[w-d,a,w-b,c], 2:[w-c,h-d,w-a,h-b], 3:[b,h-c,d,h-a]}[k]
        return _deduplicate(results + trial)
    return results
