import json
from pathlib import Path

from .config import BASE_DIR
from .utils import console

HISTORY_FILE = BASE_DIR / "history.json"


def load_history() -> list[str]:
    """Load processing history from history.json."""
    if not HISTORY_FILE.exists():
        return []

    try:
        with open(HISTORY_FILE, "r") as f:
            data = json.load(f)
            # Migrate old format (dict) to new format (list)
            if isinstance(data, dict):
                return list(data.keys())
            return data
    except Exception:
        return []


def save_history(history: list[str]) -> None:
    """Save processing history to history.json."""
    try:
        with open(HISTORY_FILE, "w") as f:
            json.dump(history, f, indent=2)
    except Exception as e:
        console.print(f"[yellow]Warning: Could not save history ({e})[/yellow]")
