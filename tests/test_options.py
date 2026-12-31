"""Drawing conventions and mixed-bore interchange, using invented geometry only."""
import copy
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import from_pcf
import iso_book
import iso_dims
import iso_draw
import iso_lists
import iso_parts
import iso_validate
import to_pcf


def example():
    return iso_draw.load(ROOT / "examples/books/reducers.json")


def test_mixed_joint_asymmetric_takeouts_and_world_offsets(tmp_path):
    d = iso_draw.load(ROOT / "examples/books/offset.json")
    path = tmp_path / "offset.pcf"
    for cycle in range(2):
        assert not iso_validate.check(d)[0]
        model = iso_draw.Iso(d)
        assert [row[1] for row in iso_parts.cuts(model)] == [500, 1400, 595, 1225]
        assert [w[-1] for w in model.weld_list()] == ["500", "700", "2300", None, None]
        assert iso_lists.support_table(model)[1][0][4:7] == ["1200", "12", "-16"]
        assert model.supports[0][1]["support_id"] == "Х-07"
        pages, transitions = iso_book.partition(d, ["Ш2", "Ш4"])
        assert [t["xyz"] for t in transitions] == [[700, 12, -16], [2895, 12, -16]]
        assert iso_lists.support_table(iso_draw.Iso(pages[1]))[1][0][4:7] == ["1200", "12", "-16"]
        text = to_pcf.convert(d)
        assert "END-POINT 2100.0000 12.0000 -16.0000 50.0000 SC" in text
        assert "END-POINT 2300.0000 12.0000 -16.0000 50.0000 BW" in text
        assert "END-POINT 3000.0000 87.0000 -16.0000 50.0000 BW" in text
        assert "CO-ORDS 3000.0000 1312.0000 -16.0000" in text
        path.write_text(text, encoding="utf8")
        d, warnings = from_pcf.convert(path, lang="ru")
        assert not warnings
        assert d["legs"][0]["items"][-1]["ends"] == ["threaded", "bw"]
        assert d["legs"][0]["items"][-1]["kind"] == "ball"


def test_reverse_valve_and_invalid_offsets(tmp_path):
    file = tmp_path / "reverse.pcf"
    file.write_text("""UNITS-BORE MM
UNITS-CO-ORDS MM
PIPE
    END-POINT 0 0 0 50
    END-POINT 900 0 0 50
VALVE
    END-POINT 1100 0 0 50 FL
    END-POINT 900 0 0 50 BW
    SKEY VTBW
""", encoding="utf8")
    source, warnings = from_pcf.convert(file)
    assert not warnings
    assert source["legs"][0]["items"][0]["ends"] == ["bw", "flanged"]
    assert [s[-1] for s in iso_draw.Iso(source).weld_list()] == ["900"]
    d = iso_draw.load(ROOT / "examples/books/offset.json")
    del d["legs"][1]["origin_offset"]
    assert "offsets disagree" in iso_validate.check(d)[0][0]
    d["legs"][0]["items"][0]["offset_xyz"] = [10, 12, -16]
    assert "transverse" in iso_validate.check(d)[0][0]


def test_mixed_dn_pcf_and_sheet_breaks(tmp_path):
    data = example()
    source = iso_draw.Iso(data)
    f = tmp_path / "sizes.pcf"
    f.write_text(to_pcf.convert(data), encoding="utf8")
    assert "CO-ORDS 1850.0000 0.0000 0.0000 80.0000" in f.read_text(encoding="utf8")
    restored, warnings = from_pcf.convert(f)
    assert not warnings and not iso_validate.check(restored)[0]
    for model in (source, iso_draw.Iso(restored)):
        assert [(r[1], r[-1]) for r in iso_parts.cuts(model)] == [(920, 100), (1860, 80), (1365, 50), (1525, 50)]
    assert [r.qty for r in iso_parts.collect(source) if r.layer == "ISO_PIPE"] == ["0.92 м", "1.86 м", "2.89 м"]
    pages, _ = iso_book.partition(data, ["Ш2", "Ш4"])
    assert [[r[-1] for r in iso_parts.cuts(iso_draw.Iso(page))] for page in pages] == [[100], [80], [50, 50]]
    data["pipe_pos"] = 1
    assert any("different diameters" in e for e in iso_validate.check(data)[0])
    restored["legs"][0]["pieces"][1]["dn"] = 50
    assert "disagrees" in iso_validate.check(restored)[0][0]


def test_reversed_reducer_flange_and_invalid_bores(tmp_path):
    data = iso_draw.load(ROOT / "examples/pump-discharge.json")
    f = tmp_path / "pump.pcf"
    f.write_text(to_pcf.convert(data), encoding="utf8")
    restored, warnings = from_pcf.convert(f)
    assert not warnings
    flange, reducer, valve = restored["legs"][0]["items"]
    assert flange["face"] == "a" and valve["ends"] == "bw"
    assert reducer["dn"] == [100, 80] and reducer["big"] == "b"
    for text in (f.read_text(encoding="utf8"), to_pcf.convert(restored)):
        assert "END-POINT 0.0000 0.0000 0.0000 80.0000 FL" in text
        assert "END-POINT 0.0000 0.0000 281.0000 100.0000 BW" in text
    d = example()
    d["legs"][0]["items"][2]["dn"] = [65, 50]
    assert "incompatible" in iso_validate.check(d)[0][0]
    del d["legs"][0]["items"][2]["dn"]
    with pytest.raises(ValueError, match="both reducer bores"):
        to_pcf.convert(d)


def test_reducing_tee_and_threaded_valve(tmp_path):
    d = {"tee": 84, "dn": 100, "legs": [
        {"from": "A", "to": "T", "len": 1500, "go": "E"},
        {"from": "T", "to": "B", "len": 700, "go": "E"},
        {"from": "T", "to": "C", "len": 1200, "go": "N", "dn": 25,
         "items": [{"type": "valve", "ends": "threaded", "at": 650, "len": 150}]}]}
    f = tmp_path / "tee.pcf"
    f.write_text(to_pcf.convert(d), encoding="utf8")
    data, warnings = from_pcf.convert(f)
    assert not warnings
    branch, = [g for g in data["legs"] if g.get("items")]
    assert branch["dn"] == 25 and branch["items"][0]["ends"] == "threaded"
    assert branch["welds"] == [84]
    again = to_pcf.convert(data)
    assert "BRANCH1-POINT 1500.0000 84.0000 0.0000 25.0000" in again
    assert "SKEY VTSC" in again


def test_composite_merges_only_connected_bodies():
    d = iso_draw.load(ROOT / "examples/pump-discharge.json")
    original = iso_draw.Iso(d)
    d["dimensions"] = {"detail": "composite"}
    model = iso_draw.Iso(d)
    assert not iso_validate.check(d)[0]
    assert model.legs[1]["stops"] == [0, 1148, 1481, 3200]
    assert iso_parts.cuts(model) == iso_parts.cuts(original)
    assert list(model.weld_list()) == list(original.weld_list())
    d["legs"][1]["items"][1]["dim"] = True
    assert iso_draw.Iso(d).legs[1]["stops"] == [0, 1148, 1200, 1429, 1481, 3200]


def test_balanced_rounding_resets_at_chain_origin():
    d = {"dn": 80, "specification": True, "dimensions": {"rounding": {"step": 5, "mode": "balanced"}},
         "legs": [{"from": "A", "to": "B", "go": "E", "len": 1874, "support_span": [103, "node"],
                   "items": [{"type": "support", "at": 790}, {"type": "support", "at": 1477}]}]}
    original = copy.deepcopy(d)
    assert not iso_validate.check(d)[0]
    model = iso_draw.Iso(d)
    assert not list(model.rounding_differences())
    sheet = iso_draw.Sheet(model)
    sheet.compose()
    dims = sheet.msp.query('DIMENSION[layer=="ISO_DIM_SUPPORT"]')
    assert [e.dxf.text for e in dims] == ["685", "690", "395"]
    assert d == original
    assert iso_dims.dimension_label(2, model.rounding, start=10) == ("2", False)
    d["dimensions"]["supports"] = "baseline"
    sheet = iso_draw.Sheet(iso_draw.Iso(d))
    sheet.compose()
    assert [e.dxf.text for e in sheet.msp.query('DIMENSION[layer=="ISO_DIM_SUPPORT"]')] == ["685", "1375"]
