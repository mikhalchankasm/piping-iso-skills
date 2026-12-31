"""Shared crossbeams. Each independent line owns its clamps, each frame owns its steel."""
import copy
import csv
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np

import iso_book
import iso_check
import iso_draw
import iso_lists
import iso_parts
import iso_schema
import iso_validate
from iso_draw import V, tw


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def label(x):
    return isinstance(x, str) and x and x == x.strip() and x.isprintable()


def indexed(rows, name):
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"provide a nonempty list of {name}")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not label(row.get("id")) or row["id"] in result:
            raise ValueError(f"{name} require unique string ids")
        result[row["id"]] = row
    return result


def beam(frame):
    tag = frame["id"]
    axis = frame.get("axis")
    if not (isinstance(axis, list) and len(axis) == 2 and all(
            isinstance(p, list) and len(p) == 3 and all(map(number, p)) for p in axis)):
        raise ValueError(f"{tag}: axis requires two XYZ points in mm")
    a, b = np.array(axis, float)
    length = float(np.linalg.norm(b - a))
    if not length or a[2] != b[2]:
        raise ValueError(f"{tag}: provide a horizontal top axis")
    members = frame.get("members")
    if not isinstance(members, list) or not members:
        raise ValueError(f"{tag}: missing members")
    positions = set()
    for m in members:
        if (not isinstance(m, dict) or not label(m.get("text")) or
                not (label(m.get("pos")) or type(m.get("pos")) is int) or
                str(m["pos"]) in positions or type(m.get("qty")) is not int or m["qty"] <= 0):
            raise ValueError(f"{tag}: members need unique positions, text and positive integer qty")
        positions.add(str(m["pos"]))
    return dict(id=tag, axis=axis, length=length, members=members, contacts=[],
                member_ids=frame.get("member_ids", []))


def contact(frame, line, iso, g, it):
    tag = it["support_id"]
    where = f"{frame['id']} / {line} / {tag}"
    at, od = it["at"], it.get("od")
    if not number(od) or od <= 0:
        raise ValueError(f"{where}: supply actual outside diameter od in mm")
    if (not number(at) or not 0 < at < g["L"] or
            any(item.get("len") and item["s"][0] <= at <= item["s"][1] for item in g["items"]) or
            any(dist < (iso.takeout(n, g) or 0)
                for n, dist in ((g["a"], at), (g["b"], g["L"] - at)))):
        raise ValueError(f"{where}: contact must be on a straight pipe")
    a, b = np.array(frame["axis"], float)
    u = (b - a) / frame["length"]
    pipe = (iso.pts[g["b"]] - iso.pts[g["a"]]) / g["L"]
    if abs(pipe[2]) > 1e-5 or abs(u.dot(pipe)) > 1e-5:
        raise ValueError(f"{where}: pipe must be horizontal and perpendicular to beam")
    xyz = iso.model_point(g, at)
    station = float((xyz - a).dot(u))
    if not 0 < station < frame["length"]:
        raise ValueError(f"{where}: axis outside traverse")
    residual = xyz - V(0, 0, od / 2) - (a + station * u)
    if not np.isfinite(residual).all() or np.linalg.norm(residual) > .5:
        raise ValueError(f"{where}: pipe bottom misses beam axis by {np.linalg.norm(residual):.3f} mm")
    return dict(line=line, support=tag, station=station, xyz=xyz.tolist(), od=od,
                dn=iso_parts.bore_at(g, at, iso.d.get("dn")), pipe_id=it.get("pipe_id"),
                approx=bool(g["g"].get("approx") or it.get("approx")), at=at)


def prepare(data):
    """Validate references and common world coordinates before issuing any files."""
    lang = data.get("lang", "en")
    errors, unused = iso_schema.check_project(data)
    if errors:
        raise ValueError("; ".join(errors))
    frames = {tag: beam(f) for tag, f in indexed(data.get("traverses"), "traverses").items()}
    lines = indexed(copy.deepcopy(data.get("lines")), "lines")
    used = set()
    for tag, f in frames.items():
        ids = f["member_ids"]
        if not isinstance(ids, list) or ids and (any(type(i) is not int or i < 1 for i in ids)
                    or len(set(ids)) != sum(m["qty"] for m in f["members"])
                    or len(ids) != len(set(ids)) or used.intersection(ids)):
            raise ValueError(f"{tag}: member_ids must be distinct and match steel quantities")
        used.update(ids)
    warnings = unused
    for name, line in lines.items():
        line.setdefault("lang", lang)
        if name not in line.get("title", ""):
            line["title"] = name + ("   /   " + line["title"] if line.get("title") else "")
        line["support_tags"] = True
        if not line.get("points") or not isinstance(line.get("book", {}), dict):
            raise ValueError(f"{name}: give world coordinates in points and a valid book object")
        for leg in line.get("legs", []):
            for it in leg.get("items", []):
                if "traverse_id" not in it:
                    continue
                key = it["traverse_id"]
                if it.get("type") != "support" or not label(key) or key not in frames:
                    raise ValueError(f"{name}: invalid traverse_id {key}")
                if it.get("member_ids") and sorted(it["member_ids"]) != sorted(frames[key]["member_ids"]):
                    raise ValueError(f"{name}: member_ids disagree with {key}")
                if not isinstance(it.get("text", []), list):
                    raise ValueError(f"{name}: support text must be a list")
                it.setdefault("kind", "bearing")
                if key not in it.setdefault("text", []):
                    it["text"].append(key)
        errors, notes = iso_validate.check(line)
        if errors or any("separate pieces" in w for w in notes):
            raise ValueError(f"{name}: {errors or notes}")
        warnings.extend(f"{name}: {w}" for w in notes)
        iso = iso_draw.Iso(line)
        for g, it in iso.supports:
            if "traverse_id" in it:
                frame = frames[it["traverse_id"]]
                frame["contacts"].append(contact(frame, name, iso, g, it))
    for tag, frame in frames.items():
        points = frame["contacts"]
        if len({p["line"] for p in points}) < 2:
            raise ValueError(f"{tag}: expected contacts on at least two different lines")
        points.sort(key=lambda p: p["station"])
        if any(p["approx"] for p in points):
            warnings.append(f"{tag}: approximate contact coordinates, check before use")
        prev = None
        for p in points:
            p["spacing"] = p["station"] - (prev["station"] if prev else 0)
            if prev and math.dist(p["xyz"], prev["xyz"]) < (p["od"] + prev["od"]) / 2 - 1e-6:
                raise ValueError(f"{tag}: duplicate or overlapping pipe axes")
            prev = p
        frame["tail"] = frame["length"] - points[-1]["station"]
    return lines, frames, warnings


def mm(value):
    return f"{round(value, 6) or 0:.6f}".rstrip("0").rstrip(".")


def tables(base, frames, ru):
    steel = [["Траверса", "Поз.", "Наименование", "Кол-во"] if ru else
             ["Traverse", "Pos", "Description", "Qty"]]
    contacts = [["Траверса", "Линия", "Опора", "Лист", "DN", "Dнар, мм", "От A, мм", "Шаг, мм",
                 "X, мм", "Y, мм", "Z, мм", "Труба STEP", "Приблизительно"] if ru else
                ["Traverse", "Line", "Support", "Sheet", "DN", "OD, mm", "From A, mm", "Spacing, mm",
                 "X, mm", "Y, mm", "Z, mm", "STEP pipe", "Approximate"]]
    for tag, frame in frames.items():
        steel.extend([tag, m["pos"], m["text"], m["qty"]] for m in frame["members"])
        for p in frame["contacts"]:
            contacts.append([tag, p["line"], p["support"], p["sheet"], p["dn"], mm(p["od"]),
                             mm(p["station"]), mm(p["spacing"]), *map(mm, p["xyz"]), p["pipe_id"],
                             ("да" if ru else "yes") if p["approx"] else ""])
    for suffix, rows in (("steel", steel), ("contacts", contacts)):
        with open(f"{base}_{suffix}.csv", "w", newline="", encoding="utf-8-sig") as stream:
            csv.writer(stream, delimiter=";").writerows(rows)


def section(frame, paper, ru):
    """A transverse view in the A-to-B direction, using the ISO sheet's native DXF dimensions."""
    tag, points, length = frame["id"], frame["contacts"], frame["length"]
    W, H = iso_book.PAPER[paper]
    note = ("Схема расположения труб. Размеры в мм. Металлоконструкции учтены один раз. Крепёж указан на листах линий."
            if ru else "Pipe layout in mm. Steel counted once. Local hardware listed on line sheets.")
    data = dict(legend=False, legs=[], notes=[note])
    if any(p["approx"] for p in points):
        data["notes"].append("Привязки ориентировочные. Проверить на месте." if ru else
                             "Approximate locations. Verify on site.")
    style = SimpleNamespace(d=data, words={}, rounding=None, above=True, highlight=False)
    sh = iso_draw.Sheet(style, (W, H))
    sh.frame()
    for layer in ("ISO_SUPPORTS", "ISO_SPEC", "ISO_DIM_SUPPORT", "ISO_AXIS"):
        sh.doc.layers.add(layer, lineweight=18)
    left, right, top = 20, W - 20, H - 23

    def text(x, y, value, height, width, align="MIDDLE_CENTER", layer="ISO_TEXT"):
        while tw(str(value), height) > width and height > 2.6:
            height -= .25
        if tw(str(value), height) > width:
            raise ValueError(f"{tag}: too long for {paper}: {value}")
        sh.text((x, y), str(value), height, layer, align=align)

    text(left, top, "ОБЩАЯ ТРАВЕРСА" if ru else "SHARED CROSSBEAM", 5, W / 2, "MIDDLE_LEFT")
    text(right, top, tag, 6, W / 3, "MIDDLE_RIGHT")
    sh.line((left, top-8), (right, top-8), "ISO_FRAME", lw=50)
    for i, xyz in enumerate(frame["axis"]):
        value = "     ".join(f"{axis} {mm(v)}" for axis, v in zip("XYZ", xyz))
        text((left, right)[i], top-16, ("A     ", "B     ")[i]+value, 3, W / 2 - 25,
             ("MIDDLE_LEFT", "MIDDLE_RIGHT")[i])

    def table(x, width, title, columns, weights, rows):
        y = H * .325
        step = min(10, (y - 33) / (len(rows) + 1))
        if step < 6:
            raise ValueError(f"{tag}: too many rows for {paper}")
        text(x, y + 7, title, 3.5, width, "MIDDLE_LEFT")
        xs = [x + width * w for w in np.cumsum([0] + weights)]
        for col in xs:
            sh.line((col, y), (col, y - step * (len(rows) + 1)), "ISO_SPEC")
        for i, row in enumerate([columns] + rows):
            sh.line((x, y), (x + width, y), "ISO_SPEC", lw=35 if i <= 1 else 18)
            for a, b, value in zip(xs, xs[1:], row):
                text((a+b)/2, y-step/2, value, 3, b-a-3, layer="ISO_SPEC")
            y -= step
        sh.line((x, y), (x+width, y), "ISO_SPEC", lw=35)

    width = (right - left - 12) * .57
    table(left, width, "ТОЧКИ ОПИРАНИЯ" if ru else "BEARING POINTS",
          ["Линия", "Опора", "Лист", "DN", "Dнар", "От A", "Z оси"] if ru else
          ["Line", "Tag", "Sheet", "DN", "OD", "From A", "Axis Z"],
          [.23, .16, .10, .1, .11, .14, .16],
          [[p["line"], p["support"], p["sheet"], p["dn"] or "—", mm(p["od"]),
            mm(p["station"]), mm(p["xyz"][2])] for p in points])
    table(left + width + 12, right - left - width - 12,
          "МЕТАЛЛОКОНСТРУКЦИИ   /   1 КОМПЛЕКТ" if ru else "STEEL   /   1 ASSEMBLY",
          ["Поз.", "Наименование", "Шт."] if ru else ["Pos", "Description", "Qty"], [.16, .7, .14],
          [[m["pos"], m["text"], m["qty"]] for m in frame["members"]])

    y, x0, x1 = H * .61, left + 17, right - 17
    scale = min((x1 - x0) / length, (top - 47 - y) / max(p["od"] for p in points))
    x0 = (W - scale * length) / 2
    x1 = W - x0
    sh.poly([(x0,y), (x1,y), (x1,y-7), (x0,y-7)], "ISO_SUPPORTS", lw=50)
    for x, end in ((x0, "A"), (x1, "B")):
        text(x, y+7, end, 4, 12)
    stops = [0] + [p["station"] for p in points] + [length]
    for i, p in enumerate(points, 1):
        x, r = x0 + p["station"] * scale, p["od"] * scale / 2
        sh.msp.add_circle((x,y+r), r, dxfattribs={"layer": "ISO_PIPE", "lineweight": 50})
        sh.line((x-r-2,y+r), (x+r+2,y+r), "ISO_AXIS")
        sh.line((x,y-9), (x,top-38), "ISO_AXIS", lt="CENTER")
        span = min(stops[i+1]-stops[i], stops[i]-stops[i-1]) * scale - 3
        text(x, top-26, p["line"], 4, span)
        text(x, top-33, p["support"] + (f"   DN{p['dn']}" if p["dn"] else ""), 3, span)
    for a, b in [*zip(stops, stops[1:]), (0, length)]:
        A, B = x0 + a * scale, x0 + b * scale
        h = y - (46 if b - a == length else 26)
        value = mm(round(b-a, 3))
        if tw(value, iso_draw.H_DIM) + 4 > B-A:
            raise ValueError(f"{tag}: dimension {value} too close for {paper}")
        sh.draw_dim(V(0,-1), V(A,y-4), V(B,y-4), V(A,h), V(B,h), V((A+B)/2,h+3.5),
                    V(1,0), 0, 0, value, False, "ISO_DIM_SUPPORT")
    return sh


def release(data, out, paper=None):
    from pypdf import PdfWriter
    lines, frames, warnings = prepare(data)
    ru = data.get("lang") == "ru"
    base = Path(out)
    folder = base.parent / (base.name + "_sheets")
    folder.mkdir(parents=True, exist_ok=True)
    owners, reports, files = {}, {}, []
    for i, (name, line) in enumerate(lines.items(), 1):
        stem = str(folder / f"{base.name}-L{i:02d}")
        book = line.get("book", {})
        size = paper or book.get("paper", "A3")
        if book:
            report = iso_book.release(line, stem, book.get("welds", []), size, book.get("count"), book.get("a0", False))
            for w in report["warnings"]:
                if f"{name}: {w}" not in warnings:
                    warnings.append(f"{name}: {w}")
            sheets = report["sheets"]
        else:
            line["sheet"] = iso_book.PAPER[size]
            model = iso_draw.Iso(line)
            line["weld_names"] = [name for name, _, _ in model.named_welds()]
            sheets = [iso_book.layout(line, stem)]
        for j, sheet in enumerate(sheets, 1):
            for tag in sheet["supports"]:
                owners[name, tag] = j
        reports[name] = sheets
        files.append((name, stem + ".pdf"))
    sections = []
    for i, (tag, frame) in enumerate(frames.items(), 1):
        for p in frame["contacts"]:
            p["sheet"] = owners[p["line"], p["support"]]
        stem = str(folder / f"{base.name}-T{i:02d}")
        sheet = section(frame, paper or "A3", ru)
        sheet.save(stem)
        _, frame["pairs"], frame["struck"] = iso_check.check(stem + ".dxf")
        sections.append((tag, stem + ".pdf"))
    tables(base, frames, ru)
    writer = PdfWriter()
    for title, path in sections + files:
        writer.append(path, outline_item=title)
    writer.write(str(base) + ".pdf")
    writer.close()
    clean = all(not f["pairs"] and not f["struck"] for f in frames.values()) and all(
        not iso_book.quality(sheets)["conflicts"] for sheets in reports.values())
    result = dict(traverses=frames, lines=reports, warnings=warnings, clean=clean,
                  contacts=sum(len(f["contacts"]) for f in frames.values()))
    Path(str(base) + "_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return result
