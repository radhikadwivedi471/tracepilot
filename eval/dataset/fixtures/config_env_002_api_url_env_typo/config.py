import os


def api_base_url() -> str:
    return os.environ.get("TRAINPILOT_API_URL", "http://localhost:8000")
