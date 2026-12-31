"""Split a connected isometric at named welds and check the sheets against the original line."""
import copy
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

import iso_check
import iso_lists
import iso_parts
import iso_validate
from iso_dims import Dimensions
from iso_layout import Iso
from iso_line import Line, model_offset
from iso_paper import crossing_points
from iso_sheet import Sheet

EPS = 1e-6
PAPER = {"A3": [420, 297], "A2": [594, 420], "A1": [841, 594], "A0": [1189, 841]}


def key(i, station):
    return i, station if isinstance(station, str) else round(float(station), 6)


def inventory(iso):
    """Name each physical weld exactly once before any sheet is laid out."""
    result = {}
    for name, g, s in iso.named_welds():
        if name in result or not name:
            raise ValueError(f"duplicate or empty weld name: {name}")
        result[name] = (g, s)
    if len(iso.d.get("weld_names", [])) > len(result):
        raise ValueError("more weld names than joints")
    return result


def offset(iso, g, station):
    if isinstance(station, str):
        size = iso.takeout(g[station], g)
        if not size:
            raise ValueError(f"unknown elbow size at {g[station]}")
        return size if station == "a" else g["L"] - size
    return station


def coordinates(iso, g, s):
    return iso.model_point(g, s)


def cut_station(iso, g, station):
    s = offset(iso, g, station)
    if not EPS < s < g["L"] - EPS:
        raise ValueError("a transition must be inside a leg")
    for it in g["items"]:
        a, b = it["s"]
        if a + EPS < s < b - EPS or abs(s - it["at"]) < EPS:
            raise ValueError(f"transition inside or on {it['type']}")
    for pc in g["g"].get("pieces", []):
        if pc["a"] + EPS < s < pc["b"] - EPS:
            raise ValueError(f"transition inside pipe piece {pc['no']}")
    for end, dist in (("a", s), ("b", g["L"] - s)):
        if dist + EPS < (iso.takeout(g[end], g) or 0):
            raise ValueError(f"transition inside fitting at {g[end]}")
    return s


def slice_leg(g, a, b, lo, hi, forward):
    """Freeze the original takeouts and cuts. Only local distances change."""
    leg = copy.deepcopy(g["g"])
    leg.update({"from": a, "to": b})
    if a == g["a"] and b == g["b"]:
        return leg
    for field in ("len", "go", "read_total"):
        leg.pop(field, None)
    if g["bores"]:
        leg["dn"] = iso_parts.bore_at(g, lo)
    if g["offsets"]:
        leg["origin_offset"] = model_offset(g, lo).tolist()
    if "read" in leg:
        # Keep source intervals only when the weld is itself a measured stop.
        stops = np.cumsum([0, *leg.pop("read")])
        left, right = (int(np.argmin(abs(stops - v))) for v in (lo, hi))
        if abs(stops[left] - lo) < EPS and abs(stops[right] - hi) < EPS:
            leg["read"] = np.diff(stops[left:right + 1]).tolist()
    if "items" in leg:
        leg["items"] = [dict(it, at=it["at"] - lo) for it in leg["items"] if lo <= it["at"] <= hi]
    if "support_span" in leg:
        if any(it["type"] == "support" for it in leg.get("items", [])):
            start, end = g["support_span"]
            leg["support_span"] = [max(0, start - lo), min(end, hi) - lo]
        else:
            del leg["support_span"]
    if "pieces" in leg:
        leg["pieces"] = [dict(p, a=p["a"] - lo, b=p["b"] - lo) for p in leg["pieces"]
                         if lo < (p["a"] + p["b"]) / 2 < hi]
    if "bare" in leg:
        leg["bare"] = [n for n in leg["bare"] if n in (a, b)]
    if "takeouts" in leg:
        leg["takeouts"] = {n: size for n, size in leg["takeouts"].items() if n in (a, b)}
    # A valve draws its own dots. For a field weld the incoming sheet owns the dot.
    valve = iso_parts.valve_welds(g)
    leg["welds"] = [s - lo for s in leg.get("welds", []) if not any(abs(v - s) < 2 for v in valve)
                    and (lo + EPS < s < hi - EPS or abs(s - lo) < EPS and (not forward or lo == 0)
                         or abs(s - hi) < EPS and (forward or hi == g["L"]))]
    return leg


def components(fragments, breaks):
    at = defaultdict(list)
    for i, (leg, _, _) in enumerate(fragments):
        for n in (leg["from"], leg["to"]):
            if n not in breaks:
                at[n].append(i)
    groups, seen = [], set()
    for i in range(len(fragments)):
        if i in seen:
            continue
        group, todo = [], [i]
        while todo:
            k = todo.pop()
            if k in seen:
                continue
            seen.add(k)
            group.append(k)
            leg = fragments[k][0]
            todo.extend(at[leg["from"]] + at[leg["to"]])
        groups.append(sorted(group))
    return groups


def partition(data, welds):
    """Return independent sheet inputs and paired transitions. Order follows the full route."""
    iso = Line(data)
    named = inventory(iso)
    labels = {key(g["i"], s): name for name, (g, s) in named.items()}
    if not isinstance(welds, list):
        raise ValueError("welds must be a list of weld names")
    welds = list(map(str, welds))
    if not welds or len(set(welds)) != len(welds):
        raise ValueError("select one or more distinct welds")
    if set(welds) - named.keys():
        raise ValueError("unknown welds: " + ", ".join(sorted(set(welds) - named.keys())))
    points = {n: v.tolist() for n, v in iso.pts.items()}
    breaks, cuts = {}, defaultdict(list)
    for name in named:
        if name not in welds:
            continue
        g, s = named[name]
        try:
            t = cut_station(iso, g, s)
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        tag = f"S{len(breaks) + 1}"
        while tag in points:
            tag = "_" + tag
        points[tag] = (coordinates(iso, g, t) - model_offset(g, t)).tolist()
        breaks[tag] = name
        cuts[g["i"]].append((t, tag))
    fragments, rank = [], {}
    for g, start in iso.route():
        forward = start == g["a"]
        stops = [(0, g["a"]), *sorted(cuts[g["i"]]), (g["L"], g["b"])]
        pairs = list(zip(stops, stops[1:]))
        for (lo, a), (hi, b) in (pairs if forward else reversed(pairs)):
            if hi - lo < EPS:
                raise ValueError("coincident transitions")
            leg = slice_leg(g, a, b, lo, hi, forward)
            rank[len(fragments)] = a if forward else b
            fragments.append((leg, g["i"], lo))
    groups = components(fragments, breaks)
    if len(groups) != len(breaks) + 1:
        raise ValueError("welds must divide a connected line into separate sheets (check loops)")
    pages, links = [], defaultdict(list)
    ru = data.get("lang") == "ru"
    for number, group in enumerate(groups, 1):
        page = copy.deepcopy(data)
        page["sheet_number"] = number
        page.pop("book", None)
        page.pop("reference_pipe_mm", None)
        page["legs"] = [fragments[k][0] for k in group]
        used = {leg[e] for leg in page["legs"] for e in ("from", "to")}
        page["points"] = {n: v for n, v in points.items() if n in used}
        for field in ("nodes", "ends"):
            page[field] = {n: v for n, v in page.get(field, {}).items() if n in used}
        page["start"] = rank[group[0]]
        # Keep a source conflict visible even after clipping the measured intervals.
        for k in group:
            leg, i, _ = fragments[k]
            original = data["legs"][i]
            if original.get("read_total") and original.get("read") and "read_total" not in leg:
                if abs(sum(original["read"]) - original["read_total"]) > 2:
                    page.setdefault("unsure", []).append(iso.words["sum"].format(
                        " + ".join(f"{x:g}" for x in original["read"]), sum(original["read"]), original["read_total"]))
        page["title"] = (data.get("title", "") + "   /   " +
                         (f"Лист {number} из {len(groups)}" if ru else f"Sheet {number} of {len(groups)}"))
        for n in breaks.keys() & used:
            links[n].append(number)
        sub = Line(page)
        if page.get("materials"):
            positions = {part.pos for part in iso_parts.collect(sub)}
            positions.update(str(g.get("pipe_pos", data.get("pipe_pos"))) for g in page["legs"])
            page["materials"] = [m for m in page["materials"] if str(m["pos"]) in positions]
        names = []
        for h, station in sub.weld_stations():
            _, i, base = fragments[group[h["i"]]]
            names.append(labels[key(i, station if isinstance(station, str) else base + station)])
        page["weld_names"] = names
        pages.append(page)
    transitions = []
    for tag, name in breaks.items():
        if len(links[tag]) != 2:
            raise ValueError(f"{name} does not separate two sheets")
        first, second = links[tag]
        g, station = named[name]
        world = coordinates(iso, g, offset(iso, g, station)).tolist()
        xyz = [f"{axis} {val:.3f}".rstrip("0").rstrip(".") for axis, val in zip("XYZ" if ru else "ENU", world)]
        for here, there in ((first, second), (second, first)):
            prefix = ("НА ЛИСТ" if ru else "TO SHEET") if here == first else ("С ЛИСТА" if ru else "FROM SHEET")
            pages[here-1]["ends"][tag] = {"type": "cont", "text": [f"{prefix} {there}  /  {name}", *xyz]}
        transitions.append(dict(node=tag, weld=name, sheets=[first, second], xyz=world))
    verify(iso, pages)
    return pages, transitions


def verify(iso, pages):
    """Conservation checks in model coordinates, independent of sheet scale."""
    subs = [Line(p) for p in pages]
    def snapshot(lines):
        welds, pieces, supports, parts = {}, {}, Counter(), Counter()
        for line in lines:
            def xyz(g, s):
                return tuple(np.round(coordinates(line, g, s), 5))
            for name, (g, s) in inventory(line).items():
                if name in welds:
                    raise ValueError(f"duplicate weld {name}")
                if isinstance(s, str) and not line.takeout(g[s], g):
                    welds[name] = g[s], s
                else:
                    welds[name] = xyz(g, offset(line, g, s))
            for g in line.legs:
                for pc in g["g"].get("pieces", []):
                    k = str(pc["no"])
                    if k in pieces:
                        raise ValueError(f"duplicate cut {k}")
                    pieces[k] = (pc.get("cut"), xyz(g, pc["a"]), xyz(g, pc["b"]), iso_parts.piece_bore(line, g, pc))
                for it in g["items"]:
                    if it["type"] == "support":
                        supports[it["support_id"], xyz(g, it["at"]), it.get("kind"), str(it.get("pos")),
                                 tuple(it.get("member_ids", [])), it.get("pipe_id")] += 1
            for p in iso_parts.collect(line):
                if p.layer == "ISO_PIPE":
                    qty = 0 if p.qty == "?" else round(float(p.qty.split()[0]) * 1000)
                else:
                    qty = int(p.qty)
                parts[p.pos, p.kind, p.text] += qty
        return dict(welds=welds, pieces=pieces, supports=supports, parts=parts)
    full, split = snapshot([iso]), snapshot(subs)
    for field in full:
        if full[field] != split[field]:
            raise ValueError(f"sheet mismatch: {field}")


def loads(pages):
    return [sum(2 + len(g.get("pieces", [])) + 2 * len(g.get("items", []))
                for g in p["legs"]) + len(p["weld_names"]) for p in pages]


def balance(weight, count):
    """Estimate final loads by allocating remaining sheets to the heaviest fragments."""
    sheets = [1] * len(weight)
    for _ in range(count - len(weight)):
        i = max(range(len(weight)), key=lambda k: weight[k] / sheets[k])
        sheets[i] += 1
    return max(w / n for w, n in zip(weight, sheets)), sum(w * w / n for w, n in zip(weight, sheets))


def support_breaks(iso):
    """Welds strictly inside a dimensioned support run, including a closing span if drawn."""
    protected = set()
    named = inventory(iso)
    for run in iso.support_runs():
        spans, start, end = {}, 0., 0.
        for g, back in run:
            spans[g["i"]] = (start, back)
            for it in g["supports"]:
                end = max(end, start + (g["L"] - it["at"] if back else it["at"]))
            start += g["L"]
        lo = run[0][0].get("support_span", [0])[0]
        closure = iso.support_closure(run)
        if closure:
            end = closure[-1]
        for name, (g, s) in named.items():
            if g["i"] not in spans or isinstance(s, str) and not iso.takeout(g[s], g):
                continue
            base, back = spans[g["i"]]
            at = offset(iso, g, s)
            if lo + EPS < base + (g["L"] - at if back else at) < end - EPS:
                protected.add(name)
    return protected


def shortlist(data, count, fixed=()):
    """Keep three promising partial splits at each step, including all locked breaks."""
    if type(count) is not int or count < 2 or len(fixed) >= count:
        raise ValueError("sheet count must be at least two and exceed the fixed break count")
    chosen = tuple(map(str, fixed))
    iso = Dimensions(data)
    available = list(inventory(iso))
    protected = support_breaks(iso)
    if chosen:
        partition(data, list(chosen))
    if count > len(available) + 1:
        raise ValueError("not enough welds for requested sheet count")
    choices = [chosen]
    for _ in range(len(chosen), count - 1):
        scores = {}
        for names in choices:
            for name in available:
                if name in names:
                    continue
                candidate = tuple(w for w in available if w == name or w in names)
                if candidate in scores:
                    continue
                try:
                    pages, _ = partition(data, list(candidate))
                except ValueError:
                    continue
                scores[candidate] = balance(loads(pages), count)
        if not scores:
            raise ValueError("no additional legal weld break for requested sheet count")
        choices = sorted(scores, key=scores.get)[:3]
        # Reserve a place for an intact chain even when the load is less even.
        safest = min(scores, key=lambda names: (len(protected.intersection(names)), scores[names]))
        if safest not in choices:
            choices[-1] = safest
    return [list(names) for names in choices]


def choose(data, count, fixed=(), paper="A3"):
    """Return the same boundaries that release would use, without writing files."""
    _, links, _, _ = plan(data, shortlist(data, count, fixed), paper)
    return [link["weld"] for link in links]


def overview(data, paper):
    page = copy.deepcopy(data)
    page.pop("book", None)
    page.update(sheet=PAPER[paper], weld_numbers=False, legend=False)
    page["title"] = data.get("title", "") + ("   /   Общий вид" if data.get("lang") == "ru" else "   /   Overview")
    for g in page["legs"]:
        g["dim"] = False
    return page


def board(data, pages, base):
    """A0 PDF with one whole-line quantity table and up to three detail views."""
    from pypdf import PdfReader, PdfWriter, Transformation
    from tempfile import TemporaryDirectory
    if len(pages) > 3:
        raise ValueError("A0 board holds an overview and at most three detail sheets")
    writer = PdfWriter()
    mm = 72 / 25.4
    canvas = writer.add_blank_page(width=1189 * mm, height=841 * mm)
    full = overview(data, "A2")
    full.update(specification=True, piece_label="number")
    details = [dict(page, sheet=PAPER["A2"], specification=False, piece_label="plain") for page in pages]
    with TemporaryDirectory(dir=base.parent) as tmp:
        for index, view in enumerate([full, *details]):
            stem = Path(tmp) / str(index)
            view["weld_names"] = list(inventory(Line(view)))
            check = layout(view, stem)
            if check["pairs"] or check["struck"] or check["touching"]:
                raise ValueError(f"A0 panel {index} has label conflicts")
            panel = PdfReader(str(stem) + ".pdf").pages[0]
            dx = (index % 2) * 594.5 * mm
            dy = (1 - index // 2) * 420.5 * mm
            canvas.merge_transformed_page(panel, Transformation().translate(dx, dy))
        writer.write(str(base) + "_A0.pdf")
    writer.close()


def quality(reports):
    """Lexicographic priority. Text conflicts always outweigh graphic preferences."""
    return dict(conflicts=sum(len(r["pairs"]) + len(r["struck"]) + len(r["touching"]) for r in reports),
                crossings=sum(r["crossings"] for r in reports),
                annotations_across_pipe=sum(len(r["leaders_mm"]) + len(r["extensions_mm"]) for r in reports),
                crowded=sum(r["crowded"] for r in reports),
                proximity=round(sum(r["proximity"] for r in reports), 4))


def prepare(page):
    """Score the actual annotation geometry, including support dimensions, before saving anything."""
    best = None
    reason = "no room for sheet"
    trials = []
    for side in dict.fromkeys([page.get("side", 52), 38, 46, 32, 60]):
        candidate = dict(page, side=side)
        try:
            sheet = Sheet(Iso(candidate), tuple(page["sheet"]))
            sheet.compose()
        except SystemExit as exc:
            reason = str(exc)
            trials.append(dict(side=side, error=reason))
            continue
        _, pairs, struck = iso_check.check(sheet.doc)
        report = dict(pairs=pairs, struck=struck, crossings=int(sheet.iso.crossed), touching=sheet.check(),
                      crowded=sum(int(lb["cost"] > 250) for lb in sheet.labels), side=side,
                      leaders_mm=crossing_points(sheet.leaders, sheet.pipe_lines),
                      extensions_mm=crossing_points(sheet.extensions, sheet.pipe_lines),
                      proximity=float(sheet.iso.tangle(sheet.pos)))
        metrics = quality([report])
        trials.append(dict(side=side, **metrics))
        score = tuple(metrics.values())
        if best is None or score < best[0]:
            best = score, sheet, report
        if not any(score):
            break
    if not best:
        raise ValueError(reason)
    _, sheet, report = best
    if [t[0] for t in sheet.weld_list] != page["weld_names"]:
        raise ValueError("welds on sheet differ from inventory")
    report.update(margins=trials, welds=page["weld_names"], cuts=[v[0] for v in iso_parts.cuts(sheet.iso)],
                  supports=[it["support_id"] for _, it in sheet.iso.supports])
    return sheet, report


def layout(page, stem, prepared=None):
    sheet, report = prepared or prepare(page)
    page["side"] = report["side"]
    sheet.save(str(stem))
    _, report["pairs"], report["struck"] = iso_check.check(str(stem) + ".dxf")
    iso_lists.write(page, str(stem), sheet.weld_list)
    return report


def plan(data, choices, paper):
    """Keep complete sheets for the best split only. Stable ties favour balanced loads."""
    if not isinstance(paper, str) or paper not in PAPER:
        raise ValueError("unknown paper size")
    best, trials = None, []
    protected = support_breaks(Dimensions(data))
    for names in choices:
        pages, links = partition(data, names)
        trial = dict(welds=[link["weld"] for link in links], loads=loads(pages), selected=False)
        trial["support_breaks"] = [w for w in trial["welds"] if w in protected]
        trials.append(trial)
        prepared = []
        for i, page in enumerate(pages, 1):
            page["sheet"] = PAPER[paper]
            errors, warn = iso_validate.check(page)
            try:
                if errors:
                    raise ValueError(str(errors))
                sheet, report = prepare(page)
            except ValueError as exc:
                trial["error"] = f"sheet {i}: {exc}"
                break
            report["warnings"] = [w for w in warn if not w.startswith("materials: nothing")]
            prepared.append((sheet, report))
        if "error" in trial:
            continue
        metrics = quality([r for _, r in prepared])
        trial.update(metrics)
        score = (metrics["conflicts"], len(trial["support_breaks"]), metrics["crossings"],
                 metrics["annotations_across_pipe"], metrics["crowded"], metrics["proximity"])
        if best is None or score < best[0]:
            best = score, trial, pages, links, prepared
    if not best:
        raise ValueError(" / ".join(t["error"] for t in trials))
    _, selected, pages, links, prepared = best
    selected["selected"] = True
    return pages, links, prepared, trials


def repeat_breaks(data, previous):
    """Reuse a checked boundary only when its name, model point and sheet pair still agree."""
    if not isinstance(previous, dict) or not isinstance(previous.get("transitions"), list):
        raise ValueError("expected a book check report with transitions")
    if "title" in previous and previous["title"] != data.get("title", ""):
        raise ValueError("line title differs from the previous release")
    old = previous["transitions"]
    if not old or not all(isinstance(t, dict) and isinstance(t.get("weld"), str) for t in old):
        raise ValueError("invalid transition records in previous release")
    names = [t["weld"] for t in old]
    _, current = partition(data, names)
    for before, after in zip(old, current):
        xyz = before.get("xyz")
        if (not isinstance(xyz, list) or len(xyz) != 3 or
                not all(type(v) in (int, float) and np.isfinite(v) for v in xyz) or
                not np.allclose(xyz, after["xyz"], atol=.001, rtol=0) or
                before.get("sheets") != after["sheets"] or before["weld"] != after["weld"]):
            raise ValueError(f"{before['weld']}: previous transition has moved or changed sheets, review split")
    return names


def release(data, out, welds, paper="A3", count=None, a0=False):
    from pypdf import PdfWriter
    if not isinstance(paper, str) or paper not in PAPER:
        raise ValueError("unknown paper size")
    errors, warnings = iso_validate.check(data)
    if errors or any("separate pieces" in w for w in warnings):
        raise ValueError(str(errors or warnings))
    if not isinstance(welds, list):
        raise ValueError("welds must be a list")
    if not isinstance(a0, bool):
        raise ValueError("book.a0 must be true or false")
    choices = shortlist(data, count, welds) if count is not None else [welds]
    pages, links, prepared, trials = plan(data, choices, paper)
    for name in next(t for t in trials if t["selected"])["support_breaks"]:
        warnings.append(f"{name}: split inside support dimension run, check local references on both sheets")
    base = Path(out)
    folder = base.parent / (base.name + "_sheets")
    folder.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    reports = []
    for i, page in enumerate(pages, 1):
        stem = folder / f"{base.name}-{i:02d}"
        report = layout(page, stem, prepared[i-1])
        reports.append(report)
        Path(str(stem) + ".json").write_text(json.dumps(page, ensure_ascii=False, indent=2), encoding="utf8")
        writer.append(str(stem) + ".pdf", outline_item=page["title"])
    writer.write(str(base) + ".pdf")
    writer.close()
    # Full-line CSV coordinates refer to the original legs. Add ownership for lookup.
    line = Line(data)
    owners = {field: {str(k): i for i, r in enumerate(reports, 1) for k in r[field]} for field in ("welds", "cuts")}
    support_sheets = {tag: i for i, r in enumerate(reports, 1) for tag in r["supports"]}
    for path in iso_lists.write(data, str(base), support_sheets=support_sheets):
        field = Path(path).stem.rsplit("_", 1)[-1]
        if field in owners:
            with open(path, encoding="utf-8-sig", newline="") as f:
                head, *rows = csv.reader(f, delimiter=";")
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                table = csv.writer(f, delimiter=";")
                table.writerow(head + ["Лист" if data.get("lang") == "ru" else "Sheet"])
                table.writerows(row + [owners[field][row[0]]] for row in rows)
    if a0:
        board(data, pages, base)
    sources = [{"from": g["from"], "to": g["to"], "read": g["read"], "read_total": g.get("read_total")}
               for g in data["legs"] if g.get("read")]
    result = dict(title=data.get("title", ""), format=paper, transitions=links, sheets=reports, alternatives=trials,
                  warnings=warnings, source_dimensions=sources,
                  cuts=len(iso_parts.cuts(line)), welds=len(inventory(line)), supports=len(line.supports),
                  length_mm=sum(c[1] for c in iso_parts.cuts(line)),
                  clean=not any(r["pairs"] or r["struck"] or r["touching"] for r in reports))
    Path(str(base) + "_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return result
