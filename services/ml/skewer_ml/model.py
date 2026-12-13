"""Policy-value ResNet that predicts a human's move and the game's outcome.

The policy head answers "what would a player of this rating play here?";
the value head answers "how often do players of this rating win, draw or
lose from here?". That second number is a human, practical evaluation:
a position Stockfish calls equal can still be lost most of the time at
1200 if the only good moves are hard to find.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import torch
from torch import nn

from .encoding import N_MOVES, N_PLANES


@dataclass
class ModelConfig:
    blocks: int = 6
    channels: int = 64
    se: bool = True

    def to_dict(self) -> dict:
        return asdict(self)


class SE(nn.Module):
    """Squeeze-and-excitation: lets the net reweight channels from global board context."""

    def __init__(self, c: int, r: int = 4):
        super().__init__()
        self.fc = nn.Sequential(nn.Linear(c, c // r), nn.ReLU(inplace=True), nn.Linear(c // r, 2 * c))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        s = self.fc(x.mean(dim=(2, 3)))
        w, b = s.chunk(2, dim=1)
        return x * torch.sigmoid(w)[:, :, None, None] + b[:, :, None, None]


class Block(nn.Module):
    def __init__(self, c: int, se: bool):
        super().__init__()
        self.c1 = nn.Conv2d(c, c, 3, padding=1, bias=False)
        self.b1 = nn.BatchNorm2d(c)
        self.c2 = nn.Conv2d(c, c, 3, padding=1, bias=False)
        self.b2 = nn.BatchNorm2d(c)
        self.se = SE(c) if se else nn.Identity()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = torch.relu(self.b1(self.c1(x)))
        y = self.se(self.b2(self.c2(y)))
        return torch.relu(x + y)


class PolicyValueNet(nn.Module):
    def __init__(self, cfg: ModelConfig | None = None):
        super().__init__()
        self.cfg = cfg or ModelConfig()
        c = self.cfg.channels
        self.stem = nn.Sequential(nn.Conv2d(N_PLANES, c, 3, padding=1, bias=False), nn.BatchNorm2d(c), nn.ReLU(inplace=True))
        self.blocks = nn.Sequential(*[Block(c, self.cfg.se) for _ in range(self.cfg.blocks)])
        # Policy: channel = destination square, spatial position = origin square.
        self.policy = nn.Sequential(
            nn.Conv2d(c, c, 3, padding=1, bias=False), nn.BatchNorm2d(c), nn.ReLU(inplace=True), nn.Conv2d(c, 64, 1)
        )
        self.policy_bias = nn.Parameter(torch.zeros(N_MOVES))
        self.value = nn.Sequential(
            nn.Conv2d(c, 8, 1, bias=False), nn.BatchNorm2d(8), nn.ReLU(inplace=True), nn.Flatten(),
            nn.Linear(8 * 64, 128), nn.ReLU(inplace=True), nn.Linear(128, 3),
        )

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        h = self.blocks(self.stem(x))
        p = self.policy(h)  # [B, 64 (to), 8, 8 (from)]
        p = p.flatten(2).transpose(1, 2).reshape(x.shape[0], N_MOVES) + self.policy_bias  # index = from*64 + to
        v = self.value(h)  # logits for (loss, draw, win) from the mover's view
        return p, v


def count_params(m: nn.Module) -> int:
    return sum(p.numel() for p in m.parameters())
