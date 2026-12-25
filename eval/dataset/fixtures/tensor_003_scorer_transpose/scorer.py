import torch


def scores(user_embeddings: torch.Tensor, item_embeddings: torch.Tensor) -> torch.Tensor:
    return user_embeddings @ item_embeddings
