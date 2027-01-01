"""Title sheet, bill of materials on several sheets, numbers of their own, and the user's own sheet as an underlay."""
import copy
import csv
import json
from pathlib import Path
import sys

import ezdxf
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import iso_book
import iso_canvas
import iso_draw
import iso_parts
import iso_schema
import iso_split
import iso_template
import iso_validate
from iso_line import Line

HEADER = json.loads((ROOT / "examples/books/header.json").read_text(encoding="utf-8"))
STAMP = str(ROOT / "examples/templates/a3-first.dxf")


@pytest.fixture(autouse=True)
def no_pictures(monkeypatch):
    from pypdf import PdfWriter

    def blank(sheet, out):
        with PdfWriter() as w:
            w.add_blank_page(width=100, height=100)
            w.write(str(out) + ".pdf")
    monkeypatch.setattr(iso_canvas.Canvas, "render", blank)


def header(**book):
    d = copy.deepcopy(HEADER)
    d["book"] = {"welds": ["Ш2", "Ш4"], **book}
    return d


def issue(d, tmp_path):
    book = d["book"]
    report = iso_book.release(d, tmp_path / "x", book.get("welds", []), book.get("paper"), book.get("count"), book.get("a0", False))
    assert report["clean"]
    return report


def texts(tmp_path, sheet):
    msp = ezdxf.readfile(tmp_path / "x_sheets" / f"x-{sheet}.dxf").modelspace()
    return [e.dxf.text for e in msp.query("TEXT")]


def long_line(parts=9):
    """Few valves, so that the sheet is quick to draw, but with descriptions of many lines."""
    items = [{"type": "valve", "at": 300 + 500 * i, "len": 200, "pos": i + 2} for i in range(parts)]
    return {"lang": "en", "title": "Long", "dn": 50, "specification": True, "pipe_pos": 1, "weld_numbers": False, "dimensions": {"detail": "overall"},
            "points": {"A": [0, 0, 0], "B": [500 * parts + 200, 0, 0]}, "legs": [{"from": "A", "to": "B", "items": items}],
            "ends": {"A": {"type": "open"}, "B": {"type": "open"}},
            "materials": [{"pos": 1, "text": "Pipe DN50"}] + [{"pos": i + 2, "text": f"Valve type {i} " + "stainless steel body and trim " * 16} for i in range(parts)]}


# ---- the bill of materials
def test_partial_list_says_so(tmp_path):
    issue(header(), tmp_path)
    for n in 1, 2, 3:
        assert f"СПЕЦИФИКАЦИЯ ЛИСТА {n}" in texts(tmp_path, f"0{n}")


def test_whole_line_on_the_first_sheet(tmp_path):
    issue(header(materials="first"), tmp_path)
    first, *others = (texts(tmp_path, f"0{n}") for n in (1, 2, 3))
    assert "СПЕЦИФИКАЦИЯ НА ВСЮ ЛИНИЮ" in first
    for p in iso_parts.collect(Line(HEADER)):
        assert p.text in first
    for page in others:
        assert not any("СПЕЦИФИКАЦИЯ" in t for t in page) and any("Спецификация на всю линию: лист 1." in t for t in page)


def test_own_numbers_lead_back_to_the_line(tmp_path):
    d = header(numbering="sheet")
    pages, _ = iso_book.partition(d, d["book"]["welds"])
    whole = {p.pos: p for p in iso_parts.collect(Line(d))}
    for page in pages:
        parts = iso_parts.collect(Line(page))
        assert [p.pos for p in parts] == [str(i + 1) for i in range(len(parts))]
        for p in parts:
            assert whole[page["line_positions"][p.pos]].text == p.text
        assert iso_validate.check(page)[0] == []
    issue(d, tmp_path)
    with open(tmp_path / "x_parts.csv", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f, delimiter=";"))
    assert rows[0][-1] == "Лист / поз." and rows[-1][0] == "5" and rows[-1][-1] == "3/2"
    assert [w for p in pages for w in p["weld_names"]] == iso_book.partition(HEADER, ["Ш2", "Ш4"])[0][0]["weld_names"] + [
        w for p in iso_book.partition(HEADER, ["Ш2", "Ш4"])[0][1:] for w in p["weld_names"]]


def test_refused_combinations():
    with pytest.raises(ValueError, match="list on every sheet"):
        iso_book.settings(header(numbering="sheet", materials="first"))
    with pytest.raises(ValueError, match="specification"):
        iso_book.settings({"book": {"materials": "first"}})


@pytest.mark.parametrize("cover", [False, True])
def test_long_list_goes_on(tmp_path, cover):
    """Every row is printed once, the sheets keep their numbers."""
    d = long_line()
    d["book"] = {"cover": True} if cover else {}
    report = issue(d, tmp_path)
    own = "2" if cover else "1"
    assert [r["sheet"] for r in report["sheets"]] == [int(own)]
    extra = [r["sheet"] for r in report["plain_sheets"] if r["sheet"] not in ("1",)]
    assert own + "A" in extra
    names = [str(i) for i in range(9)]
    shown = [t for s in ["0" + own, *(f"0{e}" for e in extra if e.startswith(own))] for t in texts(tmp_path, s)]
    assert sorted(t.split()[2] for t in shown if t.startswith("Valve type")) == names
    assert f"Continued on sheet {own}A." in shown
    if cover:
        shown = [t for s in ["01", *(f"0{e}" for e in extra if e.startswith("1"))] for t in texts(tmp_path, s)]
        assert sorted(t.split()[2] for t in shown if t.startswith("Valve type")) == names


def test_single_sheet_still_refuses_a_long_list(tmp_path):
    with pytest.raises(SystemExit, match="1A"):
        iso_draw.draw(long_line(), str(tmp_path / "x"))


# ---- the title sheet
def test_title_sheet(tmp_path):
    d = header(cover=True, numbering="sheet")
    d["info"] = {"fluid": "Вода", "design_pressure": 1.6, "Свой реквизит": "да"}
    report = issue(d, tmp_path)
    title = texts(tmp_path, "01")
    assert [r["sheet"] for r in report["sheets"]] == [2, 3, 4]
    assert [t["sheets"] for t in report["transitions"]] == [[2, 3], [3, 4]]
    for t in ("ДАННЫЕ ЛИНИИ", "Вода", "1.6", "Свой реквизит", "СПЕЦИФИКАЦИЯ НА ВСЮ ЛИНИЮ", "2/1, 3/1, 4/1", "Изометрия от Ш2 до Ш4", "8.588"):
        assert t in title
    assert any("НА ЛИСТ 3" in t for t in texts(tmp_path, "02"))
    assert iso_book.repeat_breaks(d, json.loads((tmp_path / "x_check.json").read_text(encoding="utf-8"))) == ["Ш2", "Ш4"]


def test_a0_board_is_refused_before_anything_is_written(tmp_path):
    d = header(a0=True)
    d["book"]["welds"] = ["Ш2", "Ш4", "Ш6"]
    with pytest.raises(ValueError, match="three detail"):
        issue(d, tmp_path)
    assert not list(tmp_path.iterdir())


# ---- the underlay
def sheet_file(path, scale=1., space="model"):
    doc = ezdxf.new("R2010")
    lay = doc.modelspace() if space == "model" else doc.layout("Layout1")
    for box in ((0, 0, 420, 297), (20, 5, 415, 292), (230, 5, 415, 60)):
        x0, y0, x1, y1 = (v * scale for v in box)
        lay.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True)
    lay.add_text("{Line No}", height=5 * scale).set_placement((240 * scale, 30 * scale))
    return doc, lay, path


def test_underlay_is_found_and_filled(tmp_path):
    doc, lay, path = sheet_file(tmp_path / "s.dxf")
    block = doc.blocks.new("STAMP")
    block.add_attdef("SHEET", (0, 0), height=3)
    ref = lay.add_blockref("STAMP", (400, 10))
    ref.add_attrib("SHEET", "?", (400, 10), dxfattribs={"height": 3})
    doc.saveas(path)
    t = iso_template.Template({"file": str(path), "attributes": {"Line No": "number"}})
    assert t.size == (420, 297) and t.area == (20, 5, 415, 292)
    assert len(t.reserved) == 1 and t.reserved[0][0] <= 230 and t.reserved[0][3] >= 60
    d = header()
    d.update(template={"file": str(path), "attributes": {"Line No": "number"}}, info={"number": "100-WS"})
    issue(d, tmp_path)
    for n in 1, 2, 3:
        out = ezdxf.readfile(tmp_path / "x_sheets" / f"x-0{n}.dxf")
        assert out.modelspace()[0].dxf.name == "ISO_TEMPLATE"                  # below everything
        under = out.blocks.get("ISO_TEMPLATE")
        assert [e.dxf.text for e in under.query("TEXT")] == ["100-WS"]
        assert [a.dxf.text for e in under.query("INSERT") for a in e.attribs] == [str(n)]
        for e in out.modelspace().query("TEXT"):                               # nothing of ours in the title block
            p = e.get_placement()[1]
            assert not (p.x > 230 and p.y < 60), e.dxf.text


def test_marked_places(tmp_path):
    """Rectangles on the service layers win over what is found, and are not printed."""
    doc, lay, path = sheet_file(tmp_path / "s.dxf")
    for name, (x0, y0, x1, y1) in {"ISO_AREA": (22, 65, 300, 290), "ISO_BILL": (305, 65, 413, 290)}.items():
        lay.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": name})
    doc.saveas(path)
    t = iso_template.Template({"file": str(path)})
    assert t.area == (22, 65, 300, 290) and t.bill == (305, 65, 413, 290)
    d = header()
    d["template"] = str(path)
    issue(d, tmp_path)
    out = ezdxf.readfile(tmp_path / "x_sheets/x-01.dxf")
    assert not [e for e in out.blocks.get("ISO_TEMPLATE") if e.dxf.layer.startswith("ISO_")]
    table = [p for e in out.modelspace().query('LINE[layer=="ISO_SPEC"]') for p in (e.dxf.start, e.dxf.end)]
    assert table and all(304.9 < p.x < 413.1 and 64.9 < p.y < 290.1 for p in table)


def test_sheet_in_a_layout_tab(tmp_path):
    doc, _, path = sheet_file(tmp_path / "s.dxf", space="paper")
    doc.saveas(path)
    d = header()
    d["template"] = str(path)
    issue(d, tmp_path)
    assert len(ezdxf.readfile(tmp_path / "x_sheets/x-01.dxf").blocks.get("ISO_TEMPLATE").query("LWPOLYLINE")) == 3


@pytest.mark.parametrize("scale, words", [(1 / 25.4, "inches"), (.001, "metres"), (1.5, "1:1 in mm")])
def test_wrong_scale_is_explained(tmp_path, scale, words):
    doc, _, path = sheet_file(tmp_path / "s.dxf", scale)
    doc.saveas(path)
    with pytest.raises(ValueError, match=words):
        iso_template.Template({"file": str(path)})


def test_paper_that_does_not_fit_the_underlay(tmp_path):
    d = header(paper="A2")
    d["template"] = STAMP
    with pytest.raises(ValueError, match="template is 420"):
        issue(d, tmp_path)


def test_missing_file_and_unknown_keys():
    with pytest.raises(ValueError, match="no such file"):
        iso_template.Template({"file": "nowhere.dxf"})
    d = copy.deepcopy(HEADER)
    d["template"] = {"first": {"file": "a.dxf", "zone": 1}}
    assert any("template.first.unknown field zone" in e for e in iso_validate.check(d)[0])


def test_file_name_counts_from_the_description(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps({"template": {"first": "s.dxf", "next": {"file": "n.dxf"}}, "legs": []}))
    t = iso_schema.load(tmp_path / "a.json")["template"]
    assert Path(t["first"]) == (tmp_path / "s.dxf").resolve() and Path(t["next"]["file"]) == (tmp_path / "n.dxf").resolve()


# ---- marks on the pipe
def sheet_of(d):
    sheet = iso_draw.Sheet(iso_draw.Iso(d))
    sheet.compose()
    assert not sheet.check()
    return sheet, [e.dxf.text for e in sheet.msp.query("TEXT")]


def bend(*points, **more):
    names = "ABCDEFGH"[:len(points)]
    return {"dn": 100, "elbow": 150, "points": dict(zip(names, map(list, points))), "legs": [{"from": a, "to": b} for a, b in zip(names, names[1:])],
            "ends": {names[0]: {"type": "open"}, names[-1]: {"type": "open"}}, **more}


def triangle(sheet):
    """Tip of the slope sign relative to its middle."""
    p = [e for e in sheet.msp.query("LWPOLYLINE") if e.dxf.layer == "ISO_LABEL" and len(e) == 3]
    assert len(p) == 1
    (x0, y0, *_), (x1, y1, *_), _ = p[0].get_points()
    return x1 - x0, y1 - y0


@pytest.mark.parametrize("z, way", [((30, 12), 1), ((12, 30), -1)])
@pytest.mark.parametrize("style, text", [("decimal", "i=0.003"), ("percent", "0.3%"), ("ratio", "1:333")])
def test_slope_points_downhill(z, way, style, text):
    sheet, words = sheet_of(bend((0, 0, z[0]), (6000, 0, z[1]), slope=style))
    assert text in words
    assert triangle(sheet)[0] * way > 0                       # east runs to the right


def test_slope_from_the_source_and_level_pipe():
    assert "i=0.005" in sheet_of({**bend((0, 0, 0), (6000, 0, 0)), "legs": [{"from": "A", "to": "B", "slope": .005}]})[1]
    for d in (bend((0, 0, 0), (6000, 0, 0)), bend((0, 0, 0), (6000, 0, .4)), bend((0, 0, 30), (6000, 0, 12), slope="none")):
        assert not any(t.startswith("i=") for t in sheet_of(d)[1])


def test_deviation_that_is_not_drawn_is_reported():
    assert any("120 mm off its axis" in w for w in iso_validate.check(bend((0, 0, 0), (6000, 120, 0)))[1])
    assert not any("off its axis" in w for w in iso_validate.check(bend((0, 0, 0), (6000, 0, 120)))[1])


@pytest.mark.parametrize("end, values", [((1000, 700, 0), {"1000", "700"}), ((1000, 0, -600), {"1000", "600"}),
                                         ((1500, -1000, 800), {"1500", "1000", "800"}), ((800, 800, 900), {"800", "UP 900"})])
def test_skewed_pipe_shows_its_plane(end, values):
    d = bend((0, 0, 0), end)
    sheet, words = sheet_of(d)
    assert values <= set(words) and sheet.planes
    plain = sheet_of({**d, "skew": "none"})[0]
    assert len(sheet.msp.query("LINE")) > len(plain.msp.query("LINE")) + 5
    assert not sheet_of(bend((0, 0, 0), (1000, 0, 0)))[0].planes


def test_field_welds(tmp_path):
    d = bend((0, 0, 0), (2000, 0, 0), (2000, 2000, 0), field_welds=["W2"])
    sheet, words = sheet_of(d)
    assert len(sheet.msp.query('LINE[layer=="ISO_WELD"]')) == 2 and any("field weld" in t for t in words)
    iso_draw.iso_schema.check(d)
    assert any("no weld W9" in e for e in iso_validate.check({**d, "field_welds": ["W9"]})[0])
    b = header()
    b["field_welds"] = ["Ш2", "Ш5"]
    pages, _ = iso_book.partition(b, ["Ш2", "Ш4"])
    assert sorted(w for p in pages for w in p["field_welds"]) == ["Ш2", "Ш5"]
    issue(b, tmp_path)
    rows = (tmp_path / "x_welds.csv").read_text(encoding="utf-8-sig").splitlines()
    assert rows[0].endswith("Вид шва;Лист") and sum("монтажный" in r for r in rows) == 2


def test_crossing_style():
    d = bend((0, 0, 0), (3000, 0, 0), (3000, 3000, 0), (3000, 3000, 1000), (1500, 3000, 1000), (1500, -2000, 1000))
    count = [len([1 for e in sheet_of({**d, "crossing": c})[0].msp.query('LINE[layer=="ISO_PIPE"]')]) for c in ("rear", "none")]
    assert count[0] >= count[1]


def test_old_splitter_does_not_cut_an_elbow():
    d = bend((0, 0, 0), (2000, 0, 0), (4000, 0, 0), (4000, 2000, 0))
    with pytest.raises(SystemExit, match="is an elbow.*--split W1"):
        iso_split.split(d, "C")
    one, two = iso_split.split({**d, "legs": [{"from": "A", "to": "B"}, {"from": "B", "to": "C", "welds": [0]}, {"from": "C", "to": "D"}]}, "B")
    assert one["weld_names"] + two["weld_names"] == ["W1", "W2", "W3"]


def test_board_has_its_list_on_the_same_sheet(tmp_path, monkeypatch):
    """The note of a detail on the A0 board must not send the reader to a separate list."""
    notes, layout = [], iso_book.layout

    def spy(page, stem, prepared=None):
        notes.append(" ".join(iso_draw.Sheet(iso_draw.Iso(copy.deepcopy(page))).notes()))
        return layout(page, stem, prepared)
    monkeypatch.setattr(iso_book, "layout", spy)
    iso_book.release(header(), tmp_path / "s", ["Ш2", "Ш4"], a0=True)
    details = notes[-3:]                                          # the overall view before them has no notes
    assert len(notes) == 7 and all("позиции ведомости деталей" in n and "отдельно" not in n for n in details)
