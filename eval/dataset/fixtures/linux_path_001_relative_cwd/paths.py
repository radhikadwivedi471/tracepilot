from pathlib import Path


def resolve_data_file(base_dir: str, filename: str) -> Path:
    return Path(filename)
