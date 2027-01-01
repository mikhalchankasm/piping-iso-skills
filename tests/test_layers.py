"""Who may know about whom, and a model that does not depend on the way it is drawn."""
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/piping-isometric/scripts"
sys.path.insert(0, str(SCRIPTS))
import iso_draw
import iso_line
import iso_parts


@pytest.mark.parametrize("script", ["iso_line", "iso_dims", "iso_validate", "iso_lists", "iso_split", "iso_compare", "iso_settings", "to_pcf", "from_pcf"])
def test_no_drawing_behind_the_model(script):
    """Checks, lists and PCF must work without the drawing library."""
    code = f"import sys, {script}; print([m for m in ('ezdxf', 'matplotlib', 'iso_paper', 'iso_layout', 'iso_sheet') if m in sys.modules])"
    run = subprocess.run([sys.executable, "-c", code], cwd=SCRIPTS, capture_output=True, text=True)
    assert run.stdout.strip() == "[]", run.stdout + run.stderr


@pytest.mark.parametrize("first, second", [("NE", "U"), ("NE", "D"), ("U", "SW"), ("E", "U"), ("EU", "N")])
@pytest.mark.parametrize("view", [{}, {"x": "down-right"}])
def test_elbow_is_seen_in_space_not_on_paper(first, second, view):
    """NE and U run the same way on an isometric sheet; the elbow between them used to vanish with its welds."""
    d = {"dn": 100, "elbow": 150, "view": view, "legs": [{"from": "A", "to": "B", "go": first, "len": 2000},
                                                         {"from": "B", "to": "C", "go": second, "len": 2000}]}
    line = iso_line.Line(d)
    size = line.takeout("B")
    assert line.corner("B") and len(list(line.weld_list())) == 2
    assert [r[1] for r in iso_parts.cuts(line)] == [int(2000 - size + .5)] * 2
    sheet = iso_draw.Sheet(iso_draw.Iso(d))
    sheet.compose()
    assert len(sheet.weld_dots) == 2 and not sheet.check()


def test_straight_joint_is_no_elbow():
    d = {"dn": 100, "elbow": 150, "legs": [{"from": "A", "to": "B", "go": "N", "len": 2000}, {"from": "B", "to": "C", "go": "N", "len": 2000}]}
    assert not iso_line.Line(d).corner("B")
