"""Run real Arabic/English EasyOCR on the bundled synthetic image only."""
from pathlib import Path
import numpy as np

from app import read_image
from src.demo import SAMPLE
from src.pipeline import advance_page, new_page, active_boxes
from src.privacy_masking import encode_clean_png


def main():
    page = advance_page(new_page(read_image(str(SAMPLE))), 4)
    dest = Path(__file__).parent / "outputs" / "live_demo.png"
    dest.parent.mkdir(exist_ok=True)
    dest.write_bytes(encode_clean_png(page["masked"]))
    print(f'OCR entries: {len(page["ocr"])}. Enabled masks: {len(active_boxes(page))}.')
    print(f"Inspect {dest}")
    if page["masked"][217:248, 194:467].any():
        raise SystemExit("Some pixels in the reference phone area remain visible.")
    for start, stop in [(120, 180), (290, 350)]:
        if not np.array_equal(page["masked"][start:stop], page["img"][start:stop]):
            raise SystemExit("The name or city row changed.")
    print("PASS: phone area black, name and city rows unchanged.")


if __name__ == "__main__":
    main()
