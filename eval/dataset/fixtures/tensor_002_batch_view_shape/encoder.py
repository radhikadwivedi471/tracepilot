import torch


def batch_view(images: torch.Tensor) -> torch.Tensor:
    return images.view(images.shape[1], -1)
