"""What has changed between two revisions of a line: parts, supports, dimensions, cuts, welds, quantities.

usage: python iso_compare.py old.json new.json [-o out] [--sheets old_check.json new_check.json] [--tol 0.5]
  --sheets   reports of the two issued books: adds sheet numbers and supports that went to another sheet
writes out/<new>_changes.csv and prints a summary

Node names, weld numbers and cut numbers mean nothing here: one new valve renumbers everything behind it. Parts are
paired in the order they stand along the pipe, by type, label, place and direction.
"""
import argparse
import csv
import json
import math
import os
import re
import sys
from collections import Counter
from typing import NamedTuple

import iso_parts
import iso_schema
import iso_validate
import numpy as np
from iso_line import Line, model_offset, unit

WORDS = {
    "en": {
        "head": ["Section", "Change", "Item", "Was", "Now", "Leg", "From leg start, mm", "Sheet"],
        "line": "Line", "parts": "Parts", "supports": "Supports", "dims": "Dimensions", "moves": "Moved together",
        "cuts": "Cuts", "welds": "Welds", "bill": "Quantities",
        "added": "added", "removed": "removed", "changed": "changed", "moved": "moved with the pipe", "along": "moved along the pipe",
        "number": "renumbered", "sheet": "other sheet", "end": "end", "weld": "weld", "piece": "cut", "leg": "leg",
        "field": "field", "shop": "shop", "yes": "yes", "no": "no", "none": "-", "count": "items", "to": "to", "pos": "position",
        "props": {"kind": "kind", "ends": "ends", "drive": "drive", "operator": "stem", "face": "face", "big": "large end", "neck": "neck",
                  "ecc": "eccentric", "flat": "flat side", "dn": "DN", "go": "direction", "branch": "branch", "text": "label", "len": "length",
                  "gasket": "gasket thickness", "od": "outside diameter", "size": "fitting size", "approx": "approximate", "type": "type",
                  "angle": "angle", "material": "material", "title": "title", "elbow": "elbow size", "tee": "tee size", "slope": "slope",
                  "insulated": "insulated", "traced": "traced", "flow": "flow", "traverse_id": "crossbeam", "offset_xyz": "axis offset",
                  "site": "made"}},
    "ru": {
        "head": ["Раздел", "Изменение", "Элемент", "Было", "Стало", "Участок", "От начала участка, мм", "Лист"],
        "line": "Линия", "parts": "Детали", "supports": "Опоры", "dims": "Размеры", "moves": "Общий сдвиг",
        "cuts": "Отрезки", "welds": "Швы", "bill": "Количество",
        "added": "добавлено", "removed": "убрано", "changed": "изменено", "moved": "сдвиг вместе с трубой", "along": "сдвиг вдоль трубы",
        "number": "другой номер", "sheet": "другой лист", "end": "конец", "weld": "шов", "piece": "отрезок", "leg": "участок",
        "field": "монтажный", "shop": "заводской", "yes": "да", "no": "нет", "none": "-", "count": "шт.", "to": "до", "pos": "позиция",
        "props": {"kind": "вид", "ends": "присоединение", "drive": "привод", "operator": "шток", "face": "торец", "big": "большой конец",
                  "neck": "воротник", "ecc": "эксцентрический", "flat": "плоская сторона", "dn": "DN", "go": "направление", "branch": "ответвление",
                  "text": "надпись", "len": "длина", "gasket": "толщина прокладки", "od": "наружный диаметр", "size": "вылет",
                  "approx": "приблизительно", "type": "тип", "angle": "угол", "material": "материал", "title": "название",
                  "elbow": "вылет отвода", "tee": "вылет тройника", "slope": "уклон", "insulated": "изоляция", "traced": "обогрев",
                  "flow": "поток", "traverse_id": "траверса", "offset_xyz": "смещение оси", "site": "выполнение"}}}
SECTIONS = "line", "parts", "supports", "dims", "moves", "cuts", "welds", "bill"
# What makes another part of it. Ends named a and b are turned to the way of the walk first.
PROPS = ("kind", "drive", "operator", "neck", "ecc", "flat", "dn", "go", "branch", "text", "len", "gasket", "od", "size",
         "traverse_id", "offset_xyz", "approx")
DEFAULT = {"neck": True, "ecc": False, "approx": False}
NEAR = 2000                                                  # elements in a line above which only one start is tried


class Row(NamedTuple):
    section: str
    change: str
    what: str
    was: str = ""
    now: str = ""
    leg: str = ""
    at: str = ""
    sheet: str = ""


class Element:
    """One thing met on the walk along the pipe: a fitting, an item, a weld or a piece of pipe."""

    def __init__(self, line, g, station, kind, forward, **more):
        self.g, self.station, self.type = g, station, kind
        self.xyz = line.model_point(g, station)
        self.go = unit(line.pts[g["b"]] - line.pts[g["a"]]) * (1 if forward else -1)
        self.near = station, g["L"] - station                # to both ends of the leg, in the way of the walk
        if not forward:
            self.near = self.near[::-1]
        self.dn = iso_parts.bore_at(g, station, line.d.get("dn"))
        self.tag = self.name = self.node = ""
        self.props, self.pos, self.length, self.own_size = {}, [], None, False
        self.rough = bool(g["g"].get("approx"))
        self.__dict__.update(more)


def plain(v):
    """Values that read the same are the same: 100 and 100.0, a list of one row and the row."""
    if isinstance(v, (list, tuple)):
        return tuple(plain(x) for x in v)
    return float(v) if type(v) in (int, float) else v


def positions(owner):
    pos = owner.get("joint") or owner.get("pos")
    return [str(p) for p in (pos if isinstance(pos, list) else [pos]) if p is not None]


def label(line, owner, pos=()):
    """Lettering of its own: the importers also print coordinates, sizes and the material, which are compared as such."""
    known = {str(m["pos"]): m.get("text") for m in line.d.get("materials", [])}
    listed = {known.get(p) for p in pos}
    return [t for t in owner.get("text") or [] if t not in listed and not re.fullmatch(r"[A-Z] -?[\d.]+|DN[\d.]+x[\d.]+", t)]


def item_props(line, it, forward):
    props = {k: plain(it[k]) if it.get(k) is not None else DEFAULT.get(k) for k in PROPS}
    props["len"] = props["len"] or None
    props["text"] = " / ".join(label(line, it, positions(it))) or None
    if it["type"] == "valve":
        ends = iso_parts.valve_ends(it)
        props["ends"] = ends if forward else ends[::-1]
    for k, default in (("face", None), ("big", "a" if it["type"] == "reducer" else None)):
        side = it.get(k, default)
        props[k] = None if side is None else "<" if (side == "a") == forward else ">"
    return props


def node_element(line, g, node, forward):
    """The elbow, tee or end at a node; None for a straight joint of two legs."""
    station = 0.0 if node == g["a"] else g["L"]
    own = line.d.get("nodes", {}).get(node, {})
    at = line.at[node]
    if len(at) > 2:
        kind, props = "tee", {}
    elif line.corner(node):
        (a, e), (b, f) = at
        c = unit(a["v"]).dot(unit(b["v"])) * (-1 if e == f else 1)
        kind, props = "elbow", {"angle": float(round(math.degrees(math.acos(max(-1., min(1., c))))))}
    elif len(at) == 1:
        end = line.ends.get(node, {})
        text = " / ".join(label(line, end))
        return Element(line, g, station, "end", forward, node=node, tag=text, name=text or node,
                       props={"type": end.get("type", "open"), "text": text or None})
    else:
        return None
    sizes = sorted(float(s) for s in (line.takeout(node, h) for h, _ in at) if s)
    props["size"] = tuple(sizes) if sizes and sizes[-1] - sizes[0] > .5 else sizes[0] if sizes else None
    return Element(line, g, station, kind, forward, node=node, name=node, props=props, pos=positions(own),
                   own_size=bool(own.get("size") or any(node in h["g"].get("takeouts", {}) for h, _ in at)))


def walk(line, start=None):
    """All elements in the order of a walk from `start`. Names of welds and cuts stay those of the line as issued."""
    order = Line({**line.d, "start": start}).route() if start else line.route()
    site = set(map(str, line.d.get("field_welds", [])))
    fixed = {it["support_id"] for g in line.d["legs"] for it in g.get("items", []) if it.get("support_id")}
    given = {i for i, g in enumerate(line.d["legs"]) if "pieces" in g}
    on_leg, seen, out = {}, set(), []
    for name, g, s in line.named_welds():
        if isinstance(s, str):
            size = line.takeout(g[s], g) or 0.0
            s = size if s == "a" else g["L"] - size
        on_leg.setdefault(g["i"], []).append((s, "weld", {"name": name, "props": {"site": name in site}}))
    for g in line.legs:
        rows = on_leg.setdefault(g["i"], [])
        for p in g["g"].get("pieces", []):
            length = p["cut"] if g["i"] in given and p.get("cut") else p["b"] - p["a"]
            rows.append(((p["a"] + p["b"]) / 2, "pipe", {"name": str(p["no"]), "length": float(length)}))
        for it in g["items"]:
            if it["type"] == "weld":
                continue
            tag = it["support_id"] if it.get("support_id") in fixed else (label(line, it, positions(it)) or [""])[0]
            name = it["support_id"] if it["type"] == "support" else tag
            rows.append((it["at"], it["type"], {"it": it, "tag": tag, "name": name, "pos": positions(it),
                                                "rough": bool(g["g"].get("approx") or it.get("approx"))}))

    def node(g, n, forward):
        if n not in seen:
            seen.add(n)
            found = node_element(line, g, n, forward)
            out.extend([found] if found else [])

    for h, n in order:
        g = line.legs[h["i"]]
        forward = n == g["a"]
        node(g, n, forward)
        for s, kind, more in sorted(on_leg[g["i"]], key=lambda r: r[0] if forward else -r[0]):
            it = more.pop("it", None)
            out.append(Element(line, g, s, kind, forward, **more, **({"props": item_props(line, it, forward)} if it else {})))
        node(g, g["b"] if forward else g["a"], forward)
    return out


# ---- which old element is which new one
def same_place(a, b, shift, tol):
    return bool(np.linalg.norm(b.xyz - a.xyz - shift) <= max(tol, 1.0))


def likeness(a, b, shift, tol):
    """More is better, None: never the same thing."""
    if a.type != b.type:
        return None
    here = same_place(a, b, shift, tol)
    local = any(abs(x - y) <= max(tol, 1.0) for x, y in zip(a.near, b.near))
    if a.tag and b.tag and a.tag != b.tag and not (here or local):
        return None                                          # HV-101 is gone and HV-205 is new
    score = 1 if a.type in ("pipe", "weld") else 4
    score += 5 * here + local + (2 if a.go.dot(b.go) > .99 else -2)
    score += 1 if a.dn == b.dn else -1
    if a.tag and a.tag == b.tag:
        score += 6
    if a.type == "pipe":
        score += 2 * (abs(a.length - b.length) <= tol)
    elif a.type != "weld":
        score += (1 if a.props.get("kind") == b.props.get("kind") else -1) + (a.pos == b.pos) + bool(a.node and a.node == b.node)
    return score if score > 0 else None


def align(old, new, shift, tol):
    """Longest common order with the highest likeness. (score, pairs of indexes)"""
    n, m = len(old), len(new)
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    take = [bytearray(m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        row, above, a = best[i], best[i - 1], old[i - 1]
        for j in range(1, m + 1):
            top = above[j] if above[j] >= row[j - 1] else row[j - 1]
            if a.type == new[j - 1].type:
                s = likeness(a, new[j - 1], shift, tol)
                if s is not None and above[j - 1] + s > top:
                    top = above[j - 1] + s
                    take[i][j] = 1
            row[j] = top
    pairs, i, j = [], n, m
    while i and j:
        if take[i][j]:
            i, j = i - 1, j - 1
            pairs.append((i, j))
        elif best[i - 1][j] >= best[i][j - 1]:
            i -= 1
        else:
            j -= 1
    return best[n][m], pairs[::-1]


def pair(one, two, tol):
    """(old elements, new elements, pairs of them, common shift of the coordinates)"""
    old = walk(one)
    zero = np.zeros(3)

    def try_all(shift):
        tips = [None]
        new = walk(two)
        found = [(*align(old, new, shift, tol), new)]
        if len(found[0][1]) < .9 * min(len(old), len(new)) and max(len(old), len(new)) < NEAR:
            first = two.route()[0][1]
            tips = [n for n, legs in two.at.items() if len(legs) == 1 and n != first][:8]
            for tip in tips:                                 # the other file may begin at another end
                new = walk(two, tip)
                found.append((*align(old, new, shift, tol), new))
        return max(found, key=lambda f: f[0])

    _, pairs, new = try_all(zero)
    shift = zero
    solid = [(old[i], new[j]) for i, j in pairs if old[i].type not in ("pipe", "weld")]
    if solid and not any(same_place(a, b, zero, tol) for a, b in solid):
        votes = Counter(tuple(np.round(b.xyz - a.xyz).tolist()) for a, b in solid)
        most = votes.most_common(1)[0][0]                    # another origin: nothing has kept its coordinates
        shift = next(b.xyz - a.xyz for a, b in solid if tuple(np.round(b.xyz - a.xyz).tolist()) == most)
        _, pairs, new = try_all(shift)
    # A branch may be walked in another order: the rest is found by label or by a place shifted like its neighbours.
    left_old, left_new = ({*range(len(x))} - {p[k] for p in pairs} for k, x in enumerate((old, new)))
    shifts = [shift]
    for i, j in pairs:
        d = new[j].xyz - old[i].xyz
        if all(np.linalg.norm(d - s) > 1 for s in shifts):
            shifts.append(d)

    def take(i, found):
        if len(found) == 1:
            pairs.append((i, found[0]))
            left_old.discard(i)
            left_new.discard(found[0])

    tags_old, tags_new = (Counter((e.type, e.tag) for e in x) for x in (old, new))
    for i in sorted(left_old):
        key = old[i].type, old[i].tag
        if key[1] and tags_old[key] == tags_new[key] == 1:
            take(i, [j for j in left_new if (new[j].type, new[j].tag) == key])
    for d in shifts:
        for i in sorted(left_old):
            a = old[i]
            take(i, [j for j in sorted(left_new) if new[j].type == a.type and same_place(a, new[j], d, tol)
                     and not (a.tag and new[j].tag and a.tag != new[j].tag and d is not shift)])
    return old, new, [(old[i], new[j]) for i, j in sorted(pairs)], shift


# ---- words
def num(v, rough=False):
    return ("~" if rough else "") + f"{round(float(v), 1) or 0:.1f}".rstrip("0").rstrip(".")


def letters(v, tol):
    """A vector in words: 'E 250 U 40'."""
    return " ".join(f"{names[int(x < 0)]} {num(abs(x))}" for names, x in zip(("EW", "NS", "UD"), v) if abs(x) > tol / 2) or "0"


class Report:
    def __init__(self, old, new, tol=.5, sheets=(None, None)):
        self.tol, self.ru = tol, new.get("lang") == "ru"
        self.w = WORDS["ru" if self.ru else "en"]
        self.one, self.two = Line(old), Line(new)
        self.notes, self.rows = [], []
        self.sheets = [self.where_on(s) for s in sheets]
        self.old, self.new, self.pairs, self.shift = pair(self.one, self.two, tol)
        self.comparable_cuts()
        self.twin = {id(a): b for a, b in self.pairs}
        self.back = {id(b): a for a, b in self.pairs}
        self.materials = [{str(m["pos"]): iso_parts.material_text(m, self.ru) for m in d.get("materials", [])} for d in (old, new)]
        self.line_rows()
        self.part_rows()
        self.support_rows()
        self.dimension_rows()
        self.move_rows()
        self.number_rows()
        self.bill_rows()
        self.remarks()

    # -- small helpers
    def add(self, section, change, what, was="", now="", e=None, sheet=""):
        leg, at = (f"{e.g['a']}-{e.g['b']}", num(e.station, e.rough)) if e else ("", "")
        self.rows.append(Row(section, change, what, str(was), str(now), leg, at, sheet))

    def call(self, e):
        """How an engineer calls it: 'valve HV-101', 'elbow B'."""
        if e.type in ("weld", "pipe"):
            kind = self.w["weld" if e.type == "weld" else "piece"]
        elif e.type == "end":
            kind = self.w["end"]
        else:
            kind = e.props.get("kind") if e.type == "valve" and e.props.get("kind") else e.type
            kind = iso_parts.RU.get(kind, kind) if self.ru else f"{kind} valve" if kind != e.type else kind
        name = e.name or (f"DN{e.dn:g}" if type(e.dn) in (int, float) else "")
        return f"{kind} {name}".strip()

    def say(self, v):
        if v is None or v == "" or v == ():
            return self.w["none"]
        if isinstance(v, bool):
            return self.w["yes" if v else "no"]
        if isinstance(v, tuple):
            return " / ".join(map(self.say, v))
        if isinstance(v, float):
            return f"{round(v, 4):g}" if abs(v) < 1 else num(v)
        return iso_parts.RU.get(v, v) if self.ru else str(v)

    def differ(self, a, b):
        if isinstance(a, float) and isinstance(b, float):
            return abs(a - b) > self.tol
        if isinstance(a, tuple) and isinstance(b, tuple) and len(a) == len(b):
            return any(self.differ(x, y) for x, y in zip(a, b))
        return a != b

    def where_on(self, report):
        """{('supports', 'SP-01'): '2'} from the check report of a book."""
        if not report:
            return {}
        if not isinstance(report.get("sheets"), list):
            raise ValueError("--sheets expects the *_check.json files of two issued books")
        found = {}
        for page in report["sheets"]:
            for what in ("supports", "welds", "cuts"):
                for name in page.get(what, []):
                    found.setdefault((what, str(name)), []).append(str(page["sheet"]))
        return {k: ", ".join(dict.fromkeys(v)) for k, v in found.items()}

    def comparable_cuts(self):
        """Without fitting sizes a file has no cuts and only some of its welds."""
        some = [any(e.type == "pipe" for e in x) for x in (self.old, self.new)]
        if some[0] != some[1]:
            self.notes.append("cuts and welds are not compared: " + ("the old" if some[1] else "the new")
                              + " description has no cut lengths (fitting sizes are missing)")
            self.old, self.new = ([e for e in x if e.type not in ("pipe", "weld")] for x in (self.old, self.new))
            self.pairs = [(a, b) for a, b in self.pairs if a.type not in ("pipe", "weld")]

    def only(self, *types, without=()):
        """(removed, added, pairs) of these types."""
        ok = (lambda e: e.type in types) if types else (lambda e: e.type not in without)
        return ([e for e in self.old if ok(e) and id(e) not in self.twin], [e for e in self.new if ok(e) and id(e) not in self.back],
                [(a, b) for a, b in self.pairs if ok(a)])

    def moved(self, a, b):
        return b.xyz - a.xyz - self.shift

    # -- sections
    def line_rows(self):
        one, two, names = self.one.d, self.two.d, self.w["props"]
        for k in ("title", "dn", "elbow", "tee"):
            a, b = plain(one.get(k)), plain(two.get(k))
            if a is not None and b is not None and self.differ(a, b):    # a converted file has them on its legs
                self.add("line", "changed", names[k], self.say(a), self.say(b))
        votes = {}
        for a, b in self.pairs:
            votes.setdefault(b.g["i"], Counter())[a.g["i"]] += 1
        for g in self.two.legs:
            if g["i"] not in votes:
                continue
            h = self.one.legs[votes[g["i"]].most_common(1)[0][0]]
            turn = 1 if (self.one.pts[h["b"]] - self.one.pts[h["a"]]).dot(self.two.pts[g["b"]] - self.two.pts[g["a"]]) >= 0 else -1
            for k, a, b in self.leg_props(h, g, turn):
                self.rows.append(Row("line", "changed", f"{self.w['leg']}: {names[k]}", self.say(a), self.say(b), f"{g['a']}-{g['b']}"))

    def leg_props(self, h, g, turn):
        """Differences of two legs as a whole. turn: -1 if they are described in opposite directions."""
        def bores(line, leg):
            return tuple(plain(iso_parts.bore_at(leg, s, line.d.get("dn"))) for s in (0, leg["L"]))
        a, b = bores(self.one, h), bores(self.two, g)[::turn]
        common = plain(self.one.d.get("dn")), plain(self.two.d.get("dn"))
        if a != b and (set(a), set(b)) != ({common[0]}, {common[1]}) and len(h["bores"]) == len(g["bores"]):
            yield "dn", *(x[0] if x[0] == x[1] else x for x in (a, b))
        for k in ("insulated", "traced", "approx"):
            if bool(h["g"].get(k)) != bool(g["g"].get(k)):
                yield k, bool(h["g"].get(k)), bool(g["g"].get(k))
        if h["g"].get("flow", 0) * g["g"].get("flow", 0) * turn < 0:
            yield "flow", *({1: f"{x} {self.w['to']} {y}", -1: f"{y} {self.w['to']} {x}"}[f] for x, y, f in (
                (h["a"], h["b"], h["g"]["flow"]), (g["a"], g["b"], g["g"]["flow"])))
        a, b = float(self.one.slope(h)), float(self.two.slope(g)) * turn
        if abs(a - b) >= .0005:
            yield "slope", a, b

    def part_changes(self, a, b):
        """(property, was, now) of one part. The material list is told apart from a mere new number in it."""
        for k in dict.fromkeys([*a.props, *b.props]):
            x, y = a.props.get(k), b.props.get(k)
            if k == "size" and a.type in ("elbow", "tee") and not (a.own_size or b.own_size):
                continue                                     # told once for the line
            if self.differ(x, y) and not (k == "approx" and a.rough == b.rough):
                yield k, self.say(x), self.say(y)
        p, q = (Counter(e.pos) if e.type == "support" else e.pos for e in (a, b))
        if p == q:
            return
        said = []
        for e, known in ((a, self.materials[0]), (b, self.materials[1])):
            said.append(" + ".join(f"{n} × {known.get(x, self.w['pos'] + ' ' + x)}" if n > 1 else known.get(x, self.w["pos"] + " " + x)
                                   for x, n in Counter(e.pos).items()))
        if said[0] != said[1] and not (said[0] and not said[1] and not self.materials[1]):
            yield "material", said[0] or self.w["none"], said[1] or self.w["none"]

    def part_rows(self):
        gone, fresh, pairs = self.only(without=("weld", "pipe", "support"))
        for change, rows in (("removed", gone), ("added", fresh)):
            for e in rows:
                self.add("parts", change, self.call(e), e=e)
        for a, b in pairs:
            for k, x, y in self.part_changes(a, b):
                self.add("parts", "changed", f"{self.call(b)}: {self.w['props'][k]}", x, y, b)

    def chain(self, line, elements, twin):
        """Matched fittings and parts of every leg in order, both end nodes included. twin: the same one in the other file."""
        at_node = {e.node: e for e in elements if e.node}
        legs = {g["i"]: [] for g in line.legs}
        for e in elements:
            if not e.node and e.type not in ("weld", "pipe", "support", "mark") and id(e) in twin:
                legs[e.g["i"]].append((e.station, e))
        for g in line.legs:
            for n, s in ((g["a"], 0.0), (g["b"], g["L"])):
                e = at_node.get(n)
                if e and id(e) in twin:
                    legs[g["i"]].append((s, e))
            legs[g["i"]].sort(key=lambda t: t[0])
        return legs

    def support_rows(self):
        gone, fresh, pairs = self.only("support")
        chain = self.chain(self.one, self.old, self.twin)
        old_sheet, new_sheet = self.sheets

        def xyz(e):
            return "; ".join(num(v, e.rough) for v in e.xyz)
        for change, rows, sheets in (("removed", gone, old_sheet), ("added", fresh, new_sheet)):
            for e in rows:
                place = {"was" if change == "removed" else "now": xyz(e)}
                self.add("supports", change, self.call(e), e=e, sheet=sheets.get(("supports", e.name), ""), **place)
        for a, b in pairs:
            was, now = old_sheet.get(("supports", a.name), ""), new_sheet.get(("supports", b.name), "")
            if np.linalg.norm(self.moved(a, b)) > self.tol:
                around = [e for s, e in chain[a.g["i"]] if s < a.station][-1:] + [e for s, e in chain[a.g["i"]] if s > a.station][:1]
                kept = [np.linalg.norm((b.xyz - self.twin[id(e)].xyz) - (a.xyz - e.xyz)) <= self.tol for e in around]
                self.add("supports", "moved" if any(kept) else "along", self.call(b), xyz(a), xyz(b), b, now)
            for k, x, y in self.part_changes(a, b):
                self.add("supports", "changed", f"{self.call(b)}: {self.w['props'][k]}", x, y, b, now)
            if a.name != b.name:
                self.add("supports", "number", self.call(b), a.name, b.name, b, now)
            if was and now and was != now:
                self.add("supports", "sheet", self.call(b), was, now, b, now)

    def dimension_rows(self):
        """Distances between neighbours that have both stayed: where the line really became longer or shorter."""
        known, found = set(), []
        for row in self.chain(self.one, self.old, self.twin).values():
            found += [(a, c, self.twin[id(a)], self.twin[id(c)]) for (_, a), (_, c) in zip(row, row[1:])]
        for row in self.chain(self.two, self.new, self.back).values():       # neighbours now, with a removed elbow between them
            found += [(self.back[id(b)], self.back[id(d)], b, d) for (_, b), (_, d) in zip(row, row[1:])]
        for a, c, b, d in found:
            if frozenset((id(a), id(c))) not in known:
                known.add(frozenset((id(a), id(c))))
                was, now = c.xyz - a.xyz, d.xyz - b.xyz
                if np.linalg.norm(now - was) <= self.tol:
                    continue
                if unit(was).dot(unit(now)) > .99999:
                    said = [num(np.linalg.norm(v), r) for v, r in ((was, a.rough or c.rough), (now, b.rough or d.rough))]
                else:
                    said = [letters(was, self.tol), letters(now, self.tol)]
                self.add("dims", "changed", f"{self.call(b)} {self.w['to']} {self.call(d)}", *said, d if not d.node else None)

    def move_rows(self):
        groups = []
        for a, b in self.only(without=("weld", "pipe", "support", "mark"))[2]:
            d = self.moved(a, b)
            if np.linalg.norm(d) <= self.tol:
                continue
            group = next((g for g in groups if np.linalg.norm(g[0] - d) <= 1), None)
            if group is None:
                groups.append(group := (d, []))
            group[1].append(b)
        for d, found in groups:
            names = [self.call(e) for e in found]
            what = names[0] if len(names) == 1 else f"{names[0]} ... {names[-1]} ({len(names)} {self.w['count']})"
            self.add("moves", "changed", what, now=letters(d, self.tol))

    def number_rows(self):
        for section, kind in (("cuts", "pipe"), ("welds", "weld")):
            gone, fresh, pairs = self.only(kind)
            old_sheet, new_sheet = self.sheets

            def length(e):
                return num(e.length, e.rough) if kind == "pipe" else ""
            for e in gone:
                self.add(section, "removed", self.call(e), length(e), e=e, sheet=old_sheet.get((section, e.name), ""))
            for e in fresh:
                self.add(section, "added", self.call(e), now=length(e), e=e, sheet=new_sheet.get((section, e.name), ""))
            for a, b in pairs:
                sheet = new_sheet.get((section, b.name), "")
                if kind == "pipe" and abs(a.length - b.length) > self.tol:
                    self.add(section, "changed", self.call(b), length(a), length(b), b, sheet)
                if kind == "weld" and a.props != b.props:
                    self.add(section, "changed", self.call(b), *(self.w["field" if e.props["site"] else "shop"] for e in (a, b)), b, sheet)
                if a.name != b.name:
                    self.add(section, "number", self.call(b), a.name, b.name, b, sheet)

    def bill_rows(self):
        lang = self.two.d.get("lang", "en")
        lists = [iso_parts.collect(Line({**d, "lang": lang})) for d in (self.one.d, self.two.d)]
        loose = [Counter((p.kind, p.text) for p in rows) for rows in lists]
        twice = {k for c in loose for k, n in c.items() if n > 1}

        def key(p):                                          # a new number of the same material is no change
            return (p.kind, p.text, p.pos if not p.text or (p.kind, p.text) in twice else "")
        one, two = ({key(p): p for p in rows} for rows in lists)
        for k in dict.fromkeys([*one, *two]):
            a, b = one.get(k), two.get(k)
            if not (a and b and a.qty == b.qty):
                p = b or a
                what = " ".join(x for x in (p.kind, p.text or (f"{self.w['pos']} {p.pos}" if p.pos else "")) if x)
                self.add("bill", "changed" if a and b else "added" if b else "removed", what, a.qty if a else "0", b.qty if b else "0")

    def remarks(self):
        if np.linalg.norm(self.shift) > self.tol:
            self.notes.append(f"the files have different origins, the new one is shifted by {letters(self.shift, self.tol)} mm; "
                              "this shift is left out of the comparison")
        places = any(r.section == "moves" or r.change in ("moved", "along") for r in self.rows)
        if places and not (self.one.d.get("points") and self.two.d.get("points")):
            self.notes.append("without model coordinates places are counted from the first node, not from the plant")
        for line, which in ((self.one, "old"), (self.two, "new")):
            if line.uncut and any(e.type == "pipe" for e in self.old):
                legs = dict.fromkeys(f"{g['a']}-{g['b']}" for g in line.uncut)
                self.notes.append(f"{which} description: cut lengths are unknown on {', '.join(legs)}")
        new_pos = {(p, q): None for a, b in self.pairs if len(a.pos) == len(b.pos) for p, q in zip(a.pos, b.pos)
                   if p != q and p in self.materials[0] and self.materials[0][p] == self.materials[1].get(q)}
        if new_pos:
            self.notes.append("positions of the same material have another number: " + ", ".join(f"{p} -> {q}" for p, q in new_pos))
        size = min(sum(e.type not in ("weld", "pipe") for e in x) for x in (self.old, self.new))
        # An end or an elbow is found in any pipe; only those that lead the same way say that it is this one.
        same = sum(a.type not in ("weld", "pipe") and a.go.dot(b.go) > .99 for a, b in self.pairs)
        if size and same < .5 * size:
            self.notes.append(f"only {same} of {size} parts were recognised in the other file: check that both describe the same line")
        for section, what in (("welds", "welds"), ("cuts", "cut pieces"), ("supports", "supports")):
            n = sum(r.section == section and r.change == "number" for r in self.rows)
            if n:
                self.notes.append(f"{what} with another number than before: {n}. Do not carry old records over by number")

    def text(self, limit=10):
        """Short form for the screen; the CSV has every row."""
        out = []
        for section in SECTIONS:
            rows = [r for r in self.rows if r.section == section]
            if not rows:
                continue
            out.append(f"{self.w[section]}:")
            shown = [r for r in rows if r.change != "number"]
            for r in shown[:limit]:
                values = f"{r.was or '0'} -> {r.now}" if r.was and r.now else r.was or r.now
                place = f" [{r.leg}{' ' + r.at if r.at else ''}]" if r.leg else ""
                out.append(f"  {self.w[r.change]}: {r.what}{place}" + (f": {values}" if values else ""))
            if len(shown) > limit:
                out.append(f"  + {len(shown) - limit}")
            if len(rows) > len(shown):
                out.append(f"  {self.w['number']}: {len(rows) - len(shown)}")
        return out

    def write(self, path):
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            out = csv.writer(f, delimiter=";")
            out.writerow(self.w["head"])
            for section in SECTIONS:
                out.writerows([self.w[r.section], self.w[r.change], *r[2:]] for r in self.rows if r.section == section)


def compare(old, new, tol=.5, sheets=(None, None)):
    return Report(old, new, tol, sheets)


def main():
    ap = argparse.ArgumentParser(description="changes between two revisions of iso.json")
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("-o", "--out", default="out")
    ap.add_argument("--sheets", nargs=2, metavar=("OLD_CHECK", "NEW_CHECK"), help="*_check.json of the two issued books")
    ap.add_argument("--tol", type=float, default=.5, help="smaller differences are not reported, mm (0.5)")
    a = ap.parse_args()
    if not (math.isfinite(a.tol) and a.tol > 0):
        ap.error("--tol must be a positive number of mm")
    lines = []
    for src in (a.old, a.new):
        data = iso_schema.load(src)
        if isinstance(data, dict) and "traverses" in data:
            ap.error(f"{src} is a project with crossbeams: compare its lines one by one")
        err, _ = iso_schema.check(data)
        if err:
            ap.error(f"{src}: " + "; ".join(err))
        wrong, _ = iso_validate.check(data)
        for e in wrong:
            print(f"warning: {src} does not pass the check, the comparison may mislead: {e}")
        lines.append(data)
    reports = [None, None]
    try:
        if a.sheets:
            reports = [json.load(open(p, encoding="utf-8-sig")) for p in a.sheets]
        report = compare(*lines, a.tol, reports)
    except (ValueError, OSError) as exc:
        ap.error(str(exc))
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, os.path.splitext(os.path.basename(a.new))[0] + "_changes.csv")
    report.write(path)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    for note in report.notes:
        print("note:", note)
    print(*(report.text() or ["No differences."]), sep="\n")
    print(f"{path}: {len(report.rows)} rows")


if __name__ == "__main__":
    main()
