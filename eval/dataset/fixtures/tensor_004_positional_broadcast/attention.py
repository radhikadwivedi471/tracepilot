import torch


def add_positional(tokens: torch.Tensor, positions: torch.Tensor) -> torch.Tensor:
    return tokens + positions
