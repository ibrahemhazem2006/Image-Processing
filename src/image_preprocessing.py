"""Aya — image preprocessing.

Contract preserved:
- Input/output are NumPy BGR images.
- Output dimensions are identical to the input dimensions.
- The original image is never modified.
"""
from __future__ import annotations

import cv2
import numpy as np


def _validate(image: np.ndarray) -> np.ndarray:
    if not isinstance(image, np.ndarray):
        raise TypeError("image must be a numpy.ndarray (BGR)")
    if image.ndim not in (2, 3) or (image.ndim == 3 and image.shape[2] not in (1, 3, 4)):
        raise ValueError("image must have 1, 3 or 4 channels")
    if min(image.shape[:2]) < 8:
        raise ValueError("image is too small")
    # Convert depth before cvtColor (which cannot handle float64).
    if image.dtype == np.uint16:
        image = np.rint(image.astype(np.float32) / 257).astype(np.uint8)
    elif np.issubdtype(image.dtype, np.floating):
        if not np.isfinite(image).all():
            raise ValueError("image contains NaN or infinity")
        factor = 255 if image.min() >= 0 and image.max() <= 1 else 1
        image = np.rint(np.clip(image * factor, 0, 255)).astype(np.uint8)
    elif image.dtype != np.uint8:
        if not np.issubdtype(image.dtype, np.integer):
            raise TypeError("unsupported image dtype")
        image = np.clip(image, 0, 255).astype(np.uint8)
    if image.ndim == 2 or image.shape[2] == 1:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    elif image.shape[2] == 4:
        image = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    return np.ascontiguousarray(image).copy()


def _flatten_background(gray: np.ndarray) -> np.ndarray:
    """Reduce uneven illumination without changing image dimensions."""
    min_side = min(gray.shape)
    kernel = max(15, (min_side // 8) | 1)
    # OpenCV medianBlur has a practical kernel limit for some builds.
    kernel = min(kernel, 101)
    if kernel % 2 == 0:
        kernel += 1
    background = cv2.medianBlur(cv2.dilate(gray, np.ones((7, 7), np.uint8)), kernel)
    return cv2.divide(gray, np.maximum(background, 1), scale=255)


def preprocess_image(image: np.ndarray, mode: str = "auto") -> np.ndarray:
    """Return enhanced BGR image with exactly the same width and height.

    mode="auto": denoise, illumination correction, CLAHE and mild sharpening.
    mode="binary": same processing followed by adaptive thresholding.
    """
    if mode not in ("auto", "binary"):
        raise ValueError("mode must be 'auto' or 'binary'")
    img = _validate(image)
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.fastNlMeansDenoising(gray, None, h=7, templateWindowSize=5, searchWindowSize=15)
    gray = _flatten_background(gray)
    gray = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(gray)
    blur = cv2.GaussianBlur(gray, (0, 0), 1.2)
    gray = cv2.addWeighted(gray, 1.35, blur, -0.35, 0)

    if mode == "binary":
        block = max(15, (min(h, w) // 20) | 1)
        block = min(block, 101)
        if block % 2 == 0:
            block += 1
        gray = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, 12
        )
    elif mode != "auto":
        raise ValueError("mode must be 'auto' or 'binary'")

    result = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    if result.shape[:2] != (h, w):
        raise RuntimeError("preprocessing changed the image dimensions")
    return result
