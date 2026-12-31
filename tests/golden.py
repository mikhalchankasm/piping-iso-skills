"""Snapshot of finished sheets: what a reader sees, taken from the DXF and CSV files and not from the code.

  python tests/golden.py             show how the examples differ from tests/golden/*.json
  python tests/golden.py --update    accept the present sheets; look at their PNG files first
"""
from collections import Counter, defaultdict
import contextlib
import csv
import io
import json
import math
from pathlib import Path
import sys
import tempfile
from unittest import mock

import ezdxf
from ezdxf import bbox
from ezdxf.fonts import fonts
import matplotlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import iso_canvas
import iso_paper
import iso_run

STORE = Path(__file__).parent / "golden"
EXAMPLES = {p.stem: p for p in sorted((ROOT / "examples").rglob("*.json"))}
FONT = "DejaVuSans.ttf"                       # comes with matplotlib; text widths decide the layout, so they must not vary
TABLES = "ISO_SPEC", "ISO_CUTS", "ISO_FRAME"   # their lines follow from their texts
NEAR = .5                                     # mm on paper; less is not a change
fonts.font_manager.scan_folder(Path(matplotlib.get_data_path()) / "fonts" / "ttf")


def blank(sheet, out):
    """Pictures are not compared; a book still needs a page to bind."""
    from pypdf import PdfWriter
    with PdfWriter() as w:
        w.add_blank_page(width=100, height=100)
        w.write(str(out) + ".pdf")


def issue(name, out):
    """Run the example as a user would, with a fixed font and without pictures."""
    argv = ["iso_run.py", str(EXAMPLES[name]), "-o", str(out)]
    iso_paper._font.clear()
    try:
        with mock.patch.object(iso_paper, "FONT", FONT), mock.patch.object(iso_canvas.Canvas, "render", blank), \
                mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
            iso_run.main()
    finally:
        iso_paper._font.clear()


def dimension_rows(msp):
    """Dimensions of each straight stretch, from the pipe outwards: [[layer, side, texts along the pipe], ...]."""
    runs = defaultdict(lambda: defaultdict(list))
    for d in msp.query("DIMENSION"):
        t = math.radians(round(d.dxf.angle, 3) % 180)
        u, n = (math.cos(t), math.sin(t)), (-math.sin(t), math.cos(t))
        along, off = (lambda p: p.x * u[0] + p.y * u[1]), (lambda p: p.x * n[0] + p.y * n[1])
        line, row = off(d.dxf.defpoint2), off(d.dxf.defpoint) - off(d.dxf.defpoint2)
        ends = sorted((along(d.dxf.defpoint2), along(d.dxf.defpoint3)))
        runs[round(math.degrees(t)), round(line)][row > 0, round(abs(row)), d.dxf.layer].append((ends[0], d.dxf.text))
    return sorted([[layer, "left" if side else "right", [text for _, text in sorted(row)]]
                   for (side, _, layer), row in sorted(rows.items(), key=lambda r: (r[0][0], r[0][1]))] for rows in runs.values())


def sheet(path):
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()

    def spot(p):
        return [round(p.x, 1), round(p.y, 1)]
    texts = [[e.dxf.layer, e.dxf.text, *spot(e.get_placement()[1])] for e in msp.query("TEXT")]
    return {"dimensions": dimension_rows(msp), "texts": sorted(texts),
            "welds": sorted(spot(e.dxf.center) for e in msp.query('CIRCLE[layer=="ISO_WELD"]')),
            "shapes": sorted([e.dxf.layer, e.dxftype(), *spot(box.extmin), *spot(box.extmax)]
                             for e in msp.query("LINE LWPOLYLINE CIRCLE ELLIPSE SOLID") if e.dxf.layer not in ("ISO_WELD", *TABLES)
                             for box in [bbox.extents([e])])}


def snapshot(name):
    with tempfile.TemporaryDirectory() as tmp:
        issue(name, tmp)
        found = {"sheets": {}, "lists": {}}
        for f in sorted(Path(tmp).rglob("*")):
            if f.suffix == ".dxf":
                found["sheets"][f.stem] = sheet(f)
            elif f.suffix == ".csv":
                with open(f, encoding="utf-8-sig", newline="") as stream:
                    found["lists"][f.stem] = list(csv.reader(stream, delimiter=";"))
    return found


def moved(old, new, what):
    """Match equal things by place. A row is its words, then its coordinates."""
    def split(row):
        return " ".join(v for v in row if isinstance(v, str)), [v for v in row if not isinstance(v, str)]
    out, left = [], [split(r) for r in new]
    for label, at in map(split, old):
        same = [r for r in left if r[0] == label]
        best = min(same, key=lambda r: math.dist(r[1], at), default=None)
        if best is None:
            out.append(f"{what} gone: {label or at}")
            continue
        left.remove(best)
        if math.dist(best[1], at) > NEAR:
            out.append(f"{what} moved {math.dist(best[1], at):.1f} mm: {label} {at} -> {best[1]}")
    return out + [f"{what} new: {label or at}" for label, at in left]


def differences(old, new):
    """Readable list, empty when nothing a reader would notice has changed."""
    out = []
    for part in ("sheets", "lists"):
        out += [f"{part[:-1]} {n}: only in the {'old' if n in old[part] else 'new'} set" for n in sorted(old[part].keys() ^ new[part].keys())]
    for n in sorted(old["lists"].keys() & new["lists"].keys()):
        a, b = (Counter(map(tuple, x["lists"][n])) for x in (old, new))
        out += [f"{n}.csv, line gone: {'; '.join(r)}" for r in (a - b).elements()] + [f"{n}.csv, line new: {'; '.join(r)}" for r in (b - a).elements()]
        if a == b and old["lists"][n] != new["lists"][n]:
            out.append(f"{n}.csv: the order of the lines has changed")
    for n in sorted(old["sheets"].keys() & new["sheets"].keys()):
        a, b = old["sheets"][n], new["sheets"][n]
        out += [f"{n}, dimensions gone: {r}" for r in a["dimensions"] if r not in b["dimensions"]]
        out += [f"{n}, dimensions new: {r}" for r in b["dimensions"] if r not in a["dimensions"]]
        for what, key in (("text", "texts"), ("weld dot", "welds"), ("shape", "shapes")):
            out += [f"{n}, {r}" for r in moved(a[key], b[key], what)]
    return out


def load(name):
    return json.loads((STORE / f"{name}.json").read_text(encoding="utf-8"))


def dump(found):
    """JSON with one text, dot or row on a line, so that a review shows what has changed."""
    def rows(v, pad):
        return "[" + ",".join(f"\n{pad} " + json.dumps(r, ensure_ascii=False) for r in v) + "]"
    sheets = ",\n".join(f"  {json.dumps(n)}: {{\n" + ",\n".join(f"   {json.dumps(k)}: {rows(v, '   ')}" for k, v in s.items()) + "}"
                        for n, s in found["sheets"].items())
    lists = ",\n".join(f"  {json.dumps(n)}: {rows(v, '  ')}" for n, v in found["lists"].items())
    return f'{{"sheets": {{\n{sheets}}},\n "lists": {{\n{lists}}}}}\n'


def main():
    for name in EXAMPLES:
        found = snapshot(name)
        file = STORE / f"{name}.json"
        diff = differences(load(name), found) if file.exists() else ["no snapshot yet"]
        print(f"{name}: {len(diff)} differences", *diff, sep="\n   ")
        if diff and "--update" in sys.argv:
            STORE.mkdir(exist_ok=True)
            file.write_text(dump(found), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
