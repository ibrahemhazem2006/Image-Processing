"""Ismail — irreversible image redaction.

The public function signature is unchanged. The default is a solid black mask.
Blur and pixelation are demonstration effects only and must not be used as
secure redaction.
"""
from __future__ import annotations

import math
import cv2
import numpy as np


def _clamp(box, width: int, height: int, pad: int):
    try:
        if len(box) != 4:
            raise ValueError("box must contain four coordinates")
        vals = [float(v) for v in box]
        if not all(math.isfinite(v) for v in vals):
            raise ValueError("box coordinates must be finite")
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid masking box") from exc
    x1, y1, x2, y2 = vals
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    if x1 == x2 or y1 == y2:
        raise ValueError("box must have nonzero area")
    x1, y1, x2, y2 = math.floor(x1)-pad, math.floor(y1)-pad, math.ceil(x2)+pad, math.ceil(y2)+pad
    return max(0, x1), max(0, y1), min(width, x2), min(height, y2)


def mask_image(image: np.ndarray, boxes: list[list[int]], style: str = "black",
               pad: int = 4, *, margin: int | None = None) -> np.ndarray:
    """Return a redacted COPY. Never modifies the supplied original image."""
    if not isinstance(image, np.ndarray) or image.ndim not in (2, 3):
        raise TypeError("image must be a numpy array")
    if style not in ("black", "blur", "pixelate"):
        raise ValueError("style must be 'black', 'blur' or 'pixelate'")
    if margin is not None:
        if pad != 4 and pad != margin:
            raise ValueError("pad and margin conflict")
        pad = margin
    if not isinstance(pad, (int, np.integer)) or pad < 0:
        raise ValueError("pad must be a nonnegative integer")
    if image.ndim == 3 and image.shape[2] not in (1, 3, 4):
        raise ValueError("unsupported channels")
    if not image.size:
        raise ValueError("empty image")

    output = image.copy()
    height, width = output.shape[:2]
    for box in boxes:
        x1, y1, x2, y2 = _clamp(box, width, height, pad)
        if x2 <= x1 or y2 <= y1:
            continue
        if style == "black":
            output[y1:y2, x1:x2] = 0
            if output.ndim == 3 and output.shape[2] == 4:
                alpha = np.iinfo(output.dtype).max if np.issubdtype(output.dtype, np.integer) else (1.0 if np.nanmax(image) <= 1 else 255.0)
                output[y1:y2, x1:x2, 3] = alpha
        elif style == "blur":
            roi = output[y1:y2, x1:x2]
            kernel = max(3, (min(x2 - x1, y2 - y1) // 3) | 1)
            output[y1:y2, x1:x2] = cv2.GaussianBlur(roi, (kernel, kernel), 0)
        else:
            roi = output[y1:y2, x1:x2]
            small = cv2.resize(
                roi, (max(1, (x2 - x1) // 8), max(1, (y2 - y1) // 8)),
                interpolation=cv2.INTER_LINEAR,
            )
            output[y1:y2, x1:x2] = cv2.resize(
                small, (x2 - x1, y2 - y1), interpolation=cv2.INTER_NEAREST
            )
    return output


def encode_clean_png(image: np.ndarray) -> bytes:
    """Encode raw pixels as PNG; source EXIF/GPS metadata is not copied."""
    ok, buffer = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError("PNG encoding failed")
    return buffer.tobytes()
