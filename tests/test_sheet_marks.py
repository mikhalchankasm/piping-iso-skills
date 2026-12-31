"""Weld dots, the legend and the order of dimension rows on the finished sheet."""
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import iso_book
import iso_draw
import iso_layout
import iso_paper
import sheet_dims

BOXES = "Номера в рамках"


def compose(d):
    sheet = iso_draw.Sheet(iso_draw.Iso(d), tuple(d.get("sheet", (420, 297))))
    sheet.compose()
    return sheet


def elbow(length, **leg):
    return {"dn": 100, "elbow": 150, "specification": True, "points": {"A": [0, 0, 0]},
            "legs": [{"from": "A", "to": "B", "go": "U", "len": length, **leg},
                     {"from": "B", "to": "C", "go": "E", "len": 2000}]}


def leg_pipe(sheet):
    """Length of the first leg drawn as pipe, not as a fitting."""
    a, b = sheet.pos["A"], sheet.pos["B"]
    total = 0
    for e in sheet.msp.query('LINE[layer=="ISO_PIPE"]'):
        p, q = (np.array([v.x, v.y]) for v in (e.dxf.start, e.dxf.end))
        if all(abs(np.linalg.norm(v - a) + np.linalg.norm(v - b) - np.linalg.norm(b - a)) < 1e-6 for v in (p, q)):
            total += np.linalg.norm(q - p)
    return total


def test_elbow_weld_at_the_end_of_a_leg_without_pipe():
    sheet = compose(elbow(150))
    assert np.allclose(sheet.weld_dots[0, "b"], sheet.pos["A"])
    assert leg_pipe(sheet) == 0
    assert np.isclose(np.linalg.norm(sheet.weld_dots[1, "a"] - sheet.pos["B"]), iso_layout.ELBOW)
    long = compose(elbow(900))
    assert np.isclose(np.linalg.norm(long.weld_dots[0, "b"] - long.pos["B"]), iso_layout.ELBOW)
    assert leg_pipe(long) > 0


def test_elbow_weld_on_the_flange_welded_to_it():
    sheet = compose(elbow(220, items=[{"type": "flange", "at": 35, "len": 70, "face": "a"}]))
    g = sheet.iso.legs[0]
    assert np.allclose(sheet.weld_dots[0, "b"], sheet.P(g, 70))
    assert leg_pipe(sheet) == 0


def test_transition_weld_is_drawn_at_the_transition():
    d = iso_draw.load(ROOT / "examples/books/header.json")
    pages, _ = iso_book.partition(d, ["Ш9"])
    sheet = compose(pages[1])
    station = next((g["i"], s) for name, g, s in sheet.iso.named_welds() if name == "Ш9")
    tip = next(n for n, e in sheet.iso.ends.items() if e["type"] == "cont")
    assert np.allclose(sheet.weld_dots[station], sheet.pos[tip])


def test_legend_explains_every_boxed_number():
    d = iso_draw.load(ROOT / "examples/books/header.json")
    for page in iso_book.partition(d, ["Ш2", "Ш4"])[0]:
        assert BOXES in " ".join(compose(page).notes())
    plain = {"dn": 80, "lang": "ru", "points": {"A": [0, 0, 0]}, "materials": [{"pos": 1, "text": "Труба DN80"}],
             "legs": [{"from": "A", "to": "B", "go": "E", "len": 2000}]}
    assert BOXES not in " ".join(compose(plain).notes())
    assert BOXES in " ".join(compose({**plain, "specification": True}).notes())


def rows(sheet, layer):
    """Both points on the pipe and the vector square to it, up to the dimension line, for every dimension."""
    for e in sheet.msp.query(f'DIMENSION[layer=="{layer}"]'):
        foot, at = np.array(e.dxf.defpoint2)[:2], np.array(e.dxf.defpoint)[:2]
        yield foot, np.array(e.dxf.defpoint3)[:2], at - foot


@pytest.mark.parametrize("mode", ["chain", "baseline"])
@pytest.mark.parametrize("name", ["sketch-spec-ru", "pump-discharge", "books/offset", "books/references"])
def test_overall_dimension_is_outside_the_support_row(name, mode):
    d = iso_draw.load(ROOT / f"examples/{name}.json")
    d["dimensions"] = {**d.get("dimensions", {}), "supports": mode}
    if mode == "baseline":
        for leg in d["legs"]:
            leg.pop("support_span", None)
    sheet = compose(d)
    supports = list(rows(sheet, "ISO_DIM_SUPPORT"))
    assert supports
    for a, b, v in rows(sheet, "ISO_DIM"):
        u = (b - a) / np.linalg.norm(b - a)
        for p, q, w in supports:
            across = [abs(u[0] * (x - a)[1] - u[1] * (x - a)[0]) for x in (p, q)]
            if max(across) < 1e-6 and v.dot(w) > 0.999 * np.linalg.norm(v) * np.linalg.norm(w):
                assert np.linalg.norm(v) >= np.linalg.norm(w) + sheet_dims.DIM_STEP * iso_paper.C30 - 1e-6
    assert not sheet.check()


def test_crowded_leg_keeps_its_rows_instead_of_overlapping():
    d = iso_draw.load(ROOT / "examples/pump-discharge.json")
    d["dimensions"] = {"supports": "baseline", "detail": "all"}
    assert not compose(d).check()
