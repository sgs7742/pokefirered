#!/usr/bin/env python3
"""Inject MOVE_CATEGORY_* from pret wiki dump into src/data/battle_moves.h."""
import re
import sys

def parse_wiki_md(path):
    moves = {}
    cur = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r"\s*\[(MOVE_\w+)\]\s*=", line)
            if m:
                cur = m.group(1)
                continue
            m = re.match(r"\s*\.category=\s*(MOVE_CATEGORY_\w+)", line)
            if m and cur is not None:
                moves[cur] = m.group(1)
                cur = None
    return moves

def main():
    if len(sys.argv) != 3:
        print("usage: apply_pss_categories.py <wiki.md> <battle_moves.h>", file=sys.stderr)
        sys.exit(2)
    wiki_path, bm_path = sys.argv[1], sys.argv[2]
    moves = parse_wiki_md(wiki_path)
    if len(moves) != 355:
        print(f"expected 355 moves, got {len(moves)}", file=sys.stderr)
        sys.exit(1)

    with open(bm_path, encoding="utf-8") as f:
        lines = f.readlines()

    out = []
    i = 0
    move_header = re.compile(r"^    \[(MOVE_\w+)\] =\s*$")
    while i < len(lines):
        line = lines[i]
        m = move_header.match(line)
        if m:
            name = m.group(1)
            out.append(line)
            i += 1
            block_has_cat = False
            while i < len(lines):
                inner = lines[i]
                if ".category" in inner:
                    block_has_cat = True
                if inner.rstrip() == "    },":
                    if not block_has_cat:
                        cat = moves[name]
                        out.append(f"        .category = {cat},\n")
                    out.append(inner)
                    i += 1
                    break
                out.append(inner)
                i += 1
            continue
        out.append(line)
        i += 1

    with open(bm_path, "w", encoding="utf-8") as f:
        f.writelines(out)
    print("updated", bm_path)

if __name__ == "__main__":
    main()
