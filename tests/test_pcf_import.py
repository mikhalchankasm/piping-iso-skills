"""PCF headers and material records: every spelling must give the same line."""
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/piping-isometric/scripts"
sys.path.insert(0, str(SCRIPTS))
import from_pcf

LISTED = """MATERIALS
MATERIAL-IDENTIFIER P-1
    ITEM-CODE AA10
    DESCRIPTION Pipe, invented
MATERIAL-IDENTIFIER V-1
    ITEM-CODE BB20
    DESCRIPTION Gate valve, invented
"""


def pcf(tmp_path, length="MM", bore="MM", scale=1, size="100", key="MATERIAL-IDENTIFIER", pipe="P-1", valve="V-1",
        materials=LISTED, header=None):
    def end(x):
        return f"    END-POINT {x * scale:g} 0 0 {size}\n"
    head = f"UNITS-BORE {bore}\nUNITS-CO-ORDS {length}\n" if header is None else header
    text = "ISOGEN-FILES ISOGEN.FLS\n" + head + "PIPELINE-REFERENCE TEST-1\n"
    for name, a, b, code, skey in (("PIPE", 0, 508, pipe, ""), ("VALVE", 508, 762, valve, "    SKEY VTBW\n"), ("PIPE", 762, 2540, pipe, "")):
        text += name + "\n" + end(a) + end(b) + (f"    {key} {code}\n" if code else "") + skey
    f = tmp_path / "line.pcf"
    f.write_text(text + materials, encoding="utf-8")
    return f


def facts(f):
    d, warn = from_pcf.convert(str(f))
    leg, = d["legs"]
    valve, = leg["items"]
    return {"cuts": [(p["cut"], p["dn"]) for p in leg["pieces"]], "valve": (valve["at"], valve["len"], valve["pos"], valve["text"]),
            "materials": d["materials"]}, warn


GOOD = {"cuts": [(508, 100), (1778, 100)], "valve": (635.0, 254.0, 2, ["Gate valve, invented"]),
        "materials": [{"pos": 1, "code": "AA10", "text": "Pipe, invented"}, {"pos": 2, "code": "BB20", "text": "Gate valve, invented"}]}


def test_material_identifier_and_item_code_give_the_same_line(tmp_path):
    assert facts(pcf(tmp_path)) == (GOOD, [])
    old = "MATERIALS\nITEM-CODE AA10\n    DESCRIPTION Pipe, invented\nITEM-CODE BB20\n    DESCRIPTION Gate valve, invented\n"
    assert facts(pcf(tmp_path, key="ITEM-CODE", pipe="AA10", valve="BB20", materials=old)) == (GOOD, [])
    indented = "MATERIALS\n" + "".join("    " + row.strip() + "\n" for row in LISTED.splitlines()[1:])
    assert facts(pcf(tmp_path, materials=indented)) == (GOOD, [])


def test_material_without_code_does_not_inherit_the_previous_one(tmp_path):
    f = pcf(tmp_path, materials=LISTED.replace("    ITEM-CODE BB20\n", ""))
    got, warn = facts(f)
    assert got["materials"][1:] == [{"pos": 2, "code": "V-1", "text": "Gate valve, invented"}] and not warn


def test_undescribed_material_is_reported(tmp_path):
    got, warn = facts(pcf(tmp_path, valve="V-9"))
    assert got["materials"][1:] == [{"pos": 2, "code": "V-9", "text": ""}]
    assert any("V-9" in w for w in warn)


@pytest.mark.parametrize("length, scale", [("MM", 1), ("MM-HUNDREDTHS", 100), ("INCH", 1 / 25.4)])
@pytest.mark.parametrize("bore, size", [("MM", "100"), ("INCH", "4.0000"), ("INCH-SIXTEENTH", "64")])
def test_units(tmp_path, length, scale, bore, size):
    assert facts(pcf(tmp_path, length, bore, scale, size)) == (GOOD, [])


@pytest.mark.parametrize("inches, dn", [(.5, 15), (.75, 20), (1.25, 32), (1.5, 40), (2.5, 65), (3, 80), (5, 125), (6, 150),
                                         (14, 350), (24, 600), (4.5, None), (1.1, None)])
def test_nominal_sizes(inches, dn):
    assert from_pcf.nominal(inches) == dn


def test_bore_without_dn_is_reported(tmp_path):
    got, warn = facts(pcf(tmp_path, bore="INCH", size="4.5"))
    assert got["cuts"][0] == (508, 114.3)
    assert any("4.5" in w for w in warn)


@pytest.mark.parametrize("length, bore, bad", [("MM-TENTHS", "MM", "UNITS-CO-ORDS MM-TENTHS"), ("MM", "INCH-EIGHTH", "UNITS-BORE INCH-EIGHTH")])
def test_unknown_unit_stops_the_conversion(tmp_path, length, bore, bad):
    f = pcf(tmp_path, length, bore)
    with pytest.raises(ValueError, match=bad):
        from_pcf.convert(str(f))
    run = subprocess.run([sys.executable, SCRIPTS / "from_pcf.py", f], capture_output=True, text=True)
    assert run.returncode and bad in run.stderr and "Traceback" not in run.stderr
    assert not f.with_suffix(".json").exists()


def test_missing_units_are_reported(tmp_path):
    got, warn = facts(pcf(tmp_path, header=""))
    assert got == GOOD
    assert [w.split()[0] for w in warn] == ["UNITS-CO-ORDS", "UNITS-BORE"]


WELD = "WELD\n    END-POINT 508 0 0 100\n    END-POINT 508 0 0 100\n    SKEY WW\n"


@pytest.mark.parametrize("line, more, said", [
    ("    INSULATION-SPEC HOT-50\n", "", ["insulation (HOT-50)"]),
    ("    TRACING-SPEC\n    INSULATION-SPEC   \n    INSULATION OFF\n", "", []),
    ("    TRACING ON\n", "", ["tracing"]),
    ("", WELD * 2, ["WELD records: 2"]),
    ("    TRACING-SPEC ET\n    INSULATION-SPEC H\n", WELD, ["insulation (H)", "tracing (ET)", "WELD records: 1"]),
])
def test_what_is_not_read_is_said_once(tmp_path, line, more, said):
    f = pcf(tmp_path)
    text = f.read_text(encoding="utf-8")
    text = text.replace("PIPELINE-REFERENCE TEST-1\n", "PIPELINE-REFERENCE TEST-1\n" + line).replace("MATERIALS\n", more + "MATERIALS\n", 1)
    f.write_text(text, encoding="utf-8")
    got, warn = facts(f)
    assert got == GOOD
    assert len(warn) == bool(said) and all(part in warn[0] for part in said)


def test_a_spec_of_one_part_counts(tmp_path):
    f = pcf(tmp_path)
    f.write_text(f.read_text(encoding="utf-8").replace("    SKEY VTBW\n", "    SKEY VTBW\n    INSULATION-SPEC C-30\n"), encoding="utf-8")
    assert facts(f)[1] == ["in the file but not read: insulation (C-30)"]


def test_valve_skeys_and_concise_tag_labels(tmp_path):
    text = (
        "UNITS-BORE MM\nUNITS-CO-ORDS MM\nPIPELINE-REFERENCE SKEYS\n"
        "PIPE\n    END-POINT 0 0 0 100\n    END-POINT 500 0 0 100\n    ITEM-CODE P1\n    ITEM-DESCRIPTION Pipe DN100\n"
        "VALVE\n    END-POINT 500 0 0 100 BW\n    END-POINT 750 0 0 100 BW\n    SKEY VVBW\n    TAG HV-1\n"
        "    ITEM-CODE V1\n    ITEM-DESCRIPTION Stop valve, long catalogue text\n"
        "VALVE\n    END-POINT 750 0 0 100 FL\n    END-POINT 1050 0 0 100 FL\n    SKEY VEFL\n    TAG XV-2\n"
        "    ITEM-CODE V2\n    ITEM-DESCRIPTION Gate valve, motorized\n"
        "INSTRUMENT\n    END-POINT 1050 0 0 100\n    END-POINT 1200 0 0 100\n    TAG FE-3\n    ITEM-DESCRIPTION FE-3\n"
        "MATERIALS\nITEM-CODE P1\n    DESCRIPTION Pipe DN100\nITEM-CODE V1\n    DESCRIPTION Stop valve, long catalogue text\n"
        "ITEM-CODE V2\n    DESCRIPTION Gate valve, motorized\n"
    )
    f = tmp_path / "skeys.pcf"
    f.write_text(text, encoding="utf-8")
    d, warn = from_pcf.convert(str(f))
    assert not warn
    v1, v2, inst = d["legs"][0]["items"]
    assert (v1["kind"], v1["ends"], v1["text"]) == ("globe", "bw", ["HV-1"])
    assert (v2["kind"], v2["ends"], v2.get("drive"), v2["text"]) == ("gate", "flanged", "actuator", ["XV-2"])
    assert inst["text"] == ["FE-3"]

