"""The two sets of symbols: the one in common use and that of GOST 21.205-2016 / 2.784-96."""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import iso_book
import iso_compare
import iso_draw
import iso_line
import iso_parts
import iso_schema
import iso_symbols
import iso_words

GOST = json.loads((ROOT / "examples/gost.json").read_text(encoding="utf-8"))


def line(item, go="E", flow=1, **more):
    return {"dn": 100, "legend": False, "symbols": "gost", **more,
            "legs": [{"from": "A", "to": "B", "go": go, "len": 2000, "dim": False, **({"flow": flow} if flow else {}),
                      "items": [{"at": 1000, **item}]}], "ends": {"A": {"type": "open"}, "B": {"type": "open"}}}


def sheet(d):
    s = iso_draw.Sheet(iso_draw.Iso(d))
    s.compose()
    return s


def symbols(s):
    """Everything on the symbol layer without the flow arrow, which is a SOLID too."""
    return [e for e in s.msp if e.dxf.layer == "ISO_SYMBOL"]


def black_half(s):
    """Centre of the filled triangle of a check valve: the one SOLID with an outline of the same corners."""
    outlines = [{(round(x, 3), round(y, 3)) for x, y, *_ in e.get_points()} for e in symbols(s) if e.dxftype() == "LWPOLYLINE"]
    for e in symbols(s):
        if e.dxftype() == "SOLID":
            q = {(round(v.x, 3), round(v.y, 3)) for v in e.wcs_vertices()}
            if q in outlines:
                return [sum(c) / len(q) for c in zip(*q)]


@pytest.mark.parametrize("go", ["E", "N", "U", "W"])
@pytest.mark.parametrize("flow", [1, -1, None])
@pytest.mark.parametrize("name", ["gost", "common"])
def test_check_valve_is_black_on_the_side_of_its_set(go, flow, name):
    """GOST: from the white half to the black one. The common symbol has its inlet filled."""
    s = sheet(line({"type": "valve", "kind": "check", "len": 300}, go, flow, symbols=name))
    g = s.iso.legs[0]
    along = (black_half(s) - s.P(g, 1000)).dot(g["u"]) * (flow or 1)
    assert along > 1 if name == "gost" else along < -1


@pytest.mark.parametrize("kind", ["gate", "globe", "ball", "plug", "butterfly", "check", "needle", "3way"])
@pytest.mark.parametrize("ends", ["flanged", "bw", "sw", "threaded"])
@pytest.mark.parametrize("drive", [None, "actuator", "relief"])
def test_every_valve_is_drawn(kind, ends, drive):
    for go in "E", "U":
        assert not sheet(line({"type": "valve", "kind": kind, "ends": ends, "drive": drive, "len": 300}, go)).check()


def test_kinds_differ():
    """Needle is not in the standard and is drawn as a stop valve; all the others can be told apart."""
    seen = {}
    for kind in "gate", "globe", "ball", "plug", "butterfly", "check", "needle", "3way":
        s = sheet(line({"type": "valve", "kind": kind, "len": 300, "operator": ""}))
        seen.setdefault(tuple(sorted((e.dxftype(), len(e) if e.dxftype() == "LWPOLYLINE" else 0) for e in symbols(s))), []).append(kind)
    assert sorted(map(len, seen.values())) == [1] * 6 + [2] and ["globe", "needle"] in seen.values()


def test_reducer_points_to_the_small_end():
    for big, sign in ("a", 1), ("b", -1):
        for more in {}, {"ecc": True, "flat": "top"}, {"ecc": True, "flat": "bottom"}:
            s = sheet(line({"type": "reducer", "len": 102, "big": big, "dn": [100, 50], **more}, flow=None))
            g, = s.iso.legs
            q, = [[p[:2] for p in e.get_points()] for e in symbols(s) if e.dxftype() == "LWPOLYLINE"]
            tip = s.P(g, 1000 + sign * 51)
            assert len(q) == 3 and min(abs(tip - p).max() for p in q) < .01


def test_only_the_symbols_change():
    """Lengths, welds, cuts, lists and the notes other than the one about the standard stay as they are."""
    plain = {k: v for k, v in GOST.items() if k != "symbols"}
    a, b = sheet(plain), sheet(GOST)
    assert len(a.weld_dots) == len(b.weld_dots) == 19
    assert iso_parts.cuts(iso_line.Line(plain)) == iso_parts.cuts(iso_line.Line(GOST))
    assert sorted(d.dxf.text for d in a.msp.query("DIMENSION")) == sorted(d.dxf.text for d in b.msp.query("DIMENSION"))
    new = {t.dxf.text for t in b.msp.query("TEXT")} - {t.dxf.text for t in a.msp.query("TEXT")}
    assert new == {iso_words.WORDS["ru"]["gost"]}


def test_symbols_are_no_change_of_the_line():
    assert iso_compare.compare(GOST, {**GOST, "symbols": "common"}).rows == []


def test_every_sheet_of_a_book_has_the_set():
    d = json.loads((ROOT / "examples/books/header.json").read_text(encoding="utf-8"))
    for name in "gost", "common":
        pages, _ = iso_book.partition({**d, "symbols": name}, ["Ш5", "Ш9"])
        assert len(pages) > 1 and all(p["symbols"] == name for p in pages)


@pytest.mark.parametrize("name", ["gost", "common"])
def test_cap_is_drawn_once_and_the_pipe_stops_at_it(name):
    d = {"dn": 100, "symbols": name, "legend": False, "legs": [
        {"from": "A", "to": "B", "go": "E", "len": 2000, "items": [{"type": "cap", "at": 1968, "len": 64}]}],
        "ends": {"A": {"type": "open"}, "B": {"type": "cap"}}}
    s = sheet(d)
    g, = s.iso.legs
    u, start = g["u"], s.P(g, 1936)
    caps = [e for e in symbols(s) if e.dxftype() == ("LINE" if name == "gost" else "ELLIPSE")]
    assert len(caps) == 1
    for e in s.msp.query('LINE[layer=="ISO_PIPE"]'):
        assert max((p.x - start[0]) * u[0] + (p.y - start[1]) * u[1] for p in (e.dxf.start, e.dxf.end)) < .01


def test_orifice_squeezes_the_pipe():
    s = sheet(line({"type": "orifice"}, flow=None))
    assert sorted((e.dxftype(), len(e)) for e in symbols(s)) == [("LWPOLYLINE", 3)] * 2 and not s.check()


@pytest.mark.parametrize("name", ["gost", "common"])
def test_cap_given_only_as_an_end(name):
    d = line({"type": "mark", "text": ["x"]}, symbols=name)
    d["ends"]["B"] = {"type": "cap"}
    assert len([e for e in symbols(sheet(d)) if e.dxftype() == ("LINE" if name == "gost" else "ELLIPSE")]) == 1


def test_library_sheet(tmp_path):
    for lang in "en", "ru":
        for name in "common", "gost":
            iso_symbols.main(str(tmp_path), lang, name)
    assert {p.name for p in tmp_path.glob("*.dxf")} == {"library.dxf", "library_gost.dxf"}


def test_wrong_name_is_refused():
    assert iso_schema.check(GOST)[0] == []
    assert any("symbols" in e for e in iso_schema.check({**GOST, "symbols": "iso"})[0])
