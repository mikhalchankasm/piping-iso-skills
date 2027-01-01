"""An orifice plate between two flanges: with a length it takes the place of pipe, without one it is only a symbol."""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import from_pcf
import iso_draw
import iso_parts
import iso_validate
import to_pcf
from iso_line import Line


def line(length=6, orifice=(), flange=(), **more):
    plate = {"type": "orifice", "at": 2203, "text": ["FE-101"], **({"len": length} if length else {}), **dict(orifice)}
    return {"dn": 100, "elbow": 150, "legend": False, **more, "legs": [
        {"from": "A", "to": "B", "go": "E", "len": 3600, "flow": 1, "items": [
            {"type": "flange", "at": 2174, "len": 52, "face": "b", **dict(flange)}, plate, {"type": "flange", "at": 2232, "len": 52, "face": "a"}]},
        {"from": "B", "to": "C", "go": "U", "len": 1500}], "ends": {"A": {"type": "open"}, "C": {"type": "open"}}}


def copy(d):
    return json.loads(json.dumps(d))


def cuts(d):
    return [r[1] for r in iso_parts.cuts(Line(copy(d)))]


def welds(d):
    return [row[-1] for row in Line(copy(d)).weld_list()]


def parts(d):
    return sorted(tuple(p) for p in iso_parts.collect(Line(copy(d))))


def back(d, tmp_path):
    f, notes = tmp_path / "line.pcf", []
    f.write_text(to_pcf.convert(copy(d), notes=notes), encoding="utf-8")
    doc, warn = from_pcf.convert(str(f))
    assert not iso_validate.check(copy(doc))[0]
    return doc, warn, notes


def types(d):
    return [it["type"] for g in d["legs"] for it in g.get("items", [])]


def test_no_pipe_and_no_welds_inside_the_plate():
    assert cuts(line()) == [2148, 1192, 1350]
    assert welds(line()) == ["2148", "2258", None, None]


def test_plate_without_flanges_cuts_the_pipe_like_any_other_part():
    d = line()
    d["legs"][0]["items"] = [{"type": "orifice", "at": 1000, "len": 200}]
    box = copy(d)
    box["legs"][0]["items"][0]["type"] = "box"
    assert cuts(d) == cuts(box) == [900, 2350, 1350] and welds(d) == welds(box)


def test_plate_without_length_leaves_the_pipe_whole():
    d = line()
    d["legs"][0]["items"] = [{"type": "orifice", "at": 1000}]
    assert cuts(d) == [3450, 1350]


@pytest.mark.parametrize("name", ["gost", "common"])
@pytest.mark.parametrize("more", [{}, {"specification": True}])
def test_sheet_has_only_the_welds_that_exist(name, more):
    s = iso_draw.Sheet(iso_draw.Iso(line(symbols=name, **more)))
    s.compose()
    assert len(s.weld_dots) == 4 and not s.check()
    g = s.iso.legs[0]
    a, b = (s.P(g, x) for x in g["items"][1]["s"])
    assert not any(min((p - a).dot(g["u"]), (q - a).dot(g["u"])) < (b - a).dot(g["u"]) - .01
                   and max((p - a).dot(g["u"]), (q - a).dot(g["u"])) > .01 for p, q in s.pipe_lines
                   if abs((p - a).dot([-g["u"][1], g["u"][0]])) < .01 and abs((q - a).dot([-g["u"][1], g["u"][0]])) < .01)


@pytest.mark.parametrize("more", [{}, {"orifice": {"pos": 5}, "flange": {"joint": [1, 2, 3], "gasket": 3}, "materials": [
    {"pos": 1, "text": "Flange DN100"}, {"pos": 2, "text": "Gasket"}, {"pos": 3, "text": "Studs", "bolts": {"dia": 16, "len": 120, "count": 8}},
    {"pos": 5, "text": "FE-101"}]}], ids=["plain", "joint"])
def test_pcf_keeps_the_type_and_the_lists(more, tmp_path):
    d = line(**more)
    doc, warn, _ = back(d, tmp_path)
    assert not warn and types(doc) == types(d)
    plate = doc["legs"][0]["items"][1]
    assert (plate["at"], plate["len"], plate["text"]) == (2203, 6, ["FE-101"])
    assert cuts(doc) == cuts(d) and len(welds(doc)) == len(welds(d)) and parts(doc) == parts(d)
    again, _, _ = back(doc, tmp_path)
    assert parts(again) == parts(d) and cuts(again) == cuts(d)


def test_exporter_names_the_part_it_leaves_out(tmp_path):
    doc, _, notes = back(line(0), tmp_path)
    assert "orifice" not in types(doc) and [n for n in notes if "no length" in n] == ["leg A-B: orifice at 2203 mm has no length, left out (field len)"]
    assert not any("no length" in n for n in back(line(), tmp_path)[2])


def test_marks_and_welds_are_not_reported(tmp_path):
    d = line()
    d["legs"][0]["items"] += [{"type": "mark", "at": 500, "text": ["x"]}, {"type": "weld", "at": 700}]
    assert not any("no length" in n for n in back(d, tmp_path)[2])
