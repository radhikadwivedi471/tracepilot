from pathlib import Path


def artifact_path(root: str, name: str) -> Path:
    return Path(root) / f"/{name}"
