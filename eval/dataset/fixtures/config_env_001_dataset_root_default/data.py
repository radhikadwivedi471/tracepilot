import os


def dataset_root() -> str:
    return os.environ["DATASET_ROOT"]
