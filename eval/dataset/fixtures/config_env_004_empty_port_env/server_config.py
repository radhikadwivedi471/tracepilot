import os


def server_port() -> int:
    return int(os.environ.get("PORT", "8000") or "")
