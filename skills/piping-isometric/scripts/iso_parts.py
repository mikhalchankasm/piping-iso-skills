"""One component count for the sheet and the CSV, independent of the input source."""
import re
import math
from collections import Counter
from fractions import Fraction
from typing import NamedTuple

RU = {"support clamp": "хомут", "support bearing": "опора", "pipe": "труба", "elbow": "отвод", "tee": "тройник", "valve": "арматура", "flange": "фланец", "gasket": "прокладка", "bolt set": "комплект крепежа",
      "reducer": "переход", "support": "опора", "olet": "бобышка", "orifice": "диафрагма", "bellows": "компенсатор", "cap": "заглушка", "box": "деталь",
      "gate": "задвижка", "globe": "запорный клапан", "ball": "шаровой кран", "plug": "пробковый кран", "butterfly": "дисковый затвор", "check": "обратный клапан",
      "needle": "игольчатый клапан", "3way": "трёхходовой кран", "guide": "направляющая", "anchor": "неподвижная", "rest": "скользящая"}


# Insertion order is the order of sections on the sheet.
GROUPS = {
    "PIPE": ("Pipes", "Трубы"),
    "FITTINGS": ("Fittings", "Фитинги"),
    "VALVES": ("Valves", "Арматура"),
    "SUPPORTS": ("Supports", "Опоры"),
    "GASKETS": ("Gaskets", "Прокладки"),
    "FASTENERS": ("Fasteners", "Крепёж"),
    "OTHER": ("Other", "Прочее"),
}


def layer(kind):
    if kind in ("elbow", "tee", "flange", "cap", "reducer", "olet"):
        return "ISO_FITTINGS"
    return {"pipe": "ISO_PIPE", "valve": "ISO_VALVES", "support": "ISO_SUPPORTS",
            "gasket": "ISO_GASKETS", "bolt set": "ISO_FASTENERS"}.get(kind, "ISO_OTHER")


def item_kind(it, index=0):
    if it["type"] == "flange" or it["type"] == "mark" and it.get("joint"):     # a mark holds a joint without a flange
        return (it["type"], "gasket", "bolt set", it["type"])[min(index, 3)]
    return "box" if it["type"] == "mark" else it["type"]


def interrupts(it):
    """Does the part take the place of pipe? An orifice or a cap without a length is only a symbol on the pipe."""
    return it["type"] in ("valve", "reducer", "flange", "bellows", "box") or it["type"] in ("orifice", "cap") and bool(it.get("len"))


def valve_ends(it):
    ends = it.get("ends", "flanged")
    return tuple(ends) if isinstance(ends, list) else (ends, ends)


def valve_welds(g):
    return [s for it in g["items"] if it["type"] == "valve"
            for s, end in zip(it["s"], valve_ends(it)) if end == "bw"]


class Part(NamedTuple):
    pos: str
    kind: str
    text: str
    qty: str
    group: str
    layer: str


def bore_profile(g):
    """Ordered (station, upstream DN, downstream DN) in the leg's from-to direction."""
    profile = []
    for item in g["items"]:
        if item["type"] != "reducer" or "dn" not in item:
            continue
        pair = item["dn"]
        if (not isinstance(pair, list) or len(pair) != 2 or
                any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in pair)
                or pair[0] <= pair[1] or item.get("big", "a") not in ("a", "b")):
            raise ValueError(f"leg {g['a']}-{g['b']}: reducer needs dn [large, small] and big a or b")
        left, right = pair if item.get("big", "a") == "a" else reversed(pair)
        if profile and profile[-1][2] != left:
            raise ValueError(f"leg {g['a']}-{g['b']}: incompatible reducer bores {profile[-1][2]} and {left}")
        profile.append((item["at"], left, right))
    return profile


def bore_at(g, station, default=None):
    for at, left, right in g["bores"]:
        if station < at:
            return left
    return g["bores"][-1][2] if g["bores"] else g["g"].get("dn") or default


def piece_bore(iso, g, piece):
    return bore_at(g, (piece["a"] + piece["b"]) / 2, iso.d.get("dn", ""))


def cuts(iso):
    rows = [(p["no"], p.get("cut") or round(p["b"] - p["a"]), g["a"], g["b"], piece_bore(iso, g, p))
            for g in iso.legs for p in g["g"].get("pieces", [])]
    return sorted(rows) if all(isinstance(r[0], int) for r in rows) else rows


def pipe_pos(iso, g, piece=None, by_bore=None):
    """Material position of a pipe piece, or of all the pipe of a leg. by_bore: what pipe_positions() has found."""
    for owner, key in ((piece or {}, "pos"), (g["g"], "pipe_pos"), (iso.d, "pipe_pos")):
        if owner.get(key) is not None:
            return owner[key]
    return (by_bore or {}).get(piece_bore(iso, g, piece) if piece else g["g"].get("dn") or iso.d.get("dn", ""))


def material_text(m, ru=False):
    """Description of a material. Size and number of bolts are added unless the text has them already."""
    text, bolts = m.get("text") or m.get("code", ""), m.get("bolts") or {}
    dia, length, count = (bolts.get(k) for k in ("dia", "len", "count"))
    extra = []
    if dia:
        size = f"M{dia:g}" if float(dia).is_integer() else f'{Fraction(dia / 25.4).limit_denominator(16)}"'
        said = rf"(?<![\d.]){dia:g}\s*[x×хX]\s*{length:g}(?![\d.])" if length else rf"[MМ]\s*{dia:g}(?![\d.])"
        if not re.search(said, text, re.I):
            extra.append(size + (f"×{length:g}" if length else ""))
    if count and not re.search(rf"(?<!\d){count}\s*(pcs|шт)", text, re.I):
        extra.append(f"{count} {'шт.' if ru else 'pcs'}")
    return ", ".join([text] * bool(text) + extra)


def pipe_positions(iso):
    """Unambiguous material positions shared by pipe callouts and quantities."""
    known = {}
    for m in iso.d.get("materials", []):
        text = m.get("text") or m.get("code", "")
        if re.match(r"pipe|tube|труба", text, re.I):
            known[str(m["pos"])] = text
    sizes = {r[-1] for r in cuts(iso)} | {g["g"].get("dn") or iso.d.get("dn", "") for g in iso.legs}
    positions = {}
    for dn in sizes:
        matches = []
        for pos, text in known.items():
            explicit = re.search(r"(?:DN|ДУ)\s*(\d+)", text, re.I)
            if explicit and dn:
                if str(dn) == explicit[1]:
                    matches.append(pos)
            elif len(known) == len(sizes) == 1 or str(dn) in re.findall(r"\d+", text):
                matches.append(pos)
        if len(matches) == 1:
            positions[dn] = matches[0]
    return positions


def collect(iso):
    d = iso.d
    ru = d.get("lang") == "ru"
    spec = d.get("specification")
    materials = {str(m["pos"]): material_text(m, ru) for m in d.get("materials", [])}
    counts = Counter()
    for g in iso.legs:
        for it in g["items"]:
            if it["type"] == "weld" or it["type"] == "mark" and not it.get("joint") and it.get("pos") is None:
                continue
            pos = it.get("joint") or it.get("pos")
            # A shared bearing is a location. Only its local hardware belongs to this line.
            if it.get("traverse_id") and it["type"] == "support" and pos is None:
                continue
            for i, q in enumerate(pos if isinstance(pos, list) else [pos]):
                kind = item_kind(it, i)
                if kind == "mark" or q is None and kind in ("gasket", "bolt set"):      # null: the source does not list it
                    continue
                name = " ".join(x for x in (kind, it.get("kind")) if x)
                desc = materials.get(str(q)) or (" ".join(it.get("text") or []) if not i else "")
                counts[str(q) if q is not None else "", name, desc] += 1
    for k, connections in iso.at.items():
        node = d.get("nodes", {}).get(k, {})
        kind = "olet" if node.get("olet") else "elbow" if iso.corner(k) else "tee" if len(connections) > 2 else None
        if len(connections) == 1 and iso.ends.get(k, {}).get("type") == "cap":
            g, end = connections[0]
            if not any(it["type"] == "cap" and min(abs(s - end * g["L"]) for s in it["s"]) < 2 for it in g["items"]):
                kind = "cap"
        if kind:
            q = str(d.get("nodes", {}).get(k, {}).get("pos", ""))
            counts[q, kind, materials.get(q, "")] += 1

    # Explicit position accepts any naming convention. Keep the old text lookup for existing files.
    lengths, partial = Counter(), set()
    positions = pipe_positions(iso)
    uncut = {g["i"] for g in iso.uncut}
    for g in iso.legs:
        leg = g["g"]
        pieces = leg.get("pieces", [])
        for piece in pieces or [None]:
            dn = piece_bore(iso, g, piece) if piece else leg.get("dn") or d.get("dn", "")
            q = pipe_pos(iso, g, piece, positions)
            q = "" if q is None else q
            key = (str(q), "pipe", materials.get(str(q)) or (f"DN{dn}" if dn else ""))
            if piece:
                lengths[key] += piece.get("cut") or round(piece["b"] - piece["a"])
            elif spec:
                lengths[key] += 0
            if g["i"] in uncut or "pieces" not in leg or leg.get("approx") or leg.get("uncut"):
                partial.add(key)
    for key, mm in lengths.items():
        qty = f"{mm / 1000:g} {'м' if ru else 'm'}"
        if spec and key in partial:
            qty = qty + "*" if mm else "?"
        if mm or key in partial:
            counts[key] = qty

    rows = []
    for (q, kind, desc), qty in counts.items():
        ly = layer("bolt set" if kind == "bolt set" else kind.split()[0])
        group = GROUPS[ly[4:]][ru]
        if ru:
            kind = RU.get(kind) or ", ".join(RU.get(w, w) for w in kind.split())
        rows.append(Part(q, kind, desc, str(qty), group, ly))
    order = ["ISO_" + key for key in GROUPS]
    return sorted(rows, key=lambda p: (order.index(p.layer) if spec else 0, p.pos == "", p.pos.zfill(8), p.kind))
