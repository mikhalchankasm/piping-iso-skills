"""The fields of iso.json: names, types and choices. No geometry here, see iso_validate.py for that.

A misspelt field used to vanish without a word, and with it cut lengths or welds. Now a name close to a known one
is an error, any other unknown name is a warning. references/iso-json.md explains what the fields mean.
"""
import difflib
import json
import math
from pathlib import Path

VERSION = 1                                   # of the format; raise it when an old file would be read differently


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


# ---- kinds of values: (words for the message, test)
def one(*names):
    return "one of " + ", ".join(names), lambda v: isinstance(v, str) and v in names


def many(kind, count=None):
    words, test = kind
    return (f"a list of {count or ''} ".replace("  ", " ") + f"({words})",
            lambda v: isinstance(v, list) and (count is None or len(v) == count) and all(map(test, v)))


def either(*kinds):
    return " or ".join(words for words, _ in kinds), lambda v: any(test(v) for _, test in kinds)


NULL = "null", lambda v: v is None
NUM = "a number", number
SIZE = "a positive number", lambda v: number(v) and v > 0
LENGTH = "a number, zero or more", lambda v: number(v) and v >= 0
FLAG = "true or false", lambda v: isinstance(v, bool)
INT = "a whole number", lambda v: type(v) is int
STR = "a string", lambda v: isinstance(v, str)
OBJ = "an object", lambda v: isinstance(v, dict)
ANY = "anything", lambda v: True
NAME = "a number or a string", lambda v: type(v) is int or isinstance(v, str)
ROWS = "a list of strings", lambda v: isinstance(v, list) and all(isinstance(s, str) for s in v)
GO = "made of the letters E W N S U D", lambda v: isinstance(v, str) and v and not set(v.upper()) - set("EWNSUD")
XYZ = many(NUM, 3)
POS = either(NAME, many(NAME), NULL)
MAYBE = either(SIZE, NULL)                    # not given in the source

ENDS = "flanged", "bw", "sw", "threaded"
KINDS = {"valve": ("gate", "globe", "ball", "plug", "butterfly", "check", "needle", "3way"),
         "support": ("guide", "anchor", "rest", "clamp", "bearing")}
ITEMS = "valve", "reducer", "flange", "orifice", "bellows", "cap", "box", "support", "olet", "weld", "mark"
VIEW = one("up-right", "up-left", "down-right", "down-left")

LINE = {
    "version": INT, "title": STR, "source": STR, "lang": one("en", "ru"), "dn": MAYBE, "elbow": MAYBE, "tee": MAYBE,
    "points": OBJ, "legs": ("a list", lambda v: isinstance(v, list)), "nodes": OBJ, "ends": OBJ, "start": STR,
    "materials": many(OBJ), "pipe_pos": NAME, "notes": ROWS, "unsure": ROWS,
    "sheet": many(SIZE, 2), "side": LENGTH, "view": OBJ, "axes": OBJ, "legend": FLAG, "dot_grid": FLAG,
    "weld_prefix": STR, "weld_from": INT, "weld_names": many(NAME), "weld_numbers": FLAG,
    "specification": FLAG, "piece_label": one("length", "plain", "number"), "dimensions": OBJ, "support_tags": FLAG,
    "field_welds": many(NAME), "slope": one("decimal", "percent", "ratio", "none"), "skew": one("hatch", "none"),
    "crossing": one("rear", "none"), "symbols": one("common", "gost"),
    "book": OBJ, "reference_pipe_mm": LENGTH, "info": OBJ, "template": either(STR, OBJ),
    # written by the importers and by the book of sheets
    "id": STR, "sheet_number": INT, "sheet_label": STR, "sheets": INT, "line_title": STR, "line_positions": OBJ, "bill": OBJ,
    "import_warnings": ROWS, "source_items": ANY, "frame": ANY, "property_map": ANY}
LEG = {
    "from": STR, "to": STR, "go": GO, "len": SIZE, "read": many(NUM), "read_total": MAYBE, "approx": FLAG,
    "flow": ("1 or -1", lambda v: type(v) is int and v in (1, -1)), "dn": MAYBE, "insulated": FLAG, "traced": FLAG,
    "items": many(OBJ), "welds": many(NUM), "pieces": many(OBJ), "uncut": FLAG, "text": STR, "bare": many(STR),
    "pipe_pos": NAME, "dim": FLAG, "slope": NUM, "takeouts": OBJ, "origin_offset": XYZ,
    "support_span": many(either(STR, NUM), 2)}          # the names are checked with the geometry, iso_line.py
ITEM = {
    "type": one(*ITEMS), "at": NUM, "len": LENGTH, "kind": either(STR, NULL),
    "ends": either(one(*ENDS), many(one(*ENDS), 2)), "drive": one("actuator", "relief"), "operator": either(GO, NULL),
    "face": one("a", "b"), "neck": FLAG, "gap": NUM, "big": one("a", "b"), "ecc": FLAG, "flat": one("top", "bottom"),
    "dn": either(SIZE, many(SIZE, 2)), "go": GO, "branch": ROWS, "text": ROWS, "pos": POS, "joint": many(either(NAME, NULL)),
    "dim": FLAG, "approx": FLAG, "overlay": FLAG, "support_id": STR, "traverse_id": STR, "od": SIZE, "offset_xyz": XYZ,
    "gasket": SIZE, "size": LENGTH, "skey": STR, "basis": STR, "source_id": NAME, "pipe_id": NAME, "member_ids": many(INT)}
PIECE = {"no": NAME, "a": NUM, "b": NUM, "cut": NUM, "dn": MAYBE, "pos": NAME, "source_id": NAME}
NODE = {"pos": POS, "text": STR, "elev": either(NUM, NULL), "xyz": many(either(NUM, NULL), 3), "size": MAYBE, "dim": FLAG,
        "olet": FLAG, "source_id": NAME}
END = {"type": one("cont", "open", "cap"), "text": ROWS, "elev": NODE["elev"], "xyz": NODE["xyz"]}
MATERIAL = {"pos": NAME, "text": STR, "code": STR, "bolts": OBJ}
BOLTS = {"count": ("a whole number, one or more", lambda v: type(v) is int and v > 0), "dia": SIZE, "len": SIZE}      # of one joint
DIMENSIONS = {
    "text": one("inline", "above"), "detail": one("standard", "all", "composite", "overall"),
    "supports": one("chain", "baseline", "none"), "valves": one("standard", "center"), "flanges": one("standard", "face"),
    "elbows": FLAG, "tees": FLAG, "rounding": OBJ, "total": FLAG}
ROUNDING = {"step": ("a positive integer in mm", lambda v: type(v) is int and v > 0),
            "mode": one("nearest", "up", "balanced"), "highlight": FLAG}
BOOK = {"paper": one("A3", "A2", "A1", "A0"), "welds": many(NAME), "count": ("a whole number, at least two", lambda v: type(v) is int and v >= 2),
        "a0": FLAG, "cover": FLAG,
        "materials": one("sheet", "first"),                 # a list on every sheet, or one of the whole line on the first
        "numbering": one("line", "sheet")}                  # positions run through the line, or start from 1 on every sheet
BOX = many(NUM, 4)
UNDERLAY = {"file": STR, "size": many(SIZE, 2), "area": BOX, "bill": BOX, "reserved": many(BOX), "attributes": OBJ, "fields": many(OBJ)}
TEMPLATE = {k: either(STR, OBJ) for k in ("first", "next", "cover")}
FIELD = {"name": STR, "at": many(NUM, 2), "height": SIZE, "width": SIZE, "align": one("left", "center", "right")}
BILL = {"rows": many(many(STR, 6)), "title": STR, "more": STR, "see": STR}
PROJECT = {"version": INT, "lang": one("en", "ru"), "title": STR, "source": STR, "notes": ROWS, "traverses": many(OBJ), "lines": many(OBJ)}
TRAVERSE = {"id": STR, "axis": many(XYZ, 2), "members": many(OBJ), "member_ids": many(INT), "lines": many(STR)}
MEMBER = {"pos": NAME, "text": STR, "qty": INT}


def fields(d, known, where, err, warn, need=(), strict=False):
    """Compare one object with its table. where is the start of the message, such as 'leg 1 (A-B): '."""
    for k in need:
        if k not in d:
            err.append(f"{where}needs {k}")
    for k, v in d.items():
        if k in known:
            words, test = known[k]
            if not test(v):
                err.append(f"{where}{k} must be {words}, not {json.dumps(v, ensure_ascii=False, default=str)[:60]}")
            continue
        like = difflib.get_close_matches(k.lower(), known, 1, .75)
        if like and like[0] not in d:
            err.append(f"{where}unknown field {k}, did you mean {like[0]}?")
        elif strict:
            err.append(f"{where}unknown field {k}; known: {', '.join(known)}")
        else:
            warn.append(f"{where}unknown field {k} is not used")


def version(d, err):
    if type(d.get("version")) is int and not 1 <= d["version"] <= VERSION:
        err.append(f"version {d['version']} of iso.json is not supported, this copy reads {VERSION}: update the skill")


def item(it, where, start, err, warn):
    t = it.get("type")
    where += f"{t} at {it['at']:g}: " if isinstance(t, str) and number(it.get("at")) else "item: "
    fields(it, ITEM, where, err, warn, need=("type",))
    if "at" not in it:
        err.append(f"{where}needs at, mm from {start} to its middle")
    kind = it.get("kind")
    if isinstance(t, str) and t in KINDS and isinstance(kind, str) and kind and kind not in KINDS[t]:
        err.append(f"{where}unknown {t} kind {kind}; known: {', '.join(KINDS[t])}")
    if t in ("valve", "reducer", "flange", "bellows", "box") and not it.get("len"):
        warn.append(f"{where}has no len")


def underlay(t, where, err, warn, top=True):
    if not isinstance(t, dict):
        return
    if "file" in t or not top:
        fields(t, UNDERLAY, where + ".", err, warn, need=("file",), strict=True)
        for f in t["fields"] if isinstance(t.get("fields"), list) else ():
            if isinstance(f, dict):
                fields(f, FIELD, where + ".fields: ", err, warn, need=("name", "at"), strict=True)
        return
    fields(t, TEMPLATE, where + ".", err, warn, strict=True)
    if not {"first", "next"} & t.keys():
        err.append(f"{where} needs file, or first and next")
    for k in TEMPLATE:
        underlay(t.get(k), f"{where}.{k}", err, warn, top=False)


def check(d):
    """(errors, warnings) for one line. Without errors every value has the type the other scripts count on."""
    err, warn = [], []
    if not isinstance(d, dict):
        return ["iso.json must be an object"], []
    fields(d, LINE, "", err, warn)
    version(d, err)
    if not d.get("legs"):
        return [*err, "no legs"], warn

    def table(name, known, each, need=(), strict=False):
        """An object of objects ('nodes', 'ends')."""
        rows = d.get(name, {})
        for k, v in rows.items() if isinstance(rows, dict) else ():
            if isinstance(v, dict):
                fields(v, known, f"{each} {k}: ", err, warn, need, strict)
            else:
                err.append(f"{each} {k}: must be an object")

    table("nodes", NODE, "node")
    table("ends", END, "end")
    for name, known in (("dimensions", DIMENSIONS), ("book", BOOK)):
        if isinstance(d.get(name), dict):
            fields(d[name], known, name + ".", err, warn, strict=True)
    for k, v in d["info"].items() if isinstance(d.get("info"), dict) else ():
        if not (isinstance(v, str) or number(v)):
            err.append(f"info.{k} must be a string or a number")
    if isinstance(d.get("bill"), dict):
        fields(d["bill"], BILL, "bill.", err, warn, strict=True)
    underlay(d.get("template"), "template", err, warn)
    rounding = d["dimensions"].get("rounding") if isinstance(d.get("dimensions"), dict) else None
    if isinstance(rounding, dict):
        fields(rounding, ROUNDING, "dimensions.rounding.", err, warn, need=("step",), strict=True)
    for name, known in (("view", {"x": VIEW, "y": VIEW}), ("axes", {"x": STR, "y": STR, "z": STR})):
        if isinstance(d.get(name), dict):
            fields(d[name], known, name + ".", err, warn, strict=True)
    if isinstance(d.get("points"), dict):
        for k, v in d["points"].items():
            if not XYZ[1](v):
                err.append(f"point {k}: must be {XYZ[0]}")

    def rows(owner, name):
        found = owner.get(name)
        return [r for r in found if isinstance(r, dict)] if isinstance(found, list) else []

    for i, m in enumerate(rows(d, "materials"), 1):
        fields(m, MATERIAL, f"material {i}: ", err, warn, need=("pos",))
        if isinstance(m.get("bolts"), dict):
            fields(m["bolts"], BOLTS, f"material {i}: bolts.", err, warn, strict=True)
    for i, g in enumerate(d["legs"] if isinstance(d["legs"], list) else (), 1):
        if not isinstance(g, dict):
            err.append(f"leg {i}: must be an object")
            continue
        w = f"leg {i} ({g.get('from')}-{g.get('to')}): "
        fields(g, LEG, w, err, warn, need=("from", "to"))
        if "go" in g and "len" not in g:
            err.append(f"{w}go needs len, mm")
        for it in rows(g, "items"):
            item(it, w, g.get("from"), err, warn)
        for p in rows(g, "pieces"):
            fields(p, PIECE, f"{w}piece {p.get('no')}: ", err, warn, need=("no", "a", "b"))
        if isinstance(g.get("takeouts"), dict):
            for n, size in g["takeouts"].items():
                if not SIZE[1](size):
                    err.append(f"{w}takeouts.{n} must be {SIZE[0]}")
    return err, warn


def check_project(d):
    """The root of a project with shared crossbeams. Its lines are checked one by one with check()."""
    err, warn = [], []
    fields(d, PROJECT, "", err, warn)
    version(d, err)
    for t in d["traverses"] if isinstance(d.get("traverses"), list) else ():
        if isinstance(t, dict):
            fields(t, TRAVERSE, f"traverse {t.get('id')}: ", err, warn)
            for m in t["members"] if isinstance(t.get("members"), list) else ():
                if isinstance(m, dict):
                    fields(m, MEMBER, f"traverse {t.get('id')}, member {m.get('pos')}: ", err, warn)
    return err, warn


def load(src):
    with open(src, encoding="utf-8-sig") as f:
        d = json.load(f)
    if isinstance(d, dict):
        lines = d["lines"] if isinstance(d.get("lines"), list) else []
        for line in [d, *(x for x in lines if isinstance(x, dict))]:
            if "template" in line:
                line["template"] = beside(line["template"], Path(src).parent)
    return d


def beside(template, folder):
    """File names of a template count from the folder of the description."""
    if isinstance(template, str):
        return str((folder / template).resolve())
    if isinstance(template, dict):
        return {k: beside(v, folder) if k in ("file", "first", "next", "cover") else v for k, v in template.items()}
    return template


def read(src):
    """Load one line for a script that does not run the full check. Refuses a file it would misread."""
    d = load(src)
    err, _ = check(d)
    if err:
        raise SystemExit("\n".join(["ERROR:   " + e for e in err]))
    return d
