"""STEP model of a pipe line -> iso.json. Needs a CAD kernel: pip install "cadquery-ocp>=7.9,<8"

Parts are recognised by name first (English and Russian words), then by shape: a torus is an elbow, a
plain hollow cylinder a pipe, a cone a reducer, a disc with bolt holes a flange. What stays unknown is
listed, so that the agent or the engineer can name it with --as.

usage: python from_step.py model.step [-o line.json] [--under NAME] [--list] [--as "PARTNAME=valve:ball"] [--start X,Y,Z]
"""
import argparse
import json
import os
import re

import numpy as np

import route

WORDS = [("gasket", r"gasket|прокладк"), ("bolt", r"\bdin\s*(?:933|934|125)\b|\bbolt|\bstud|\bnut\b|washer|болт|шпильк|гайк|шайб"), ("flange", r"flange|фланец|заглушк"),
         ("valve", r"valve|кран|задвижк|клапан|затвор"), ("elbow", r"elbow|\bbend|отвод"), ("olet", r"olet|бобышк"), ("tee", r"\btee\b|тройник"),
         ("reducer", r"reducer|переход"), ("support", r"support|guide|anchor|shoe|clamp|hanger|опор|хомут|подвес"), ("cap", r"\bcap\b|днищ"),
         ("bellows", r"bellows|expansion joint|компенсатор"), ("nozzle", r"\bnozzle\b|штуцер"), ("box", r"strainer|filter|meter|coupling|фильтр|расходомер|муфт"), ("pipe", r"pipe|tube|труба")]
KIND = [("ball", r"ball|шаров"), ("globe", r"globe|запорн|регулир|control"), ("check", r"check|обратн"), ("butterfly", r"butterfly|дисков|затвор"),
        ("needle", r"needle|игольч"), ("plug", r"plug|пробков"), ("3way", r"3.?way|тр[её]хход"), ("gate", r"gate|задвижк")]


def read(path, under=None, *, hierarchy=False):
    """[(name, shape in world coordinates), ...] of all solids, one row per part occurrence."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool
    doc = TDocStd_Document(TCollection_ExtendedString("iso"))
    rd = STEPCAFControl_Reader()
    rd.SetNameMode(True)
    if rd.ReadFile(path) != IFSelect_RetDone or not rd.Transfer(doc):
        raise SystemExit(f"cannot read {path}")
    tool, out = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main()), []

    def name(lab):
        a = TDataStd_Name()
        return a.Get().ToExtString() if lab.FindAttribute(TDataStd_Name.GetID_s(), a) else ""

    def walk(lab, loc, inside, label="", ancestors=()):
        ref = TDF_Label()
        own = name(lab)
        if XCAFDoc_ShapeTool.IsReference_s(lab):
            XCAFDoc_ShapeTool.GetReferredShape_s(lab, ref)
            loc = loc.Multiplied(XCAFDoc_ShapeTool.GetLocation_s(lab))
            real = name(ref)
            own = real if real and not re.fullmatch(r"(SOLID|COMPOUND|NAUO\d*|=>.*)", real) else own
            lab = ref
        inside = inside or not under or under.lower() in own.lower()
        kids = TDF_LabelSequence()
        XCAFDoc_ShapeTool.GetComponents_s(lab, kids)
        if kids.Length():
            for i in range(1, kids.Length() + 1):
                walk(kids.Value(i), loc, inside, own, ancestors + (own,))
        elif inside:
            row = (own or label, XCAFDoc_ShapeTool.GetShape_s(lab).Moved(loc))
            out.append((*row, ancestors) if hierarchy else row)
    top = TDF_LabelSequence()
    tool.GetFreeShapes(top)
    for i in range(1, top.Length() + 1):
        walk(top.Value(i), TopLoc_Location(), False)
    return out


def faces(shape, *, trimmed=False):
    """Analytic faces: cylinders, cones and tori with their size along the axis, and planes."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Torus
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    def v(p):
        return np.array([p.X(), p.Y(), p.Z()])
    out, ex = {"cyl": [], "cone": [], "torus": [], "plane": []}, TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        f = TopoDS.Face_s(ex.Current())
        ex.Next()
        s = BRepAdaptor_Surface(f)
        k, (u1, u2, v1, v2) = s.GetType(), BRepTools.UVBounds_s(f)
        if k == GeomAbs_Cylinder:
            c = s.Cylinder()
            o, d = v(c.Axis().Location()), v(c.Axis().Direction())
            out["cyl"].append({"r": c.Radius(), "a": o + d * v1, "b": o + d * v2, "d": d})
        elif k == GeomAbs_Cone:
            c = s.Cone()
            o, d, h = v(c.Axis().Location()), v(c.Axis().Direction()), c.SemiAngle()
            out["cone"].append({"a": o + d * v1 * np.cos(h), "b": o + d * v2 * np.cos(h), "d": d,
                                "ra": abs(c.RefRadius() + v1 * np.sin(h)), "rb": abs(c.RefRadius() + v2 * np.sin(h))})
        elif k == GeomAbs_Torus:
            t = s.Torus()
            p = t.Position()
            out["torus"].append({"R": t.MajorRadius(), "r": t.MinorRadius(), "o": v(t.Location()), "x": v(p.XDirection()), "y": v(p.YDirection()), "u": (u1, u2)})
        elif k == GeomAbs_Plane:
            g = GProp_GProps()
            BRepGProp.SurfaceProperties_s(f, g)
            out["plane"].append({"c": v(g.CentreOfMass()), "n": v(s.Plane().Axis().Direction()), "area": g.Mass()})
            if trimmed:
                out["plane"][-1]["face"] = f
    return out


def bbox(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    x = np.array(b.Get())
    return x[:3], x[3:]


def coax(c, d, o, tol=1.0):
    return abs(c["d"].dot(d)) > .999 and np.linalg.norm(np.cross(c["a"] - o, d)) < tol


def kind_of(name, f):
    low = name.lower().replace("_", " ")
    if re.match(r"\s*(уголок\b|швеллер\b|angle (iron|profile|bar)\b|frame member\b)", low):
        return "structure", True
    for k, pat in WORDS:
        if re.search(pat, low):
            return k, True
    if f["torus"] and max(t["R"] for t in f["torus"]) > 1.2 * max(t["r"] for t in f["torus"]):
        return "elbow", False
    if not f["cyl"]:
        return "?", False
    big = max(f["cyl"], key=lambda c: c["r"])
    L = max(np.linalg.norm(c["b"] - c["a"]) for c in f["cyl"] if coax(c, big["d"], big["a"]))
    holes = [c for c in f["cyl"] if abs(c["d"].dot(big["d"])) > .999 and not coax(c, big["d"], big["a"])]
    if len(holes) >= 4:
        return "flange", False
    if any(np.linalg.norm(c["b"] - c["a"]) > .3 * big["r"] for c in f["cone"]):
        return "reducer", False
    if all(coax(c, big["d"], big["a"]) for c in f["cyl"]) and L > .3 * big["r"]:
        return "pipe", False
    cross = [c for c in f["cyl"] if abs(c["d"].dot(big["d"])) < .02 and c["r"] > .3 * big["r"]]
    if cross and len({round(c["r"], 1) for c in f["cyl"]}) <= 4:
        return "tee", False
    return "?", False


def elbow(f):
    t = max(f["torus"], key=lambda t: t["r"])
    us = [x["u"] for x in f["torus"] if abs(x["R"] - t["R"]) < 1]
    u1, u2 = min(u[0] for u in us), max(u[1] for u in us)

    def at(u, R):
        return t["o"] + (t["x"] * np.cos(u) + t["y"] * np.sin(u)) * R
    return {"p": at(u1, t["R"]), "q": at(u2, t["R"]), "c": at((u1 + u2) / 2, t["R"] / np.cos((u2 - u1) / 2)), "od": 2 * t["r"]}


def tee(f):
    """The run goes through to both sides of the branch."""
    top = max(c["r"] for c in f["cyl"])
    cs = sorted((c for c in f["cyl"] if c["r"] > .45 * top), key=lambda c: -c["r"])
    for run in cs:
        for br in cs:
            if abs(run["d"].dot(br["d"])) > .02 or run["r"] < br["r"] - .5:
                continue
            m = run["a"] + run["d"] * (br["a"] - run["a"]).dot(run["d"])
            s = along(f, m, run["d"], run["r"])
            if s and s[0] < -.8 * br["r"] and s[1] > .8 * br["r"]:
                tip = max((br["a"], br["b"]), key=lambda x: np.linalg.norm(x - m))
                return {"p": m + run["d"] * s[0], "q": m + run["d"] * s[1], "c": m, "b": tip}
    return None


def bore(od):
    """Outside diameter -> nominal size, ISO and GOST pipes; an unusual pipe keeps its diameter."""
    table = {15: 21.3, 20: 26.9, 25: 33.7, 32: 42.4, 40: 48.3, 50: 60.3, 65: 76.1, 80: 88.9, 100: 114.3, 125: 139.7, 150: 168.3, 200: 219.1,
             250: 273, 300: 323.9, 350: 355.6, 400: 406.4, 450: 457, 500: 508, 600: 610, 700: 711, 800: 813, 900: 914, 1000: 1016}
    dn = min(table, key=lambda k: abs(table[k] / od - 1))
    return dn if abs(table[dn] / od - 1) < .06 else round(od)


def along(f, o, d, r):
    """Extent of a part along the axis (o, d): its end planes that the axis goes through."""
    s = [(p["c"] - o).dot(d) for p in f["plane"] if abs(p["n"].dot(d)) > .999 and np.linalg.norm(np.cross(p["c"] - o, d)) < r]
    s += [(x - o).dot(d) for c in f["cyl"] + f["cone"] if coax(c, d, o, .3 * r) for x in (c["a"], c["b"])]
    return (min(s), max(s)) if s and max(s) - min(s) > .1 else None


def face_spans(face, a, b):
    """Intersect a finite segment with the trimmed planar face, including holes."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.gp import gp_Pnt
    edge = BRepBuilderAPI_MakeEdge(gp_Pnt(*a), gp_Pnt(*b)).Edge()
    section = BRepAlgoAPI_Common(edge, face)
    if not section.IsDone():
        raise ValueError("could not verify contact with a support face")
    edges = TopExp_Explorer(section.Shape(), TopAbs_EDGE)
    while edges.More():
        lo, hi = bbox(edges.Current())
        if np.linalg.norm(hi - lo) > 1e-5:
            yield (lo + hi) / 2, np.linalg.norm(hi - lo)
        edges.Next()


def contact_centres(face, a, b, shift):
    for centre, _ in face_spans(face, a + shift, b + shift):
        yield centre - shift


def check_beam_face(frame, shapes):
    """The declared A/B ends must bound one continuous top face along the beam."""
    a, b = np.array(frame["axis"], float)
    u = (b - a) / frame["length"]
    for shape in shapes:
        for f in faces(shape, trimmed=True)["plane"]:
            if abs(f["n"][2]) < 1 - 1e-9 or abs(f["c"][2] - a[2]) > .5:
                continue
            shift = np.array([0., 0., f["c"][2] - a[2]])
            for centre, width in face_spans(f["face"], a + shift - 2*u, b + shift + 2*u):
                if abs(width - frame["length"]) <= .5 and np.linalg.norm(centre - shift - (a+b)/2) <= .5:
                    return
    raise ValueError(f"{frame['id']}: beam axis does not match a continuous STEP face")


def support_axes(faces, pipes, tolerance=.5):
    """Evidence for one support axis: pipe-coaxial band or a finite tangent contact."""
    hits = []
    for pipe in pipes:
        a, b = pipe["p"], pipe["q"]
        d = route.unit(b - a)
        radius = pipe["od"] / 2
        def on_pipe(point):
            return 0 < (point - a).dot(d) < np.linalg.norm(b - a)
        bands = [(v["a"] + v["b"]) / 2 for v in faces["cyl"]
                 if radius - tolerance <= v["r"] <= 2 * radius and coax(v, d, a, tolerance)]
        for point in bands:
            if on_pipe(point):
                hits.append((pipe, point, "coaxial cylinder"))
        if bands:
            continue
        for face in faces["plane"]:
            c = face["c"]
            normal = face["n"]
            shift = normal * (c - a).dot(normal)
            if abs(normal.dot(d)) >= 1e-5 or abs(np.linalg.norm(shift) - radius) > tolerance:
                continue
            if "face" in face:
                for point in contact_centres(face["face"], a, b, shift):
                    hits.append((pipe, point, "tangent contact midpoint"))
                continue
            point = a + d * (c - a).dot(d)
            if (on_pipe(point) and abs(face["n"].dot(d)) < 1e-5 and
                    abs(np.linalg.norm(c - point) - radius) <= tolerance and
                    np.linalg.norm(np.cross(c - point, face["n"])) <= tolerance):
                hits.append((pipe, point, "tangent face"))
    unique = []
    for hit in hits:
        if not any(p is hit[0] and np.linalg.norm(c - hit[1]) <= tolerance for p, c, _ in unique):
            unique.append(hit)
    return unique


def frame_groups(members):
    """Separate repeated occurrences by physical contact, even under identical assembly names."""
    if not members:
        return
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    boxes = [bbox(m["shape"]) for m in members]
    remaining = set(range(len(members)))
    while remaining:
        seed = min(remaining)
        remaining.remove(seed)
        connected = [seed]
        for i in connected:
            a, b = boxes[i]
            for j in sorted(remaining):
                if members[i]["parents"] != members[j]["parents"]:
                    continue
                c, d = boxes[j]
                if np.any(a > d + .01) or np.any(c > b + .01):
                    continue
                distance = BRepExtrema_DistShapeShape(members[i]["shape"], members[j]["shape"])
                if distance.IsDone() and distance.Value() <= .01:
                    connected.append(j)
                    remaining.remove(j)
        yield [members[k] for k in sorted(connected)]


def frame_supports(members, pipes, lang, warnings):
    """Only a single unambiguous contact can place an assembly. Restraint stays unknown."""
    for group in frame_groups(members):
        ids = [m["source_id"] for m in group]
        planes = [face for m in group for face in m["faces"]["plane"]]
        hits = support_axes({"plane": planes, "cyl": []}, pipes)
        if len(hits) != 1:
            candidates = [hit[0]["source_id"] for hit in hits]
            warnings.append(f"frame {ids}: check contact, candidate pipes {candidates}, omitted")
            continue
        pipe, point, basis = hits[0]
        label = "Опора" if lang == "ru" else "Support"
        warnings.append(f"frame {ids}: check assembly and restraint on pipe #{pipe['source_id']}")
        yield dict(type="support", kind="bearing", c=point, dn=pipe["dn"], text=[label],
                   basis=basis, member_ids=ids, pipe_id=pipe["source_id"], od=float(pipe["od"]))


def nominal_length(name):
    match = re.search(r"(?:\bL\s*=\s*|(?:труба|pipe)\s+\d+(?:[.,]\d+)?\s*[xх×]\s*\d+(?:[.,]\d+)?\s*[xх×]\s*)(\d+(?:[.,]\d+)?)", name, re.I)
    return float(match[1].replace(",", ".")) if match else None


def convert(path, under=None, given=None, lang="en", start=None, tol=6.0, *, occurrences=None, rows=None):
    """Returns (iso.json dict, warnings, [(name, type, by name?), ...])."""
    given, table, parts, rest, warn = given or {}, [], [], [], []
    sources, frames = [], []
    if rows is None:
        rows = read(path, under, hierarchy=True)
    if occurrences is not None:
        if (not occurrences or len(set(occurrences)) != len(occurrences) or
                any(type(i) is not int or i < 1 or i > len(rows) for i in occurrences)):
            raise ValueError(f"choose distinct occurrence numbers from 1 to {len(rows)}")
        occurrences = set(occurrences)
    for idx, (name, shape, ancestors) in enumerate(rows, 1):
        if occurrences is not None and idx not in occurrences:
            continue
        f = faces(shape, trimmed=True)
        k, sure = kind_of(name, f)
        sub = None
        if not sure and any(re.search("опор|support|soporte", s, re.I) for s in ancestors):
            k = "structure"
        for key, val in given.items():
            if key.lower() in name.lower():
                k, _, sub = val.partition(":")
                sure = True
        sources.append(dict(id=idx, name=name, parents=ancestors, type=k))
        table.append((name, k, sure))
        if k == "structure" and f["plane"]:
            frames.append(dict(source_id=idx, parents=ancestors, shape=shape, faces=f))
        if k in ("structure", "bolt", "gasket"):
            continue
        low = name.lower()
        if k == "elbow" and f["torus"]:
            e = elbow(f)
            parts.append({"type": "elbow", "source_id": idx, "name": name, "dn": round(e.pop("od")), **e})
        elif k in ("pipe", "nozzle") and f["cyl"]:
            c = max(f["cyl"], key=lambda c: c["r"])
            a, b = along(f, c["a"], c["d"], c["r"]) or (0, np.linalg.norm(c["b"] - c["a"]))
            part = dict(type="pipe", name=name, dn=round(2 * c["r"]), od=2 * c["r"], source_id=idx,
                        p=c["a"] + c["d"] * a, q=c["a"] + c["d"] * b)
            if k == "nozzle":
                part.update(type="box", text=[name])
            else:
                length = nominal_length(name)
                if length is not None and abs(length - (b - a)) > .5:
                    warn.append(f"#{idx} {name}: named length {length:g} mm, geometry {b-a:.3f} mm")
            parts.append(part)
        elif k == "reducer" and f["cone"]:
            c = max(f["cone"], key=lambda c: max(c["ra"], c["rb"]))
            ends = sorted((p for p in f["plane"] if p["n"].dot(c["d"]) ** 2 > .99), key=lambda p: p["c"].dot(c["d"]))
            a, b = (ends[0]["c"], ends[-1]["c"]) if len(ends) > 1 else (c["a"], c["b"])
            flip = (c["b"] - c["a"]).dot(b - a) < 0
            ra, rb = (c["rb"], c["ra"]) if flip else (c["ra"], c["rb"])
            parts.append({"type": "reducer", "source_id": idx, "name": name, "p": a, "q": b,
                          "bore_p": bore(2 * ra) if ra > 0 else 0, "bore_q": bore(2 * rb) if rb > 0 else 0,
                          "ecc": bool(re.search(r"ecc|эксц", low)) or None, "text": [name]})
        else:
            rest.append((name, k, sub, f, shape, idx))
    pipes = [p for p in parts if p["type"] == "pipe"]
    if not pipes:
        raise SystemExit("no pipes recognised; run with --list and name them with --as")
    parts.extend(frame_supports(frames, pipes, lang, warn))

    def axis(c):
        """The pipe whose axis passes nearest to a point (and is not far along it)."""
        best = None
        for p in pipes:
            d = route.unit(p["q"] - p["p"])
            s = (c - p["p"]).dot(d)
            off = np.linalg.norm(c - p["p"] - d * s)
            far = max(-s, s - np.linalg.norm(p["q"] - p["p"]), 0)
            if best is None or off * 3 + far < best[0]:
                best = (off * 3 + far, p, d, off)
        return best[1:]

    for name, k, sub, f, shape, idx in rest:
        low, (lo, hi) = name.lower(), bbox(shape)
        c = (lo + hi) / 2
        p, d, off = axis(c)
        r = p["dn"] / 2
        if k == "support":
            hits = support_axes(f, pipes)
            if len(hits) != 1:
                candidates = [hit[0]["source_id"] for hit in hits]
                warn.append(f"support {name}: check contact, candidate pipes {candidates}, omitted")
                continue
            pipe, point, basis = hits[0]
            sk = next((kind for kind, pattern in (("anchor", "anchor|неподвиж"), ("guide", "guide|направл"),
                       ("clamp", "clamp|хомут"), ("rest", "shoe|скольз")) if re.search(pattern, low)), "bearing")
            parts.append(dict(type="support", kind=sub or sk, name=name, c=point, dn=pipe["dn"], text=[name],
                              basis=basis, source_id=idx, pipe_id=pipe["source_id"]))
            continue
        if k == "tee":
            t = tee(f)
            if t:
                parts.append({"type": "tee", "source_id": idx, "name": name, "text": [name], **t})
                continue
        if k == "olet" and f["cyl"]:
            br = max(f["cyl"], key=lambda c: c["r"])
            m = min((br["a"], br["b"]), key=lambda x: np.linalg.norm(np.cross(x - p["p"], d)))
            tip = br["b"] if m is br["a"] else br["a"]
            parts.append({"type": "olet", "source_id": idx, "name": name, "c": p["p"] + d * (m - p["p"]).dot(d), "b": tip, "text": [name]})
            continue
        s = along(f, p["p"], d, 1.2 * r)
        if s is None:
            warn.append(f"not placed: {name or 'unnamed part'} ({k}), {off:.0f} mm off the pipe axis")
            continue
        q = {"type": k if k in route.INLINE else "box", "source_id": idx, "name": name, "p": p["p"] + d * s[0], "q": p["p"] + d * s[1], "dn": p["dn"]}
        if k == "valve":
            q.update(kind=sub or next((n for n, pat in KIND if re.search(pat, low)), "gate"), text=[name],
                     ends="bw" if re.search(r"\bbw\b|приварк", low) else "flanged")
        elif k == "flange":
            q["neck"] = bool(f["cone"])
            length = np.linalg.norm(p["q"] - p["p"])
            if not q["neck"] and s[0] >= -.01 and s[1] <= length + .01 and (abs(s[0]) < .01 or abs(s[1]-length) < .01):
                q.update(overlay=True, c=(q["p"] + q["q"]) / 2, len=s[1] - s[0],
                         outer=q["p"] if abs(s[0]) < .01 else q["q"])
                warn.append(f"{name}: flat flange overlaps pipe end, verify slip-on connection")
        else:
            q["text"] = [name or "?"]
            if k == "?":
                warn.append(f"unknown part drawn as a box: {name or 'unnamed'} (name it with --as \"{name}=valve:ball\")")
        parts.append(q)
    snap([p for p in parts if not p.get("overlay")], tol)
    doc, w = route.build(parts, tol, lang, start)
    for g in doc["legs"]:
        if g.get("dn"):
            g["dn"] = bore(g["dn"])
    doc["source_items"] = sources
    if warn or w:
        doc["import_warnings"] = list(warn) + list(w)
    return {"title": os.path.splitext(os.path.basename(path))[0], "source": "STEP: " + os.path.basename(path), **doc}, warn + w, table


def snap(parts, tol):
    """Close small gaps (gaskets, root gaps): an in-line end moves to the pipe or elbow end next to it."""
    def ends(p):
        return [(p, k) for k in ("p", "q", "b") if p.get(k) is not None]
    e = [x for p in parts if p["type"] != "support" for x in ends(p)]
    for i, (p, k) in enumerate(e):
        for q, m in e[i + 1:]:
            if p is not q and 0 < np.linalg.norm(p[k] - q[m]) <= tol:
                a, b = (p, k), (q, m)
                fix, move = (a, b) if p["type"] in ("pipe", "elbow") else (b, a)
                move[0][move[1]] = np.array(fix[0][fix[1]])


def convert_traverses(path, manifest, under=None, given=None, lang="en"):
    """Resolve each selected line against the same physical frame occurrences."""
    import iso_traverse
    rows = read(path, under, hierarchy=True)
    lang = manifest.get("lang", lang)
    lines = iso_traverse.indexed(manifest.get("lines"), "lines")
    frames = iso_traverse.indexed(manifest.get("traverses"), "traverses")
    project = dict(lang=lang, traverses=list(frames.values()), lines=[])
    occupied = set()

    def claim(entry, field):
        ids = entry.get(field)
        if (not isinstance(ids, list) or not ids or any(type(i) is not int or not 1 <= i <= len(rows) for i in ids)
                or occupied.intersection(ids) or len(ids) != len(set(ids))):
            raise ValueError(f"{entry['id']}: choose distinct STEP occurrences for {field}")
        occupied.update(ids)
        return ids

    groups = {}
    for tag, frame in frames.items():
        ids = claim(frame, "member_ids")
        check_beam_face(iso_traverse.beam(frame), [rows[i-1][1] for i in ids])
        refs = frame.get("lines", list(lines))
        if not isinstance(refs, list) or any(not isinstance(n, str) or n not in lines for n in refs):
            raise ValueError(f"{tag}: unknown lines")
        groups[tuple(sorted(ids))] = tag, refs
    for name, entry in lines.items():
        selected = claim(entry, "occurrences")
        expected = {ids: tag for ids, (tag, refs) in groups.items() if name in refs}
        selected = selected + [i for ids in expected for i in ids]
        line, _, _ = convert(path, under, given, lang, entry.get("start"), occurrences=selected, rows=rows)
        line.update(id=name, title=name)
        if "book" in entry:
            line["book"] = entry["book"]
        for leg in line["legs"]:
            for it in leg.get("items", []):
                ids = tuple(sorted(it.get("member_ids", [])))
                if ids in expected:
                    it["traverse_id"] = expected.pop(ids)
        if expected:
            raise ValueError(f"{name}: expected one verified contact per frame {expected}, "
                             f"check --list and geometry: {line.get('import_warnings', [])}")
        project["lines"].append(line)
    iso_traverse.prepare(project)
    return project


def main():
    ap = argparse.ArgumentParser(description="STEP -> iso.json")
    ap.add_argument("src")
    ap.add_argument("-o", "--out")
    ap.add_argument("--under", help="only the sub-assembly whose name contains this text")
    ap.add_argument("--list", action="store_true", help="only show what each part was taken for")
    ap.add_argument("--occurrences", type=int, nargs="+", help="only these numbered occurrences from --list in the same --under scope")
    ap.add_argument("--traverses", metavar="MANIFEST", help="map distinct line and shared frame occurrences to one project")
    ap.add_argument("--as", dest="given", action="append", default=[], metavar="NAME=TYPE[:KIND]")
    ap.add_argument("--start", help="X,Y,Z near the end the line starts from")
    ap.add_argument("--lang", default="en", choices=("en", "ru"))
    a = ap.parse_args()
    given = dict(x.rsplit("=", 1) for x in a.given)
    if a.list:
        for idx, (name, shape, parents) in enumerate(read(a.src, a.under, hierarchy=True), 1):
            k, sure = kind_of(name, faces(shape))
            print(f"{idx:5} {k:9} {'by name ' if sure else 'by shape'} {' / '.join((*parents, name))}")
        return
    try:
        if a.traverses:
            if a.start or a.occurrences:
                ap.error("specify start and occurrences per line in the manifest")
            with open(a.traverses, encoding="utf-8-sig") as f:
                doc = convert_traverses(a.src, json.load(f), a.under, given, a.lang)
            warn = [w for line in doc["lines"] for w in line.get("import_warnings", [])]
        else:
            doc, warn, table = convert(a.src, a.under, given, a.lang, [float(v) for v in a.start.split(",")] if a.start else None,
                                       occurrences=a.occurrences)
    except ValueError as exc:
        ap.error(str(exc))
    out = a.out or os.path.splitext(a.src)[0] + ".json"
    json.dump(doc, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if a.traverses:
        print(f"{out}: {len(doc['traverses'])} traverses, {len(doc['lines'])} lines")
    else:
        print(f"{out}: {len(table)} parts, {len(doc['legs'])} legs")
    for w in warn:
        print("  WARNING:", w)


if __name__ == "__main__":
    main()
