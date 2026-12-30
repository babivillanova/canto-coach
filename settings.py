"""Keep lesson files and optional voice weights outside the checkout."""
import os
from pathlib import Path

HOME = Path(os.environ.get("CANTO_HOME") or (Path.home() / ".canto-coach")).expanduser().resolve()
if HOME.is_relative_to(Path(__file__).resolve().parent):
    raise ValueError("Choose a CANTO_HOME outside the source checkout.")
HOST = "127.0.0.1"
PORT = int(os.environ.get("CANTO_PORT", "19546"))
if not 1024 <= PORT <= 65534:
    raise ValueError("Invalid CANTO_PORT")
