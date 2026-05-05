# Level curve workflow

This repo uses a small tooling workflow to:

- adjust (“scale”) trainer / wild / scripted Pokémon levels, and
- keep a **baseline** snapshot named `x1.00` that other curves build from.

## What gets scaled

`tools/adjust_encounter_levels.py` can modify these data sources:

- **Trainer battles**: `src/data/trainer_parties.h` (`.lvl = N`)
- **Wild encounters**: `src/data/wild_encounters.json` (`min_level` / `max_level`)
- **Scripted levels** in map scripts: `data/**/*.inc`
  - `givemon SPECIES, N`
  - `setwildbattle SPECIES, N`

### Hard-pinned / excluded

- `givemon PLAYER_STARTER_SPECIES, …` is forced to **level 5**
- Oak’s Lab rival starter parties stay at **`.lvl = 6`**
- Wild JSON groups with labels:
  - `gBattlePyramidWildMonHeaders`
  - `gBattlePikeWildMonHeaders`
  are skipped (if they exist in the JSON)

## Baseline folder (`x1.00`)

At the start of a build, the Makefile runs:

- `tools/prepare_level_curve_base.py`

This script ensures the baseline snapshot folder exists as:

- `.level_curves/x1.00`

It is **idempotent** (safe to run repeatedly). It will:

1. Do nothing if `.level_curves/x1.00` already exists
2. Else rename `.level_curves/normal` → `.level_curves/x1.00` (legacy name)
3. Else move `.pokefirered_level_tool_backup` → `.level_curves/x1.00` (legacy backup)

You can override the default folder names via Make variables:

- `LEVEL_CURVE_DIR` (default `.level_curves`)
- `LEVEL_CURVE_BASE` (default `x1.00`)

Example:

```sh
make LEVEL_CURVE_DIR=.curves LEVEL_CURVE_BASE=x1.00
```

## Using `adjust_encounter_levels.py`

### Common usage

Scale everything by a multiplier:

```sh
python3 tools/adjust_encounter_levels.py --factor 1.24
```

Increase all levels by +5:

```sh
python3 tools/adjust_encounter_levels.py --delta 5
```

Dry run (show counts only):

```sh
python3 tools/adjust_encounter_levels.py --factor 1.24 --dry-run
```

### Separate trainer vs wild scaling

Example: trainers +5, wild +3:

```sh
python3 tools/adjust_encounter_levels.py --trainer-delta 5 --wild-delta 3
```

### Scope

- `--scope full` (default): trainers + wild + scripts
- `--scope wild-systems`: wild JSON + `setwildbattle` only
- `--scope trainer-systems`: trainer parties + `givemon` only

### Backups and restore

By default, the tool **does not** create a `.pokefirered_level_tool_backup/` folder anymore.

If you want first-write backups, pass `--backup-dir <path>`.

Backups mirror the repo’s relative paths. To restore from that backup:

```sh
python3 tools/adjust_encounter_levels.py --backup-dir .some_backup_dir --restore
```

### Baseline snapshot (x1.00)

Whenever the tool is about to apply changes (any non-`--dry-run` run), it first
ensures a baseline snapshot exists under:

- `.level_curves/x1.00/` (default)

This snapshot stores the **original (pre-change)** versions of the files the tool
is going to touch (mirrored paths). Files already present in the baseline are
**not overwritten** (baseline stays stable once created).

You can override:

- `--curve-dir` (default `.level_curves`)
- `--base-curve` (default `x1.00`)

### Output curve snapshot (x1.24, etc.)

After applying changes (non-`--dry-run`), the tool writes the **resulting** curve
files into:

- `.level_curves/<curve-name>/`

Default `<curve-name>` is auto-derived from `--factor/--multiply` as `xNN.NN`
(example: `--factor 1.24` → `x1.24`). You can override it with `--curve-name`.

If you don’t want to use tool backups, use git instead:

```sh
git checkout upstream/master -- src/data/trainer_parties.h src/data/wild_encounters.json
```

## After scaling: rebuild generated headers

If you modified `src/data/wild_encounters.json`, rebuild so the generated headers
are updated:

```sh
make
```

