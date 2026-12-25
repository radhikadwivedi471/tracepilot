from pathlib import Path


def cache_dir() -> Path:
    return Path("~/.cache/tracepilot")
