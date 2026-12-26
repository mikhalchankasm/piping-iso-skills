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
import iso_draw  # noqa: E402
import iso_lists  # noqa: E402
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
    monkeypatch.setattr(iso_draw, "FONTS", ("no-such-font.ttf", "DejaVuSans.ttf"))
    font = iso_draw.pick_font()
    assert font == "DejaVuSans.ttf"
    monkeypatch.setattr(iso_draw, "FONT", font)
    monkeypatch.setattr(iso_draw, "_font", {})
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
    (lambda d: d["legs"][3].update(go="X"), "go is made of"),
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
    one, two = iso_split.split(d, "C")
    assert len(one["legs"]) + len(two["legs"]) == len(d["legs"])
    assert "SHEET 2" in one["ends"]["C"]["text"][0] and "SHEET 1" in two["ends"]["C"]["text"][0]
    for i, q in enumerate((one, two)):
        assert iso_validate.check(q)[0] == []
        clean(q, tmp_path / str(i))


def test_lists_match_the_sheet(tmp_path):
    d = ex()
    r = iso_draw.draw(copy.deepcopy(d), str(tmp_path / "s"))
    files = iso_lists.write(d, str(tmp_path / "s"), r["weld_list"])
    assert len(files) == 3
    assert len(open(files[0], encoding="utf-8-sig").read().splitlines()) == r["welds"] + 1


def table(path):
    return [r.split(";") for r in open(path, encoding="utf-8-sig").read().splitlines()[1:]]


def test_cut_lengths_and_parts(tmp_path):
    d = ex()
    r = iso_draw.draw(d, str(tmp_path / "s"))
    welds, cuts, parts = iso_lists.write(d, str(tmp_path / "s"), r["weld_list"])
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


def test_conflict_and_guesses_reach_the_sheet(tmp_path):
    d = ex("sketch.json")
    assert any("contradicts itself" in w for w in iso_validate.check(d)[1])
    r = iso_draw.draw(d, str(tmp_path / "s"))
    import ezdxf
    t = [e.dxf.text for e in ezdxf.readfile(str(tmp_path / "s.dxf")).modelspace().query("TEXT")]
    assert any("1300 + 1400 = 2700" in s and "2600" in s for s in t)
    assert sum(str(w[3]).startswith("~") for w in r["weld_list"]) == 2
    assert "~950" in iso_draw.Sheet.dim_text(iso_draw.Iso(d).legs[4], 0, 950)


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
