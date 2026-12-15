"""Moves Bronze snapshots from `data/bronze/static` to `data/bronze/<source_id>/static`.

Contract 4 puts the source in every path. Silver is not moved: contract 3 outputs have keys
without a source namespace, so they are kept where they are until the parity check, then deleted.

    python tools/migrate_bronze_source_id.py            # show what would move
    python tools/migrate_bronze_source_id.py --apply    # move it (a same-filesystem rename)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_SOURCE_ID = "ch-opentransportdata"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--source-id", default=DEFAULT_SOURCE_ID)
    parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    args = parser.parse_args()

    old = args.data / "bronze" / "static"
    new = args.data / "bronze" / args.source_id / "static"
    if not old.is_dir():
        print(f"nothing to do: {old} does not exist")
        return 0
    if new.exists():
        print(f"refusing: {new} already exists", file=sys.stderr)
        return 1
    count = sum(1 for p in old.iterdir() if p.is_dir() and not p.is_symlink())
    print(f"{old} -> {new} ({count} snapshots, `latest` link included)")
    if not args.apply:
        print("dry run; pass --apply to move")
        return 0
    new.parent.mkdir(parents=True, exist_ok=True)
    old.rename(new)  # `latest` is a relative symlink, so it still resolves
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
