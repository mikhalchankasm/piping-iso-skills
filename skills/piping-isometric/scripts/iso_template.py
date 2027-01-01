"""The user's own sheet (frame, title block, tables) as a DXF underlay: free area, reserved places, filled fields.

The DXF is drawn 1:1 in mm. Rectangles on three layers steer the drawing and are not printed:
  ISO_AREA      where the isometric may go         without it: inside the innermost frame
  ISO_RESERVED  places to keep clear               without it: everything already drawn inside the area
  ISO_BILL      the place of the parts list        without it: a column on the right
Fields: {title} in any text, or a block attribute with the tag TITLE. references/iso-json.md lists the names.

usage: python iso_template.py stamp.dxf [-o check.png]     shows what was found
"""
import argparse
import re
from functools import lru_cache
from pathlib import Path

import ezdxf
import iso_check
import numpy as np
from ezdxf import bbox, xref
from ezdxf.transform import translate
from iso_paper import tw

ZONES = {"ISO_AREA": "area", "ISO_RESERVED": "reserved", "ISO_BILL": "bill"}
FORMATS = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594), "A0": (1189, 841),
           "A4x3": (630, 297), "A4x4": (841, 297), "A3x3": (891, 420), "A3x4": (1189, 420),
           "ANSI B": (431.8, 279.4), "ANSI C": (558.8, 431.8), "ANSI D": (863.6, 558.8)}
FIELD = re.compile(r"\{([A-Za-z][\w .-]*)\}")
SKIP = "VIEWPORT"


def choose(template, kind="first"):
    """The template of one sheet. Without a special one the next kind down is used."""
    if not template:
        return None
    if isinstance(template, str):
        return {"file": template}
    if "file" in template:
        return template
    for name in {"cover": ("cover", "first", "next"), "next": ("next", "first")}.get(kind, ("first", "next")):
        if template.get(name):
            return choose(template[name])
    raise ValueError("template needs file, or first, next, cover")


def name_of(tag):
    return re.sub(r"[\s-]+", "_", tag.strip().lower())


def standard(w, h, tol=1.0):
    return next((n for n, (a, b) in FORMATS.items() if min(abs(w - a) + abs(h - b), abs(w - b) + abs(h - a)) <= 2 * tol), None)


def source(path):
    """(document, the layout that holds the sheet)."""
    path = Path(path)
    if path.suffix.lower() == ".dwg":
        raise ValueError(f"template {path.name}: save the DWG as DXF first")
    try:
        doc = ezdxf.readfile(path)
    except (OSError, ezdxf.DXFError) as exc:
        raise ValueError(f"template {path.name}: cannot be read ({exc})") from exc
    layouts = [doc.modelspace(), *(doc.paperspace(n) for n in doc.layout_names_in_taborder() if n != "Model")]
    layout = next((x for x in layouts if any(e.dxftype() != SKIP for e in x)), None)
    if layout is None:
        raise ValueError(f"template {path.name}: the drawing is empty")
    return doc, layout


def rectangle(e):
    box = bbox.extents([e])
    return (box.extmin.x, box.extmin.y, box.extmax.x, box.extmax.y) if box.has_data else None


def sheet_size(name, lo, hi, size):
    """(width, height, origin). A wrong unit or a sheet far from zero gives a readable refusal, not a tiny drawing."""
    w, h = hi - lo
    if size:
        W, H = size
        inside = lo[0] >= -1 and lo[1] >= -1 and hi[0] <= W + 1 and hi[1] <= H + 1
        if inside or w <= W + 1 and h <= H + 1:
            return W, H, np.zeros(2) if inside else lo
        raise ValueError(f"template {name}: drawn {w:.0f} x {h:.0f} mm, larger than its size {W:g} x {H:g}")
    if standard(w, h):
        a, b = FORMATS[standard(w, h)]
        return (a, b, lo) if w >= h else (b, a, lo)
    if min(lo) >= -1:                                             # only the inner frame is drawn, from the corner 0,0
        fits = [(a, b) for p in FORMATS.values() for a, b in (p, p[::-1])
                if hi[0] <= a and hi[1] <= b and a - w <= 45 and b - h <= 45]
        if fits:
            return *min(fits, key=lambda p: p[0] * p[1]), np.zeros(2)
    hint = next((f"; it looks like {what}" for k, what in ((25.4, "inches"), (1000, "metres"), (.001, "a scale of 1000:1"))
                 if standard(w * k, h * k)), "")
    raise ValueError(f"template {name}: {w:.4g} x {h:.4g} is no known sheet{hint}. Draw it 1:1 in mm with the corner in 0,0, or give size")


def clusters(texts, segs, area, cell=2.0):
    """Boxes around everything drawn inside the area, found on a coarse raster."""
    x0, y0, x1, y1 = area
    n, m = int((x1 - x0) // cell) + 1, int((y1 - y0) // cell) + 1
    grid = np.zeros((n, m), bool)

    def mark(p, q):
        k = max(int(np.linalg.norm(q - p) / cell * 2), 1)
        pts = p + (q - p) * np.linspace(0, 1, k + 1)[:, None]
        pts = pts[(pts[:, 0] > x0 + .3) & (pts[:, 0] < x1 - .3) & (pts[:, 1] > y0 + .3) & (pts[:, 1] < y1 - .3)]
        grid[((pts[:, 0] - x0) // cell).astype(int), ((pts[:, 1] - y0) // cell).astype(int)] = True
    for p, q in segs:
        mark(p, q)
    for _, box in texts:
        for p, q in zip(box, np.roll(box, -1, axis=0)):
            mark(p, q)
    boxes, todo = [], set(zip(*np.nonzero(grid)))
    while todo:
        stack = [todo.pop()]
        seen = list(stack)
        while stack:
            i, j = stack.pop()
            for c in ((i + a, j + b) for a in (-1, 0, 1) for b in (-1, 0, 1)):
                if c in todo:
                    todo.remove(c)
                    stack.append(c)
                    seen.append(c)
        lo, hi = np.min(seen, axis=0), np.max(seen, axis=0) + 1
        boxes.append([x0 + lo[0] * cell, y0 + lo[1] * cell, min(x0 + hi[0] * cell, x1), min(y0 + hi[1] * cell, y1)])
    merged = True
    while merged:                                                 # boxes that overlap are one obstacle
        merged = False
        for a in boxes:
            for b in boxes:
                if a is not b and a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]:
                    a[:] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    boxes.remove(b)
                    merged = True
                    break
            if merged:
                break
    return [tuple(map(float, b)) for b in boxes]


def free_box(area, zones):
    """The largest empty rectangle of the area."""
    x0, y0, x1, y1 = area
    xs = sorted({x0, x1, *(min(max(v, x0), x1) for z in zones for v in (z[0], z[2]))})
    ys = sorted({y0, y1, *(min(max(v, y0), y1) for z in zones for v in (z[1], z[3]))})
    best = (0, area)
    for i, a in enumerate(xs):
        for b in xs[i + 1:]:
            for j, c in enumerate(ys):
                for d in ys[j + 1:]:
                    size = (b - a) * (d - c)
                    if size > best[0] and not any(z[0] < b - 1e-6 and z[2] > a + 1e-6 and z[1] < d - 1e-6 and z[3] > c + 1e-6 for z in zones):
                        best = size, (a, c, b, d)
    return best[1]


@lru_cache(maxsize=16)
def study(path, stamp, size=None, explicit=None):
    """Everything about the file that does not depend on the line. stamp: its time, so that an edited file is read again."""
    name = Path(path).name
    doc, layout = source(path)
    found = {k: [] for k in ZONES.values()}
    names = set()
    for e in list(layout):
        kind = ZONES.get(e.dxf.layer.upper())
        if kind:
            box = rectangle(e)
            if box:
                found[kind].append(box)
            layout.delete_entity(e)
        elif e.dxftype() == SKIP:
            layout.delete_entity(e)
    for space in [layout, *doc.blocks]:
        for e in space.query("TEXT MTEXT INSERT ATTDEF"):
            if e.dxftype() == "INSERT":
                names.update(name_of(a.dxf.tag) for a in e.attribs)
            elif e.dxftype() == "ATTDEF":
                if space is layout:
                    names.add(name_of(e.dxf.tag))
            else:
                names.update(name_of(m) for m in FIELD.findall(e.text if e.dxftype() == "MTEXT" else e.dxf.text))
    texts, segs = iso_check.read(doc, layout, skip=())
    points = [p for s in segs for p in s] + [p for _, b in texts for p in b]
    if not points:
        raise ValueError(f"template {name}: no lines or texts found")
    # the paper size is a matter of lines: a text may hang over the edge
    lines = np.array([p for s in segs for p in s] or points)
    W, H, origin = sheet_size(name, lines.min(axis=0), lines.max(axis=0), size)
    segs = [(p - origin, q - origin) for p, q in segs]
    texts = [(s, b - origin) for s, b in texts]
    move = np.tile(origin, 2)
    zones = {k: [tuple(np.array(b) - move) for b in v] for k, v in found.items()}
    for k, v in dict(explicit or ()).items():
        zones[k] = [tuple(map(float, b)) for b in v]
    given = bool(zones["reserved"]) or explicit is not None and "reserved" in dict(explicit)
    if zones["area"]:
        area = max(zones["area"], key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    else:
        x0, y0, x1, y1 = 0., 0., W, H
        for p, q in segs:
            if abs(p[0] - q[0]) < .01 and abs(p[1] - q[1]) > .6 * H:
                x0, x1 = (max(x0, p[0]), x1) if p[0] < W / 2 else (x0, min(x1, p[0]))
            elif abs(p[1] - q[1]) < .01 and abs(p[0] - q[0]) > .6 * W:
                y0, y1 = (max(y0, p[1]), y1) if p[1] < H / 2 else (y0, min(y1, p[1]))
        area = x0, y0, x1, y1
    area = max(area[0], 0), max(area[1], 0), min(area[2], W), min(area[3], H)
    if min(area[2] - area[0], area[3] - area[1]) < 60:
        raise ValueError(f"template {name}: no room for a drawing, area {area}. Mark it with a rectangle on layer ISO_AREA")
    reserved = zones["reserved"] if given else clusters(texts, segs, area)
    reserved = [z for z in reserved if z[0] < area[2] and z[2] > area[0] and z[1] < area[3] and z[3] > area[1]]
    return dict(size=(W, H), origin=origin, area=tuple(map(float, area)), reserved=reserved, names=names,
                bill=zones["bill"][0] if zones["bill"] else None,
                uprights=[(p[0], min(p[1], q[1]), max(p[1], q[1])) for p, q in segs if abs(p[0] - q[0]) < .05])


class Template:
    def __init__(self, spec):
        self.spec, self.path = spec, spec["file"]
        try:
            stamp = Path(self.path).stat().st_mtime_ns
        except OSError as exc:
            raise ValueError(f"template {self.path}: no such file") from exc
        explicit = {k: tuple(map(tuple, [spec[k]] if k != "reserved" else spec[k])) for k in ZONES.values() if k in spec}
        info = study(self.path, stamp, tuple(spec["size"]) if spec.get("size") else None,
                     tuple(sorted(explicit.items())) if explicit else None)
        self.size, self.area, self.reserved, self.bill = info["size"], info["area"], info["reserved"], info["bill"]
        self.origin, self.uprights = info["origin"], info["uprights"]
        self.alias = {name_of(k): name_of(v) for k, v in spec.get("attributes", {}).items()}
        self.fields = {self.alias.get(n, n) for n in info["names"]} | {name_of(f["name"]) for f in spec.get("fields", [])}
        self.free = free_box(self.area, self.reserved + ([self.bill] if self.bill else []))

    def value(self, values, tag):
        tag = name_of(tag)
        return values.get(self.alias.get(tag, tag), "")

    def room(self, x, y, align):
        """Free width of the cell a text stands in."""
        left = max([u for u, a, b in self.uprights if a <= y <= b and u <= x + .1], default=0)
        right = min([u for u, a, b in self.uprights if a <= y <= b and u > x + .1], default=self.size[0])
        return {"left": right - x, "right": x - left}.get(align, 2 * min(x - left, right - x)) - 2

    def put(self, canvas, values):
        """Draw the underlay as one block, with the fields filled in. Returns what a human should look at."""
        doc, layout = source(self.path)
        notes = []

        def fit(text, x, y, h, align, was=1.0):
            wide = tw(text, h) * was
            have = self.room(x, y, align)
            if not text or wide <= have:
                return was
            factor = max(was * have / wide, .5)
            if was * have / wide < .5:
                notes.append(f"template: '{text}' is too long for its field")
            return factor

        def squeeze(e, text):
            """A long value is narrowed like in any CAD program."""
            align, p, _ = e.get_placement()
            side = "right" if "RIGHT" in align.name else "center" if "CENTER" in align.name or align.name == "MIDDLE" else "left"
            e.dxf.width = fit(text, p.x - self.origin[0], p.y - self.origin[1] + e.dxf.height / 2, e.dxf.height, side, e.dxf.get("width", 1))

        def fill(text):
            return FIELD.sub(lambda m: self.value(values, m[1]), text)
        for space in [layout, *doc.blocks]:
            for e in list(space.query("TEXT MTEXT INSERT ATTDEF")):
                kind = e.dxftype()
                if kind == "INSERT":
                    for a in e.attribs:
                        if self.alias.get(name_of(a.dxf.tag), name_of(a.dxf.tag)) in values:
                            a.dxf.text = self.value(values, a.dxf.tag)
                            squeeze(a, a.dxf.text)
                        elif FIELD.search(a.dxf.text):
                            a.dxf.text = fill(a.dxf.text)
                elif kind == "ATTDEF":
                    if space is layout:                          # a loose attribute definition shows its tag, not a value
                        text = self.value(values, e.dxf.tag)
                        t = layout.add_text(text, dxfattribs={k: e.dxf.get(k) for k in ("layer", "height", "rotation", "width", "style")
                                                              if e.dxf.hasattr(k)})
                        align, p, q = e.get_placement()
                        t.set_placement(p, q, align=align)
                        squeeze(t, text)
                        layout.delete_entity(e)
                elif kind == "MTEXT":
                    if FIELD.search(e.text):
                        e.text = fill(e.text)
                elif FIELD.search(e.dxf.text):
                    e.dxf.text = fill(e.dxf.text)
                    if space is layout:
                        squeeze(e, e.dxf.text)
        for e in list(layout):
            if e.dxf.layer.upper() in ZONES or e.dxftype() == SKIP:
                layout.delete_entity(e)
        translate(layout, (-self.origin[0], -self.origin[1], 0))
        block = canvas.doc.blocks.new("ISO_TEMPLATE")
        loader = xref.Loader(doc, canvas.doc)
        (loader.load_modelspace if layout.is_modelspace else loader.load_paperspace_layout_into)(
            *(() if layout.is_modelspace else (layout,)), target_layout=block)
        loader.execute()
        lost = len(layout) - len(block)
        if lost > 0:
            notes.append(f"template: {lost} objects could not be copied, compare the sheet with the original")
        canvas.msp.add_blockref(block.name, (0, 0), dxfattribs={"layer": "ISO_FRAME"})
        for f in self.spec.get("fields", []):
            text, h, align = self.value(values, f["name"]), f.get("height", 2.5), f.get("align", "left")
            t = canvas.text(f["at"], text, h, "ISO_FRAME", align="MIDDLE_" + align.upper())
            t.dxf.width = min(1, f["width"] / tw(text, h)) if f.get("width") and text else fit(text, *f["at"], h, align)
        return notes


def values(data, sheets=None):
    """Field name -> text. info holds whatever the user wants to see in the title block."""
    sheet = data.get("sheet", FORMATS["A3"])
    out = {"title": data.get("line_title", data.get("title", "")), "sheet": data.get("sheet_label", data.get("sheet_number", 1)),
           "sheets": sheets or data.get("sheets", 1), "format": standard(*sheet) or f"{sheet[0]:g}x{sheet[1]:g}",
           "dn": data.get("dn") or "", "source": data.get("source", "")}
    out.update({name_of(k): v for k, v in data.get("info", {}).items()})
    return {k: f"{v:g}" if isinstance(v, float) else str(v) for k, v in out.items()}


def main():
    ap = argparse.ArgumentParser(description="Show how a title block DXF will be used")
    ap.add_argument("src")
    ap.add_argument("-o", "--out", help="PNG with the zones marked")
    a = ap.parse_args()
    from iso_canvas import Canvas
    try:
        t = Template({"file": str(Path(a.src).resolve())})
        c = Canvas(t.size)
        t.put(c, {n: n.upper() for n in t.fields})
    except ValueError as exc:
        ap.error(str(exc))

    def show(box):
        return " .. ".join(f"{x:.0f},{y:.0f}" for x, y in (box[:2], box[2:]))
    print(f"sheet {t.size[0]:g} x {t.size[1]:g} mm ({standard(*t.size) or 'own size'})")
    print("drawing area:", show(t.area), "  largest free part:", show(t.free))
    for z in t.reserved:
        print("reserved:    ", show(z))
    if t.bill:
        print("parts list:  ", show(t.bill))
    print("fields:      ", ", ".join(sorted(t.fields)) or "none. Write {title} in a text to have it filled in")
    out = str(Path(a.out).with_suffix("")) if a.out else str(Path(a.src).with_suffix("")) + "_check"
    for box, lt in [(t.area, None), (t.free, "DASHED"), *((z, "DASHDOT") for z in t.reserved + ([t.bill] if t.bill else []))]:
        x0, y0, x1, y1 = box
        for p, q in zip(((x0, y0), (x1, y0), (x1, y1), (x0, y1)), ((x1, y0), (x1, y1), (x0, y1), (x0, y0))):
            c.line(p, q, "ISO_PIPE", lt=lt)
    c.render(out)
    print(out + ".png")


if __name__ == "__main__":
    main()
