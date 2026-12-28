"""Fatma — conservative sensitive-data classification.

Team policy preserved:
- Numeric data is sensitive (Western, Arabic-Indic and Persian digits).
- Names and ordinary words remain visible.
- Emails are masked by default; custom keywords remain optional.
- Mixed text/number lines are split, but the estimated sub-box is routed to
  review because OCR character widths are not uniform; automatic mode uses
  the estimated region when its recognition is eligible.
- OCR look-alike letters are NOT converted into digits. This prevents words
  and decorative patterns from being misclassified as numbers.

Public interface preserved:
detect_sensitive(ocr_results, mask_emails=True, custom_keywords=None)
"""
from __future__ import annotations

import re
import math
import unicodedata

_AR_INDIC = "٠١٢٣٤٥٦٧٨٩"
_FA_INDIC = "۰۱۲۳۴۵۶۷۸۹"
_TO_ASCII = {ord(ch): str(i) for i, ch in enumerate(_AR_INDIC)}
_TO_ASCII.update({ord(ch): str(i) for i, ch in enumerate(_FA_INDIC)})

_DIGIT = re.compile(r"\d", re.UNICODE)
_EMAIL = re.compile(r"[\w.+\-]+\s?[@＠]\s?[\w\-]+(?:\s?\.\s?[\w\-]+)+", re.UNICODE)
_ARABIC_LETTER = re.compile(r"[\u0600-\u06FF]")
# A digit run can include common separators. A single isolated digit is handled
# separately and requires a much higher OCR confidence.
_NUMBER_RUN = re.compile(
    r"(?<![A-Za-z\u0600-\u06FF0-9])[+(\[]?\d(?:[\d\s\-./,:()٫٬]*\d)?[)\]]?"
    r"(?![A-Za-z\u0600-\u06FF0-9])"
)


def normalize_digits(text: str) -> str:
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)


def _digits(text: str) -> str:
    return "".join(ch for ch in normalize_digits(text) if ch.isdecimal())


def _classify_number(text: str) -> str:
    digits = _digits(text)
    n = len(digits)
    if n == 11 and digits[:3] in ("010", "011", "012", "015"):
        return "PHONE"
    if n == 12 and digits.startswith(("2010", "2011", "2012", "2015")):
        return "PHONE"
    if n == 14 and digits.startswith(("002010", "002011", "002012", "002015")):
        return "PHONE"
    if n == 14 and digits[0] in "23":
        # A plausible Egyptian national ID date, not merely fourteen digits.
        from datetime import date
        try:
            date((1900 if digits[0] == "2" else 2000) + int(digits[1:3]), int(digits[3:5]), int(digits[5:7]))
            return "NATIONAL_ID"
        except ValueError:
            pass
    if 13 <= n <= 19 and len(set(digits)) > 1 and _luhn_valid(digits):
        return "PAYMENT_CARD"
    if text.strip().startswith("+") and 8 <= n <= 15:
        return "PHONE"
    return "NUMBER"


def _luhn_valid(number: str) -> bool:
    if not number or not number.isascii() or not number.isdecimal():
        return False
    total = 0
    parity = len(number) % 2
    for i, char in enumerate(number):
        digit = int(char)
        if i % 2 == parity:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _is_rtl(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    arabic = sum(1 for ch in letters if _ARABIC_LETTER.match(ch))
    return arabic > len(letters) / 2


def _sub_box(box, text_len: int, start: int, end: int, rtl: bool, pad_chars: float = 0.8):
    """Approximate a substring's pixel box; mixed lines always require review."""
    x1, y1, x2, y2 = [int(v) for v in box]
    width = max(1, x2 - x1)
    char_width = width / max(1, text_len)
    if rtl:
        sx = x2 - end * char_width
        ex = x2 - start * char_width
    else:
        sx = x1 + start * char_width
        ex = x1 + end * char_width
    sx -= pad_chars * char_width
    ex += pad_chars * char_width
    sx = max(x1, math.floor(sx))
    ex = min(x2, math.ceil(ex))
    if ex <= sx:
        ex = min(x2, sx + 1)
    return [sx, y1, ex, y2]


def _numeric_spans(text: str, confidence: float):
    spans = []
    for match in _NUMBER_RUN.finditer(text):
        token = match.group()
        count = len(_digits(token))
        if count >= 2:
            spans.append((match.start(), match.end(), _classify_number(token), "numeric sequence"))
        elif count == 1 and text.strip(" +()[]-./,:٫٬").isdecimal():
            spans.append((match.start(), match.end(), "NUMBER", "single digit"))
    return spans


def _merge_spans(spans):
    if not spans:
        return []
    spans = sorted(spans, key=lambda s: (s[0], s[1]))
    merged = []
    for start, end, kind, reason in spans:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
            if kind != "NUMBER":
                merged[-1][2] = kind
            merged[-1][3] = "overlapping sensitive patterns"
        else:
            merged.append([start, end, kind, reason])
    return [tuple(item) for item in merged]


def detect_sensitive(ocr_results: list[dict], mask_emails: bool = True,
                     custom_keywords: list[str] | None = None, *, automatic: bool = False) -> list[dict]:
    """Classify OCR entries while retaining the team's agreed result fields.

    Additional fields:
      review_required: uncertain reading or approximate geometry.
      auto_eligible: whether the OCR evidence supports default masking.
      reason: short explanation for the review panel.
    """
    keywords = [str(k).strip() for k in (custom_keywords or []) if str(k).strip()]
    results: list[dict] = []

    for item in ocr_results:
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        raw_box = item.get("box")
        if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
            raise ValueError("OCR box must have four coordinates")
        vals = [float(v) for v in raw_box]
        if not all(math.isfinite(v) for v in vals) or vals[2] <= vals[0] or vals[3] <= vals[1]:
            raise ValueError("OCR box must be finite and non-empty")
        box = [math.floor(vals[0]), math.floor(vals[1]), math.ceil(vals[2]), math.ceil(vals[3])]
        confidence = float(item.get("confidence", 0.0))
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("OCR confidence must be between 0 and 1")
        uncertain = bool(item.get("review_required", False) or confidence < .62)
        auto_eligible = bool(item.get("auto_eligible", confidence >= .35 and (len(_digits(text)) != 1 or confidence >= .80)))
        char_boxes = item.get("char_boxes")
        if char_boxes is not None and len(char_boxes) != len(text):
            char_boxes = None
        def span_box(start, end, pad_chars):
            if char_boxes and len(char_boxes) == len(text):
                subset = char_boxes[start:end]
                return [min(b[0] for b in subset), min(b[1] for b in subset),
                        max(b[2] for b in subset), max(b[3] for b in subset)]
            return _sub_box(box, len(text), start, end, _is_rtl(text), pad_chars)

        spans = []

        if mask_emails:
            spans.extend((m.start(), m.end(), "EMAIL", "email address") for m in _EMAIL.finditer(text))
        if automatic:
            # All decimal runs in accepted OCR text, including short numbers
            # and numbers next to letters. No guessing letters as digits.
            for match in re.finditer(r"\d(?:[\d .,/+:\-٫٬]*\d)?", text):
                token = match.group()
                if _digits(token):
                    spans.append((match.start(), match.end(), _classify_number(token), "numeric sequence"))
        else:
            spans.extend(_numeric_spans(text, confidence))

        low = text.casefold()
        for keyword in keywords:
            kw = keyword.casefold()
            for match in re.finditer(re.escape(kw), low):
                spans.append((match.start(), match.end(), "KEYWORD", "custom keyword"))

        spans = _merge_spans(spans)
        if not spans:
            results.append({
                "text": text, "box": box, "confidence": confidence,
                "type": "OTHER", "sensitive": False,
                "review_required": False, "reason": "",
            })
            continue

        # Keep weak numeric evidence instead of silently discarding it.

        # Whitespace is irrelevant, but letters outside numeric spans must
        # never cause an entire mixed line to be classified as numeric.
        whole_entry = not any(not ch.isspace() and not any(a <= i < b for a,b,_,_ in spans)
                              for i,ch in enumerate(text))

        if whole_entry:
            kind = spans[0][2]
            digit_count = len(_digits(text))
            # Short numeric fragments are a frequent OCR artefact on textured
            # surfaces. Keep them visible for human confirmation, not auto-mask.
            review = uncertain or (kind != "EMAIL" and digit_count <= 2 and not automatic)
            if digit_count <= 2 and kind != "EMAIL" and not automatic:
                reason = "رقم قصير؛ يحتاج تأكيدًا يدويًا لتقليل الإنذارات الخاطئة"
            else:
                reason = "ثقة OCR منخفضة نسبيًا" if confidence < 0.62 else spans[0][3]
            results.append({
                "text": text, "box": box, "confidence": confidence,
                "type": kind, "sensitive": True,
                "review_required": review or not auto_eligible,
                "auto_eligible": auto_eligible,
                "geometry_approximate": False,
                "reason": reason,
            })
            continue

        # Keep words/names untouched. Because OCR line character widths vary,
        # the estimated number-only rectangle is flagged for optional review.
        cursor = 0
        for start, end, kind, reason in spans:
            if text[cursor:start].strip():
                results.append({
                    "text": text[cursor:start].strip(),
                    "box": span_box(cursor, start, 0),
                    "confidence": confidence, "type": "OTHER", "sensitive": False,
                    "review_required": False, "reason": "",
                })
            results.append({
                "text": text[start:end].strip(),
                "box": span_box(start, end, 0.65 if automatic else 0.8),
                "confidence": confidence, "type": kind, "sensitive": True,
                "review_required": uncertain or not auto_eligible or not bool(char_boxes),
                "auto_eligible": auto_eligible,
                "geometry_approximate": not bool(char_boxes),
                "reason": "حدود حرفية من PDF" if char_boxes else "حدود تقديرية لرقم داخل نص؛ يمكن مراجعتها اختياريًا",
            })
            cursor = end
        if text[cursor:].strip():
            results.append({
                "text": text[cursor:].strip(),
                "box": span_box(cursor, len(text), 0),
                "confidence": confidence, "type": "OTHER", "sensitive": False,
                "review_required": False, "reason": "",
            })
    return results
