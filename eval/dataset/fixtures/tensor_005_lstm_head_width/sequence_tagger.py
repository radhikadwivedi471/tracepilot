import torch
from torch import nn


class Tagger(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.encoder = nn.LSTM(64, 32, batch_first=True)
        self.head = nn.Linear(64, 7)

    def forward(self, batch: torch.Tensor) -> torch.Tensor:
        outputs, _ = self.encoder(batch)
        return self.head(outputs)
