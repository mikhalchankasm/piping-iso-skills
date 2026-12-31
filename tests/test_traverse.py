"""A frame is one assembly with several independent points of support."""
import copy
import csv
from pathlib import Path
import sys

import ezdxf
from pypdf import PdfReader
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import from_step
import iso_draw
import iso_traverse


def example():
    return iso_draw.load(ROOT / "examples/books/traverse.json")


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream, delimiter=";"))[1:]


def test_project_release(tmp_path):
    data = example()
    original = copy.deepcopy(data)
    report = iso_traverse.release(data, tmp_path / "rack")
    assert data == original and report["clean"] and not report["warnings"]
    assert report["contacts"] == 3
    assert len(PdfReader(tmp_path / "rack.pdf").pages) == 5
    steel = rows(tmp_path / "rack_steel.csv")
    assert [(r[1], r[-1]) for r in steel] == [("М1", "1"), ("М2", "2")]
    contacts = rows(tmp_path / "rack_contacts.csv")
    assert [r[2:4] for r in contacts] == [["Х-02", "2"], ["ОП-01", "1"], ["Х-01", "1"]]
    assert [r[7] for r in contacts] == ["270", "520", "490"]
    assert contacts[1][8:11] == ["3200", "790", "2479.5"]
    folder = tmp_path / "rack_sheets"
    parts = rows(folder / "rack-L01_parts.csv")
    assert [r[3] for r in parts if r[2] == "Хомут DN100"] == ["2"]
    assert len(rows(folder / "rack-L02_parts.csv")) == 1
    msp = ezdxf.readfile(folder / "rack-T01.dxf").modelspace()
    assert [d.dxf.text for d in msp.query("DIMENSION")] == ["270", "520", "490", "320", "1600"]
    second = ezdxf.readfile(folder / "rack-L01_sheets/rack-L01-02.dxf").modelspace()
    assert {"Х-02", "ТР-01"} <= {e.dxf.text for e in second.query("TEXT")}
    assert second.query('DIMENSION[layer=="ISO_DIM_SUPPORT"]')


def test_reverse_beam_and_hidden_dimensions():
    d = example()
    d["traverses"][0]["axis"].reverse()
    d["lines"][0]["dimensions"] = {"supports": "none", "rounding": {"step": 5}}
    _, frames, _ = iso_traverse.prepare(d)
    f = frames["ТР-01"]
    assert [p["station"] for p in f["contacts"]] == [320, 810, 1330]
    assert f["tail"] == 270


@pytest.mark.parametrize("case,reason", [
    ("raised", "misses"), ("outside", "outside"), ("overlap", "overlapping"),
    ("duplicate", "unique string ids"), ("unlinked", "at least two"), ("wrong", "invalid traverse"),
    ("missing", "outside diameter"), ("qty", "integer qty"), ("axis", "horizontal"),
    ("counts", "member_ids"), ("skew", "perpendicular")])
def test_reject_bad_contact(case, reason):
    d = example()
    frame, line = d["traverses"][0], d["lines"][1]
    item = line["legs"][0]["items"][0]
    if case == "raised":
        line["points"]["A"][2] += 2
    elif case == "outside":
        line["points"]["A"][1] = 1800
    elif case == "overlap":
        line["points"]["A"][1] = 280
    elif case == "duplicate":
        d["traverses"].append(frame)
    elif case == "unlinked":
        d["lines"] = [line]
    elif case == "wrong":
        item["traverse_id"] = "T-404"
    elif case == "missing":
        item.pop("od")
    elif case == "qty":
        frame["members"][0]["qty"] = 0
    elif case == "axis":
        frame["axis"][0][2] += 1
    elif case == "counts":
        frame["member_ids"] = [1, 2]
    elif case == "skew":
        line["legs"][0]["go"] = "NW"
    with pytest.raises(ValueError, match=reason):
        iso_traverse.prepare(d)


def make_step(path, gap=0):
    pytest.importorskip("OCP")
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    doc = TDocStd_Document(TCollection_ExtendedString("t"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    def add(name, solid):
        TDataStd_Name.Set_s(tool.AddShape(solid.Shape(), False), TCollection_ExtendedString(name))

    for i, (y, radius) in enumerate([(270, 54), (790, 79.5), (1280, 28.5)]):
        axis = gp_Ax2(gp_Pnt(0, y, 2400 + radius + (gap if i == 2 else 0)), gp_Dir(1, 0, 0))
        add(f"Pipe {i+1}", BRepPrimAPI_MakeCylinder(axis, radius, 5500))
    add("Frame member beam", BRepPrimAPI_MakeBox(gp_Pnt(3150, 0, 2300), 100, 1600, 100))
    for y in (0, 1500):
        add("Frame member post", BRepPrimAPI_MakeBox(gp_Pnt(3150, y, 0), 100, 100, 2300))
    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    writer.Transfer(doc)
    writer.Write(str(path))


def manifest():
    d = example()
    d["traverses"][0]["member_ids"] = [4, 5, 6]
    d["lines"] = [dict(id=line["id"], occurrences=[i]) for i, line in enumerate(d["lines"], 1)]
    return d


def test_step_shared_frame(tmp_path):
    path = str(tmp_path / "rack.step")
    make_step(path)
    data = from_step.convert_traverses(path, manifest())
    _, frames, _ = iso_traverse.prepare(data)
    frame = frames["ТР-01"]
    assert frame["member_ids"] == [4, 5, 6]
    assert [(p["pipe_id"], p["station"], p["od"]) for p in frame["contacts"]] == [
        (1, 270, 108), (2, 790, 159), (3, 1280, 57)]
    d = manifest()
    d["lines"][1]["occurrences"] = [1]
    with pytest.raises(ValueError, match="distinct STEP"):
        from_step.convert_traverses(path, d)
    d = manifest()
    d["traverses"][0]["axis"][1][1] += 10
    with pytest.raises(ValueError, match="continuous STEP face"):
        from_step.convert_traverses(path, d)
    make_step(path, gap=3)
    with pytest.raises(ValueError, match="verified contact"):
        from_step.convert_traverses(path, manifest())
