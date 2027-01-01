"""Split a connected isometric at named welds and check the sheets against the original line."""
import copy
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

import iso_check
import iso_cover
import iso_lists
import iso_parts
import iso_validate
from iso_dims import Dimensions
from iso_layout import Iso
from iso_line import Line, model_offset
from iso_paper import crossing_points
from iso_sheet import Sheet
from iso_template import Template, choose as template_of, standard
from iso_words import WORDS

EPS = 1e-6
PAPER = {"A3": [420, 297], "A2": [594, 420], "A1": [841, 594], "A0": [1189, 841]}


def sheet_size(data, paper=None, kind="first"):
    """The asked format; without one, that of the user's own sheet."""
    if paper is not None and (not isinstance(paper, str) or paper not in PAPER):
        raise ValueError("unknown paper size")
    spec = template_of(data.get("template"), kind)
    if paper is None and spec:
        return [float(v) for v in Template(spec).size]
    return PAPER[paper or "A3"]


def settings(data):
    """Options of the book that change what is printed on its sheets."""
    book = data.get("book") or {}
    out = dict(cover=book.get("cover", False), materials=book.get("materials", "sheet"), numbering=book.get("numbering", "line"))
    if not data.get("specification") and (out["materials"], out["numbering"]) != ("sheet", "line"):
        raise ValueError("book.materials and book.numbering need \"specification\": true")
    if out["materials"] == "first" and out["numbering"] == "sheet":
        raise ValueError("numbers of their own need a list on every sheet: leave out materials \"first\"; "
                         "\"cover\": true adds the list of the whole line with both numbers")
    return out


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
    if len(set(welds)) != len(welds):
        raise ValueError("select distinct welds")
    options, words = settings(data), iso.words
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
    base = 2 if options["cover"] else 1                         # the title sheet is sheet 1
    total = len(groups) + base - 1
    for number, group in enumerate(groups, base):
        page = copy.deepcopy(data)
        page.update(sheet_number=number, sheet_label=str(number), sheets=total, line_title=data.get("title", ""))
        if "template" in data:
            page["template"] = template_of(data["template"], "first" if number == 1 else "next")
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
        page["title"] = sheet_title(data, words, number, total)
        for n in breaks.keys() & used:
            links[n].append(number)
        sub = Line(page)
        if page.get("materials"):
            positions = {part.pos for part in iso_parts.collect(sub)}
            positions.update(str(g.get("pipe_pos", data.get("pipe_pos"))) for g in page["legs"])
            page["materials"] = [m for m in page["materials"] if str(m["pos"]) in positions]
        names = []
        for h, station in sub.weld_stations():
            _, i, shift = fragments[group[h["i"]]]
            names.append(labels[key(i, station if isinstance(station, str) else shift + station)])
        page["weld_names"] = names
        if "field_welds" in page:
            page["field_welds"] = [w for w in map(str, page["field_welds"]) if w in names]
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
            pages[here - base]["ends"][tag] = {"type": "cont", "text": [f"{prefix} {there}  /  {name}", *xyz]}
        transitions.append(dict(node=tag, weld=name, sheets=[first, second], xyz=world))
    verify(iso, pages)
    if options["numbering"] == "sheet":
        for page in pages:
            renumber(page)
    if data.get("specification"):
        bills(data, iso, pages, options, total)
    return pages, transitions


def sheet_title(data, words, label, total):
    title = data.get("title", "")
    return words["of"].format(title, label, total) if total > 1 else title


def renumber(page):
    """Positions 1, 2, 3 in the order of the list of this sheet. line_positions keeps the number in the whole line."""
    def content():
        return [(p.kind, p.text, p.qty) for p in iso_parts.collect(Line(page))]
    before, new = content(), {}

    def fresh(pos):
        if isinstance(pos, list):
            return [fresh(p) for p in pos]
        return pos if pos is None else new.setdefault(str(pos), str(len(new) + 1))
    for part in iso_parts.collect(Line(page)):
        if part.pos:
            fresh(part.pos)
    owners = [*page.get("nodes", {}).values(), *page.get("materials", [])]
    for g in page["legs"]:
        owners += [*g.get("items", []), *g.get("pieces", [])]
        if "pipe_pos" in g:
            g["pipe_pos"] = fresh(g["pipe_pos"])
    for it in owners:
        for k in ("pos", "joint"):
            if k in it:
                it[k] = fresh(it[k])
    if "pipe_pos" in page:                                       # unused where every leg has a number of its own
        page["pipe_pos"] = new.get(str(page["pipe_pos"]), page["pipe_pos"])
        if page["pipe_pos"] not in {m["pos"] for m in page.get("materials", [])}:
            del page["pipe_pos"]
    if "materials" in page:
        page["materials"].sort(key=lambda m: int(m["pos"]))
    page["line_positions"] = {v: k for k, v in new.items()}
    if sorted(content()) != sorted(before):
        raise ValueError(f"sheet {page['sheet_label']}: numbering of its own changed the list")


def bills(data, iso, pages, options, total):
    """What the list of every sheet shows and where a long one goes on."""
    words = iso.words
    for page in pages:
        label = page["sheet_label"]
        if options["materials"] == "sheet":
            title = words["bill_sheet"].format(label) if total > 1 else words["bill"]
            page["bill"] = dict(title=title, more=label + "A")
        elif page["sheet_number"] == 1:
            page["bill"] = dict(rows=[list(p) for p in iso_parts.collect(iso)], title=words["bill_line"], more="1A")
        else:
            page["bill"] = dict(rows=[], see="1")


def whereabouts(data, pages):
    """Parts of the whole line, and for each the sheets that have it: '1, 3', or '1/4, 3/2' with the position there."""
    found = defaultdict(list)
    for page in pages:
        old = page.get("line_positions")
        for p in iso_parts.collect(Line(page)):
            pos = old.get(p.pos, p.pos) if old else p.pos
            found[pos, p.kind, p.text].append(page["sheet_label"] + (f"/{p.pos}" if old and p.pos else ""))
    parts = iso_parts.collect(Line(data))
    return parts, {p: ", ".join(found[p.pos, p.kind, p.text]) for p in parts}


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


def choose(data, count, fixed=(), paper=None):
    """Return the same boundaries that release would use, without writing files."""
    _, links, _, _ = plan(data, shortlist(data, count, fixed), paper)
    return [link["weld"] for link in links]


def overview(data, paper):
    page = copy.deepcopy(data)
    page.pop("book", None)
    page.update(sheet=sheet_size(data, paper), weld_numbers=False, legend=False)
    page["title"] = data.get("title", "") + ("   /   Общий вид" if data.get("lang") == "ru" else "   /   Overview")
    for g in page["legs"]:
        g["dim"] = False
    return page


def board(data, pages, base):
    """A0 PDF with one whole-line quantity table and up to three detail views."""
    from pypdf import PdfReader, PdfWriter, Transformation
    from tempfile import TemporaryDirectory
    writer = PdfWriter()
    mm = 72 / 25.4
    canvas = writer.add_blank_page(width=1189 * mm, height=841 * mm)
    full = overview({k: v for k, v in data.items() if k != "template"}, "A2")
    full.update(specification=True, piece_label="number")
    details = [dict({k: v for k, v in page.items() if k not in ("template", "bill")},
                    sheet=PAPER["A2"], specification=False, bill={"rows": []}, piece_label="plain") for page in pages]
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
    report.update(sheet=page.get("sheet_number", 1), margins=trials, welds=page["weld_names"], cuts=[v[0] for v in iso_parts.cuts(sheet.iso)],
                  supports=[it["support_id"] for _, it in sheet.iso.supports])
    return sheet, report


def layout(page, stem, prepared=None):
    sheet, report = prepared or prepare(page)
    page["side"] = report["side"]
    sheet.save(str(stem))
    _, report["pairs"], report["struck"] = iso_check.check(str(stem) + ".dxf")
    report["remarks"] = sheet.remarks
    iso_lists.write(page, str(stem), sheet.weld_list)
    return report


def plan(data, choices, paper):
    """Keep complete sheets for the best split only. Stable ties favour balanced loads."""
    best, trials = None, []
    protected = support_breaks(Dimensions(data))
    for names in choices:
        pages, links = partition(data, names)
        trial = dict(welds=[link["weld"] for link in links], loads=loads(pages), selected=False)
        trial["support_breaks"] = [w for w in trial["welds"] if w in protected]
        trials.append(trial)
        prepared = []
        for page in pages:
            page["sheet"] = sheet_size(data, paper, "first" if page["sheet_number"] == 1 else "next")
            errors, warn = iso_validate.check(page)
            try:
                if errors:
                    raise ValueError(str(errors))
                sheet, report = prepare(page)
            except ValueError as exc:
                trial["error"] = f"sheet {page['sheet_label']}: {exc}"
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


def index_rows(data, pages, links, extras, formats, words):
    """Contents of the book for its title sheet: [sheet, what is on it, format]."""
    rows = [["1", words["cover"].capitalize(), formats["1"]]]
    rows += [[label, words["index_bill"].capitalize(), formats["1"]] for label in extras.get("1", [])]
    for page in pages:
        label = page["sheet_label"]
        ends = [words["index_" + side].format(", ".join(names)) for side, names in
                (("from", [t["weld"] for t in links if t["sheets"][1] == page["sheet_number"]]),
                 ("to", [t["weld"] for t in links if t["sheets"][0] == page["sheet_number"]])) if names]
        rows.append([label, " ".join([words["index_iso"].capitalize(), *ends]), formats[label]])
        rows += [[x, words["index_bill"].capitalize(), formats[label]] for x in extras.get(label, [])]
    return rows


def facts(data):
    """Name and value pairs of the title sheet: what the description says, then what can be counted."""
    line, info = Line(data), dict(data.get("info", {}))
    lengths = [c[1] for c in iso_parts.cuts(line)]
    sizes = sorted({iso_parts.piece_bore(line, g, p) for g in line.legs for p in g["g"].get("pieces", [])} |
                   {g["g"].get("dn") or data.get("dn") or 0 for g in line.legs if not g["bores"]}, key=lambda v: -(v or 0))
    counted = {"line": data.get("title", ""), "dn": ", ".join(f"{v:g}" for v in sizes if v),
               "length": f"{sum(lengths) / 1000:g}" + ("*" if line.uncut else "") if lengths else "",
               "welds": str(len(inventory(line))), "field_welds": str(len(data.get("field_welds", [])) or ""),
               "supports": str(len(line.supports) or "")}
    order = [k for k in line.words["info"] if k in info or k in counted] + [k for k in info if k not in line.words["info"]]
    rows = [(k, str(info.get(k, counted.get(k, "")))) for k in order]
    return [(k, v) for k, v in rows if v]


def finish(sheet, stem, label):
    """Save a sheet without pipe and check its texts like any other."""
    sheet.save(str(stem))
    _, pairs, struck = iso_check.check(str(stem) + ".dxf")
    return dict(sheet=label, file=Path(stem).name, pairs=pairs, struck=struck, remarks=sheet.remarks)


def rest_of_bill(data, words, parts, owner, size, total, title, where=None):
    """Sheets 2A, 2B... for the rows that found no room on sheet 2. The numbers of the other sheets stay."""
    out = []
    while parts:
        if len(out) == 26:
            raise ValueError("bill of materials too long")
        label, more = owner + chr(65 + len(out)), owner + chr(66 + len(out))
        page = dict(title=sheet_title(data, words, label, total), line_title=data.get("title", ""), sheet_label=label, sheets=total,
                    sheet=size, dn=data.get("dn"), info=data.get("info", {}), template=template_of(data.get("template"), "next"))
        sheet, parts = iso_cover.bill_sheet(page, words, parts, title, more, where)
        out.append((label, sheet))
    return out


def release(data, out, welds, paper=None, count=None, a0=False):
    from pypdf import PdfWriter
    sheet_size(data, paper)
    errors, warnings = iso_validate.check(data)
    if errors or any("separate pieces" in w for w in warnings):
        raise ValueError(str(errors or warnings))
    if not isinstance(welds, list):
        raise ValueError("welds must be a list")
    if not isinstance(a0, bool):
        raise ValueError("book.a0 must be true or false")
    choices = shortlist(data, count, welds) if count is not None else [welds]
    options, words = settings(data), WORDS[data.get("lang", "en")]
    if a0 and options["numbering"] == "sheet":
        raise ValueError("the A0 board has one list for all its views: use book.numbering \"line\"")
    pages, links, prepared, trials = plan(data, choices, paper)
    if a0 and len(pages) > 3:                                    # before anything is written
        raise ValueError("A0 board holds an overview and at most three detail sheets")
    for name in next(t for t in trials if t["selected"])["support_breaks"]:
        warnings.append(f"{name}: split inside support dimension run, check local references on both sheets")
    total = pages[0]["sheets"]
    parts, where = whereabouts(data, pages)
    formats = {p["sheet_label"]: standard(*p["sheet"]) or "{:g}x{:g}".format(*p["sheet"]) for p in pages}
    # Sheets without pipe are drawn first: if one of them has no room, nothing is written.
    lists = {}
    for page, (sheet, _) in zip(pages, prepared):
        label = page["sheet_label"]
        lists[label] = rest_of_bill(data, words, sheet.bill_rest, label, page["sheet"], total, page.get("bill", {}).get("title"))
    book = []                                                    # (sheet label, title, sheet or None for a page with pipe)
    if options["cover"]:
        page = dict(title=sheet_title(data, words, "1", total), line_title=data.get("title", ""), sheet_label="1", sheets=total,
                    sheet=sheet_size(data, paper, "cover"), dn=data.get("dn"), info=data.get("info", {}),
                    template=template_of(data.get("template"), "cover"))
        formats["1"] = standard(*page["sheet"]) or "{:g}x{:g}".format(*page["sheet"])
        bill = (parts, where, "1A") if data.get("specification") else None

        def index(rest):
            lists["1"] = ["1A"] if rest else []
            return index_rows(data, pages, links, {k: [v if isinstance(v, str) else v[0] for v in rows] for k, rows in lists.items()}, formats, words)
        _, rest = iso_cover.cover(page, words, facts(data), index, bill)
        lists["1"] = rest_of_bill(data, words, rest, "1", page["sheet"], total, words["bill_line"], where)
        labels = {k: [label for label, _ in rows] for k, rows in lists.items()}
        cover, _ = iso_cover.cover(page, words, facts(data), lambda _: index_rows(data, pages, links, labels, formats, words), bill)
        book += [("1", page["title"], cover)]
        book += [(label, sheet.page["title"], sheet) for label, sheet in lists["1"]]
    for page in pages:
        book += [(page["sheet_label"], page["title"], None)]
        book += [(label, sheet.page["title"], sheet) for label, sheet in lists[page["sheet_label"]]]
    base = Path(out)
    folder = base.parent / (base.name + "_sheets")
    folder.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    reports, plain, ready = [], [], iter(zip(pages, prepared))
    for label, title, sheet in book:
        stem = folder / f"{base.name}-{label.rstrip('ABCDEFGHIJKLMNOPQRSTUVWXYZ').zfill(2)}{label.lstrip('0123456789')}"
        if sheet:
            plain.append(finish(sheet, stem, label))
            warnings += [f"sheet {label}: {r}" for r in sheet.remarks]
        else:
            page, both = next(ready)
            report = layout(page, stem, both)
            report["file"] = stem.name
            reports.append(report)
            warnings += [f"sheet {label}: {r}" for r in report.pop("remarks")]
            Path(str(stem) + ".json").write_text(json.dumps(page, ensure_ascii=False, indent=2), encoding="utf8")
        writer.append(str(stem) + ".pdf", outline_item=title)
    writer.write(str(base) + ".pdf")
    writer.close()
    # Full-line CSV coordinates refer to the original legs. Add ownership for lookup.
    line = Line(data)
    owners = {field: {str(k): r["sheet"] for r in reports for k in r[field]} for field in ("welds", "cuts")}
    support_sheets = {tag: r["sheet"] for r in reports for tag in r["supports"]}
    for path in iso_lists.write(data, str(base), support_sheets=support_sheets):
        field = Path(path).stem.rsplit("_", 1)[-1]
        added = None
        if field in owners:
            added = "Лист" if data.get("lang") == "ru" else "Sheet"
        elif field == "parts" and options["numbering"] == "sheet":
            added = words["bill_local"]
        if added:
            with open(path, encoding="utf-8-sig", newline="") as f:
                head, *rows = csv.reader(f, delimiter=";")
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                table = csv.writer(f, delimiter=";")
                table.writerow(head + [added])
                table.writerows(row + [owners[field][row[0]] if field in owners else where[part]] for row, part in
                                zip(rows, parts if field == "parts" else rows))
    if a0:
        board(data, pages, base)
    sources = [{"from": g["from"], "to": g["to"], "read": g["read"], "read_total": g.get("read_total")}
               for g in data["legs"] if g.get("read")]
    result = dict(title=data.get("title", ""), format=paper or (None if data.get("template") else "A3"), transitions=links,
                  sheets=reports, plain_sheets=plain, alternatives=trials,
                  warnings=warnings, source_dimensions=sources,
                  cuts=len(iso_parts.cuts(line)), welds=len(inventory(line)), supports=len(line.supports),
                  length_mm=sum(c[1] for c in iso_parts.cuts(line)),
                  clean=not any(r["pairs"] or r["struck"] or r["touching"] for r in reports)
                  and not any(r["pairs"] or r["struck"] for r in plain))
    Path(str(base) + "_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return result
