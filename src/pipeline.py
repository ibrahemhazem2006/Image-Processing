"""Ibrahim — staged orchestration using the four existing team modules.
Each page caches its completed stages; coordinates always refer to the original.
"""
from __future__ import annotations
import cv2
import numpy as np
from .image_preprocessing import preprocess_image
from .sensitive_detector import detect_sensitive, normalize_digits
from .text_detection import MAX_SIDE, detect_text, _deduplicate, _iou, _digit_count, _overlap_ratio
from .privacy_masking import mask_image


def prepare(image):
    """Aya: enhance without changing the original dimensions."""
    h, w = image.shape[:2]
    scale = min(1., MAX_SIDE / max(h, w))
    working = cv2.resize(image, (max(1, round(w*scale)), max(1, round(h*scale))),
                         interpolation=cv2.INTER_AREA) if scale < 1 else image
    enhanced = preprocess_image(working)
    return enhanced, (w / enhanced.shape[1], h / enhanced.shape[0])


def read_prepared(enhanced, original, scale, native_entries=None):
    """Hoor: OCR on original and enhanced pixels, plus native PDF text."""
    h, w = original.shape[:2]
    sx, sy = scale
    def mapped(entry):
        x1,y1,x2,y2 = entry['box']
        box = [max(0,int(np.floor(x1*sx))),max(0,int(np.floor(y1*sy))),min(w,int(np.ceil(x2*sx))),min(h,int(np.ceil(y2*sy)))]
        return {**entry,'box':box} if box[2]>box[0] and box[3]>box[1] else None
    # Native text is not a substitute for OCR: hybrid PDFs contain raster text.
    native = [dict(x) for x in (native_entries or [])]
    original_entries = [{**e, "image_pass":"original"} for e in detect_text(original)]
    improved = [mapped({**e, "image_pass":"enhanced"}) for e in detect_text(enhanced)]
    candidates = original_entries + [e for e in improved if e is not None]
    # If ordinary text is reliably recognized in one pass, a competing weak
    # numeric reading of the exact same region is not a safe auto-mask.
    for e in candidates:
        if not _digit_count(e['text']):
            continue
        if any(not _digit_count(n['text']) and n['confidence'] >= .70
               and _iou(e['box'],n['box']) >= .80 for n in candidates):
            e['review_required'] = True
            e['auto_eligible'] = False
        # Two unrestricted readings agreeing on the same numeric characters
        # can promote a weak candidate. Two forced guesses cannot.
        elif e.get('ocr_source') == 'text' and any(
            n.get('ocr_source') == 'text' and n.get('image_pass') != e.get('image_pass')
            and _digit_count(n['text']) and normalize_digits(n['text']) == normalize_digits(e['text'])
            and min(e['confidence'],n['confidence']) >= .20 and _iou(e['box'],n['box']) >= .75
            for n in candidates):
            e['auto_eligible'] = True
    # Native text is authoritative for overlapping equivalent words, not images.
    # Protect the exact character geometry of the native layer.
    candidates = [e for e in candidates if not any(_iou(e['box'],n['box']) >= .65 for n in native)]
    return sorted(native + _deduplicate(candidates), key=lambda e:(e['box'][1],e['box'][0]))


def analyse(img, mask_emails=True, keywords=None, native_entries=None):
    """Legacy public interface, retained for other team code."""
    enhanced, scale = prepare(img)
    entries = read_prepared(enhanced, img, scale, native_entries)
    return detect_sensitive(entries, mask_emails=mask_emails, custom_keywords=keywords or [], automatic=True)


def _prefer_localized_numbers(detections):
    """Avoid masking an estimated substring if a matching standalone box exists."""
    def digits(item):
        return "".join(c for c in normalize_digits(item["text"]) if c.isdecimal())
    exact = [d for d in detections if d["sensitive"] and not d.get("geometry_approximate", False)
             and d.get("auto_eligible", True) and digits(d)]
    return [d for d in detections if not (d["sensitive"] and d.get("geometry_approximate", False)
            and digits(d) and any(digits(d) == digits(n) and
                _overlap_ratio(d["box"], n["box"]) >= .65 for n in exact))]


def new_page(image, native_entries=None):
    return {'img': image, 'native': native_entries, 'completed': 0,
            'ocr': [], 'detections': [], 'items': []}


def active_boxes(page):
    return [item['box'] for item in page['items'] if item['on']]


def advance_page(page, target, notify=lambda stage: None):
    """Execute only missing prerequisites up to target (0–4). No approval gate.
    Approximate mixed-text boxes remain flagged for optional inspection, but
    accepted numeric detections are enabled automatically.
    """
    if target not in range(5):
        raise ValueError('target must be 0–4')
    page = dict(page)
    for stage in range(page['completed']+1, target+1):
        notify(stage)
        if stage == 1:
            page['enhanced'], page['scale'] = prepare(page['img'])
        elif stage == 2:
            page['ocr'] = read_prepared(page['enhanced'], page['img'], page['scale'], page['native'])
        elif stage == 3:
            page['detections'] = _prefer_localized_numbers(detect_sensitive(page['ocr'], mask_emails=False, automatic=True))
            manual = [d for d in page['items'] if d.get('source') == 'MANUAL']
            page['items'] = [{**d, 'on': d.get('auto_eligible', True), 'source': 'AUTO'} for d in page['detections'] if d['sensitive']] + manual
        elif stage == 4:
            page['masked'] = mask_image(page['img'], active_boxes(page), style='black', pad=3)
        page['completed'] = stage
    return page
