import copy
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "piping-isometric", "scripts")
sys.path[:0] = [SCRIPTS, os.path.dirname(os.path.abspath(__file__))]

import from_pcf  # noqa: E402
import iso_check  # noqa: E402
import iso_dims  # noqa: E402
import iso_draw  # noqa: E402
import iso_paper  # noqa: E402
import iso_lists  # noqa: E402
import iso_parts  # noqa: E402
import iso_split  # noqa: E402
import iso_validate  # noqa: E402
import to_pcf  # noqa: E402

EXAMPLES = sorted(f for f in os.listdir(os.path.join(ROOT, "examples")) if f.endswith(".json"))


def ex(name="pump-discharge.json"):
    return iso_draw.load(os.path.join(ROOT, "examples", name))


def clean(data, out):
    r = iso_draw.draw(data, str(out))
    n, pairs, struck = iso_check.check(str(out) + ".dxf")
    assert n > 5 and not pairs and not struck, (pairs, struck)
    return r


@pytest.mark.parametrize("name", EXAMPLES)
def test_example_is_valid_and_clean(name, tmp_path):
    d = ex(name)
    assert iso_validate.check(d)[0] == []
    clean(d, tmp_path / "s")
    for e in (".dxf", ".pdf", ".png"):
        assert os.path.getsize(str(tmp_path / "s") + e) > 5000


def test_clean_with_the_free_font(tmp_path, monkeypatch):
    """Without ISOCPEUR the wider DejaVu Sans is used; labels must still find their places."""
    monkeypatch.setattr(iso_paper, "FONTS", ("no-such-font.ttf", "DejaVuSans.ttf"))
    font = iso_paper.pick_font()
    assert font == "DejaVuSans.ttf"
    monkeypatch.setattr(iso_paper, "FONT", font)
    monkeypatch.setattr(iso_paper, "_font", {})
    clean(ex(), tmp_path / "s")


@pytest.mark.parametrize("change, words", [
    (lambda d: d["legs"][1]["read"].__setitem__(0, 1300), "dimensions read"),
    (lambda d: d["nodes"]["E"].update(elev=3300), "in the source"),
    (lambda d: d["legs"][1]["items"][1].update(at=3150), "sticks out"),
    (lambda d: d["legs"][1]["items"][1].update(at=1200), "overlaps"),
    (lambda d: d["legs"][2].update(pieces=[{"no": 1, "a": 152, "b": 5848, "cut": 5000}]), "cut to"),
    (lambda d: d["legs"][1].update(read=[1200, 229, 1700], read_total=3400), "neither"),
    (lambda d: d["legs"][0]["items"][2].update(kind="tap"), "unknown valve kind"),
    (lambda d: d["legs"].append({"from": "F", "to": "A", "go": "S", "len": 5000}), "does not close"),
    (lambda d: d["legs"][3].update(go="X"), "go must be made of"),
])
def test_mistakes_are_found(change, words):
    d = ex()
    change(d)
    assert any(words in e for e in iso_validate.check(d)[0]), iso_validate.check(d)


def test_pipes_through_each_other_are_reported():
    d = {"legs": [{"from": "A", "to": "B", "go": "N", "len": 2000}, {"from": "B", "to": "C", "go": "U", "len": 500}, {"from": "C", "to": "D", "go": "S", "len": 1000},
                  {"from": "D", "to": "E", "go": "D", "len": 1000}]}
    assert any("run through each other" in w for w in iso_validate.check(d)[1])


def test_pcf_round_trip(tmp_path):
    d = ex()
    f = tmp_path / "a.pcf"
    f.write_text(to_pcf.convert(d), encoding="utf-8")
    e, warn = from_pcf.convert(str(f))
    assert not warn and iso_validate.check(e)[0] == []
    a, b = iso_draw.Iso(d), iso_draw.Iso(e)
    assert sorted(round(g["L"]) for g in a.legs) == sorted(round(g["L"]) for g in b.legs)

    def items(iso):
        return sorted((it["type"], it.get("kind") if it["type"] == "valve" else None, round(it.get("len", 0))) for g in iso.legs for it in g["items"])
    assert items(a) == items(b)
    clean(e, tmp_path / "s")


def test_split_gives_two_sheets(tmp_path):
    d = ex()
    with pytest.raises(SystemExit, match="elbow"):               # neither half could own it
        iso_split.split(d, "C")
    d = {"dn": 100, "elbow": 152, "legs": [{"from": "A", "to": "B", "go": "E", "len": 2000}, {"from": "B", "to": "C", "go": "E", "len": 2000, "welds": [0]},
                                           {"from": "C", "to": "D", "go": "N", "len": 1500}]}
    one, two = iso_split.split(d, "B")
    assert len(one["legs"]) + len(two["legs"]) == len(d["legs"])
    assert "SHEET 2" in one["ends"]["B"]["text"][0] and "SHEET 1" in two["ends"]["B"]["text"][0]
    for i, q in enumerate((one, two)):
        assert iso_validate.check(q)[0] == []
        clean(q, tmp_path / str(i))


def test_lists_match_the_sheet(tmp_path):
    d = ex()
    r = iso_draw.draw(copy.deepcopy(d), str(tmp_path / "s"))
    files = iso_lists.write(d, str(tmp_path / "s"), r["weld_list"])
    assert len(files) == 4 and files[-1].endswith("_supports.csv")
    assert len(open(files[0], encoding="utf-8-sig").read().splitlines()) == r["welds"] + 1


def table(path):
    return [r.split(";") for r in open(path, encoding="utf-8-sig").read().splitlines()[1:]]


def test_cut_lengths_and_parts(tmp_path):
    d = ex()
    r = iso_draw.draw(d, str(tmp_path / "s"))
    welds, cuts, parts, supports = iso_lists.write(d, str(tmp_path / "s"), r["weld_list"])
    assert [row[0] for row in table(supports)] == ["SP-01", "SP-02"]
    assert [int(c[1]) for c in table(cuts)] == [717, 996, 1567, 5696, 596, 2248]           # by hand: run minus elbows, flanges, valves
    q = {p[0]: p[3] for p in table(parts)}
    assert (q["1"], q["2"], q["3"], q["7"], q["8"]) == ("11.82 m", "4", "3", "2", "2")
    assert r["welds"] == 13


def test_tees_caps_and_field_welds():
    d = {"dn": 50, "elbow": 76, "tee": 64, "legs": [{"from": "A", "to": "T", "go": "E", "len": 2000, "welds": [900]}, {"from": "T", "to": "B", "go": "E", "len": 500},
         {"from": "T", "to": "C", "go": "N", "len": 400}, {"from": "C", "to": "D", "go": "U", "len": 300, "approx": True}], "ends": {"B": {"type": "cap"}}}
    iso = iso_draw.Iso(d)
    assert [[p["cut"] for p in g["g"]["pieces"]] for g in iso.legs] == [[900, 1036], [436], [260], []]
    assert [sorted(g["g"]["welds"]) for g in iso.legs] == [[900, 1936], [64, 500], [64], []]
    assert "pieces" not in d["legs"][0]                                                    # the description itself stays as written
    del d["tee"]
    assert any("tee size" in w for w in iso_validate.check(d)[1])


@pytest.mark.parametrize("end", [{}, {"type": "cap"}, {"type": "open"}])
@pytest.mark.parametrize("back", [False, True])
def test_cap_with_a_length_is_not_pipe(tmp_path, end, back):
    """The cap used to be cut as pipe, and its weld was lost."""
    cap = {"type": "cap", "at": 20 if back else 820, "len": 40}
    capped = {"from": "C", "to": "B", "go": "S", "len": 840, "items": [cap]} if back else {"from": "B", "to": "C", "go": "N", "len": 840, "items": [cap]}
    legs = [{"from": "A", "to": "B", "go": "E", "len": 1000}, capped]
    d = {"dn": 50, "elbow": 76, "legs": legs[::-1] if back else legs, "ends": {"C": end} if end else {}}
    if back:
        d["legs"][1] = {"from": "B", "to": "A", "go": "W", "len": 1000}
    iso = iso_draw.Iso(d)
    leg = next(g for g in iso.legs if g["items"])
    assert sorted(row[1] for row in iso_parts.cuts(iso)) == [724, 924]
    assert leg["g"]["welds"] == [40 if back else 800] and len(list(iso.weld_list())) == 3
    assert [p.qty for p in iso_parts.collect(iso) if p.kind == "cap"] == ["1"]
    assert not iso_validate.check(d)[0]
    clean(d, tmp_path / "s")


def test_conflict_and_guesses_reach_the_sheet(tmp_path):
    d = ex("sketch.json")
    assert any("contradicts itself" in w for w in iso_validate.check(d)[1])
    r = iso_draw.draw(d, str(tmp_path / "s"))
    import ezdxf
    t = [e.dxf.text for e in ezdxf.readfile(str(tmp_path / "s.dxf")).modelspace().query("TEXT")]
    assert any("1300 + 1400 = 2700" in s and "2600" in s for s in t)
    assert sum(str(w[3]).startswith("~") for w in r["weld_list"]) == 2
    assert "~950" in iso_draw.Iso.dim_text(iso_draw.Iso(d).legs[4], 0, 950)


def test_rear_pipe_is_interrupted(tmp_path):
    d = ex("header-ru.json")
    assert iso_draw.draw(d, str(tmp_path / "s"))["crossing"] > 0
    sh = iso_draw.Sheet(iso_draw.Iso(d))
    sh.place()
    assert sum(len(sh.broken(g, sh.pos[g["a"]], sh.pos[g["b"]])) for g in sh.iso.legs) == len(d["legs"]) + sh.iso.crossed


def test_step(tmp_path):
    pytest.importorskip("OCP")
    import from_step
    import make_step
    f = str(tmp_path / "demo.step")
    make_step.make(f)
    d, warn, table = from_step.convert(f)
    assert not warn and all(k != "?" for _, k, _ in table)
    iso = iso_draw.Iso(d)
    assert sorted(round(g["L"]) for g in iso.legs) == [705, 1000, 1000, 2000, 2000]
    assert sum(iso.corner(n) for n in iso.at) == 2 and sum(len(v) == 3 for v in iso.at.values()) == 1
    valve = next(it for g in iso.legs for it in g["items"] if it["type"] == "valve")
    assert valve["kind"] == "ball" and abs(valve["at"] - 752) < 3
    assert {g["g"]["dn"] for g in iso.legs} == {100}
    reducer, = [it for g in iso.legs for it in g["items"] if it["type"] == "reducer"]
    assert reducer["dn"] == [100, 50]
    assert [(r[1], r[-1]) for r in iso_parts.cuts(iso) if r[1] in (895, 898)][-2:] == [(895, 100), (898, 50)]
    assert iso_validate.check(d)[0] == []
    clean(d, tmp_path / "s")


def test_command_line(tmp_path):
    bad = ex()
    bad["legs"][1]["read"] = [1, 2]
    (tmp_path / "bad.json").write_text(json.dumps(bad), encoding="utf-8")
    run = os.path.join(SCRIPTS, "iso_run.py")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    good = subprocess.run([sys.executable, run, os.path.join(ROOT, "examples", "pump-discharge.json"), "-o", str(tmp_path)], capture_output=True, text=True, env=env, encoding="utf-8")
    assert good.returncode == 0, good.stdout + good.stderr
    r = subprocess.run([sys.executable, run, str(tmp_path / "bad.json"), "-o", str(tmp_path)], capture_output=True, text=True, env=env, encoding="utf-8")
    assert r.returncode == 1 and "ERROR" in r.stdout and not (tmp_path / "bad.dxf").exists()

def test_grouped_materials_and_unknown_lengths(tmp_path):
    d = ex("sketch-spec-ru.json")
    iso = iso_draw.Iso(d)
    parts = iso_parts.collect(iso)
    assert [p.group for p in parts] == ["Трубы", "Фитинги", "Фитинги", "Арматура", "Арматура", "Опоры", "Прокладки", "Крепёж"]
    assert [p.qty for p in parts] == ["4.673 м*", "4", "5", "1", "1", "1", "5", "5"]
    assert [r[1] for r in iso_parts.cuts(iso)] == [918, 598, 685, 2472]
    csv = next(f for f in iso_lists.write(d, str(tmp_path / "list"), []) if f.endswith("_parts.csv"))
    assert table(csv) == [[p.pos, p.kind, p.text, p.qty, p.group] for p in parts]
    del d["elbow"]
    assert iso_parts.collect(iso_draw.Iso(d))[0].qty == "?"
    assert any("no known cut" in w for w in iso_validate.check(d)[1])


def test_project_pipe_names_and_positions():
    d = {"specification": True, "pipe_pos": 1, "dn": 50,
         "materials": [{"pos": 1, "text": "X-A"}, {"pos": 2, "text": "X-B"}],
         "legs": [{"from": "A", "to": "B", "go": "N", "len": 1000},
                  {"from": "B", "to": "C", "go": "N", "len": 500, "pipe_pos": 2}]}
    assert not iso_validate.check(d)[0]
    assert [(p.text, p.qty) for p in iso_parts.collect(iso_draw.Iso(d))] == [("X-A", "1 m"), ("X-B", "0.5 m")]
    d["legs"][1].update(pipe_pos=1, dn=80)
    assert any("different diameters" in e for e in iso_validate.check(d)[0])
    d["legs"][1]["pipe_pos"] = 9
    assert any("missing from materials" in e for e in iso_validate.check(d)[0])


@pytest.mark.parametrize("detail,text,label,expected", [
    ("standard", "above", "number", "<2>"),
    ("all", "inline", "plain", "<2> 598"),
    ("all", "above", "length", "<2> L=598"),
])
def test_drawing_options(tmp_path, detail, text, label, expected):
    import ezdxf
    d = ex("sketch-spec-ru.json")
    d.update(dimensions={"detail": detail, "text": text}, piece_label=label, dot_grid=label == "number")
    assert not iso_validate.check(d)[0]
    clean(d, tmp_path / "s")
    doc = ezdxf.readfile(tmp_path / "s.dxf")
    msp = doc.modelspace()
    texts = [(e.dxf.layer, e.dxf.text) for e in msp.query("TEXT")]
    assert ("ISO_TEXT", expected) in texts
    assert ("ISO_FASTENERS", "8") in texts and ("ISO_GASKETS", "7") in texts
    assert ("ISO_PIPE", "Т-01 / DN80") in texts
    if label == "number":
        assert ("ISO_CUTS", "598") in texts
    else:
        assert "ISO_CUTS" not in doc.layers
    for layer in ("ISO_VALVES", "ISO_FITTINGS", "ISO_SUPPORTS", "ISO_PIPE"):
        assert any(e.dxf.layer == layer and e.dxftype() in ("LINE", "LWPOLYLINE") for e in msp)
    grids = list(msp.query('INSERT[layer=="ISO_GRID"]'))
    assert len(grids) == (2 if label == "number" else 0)
    assert all(e.mcount > 1000 and e.dxf.row_spacing == 5 for e in grids)
    dims = list(msp.query("DIMENSION"))
    values = [e.dxf.text for e in dims]
    assert [e.dxf.text for e in dims if e.dxf.layer == "ISO_DIM_SUPPORT"] == ["1300", "1400"]
    if detail == "all":
        assert "114" in values and "68" in values and "598" in values
    else:
        assert "114" not in values and "68" not in values
    for dim in dims:
        lines = list(doc.blocks[dim.dxf.geometry].query("LINE"))
        assert len(lines) == (3 if text == "above" else 4)


def test_dimension_overrides_and_missing_faces():
    d = ex("header-ru.json")
    d.update(dimensions={"detail": "all", "elbows": False})
    assert iso_draw.Iso(d).legs[1]["stops"] == [0, 50, 1750, 1800]
    assert iso_draw.Iso(d).legs[3]["stops"] == [0, 50, 400]
    d["nodes"]["B1"] = {"dim": True}
    assert iso_draw.Iso(d).legs[3]["stops"] == [0, 50, 325, 400]
    del d["elbow"]
    assert any("missing fitting size" in w for w in iso_validate.check(d)[1])
    d["dimensions"]["detail"] = "overall"
    assert all(len(g["stops"]) == 2 for g in iso_draw.Iso(d).legs)
    d.update(dimensions={"text": "bad"}, dot_grid=1, piece_label="x")
    assert len(iso_validate.check(d)[0]) == 3


def test_table_overflow_fails_before_export(tmp_path):
    d = ex("sketch-spec-ru.json")
    d["sheet"] = [420, 180]
    with pytest.raises(SystemExit, match="too tall"):
        iso_draw.draw(d, str(tmp_path / "small"))
    assert not (tmp_path / "small.dxf").exists()

def test_detailed_branch_sheet(tmp_path):
    d = ex("header-ru.json")
    d.update(specification=True, pipe_pos=1, dimensions={"text": "above", "detail": "all"},
             dot_grid=True, piece_label="number", sheet=[594, 420])
    names = ["Т-02 / DN50", "Отвод 90° DN50", "Тройник DN50", "Заглушка DN50", "Шаровой кран DN50"]
    d["materials"] = [{"pos": i, "text": name} for i, name in enumerate(names, 1)]
    for n, connections in iso_draw.Iso(d).at.items():
        if len(connections) >= 2:
            d["nodes"][n] = {"pos": 3 if len(connections) == 3 else 2}
    for leg in d["legs"]:
        for it in leg.get("items", []):
            it["pos"] = 4 if it["type"] == "cap" else 5
    assert not iso_validate.check(d)[0]
    iso = iso_draw.Iso(d)
    assert [p.qty for p in iso_parts.collect(iso)] == ["8.32 м*", "5", "2", "1", "1"]
    assert len(iso_parts.cuts(iso)) == 10
    assert clean(d, tmp_path / "branch")["crossing"] > 0


@pytest.mark.parametrize("mode,expected", [
    (None, ["250.5", "450", "600"]),
    ("chain", ["250.5", "450", "600"]),
    ("baseline", ["250.5", "700.5", "1300.5"]),
    ("none", []),
])
def test_support_dimensions_across_tee(tmp_path, mode, expected):
    import ezdxf
    # The tee continues straight through T, but the second leg is given backwards.
    d = {"title": "Support test", "dn": 50, "tee": 50, "specification": True, "lang": "ru",
         "points": {"A": [0, 0, 0], "T": [0, 0, 1000], "B": [0, 0, 2000], "C": [800, 0, 1000]},
         "legs": [{"from": "A", "to": "T", "items": [
                      {"type": "support", "kind": "guide", "at": 250.5},
                      {"type": "support", "kind": "anchor", "at": 500, "dim": False},
                      {"type": "support", "kind": "clamp", "at": 700.5, "text": ["Хомут"]}]},
                  {"from": "B", "to": "T", "items": [
                      {"type": "support", "kind": "clamp", "at": 699.5, "text": ["Хомут"]}]},
                  {"from": "T", "to": "C"}]}
    if mode:
        d["dimensions"] = {"supports": mode, "text": "above"}
    assert not iso_validate.check(d)[0]
    parts = iso_parts.collect(iso_draw.Iso(d))
    assert [(p.kind, p.qty) for p in parts if p.kind == "хомут"] == [("хомут", "2")]
    clean(d, tmp_path / "s")
    doc = ezdxf.readfile(tmp_path / "s.dxf")
    msp = doc.modelspace()
    assert sum(e.dxf.text == "Хомут" for e in msp.query('TEXT[layer=="ISO_SUPPORTS"]')) == 3  # two leaders and one BOM row
    assert len(msp.query('LWPOLYLINE[layer=="ISO_SUPPORTS"]')) == 2
    assert sorted(e.dxf.text for e in msp.query('DIMENSION[layer=="ISO_DIM"]')) == ["1000", "1000", "800"]
    dims = list(msp.query('DIMENSION[layer=="ISO_DIM_SUPPORT"]'))
    assert [e.dxf.text for e in dims] == expected
    for i in range(1, len(dims)):
        start = dims[0].dxf.defpoint2 if mode == "baseline" else dims[i - 1].dxf.defpoint3
        assert dims[i].dxf.defpoint2.isclose(start)


def test_support_dimension_overrides():
    d = ex()
    d["dimensions"] = {"supports": "bad"}
    assert any("dimensions.supports" in error for error in iso_validate.check(d)[0])
    d["dimensions"] = {"supports": "chain", "detail": "overall"}
    assert not list(iso_draw.Iso(d).support_runs())
    d["dimensions"] = {"supports": "baseline"}
    d["legs"][2]["dim"] = False
    assert not list(iso_draw.Iso(d).support_runs())


def test_bearing_assembly_has_one_axis_and_counts_all_components(tmp_path):
    import ezdxf
    d = {"title": "Test", "lang": "ru", "dn": 50, "specification": True,
         "materials": [{"pos": 7, "text": "Стойка"}, {"pos": 8, "text": "Поперечина"}],
         "legs": [{"from": "A", "to": "B", "go": "N", "len": 1500, "read": [650.25, 849.75],
                   "items": [{"type": "support", "kind": "bearing", "pos": [7, 7, 8], "at": 650.25}]}]}
    assert not iso_validate.check(d)[0]
    parts = iso_parts.collect(iso_draw.Iso(d))
    assert [(p.pos, p.qty) for p in parts if p.group == "Опоры"] == [("7", "2"), ("8", "1")]
    clean(d, tmp_path / "assembly")
    msp = ezdxf.readfile(tmp_path / "assembly.dxf").modelspace()
    labels = [e.dxf.text for e in msp.query('TEXT[layer=="ISO_SUPPORTS"]')]
    assert labels.count("7") == labels.count("8") == 2  # once on the leader and once in the table
    dims = list(msp.query('DIMENSION[layer=="ISO_DIM_SUPPORT"]'))
    assert [e.dxf.text for e in dims] == ["650.25", "849.75"]
    assert dims[0].dxf.defpoint3.isclose(dims[1].dxf.defpoint2)


@pytest.mark.parametrize("length,nearest,up", [
    (688, "690", "690"), (686, "685", "690"), (687.5, "690", "690"),
    (682.5, "685", "685"), (687.49, "685", "690"), (690, "690", "690"),
    (690.00000000001, "690", "690"), (690.01, "690", "695"), (2, "2", "5"),
])
def test_rounding_from_model_length(length, nearest, up):
    for mode, expected in [("nearest", nearest), ("up", up)]:
        text, changed = iso_dims.dimension_label(length, {"step": 5, "mode": mode}, approx=True)
        assert text == "~" + expected
        assert changed == (round(length, 9) != float(expected))
    assert iso_dims.dimension_label(688.5, {"step": 1}) == ("689", True)


@pytest.mark.parametrize("bad", [False, {}, {"step": True}, {"step": 0}, {"step": -5}, {"step": 1.5},
                                 {"step": 5, "mode": "other"}, {"step": 5, "highlight": 1}, {"step": 5, "colour": "red"}])
def test_invalid_rounding(bad):
    d = ex()
    d["dimensions"] = {"rounding": bad}
    assert any("dimensions.rounding" in e for e in iso_validate.check(d)[0])


@pytest.mark.parametrize("mode,highlight,labels,total", [
    ("nearest", True, ["685", "685", "400"], 1770),
    ("up", True, ["690", "690", "400"], 1780),
    ("nearest", False, ["685", "685", "400"], 1770),
])
def test_rounding_dxf_and_lists(tmp_path, mode, highlight, labels, total):
    import ezdxf
    import numpy as np
    from PIL import Image
    d = {"title": "Test", "dn": 50, "lang": "ru", "specification": True, "piece_label": "number",
         "legs": [{"from": "A", "to": "B", "go": "E", "len": 1774, "read": [687, 687, 400],
                   "items": [{"type": "support", "at": 687}, {"type": "support", "at": 1374}]}]}
    original = iso_draw.Iso(d)
    d["dimensions"] = {"rounding": {"step": 5, "mode": mode, "highlight": highlight}}
    assert not iso_validate.check(d)[0]
    iso = iso_draw.Iso(d)
    assert iso_parts.cuts(iso) == iso_parts.cuts(original)
    assert iso_parts.collect(iso) == iso_parts.collect(original)
    assert list(iso.rounding_differences()) == [(total, 1775)]
    clean(d, tmp_path / "round")
    doc = ezdxf.readfile(tmp_path / "round.dxf")
    msp = doc.modelspace()
    assert [e.dxf.text for e in msp.query('DIMENSION[layer=="ISO_DIM_SUPPORT"]')] == labels
    assert [e.dxf.text for e in msp.query('DIMENSION[layer=="ISO_DIM"]')] == ["1775"]
    assert "1774" in [e.dxf.text for e in msp.query('TEXT[layer=="ISO_CUTS"]')]
    assert any(f"сумма цепочки {total} мм" in e.dxf.text for e in msp.query("TEXT"))
    for e in msp.query("DIMENSION"):
        block = doc.blocks[e.dxf.geometry]
        red = highlight and e.dxf.text != "400"
        assert (block.query("TEXT")[0].dxf.color == 1) == red
        assert all(line.dxf.color != 1 for line in block.query("LINE SOLID"))
    with Image.open(tmp_path / "round.png") as img:
        rgb = np.asarray(img.convert("RGB"))
        assert bool((rgb[:, :, 0] > rgb[:, :, 1]).any()) == highlight
    d["dimensions"]["supports"] = "baseline"
    assert not list(iso_draw.Iso(d).rounding_differences())


def test_detail_rounding_does_not_change_stops():
    d = ex("sketch-spec-ru.json")
    d["dimensions"].update(detail="all", rounding={"step": 5})
    iso = iso_draw.Iso(d)
    g = iso.legs[0]
    assert 68 in g["stops"]
    assert iso.dim_label(g, 0, 68) == ("70", True)
