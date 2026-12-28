from src.text_detection import _plausible_recognition, _deduplicate


def test_ocr_filter_retains_single_glyph_for_review():
    assert _plausible_recognition("3", 0.72, [0, 0, 12, 16])
    assert _plausible_recognition("3", 0.97, [0, 0, 12, 16])


def test_ocr_filter_keeps_arabic_and_english_words():
    assert _plausible_recognition("محمد", 0.80, [0, 0, 60, 20])
    assert _plausible_recognition("Ahmed", 0.80, [0, 0, 60, 20])


def test_ocr_filter_rejects_punctuation_and_degenerate_boxes():
    assert not _plausible_recognition("---", 0.99, [0, 0, 20, 20])
    assert not _plausible_recognition("word", 0.99, [0, 0, 3, 3])


def test_duplicate_boxes_keep_highest_confidence():
    items = [
        {"text": "Cairo", "box": [0, 0, 80, 20], "confidence": 0.60},
        {"text": "Cairo", "box": [1, 1, 79, 19], "confidence": 0.95},
    ]
    result = _deduplicate(items)
    assert len(result) == 1
    assert result[0]["confidence"] == 0.95
