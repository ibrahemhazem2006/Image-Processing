import numpy as np
import cv2
import pytest

from src.sensitive_detector import detect_sensitive
from src.privacy_masking import mask_image, encode_clean_png
from src.image_preprocessing import preprocess_image


def ocr(text, confidence=0.96, box=None):
    return [{
        "text": text,
        "box": box or [0, 0, max(30, len(text) * 12), 24],
        "confidence": confidence,
    }]


def test_names_and_words_are_not_sensitive():
    entries = ocr("Ahmed Hassan") + ocr("محمد علي") + ocr("Cairo") + ocr("هند")
    results = detect_sensitive(entries)
    assert results
    assert not any(item["sensitive"] for item in results)


def test_western_arabic_and_persian_digit_runs_are_sensitive():
    values = ["01012345678", "٠١٠١٢٣٤٥٦٧٨", "۰۱۰۱۲۳۴۵۶۷۸", "4111 1111 1111 1111"]
    for value in values:
        result = detect_sensitive(ocr(value))[0]
        assert result["sensitive"] is True
        assert result["review_required"] is False


def test_mixed_name_and_number_preserves_name_and_requires_review():
    result = detect_sensitive(ocr("Ahmed 01012345678"))
    assert any(item["text"] == "Ahmed" and not item["sensitive"] for item in result)
    number_items = [item for item in result if item["sensitive"]]
    assert len(number_items) == 1
    assert number_items[0]["review_required"] is True


def test_single_digit_is_retained_for_review():
    assert detect_sensitive(ocr("3", 0.80))[0]["review_required"]
    result = detect_sensitive(ocr("3", 0.98))
    assert len(result) == 1 and result[0]["sensitive"]


def test_alphanumeric_names_are_not_split_as_numbers():
    assert not any(item["sensitive"] for item in detect_sensitive(ocr("Ahmed2")))
    assert not any(item["sensitive"] for item in detect_sensitive(ocr("A1")))


def test_lookalike_letters_are_not_guessed_as_digits():
    assert not any(item["sensitive"] for item in detect_sensitive(ocr("SOSA")))
    assert not any(item["sensitive"] for item in detect_sensitive(ocr("OASIS")))
    assert not any(item["sensitive"] for item in detect_sensitive(ocr("هند")))


def test_email_is_sensitive_when_enabled():
    result = detect_sensitive(ocr("demo@example.com"))
    assert result and result[0]["type"] == "EMAIL" and result[0]["sensitive"]
    assert not any(item["sensitive"] for item in detect_sensitive(ocr("demo@example.com"), mask_emails=False))


def test_low_confidence_number_is_review_only():
    result = detect_sensitive(ocr("01012345678", 0.50))
    assert len(result) == 1
    assert result[0]["sensitive"] is True
    assert result[0]["review_required"] is True


def test_mask_is_copy_and_clamps_boxes():
    image = np.full((50, 80, 3), 255, dtype=np.uint8)
    result = mask_image(image, [[-10, -10, 20, 20], [70, 40, 200, 200]])
    assert np.all(image == 255)
    assert np.all(result[5:15, 5:15] == 0)
    assert result.shape == image.shape


def test_png_encoding_returns_png_bytes():
    image = np.full((10, 10, 3), 255, dtype=np.uint8)
    encoded = encode_clean_png(image)
    assert encoded.startswith(b"\x89PNG\r\n\x1a\n")


def test_preprocessing_preserves_dimensions_and_input():
    image = np.random.randint(0, 255, (120, 200, 3), dtype=np.uint8)
    original = image.copy()
    result = preprocess_image(image)
    assert result.shape == image.shape
    assert np.array_equal(image, original)


def test_preprocessing_binary_mode():
    image = np.random.randint(0, 255, (80, 100, 3), dtype=np.uint8)
    result = preprocess_image(image, mode="binary")
    assert result.shape == image.shape


def test_short_number_is_review_not_auto_mask():
    result = detect_sensitive(ocr("35", 0.99))
    assert len(result) == 1
    assert result[0]["sensitive"] is True
    assert result[0]["review_required"] is True
