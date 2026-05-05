#!/usr/bin/env python3
"""
Bump or scale trainer / wild Pokémon levels for this pokefirered tree.

Touched data (by default, scope "full"):
  - src/data/trainer_parties.h — only at/after "// Start of actual trainer data"
    (RS dummy / placeholder parties above that line are left alone).
  - src/data/wild_encounters.json — min_level / max_level (see wild groups below).
  - data/**/*.inc — literal numeric levels in `givemon SPECIES, N` and
    `setwildbattle SPECIES, N` (lines using VAR_* for the level are skipped).

Wild JSON: only groups listed under ``wild_encounter_groups`` are walked; groups
whose ``label`` is in EXCLUDED_WILD_GROUP_LABELS (Battle Frontier facility tables
if present) are skipped — same idea as ``tools/adjust_pokemon_levels.py`` in
Pokéemerald.

Excluded / pinned (never scaled — fixed canonical levels):
  - Player starter: lines `givemon PLAYER_STARTER_SPECIES, …` → level forced to **5**.
  - Rival’s starter **in Professor Oak’s lab only**: trainer parties named
    sParty_RivalOaksLab{Squirtle,Bulbasaur,Charmander} stay at **.lvl = 6**
    (later rival battles still scale normally).

Per-domain scaling (optional; defaults follow --multiply / --delta):
  - --trainer-multiply, --trainer-delta  → trainer_parties.h and givemon in .inc
  - --wild-multiply, --wild-delta        → wild_encounters.json and setwildbattle in .inc

Scope (--scope):
  full            — all three areas (default).
  wild-systems    — only wild JSON + setwildbattle lines in map scripts.
  trainer-systems — only trainer parties + givemon lines in map scripts.

Backups (Pokéemerald-style): unless --dry-run, before overwriting a file the
original is copied under --backup-dir (mirroring repo paths). Use --restore to
copy those files back from --backup-dir.

Examples:
  python3 tools/adjust_encounter_levels.py --delta 5 --cap 100
  python3 tools/adjust_encounter_levels.py --multiply 1.15 --delta 0 --cap 100
  python3 tools/adjust_encounter_levels.py --factor 1.24 --cap 100
  python3 tools/adjust_encounter_levels.py --scope wild-systems --multiply 1.1 --cap 100
  python3 tools/adjust_encounter_levels.py --delta 10 --dry-run --verbose
  python3 tools/adjust_encounter_levels.py --restore
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import sys
from fnmatch import fnmatch
from pathlib import Path


TRAINER_START_MARKER = "// Start of actual trainer data"

LVL_FIELD_RE = re.compile(r"(\.lvl\s*=\s*)(\d+)(\s*,)")

PLAYER_STARTER_SPEC_TOKEN = "PLAYER_STARTER_SPECIES"
PLAYER_STARTER_LEVEL = 5

# Oaks Lab scripted battle only (first rival Pokémon in each branching path).
SKIP_LVL_SCALE_TRAINER_PARTY_VARS = (
    "sParty_RivalOaksLabSquirtle",
    "sParty_RivalOaksLabBulbasaur",
    "sParty_RivalOaksLabCharmander",
)

# Match Pokéemerald tools/adjust_pokemon_levels.py — skip facility wild tables if present.
EXCLUDED_WILD_GROUP_LABELS = frozenset(
    {
        "gBattlePyramidWildMonHeaders",
        "gBattlePikeWildMonHeaders",
    }
)

SCOPE_FULL = "full"
SCOPE_WILD = "wild-systems"
SCOPE_TRAINER = "trainer-systems"

DEFAULT_BACKUP_DIRNAME = ".pokefirered_level_tool_backup"
DEFAULT_CURVE_DIRNAME = ".level_curves"
DEFAULT_BASE_CURVE_NAME = "x1.00"


def outer_brace_span(source: str, open_brace_idx: int) -> tuple[int, int]:
    if open_brace_idx >= len(source) or source[open_brace_idx] != "{":
        raise ValueError("outer_brace_span: expected '{'")
    depth = 0
    k = open_brace_idx
    while k < len(source):
        c = source[k]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return (open_brace_idx, k + 1)
        k += 1
    raise ValueError("outer_brace_span: unbalanced braces")


def lvl_skip_spans_trainer_tail(tail: str) -> list[tuple[int, int]]:
    """Index ranges where .lvl fields must stay fixed (Oak's Lab starters)."""
    spans: list[tuple[int, int]] = []
    for var in SKIP_LVL_SCALE_TRAINER_PARTY_VARS:
        needle = f"{var}[] = "
        p = tail.find(needle)
        if p == -1:
            continue
        q = p + len(needle)
        while q < len(tail) and tail[q] in " \t\n\r":
            q += 1
        if q < len(tail) and tail[q] == "{":
            spans.append(outer_brace_span(tail, q))
    return spans


def overlaps(a0: int, a1: int, span: tuple[int, int]) -> bool:
    b0, b1 = span
    return not (a1 <= b0 or a0 >= b1)


def clamp(n: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, n))


def make_transform(
    delta: int,
    multiply: float,
    floor: int,
    cap: int,
    rounding: str,
) -> callable:
    def round_scaled(v: float) -> int:
        if rounding == "floor":
            return int(math.floor(v + 1e-12))
        if rounding == "ceil":
            return int(math.ceil(v - 1e-12))
        if abs(v - round(v)) < 1e-9:
            return int(round(v))
        return int(math.floor(v + 0.5))

    def tf(old: int) -> int:
        if old <= 0:
            return old
        v = old * multiply
        v = round_scaled(v)
        v = v + delta
        return clamp(v, floor, cap)

    return tf


def process_trainer_parties(
    text: str, tf: callable, trainer_path_display: Path
) -> tuple[str, int]:
    try:
        i = text.index(TRAINER_START_MARKER)
    except ValueError:
        raise SystemExit(f"Marker not found in {trainer_path_display}: {TRAINER_START_MARKER!r}")

    head, tail = text[:i], text[i:]
    skip_spans = lvl_skip_spans_trainer_tail(tail)
    n = 0

    def repl(m: re.Match) -> str:
        nonlocal n
        if any(overlaps(m.start(), m.end(), sp) for sp in skip_spans):
            return m.group(0)

        old = int(m.group(2))
        new = tf(old)
        if new != old:
            n += 1
        return f"{m.group(1)}{new}{m.group(3)}"

    tail2 = LVL_FIELD_RE.sub(repl, tail)
    return head + tail2, n


def adjust_wild_json_obj(obj: object, tf: callable) -> int:
    """Adjust min/max levels in place; keeps max >= min (Pokéemerald behavior)."""
    changed = 0
    if isinstance(obj, dict):
        if "min_level" in obj and isinstance(obj["min_level"], int):
            old_min = obj["min_level"]
            old_max = obj.get("max_level", old_min)
            if isinstance(old_max, int):
                new_min = tf(old_min)
                new_max = tf(old_max)
                if new_max < new_min:
                    new_max = new_min
                if new_min != old_min or new_max != old_max:
                    changed += 1
                obj["min_level"] = new_min
                obj["max_level"] = new_max
        for v in obj.values():
            changed += adjust_wild_json_obj(v, tf)
    elif isinstance(obj, list):
        for item in obj:
            changed += adjust_wild_json_obj(item, tf)
    return changed


def process_wild_encounters_json(data: dict, tf: callable) -> int:
    """Only walk wild_encounter_groups, skipping excluded facility labels."""
    groups = data.get("wild_encounter_groups")
    if not isinstance(groups, list):
        return adjust_wild_json_obj(data, tf)
    total = 0
    for group in groups:
        if not isinstance(group, dict):
            continue
        if group.get("label") in EXCLUDED_WILD_GROUP_LABELS:
            continue
        total += adjust_wild_json_obj(group, tf)
    return total


GIVEMON_RE = re.compile(
    r"^(\s*)givemon\s+([^,\n]+),\s*(\d+)\s*$", re.MULTILINE
)
SETWILD_RE = re.compile(
    r"^(\s*)setwildbattle\s+([^,\n]+),\s*(\d+)\s*$", re.MULTILINE
)


def process_inc(
    text: str,
    tf_give: callable,
    tf_wild: callable,
    repo_root: Path,
    *,
    do_give: bool,
    do_wild: bool,
    verbose: bool,
    path_for_verbose: Path | None,
) -> tuple[str, int]:
    n = 0
    rel = path_for_verbose.relative_to(repo_root) if path_for_verbose else None

    def repl_give(m: re.Match) -> str:
        nonlocal n
        indent, species, level_s = m.groups()
        spec = species.strip()
        if spec == PLAYER_STARTER_SPEC_TOKEN:
            new_line = f"{indent}givemon {PLAYER_STARTER_SPEC_TOKEN}, {PLAYER_STARTER_LEVEL}"
            if new_line.rstrip("\r") != m.group(0).rstrip("\r"):
                n += 1
                if verbose and rel is not None:
                    print(f"  {rel}: givemon {spec.strip()} {level_s} -> {PLAYER_STARTER_LEVEL} (pinned)")
            return new_line

        old = int(level_s)
        new = tf_give(old)
        if new != old:
            n += 1
            if verbose and rel is not None:
                print(f"  {rel}: givemon {spec.strip()} {old} -> {new}")
        return f"{indent}givemon {species}, {new}"

    def repl_wild(m: re.Match) -> str:
        nonlocal n
        indent, species, level_s = m.groups()
        old = int(level_s)
        new = tf_wild(old)
        if new != old:
            n += 1
            if verbose and rel is not None:
                print(f"  {rel}: setwildbattle {species.strip()} {old} -> {new}")
        return f"{indent}setwildbattle {species}, {new}"

    out = GIVEMON_RE.sub(repl_give, text) if do_give else text
    out = SETWILD_RE.sub(repl_wild, out) if do_wild else out
    return out, n


def path_excluded(p: Path, patterns: list[str], repo_root: Path) -> bool:
    s = str(p.relative_to(repo_root))
    return any(fnmatch(s, pat) for pat in patterns)


def ensure_backup(repo_root: Path, backup_dir: Path, rel: Path) -> None:
    """Keep first snapshot only (same policy as Pokéemerald adjust_pokemon_levels)."""
    src = repo_root / rel
    if not src.is_file():
        return
    dest = backup_dir / rel
    if dest.exists():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def ensure_base_snapshot(
    *,
    repo_root: Path,
    curve_dir: Path,
    base_name: str,
    rel_paths: list[Path],
) -> None:
    """
    Ensure the baseline snapshot folder exists and contains the given rel_paths.

    Policy:
    - If a file already exists in the baseline snapshot, it is NOT overwritten.
      (Baseline is meant to be stable once created.)
    """
    base_dir = curve_dir / base_name
    base_dir.mkdir(parents=True, exist_ok=True)
    for rel in rel_paths:
        src = repo_root / rel
        if not src.is_file():
            continue
        dest = base_dir / rel
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


def curve_name_from_factor(factor: float) -> str:
    # Match common convention: x1.24
    # Keep two decimals to make folders stable across runs.
    return f"x{factor:.2f}"


def write_curve_snapshot(
    *,
    repo_root: Path,
    curve_dir: Path,
    curve_name: str,
    rel_paths: list[Path],
) -> None:
    """Overwrite snapshot files for the given curve name."""
    out_dir = curve_dir / curve_name
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel in rel_paths:
        src = repo_root / rel
        if not src.is_file():
            continue
        dest = out_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


def cmd_restore(repo_root: Path, backup_dir: Path) -> int:
    if not backup_dir.is_dir():
        print(f"No backup directory at {backup_dir}", file=sys.stderr)
        print("Run the tool once without --dry-run to create backups, or use git checkout.", file=sys.stderr)
        return 1
    restored = 0
    for path in sorted(backup_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(backup_dir)
        dest = repo_root / rel
        shutil.copy2(path, dest)
        print(f"Restored {dest}")
        restored += 1
    if restored == 0:
        print(f"No files found under {backup_dir}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root (default: parent of tools/).",
    )
    ap.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
        help=(
            "Directory for first-write backups. If omitted, backups are disabled. "
            f"(Old default was <repo>/{DEFAULT_BACKUP_DIRNAME})."
        ),
    )
    ap.add_argument(
        "--curve-dir",
        type=Path,
        default=None,
        help=f"Directory for curve snapshots (default: <repo>/{DEFAULT_CURVE_DIRNAME}).",
    )
    ap.add_argument(
        "--curve-name",
        default=None,
        help=(
            "Output curve folder name under --curve-dir. "
            "Default: auto (xNN.NN from --factor/--multiply, else omitted)."
        ),
    )
    ap.add_argument(
        "--base-curve",
        default=DEFAULT_BASE_CURVE_NAME,
        help=f"Baseline curve folder name (default: {DEFAULT_BASE_CURVE_NAME}).",
    )
    ap.add_argument(
        "--restore",
        action="store_true",
        help="Copy files from --backup-dir back into the repo (mirrored paths).",
    )
    ap.add_argument("--delta", type=int, default=0, help="Add this to every level after scaling")
    ap.add_argument(
        "--multiply",
        type=float,
        default=1.0,
        help="Multiply level by this (applied before --delta). Default 1.0",
    )
    ap.add_argument(
        "--factor",
        type=float,
        default=None,
        metavar="X",
        help="Pokéemerald-style alias for --multiply (mutually exclusive with --multiply if not 1.0).",
    )
    ap.add_argument(
        "--trainer-delta",
        type=int,
        default=None,
        help="Override --delta for trainer parties and givemon (default: use --delta)",
    )
    ap.add_argument(
        "--trainer-multiply",
        type=float,
        default=None,
        help="Override --multiply for trainer parties and givemon",
    )
    ap.add_argument(
        "--wild-delta",
        type=int,
        default=None,
        help="Override --delta for wild JSON and setwildbattle (default: use --delta)",
    )
    ap.add_argument(
        "--wild-multiply",
        type=float,
        default=None,
        help="Override --multiply for wild JSON and setwildbattle",
    )
    ap.add_argument(
        "--rounding",
        choices=("nearest", "floor", "ceil"),
        default="nearest",
        help="How to convert fractional levels after --multiply (default: nearest)",
    )
    ap.add_argument("--floor", type=int, default=1, help="Minimum level for positive inputs")
    ap.add_argument("--cap", type=int, default=100, help="Maximum level (Gen III cap is 100)")
    ap.add_argument(
        "--scope",
        choices=(SCOPE_FULL, SCOPE_WILD, SCOPE_TRAINER),
        default=SCOPE_FULL,
        help="Limit which data sources are adjusted (default: full)",
    )
    ap.add_argument("--dry-run", action="store_true", help="Print counts only; do not write files")
    ap.add_argument("--verbose", "-v", action="store_true", help="Print each script line change")
    ap.add_argument(
        "--exclude-glob",
        action="append",
        default=[],
        metavar="PATTERN",
        help="Skip map scripts matching this path pattern (repo-relative, e.g. data/maps/Foo/**). "
        "Repeatable.",
    )
    ap.add_argument("--no-wild-json", action="store_true", help="Skip wild_encounters.json")
    ap.add_argument("--no-trainer-parties", action="store_true", help="Skip trainer_parties.h")
    ap.add_argument("--no-map-scripts", action="store_true", help="Skip data/**.inc givemon/setwildbattle")
    args = ap.parse_args()

    repo_root = args.repo_root.resolve()
    backup_dir = None if args.backup_dir is None else Path(args.backup_dir).resolve()
    curve_dir = (
        (repo_root / DEFAULT_CURVE_DIRNAME)
        if args.curve_dir is None
        else Path(args.curve_dir).resolve()
    )

    if args.restore:
        if backup_dir is None:
            print("--restore requires --backup-dir (backups are disabled by default).", file=sys.stderr)
            return 2
        return cmd_restore(repo_root, backup_dir)

    if args.factor is not None:
        if args.multiply != 1.0:
            ap.error("use only one of --factor and --multiply (omit --multiply when using --factor)")
        multiply = args.factor
    else:
        multiply = args.multiply

    if multiply <= 0:
        ap.error("--multiply / --factor must be positive")
    tm = args.trainer_multiply if args.trainer_multiply is not None else multiply
    wm = args.wild_multiply if args.wild_multiply is not None else multiply
    if tm <= 0 or wm <= 0:
        ap.error("trainer/wild multiply overrides must be positive when set")

    td = args.trainer_delta if args.trainer_delta is not None else args.delta
    wd = args.wild_delta if args.wild_delta is not None else args.delta

    tf_trainer = make_transform(td, tm, args.floor, args.cap, args.rounding)
    tf_wild = make_transform(wd, wm, args.floor, args.cap, args.rounding)

    trainer_parties = repo_root / "src" / "data" / "trainer_parties.h"
    wild_json = repo_root / "src" / "data" / "wild_encounters.json"

    if args.scope == SCOPE_FULL:
        use_parties = True
        use_json = True
        use_scripts = True
        do_give = True
        do_wild = True
    elif args.scope == SCOPE_WILD:
        use_parties = False
        use_json = True
        use_scripts = True
        do_give = False
        do_wild = True
    else:
        use_parties = True
        use_json = False
        use_scripts = True
        do_give = True
        do_wild = False

    if args.no_trainer_parties:
        use_parties = False
    if args.no_wild_json:
        use_json = False
    if args.no_map_scripts:
        use_scripts = False

    curve_name = args.curve_name
    if curve_name is None:
        # Only auto-name when the curve is a simple multiplicative factor.
        curve_name = curve_name_from_factor(multiply)

    # Save baseline snapshot before any writes (unless dry-run).
    if not args.dry_run:
        rels: list[Path] = []
        if use_parties:
            rels.append(trainer_parties.relative_to(repo_root))
        if use_json:
            rels.append(wild_json.relative_to(repo_root))
        if use_scripts:
            inc_paths = sorted(p for p in repo_root.glob("data/**/*.inc") if p.is_file())
            if args.exclude_glob:
                inc_paths = [p for p in inc_paths if not path_excluded(p, args.exclude_glob, repo_root)]
            for p in inc_paths:
                rels.append(p.relative_to(repo_root))
        ensure_base_snapshot(
            repo_root=repo_root,
            curve_dir=curve_dir,
            base_name=args.base_curve,
            rel_paths=rels,
        )

    total = 0

    if use_parties:
        raw = trainer_parties.read_text(encoding="utf-8")
        new_txt, cnt = process_trainer_parties(raw, tf_trainer, trainer_parties)
        print(f"{trainer_parties.relative_to(repo_root)}: {cnt} .lvl values changed")
        total += cnt
        if not args.dry_run and cnt:
            if backup_dir is not None:
                ensure_backup(repo_root, backup_dir, trainer_parties.relative_to(repo_root))
            trainer_parties.write_text(new_txt, encoding="utf-8", newline="\n")

    if use_json:
        data = json.loads(wild_json.read_text(encoding="utf-8"))
        cnt = process_wild_encounters_json(data, tf_wild)
        print(f"{wild_json.relative_to(repo_root)}: {cnt} min/max level adjustments")
        total += cnt
        if not args.dry_run and cnt:
            if backup_dir is not None:
                ensure_backup(repo_root, backup_dir, wild_json.relative_to(repo_root))
            wild_json.write_text(
                json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
                newline="\n",
            )

    if use_scripts:
        inc_paths = sorted(p for p in repo_root.glob("data/**/*.inc") if p.is_file())
        if args.exclude_glob:
            inc_paths = [p for p in inc_paths if not path_excluded(p, args.exclude_glob, repo_root)]
        script_total = 0
        for p in inc_paths:
            raw = p.read_text(encoding="utf-8")
            new_txt, cnt = process_inc(
                raw,
                tf_trainer,
                tf_wild,
                repo_root,
                do_give=do_give,
                do_wild=do_wild,
                verbose=args.verbose,
                path_for_verbose=p,
            )
            if cnt:
                print(f"{p.relative_to(repo_root)}: {cnt} script level adjustments")
            script_total += cnt
            if not args.dry_run and cnt:
                if backup_dir is not None:
                    ensure_backup(repo_root, backup_dir, p.relative_to(repo_root))
                p.write_text(new_txt, encoding="utf-8", newline="\n")
        total += script_total

    print(f"Total level fields adjusted: {total}")
    if args.dry_run:
        print("(dry-run: no files written)")
    else:
        if total:
            # Write snapshot of the resulting curve into .level_curves/<curve_name>/.
            # (Baseline was already saved above.)
            rels2: list[Path] = []
            if use_parties:
                rels2.append(trainer_parties.relative_to(repo_root))
            if use_json:
                rels2.append(wild_json.relative_to(repo_root))
            if use_scripts:
                inc_paths2 = sorted(p for p in repo_root.glob("data/**/*.inc") if p.is_file())
                if args.exclude_glob:
                    inc_paths2 = [p for p in inc_paths2 if not path_excluded(p, args.exclude_glob, repo_root)]
                for p in inc_paths2:
                    rels2.append(p.relative_to(repo_root))
            write_curve_snapshot(repo_root=repo_root, curve_dir=curve_dir, curve_name=curve_name, rel_paths=rels2)
            print(f"Curve snapshot written under: {curve_dir / curve_name}")

            if backup_dir is not None:
                print(f"First-write backups (if any) saved under: {backup_dir}")
        if use_json and total:
            print("Run `make` (or rebuild) so src/data/wild_encounters.h is regenerated from JSON.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.stderr.close()
        sys.exit(0)
