"""One name per physical weld, and a guessed length that stays a guess on its way through PCF."""
import copy
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import from_pcf
import iso_book
import iso_draw
import iso_parts
import iso_validate
import to_pcf


def offset(length=300, **leg):
    """Two elbows with `length` between their corners."""
    return {"dn": 100, "elbow": 150, "points": {"A": [0, 0, 0]}, "ends": {"A": {"type": "open"}, "D": {"type": "open"}},
            "legs": [{"from": "A", "to": "B", "go": "E", "len": 1000}, {"from": "B", "to": "C", "go": "U", "len": length, **leg},
                     {"from": "C", "to": "D", "go": "E", "len": 1000}]}


def welds(d):
    return [name for name, *_ in iso_draw.Iso(d).weld_list()]


def back(d, tmp_path, **options):
    notes = []
    f = tmp_path / "line.pcf"
    f.write_text(to_pcf.convert(d, notes=notes, **options), encoding="utf-8")
    doc, warn = from_pcf.convert(str(f))
    assert not iso_validate.check(doc)[0]
    return doc, notes, warn


def pipe(d):
    return [p.qty for p in iso_parts.collect(iso_draw.Iso({**d, "specification": True})) if p.kind == "pipe"]


@pytest.mark.parametrize("extra", [{}, {"welds": [150]}, {"bare": ["C"]}, {"bare": ["B"]}])
def test_elbow_on_elbow_is_one_weld(extra):
    d = offset(**extra)
    before = copy.deepcopy(d)
    assert welds(d) == ["W1", "W2", "W3"] and d == before
    sheet = iso_draw.Sheet(iso_draw.Iso(d))
    sheet.compose()
    assert sheet.n_welds == 3


def test_pipe_between_elbows_keeps_both_welds():
    d = offset(310)
    assert len(welds(d)) == 4 and 10 in [row[1] for row in iso_parts.cuts(iso_draw.Iso(d))]


def test_sheets_meet_at_the_shared_weld():
    pages, _ = iso_book.partition(offset(), ["W2"])
    assert [p["weld_names"] for p in pages] == [["W1", "W2"], ["W3"]]


def test_elbows_that_do_not_fit():
    assert any("take 300 mm, but the leg is 200" in e for e in iso_validate.check(offset(200))[0])
    assert not iso_validate.check(offset(200, approx=True))[0]


def test_sketch_keeps_its_guesses(tmp_path):
    d = iso_draw.load(ROOT / "examples/sketch.json")
    doc, notes, _ = back(d, tmp_path)
    assert pipe(doc) == pipe(d) == ["4.673 m*"]
    assert [r[1] for r in iso_parts.cuts(iso_draw.Iso(doc))] == [r[1] for r in iso_parts.cuts(iso_draw.Iso(d))]
    assert [bool(g.get("approx")) for g in doc["legs"]] == [bool(g.get("approx")) for g in d["legs"]]
    assert sum(bool(it.get("approx")) for g in doc["legs"] for it in g.get("items", [])) == 3
    assert any("approximate length 950 mm" in n for n in notes) and any("approximate valve" in n for n in notes)


def test_known_line_has_no_marks(tmp_path):
    d = iso_draw.load(ROOT / "examples/pump-discharge.json")
    _, notes, _ = back(d, tmp_path)
    assert [n.split(":")[0].split(" not given")[0] for n in notes] == ["gasket thickness", "bolt size or number"]
    assert "ISO-APPROXIMATE" not in (tmp_path / "line.pcf").read_text(encoding="utf-8")


def test_assumed_elbow_gives_no_cut_length(tmp_path):
    d = offset(2000)
    del d["elbow"]
    doc, notes, warn = back(d, tmp_path)
    assert not iso_parts.cuts(iso_draw.Iso(doc)) and any("size not given" in n for n in notes) and any("assumed size" in w for w in warn)
    doc, notes, warn = back(d, tmp_path, elbow_r=1.5)                     # the user has stated the radius
    assert [r[1] for r in iso_parts.cuts(iso_draw.Iso(doc))] == [850, 1700, 850] and not notes and not warn
