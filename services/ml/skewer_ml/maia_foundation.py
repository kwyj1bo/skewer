"""Pinned official Maia-3 foundations. Provisioning is explicit and bounded."""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen


@dataclass(frozen=True)
class Foundation:
    name: str
    repository: str
    revision: str
    sha256: str
    max_bytes: int

    def verify(self, path: Path) -> None:
        if path.stat().st_size > self.max_bytes or hashlib.sha256(path.read_bytes()).hexdigest() != self.sha256:
            raise ValueError(f"checkpoint does not match pinned {self.name}")

    def provision(self, path: Path) -> Path:
        if path.exists():
            self.verify(path)
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".download")
        url = f"https://huggingface.co/{self.repository}/resolve/{self.revision}/{self.name}.pt"
        try:
            with urlopen(url, timeout=120) as response, temporary.open("wb") as target:
                while chunk := response.read(1024 * 1024):
                    target.write(chunk)
                    if target.tell() > self.max_bytes:
                        raise ValueError("checkpoint exceeds pinned download bound")
            self.verify(temporary)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
        return path


FOUNDATIONS = {
    "maia3-5m": Foundation("maia3-5m", "UofTCSSLab/Maia3-5M",
                          "b6559de2398d7140b985f28fd2c19fb5e47ddabe",
                          "ba14208b2992d85502f5fb501934abf6aaaeb355e9f3fdf90e326911f562524f", 25_000_000),
    "maia3-23m": Foundation("maia3-23m", "UofTCSSLab/Maia3-23M",
                           "51a0145a8178046f7de23119160b136672deeb2b",
                           "bce6cd1af5f0399ac7eed33fabb7a6a2ef6193662c2740f262bf93af7bfb3569", 100_000_000),
    "maia3-79m": Foundation("maia3-79m", "UofTCSSLab/Maia3-79M",
                           "a107d6ceb7b298cb04ae1da4edffe2939858b894",
                           "3fc6181d5db789b45a15305732148757ae74efa3e0028e81ba335b462dac45c2", 330_000_000),
}
