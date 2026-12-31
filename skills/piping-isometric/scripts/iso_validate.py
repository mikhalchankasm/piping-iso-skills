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

from iso_draw import GO, SYM_LEN, WORDS, Iso, direction, load

KINDS = {"valve": {"gate", "globe", "ball", "plug", "butterfly", "check", "needle", "3way"},
         "support": {"guide", "anchor", "rest", "clamp", "bearing"}}


def distance(a, b, c, d):
    """Shortest distance between two segments in space."""
    u, v, w = b - a, d - c, a - c
    A, B, C, D, E = u.dot(u), u.dot(v), v.dot(v), u.dot(w), v.dot(w)
    n = A * C - B * B
    s = np.clip((B * E - C * D) / n, 0, 1) if n > 1e-9 * A * C else 0.0
    t = np.clip((B * s + E) / C, 0, 1)
    s = np.clip((B * t - D) / A, 0, 1)
    return float(np.linalg.norm(w + u * s - v * t))


def check(d, tol=2.0):
    err, warn = [], list(d.get("import_warnings", []))
    legs = d.get("legs")
    if not legs:
        return ["no legs"], []
    if d.get("lang", "en") not in WORDS:
        err.append(f"lang must be one of {list(WORDS)}")
    if "book" in d:
        book = d["book"]
        if not isinstance(book, dict):
            return ["book must be an object"], []
        if set(book) - {"paper", "welds", "count", "a0"}:
            err.append("unknown book setting")
        if book.get("paper", "A3") not in ("A3", "A2", "A1", "A0"):
            err.append("book.paper must be A3, A2, A1 or A0")
        if "count" in book and (type(book["count"]) is not int or book["count"] < 2):
            err.append("book.count must be at least two")
        if not isinstance(book.get("welds", []), list):
            err.append("book.welds must be a list")
        if not isinstance(book.get("a0", False), bool):
            err.append("book.a0 must be true or false")
    dims = d.get("dimensions", {})
    if not isinstance(dims, dict):
        return ["dimensions must be an object"], []
    for key, value in dims.items():
        if key in ("elbows", "tees"):
            if not isinstance(value, bool):
                err.append(f"dimensions.{key} must be true or false")
        elif key == "text":
            if value not in ("inline", "above"):
                err.append("dimensions.text must be inline or above")
        elif key in ("valves", "flanges"):
            choices = ("standard", "center") if key == "valves" else ("standard", "face")
            if value not in choices:
                err.append(f"dimensions.{key} must be {' or '.join(choices)}")
        elif key == "supports":
            if value not in ("chain", "baseline", "none"):
                err.append("dimensions.supports must be chain, baseline or none")
        elif key == "rounding":
            if not isinstance(value, dict):
                err.append("dimensions.rounding must be an object")
                continue
            if type(value.get("step")) is not int or value["step"] <= 0:
                err.append("dimensions.rounding.step must be a positive integer in mm")
            if value.get("mode", "nearest") not in ("nearest", "up", "balanced"):
                err.append("dimensions.rounding.mode must be nearest, up or balanced")
            if not isinstance(value.get("highlight", True), bool):
                err.append("dimensions.rounding.highlight must be true or false")
            for unknown in value.keys() - {"step", "mode", "highlight"}:
                err.append(f"unknown dimensions.rounding option {unknown}")
        elif key == "detail":
            if value not in ("standard", "all", "overall", "composite"):
                err.append("dimensions.detail must be standard, all, composite or overall")
        else:
            err.append(f"unknown dimensions option {key}")
    for flag in ("specification", "dot_grid", "support_tags"):
        if flag in d and not isinstance(d[flag], bool):
            err.append(f"{flag} must be true or false")
    if d.get("piece_label", "length") not in ("length", "plain", "number"):
        err.append("piece_label must be length, plain or number")
    known = set(d.get("points", {}))
    if not known:
        known.add(legs[0].get("from"))
    for i, g in enumerate(legs):
        w = f"leg {i + 1} ({g.get('from')}-{g.get('to')})"
        if not g.get("from") or not g.get("to"):
            err.append(f"{w}: needs from and to")
        elif g["from"] == g["to"]:
            err.append(f"{w}: starts and ends in the same node")
        if "go" in g and (not g["go"] or set(g["go"].upper()) - set(GO)):
            err.append(f"{w}: go is made of the letters E W N S U D")
        if "go" in g and not (isinstance(g.get("len"), (int, float)) and g["len"] > 0):
            err.append(f"{w}: go needs len, mm")
        if g.get("from") not in known:
            err.append(f"{w}: node {g.get('from')} is not reached by an earlier leg")
        if "go" not in g and g.get("to") not in known:
            err.append(f"{w}: give go and len, or both nodes in points")
        known.add(g.get("to"))
        for it in g.get("items", []):
            if it.get("type") not in SYM_LEN:
                err.append(f"{w}: unknown item type {it.get('type')}; known: {', '.join(SYM_LEN)}")
            elif it.get("kind") and it["type"] in KINDS and it["kind"] not in KINDS[it["type"]]:
                err.append(f"{w}: unknown {it['type']} kind {it['kind']}; known: {', '.join(sorted(KINDS[it['type']]))}")
            if not isinstance(it.get("at"), (int, float)):
                err.append(f"{w}: item {it.get('type')} needs at, mm from {g.get('from')} to its middle")
            if it.get("type") == "valve":
                ends = iso_parts.valve_ends(it)
                if len(ends) != 2 or any(e not in ("flanged", "bw", "sw", "threaded") for e in ends):
                    err.append(f"{w}: unsupported valve ends {it['ends']}")
            if it.get("type") == "flange" and it.get("face", "b") not in ("a", "b"):
                err.append(f"{w}: flange face must be a or b")
            if it.get("type") in ("valve", "reducer", "flange", "bellows", "box") and not it.get("len"):
                warn.append(f"{w}: {it['type']} has no len")
    if err:
        return err, warn

    try:
        iso = Iso(d)
    except ValueError as exc:
        return [str(exc)], warn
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
                                         for it in g["items"] if it["type"] in ("flange", "valve", "reducer", "box", "bellows")):
                err.append(f"leg {g['a']}-{g['b']}: fitting overlaps another part")
        w, G, L = f"leg {g['a']}-{g['b']}", g["g"], g["L"]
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
            dn = iso_parts.bore_at(g, (x + y) / 2, d.get("dn"))
            if dn and y - x < max(50, dn):
                warn.append(f"{w}: welds {y - x:.0f} mm apart, less than the bore (check against your code)")
        if any(x < -tol or x > L + tol for x in ws):
            err.append(f"{w}: a weld lies outside the leg")
    # elevations and coordinates given in the source against the computed route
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
    for w in sorted({f"{g['a']}-{g['b']}" for g in iso.uncut if not g["g"].get("approx") and any(len(iso.at[n]) > 2 and iso.takeout(n, g) is None for n in (g["a"], g["b"]))}):
        warn.append(f"leg {w}: no cut lengths, the tee size is not known (give tee)")
    if "reference_pipe_mm" in d:
        target = d["reference_pipe_mm"]
        if type(target) not in (int, float) or not math.isfinite(target) or target < 0:
            err.append("reference_pipe_mm must be a nonnegative length")
        else:
            actual = sum(row[1] for row in iso_parts.cuts(iso))
            if abs(actual - target) > 1e-6:
                warn.append(f"cut list {actual:g} mm vs reference {target:g} mm (delta {actual - target:+g} mm)")
    used = {str(q) for x in [*(it for g in iso.legs for it in g["items"]), *d.get("nodes", {}).values()] for k in ("pos", "joint")
            for q in (x.get(k) if isinstance(x.get(k), list) else [x.get(k)])}
    material_ids = set()
    pipe_sizes, pipe_ids = {}, set()
    for g in iso.legs:
        leg = g["g"]
        q = leg.get("pipe_pos", d.get("pipe_pos"))
        if q is None:
            continue
        q = str(q)
        pipe_ids.add(q)
        sizes = {iso_parts.piece_bore(iso, g, p) for p in leg.get("pieces", [])}
        if q in used:
            err.append(f"pipe_pos {q} also used by another component")
        for dn in sizes or [leg.get("dn") or d.get("dn")]:
            if dn and pipe_sizes.setdefault(q, dn) != dn:
                err.append(f"pipe_pos {q} refers to different diameters")
                break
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
    seen, todo = set(), [legs[0]["from"]]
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
    checks = sum(bool(g.get("read")) for g in legs) + sum(1 for e in info.values() if e.get("xyz") or e.get("elev") is not None)
    if not checks and not d.get("points"):
        warn.append("nothing to verify the dimensions with: add read, elev or xyz from the source")
    if len(legs) > 25 or math.fsum(len(g["items"]) for g in iso.legs) > 45:
        warn.append("a lot for one sheet: consider iso_split.py")
    return err, warn


def main():
    ap = argparse.ArgumentParser(description="Check iso.json before drawing")
    ap.add_argument("src")
    a = ap.parse_args()
    err, warn = check(load(a.src))
    for e in err:
        print("ERROR:  ", e)
    for w in warn:
        print("warning:", w)
    print(f"{a.src}: {len(err)} errors, {len(warn)} warnings")
    sys.exit(1 if err else 0)


if __name__ == "__main__":
    main()
