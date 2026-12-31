"""Book-level checks use synthetic routes only."""
import copy
import csv
import json
from pathlib import Path
import sys

import ezdxf
import pytest
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import iso_book
import iso_draw
import iso_line
import iso_paper
import iso_parts


def header():
    return iso_draw.load(ROOT / "examples/books/header.json")


def test_named_transitions(tmp_path):
    d = header()
    original = copy.deepcopy(d)
    check = iso_book.release(d, tmp_path / "line", ["Ш4", "Ш2"])
    assert d == original
    assert check["clean"] and (check["welds"], check["cuts"]) == (10, 7)
    assert len(check["alternatives"]) == 1 and check["alternatives"][0]["selected"]
    assert all(r["margins"] and "extensions_mm" in r and "leaders_mm" in r for r in check["sheets"])
    assert [r["sheets"] for r in check["transitions"]] == [[1, 2], [2, 3]]
    book = PdfReader(tmp_path / "line.pdf")
    assert len(book.pages) == len(book.outline) == 3
    assert all(float(p.mediabox.width) * 25.4 / 72 == pytest.approx(420) for p in book.pages)
    folder = tmp_path / "line_sheets"
    for link in check["transitions"]:
        for i in link["sheets"]:
            doc = ezdxf.readfile(folder / f"line-{i:02d}.dxf")
            page = iso_draw.load(folder / f"line-{i:02d}.json")
            text = page["ends"][link["node"]]["text"]
            assert page["points"][link["node"]] == link["xyz"]
            assert set(text) <= {e.dxf.text for e in doc.modelspace().query("TEXT")}
    with open(tmp_path / "line_welds.csv", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f, delimiter=";"))[1:]
    assert [r[0] for r in rows] == [f"Ш{i}" for i in range(1, 11)]
    assert rows[1][-1] == "1" and rows[3][-1] == "2"
    middle = iso_draw.load(folder / "line-02.json")
    assert middle["legs"][0]["read"] == [774, 1150, 1000]
    assert [x["at"] for x in middle["legs"][0]["items"]] == [774, 1924]


@pytest.mark.parametrize("reverse", [True, False])
def test_two_breaks_same_leg(reverse):
    d = {"start": "B" if reverse else "A", "elbow": 50, "weld_names": ["X", "Y"],
         "legs": [{"from": "A", "to": "B", "go": "E", "len": 2000, "welds": [400, 1400],
                   "items": [{"type": "support", "at": 600}, {"type": "mark", "at": 1750}]}]}
    pages, links = iso_book.partition(d, ["X", "Y"])
    assert pages[1]["legs"][0]["items"][0]["at"] == 200
    assert pages[0 if reverse else 2]["legs"][0]["items"][0]["at"] == 350
    assert [p["weld_names"] for p in pages] == [["X"], ["Y"], []]
    assert [iso_parts.cuts(iso_draw.Iso(p))[0][1] for p in pages] == ([600, 1000, 400] if reverse else [400, 1000, 600])
    assert links[0]["xyz"][0] == (1400 if reverse else 400)


def test_repeat_only_confirmed_boundaries():
    d = header()
    _, links = iso_book.partition(d, ["Ш2", "Ш4"])
    prior = {"title": d["title"], "transitions": links}
    d["dimensions"]["text"] = "inline"
    assert iso_book.repeat_breaks(d, prior) == ["Ш2", "Ш4"]
    links[0]["xyz"][0] += .01
    with pytest.raises(ValueError, match="moved"):
        iso_book.repeat_breaks(d, prior)
    links[0]["xyz"][0] -= .01
    links[1]["sheets"] = [1, 3]
    with pytest.raises(ValueError, match="changed sheets"):
        iso_book.repeat_breaks(d, prior)


def test_branch_and_elbow():
    pages, links = iso_book.partition(header(), ["Ш5", "Ш9"])
    assert [r["sheets"] for r in links] == [[1, 2], [1, 3]]
    assert pages[1]["start"] == "S1"
    assert "Ш9" in pages[2]["weld_names"]
    assert "Ш9" not in pages[0]["weld_names"]


def test_bad_transitions():
    with pytest.raises(ValueError, match="unknown weld"):
        iso_book.partition(header(), ["W97"])
    with pytest.raises(ValueError, match="distinct"):
        iso_book.partition(header(), ["Ш1", "Ш1"])
    d = {"legs": [{"from": "A", "to": "B", "len": 1000, "go": "E", "welds": [450],
                   "items": [{"type": "box", "at": 500, "len": 150}]}]}
    with pytest.raises(ValueError, match="inside"):
        iso_book.partition(d, ["W1"])
    del d["legs"][0]["items"]
    d["legs"] += [{"from": "B", "to": "C", "len": 500, "go": "N"},
                  {"from": "C", "to": "D", "len": 1000, "go": "W"}, {"from": "D", "to": "A"}]
    with pytest.raises(ValueError, match="loops"):
        iso_book.partition(d, ["W2"])



def test_anchor_by_weld_or_face_and_keep_on_split():
    import iso_validate
    d = header()
    d["legs"][1]["support_span"] = ["weld", "face"]
    assert not iso_validate.check(d)[0]
    iso = iso_draw.Iso(d)
    assert iso.legs[1]["support_span"] == [76, 2924]
    pages, _ = iso_book.partition(d, ["Ш2"])
    assert pages[1]["legs"][0]["support_span"] == [0, 2848]
    pages[1]["legs"][0]["support_span"] = ["transition", "weld"]
    assert not iso_validate.check(pages[1])[0]
    d["legs"][1]["support_span"] = ["transition", "unknown"]
    assert "continuation" in iso_validate.check(d)[0][0]


def test_auto_breaks_and_overview():
    d = header()
    chosen = iso_book.choose(d, 3, ["Ш2"])
    assert len(chosen) == 2 and "Ш2" in chosen
    assert chosen == iso_book.choose(d, 3, ["Ш2"])
    assert len(iso_book.partition(d, chosen)[0]) == 3
    summary = iso_book.overview(d, "A2")
    assert summary["sheet"] == [594, 420] and all(not g["dim"] for g in summary["legs"])
    assert iso_parts.cuts(iso_draw.Iso(summary)) == iso_parts.cuts(iso_draw.Iso(d))
    with pytest.raises(ValueError):
        iso_book.choose(d, 2, ["Ш2", "Ш4"])


def test_crossing_locations_ignore_shared_tips_gaps_and_duplicates():
    v = iso_line.V
    pipes = [(v(0, 0), v(4, 0)), (v(6, 0), v(10, 0))]
    lines = [(v(x, -2), v(x, 2)) for x in (2, 2, 5, 6, 8)]
    lines += [(v(3, 0), v(3, 2)), (v(1, 0), v(4, 0))]
    assert iso_paper.crossing_points(lines, pipes) == [(2, 0), (8, 0)]
    assert iso_book.balance([30, 60], 3) < iso_book.balance([45, 45], 3)


def test_auto_prefers_clean_sheet_to_balance(tmp_path, monkeypatch):
    d = {"elbow": 50, "legs": [{"from": "A", "to": "B", "go": "E", "len": 3000,
                                 "welds": [500, 1500, 2400]}]}
    assert iso_book.shortlist(d, 2)[0] == ["W2"]
    original = iso_draw.Sheet.compose

    def crossing_at_w2(sheet):
        original(sheet)
        if sheet.iso.d["weld_names"] == ["W1", "W2"]:
            a, b = sheet.pipe_lines[0]
            mid = (a + b) / 2
            sheet.leaders.append((mid - iso_line.V(0, 3), mid + iso_line.V(0, 3)))

    monkeypatch.setattr(iso_draw.Sheet, "compose", crossing_at_w2)
    report = iso_book.release(d, tmp_path / "auto", [], count=2)
    trials = report["alternatives"]
    assert trials[0]["annotations_across_pipe"] == 1
    assert not trials[0]["selected"] and trials[1]["selected"]
    assert trials[1]["welds"] == [report["transitions"][0]["weld"]]
    assert trials[1]["annotations_across_pipe"] == 0
    assert sum(r["selected"] for r in trials) == 1


def test_keep_support_chain_unless_locked(tmp_path):
    d = {"elbow": 50, "legs": [{"from": "A", "to": "B", "go": "E", "len": 3000,
                                 "welds": [500, 1500, 2400], "support_span": ["weld", "node"],
                                 "items": [{"type": "support", "at": 1000}]}]}
    assert iso_book.support_breaks(iso_draw.Iso(d)) == {"W2", "W3"}
    assert iso_book.choose(d, 2) == ["W1"]
    manual = iso_book.release(d, tmp_path / "fixed", ["W2"], count=2)
    assert manual["alternatives"][0]["support_breaks"] == ["W2"]
    assert any("W2" in w and "support" in w for w in manual["warnings"])
    d["dimensions"] = {"supports": "baseline"}
    assert not iso_book.support_breaks(iso_draw.Iso(d))


def test_navis_selection_checks(tmp_path):
    import from_navis
    path = tmp_path / "bounds.csv"
    path.write_text("item_index,depth,name,path,source_file,min_x,min_y,min_z,max_x,max_y,max_z\n"
                    "1,1,tube,Main / tube,Plant,0,-20,-20,1000,20,20\n", encoding="utf-8-sig")
    item = {"path": "Main / tube", "source_file": "Plant"}
    selection = {"document": "Test", "frame": "Z up", "units": "mm", "components": [item]}
    def run():
        return from_navis.convert(selection, from_navis.read_boxes(path))
    assert run()[0] is None
    item["geometry"] = {"type": "pipe", "p": [0, 0, 0], "q": [1000, 0, 0], "dn": 32}
    doc, issues = run()
    assert not issues and doc["legs"][0]["pieces"][0]["cut"] == 1000
    item["geometry"]["q"][0] = 100
    assert run()[0] is None and "disagrees" in run()[1][0]
    selection["components"].append(item)
    assert "ambiguous" in run()[1][-1]


def test_step_occurrence_filters_and_contact():
    import numpy as np
    import from_step
    for name in ("DIN933 M10", "DIN 934", "DIN125_steel", "M10 DIN 933"):
        assert from_step.kind_of(name, {}) == ("bolt", True)
    assert from_step.kind_of("Nozzle NPT", {}) == ("nozzle", True)
    assert from_step.nominal_length("Труба 42,4х3,2х250 ГОСТ") == 250
    assert from_step.nominal_length("Pipe L=500") == 500
    pipe = dict(p=np.array([0, 0, 0]), q=np.array([500, 0, 0]), od=40)
    faces = {"cyl": [], "plane": [dict(c=np.array([100, 0, -20]), n=np.array([0, 0, 1]))]}
    assert from_step.support_axes(faces, [pipe])[0][2] == "tangent face"
    assert len(from_step.support_axes(faces, [pipe, dict(pipe)])) == 2
    faces["plane"][0]["c"][2] = -40
    assert not from_step.support_axes(faces, [pipe])


def test_pcf_no_extra_pipe_at_open_elbow(tmp_path):
    import from_pcf
    import to_pcf
    d = {"dn": 50, "elbow": 75, "legs": [
        {"from": "A", "to": "B", "go": "E", "len": 1200, "items": [{"type": "support", "kind": "clamp", "at": 480}]},
        {"from": "B", "to": "C", "go": "D", "len": 75, "bare": ["B"]}]}
    file = tmp_path / "end.pcf"
    file.write_text(to_pcf.convert(d), encoding="utf8")
    restored, warnings = from_pcf.convert(str(file))
    assert not warnings
    model = iso_draw.Iso(restored)
    assert [r[1] for r in iso_parts.cuts(model)] == [1125]
    assert sorted(tuple(x) for x in model.pts.values()) == sorted(tuple(x) for x in iso_draw.Iso(d).pts.values())
    (g, it), = [(g, it) for g in model.legs for it in g["items"]]
    assert it["kind"] == "clamp" and g["g"]["dn"] == 50
    assert tuple(iso_book.coordinates(model, g, it["at"])) == (480, 0, 0)



def test_step_nozzles_flange_and_reference_length(monkeypatch):
    import from_step
    import iso_validate
    import numpy as np

    def solid(lo, hi, radius):
        axis = np.array([1., 0., 0.])
        return {"cyl": [{"a": axis * lo, "b": axis * hi, "d": axis, "r": radius}],
                "plane": [], "torus": [], "cone": []}

    source = [("Pipe L=1050", solid(0, 1000, 30), ["Main"]),
              ("Flat flange", solid(0, 25, 60), ["Main"]),
              ("Nozzle NPT", solid(1000, 1100, 30), ["Main"]),
              ("Rod", solid(0, 70, 5), ["Support frame"])]
    monkeypatch.setattr(from_step, "read", lambda *args, **kwargs: source)
    monkeypatch.setattr(from_step, "faces", lambda x, **kwargs: x)
    monkeypatch.setattr(from_step, "bbox", lambda x: [x["cyl"][0][k] for k in ("a", "b")])
    d, warnings, table = from_step.convert("test.step")
    assert [k for _, k, _ in table] == ["pipe", "flange", "nozzle", "structure"]
    assert [p[1] for p in iso_parts.cuts(iso_draw.Iso(d))] == [1000]
    assert len(d["legs"]) == 1 and d["legs"][0]["pieces"][0]["source_id"] == 1
    assert {it["type"] for it in d["legs"][0]["items"]} == {"flange", "box"}
    assert any("named length" in w for w in warnings)
    assert any("slip-on" in w for w in warnings)
    d["reference_pipe_mm"] = 1050
    assert any("delta -50" in w for w in iso_validate.check(d)[1])


def test_book_snapshot_preserves_sketch_conflicts():
    d = header()
    d["legs"][1]["read_total"] = 3050
    pages, _ = iso_book.partition(d, ["Ш2"])
    assert all("3050" in p["unsure"][0] for p in pages)


def test_broken_graph_cannot_be_released(tmp_path):
    d = header()
    d["points"] = {"A": [0, 0, 0], "X": [0, 0, 1000]}
    d["legs"].append({"from": "X", "to": "Y", "go": "U", "len": 400})
    with pytest.raises(ValueError, match="separate pieces"):
        iso_book.release(d, tmp_path / "broken", ["Ш2"])
    assert not (tmp_path / "broken.pdf").exists()
