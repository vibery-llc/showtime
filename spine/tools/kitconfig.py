"""Reads kit.config.js, the kit's switches."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(text=None):
    """The switches in kit.config.js (or in text, if given).

    look is "stage" when the file asks for the Stage look, and otherwise "hope", the flat look.
    """
    path = ROOT / "kit.config.js"
    if text is None and path.is_file():
        text = path.read_text(encoding="utf-8")
    config = json.loads(text.split("window.KIT_CONFIG = ", 1)[1].rstrip().rstrip(";")) if text else {}
    return {"look": "stage" if config.get("look") == "stage" else "hope"}
