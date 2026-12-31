"""Offline Navis Helper selection -> iso.json. Ports are explicit, never guessed from a box."""
import argparse
import csv
import json
import math
import re
from pathlib import Path

import numpy as np

import iso_validate
import route


PORTS = {"pipe": "pq", "tee": "pqcb", "elbow": "pqc", "support": "c", "olet": "cb"}


def property_index(selection, snapshot):
    """Index a complete item_properties_by_handle snapshot, preserving occurrence identity."""
    if not isinstance(snapshot, dict) or any(snapshot.get(k) != selection.get(k) for k in ("document", "frame")):
        raise ValueError("property snapshot document or frame mismatch")
    if snapshot.get("partial") or not snapshot.get("results"):
        raise ValueError("incomplete property snapshot")
    index = {}
    for group in snapshot["results"]:
        items = group.get("items", [])
        if (group.get("itemsTruncated") or group.get("propertiesTruncated") or not items
                or group.get("itemCount", len(items)) != len(items)):
            raise ValueError("truncated or empty property result")
        for item in items:
            key = (item.get("sourceFile"), item.get("path"))
            if not all(key) or key in index:
                raise ValueError("missing or duplicate property occurrence")
            index[key] = item.get("categories", [])
    return index


def read_ports(part, categories, mapping):
    """Only explicitly mapped, numeric world coordinates are accepted. No inference from transforms."""
    if not isinstance(mapping, dict) or not isinstance(mapping.get("category"), str) or not mapping["category"]:
        raise ValueError("expected a named property category")
    scale = mapping.get("mm_per_unit")
    if type(scale) not in (int, float) or not math.isfinite(scale) or scale <= 0:
        raise ValueError("set positive mm_per_unit for the connector properties")

    def pick(rows, field):
        hits = [r for r in rows if field and field in (r.get("displayName"), r.get("internalName"))]
        if len(hits) != 1:
            raise ValueError(f"missing or ambiguous property {field!r}")
        return hits[0]

    category = pick(categories, mapping["category"])
    props = category.get("properties", [])

    def number(field):
        value = pick(props, field).get("value")
        if isinstance(value, str):
            value = re.sub(r"^(?:DoubleLength|Double|Int32|Int64):\s*", "", value.strip())
            if not re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?(?:[Ee][+-]?\d+)?", value):
                raise ValueError(f"expected a numeric property {field!r}")
            value = float(value.replace(",", "."))
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"expected a finite property {field!r}")
        return value

    for key in PORTS.get(part["type"], "pq"):
        fields = mapping.get(key)
        if not isinstance(fields, list) or len(fields) != 3 or not all(isinstance(s, str) for s in fields) or len(set(fields)) != 3:
            raise ValueError(f"map three distinct XYZ properties for {key}")
        if key in part:
            raise ValueError(f"duplicate sources for port {key}")
        part[key] = [number(field) * scale for field in fields]
    if "dn" in mapping:
        dn = number(mapping["dn"])
        if dn <= 0 or "dn" in part and dn != part["dn"]:
            raise ValueError("invalid or conflicting DN property")
        part["dn"] = dn


def read_boxes(path):
    """Read export_subtree_bounding_boxes CSV. Keep paths, including occurrence suffixes."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            yield {**{k: row[k] for k in ("path", "source_file", "name")},
                   "min": [float(row["min_" + a]) for a in "xyz"],
                   "max": [float(row["max_" + a]) for a in "xyz"]}


def convert(selection, boxes, tol=0.5, *, properties=None):
    """Return a connected route or an actionable list of unresolved source rows."""
    errors, parts, seen = [], [], set()
    if selection.get("units") != "mm" or not selection.get("frame") or not selection.get("document"):
        return None, ["expected mm, frame and document for this export"]
    maps = selection.get("property_map", {})
    if not isinstance(maps, dict) or bool(maps) != (properties is not None):
        return None, ["provide both property_map and a property snapshot"]
    try:
        index = property_index(selection, properties) if maps else {}
    except ValueError as exc:
        return None, [str(exc)]
    by_path = {}
    for row in boxes:
        k = (row["source_file"], row["path"])
        by_path[k] = None if k in by_path else row
    for idx, item in enumerate(selection.get("components", []), 1):
        name = item.get("path", "")
        k = (item.get("source_file"), name)
        row = by_path.get(k)
        if not row or k in seen:
            errors.append(f"{name}: missing or ambiguous occurrence")
            continue
        seen.add(k)
        part = dict(item.get("geometry", {}))
        kind = part.get("type")
        if kind not in PORTS and kind not in route.INLINE:
            errors.append(f"{name}: missing or unsupported component type")
            continue
        if kind in maps:
            try:
                read_ports(part, index.get(k, []), maps[kind])
            except ValueError as exc:
                errors.append(f"{name}: {exc}")
                continue
        lo, hi = np.array(row["min"]), np.array(row["max"])
        if not np.isfinite([lo, hi]).all() or np.any(lo > hi):
            errors.append(f"{name}: invalid bounds")
            continue
        before = len(errors)
        for field in PORTS.get(kind, "pq"):
            try:
                pt = np.asarray(part.get(field), dtype=float)
            except (ValueError, TypeError):
                errors.append(f"{name}: invalid XYZ for {field}")
                continue
            if pt.shape != (3,) or not np.isfinite(pt).all():
                errors.append(f"{name}: missing XYZ for {field}")
            elif not ((lo - tol <= pt).all() and (pt <= hi + tol).all()):
                errors.append(f"{name}: {field} outside bounds, check units and frame")
            else:
                part[field] = pt.tolist()
        if kind == "pipe" and (type(part.get("dn")) not in (int, float) or
                               not np.isfinite(part["dn"]) or part["dn"] <= 0):
            errors.append(f"{name}: missing DN")
        if len(errors) != before:
            continue
        if "p" in part and "q" in part and np.linalg.norm(np.subtract(part["p"], part["q"])) <= tol:
            errors.append(f"{name}: coincident ports")
            continue
        if kind == "pipe":
            p, q = np.array(part["p"]), np.array(part["q"])
            u = route.unit(q - p)
            axis = int(np.argmax(abs(u)))
            if abs(u[axis]) > 1 - 1e-9:
                # Confirm both ends and the centreline of an axis-aligned straight cylinder.
                if (np.max(abs(p + q - lo - hi)) > 2 * tol or
                        abs(abs(q[axis] - p[axis]) - (hi - lo)[axis]) > tol):
                    errors.append(f"{name}: centreline disagrees with exported pipe bounds")
        part.update(name=row["name"], source_id=idx)
        parts.append(part)
    if errors or not parts:
        return None, errors or ["empty selection"]
    if not any(part["type"] == "pipe" for part in parts):
        return None, ["selection contains no pipe"]
    try:
        doc, warnings = route.build(parts, tol, selection.get("lang", "en"), selection.get("start"))
    except SystemExit as exc:
        return None, [str(exc)]
    if warnings:
        return None, warnings
    doc.update(title=selection.get("title", ""), source="Navis Helper: " + selection["document"],
               frame=selection["frame"], source_items=[dict(id=i, path=x["path"], source_file=x["source_file"],
                                         source="Navis Helper properties" if x["geometry"]["type"] in maps else x.get("source", "selected ports"))
                                                      for i, x in enumerate(selection["components"], 1)])
    if maps:
        doc["property_map"] = maps
    errors, warnings = iso_validate.check(doc)
    return (None if errors else doc), errors + warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("csv")
    ap.add_argument("selection", type=Path)
    ap.add_argument("--properties", type=Path, help="complete Navis Helper property snapshot with document and frame")
    ap.add_argument("-o", "--out", type=Path, required=True)
    args = ap.parse_args()
    properties = json.loads(args.properties.read_text(encoding="utf-8-sig")) if args.properties else None
    d, issues = convert(json.loads(args.selection.read_text(encoding="utf-8-sig")), read_boxes(args.csv), properties=properties)
    for issue in issues:
        print(issue)
    if d is None:
        raise SystemExit("Selection needs review. No drawing issued.")
    args.out.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
