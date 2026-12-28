"""Regression checks for the bundled OCR replay and desktop save boundary."""

import cv2
import numpy as np
import pymupdf
import pytest

from src import demo, export
from src.pipeline import active_boxes


def text_page(tmp_path, *, repeat=False):
    path = tmp_path / "original.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=250, height=160)
        page.insert_text((25, 40), "Demo User")
        page.insert_text((25, 75), "01234567890")
        if repeat:
            page.insert_text((25, 125), "01234567890")
        doc.save(path)
    from src.pdf_processor import native_text_entries
    item = next(e for e in native_text_entries(path, 0) if e["text"].isdecimal())
    return path, [{"items": [dict(item, on=True)], "completed": 4}]


def test_replay_matches_reference_pixels(tmp_path):
    page = demo.demo_page()
    target = tmp_path / "reviewed.png"
    export.save_copy(demo.SAMPLE, target, [page])
    actual = cv2.imread(str(target))
    reference = demo.SAMPLE.parents[1] / "docs" / "assets" / "masked.png"
    assert np.array_equal(actual, cv2.imread(str(reference)))
    assert active_boxes(page) == [[191, 210, 472, 253]]
    assert not actual[207:256, 188:475].any()
    keep = np.ones(actual.shape[:2], dtype=bool)
    keep[207:256, 188:475] = False
    assert np.array_equal(actual[keep], page["img"][keep])
    assert any(i["review_required"] and not i["on"] for i in page["items"])


def test_replay_rejects_substituted_image(tmp_path, monkeypatch):
    sample = tmp_path / "different.png"
    sample.write_bytes(b"different")
    monkeypatch.setattr(demo, "SAMPLE", sample)
    with pytest.raises(ValueError, match="sample changed"):
        demo.demo_page()


def test_recompute_manual_selection(tmp_path):
    page = demo.demo_page()
    page["items"] = [{"box": [45, 125, 410, 166], "on": True}]
    dest = tmp_path / "out.png"
    export.save_copy(demo.SAMPLE, dest, [page])
    image = cv2.imread(str(dest))
    assert not image[125:166, 45:410].any()
    assert np.array_equal(image[207:256], page["img"][207:256])


def test_no_enabled_boxes(tmp_path):
    page = demo.demo_page()
    page["items"].clear()
    with pytest.raises(ValueError, match="No masks"):
        export.save_copy(demo.SAMPLE, tmp_path / "out.png", [page])
    assert not list(tmp_path.iterdir())


def test_protect_original_and_alias(tmp_path):
    original = tmp_path / "in.png"
    alias = tmp_path / "alias.png"
    original.write_bytes(demo.SAMPLE.read_bytes())
    alias.hardlink_to(original)
    for name in (original, alias):
        with pytest.raises(ValueError, match="original"):
            export.save_copy(original, name, [demo.demo_page()])
    assert original.read_bytes() == demo.SAMPLE.read_bytes()


def test_changed_pdf_requires_new_review(tmp_path):
    source, pages = text_page(tmp_path)
    snapshot = source.read_bytes()
    source.write_bytes(snapshot + b"\n")
    with pytest.raises(ValueError, match="changed"):
        export.save_copy(source, tmp_path / "out.pdf", pages, pdf_snapshot=snapshot)
    assert not (tmp_path / "out.pdf").exists()


def test_failed_pdf_check_preserves_previous_copy(tmp_path):
    source, pages = text_page(tmp_path, repeat=True)
    out = tmp_path / "out.pdf"
    out.write_bytes(b"previous")
    with pytest.raises(ValueError, match="still occurs"):
        export.save_copy(source, out, pages, pdf_snapshot=source.read_bytes())
    assert out.read_bytes() == b"previous"
    assert set(tmp_path.iterdir()) == {source, out}


def test_verified_text_pdf(tmp_path):
    source, pages = text_page(tmp_path)
    out = tmp_path / "out.pdf"
    snapshot = source.read_bytes()
    export.save_copy(source, out, pages, pdf_snapshot=snapshot)
    with pymupdf.open(out) as doc:
        text = doc[0].get_text()
    assert "Demo User" in text and "01234567890" not in text
    assert source.read_bytes() == snapshot


def test_snapshot_scanned_pdf(tmp_path):
    source = tmp_path / "scan.pdf"
    out = tmp_path / "copy.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=324, height=151.2)
        page.insert_image(page.rect, stream=demo.SAMPLE.read_bytes())
        doc.save(source)
    export.save_copy(source, out, [demo.demo_page()], pdf_snapshot=source.read_bytes())
    from src.pdf_processor import render_page
    pixels = render_page(out, 0)
    assert not pixels[215:250, 195:466].any()
    assert pixels[110:180, 20:440].std() > 10
