import os


def learning_rate() -> float:
    return float(os.environ.get("LEARNING_RATE", "not-a-number"))
