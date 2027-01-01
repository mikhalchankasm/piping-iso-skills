"""Two revisions of a line: what has really changed, and nothing that only got another name or number."""
import copy
import csv
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/piping-isometric/scripts"
sys.path.insert(0, str(SCRIPTS))
import from_pcf
import iso_compare
import iso_schema
import to_pcf

LINE = {
    "dn": 100, "elbow": 150, "tee": 105, "legs": [
        {"from": "A", "to": "T", "go": "E", "len": 4000, "items": [
            {"type": "flange", "at": 1000, "len": 60, "face": "b"},
            {"type": "valve", "kind": "gate", "at": 1150, "len": 240, "text": ["HV-1"], "pos": 1},
            {"type": "flange", "at": 1300, "len": 60, "face": "a"},
            {"type": "valve", "kind": "ball", "at": 3000, "len": 200, "ends": ["bw", "threaded"], "text": ["HV-2"], "pos": 2}]},
        {"from": "T", "to": "C", "go": "E", "len": 3000, "welds": [1500], "items": [
            {"type": "support", "at": 1000, "kind": "guide", "pos": 5}, {"type": "support", "at": 2000, "kind": "guide", "pos": 5}]},
        {"from": "C", "to": "D", "go": "N", "len": 2000},
        {"from": "T", "to": "E", "go": "N", "len": 1500},
        {"from": "E", "to": "F", "go": "U", "len": 800}],
    "materials": [{"pos": 1, "text": "Gate valve DN100"}, {"pos": 2, "text": "Ball valve DN100"}, {"pos": 5, "text": "Guide DN100"}],
    "ends": {"A": {"type": "open", "text": ["P-1"]}, "D": {"type": "cont", "text": ["SHEET 2"]}, "F": {"type": "open", "text": ["V-1"]}}}


def examples():
    for f in sorted([*(ROOT / "examples").glob("*.json"), *(ROOT / "examples/books").glob("*.json")]):
        d = iso_schema.load(f)
        for i, line in enumerate(d["lines"] if "lines" in d else [d]):
            yield pytest.param(line, id=f"{f.stem}-{i}")


def rows(a, b, *sections, numbers=False, **more):
    return [r for r in iso_compare.compare(a, b, **more).rows
            if (not sections or r.section in sections) and (numbers or r.change != "number")]


def edit(change, base=LINE):
    d = copy.deepcopy(base)
    change(d)
    return d


def valve(d, i=3):
    return d["legs"][0]["items"][i]


def support(d, i):
    return d["legs"][1]["items"][i]


@pytest.mark.parametrize("d", examples())
def test_same_line_has_no_changes(d):
    assert iso_compare.compare(d, copy.deepcopy(d)).rows == []


@pytest.mark.parametrize("d", examples())
def test_line_is_recognised_after_pcf(d, tmp_path):
    """Other node names, other weld and cut numbers, no line size: still every part finds itself in its place."""
    f = tmp_path / "line.pcf"
    f.write_text(to_pcf.convert(d), encoding="utf-8")
    r = iso_compare.compare(d, from_pcf.convert(str(f), d.get("lang", "en"))[0])
    assert len(r.pairs) == len(r.old) == len(r.new)
    assert not [x for x in r.rows if x.change in ("added", "removed", "moved", "along") or x.section in ("dims", "moves", "line")]
    assert not [x for x in r.rows if x.section == "cuts" and x.change != "number"]


def test_order_of_legs_does_not_matter():
    assert rows(LINE, edit(lambda d: d.update(legs=[d["legs"][i] for i in (0, 3, 4, 1, 2)])), numbers=True) == []


def backwards(d):
    """The same pipe described from its other ends, with other names and another origin."""
    turn = dict(zip("EWNSUD", "WESNDU"))
    legs = []
    for i in (2, 1, 0, 3, 4):
        g = d["legs"][i]
        back = i < 3
        n = {"from": g["to"] + "x", "to": g["from"] + "x", "go": turn[g["go"]], "len": g["len"]} if back else {
            "from": g["from"] + "x", "to": g["to"] + "x", "go": g["go"], "len": g["len"]}
        n["items"] = []
        for it in g.get("items", []):
            it = {**it, "at": g["len"] - it["at"]}
            if "face" in it:
                it["face"] = "ab"[it["face"] == "a"]
            if isinstance(it.get("ends"), list):
                it["ends"] = it["ends"][::-1]
            n["items"].append(it)
        if "welds" in g:
            n["welds"] = [g["len"] - w for w in g["welds"]]
        legs.append(n)
    return {**d, "legs": legs, "ends": {k + "x": v for k, v in d["ends"].items()}}


def test_description_from_the_other_end():
    r = iso_compare.compare(LINE, backwards(LINE))
    assert [x for x in r.rows if x.change != "number"] == []
    assert any("different origins" in n and "W 7000 S 2000" in n for n in r.notes)


def test_longer_leg_is_one_dimension_not_a_hundred_moves():
    r = iso_compare.compare(LINE, edit(lambda d: d["legs"][0].update(len=4500)))
    assert [(x.what, x.was, x.now) for x in r.rows if x.section == "dims"] == [("ball valve HV-2 to tee T", "1000", "1500")]
    assert [(x.what, x.now) for x in r.rows if x.section == "moves"] == [("tee T ... end V-1 (5 items)", "E 500")]
    assert [x.change for x in r.rows if x.section == "supports"] == ["moved", "moved"]
    assert [(x.was, x.now) for x in r.rows if x.section == "cuts"] == [("795", "1295")]
    assert not [x for x in r.rows if x.section in ("parts", "welds", "line")]


def test_support_moved_along_the_pipe_and_with_it():
    def change(d):
        d["legs"][0]["len"] = 4500
        support(d, 1)["at"] = 2100
    found = rows(LINE, edit(change), "supports")
    assert [(x.change, x.what) for x in found] == [("moved", "support SP-01"), ("along", "support SP-02")]
    assert (found[1].was, found[1].now) == ("6000; 0; 0", "6600; 0; 0")


def test_support_assembly():
    def change(d):
        support(d, 0).update(pos=[5, 5])
        support(d, 1).update(kind="anchor")
    found = rows(LINE, edit(change), "supports")
    assert [(x.what, x.was, x.now) for x in found] == [("support SP-01: material", "Guide DN100", "2 × Guide DN100"),
                                                       ("support SP-02: kind", "guide", "anchor")]
    swapped = [edit(lambda d: support(d, 0).update(pos=p)) for p in ([5, 1], [1, 5])]
    assert rows(*swapped) == []                              # the order of positions means nothing


def test_new_support_does_not_turn_into_moved_ones():
    r = iso_compare.compare(LINE, edit(lambda d: d["legs"][1]["items"].insert(1, {"type": "support", "at": 1400, "kind": "guide", "pos": 5})))
    found = [(x.change, x.what, x.was, x.now) for x in r.rows if x.section == "supports"]
    assert found == [("added", "support SP-02", "", "5400; 0; 0"), ("number", "support SP-03", "SP-02", "SP-03")]
    assert any("supports with another number than before: 1" in n for n in r.notes)


def test_named_support_is_followed_to_another_leg():
    a = edit(lambda d: support(d, 0).update(support_id="G-7"))

    def change(d):
        d["legs"][2]["items"] = [d["legs"][1]["items"].pop(0) | {"at": 900}]
    found = rows(a, edit(change, a), "supports")
    assert [(x.change, x.what, x.leg) for x in found] == [("along", "support G-7", "C-D")]


def test_valve_slides():
    found = rows(LINE, edit(lambda d: valve(d).update(at=2600)))
    assert [(x.section, x.was, x.now) for x in found] == [
        ("dims", "1700", "1300"), ("dims", "1000", "1400"), ("moves", "", "W 400"), ("cuts", "1570", "1170"), ("cuts", "795", "1195")]


def test_new_tag_in_the_same_place_is_a_change():
    found = rows(LINE, edit(lambda d: valve(d).update(text=["HV-22"])))
    assert [(x.section, x.change, x.was, x.now) for x in found] == [("parts", "changed", "HV-2", "HV-22")]


def test_other_valve_elsewhere_is_removed_and_added():
    new = {"type": "valve", "kind": "globe", "at": 2000, "len": 310, "ends": "bw", "text": ["HV-9"], "pos": 2}
    found = rows(LINE, edit(lambda d: d["legs"][0]["items"].__setitem__(3, new)), "parts")
    assert [(x.change, x.what) for x in found] == [("removed", "ball valve HV-2"), ("added", "globe valve HV-9")]


@pytest.mark.parametrize("change, what, was, now", [
    (lambda d: valve(d, 1).update(kind="globe"), "kind", "gate", "globe"),
    (lambda d: valve(d, 1).update(operator="N"), "stem", "-", "N"),
    (lambda d: valve(d).update(ends="bw"), "ends", "bw / threaded", "bw / bw"),
    (lambda d: valve(d, 0).update(neck=False), "neck", "yes", "no"),
    (lambda d: d["ends"]["D"].update(type="cap"), "type", "cont", "cap"),
    (lambda d: d["nodes"]["C"].update(pos=2), "material", "Gate valve DN100", "Ball valve DN100"),
])
def test_property_of_a_part(change, what, was, now):
    base = edit(lambda d: d.update(nodes={"C": {"pos": 1}}))
    found = rows(base, edit(change, base), "parts")
    assert [(x.what.split(": ")[1], x.was, x.now) for x in found] == [(what, was, now)]


def test_renumbered_materials_are_a_note():
    def change(d):
        for m in d["materials"]:
            m["pos"] += 10
        for g in d["legs"]:
            for it in g.get("items", []):
                if "pos" in it:
                    it["pos"] += 10
    r = iso_compare.compare(LINE, edit(change))
    assert r.rows == [] and any("1 -> 11, 2 -> 12, 5 -> 15" in n for n in r.notes)


def test_tee_put_into_a_run():
    """The run becomes two legs and every node gets a new name. Only the branch is new."""
    a = {"dn": 100, "elbow": 150, "tee": 105, "legs": [
        {"from": "A", "to": "B", "go": "E", "len": 4000, "items": [{"type": "valve", "at": 3000, "len": 300, "ends": "bw"}]},
        {"from": "B", "to": "C", "go": "N", "len": 2000}]}
    b = {"dn": 100, "elbow": 150, "tee": 105, "legs": [
        {"from": "1", "to": "2", "go": "E", "len": 1200},
        {"from": "2", "to": "3", "go": "E", "len": 2800, "items": [{"type": "valve", "at": 1800, "len": 300, "ends": "bw"}]},
        {"from": "3", "to": "4", "go": "N", "len": 2000}, {"from": "2", "to": "6", "go": "S", "len": 900}]}
    found = rows(a, b)
    assert [x.what for x in found if x.section == "parts"] == ["tee 2", "end 6"]
    assert Counter(x.change for x in found if x.section == "welds") == {"added": 3}
    assert Counter(x.change for x in found if x.section == "cuts") == {"added": 2, "changed": 1}
    assert not [x for x in found if x.section in ("dims", "moves")]
    assert [(x.what, x.was, x.now) for x in found if x.section == "bill"][-1] == ("tee", "0", "1")


def test_turned_leg():
    found = rows(LINE, edit(lambda d: d["legs"][4].update(go="D")), "dims", "moves")
    assert [(x.was, x.now) for x in found] == [("U 800", "D 800"), ("", "D 1600")]


def test_whole_line_in_another_size():
    found = rows(LINE, edit(lambda d: d.update(dn=150, elbow=225, tee=143)), "line", "parts")
    assert [(x.what, x.was, x.now) for x in found] == [("DN", "100", "150"), ("elbow size", "150", "225"), ("tee size", "105", "143")]


def test_leg_as_a_whole():
    def change(d):
        d["legs"][1]["insulated"] = True
        d["legs"][2]["dn"] = 80
        d["field_welds"] = ["W3"]
    found = rows(LINE, edit(change), "line", "welds")
    assert [(x.what, x.was, x.now, x.leg) for x in found] == [
        ("leg: insulated", "no", "yes", "T-C"), ("leg: DN", "100", "80", "C-D"), ("weld W3", "shop", "field", "A-T")]


def test_file_without_fitting_sizes_does_not_lose_all_its_cuts():
    def change(d):
        del d["elbow"], d["tee"]
    r = iso_compare.compare(LINE, edit(change))
    assert not [x for x in r.rows if x.section in ("cuts", "welds")]
    assert any("cuts and welds are not compared" in n for n in r.notes)


def test_guess_is_shown_as_a_guess():
    def change(d):
        d["legs"][2].update(len=2300, approx=True)
    r = iso_compare.compare(LINE, edit(change))
    assert [(x.was, x.now) for x in r.rows if x.section == "dims"] == [("2000", "~2300")]
    assert any("cut lengths are unknown on C-D" in n for n in r.notes)


def test_tolerance():
    b = edit(lambda d: d["legs"][2].update(len=2000.4))
    assert rows(LINE, b) == [] and rows(LINE, b, "dims", tol=.1)


def test_another_line_is_not_passed_off_as_a_revision():
    other = {"dn": 50, "legs": [{"from": "A", "to": "B", "go": "U", "len": 700, "items": [
        {"type": "bellows", "at": 200, "len": 100}, {"type": "orifice", "at": 500}]}, {"from": "B", "to": "C", "go": "S", "len": 600}]}
    assert any("check that both describe the same line" in n for n in iso_compare.compare(LINE, other).notes)


@pytest.mark.parametrize("change", [
    lambda d: d["legs"][0].update(len=4500), lambda d: d["legs"][0]["items"].pop(3), lambda d: d["legs"][1]["items"].pop(0),
    lambda d: d["legs"].pop(), lambda d: d["legs"][1].update(welds=[1200, 2100])])
def test_way_back(change):
    """Added one way is removed the other way."""
    b = edit(change)
    there, back = (Counter((r.section, r.change, r.what) for r in rows(*x)) for x in ((LINE, b), (b, LINE)))
    swap = {"added": "removed", "removed": "added"}
    assert there
    assert {(s, c): n for (s, c, _), n in Counter((s, swap.get(c, c), 0) for s, c, _ in there.elements()).items()} == \
        {(s, c): n for (s, c, _), n in Counter((s, c, 0) for s, c, _ in back.elements()).items()}


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPTS / "iso_compare.py"), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})


def test_command_with_sheets(tmp_path):
    new = edit(lambda d: d.update(lang="ru"))
    for name, d, first in (("a", {**LINE, "lang": "ru"}, ["ОП-01"]), ("b", new, ["ОП-01", "ОП-02"])):
        (tmp_path / f"{name}.json").write_text(json.dumps(d), encoding="utf-8")
        pages = [{"sheet": 1, "supports": first}, {"sheet": 2, "supports": [s for s in ("ОП-01", "ОП-02") if s not in first]}]
        (tmp_path / f"{name}_check.json").write_text(json.dumps({"sheets": pages}), encoding="utf-8")
    r = run(tmp_path / "a.json", tmp_path / "b.json", "-o", tmp_path, "--sheets", tmp_path / "a_check.json", tmp_path / "b_check.json")
    assert r.returncode == 0, r.stderr
    table = list(csv.reader(open(tmp_path / "b_changes.csv", encoding="utf-8-sig"), delimiter=";"))
    assert table[1:] == [["Опоры", "другой лист", "опора ОП-02", "2", "1", "T-C", "2000", "1"]]


def test_command_refuses_what_it_cannot_compare(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps(LINE), encoding="utf-8")
    same = run(tmp_path / "a.json", tmp_path / "a.json", "-o", tmp_path)
    assert same.returncode == 0 and "No differences." in same.stdout
    project = run(tmp_path / "a.json", ROOT / "examples/books/traverse.json", "-o", tmp_path)
    assert project.returncode == 2 and "one by one" in project.stderr
    sheets = run(tmp_path / "a.json", tmp_path / "a.json", "-o", tmp_path, "--sheets", tmp_path / "a.json", tmp_path / "a.json")
    assert sheets.returncode == 2 and "_check.json" in sheets.stderr
