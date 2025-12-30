import json
from pathlib import Path

BASE_DIR = Path(__file__).parent.parent

DEFAULTS = {
    "video_extensions": [".mp4", ".mkv", ".avi", ".ts", ".mov", ".flv", ".wmv", ".m4v"],
    "quality_presets": {
        "balanced": {"preset": "p4", "cq": "28"},
        "high": {"preset": "p7", "cq": "20"},
        "fast": {"preset": "p2", "cq": "30"},
    },
    "default_directory": "/mnt/d/Test/JAV/Sorted",
    "default_workers": 3,
    "max_processed_files": 0,
    "min_file_size_mb": 0,
}


def load_config() -> dict:
    """Load configuration from config.json, merging with defaults."""
    config_path = BASE_DIR / "config.json"

    if not config_path.exists():
        return DEFAULTS.copy()

    try:
        with open(config_path, "r") as f:
            config = json.load(f)
            # Merge with defaults to ensure all keys exist
            for key, value in DEFAULTS.items():
                if key not in config:
                    config[key] = value
            return config
    except Exception:
        return DEFAULTS.copy()


CONFIG = load_config()
VIDEO_EXTENSIONS = set(CONFIG["video_extensions"])
QUALITY_PRESETS = CONFIG["quality_presets"]
