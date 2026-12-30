"""Canto's cross-platform launcher. Setup never modifies system packages."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
PY = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
EXTRAS = {
    "piper": ["piper-tts==1.9.3"],
    "erinome": ["onnxruntime>=1.20,<2", "tokenizers>=0.19,<1", "protobuf>=4,<7"],
    "commands": ["faster-whisper>=1.1,<2", "scipy>=1.10,<2"],
}


def main():
    if sys.version_info < (3, 10):
        sys.exit("Canto needs Python 3.10 or newer.")
    args = sys.argv[1:]
    if args[:1] == ["setup"]:
        if any(x not in EXTRAS for x in args[1:]):
            sys.exit("Usage: python canto.py setup [piper] [erinome] [commands]")
        if not PY.exists():
            subprocess.check_call([sys.executable, "-m", "venv", str(ENV)])
        packages = [item for key in args[1:] for item in EXTRAS[key]]
        subprocess.check_call([str(PY), "-m", "pip", "install", "--no-cache-dir", "--only-binary=:all:",
                               "-r", str(ROOT / "requirements.txt"), *packages])
        return
    if PY.exists() and Path(sys.prefix).resolve() != ENV.resolve():
        sys.exit(subprocess.call([str(PY), "-X", "utf8", "-B", str(ROOT / "canto.py"), *args]))
    try:
        from coach import cli
        cli()
    except ModuleNotFoundError as e:
        sys.exit(f"Missing {e.name}. Run python canto.py setup and check the voice extras in README.md.")
    except (ValueError, OSError, RuntimeError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
