#!/usr/bin/env python3
from __future__ import annotations

import argparse
import shutil
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Ensure the baseline (x1.00) level-curve snapshot folder exists.\n\n"
            "This is an idempotent helper intended to run at the start of a build.\n"
            "It does NOT modify game data; it only renames/moves snapshot folders.\n"
        )
    )
    ap.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root (default: parent of tools/).",
    )
    ap.add_argument(
        "--curve-dir",
        type=Path,
        default=Path(".level_curves"),
        help="Directory where curve snapshots live (default: .level_curves).",
    )
    ap.add_argument(
        "--base",
        default="x1.00",
        help="Name of the baseline curve folder (default: x1.00).",
    )
    args = ap.parse_args()

    repo_root = args.repo_root.resolve()
    curve_dir = (repo_root / args.curve_dir).resolve()
    base_dir = curve_dir / args.base

    # Already prepared.
    if base_dir.is_dir():
        return 0

    curve_dir.mkdir(parents=True, exist_ok=True)

    # Preferred legacy name.
    legacy_normal = curve_dir / "normal"
    if legacy_normal.is_dir():
        legacy_normal.rename(base_dir)
        return 0

    # Older tooling created this folder at repo root.
    legacy_backup = repo_root / ".pokefirered_level_tool_backup"
    if legacy_backup.is_dir():
        shutil.move(str(legacy_backup), str(base_dir))
        return 0

    # Nothing to do; baseline snapshot doesn't exist yet.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

