# What was checked

These observations describe the bundled examples and local checks. They do not estimate accuracy on real documents.

## Live OCR

EasyOCR 1.7.2 ran on CPU with Arabic and English recognition under Python 3.12, PyTorch 2.8 and Torchvision 0.23. The app read the original pixels and the preprocessed image. The saved [recognition data](../sample_data/demo_ocr.json) records both passes after merging. It deliberately retains mistakes such as “Coiro”.

| Observation | Recorded result |
|---|---|
| Input | [900 × 420 synthetic PNG](../sample_data/synthetic_demo.png) |
| Merged OCR entries | 12 overlapping observations |
| Numeric candidates | 2, including one false reading over DEMO |
| Enabled mask | 1 phone region, estimated at [191, 210, 472, 253] |
| Export | [Black rectangle](assets/masked.png) from x=188 to 474 and y=207 to 255 inclusive |
| Outside the padded area | All original pixels unchanged |

The saved demo reuses the OCR entries and runs the detector and mask again. Its export matched the live PNG byte for byte in this run. Different model builds may change the live readings.

## Two-page PDF

Open the [synthetic PDF](../sample_data/two_pages.pdf) and compare it with the [reviewed output](assets/two_pages_masked.pdf). Page 1 has selectable text. Page 2 embeds the synthetic image. Both pages ran through the live pipeline. The output kept two pages, blacked out the phone digits in each render and had no match for the phone value in extracted text. Search the first page for “Demo User” as a positive control.

## Regression suite

- The submitted project contained 197 passing Python checks. Nine more cover replay fidelity, substituted sample rejection, manual edits, empty selections, original-file aliases, changed PDFs, failed verification, successful text export and scanned-page export.
- The 206 Python checks use deterministic inputs. The GitHub workflow also runs the Node.js controller simulation with browser API doubles. This simulation covers the original web controller retained in `hologram/voice.js`. The current phone projector uses `projector.js` and separate Python bridge tests.
- Local inspection included the Tk desktop, sample PNG export and a Chromium projector session at a phone-sized viewport. The physical laptop microphone, mobile speech output, Ollama replies and Windows batch launcher still need a device check. GitHub Actions runs after publishing.

Use the [README](../README.md) to reproduce the checks. Keep the synthetic inputs unchanged. The other two JSON examples illustrate the separate detector API and are independent of this photo.
