#!/usr/bin/env python3
"""Pull battle_moves.h from pokeemerald-expansion ChangedMoves into this repo."""

from __future__ import annotations

import pathlib
import re
import urllib.request

URL = "https://cdn.jsdelivr.net/gh/sgs7742/pokeemerald-expansion@ChangedMoves/src/data/battle_moves.h"
REPO = pathlib.Path(__file__).resolve().parents[1]
DST = REPO / "src" / "data" / "battle_moves.h"


def main() -> None:
    with urllib.request.urlopen(URL, timeout=120) as resp:
        text = resp.read().decode("utf-8")
    # Upstream uses ".category= FOO"; normalize to Firered style (.category = FOO).
    text = text.replace(".category=", ".category = ")
    text = text.replace(".category =  ", ".category = ")

    def rock_tomb_pp(m):
        return m.group(1) + "15" + m.group(2)

    text = re.sub(
        r"(\[MOVE_ROCK_TOMB\] = \{[^}]*?\.pp = )10(,)",
        rock_tomb_pp,
        text,
        count=1,
        flags=re.DOTALL,
    )
    DST.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
