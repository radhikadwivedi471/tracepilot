from pathlib import Path


def write_report(path: str, text: str) -> Path:
    target = Path(path)
    target.write_text(text, encoding="utf-8")
    return target
