"""PCF out and back: nothing the parts, cut and weld lists say may get lost, and the file must be well formed."""
import copy
import json
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import from_pcf
import iso_draw
import iso_parts
import iso_validate
import to_pcf
from iso_line import Line

FILES = sorted([*ROOT.glob("examples/*.json"), *ROOT.glob("examples/books/*.json")])
LINES = [(f"{f.stem}{i or ''}", d) for f in FILES for p in [json.loads(f.read_text(encoding="utf-8"))]
         for i, d in enumerate(p.get("lines", [p]))]
POINTS = {"PIPE": 2, "ELBOW": 2, "TEE": 2, "FLANGE": 2, "VALVE": 2, "GASKET": 2, "CAP": 2, "REDUCER-CONCENTRIC": 2, "REDUCER-ECCENTRIC": 2,
          "MISC-COMPONENT": 2}
HEAD = "UNITS-BORE MM\nUNITS-CO-ORDS MM\nUNITS-BOLT-DIA MM\nUNITS-BOLT-LENGTH MM\nPIPELINE-REFERENCE TEST\n"


def back(d, tmp_path, notes=None):
    f = tmp_path / "line.pcf"
    f.write_text(to_pcf.convert(d, notes=notes), encoding="utf-8")
    doc, warn = from_pcf.convert(str(f), d.get("lang", "en"))
    if "specification" in d:
        doc["specification"] = d["specification"]
    assert not iso_validate.check(copy.deepcopy(doc))[0]
    return doc, warn


def read(text, tmp_path, lang="en"):
    f = tmp_path / "read.pcf"
    f.write_text(text, encoding="utf-8")
    return from_pcf.convert(str(f), lang)


def lists(d):
    line = Line(copy.deepcopy(d))
    return (sorted(tuple(p) for p in iso_parts.collect(line)), sorted((r[1], r[-1]) for r in iso_parts.cuts(line)), len(list(line.weld_list())))


def rows(d):
    return {(p.kind, p.text): (p.pos, p.qty) for p in iso_parts.collect(Line(copy.deepcopy(d)))}


@pytest.mark.parametrize("d", [d for _, d in LINES], ids=[name for name, _ in LINES])
def test_examples_come_back_whole(d, tmp_path):
    doc, warn = back(d, tmp_path)
    assert lists(doc) == lists(d) and not warn
    again, _ = back(doc, tmp_path)
    assert lists(again) == lists(d)


@pytest.mark.parametrize("d", [d for _, d in LINES], ids=[name for name, _ in LINES])
def test_export_is_well_formed(d, tmp_path):
    text = to_pcf.convert(d)
    assert "\t" not in text and max(map(len, text.splitlines())) <= 1024
    f = tmp_path / "line.pcf"
    f.write_text(text, encoding="utf-8")
    bl = from_pcf.blocks(f)
    start = [k for k, _, _ in bl].index("MATERIALS") if "MATERIALS" in text else len(bl)
    listed = [v for k, v, _ in bl[start:] if k == "MATERIAL-IDENTIFIER"]
    used = {v for k, _, sub in bl[:start] for k2, v in sub if k2 == "MATERIAL-IDENTIFIER"}
    assert len(listed) == len(set(listed)) and set(listed) == used
    owners = [v for _, _, sub in bl for k, v in sub if k == "COMPONENT-IDENTIFIER"]
    assert len(owners) == len(set(owners))
    faces = []
    for k, _, sub in bl[:start]:
        fields = [k2 for k2, _ in sub]
        assert fields.count("END-POINT") == POINTS.get(k, 0), k
        faces += [[float(x) for x in v.split()[:3]] for k2, v in sub if k2 == "END-POINT" and k in ("FLANGE", "VALVE", "GASKET")]
        if k in ("ELBOW", "TEE", "FLANGE", "CAP") or k.startswith("REDUCER"):
            assert "SKEY" in fields
    for k, _, sub in bl[:start]:
        a = dict(sub)
        if k == "BOLT":
            assert any(math.dist([float(x) for x in a["CO-ORDS"].split()], p) < .001 for p in faces)
        if "MASTER-COMPONENT-IDENTIFIER" in a:
            assert a["MASTER-COMPONENT-IDENTIFIER"] in owners


def test_capped_end_keeps_its_cap_and_weld(tmp_path):
    d = {"dn": 50, "elbow": 76, "legs": [{"from": "A", "to": "B", "go": "E", "len": 1000}, {"from": "B", "to": "C", "go": "N", "len": 800}],
         "ends": {"A": {"type": "open"}, "C": {"type": "cap"}}}
    notes = []
    doc, warn = back(d, tmp_path, notes)
    text = (tmp_path / "line.pcf").read_text(encoding="utf-8")
    assert "END-POSITION-CLOSED" in text and "KABW" in text and any("cap length" in n for n in notes)
    assert lists(doc) == lists(d) and lists(d)[2] == 3 and not warn
    free = "    END-POINT 1000.0000 {} 0.0000 50.0000\n    SKEY KABW"
    assert free.format("800.1000") in text
    long, _ = read(text.replace(free.format("800.1000"), free.format("840.0000")), tmp_path)
    assert [(it["type"], it["len"]) for g in long["legs"] for it in g.get("items", [])] == [("cap", 40)]
    assert lists(long)[1:] == lists(d)[1:]


@pytest.mark.parametrize("as_item", [True, False])
@pytest.mark.parametrize("at_start", [True, False])
def test_cap_of_unknown_length_points_out_of_the_line(tmp_path, at_start, as_item):
    """Both ends at one point: AutoCAD Plant 3D 2027 puts such a cap into the origin."""
    leg = {"from": "A", "to": "B", "go": "E", "len": 1000}
    if as_item:
        leg["items"] = [{"type": "cap", "at": 0 if at_start else 1000}]
    d = {"dn": 50, "elbow": 76, "origin": [100, 200, 300], "legs": [leg], "ends": {"A": {"type": "open"}, "B": {"type": "open"}}}
    if not as_item:
        d["ends"]["A" if at_start else "B"] = {"type": "cap"}
    doc, warn = back(d, tmp_path)
    cap, = [sub for k, _, sub in from_pcf.blocks(tmp_path / "line.pcf") if k == "CAP"]
    welded, free = [v.split() for k, v in cap if k == "END-POINT"]
    assert welded[-1] == "BW" and len(free) == 4
    assert float(free[0]) - float(welded[0]) == pytest.approx(-.1 if at_start else .1)
    assert lists(doc) == lists(d) and lists(d)[2] == 1 and not warn


def test_every_part_carries_its_description():
    """Plant 3D shows ITEM-DESCRIPTION and leaves the text of MATERIALS out."""
    d = {"dn": 50, "pipe_pos": 1, "legs": [{"from": "A", "to": "B", "go": "E", "len": 1000, "items": [
            {"type": "flange", "at": 400, "len": 50, "joint": [2, 3, 4]}, {"type": "valve", "at": 525, "len": 200, "pos": 5}]}],
         "ends": {"A": {"type": "open"}, "B": {"type": "open"}},
         "materials": [{"pos": 1, "text": "Pipe"}, {"pos": 2, "text": "Flange,\nneck"}, {"pos": 3, "text": "Gasket"}, {"pos": 4, "text": "Bolts"}, {"pos": 5, "text": ""}]}
    body = to_pcf.convert(d).split("\nMATERIALS\n")[0]
    for pos, text in ((1, "Pipe"), (2, "Flange, neck"), (3, "Gasket"), (4, "Bolts")):
        assert f"    MATERIAL-IDENTIFIER {pos}\n    ITEM-DESCRIPTION {text}\n" in body
    assert "ITEM-DESCRIPTION \n" not in body and body.count("ITEM-DESCRIPTION") == body.count("MATERIAL-IDENTIFIER") - 1


# ---- joints
def end(x, code=""):
    return f"    END-POINT {x} 0 0 100 {code}".rstrip() + "\n"


def part(name, a, b, material="", ca="", cb="", more=""):
    return f"{name}\n{end(a, ca)}{end(b, cb)}" + (f"    MATERIAL-IDENTIFIER {material}\n" if material else "") + more


BOLT = "    BOLT-DIA 16\n    BOLT-LENGTH 90\n    BOLT-QUANTITY 8\n    MATERIAL-IDENTIFIER 12\n"
MATERIALS = "MATERIALS\n" + "".join(f"MATERIAL-IDENTIFIER {n}\n    DESCRIPTION {text}\n" for n, text in (
    (3, "Valve, invented"), (5, "Pipe, invented"), (7, "Flange, invented"), (9, "Gasket, invented"), (12, "Studs, invented")))
GASKET = part("GASKET", 1052, 1055, 9, more="    COMPONENT-IDENTIFIER 11\n")


def joint(bolt, gasket=GASKET, units=HEAD):
    return (units + part("PIPE", 0, 1000, 5) + part("FLANGE", 1000, 1052, 7, "BW", "FL") + gasket + bolt
            + part("VALVE", 1055, 1284, 3, "FL", "FL", "    SKEY VTFL\n") + part("PIPE", 1284, 3000, 5) + MATERIALS)


@pytest.mark.parametrize("bolt", ["BOLT\n    CO-ORDS 1055 0 0\n" + BOLT, "BOLT\n    CO-ORDS 1052 0 0\n" + BOLT,
                                  "BOLT\n    MASTER-COMPONENT-IDENTIFIER 11\n" + BOLT])
def test_gasket_and_bolts_find_their_flange(bolt, tmp_path):
    d, warn = read(joint(bolt), tmp_path)
    flange, valve = d["legs"][0]["items"]
    assert not warn and flange["joint"] == [7, 9, 12] and flange["gasket"] == 3 and flange["len"] == 55
    assert valve["len"] == 229                                        # the gasket belongs to the flange
    assert rows(d) == {("pipe", "Pipe, invented"): ("5", "2.716 m"), ("flange", "Flange, invented"): ("7", "1"),
                       ("valve gate", "Valve, invented"): ("3", "1"), ("gasket", "Gasket, invented"): ("9", "1"),
                       ("bolt set", "Studs, invented, M16×90, 8 pcs"): ("12", "1")}
    text = to_pcf.convert(d)
    assert "GASKET\n    END-POINT 1052.0000 0.0000 0.0000 100.0000\n    END-POINT 1055.0000" in text
    assert "BOLT-DIA 16\n    BOLT-LENGTH 90\n    BOLT-QUANTITY 8" in text
    assert lists(back(d, tmp_path)[0]) == lists(d)


def test_bolts_written_inside_the_gasket(tmp_path):
    gasket = GASKET + "    BOLT-ITEM-CODE B-1\n    BOLT-ITEM-DESCRIPTION Studs\n    BOLT-DIA 16\n    BOLT-LENGTH 90\n    BOLT-QUANTITY 4\n"
    d, warn = read(joint("", gasket), tmp_path)
    assert not warn and ("bolt set", "Studs, M16×90, 4 pcs") in rows(d)


def test_bolts_without_gasket_or_material(tmp_path):
    text = joint("BOLT\n    CO-ORDS 1055 0 0\n    BOLT-QUANTITY 8\n", "").replace("END-POINT 1055", "END-POINT 1052").replace("CO-ORDS 1055", "CO-ORDS 1052")
    d, _ = read(text, tmp_path)
    assert d["legs"][0]["items"][0]["joint"] == [7, None, 1]
    found = rows(d)
    assert ("bolt set", "Bolt set, 8 pcs") in found and not any(kind == "gasket" for kind, _ in found)
    sheet = iso_draw.Sheet(iso_draw.Iso(d))
    sheet.compose()
    assert not any("None" in str(lb["rows"]) for lb in sheet.labels)


def test_joint_without_flange_sits_on_a_mark(tmp_path):
    text = (HEAD + part("PIPE", 0, 1000, 5) + part("VALVE", 1000, 1229, 3, "FL", "FL", "    SKEY VTFL\n") + "BOLT\n    CO-ORDS 1000 0 0\n" + BOLT
            + part("PIPE", 1229, 3000, 5) + MATERIALS)
    d, warn = read(text, tmp_path)
    assert not warn and rows(d)["bolt set", "Studs, invented, M16×90, 8 pcs"] == ("12", "1")
    assert lists(back(d, tmp_path)[0]) == lists(d)


def test_two_bolt_records_are_one_set(tmp_path):
    second = "BOLT\n    CO-ORDS 1055 0 0\n    BOLT-QUANTITY 16\n    ITEM-CODE NUT\n    ITEM-DESCRIPTION Nut M16\n"
    d, warn = read(joint("BOLT\n    CO-ORDS 1055 0 0\n" + BOLT + second), tmp_path)
    assert any("more than one BOLT" in w for w in warn)
    assert ("bolt set", "Studs, invented, M16×90, 8 pcs + Nut M16, 16 pcs") in rows(d)


def test_bolt_units(tmp_path):
    inch = HEAD.replace("DIA MM", "DIA INCH").replace("LENGTH MM", "LENGTH INCH")
    bolt = "BOLT\n    CO-ORDS 1055 0 0\n" + BOLT.replace("DIA 16", "DIA 0.625").replace("LENGTH 90", "LENGTH 3.5")
    d, warn = read(joint(bolt, units=inch), tmp_path)
    assert not warn and d["materials"][-1]["bolts"] == {"count": 8, "dia": 15.875, "len": 88.9}
    assert ("bolt set", 'Studs, invented, 5/8"×88.9, 8 pcs') in rows(d)
    with pytest.raises(ValueError, match="UNITS-BOLT-DIA FEET"):
        read(joint(bolt, units=inch.replace("DIA INCH", "DIA FEET")), tmp_path)


@pytest.mark.parametrize("text, shown", [("Stud M16x90", "Stud M16x90, 8 pcs"), ("8 pcs M16×90", "8 pcs M16×90"), ("Stud M16x120", "Stud M16x120, M16×90, 8 pcs"),
                                         ("", "M16×90, 8 pcs")])
def test_bolt_size_is_said_once(text, shown):
    assert iso_parts.material_text({"text": text, "bolts": {"count": 8, "dia": 16, "len": 90}}) == shown


@pytest.mark.parametrize("bolts", [{"count": 0}, {"count": 2.5}, {"dia": -1}, {"diameter": 16}, 8])
def test_wrong_bolt_data_is_an_error(bolts):
    d = {"dn": 80, "legs": [{"from": "A", "to": "B", "go": "E", "len": 900}], "materials": [{"pos": 1, "text": "Studs", "bolts": bolts}]}
    assert any("bolts" in e for e in iso_validate.check(d)[0])


# ---- pipe positions
def test_pipe_code_in_two_sizes_gets_two_positions(tmp_path):
    text = (HEAD + part("PIPE", 0, 1000, 5) + "REDUCER-CONCENTRIC\n" + end(1000) + "    END-POINT 1100 0 0 50\n"
            + "PIPE\n    END-POINT 1100 0 0 50\n    END-POINT 2000 0 0 50\n    MATERIAL-IDENTIFIER 5\n" + MATERIALS)
    d, warn = read(text, tmp_path)
    assert not warn and not iso_validate.check(d)[0]
    assert [(p.pos, p.text, p.qty) for p in iso_parts.collect(Line(d)) if p.kind == "pipe"] == [
        ("1", "Pipe, invented DN50", "0.9 m"), ("5", "Pipe, invented DN100", "1 m")]


def test_two_pipe_materials_in_one_leg(tmp_path):
    d, _ = read(HEAD + part("PIPE", 0, 1000, 5) + part("PIPE", 1000, 3000, 7) + MATERIALS.replace("Flange", "Pipe thick"), tmp_path)
    leg, = d["legs"]
    assert [p["pos"] for p in leg["pieces"]] == [5, 7] and "pipe_pos" not in leg
    assert {q: n for (_, _), (q, n) in rows(d).items()} == {"5": "1 m", "7": "2 m"}
    assert lists(back(d, tmp_path)[0]) == lists(d)
    d["specification"] = True
    sheet = iso_draw.Sheet(iso_draw.Iso(d))
    sheet.compose()
    assert not iso_validate.check(d)[0] and sorted(sheet.pipe_callouts().values()) == ["5", "7"]
    d["legs"][0]["pieces"][1]["dn"] = 100
    d["pipe_pos"] = d["legs"][0]["pieces"][1].pop("pos")
    assert {q for _, (q, _) in rows(d).items()} == {"5", "7"}


def test_support_assembly_and_shared_bearing(tmp_path):
    d = {"dn": 80, "elbow": 120, "legs": [{"from": "A", "to": "B", "go": "E", "len": 2000, "items": [
        {"type": "support", "kind": "rest", "at": 500, "pos": [7, 7, 8]}, {"type": "support", "kind": "bearing", "at": 1500, "traverse_id": "T-1", "od": 89}]}],
         "materials": [{"pos": 7, "text": "Post"}, {"pos": 8, "text": "Beam"}]}
    doc, warn = back(d, tmp_path)
    first, second = doc["legs"][0]["items"]
    assert not warn and first["pos"] == [7, 7, 8] and (second["traverse_id"], second["od"]) == ("T-1", 89)
    assert lists(doc) == lists(d)


def test_connected_olet_and_fitting_only_branch_keep_positions_and_round_trip(tmp_path):
    text = (
        HEAD
        + "PIPE\n    END-POINT 0 0 0 100\n    END-POINT 2000 0 0 100\n    ITEM-CODE P100\n    ITEM-DESCRIPTION Pipe DN100\n"
        + "OLET\n    CENTRE-POINT 1000 0 0\n    BRANCH1-POINT 1000 0 120 15\n    SKEY WTBW\n    ITEM-CODE OL15\n    ITEM-DESCRIPTION Weldolet 100x15\n"
        + "BEND\n    END-POINT 1000 0 120 15 BW\n    END-POINT 1060 0 180 15 BW\n    CENTRE-POINT 1000 0 180\n    SKEY PB1D\n"
        + "    ITEM-CODE BD15\n    ITEM-DESCRIPTION Bent tube DN15\n"
        + "VALVE\n    END-POINT 1060 0 180 15 BW\n    END-POINT 1170 0 180 15 BW\n    SKEY VVBW\n    TAG PI-V1\n"
        + "    ITEM-CODE VV15\n    ITEM-DESCRIPTION Root valve DN15\n"
        + "INSTRUMENT\n    END-POINT 1170 0 180 15\n    END-POINT 1170 0 180 15\n    TAG PI-101\n"
        + "    ITEM-CODE PG15\n    ITEM-DESCRIPTION Pressure gauge\n"
        + "MATERIALS\n"
        + "ITEM-CODE P100\n    DESCRIPTION Pipe DN100\n"
        + "ITEM-CODE OL15\n    DESCRIPTION Weldolet 100x15\n"
        + "ITEM-CODE BD15\n    DESCRIPTION Bent tube DN15\n"
        + "ITEM-CODE VV15\n    DESCRIPTION Root valve DN15\n"
        + "ITEM-CODE PG15\n    DESCRIPTION Pressure gauge\n"
    )
    d, warn = read(text, tmp_path)
    assert not warn
    d["specification"] = True
    d["dimensions"] = {"detail": "all"}
    err, vwarn = iso_validate.check(copy.deepcopy(d))
    assert not err and not vwarn
    got = rows(d)
    assert got == {
        ("pipe", "Pipe DN100"): ("1", "2 m"),
        ("olet", "Weldolet 100x15"): ("2", "1"),
        ("elbow", "Bent tube DN15"): ("3", "1"),
        ("valve globe", "Root valve DN15"): ("4", "1"),
        ("box", "Pressure gauge"): ("5", "1"),
    }
    sheet = iso_draw.Sheet(iso_draw.Iso(copy.deepcopy(d)))
    sheet.compose()
    assert not sheet.check()
    # Exporting to PCF names the zero-length gauge left out and round-trips the connected OLET, pipe cuts and fittings cleanly.
    notes = []
    exported = to_pcf.convert(copy.deepcopy(d), notes=notes)
    assert any("mark at" in n and "no length" in n for n in notes)
    assert "OLET\n" in exported and "TEE\n" not in exported
    again, rwarn = read(exported, tmp_path)
    again["specification"] = True
    assert not rwarn and not iso_validate.check(copy.deepcopy(again))[0]
    expected_without_zero_len = {k: v for k, v in got.items() if k[0] != "box"}
    assert rows(again) == expected_without_zero_len


def test_actuator_drive_and_zero_length_orifice_from_pcf(tmp_path):
    text = (
        HEAD
        + "PIPE\n    END-POINT 0 0 0 100\n    END-POINT 1000 0 0 100\n    MATERIAL-IDENTIFIER 1\n"
        + "ORIFICE\n    END-POINT 500 0 0 100\n    END-POINT 500 0 0 100\n    TAG FE-1\n    MATERIAL-IDENTIFIER 2\n"
        + "VALVE\n    END-POINT 1000 0 0 100 BW\n    END-POINT 1300 0 0 100 BW\n    SKEY VTBW\n    TAG XV-1\n"
        + "    COMPONENT-ATTRIBUTE9 ISO-VALVE-DRIVE=actuator\n    MATERIAL-IDENTIFIER 3\n"
        + "PIPE\n    END-POINT 1300 0 0 100\n    END-POINT 2000 0 0 100\n    MATERIAL-IDENTIFIER 1\n"
        + "MATERIALS\nMATERIAL-IDENTIFIER 1\n    DESCRIPTION Pipe DN100\n"
        + "MATERIAL-IDENTIFIER 2\n    DESCRIPTION Orifice plate\n"
        + "MATERIAL-IDENTIFIER 3\n    DESCRIPTION Actuated gate valve\n"
    )
    d, warn = read(text, tmp_path)
    assert not warn and not iso_validate.check(copy.deepcopy(d))[0]
    items = [it for g in d["legs"] for it in g.get("items", [])]
    orifice = next(it for it in items if it["type"] == "orifice")
    valve = next(it for it in items if it["type"] == "valve")
    assert "len" not in orifice and orifice["pos"] == 2 and orifice["text"] == ["FE-1"]
    assert valve["drive"] == "actuator" and valve["text"] == ["XV-1"]
    # Round-trip keeps actuator drive and tag without duplicating description
    d_with_len = copy.deepcopy(d)
    for g in d_with_len["legs"]:
        g["items"] = [it for it in g.get("items", []) if it["type"] != "orifice"]
    back_doc, back_warn = back(d_with_len, tmp_path)
    back_valve = next(it for g in back_doc["legs"] for it in g.get("items", []) if it["type"] == "valve")
    assert not back_warn and back_valve.get("drive") == "actuator" and back_valve["text"] == ["XV-1"]


def test_diagonal_elbow_to_elbow_weld_with_millimetre_thousandths_round_trips(tmp_path):
    # 30 / sqrt(2) = 21.213 and 75 / sqrt(2) = 53.033 at 3-decimal PCF precision give
    # hypot(74.246, 74.246) = 104.9997 mm < 30 + 75 = 105.0 mm by 0.0003 mm.
    text = (
        HEAD
        + "PIPE\n    END-POINT 0 0 0 50\n    END-POINT 0 0 295.754 50\n    MATERIAL-IDENTIFIER 1\n"
        + "ELBOW\n    END-POINT 0 0 295.754 50 BW\n    END-POINT 0 21.213 346.967 50 BW\n"
        + "    CENTRE-POINT 0 0 325.754\n    SKEY ELBW\n    MATERIAL-IDENTIFIER 2\n"
        + "ELBOW\n    END-POINT 0 21.213 346.967 50 BW\n    END-POINT 75 74.246 400 50 BW\n"
        + "    CENTRE-POINT 0 74.246 400\n    SKEY ELBW\n    MATERIAL-IDENTIFIER 3\n"
        + "PIPE\n    END-POINT 75 74.246 400 50\n    END-POINT 500 74.246 400 50\n    MATERIAL-IDENTIFIER 1\n"
        + "MATERIALS\nMATERIAL-IDENTIFIER 1\n    DESCRIPTION Pipe DN50\n"
        + "MATERIAL-IDENTIFIER 2\n    DESCRIPTION Elbow 45 DN50\n"
        + "MATERIAL-IDENTIFIER 3\n    DESCRIPTION Elbow 90 DN50\n"
    )
    d, warn = read(text, tmp_path)
    assert not warn and not iso_validate.check(copy.deepcopy(d))[0]
    again, rwarn = back(d, tmp_path)
    assert not rwarn and not iso_validate.check(copy.deepcopy(again))[0]


