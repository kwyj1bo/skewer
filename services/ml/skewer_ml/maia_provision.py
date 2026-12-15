"""Download the pinned 5M research checkpoint and verify its identity."""

import argparse
import hashlib
from pathlib import Path
from urllib.request import urlopen

from .human_policy import OFFICIAL_SHA256, WEIGHT_REVISION


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("runs/maia3/maia3-5m.pt"))
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/UofTCSSLab/Maia3-5M/resolve/{WEIGHT_REVISION}/maia3-5m.pt"
    temporary = args.out.with_suffix(".download")
    try:
        with urlopen(url, timeout=120) as response, temporary.open("wb") as target:
            while chunk := response.read(1024 * 1024):
                target.write(chunk)
                if target.tell() > 25_000_000:
                    raise ValueError("checkpoint exceeds the expected 5M download size")
        if hashlib.sha256(temporary.read_bytes()).hexdigest() != OFFICIAL_SHA256:
            raise ValueError("official checkpoint checksum mismatch")
        temporary.replace(args.out)
    finally:
        temporary.unlink(missing_ok=True)
    print(args.out.resolve())


if __name__ == "__main__":
    main()
