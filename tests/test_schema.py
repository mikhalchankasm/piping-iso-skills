"""Misspelt fields and wrong types are named, never dropped and never a traceback."""
import copy
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/piping-isometric/scripts"
sys.path.insert(0, str(SCRIPTS))
import iso_draw
import iso_layout
import iso_schema
import iso_traverse
import iso_validate
import route

EXAMPLES = sorted((ROOT / "examples").rglob("*.json"))
BAD = ["x", -1, 0, True, None, [], {}, ["x"], [1], {"a": 1}, float("nan")]


def load(name):
    return iso_draw.load(ROOT / "examples" / name)


def lines(path):
    d = iso_draw.load(path)
    return d.get("lines", [d])


def walk(o, path=()):
    for k, v in o.items() if isinstance(o, dict) else enumerate(o) if isinstance(o, list) else ():
        yield (*path, k)
        yield from walk(v, (*path, k))


def owner(d, path):
    for k in path[:-1]:
        d = d[k]
    return d


def places(d):
    """One path for each kind of field: legs[0].len stands for the length of every leg."""
    return {tuple("*" if isinstance(k, int) else k for k in p): p for p in reversed(list(walk(d)))}.values()


def test_item_types_match_the_drawing():
    assert set(iso_schema.ITEMS) == set(iso_layout.SYM_LEN)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_examples_have_only_known_fields(path):
    for d in lines(path):
        err, warn = iso_schema.check(d)
        assert not err and not any("unknown" in w for w in warn)


@pytest.mark.parametrize("name", ["sketch.json", "books/offset.json"])
def test_no_value_breaks_the_check(name):
    d = load(name)
    for path in places(d):
        for bad in BAD:
            q = copy.deepcopy(d)
            owner(q, path)[path[-1]] = bad
            iso_validate.check(q)                             # a message is fine, an exception is not


@pytest.mark.parametrize("change, message", [
    (lambda d: d.update(elbo=d.pop("elbow")), "unknown field elbo, did you mean elbow?"),
    (lambda d: d.update(Elbow=d.pop("elbow")), "did you mean elbow?"),
    (lambda d: d["legs"][0].update(weldz=[500]), "leg 1 (A-B): unknown field weldz, did you mean welds?"),
    (lambda d: d["legs"][1]["items"][0].update(txt=d["legs"][1]["items"][0].pop("text", ["A"])), "did you mean text?"),
    (lambda d: d["legs"][1]["items"][0].update(len="68"), "len must be a number"),
    (lambda d: d["legs"][0].update(welds="500"), "welds must be a list of"),
    (lambda d: d["materials"].append({"text": "x"}), "needs pos"),
    (lambda d: d["ends"]["A"].update(type="contt"), "end A: type must be one of cont, open, cap"),
    (lambda d: d["ends"]["A"].update(text="PUMP"), "end A: text must be a list of strings"),
    (lambda d: d.update(legs="x"), "legs must be a list"),
    (lambda d: d.update(start="Z"), "no leg has the node Z"),
    (lambda d: d["legs"][0].update(bare=["Z"]), "bare names Z"),
    (lambda d: d.update(version=2), "version 2 of iso.json is not supported"),
])
def test_mistake_is_named(change, message):
    d = load("sketch.json")
    change(d)
    assert any(message in e for e in iso_validate.check(d)[0]), iso_validate.check(d)[0]


def test_foreign_field_is_only_a_warning():
    d = {**load("sketch.json"), "revision": "B"}
    err, warn = iso_validate.check(d)
    assert not err and "unknown field revision is not used" in warn


@pytest.mark.parametrize("script", ["iso_run.py", "iso_draw.py", "iso_lists.py", "to_pcf.py"])
def test_scripts_refuse_a_typo(tmp_path, script):
    d = load("pump-discharge.json")
    d["elbo"] = d.pop("elbow")
    f = tmp_path / "line.json"
    f.write_text(json.dumps(d), encoding="utf-8")
    out = tmp_path / ("line.pcf" if script == "to_pcf.py" else "out")
    run = subprocess.run([sys.executable, SCRIPTS / script, f, "-o", out], capture_output=True, text=True)
    assert run.returncode and "did you mean elbow?" in run.stdout + run.stderr
    assert "Traceback" not in run.stderr and not list(tmp_path.rglob("*.dxf")) + list(tmp_path.rglob("*.csv")) + list(tmp_path.rglob("*.pcf"))


def test_project_root_is_checked():
    d = load("books/traverse.json")
    d["traverses"][0]["member"] = d["traverses"][0].pop("members")
    with pytest.raises(ValueError, match="did you mean members"):
        iso_traverse.prepare(d)


def test_importers_write_the_version():
    doc, _ = route.build([{"type": "pipe", "p": [0, 0, 0], "q": [1000, 0, 0], "dn": 100}])
    assert doc["version"] == iso_schema.VERSION and not iso_validate.check(doc)[0]
