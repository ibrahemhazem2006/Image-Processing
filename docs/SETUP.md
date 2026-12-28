# Setup and operation

## Windows launcher

Use a writable, extracted directory and a 64-bit Python 3.11 or 3.12 installation with Tk. In PowerShell use `.\run.bat demo` for the fixture, `.\run.bat` to scan files or `.\run.bat voice` for the phone integration. The two older Windows shortcuts call the new launcher. The launcher records installed dependency profiles inside `.venv`. After an interrupted or damaged installation, run `.\run.bat scan --repair` or replace `scan` with the selected profile.

- **Sample** installs `requirements-core.txt` and reads the OCR recording from `sample_data/demo_ocr.json`. The sample fingerprint guards against applying those boxes to different pixels.
- **Scan** adds EasyOCR and its PyTorch dependencies. The first scan may download detection and Arabic recognition weights. CUDA is selected only if the installed PyTorch build supports it and reports a GPU.
- **Voice** adds Faster-Whisper and sounddevice. The microphone uses the default input device. Whisper runs on CPU with int8 computation. Its default model is `small`.
- Model weights are separate downloads. Budget several gigabytes for the live environment, caches and optional speech model. The launcher reuses `D:\AI` if present, otherwise it stores caches under `.runtime`. Set `$env:SAFESHARE_CACHE` to a writable directory before starting to change this. Existing individual cache variables take priority.

## Manual installation

Use a Python build with Tk and a graphical display. Select the dependency file that matches the desired mode. On Linux use a system Tk package for your Python version and PortAudio for microphone support.

```sh
python -m venv .venv
# Activate in Windows PowerShell with .\.venv\Scripts\Activate.ps1
# Activate on Linux or macOS with source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

For the small demo install `requirements-core.txt` and run `python app.py --demo`. For the projector install `requirements-voice.txt` and run `python app.py --voice`. Direct Python commands inherit the shell's cache settings.

## Phone walkthrough

1. Use a trusted private Wi-Fi network. Start the voice profile. Choose **Copy phone link** and open the entire address in the phone browser. A fresh session has a new path.
2. Tap **Enable sound**. Select a language on the laptop and click **Start Mic**. Try “Start scan” or “ابدأ الفحص” after opening a file. Use **Stop Mic** when finished. The recording ends after roughly 0.78 seconds of detected quiet or a 20-second utterance limit.
3. By default the microphone accepts direct commands. Set `$env:SAFESHARE_WAKE_WORD = "1"` before launching to require “Hey SafeShare” for one utterance. Say the command in the same utterance or follow a standalone wake phrase within about eight seconds.
4. If the projector cannot connect, check the LAN address, TCP port 8765, private network firewall permissions and Wi-Fi client isolation. A loopback link works on the laptop only. Do not expose the HTTP service to the public internet. Closing the app ends the session.

The phone receives animation states and spoken replies. Its browser provides speech synthesis and may use a remote voice service. The laptop decodes voice locally. Short commands use intent rules. Optional conversational replies can send the command and application counters to a running local Ollama instance on port 11434. The configured model defaults to `qwen2.5:3b`. Set `SAFESHARE_MODEL` or `SAFESHARE_WHISPER_MODEL` before launch to select an installed model. The launcher never configures a public tunnel or installs Ollama.

## Redaction checklist

- Review every page, including fields outside the automatic numeric policy. OCR can miss small print, glare, handwriting and unusual layouts. Check for barcodes and non-text identifiers.
- Use **Detection** to drag a rectangle. Select a list row to locate it. **Space** toggles the selected row when the table has focus. **Delete** removes a region.
- Inspect **Masking** at each page. After saving, zoom into the new file and search or copy text from a PDF. A repeated selected value elsewhere can block export. Inspect all occurrences.
- Manual rectangles contain no recognized string for the automatic search check. The text check cannot validate raster coverage, hidden application-specific objects or unrelated secrets.
- Save personal output outside the repository. Keep the source private. Never submit real IDs, recordings or access links as test cases.
