# Team Ownership — interfaces preserved

## Aya
- `src/image_preprocessing.py`
- Input/output: BGR NumPy image, same dimensions.
- Improve readability without modifying the original.

## Hoor
- `src/text_detection.py`
- Arabic + English OCR.
- Return `[x1, y1, x2, y2]` boxes in original-image pixels and confidence.
- The revised OCR filter reduces low-confidence texture/background detections.
- Do not silently turn letters into digits.

## Fatma
- `src/sensitive_detector.py`
- Detect numeric sequences, email addresses (optional), and custom keywords.
- Preserve names and ordinary words.
- Mixed text/number lines are split; approximate number boxes are marked `review_required=True`. In Desktop automatic mode accepted numbers are enabled without a per-box approval gate; weak or conflicting candidates may remain disabled for optional review.
- Added metadata fields do not remove or rename the agreed output fields.

## Ismail
- `src/privacy_masking.py`
- `src/pdf_processor.py`
- Solid black masking is the secure default.
- Text PDFs receive true redaction; scanned pages are rebuilt from redacted raster output.

## Ibrahim
- `app.py`
- `src/pipeline.py`
- Desktop UI, file handling, cached individual stages, Run All, optional correction and export.
- No OCR/detection algorithm is reimplemented in the UI.

## Shared contract
- Image arrays: BGR.
- Boxes: `[x1, y1, x2, y2]` in original pixel coordinates.
- OCR fields: `text`, `box`, `confidence`.
- Detection fields: OCR fields + `type`, `sensitive`.
- Additional review fields: `review_required`, `reason`.
