"""Install the selected local environment once and launch the desktop app."""
import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODES = {
    "demo": ("requirements-core.txt", ["--demo"]),
    "scan": ("requirements.txt", []),
    "voice": ("requirements-voice.txt", ["--voice"]),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", nargs="?", choices=MODES, default="scan")
    parser.add_argument("--repair", action="store_true")
    args = parser.parse_args()
    if sys.prefix == sys.base_prefix:
        parser.error("Run from a virtual environment or use run.bat.")
    requirements, flags = MODES[args.mode]
    marker = Path(sys.prefix) / f".safeshare-{args.mode}"
    digest = hashlib.sha256(b"\n".join(f.read_bytes() for f in sorted(ROOT.glob("requirements*.txt"))))
    if args.repair or not marker.exists() or marker.read_text() != digest.hexdigest():
        print(f"Installing {args.mode} dependencies in the virtual environment...", flush=True)
        subprocess.run([sys.executable, "-m", "pip", "install", "-r", requirements], cwd=ROOT, check=True)
        marker.write_text(digest.hexdigest())
    return subprocess.call([sys.executable, "app.py", *flags], cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
