import torch
from torch import nn


def build_classifier(num_classes: int = 10) -> nn.Module:
    return nn.Sequential(
        nn.Flatten(),
        nn.Linear(28 * 28 * 2, 128),
        nn.ReLU(),
        nn.Linear(128, num_classes),
    )
