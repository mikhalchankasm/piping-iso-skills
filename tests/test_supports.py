"""Support identification, drawing references and occurrence geometry."""
import copy
import csv
from pathlib import Path
import sys

import ezdxf
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import from_step
import iso_book
import iso_draw
import iso_lists
import iso_parts
import iso_validate


def example():
    return iso_draw.load(ROOT / "examples/books/references.json")


def table(file):
    with open(file, encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream, delimiter=";"))[1:]


def test_sheet_supports_keep_unique_tags_and_coordinates(tmp_path):
    d = {"dn": 50, "start": "B", "support_tags": True, "elbow": 76,
         "points": {"A": [0, 0, 100], "B": [1200, 1600, 100]},
         "dimensions": {"supports": "none", "rounding": {"step": 5}},
         "legs": [{"from": "A", "to": "B", "welds": [1000], "items": [
             {"type": "support", "at": 343.25, "kind": "bearing", "pos": [4, 4, 5],
              "member_ids": [12, 13, 14], "pipe_id": 3, "support_id": "SP-01"},
             {"type": "support", "at": 1750, "kind": "clamp", "dim": False}]}]}
    original = copy.deepcopy(d)
    report = iso_book.release(d, tmp_path / "run", ["W1"])
    assert d == original and report["supports"] == 2
    rows = table(tmp_path / "run_supports.csv")
    assert [(r[0], r[3], r[-1]) for r in rows] == [("SP-02", "1750", "1"), ("SP-01", "343.25", "2")]
    assert rows[1][4:7] == ["205.95", "274.6", "100"]
    assert rows[1][9] == "4 × 2, 5 × 1" and rows[1][12:14] == ["12, 13, 14", "3"]
    for i, row in enumerate(rows, 1):
        base = tmp_path / "run_sheets" / f"run-{i:02d}"
        local, = table(str(base) + "_supports.csv")
        assert row[4:] == local[4:] and row[0] == local[0]
        assert local[3] == ("750" if i == 1 else "343.25")
        msp = ezdxf.readfile(base.with_suffix(".dxf")).modelspace()
        assert row[0] in [e.dxf.text for e in msp.query("TEXT")]
        assert not msp.query('DIMENSION[layer=="ISO_DIM_SUPPORT"]')


def test_valve_and_flange_references():
    d = example()
    model = iso_draw.Iso(d)
    g, = model.legs
    assert g["support_span"] == [825, 3800]
    assert g["stops"] == [0, 825, 3800]
    sheet = iso_draw.Sheet(model)
    sheet.compose()
    assert np.allclose(sheet.P(g, 825), (sheet.P(g, 700) + sheet.P(g, 950)) / 2)
    dims = sheet.msp.query('DIMENSION[layer=="ISO_DIM_SUPPORT"]')
    assert [e.dxf.text for e in dims] == ["925", "1100", "950"]
    d["legs"][0]["items"][-1]["face"] = "a"
    assert iso_draw.Iso(d).legs[0]["support_span"] == [825, 3735]
    d["dimensions"] = {"detail": "overall"}
    assert iso_parts.cuts(iso_draw.Iso(d)) == iso_parts.cuts(model)
    assert not list(iso_draw.Iso(d).support_runs())
    d["legs"][0]["items"].pop()
    assert "no bounding flange_face" in iso_validate.check(d)[0][0]


def test_invalid_support_ids_and_references():
    d = example()
    d["legs"][0]["items"][2]["support_id"] = "Х-01"
    assert "support_id" in iso_validate.check(d)[0][0]
    for key in ("flanges", "valves"):
        d = example()
        d["dimensions"][key] = "invalid"
        assert key in iso_validate.check(d)[0][0]


def test_frame_contacts_and_offset_seat(monkeypatch):
    pytest.importorskip("OCP")
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    def pipe(y):
        axis = gp_Ax2(gp_Pnt(0, y, 100), gp_Dir(1, 0, 0))
        return BRepPrimAPI_MakeCylinder(axis, 20, 1000).Shape()

    def upright(y):
        return BRepPrimAPI_MakeBox(gp_Pnt(400, y, 0), 80, 10, 70).Shape()

    seat = BRepPrimAPI_MakeBox(gp_Pnt(400, -30, 70), 80, 140, 10).Shape()
    source = [("Pipe A", pipe(0), ()), ("Frame member", upright(-30), ("Rack",)),
              ("Frame member", upright(100), ("Rack",)), ("Frame member", seat, ("Rack",)),
              ("Frame member", upright(300), ("Rack",)), ("Pipe B", pipe(70), ())]
    monkeypatch.setattr(from_step, "read", lambda *args, **kwargs: source)
    d, warnings, _ = from_step.convert("test.step", occurrences=[1, 2, 3, 4, 5])
    support, = d["legs"][0]["items"]
    assert support["member_ids"] == [2, 3, 4] and support["pipe_id"] == 1
    assert support["at"] == 440 and support["kind"] == "bearing"
    assert any("restraint" in w for w in warnings)
    assert any("frame [5]" in w and "omitted" in w for w in warnings)
    ambiguous, warnings, _ = from_step.convert("test.step")
    assert not iso_draw.Iso(ambiguous).supports
    assert any("candidate pipes [1, 6]" in w for w in warnings)
    with pytest.raises(ValueError, match="occurrence"):
        from_step.convert("test.step", occurrences=[1, 7])
