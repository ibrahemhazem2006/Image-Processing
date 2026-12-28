# SafeShare AI

**Find and cover numbers in images and PDFs.** SafeShare combines Arabic and English OCR with a desktop review tool. A reviewer can correct a proposed mask, draw one by hand and save a separate copy.

[Quick start بالعربي](docs/START_AR.md) · [Illustrated guide](docs/SafeShare-Guide.pdf) · [Team report](docs/Team-Report.pdf) · [Slides](docs/Presentation.pdf) · [Test notes](docs/VALIDATION.md)

| Synthetic input | Exported PNG |
|:---:|:---:|
| ![Synthetic record showing Demo User, a phone number and Cairo](sample_data/synthetic_demo.png) | ![The phone digits are covered and the other two rows are unchanged](docs/assets/masked.png) |

Try the two-page PDF as well. Compare the [text and scanned inputs](sample_data/two_pages.pdf) with the [redacted output](docs/assets/two_pages_masked.pdf).

The phone number shares a line with its label. SafeShare estimates the position of the digits so the label stays readable. The same scan also produced a weak numeric reading over the word **DEMO**. The app left that candidate disabled for review.

> **Review every page before sharing.** The desktop policy targets numbers. Names, emails, faces, signatures, QR codes and other identifying details can remain visible. Draw manual masks over anything else you need to hide.

## Try it on Windows

Use Python 3.11 or 3.12 (64-bit, with Tk). Open the folder containing this README in VS Code. Run **one** command in PowerShell.

| Command | What opens |
|---|---|
| `.\run.bat demo` | The bundled sample with recorded OCR. No OCR or speech weights required. |
| `.\run.bat` | The desktop scanner with live EasyOCR. |
| `.\run.bat voice` | The scanner plus laptop microphone controls and a phone projector. |

The launcher creates `.venv` and installs the selected dependencies on first use. Allow internet access for installation and initial model downloads. Later demo runs work offline. The default scanner starts without a phone service.

1. Choose **File → Open File**, then select an image or PDF. For the guided example, use **Sample demo**.
2. Choose **Run All** or inspect the individual stages. Use **Detection** to check each row and draw missing boxes. Select **Approve & Mask** or **Exclude** to change a selection.
3. Choose **Masking** to preview the result. Use **File → Previous / Next** for multipage PDFs.
4. Choose **File → Save Output**. Open the new file and inspect the result at full size.

![Desktop review showing one enabled phone mask and a second candidate awaiting review](docs/assets/review.png)

**Why two review items and one mask?** Both an enabled estimate and a disabled candidate need attention. Only enabled regions appear in the [black-mask preview](docs/assets/masking.png).

## How the scan works

| Stage | Implementation | What to inspect |
|---|---|---|
| Prepare | [OpenCV preprocessing](src/image_preprocessing.py) | Denoising, uneven lighting, local contrast and sharpening |
| Read | [EasyOCR](src/text_detection.py) and [PDF text](src/pdf_processor.py) | Original and enhanced passes, native character boxes and coordinates mapped back to the source |
| Detect | [Numeric rules](src/sensitive_detector.py) | Western, Arabic-Indic and Persian digits, conflicting readings and mixed text |
| Review | [Stage cache](src/pipeline.py) and [Tk interface](app.py) | Enabled, unchecked and manually drawn regions |
| Export | [Pixel masks](src/privacy_masking.py) and [save checks](src/export.py) | Solid black coverage, PDF text removal and replacement after verification |

Images export as fresh PNGs. For PDFs, the app applies redaction to text pages and rebuilds image-only pages from masked pixels. It checks the new text layer for the selected strings across the document. A repeated value elsewhere can block export. This check cannot detect text missed by OCR or prove that pixels, graphics and manual regions are safe.

**Input limits** are 35 MiB per file, 45 million pixels per image and 30 PDF pages. Encrypted PDFs that require a password are unsupported. For multi-frame images only the decoded frame is exported. The detector API also supports email and keyword rules. The desktop workflow uses numeric detection.

## Optional voice and projector

Start `.\run.bat voice` on a trusted private network. Click **Copy phone link**, open the session link on the phone, tap **Enable sound**, then choose **Start Mic** on the laptop. Try “Start scan” after opening the sample as a file. The phone shows the [projector character](docs/assets/projector.png) and speaks replies. The laptop captures speech using Faster-Whisper. Basic scan commands work without Ollama.

The projector listens on port 8765 on all interfaces and uses a session-specific HTTP link. Keep the link private. Browser speech synthesis can use network services depending on the voice provider. See [setup and data flow](docs/SETUP.md) for wake-word mode, caches and optional local Q&A.

## Development

From a fresh Python environment with Tk and Node.js available, run these checks without downloading OCR weights.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
node tests/test_voice_controller.cjs
```

For a live model check, install `requirements.txt` and run `python check_ocr.py`. The script scans only the synthetic fixture and writes `outputs/live_demo.png`. See [validation notes](docs/VALIDATION.md) for the test boundaries.

## Team

Digital Image Processing project at **New Ismailia National University**, supervised by **Dr. Ahmad Magdy**.

| Contributor | Original contribution |
|---|---|
| Ayatullah Mohammed Abdelhamid | Image preprocessing |
| Hoor Amir Essa Ali | OCR and localization |
| Fatma Mohamed Metwally | Sensitive-data detection |
| Ismail Mohammed Ismail | Image masking and PDF redaction |
| Ibrahim Hazem El-sayed | Desktop application, pipeline and integration |

[Module ownership](OWNERSHIP.md) · [Contribution guide](CONTRIBUTING.md)

The [62-page report](docs/Team-Report.pdf) and [31-slide presentation](docs/Presentation.pdf) document the academic submission. This edition adds portable launchers, optional phone service, a recorded example and export checks. Use the current setup instructions for this edition.
