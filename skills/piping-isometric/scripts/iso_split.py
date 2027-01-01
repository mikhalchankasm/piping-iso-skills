"""Split a long line into two descriptions at a joint of two straight legs, with continuation notes on both.

To issue a line on several sheets use a book instead: iso_run.py line.json --split W4 (or --auto-sheets 2).

usage: python iso_split.py line.json --at N7 [-o folder]      -> line_1.json, line_2.json
"""
import argparse
import copy
import json
import os

import iso_schema
from iso_line import Line


def split(d, node):
    iso = Line(d)
    if node not in iso.at or len(iso.at[node]) != 2:
        raise SystemExit(f"{node}: split between two legs, not at a tee or a free end")
    if iso.corner(node):                                     # neither half could own the elbow: it and its welds would vanish
        near = [w for w, g, s in iso.named_welds() if isinstance(s, str) and g[s] == node]
        raise SystemExit(f"{node} is an elbow and cannot be cut in two. Split at a weld: iso_run.py line.json --split {(near or ['W1'])[0]}")
    names = {(g["i"], s): name for name, g, s in iso.named_welds()}
    first = d.get("start") or d["legs"][0]["from"]
    if first == node:
        first = d["legs"][0]["from"]
    side, todo, seen = set(), [first], set()
    while todo:
        n = todo.pop()
        if n in seen or n == node:
            continue
        seen.add(n)
        for g, e in iso.at[n]:
            side.add(g["i"])
            todo.append(g["b"] if e == 0 else g["a"])
    if len(side) in (0, len(iso.legs)):
        raise SystemExit(f"{node} does not divide the line in two")
    ru, out = d.get("lang", "en") == "ru", []
    for no in (0, 1):
        q = copy.deepcopy(d)
        q["legs"] = [copy.deepcopy(g["g"]) for i, g in enumerate(iso.legs) if (i in side) != bool(no)]    # with the cut lengths filled in
        used = {n for g in q["legs"] for n in (g["from"], g["to"])}
        q["points"] = {n: [round(float(v), 3) for v in iso.pts[n]] for n in used}
        for k in ("nodes", "ends"):
            q[k] = {n: v for n, v in q.get(k, {}).items() if n in used}
        xyz = [f"{a} {v:.0f}" for a, v in zip("XYZ" if ru else "ENU", iso.pts[node])]
        q["ends"][node] = {"type": "cont", "text": [("ПРОДОЛЖЕНИЕ НА ЛИСТЕ " if ru else "CONTINUES ON SHEET ") + str(2 - no), *xyz]}
        q["start"] = first if no == 0 else node
        kept = [i for i in range(len(iso.legs)) if (i in side) != bool(no)]
        q["weld_names"] = [names[kept[g["i"]], s] for g, s in Line(q).weld_stations() if (kept[g["i"]], s) in names]
        q["title"] = f"{d.get('title', '')}   {'лист' if ru else 'sheet'} {no + 1}/2".strip()
        out.append(q)
    return out


def main():
    ap = argparse.ArgumentParser(description="Split iso.json at a node into two sheets")
    ap.add_argument("src")
    ap.add_argument("--at", required=True)
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    folder, base = a.out or os.path.dirname(a.src) or ".", os.path.splitext(os.path.basename(a.src))[0]
    os.makedirs(folder, exist_ok=True)
    for i, q in enumerate(split(iso_schema.read(a.src), a.at), 1):
        f = os.path.join(folder, f"{base}_{i}.json")
        json.dump(q, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f)


if __name__ == "__main__":
    main()
