"""Provision an explicitly selected, checksum-verified official Maia-3 foundation."""

import argparse
from pathlib import Path

from .maia_foundation import FOUNDATIONS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=FOUNDATIONS, default="maia3-5m")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    path = args.out or Path(f"runs/maia3/{args.model}.pt")
    print(FOUNDATIONS[args.model].provision(path).resolve())


if __name__ == "__main__":
    main()
