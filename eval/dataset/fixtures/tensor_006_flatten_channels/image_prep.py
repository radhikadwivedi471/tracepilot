import torch
from torch import nn


def flatten_patches(batch: torch.Tensor) -> torch.Tensor:
    resized = nn.Upsample(size=(224, 224), mode="bilinear")(batch)
    return resized.view(resized.shape[0], 224 * 224)
