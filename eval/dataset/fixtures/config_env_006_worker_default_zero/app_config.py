DEFAULT_WORKERS = 0


def worker_count(configured: int | None = None) -> int:
    if configured is None:
        return DEFAULT_WORKERS
    return configured
