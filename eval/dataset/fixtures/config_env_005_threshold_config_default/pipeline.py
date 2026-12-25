DEFAULT_THRESHOLD = 0.5


def validate_config(config: dict) -> float:
    return float(config["THRESHOLD"])
