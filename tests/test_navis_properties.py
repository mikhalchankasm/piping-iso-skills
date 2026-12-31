"""Fictitious Navis Helper property snapshots, no model or host required."""
import copy
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/piping-isometric/scripts"))
import from_navis
import iso_draw
import iso_parts


def fixture():
    context = dict(document="Invented.nwd", frame="World XYZ")
    selection = dict(**context, units="mm", components=[], property_map={
        "pipe": {"category": "Ports", "mm_per_unit": 1000, "p": ["ax", "ay", "az"],
                 "q": ["bx", "by", "bz"], "dn": "Nominal size"}})
    boxes, items = [], []
    for i in range(2):
        key = dict(source_file="Assembly", path=f"Run / Tube_{i}")
        selection["components"].append(dict(**key, geometry={"type": "pipe"}))
        boxes.append(dict(**key, name="Tube", min=[1000*i, -25, 75], max=[1000*i+1000, 25, 125]))
        values = {"ax": i, "ay": 0, "az": "DoubleLength:0,1", "bx": i+1,
                  "by": 0, "bz": "Double:1E-1", "Nominal size": "Int32:40"}
        props = [dict(displayName=name, value=value) for name, value in values.items()]
        items.append(dict(sourceFile="Assembly", path=key["path"],
                          categories=[dict(internalName="Ports", properties=props)]))
    snapshot = dict(**context, partial=False, results=[dict(itemCount=2, items=items)])
    return selection, boxes, snapshot


def test_ports_without_step():
    selection, boxes, snapshot = fixture()
    before = copy.deepcopy(selection)
    doc, issues = from_navis.convert(selection, boxes, properties=snapshot)
    assert not issues and selection == before
    assert doc["points"] == {"N1": [0, 0, 100], "N2": [2000, 0, 100]}
    assert all(x["source"] == "Navis Helper properties" for x in doc["source_items"])
    assert [(r[1], r[4]) for r in iso_parts.cuts(iso_draw.Iso(doc))] == [(1000, 40), (1000, 40)]


@pytest.mark.parametrize("fault", ["document", "frame", "partial", "truncated", "duplicate", "scale",
                                   "missing", "nonnumeric", "ambiguous", "conflict", "path", "transform"])
def test_reject_unverified_ports(fault):
    selection, boxes, snapshot = fixture()
    group = snapshot["results"][0]
    item = group["items"][0]
    props = item["categories"][0]["properties"]
    if fault in ("document", "frame"):
        snapshot[fault] = "different"
    elif fault == "partial":
        snapshot["partial"] = True
    elif fault == "truncated":
        group["propertiesTruncated"] = True
    elif fault == "duplicate":
        group["items"][1] = item
    elif fault == "scale":
        selection["property_map"]["pipe"]["mm_per_unit"] = 1
    elif fault == "missing":
        props.pop()
    elif fault == "nonnumeric":
        props[0]["value"] = "0 m"
    elif fault == "ambiguous":
        props.append(props[0])
    elif fault == "conflict":
        selection["components"][0]["geometry"]["p"] = [0, 0, 100]
    elif fault == "path":
        item["path"] = "Other / Tube_0"
    elif fault == "transform":
        item["categories"] = [{"displayName": "Transform", "properties": props}]
    doc, issues = from_navis.convert(selection, boxes, properties=snapshot)
    assert not doc and issues
