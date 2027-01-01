"""Check iso.json before drawing: structure, sums of dimensions, elevations, closing loops, overlapping parts.

The point is to catch a misread digit. Give the check something to work with: `read` (every dimension as
read), `elev` and `xyz` at nodes, `cut` of pipe pieces.
usage: python iso_validate.py line.json      exit code 1 on errors
"""
import argparse
import math
import sys

import numpy as np

import iso_parts
import iso_schema
from iso_dims import Dimensions
from iso_line import NO_PIPE, direction


def distance(a, b, c, d):
    """Shortest distance between two segments in space."""
    u, v, w = b - a, d - c, a - c
    A, B, C, D, E = u.dot(u), u.dot(v), v.dot(v), u.dot(w), v.dot(w)
    n = A * C - B * B
    s = np.clip((B * E - C * D) / n, 0, 1) if n > 1e-9 * A * C else 0.0
    t = np.clip((B * s + E) / C, 0, 1)
    s = np.clip((B * t - D) / A, 0, 1)
    return float(np.linalg.norm(w + u * s - v * t))


def reach(d, err):
    """Every leg must continue the ones before it."""
    legs = d["legs"]
    known = set(d.get("points", {})) or {legs[0]["from"]}
    for i, g in enumerate(legs):
        w = f"leg {i + 1} ({g['from']}-{g['to']})"
        if g["from"] == g["to"]:
            err.append(f"{w}: starts and ends in the same node")
        if g["from"] not in known:
            err.append(f"{w}: node {g['from']} is not reached by an earlier leg")
        if "go" not in g and g["to"] not in known:
            err.append(f"{w}: give go and len, or both nodes in points")
        for n in set(g.get("bare", [])) - {g["from"], g["to"]}:
            err.append(f"{w}: bare names {n}, which is not a node of this leg")
        known.add(g["to"])
    if d.get("start") and not any(d["start"] in (g["from"], g["to"]) for g in legs):
        err.append(f"start: no leg has the node {d['start']}")


def fittings(iso, tol, err, warn):
    for n, connections in iso.at.items():
        if iso.dimension_node(n):
            for g, _ in connections:
                size = iso.takeout(n, g)
                if not size:
                    warn.append(f"{n}: missing fitting size, face dimensions omitted")
                    break
                if size < 0 or size > g["L"] + tol:
                    err.append(f"{n}: fitting size outside leg")
    for g in iso.legs:
        if g["faces"]:
            left, right = g["faces"].get("a", 0), g["faces"].get("b", g["L"])
            if left > right + tol or any(it["s"][0] < left - tol or it["s"][1] > right + tol
                                         for it in g["items"] if it["type"] in ("flange", "valve", "reducer", "box", "bellows", "orifice")):
                err.append(f"leg {g['a']}-{g['b']}: fitting overlaps another part")


def lengths(iso, dn_line, tol, err, warn):
    """Every leg on its own: does it close, do its dimensions add up, do its parts and welds fit."""
    for g in iso.legs:
        w, G, L = f"leg {g['a']}-{g['b']}", g["g"], g["L"]
        taken = sum(iso.takeout(n, g) or 0 for n in (g["a"], g["b"]))
        if taken > L + NO_PIPE and not G.get("approx"):
            err.append(f"{w}: its elbows or tees take {taken:.0f} mm, but the leg is {L:.0f}")
        if "go" in G:
            miss = np.linalg.norm(iso.pts[g["b"]] - iso.pts[g["a"]] - direction(G["go"]) * G["len"])
            if miss > tol:
                err.append(f"{w}: does not close by {miss:.0f} mm: the length read ({G['len']:.0f} {G['go']}) contradicts the other way round")
        if G.get("read"):
            if G.get("read_total") and abs(sum(G["read"]) - G["read_total"]) > tol:
                warn.append(f"{w}: the source contradicts itself: {sum(G['read']):g} by parts, {G['read_total']:g} overall. Drawn {L:.0f}; printed under TO CONFIRM")
                if min(abs(L - sum(G["read"])), abs(L - G["read_total"])) > tol:
                    err.append(f"{w}: the leg is {L:.0f}, which is neither of the two")
            elif abs(sum(G["read"]) - L) > tol:
                err.append(f"{w}: dimensions read {' + '.join(f'{v:g}' for v in G['read'])} = {sum(G['read']):g}, but the leg is {L:.0f}")
        t, last = 0.0, None
        for it in g["items"]:
            a, b = it["at"] - it.get("len", 0) / 2, it["at"] + it.get("len", 0) / 2
            if a < -tol or b > L + tol:
                err.append(f"{w}: {it['type']} at {it['at']:g} sticks out of the leg (0..{L:.0f})")
            if it.get("len"):
                if last and a < t - tol:
                    err.append(f"{w}: {it['type']} at {it['at']:g} overlaps {last} by {t - a:.0f} mm")
                t, last = b, it["type"]
        for p in G.get("pieces", []):
            if p.get("cut") and "a" in p and abs(p["b"] - p["a"] - p["cut"]) > tol:
                err.append(f"{w}: pipe piece <{p['no']}> is cut to {p['cut']}, but its place is {p['b'] - p['a']:.0f} long")
        ws = set(G.get("welds", []))
        ws |= {s + k * iso.takeout(n, g) for n, s, k in ((g["a"], 0, 1), (g["b"], L, -1))
               if iso.corner(n) and iso.takeout(n, g)}
        ws.update(iso_parts.valve_welds(g))
        ws = [x for i, x in enumerate(sorted(ws)) if i == 0 or x - sorted(ws)[i - 1] > tol]
        for x, y in zip(ws, ws[1:]):
            dn = iso_parts.bore_at(g, (x + y) / 2, dn_line)
            if dn and y - x < max(50, dn):
                warn.append(f"{w}: welds {y - x:.0f} mm apart, less than the bore (check against your code)")
        if any(x < -tol or x > L + tol for x in ws):
            err.append(f"{w}: a weld lies outside the leg")


def source_levels(d, iso, tol, err):
    """Elevations and coordinates given in the source against the computed route. Returns what the source says per node."""
    ref, info = None, {**d.get("ends", {}), **{k: {**d.get("ends", {}).get(k, {}), **v} for k, v in d.get("nodes", {}).items()}}
    for n, e in info.items():
        if n not in iso.model_nodes:
            err.append(f"node {n} is described but no leg reaches it")
            continue
        given = e.get("xyz") or ([None, None, e["elev"]] if e.get("elev") is not None else None)
        if given is None:
            continue
        ref = ref or {}
        for k, v in enumerate(given):
            if v is None:
                continue
            if k in ref:
                n0, v0 = ref[k]
                want, have = v - v0, iso.model_nodes[n][k] - iso.model_nodes[n0][k]
                if abs(want - have) > tol:
                    err.append(f"{'XYZ'[k]} between {n0} and {n}: {want:+.0f} in the source, {have:+.0f} along the pipe")
            else:
                ref[k] = (n, v)
    return info


def collisions(d, iso, warn):
    """Pipes that would run through each other."""
    def spans(g):
        stops = sorted({0., g["L"], *(s for a, b, _ in g["offsets"] for s in (a, b))})
        points = [iso.model_point(g, s) for s in stops]
        return list(zip(points, points[1:]))
    segments = [spans(g) for g in iso.legs]
    for i, g in enumerate(iso.legs):                                  # pipes that would run through each other
        for h in iso.legs[i + 1:]:
            if not {g["a"], g["b"]} & {h["a"], h["b"]}:
                gap = min(distance(*one, *two) for one in segments[i] for two in segments[h["i"]])
                size = sum((x["g"].get("dn") or d.get("dn") or 25) / 2 for x in (g, h))
                if gap < size:
                    warn.append(f"legs {g['a']}-{g['b']} and {h['a']}-{h['b']} run through each other: misread direction or length?")


def quantities(d, iso, err, warn):
    """Cut lengths, material positions and piece numbers."""
    for w in sorted({f"{g['a']}-{g['b']}" for g in iso.uncut if not g["g"].get("approx") and any(len(iso.at[n]) > 2 and iso.takeout(n, g) is None for n in (g["a"], g["b"]))}):
        warn.append(f"leg {w}: no cut lengths, the tee size is not known (give tee)")
    if "reference_pipe_mm" in d:
        target = d["reference_pipe_mm"]
        actual = sum(row[1] for row in iso_parts.cuts(iso))
        if abs(actual - target) > 1e-6:
            warn.append(f"cut list {actual:g} mm vs reference {target:g} mm (delta {actual - target:+g} mm)")
    used = {str(q) for x in [*(it for g in iso.legs for it in g["items"]), *d.get("nodes", {}).values()] for k in ("pos", "joint")
            for q in (x.get(k) if isinstance(x.get(k), list) else [x.get(k)])}
    material_ids = set()
    pipe_sizes, pipe_ids, wrong = {}, set(), {}
    for g in iso.legs:
        for p in g["g"].get("pieces") or [None]:
            q = iso_parts.pipe_pos(iso, g, p)
            if q is None:
                continue
            q = str(q)
            pipe_ids.add(q)
            if q in used:
                wrong[f"pipe_pos {q} also used by another component"] = True
            dn = iso_parts.piece_bore(iso, g, p) if p else g["g"].get("dn") or d.get("dn")
            if dn and pipe_sizes.setdefault(q, dn) != dn:
                wrong[f"pipe_pos {q} refers to different diameters"] = True
    err += wrong
    used.update(pipe_ids)
    for m in d.get("materials", []):
        if str(m["pos"]) in material_ids:
            err.append(f"duplicate material position {m['pos']}")
        material_ids.add(str(m["pos"]))
        if str(m["pos"]) not in used and not m.get("text", "").lower().startswith(("pipe", "tube", "труба")):
            warn.append(f"materials: nothing on the sheet has position {m['pos']} ({m.get('text', '')})")
    for q in sorted(pipe_ids - material_ids):
        err.append(f"pipe_pos {q} missing from materials")
    if d.get("specification"):
        positions = [p.pos for p in iso_parts.collect(iso) if p.pos]
        if len(set(positions)) < len(positions):
            err.append("one material position refers to different parts, assign separate positions")
    if d.get("piece_label") == "number":
        numbers = [str(r[0]) for r in iso_parts.cuts(iso)]
        if not numbers:
            warn.append("no known cut lengths for the cut table")
        if len(set(numbers)) != len(numbers):
            err.append("duplicate piece numbers in cut table")


def drawn_straight(iso, warn):
    """A small deviation is drawn along the axis. A slope gets its mark; anything else must be said here."""
    for g in iso.legs:
        gone = np.where(g["v"] == 0, iso.pts[g["b"]] - iso.pts[g["a"]], 0)
        if iso.slope(g):
            gone[2] = 0
        if np.linalg.norm(gone) > max(5, .002 * g["L"]):
            warn.append(f"leg {g['a']}-{g['b']}: runs {np.linalg.norm(gone):.0f} mm off its axis, drawn straight")
        if abs(g["g"].get("slope", 0)) >= .2:
            warn.append(f"leg {g['a']}-{g['b']}: slope is a fraction, 0.003 for 3 mm in a metre")
        if "slope" in g["g"] and 2 in g["axes"]:
            warn.append(f"leg {g['a']}-{g['b']}: slope is given, but the leg is drawn inclined")


def field_welds(d, iso, err):
    names = {name for name, _, _ in iso.named_welds()}
    for name in map(str, d.get("field_welds", [])):
        if name not in names:
            err.append(f"field_welds: no weld {name}; known: {', '.join(list(sorted(names))[:12])}")


def connected(iso, warn):
    seen, todo = set(), [iso.legs[0]["a"]]
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo += [g["b"] if e == 0 else g["a"] for g, e in iso.at[n]]
    if len(seen) < len(iso.at):
        warn.append("the pipe is in separate pieces: " + ", ".join(sorted(set(iso.at) - seen)) + " not connected to the rest")
    for n, v in iso.at.items():
        if len(v) == 1 and n not in iso.ends:
            warn.append(f"free end {n} has no entry in ends (continuation, nozzle or open end?)")
        if len(v) > 3:
            warn.append(f"{len(v)} legs meet in {n}")


def check(d, tol=2.0):
    err, warn = iso_schema.check(d)
    if err:
        return err, warn
    warn += d.get("import_warnings", [])
    reach(d, err)
    if err:
        return err, warn
    try:
        iso = Dimensions(d)
    except ValueError as exc:
        return [str(exc)], warn
    fittings(iso, tol, err, warn)
    lengths(iso, d.get("dn"), tol, err, warn)
    info = source_levels(d, iso, tol, err)
    collisions(d, iso, warn)
    quantities(d, iso, err, warn)
    drawn_straight(iso, warn)
    field_welds(d, iso, err)
    connected(iso, warn)
    checks = sum(bool(g.get("read")) for g in d["legs"]) + sum(1 for e in info.values() if e.get("xyz") or e.get("elev") is not None)
    if not checks and not d.get("points"):
        warn.append("nothing to verify the dimensions with: add read, elev or xyz from the source")
    if len(d["legs"]) > 25 or math.fsum(len(g["items"]) for g in iso.legs) > 45:
        warn.append("a lot for one sheet: consider a book of sheets, iso_run.py --auto-sheets 2")
    return err, warn


def main():
    ap = argparse.ArgumentParser(description="Check iso.json before drawing")
    ap.add_argument("src")
    a = ap.parse_args()
    err, warn = check(iso_schema.load(a.src))
    for e in err:
        print("ERROR:  ", e)
    for w in warn:
        print("warning:", w)
    print(f"{a.src}: {len(err)} errors, {len(warn)} warnings")
    sys.exit(1 if err else 0)


if __name__ == "__main__":
    main()
