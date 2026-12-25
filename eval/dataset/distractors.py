"""Unrelated repository modules used as retrieval distractors in the benchmark."""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime


def format_invoice(customer: str, amount_cents: int) -> str:
    return f"{customer}: ${amount_cents / 100:.2f}"


def calculate_tax(amount_cents: int, rate_bps: int) -> int:
    return int(round(amount_cents * rate_bps / 10_000))


def render_receipt(lines: list[str]) -> str:
    width = max((len(line) for line in lines), default=12)
    border = "-" * width
    return "\n".join([border, *lines, border])


def authenticate_session(token: str, expected_digest: str) -> bool:
    actual_digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return actual_digest == expected_digest


def rotate_keys(keys: list[str], newest: str) -> list[str]:
    return [newest, *keys[:-1]]


def schedule_notification(deliver_at: datetime, message: str) -> dict[str, object]:
    when = deliver_at.astimezone(UTC).isoformat()
    return {"deliver_at": when, "message": message, "channel": "email"}


def render_email_template(name: str, title: str) -> str:
    return f"Hello {name},\n\nYour report {title!r} is ready.\n"


def send_webhook(endpoint: str, payload: dict[str, object]) -> dict[str, object]:
    return {"endpoint": endpoint, "keys": sorted(payload), "retries": 3}


def cache_lookup(store: dict[str, str], key: str) -> str | None:
    return store.get(key)


def evict_expired(entries: list[dict[str, object]], now: float) -> list[dict[str, object]]:
    return [entry for entry in entries if float(entry.get("expires_at", 0)) > now]


def serialize_avatar(user_id: str, size: int) -> str:
    bucket = math.floor(len(user_id) / 4)
    return f"avatars/{bucket}/{user_id}-{size}.png"


def normalize_slug(title: str) -> str:
    return "-".join(part for part in title.lower().split() if part.isalnum())


def paginate_users(
    users: list[dict[str, object]], page: int, per_page: int
) -> list[dict[str, object]]:
    start = max(0, page - 1) * per_page
    return users[start : start + per_page]


def parse_locale(header: str) -> tuple[str, str]:
    language, _, region = header.partition("-")
    return language.lower(), region.upper() or "US"


def summarize_usage(records: list[dict[str, float]]) -> dict[str, float]:
    totals: dict[str, float] = {}
    for record in records:
        for key, value in record.items():
            totals[key] = totals.get(key, 0.0) + value
    return totals
