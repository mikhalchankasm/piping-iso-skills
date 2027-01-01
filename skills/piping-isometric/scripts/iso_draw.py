"""iso.json -> clean machine-drawn piping isometric (DXF + PDF + PNG).

The drawing engine knows nothing about where the pipe came from: a STEP model, a PCF, a flat drawing,
a photo or a hand sketch is first described as iso.json (references/iso-json.md). This script lays the
pipe out not to scale, draws symbols, two-level dimension chains and labels, and places every label
where it touches nothing.

usage: python iso_draw.py line.json [-o out_dir]
"""
import argparse
import os

import iso_schema
from iso_layout import Iso
from iso_schema import load  # noqa: F401  used as iso_draw.load
from iso_sheet import Sheet


def draw(data, out):
    """Draw one sheet to out.dxf/.pdf/.png; returns a short report."""
    iso = Iso(data)
    sh = Sheet(iso, tuple(data["sheet"]) if data.get("sheet") else None)
    bad = sh.build(out)
    return {"legs": len(iso.legs), "labels": len(sh.labels), "welds": sh.n_welds, "crossing": iso.crossed,
            "touching": bad, "crowded": sum(1 for lb in sh.labels if lb["cost"] > 250), "weld_list": sh.weld_list, "remarks": sh.remarks}


def main():
    ap = argparse.ArgumentParser(description="Draw a piping isometric from iso.json")
    ap.add_argument("src")
    ap.add_argument("-o", "--out", default="out")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    out = os.path.join(a.out, os.path.splitext(os.path.basename(a.src))[0])
    r = draw(iso_schema.read(a.src), out)
    print(f"{out}.dxf/.pdf/.png: {r['legs']} legs, {r['labels']} labels, {r['welds']} welds, crossing pipes: {r['crossing']}, "
          f"texts touching something: {len(r['touching'])}, crowded labels: {r['crowded']}")


if __name__ == "__main__":
    main()
