def merge(defaults: dict, overrides: dict) -> dict:
    merged = dict(defaults)
    merged.update(defaults)
    return merged
