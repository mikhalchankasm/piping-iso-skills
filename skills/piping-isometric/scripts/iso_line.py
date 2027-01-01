"""The pipe itself, in millimetres of the model: route, fittings, cuts, welds, supports.

Nothing here knows about paper. Lists, checks and PCF need no more than this; iso_dims.py adds the choice of
dimensions and iso_layout.py the way onto a sheet.
"""
import math

import iso_parts
import numpy as np
from iso_words import WORDS

GO = {"E": (1, 0, 0), "W": (-1, 0, 0), "N": (0, 1, 0), "S": (0, -1, 0), "U": (0, 0, 1), "D": (0, 0, -1)}
NO_PIPE = 3.0                               # two parts closer than this, mm, are welded directly to each other


def direction(go):
    """'N', 'U', also 45 degree ones: 'NE', 'EU'."""
    v = np.sum([GO[c] for c in go.upper()], axis=0).astype(float)
    return v / np.linalg.norm(v)


def V(*a):
    return np.array(a, float)


def unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else v * 0


def model_offset(g, station):
    """Cumulative world offset relative to the straightened drawing axis."""
    shift = g["shift"].copy()
    for a, b, delta in g["offsets"]:
        if station > a:
            shift += delta * min(1., (station - a) / (b - a))
    return shift


class Line:
    def __init__(self, data):
        self.d = data
        self.words = WORDS[data.get("lang", "en")]
        self.pts = {k: V(*v) for k, v in data.get("points", {}).items()}
        self.legs = []
        for i, g in enumerate(data["legs"]):
            a, b = g["from"], g["to"]
            if a not in self.pts:
                if self.pts and "go" not in g:
                    raise SystemExit(f"leg {i}: unknown point {a}")
                self.pts.setdefault(a, V(0, 0, 0))
            if b not in self.pts:
                self.pts[b] = self.pts[a] + direction(g["go"]) * float(g["len"])
            v = self.pts[b] - self.pts[a]
            L = float(np.linalg.norm(v))
            w = np.where(np.abs(v) < 0.03 * L, 0, v)            # a small slope is not drawn
            axes = [k for k in range(3) if abs(w[k]) > 0]
            self.legs.append({"i": i, "a": a, "b": b, "L": L, "v": w, "axes": axes, "g": g,
                              "items": sorted((dict(it) for it in g.get("items", [])), key=lambda t: t["at"])})
        self.at = {}
        for g in self.legs:
            self.at.setdefault(g["a"], []).append((g, 0))
            self.at.setdefault(g["b"], []).append((g, 1))
        self.ends = data.get("ends", {})
        self.model_nodes = {}
        self.supports = [(g, it) for g, start in self.route()
                         for it in (g["items"] if start == g["a"] else reversed(g["items"]))
                         if it["type"] == "support"]
        self.name_supports()
        for g in self.legs:
            sizes = g["g"].get("takeouts", {})
            if not isinstance(sizes, dict) or any(n not in (g["a"], g["b"]) or
                    not (self.corner(n) or len(self.at[n]) >= 3 or self.d.get("nodes", {}).get(n, {}).get("olet")) or type(size) not in (int, float)
                    or not 0 < size <= g["L"] + .001 for n, size in sizes.items()):
                raise ValueError("takeouts must be positive distances to fitting faces on this leg")
            g["bores"] = iso_parts.bore_profile(g)
            for piece in g["g"].get("pieces", []):
                if piece.get("dn") and piece["dn"] != iso_parts.piece_bore(self, g, piece):
                    raise ValueError(f"leg {g['a']}-{g['b']}: cut {piece['no']} DN{piece['dn']} disagrees with route bore")
            self.join_elbows(g)
            self.place_items(g)
            self.model_offsets(g)
        self.uncut = []                                      # legs whose pipe lengths cannot be worked out
        if data.get("elbow") or data.get("specification") or "piece_label" in data:
            self.cut_pipe()
        for g in self.legs:
            if "support_span" in g["g"]:
                g["support_span"] = self.support_span(g)

    def place_items(self, g):
        """Both faces of every part, mm from the start of the leg."""
        for it in g["items"]:
            ln = float(it.get("len", 0))
            a, b = it["at"] - ln / 2, it["at"] + ln / 2
            it["s"] = (max(a, 0), min(b, g["L"]))

    def join_elbows(self, g):
        """Name every joint of an elbow once: two elbows in a row share a weld, a listed weld may repeat one."""
        bare = list(g["g"].get("bare", []))
        ends = {e: self.takeout(g[e], g) for e in ("a", "b") if self.corner(g[e]) and g[e] not in bare}
        if len(ends) == 2 and all(ends.values()) and abs(g["L"] - sum(ends.values())) < NO_PIPE:
            bare.append(g["b"])                              # the first elbow keeps the dot, as in route.py
        joints = [size if e == "a" else g["L"] - size for e, size in ends.items() if size]
        welds = [s for s in g["g"].get("welds", []) if all(abs(s - j) >= 2 for j in joints)]
        if len(bare) > len(g["g"].get("bare", [])) or len(welds) < len(g["g"].get("welds", [])):
            g["g"] = {**g["g"], "bare": bare, "welds": welds}

    def model_offsets(self, g):
        def vector(v):
            if not isinstance(v, list) or len(v) != 3 or any(type(x) not in (int, float) or not math.isfinite(x) for x in v):
                raise ValueError("model offset must be three finite numbers in mm")
            return np.array(v, float)
        g["shift"] = vector(g["g"].get("origin_offset", [0, 0, 0]))
        g["offsets"] = []
        for it in g["items"]:
            if "offset_xyz" in it:
                delta = vector(it["offset_xyz"])
                a, b = it["s"]
                axis = self.pts[g["b"]] - self.pts[g["a"]]
                if it["type"] != "reducer" or not it.get("ecc") or b <= a or abs(delta.dot(unit(axis))) > .002:
                    raise ValueError("offset_xyz requires an eccentric reducer and a transverse offset")
                g["offsets"].append((a, b, delta))
        for node, station in ((g["a"], 0.), (g["b"], g["L"])):
            point = self.pts[node] + model_offset(g, station)
            if np.linalg.norm(self.model_nodes.setdefault(node, point) - point) > .002:
                raise ValueError(f"{node}: model offsets disagree at connected legs")

    def model_point(self, g, station):
        a, b = self.pts[g["a"]], self.pts[g["b"]]
        return a + (b - a) * (station / g["L"]) + model_offset(g, station)

    def name_supports(self):
        """Assign stable axis tags before partitioning, including undimensioned supports."""
        used = set()
        for _, it in self.supports:
            if "support_id" in it:
                tag = it["support_id"]
                if not isinstance(tag, str) or not tag.strip() or tag.strip() != tag or tag in used:
                    raise ValueError("support_id must be a unique nonempty string without outer spaces")
                used.add(tag)
        prefix = "ОП" if self.d.get("lang") == "ru" else "SP"
        number = 1
        for _, it in self.supports:
            if "support_id" not in it:
                while f"{prefix}-{number:02}" in used:
                    number += 1
                it["support_id"] = f"{prefix}-{number:02}"
                number += 1
        for g in self.legs:
            if any(it["type"] == "support" for it in g["items"]):
                # Freeze tags before stations() adds drawing-only fields to the item copies.
                g["g"] = dict(g["g"], items=[dict(it) for it in g["items"]])

    def support_span(self, g):
        """Two local stations in the original leg direction, independent of paper scale."""
        limits = g["g"]["support_span"]
        if not isinstance(limits, list) or len(limits) != 2:
            raise ValueError("support_span needs two bounds")
        axes = [it["at"] for it in g["items"] if it["type"] == "support" and it.get("dim", True)]
        bounds = []
        for index, limit in enumerate(limits):
            node = g[("a", "b")[index]]
            if limit in ("node", "transition"):
                if limit == "transition" and self.ends.get(node, {}).get("type") != "cont":
                    raise ValueError(f"support_span: {node} is not a continuation")
                station = g["L"] if index else 0.
            elif limit == "face":
                size = self.takeout(node, g)
                if not size:
                    raise ValueError(f"support_span: unknown fitting face at {node}")
                station = g["L"] - size if index else size
            elif limit in ("weld", "valve_center", "flange_face"):
                joints = []
                if limit == "valve_center":
                    joints = [it["at"] for it in g["items"] if it["type"] == "valve"]
                elif limit == "flange_face":
                    joints = [it["s"][int(it.get("face", "b") == "b")] for it in g["items"]
                              if it["type"] == "flange" and it.get("len")]
                else:
                    for leg, s in self.weld_stations():
                        if leg is not g:
                            continue
                        if isinstance(s, str):
                            size = self.takeout(g[s], g)
                            if not size:
                                continue
                            s = size if s == "a" else g["L"] - size
                        joints.append(s)
                candidates = [s for s in joints if axes and (s > max(axes) if index else s < min(axes))]
                if not candidates:
                    raise ValueError(f"support_span: no bounding {limit} towards {node}")
                station = min(candidates) if index else max(candidates)
            elif type(limit) in (int, float):
                station = limit
            else:
                raise ValueError("support_span needs node, transition, face, weld, valve_center, flange_face or a distance in mm")
            bounds.append(station)
        lo, hi = bounds
        if not 0 <= lo < hi <= g["L"] + 1e-6 or any(not lo < x < hi for x in axes):
            raise ValueError("support_span must enclose all dimensioned supports on this leg")
        return bounds

    def takeout(self, n, leg=None):
        """What the elbow or tee at a node takes from every leg, mm. None: not given in the source."""
        if leg is not None and n in leg["g"].get("takeouts", {}):
            return leg["g"]["takeouts"][n]
        if self.d.get("nodes", {}).get(n, {}).get("olet"):
            return 0.0
        own = self.d.get("nodes", {}).get(n, {}).get("size")
        if self.corner(n):
            (g, e), (h, f) = self.at[n]
            c = unit(g["v"]).dot(unit(h["v"])) * (1 if e == f else -1)
            return own or self.d["elbow"] * math.tan((math.pi - math.acos(max(-1.0, min(1.0, c)))) / 2) if self.d.get("elbow") else own
        return (own or self.d.get("tee")) if len(self.at[n]) > 2 else 0.0

    def cut_pipe(self):
        """Fill in pipe pieces with cut lengths, and the welds at their ends, wherever a leg has no `pieces` yet."""
        no = max([p["no"] for g in self.legs for p in g["g"].get("pieces", []) if isinstance(p["no"], int)], default=0)
        for g, n in self.route():
            if "pieces" in g["g"]:
                continue
            G = g["g"] = {**g["g"], "welds": list(g["g"].get("welds", [])), "pieces": []}
            a, b = self.takeout(g["a"], g), self.takeout(g["b"], g)
            if G.get("approx") or a is None or b is None:
                self.uncut.append(g)
                continue
            parts = [it for it in g["items"] if not it.get("overlay") and iso_parts.interrupts(it)]
            def end(n, s):
                capped = self.ends.get(n, {}).get("type") == "cap" or any(it["type"] == "cap" and abs(it["at"] - s) < 2 for it in g["items"])
                return "tee" if len(self.at[n]) > 2 else "cap" if capped else ""
            parts = [(end(g["a"], 0), 0.0, a, {})] + [(it["type"], *it["s"], it) for it in parts] + [
                (end(g["b"], g["L"]), g["L"] - b, g["L"], {})]
            for (t, _, x, it), (t2, y, _, it2) in zip(parts, parts[1:]):
                if y - x < NO_PIPE:
                    continue
                joints = [w for w in G["welds"] if x + 2 < w < y - 2]
                for kind, s in ((t, x), (t2, y)):            # valves draw their own welds, elbows too
                    if kind in ("tee", "flange", "reducer", "cap") and all(abs(w - s) > 2 for w in G["welds"]):
                        G["welds"].append(s)
                if any(part and (part.get("approx") or not part.get("len")) for part in (it, it2)):
                    self.uncut.append(g)
                    continue
                s = [x, *sorted(joints), y]
                G["pieces"] += [{"a": p, "b": q, "cut": math.floor(q - p + .5)} for p, q in zip(s, s[1:])]
            for p in G["pieces"] if n == g["a"] else reversed(G["pieces"]):
                no += 1
                p["no"] = no

    def route(self):
        """(leg, node it is entered from): one walk through the whole pipe, main run before branches."""
        tips = [n for n, v in self.at.items() if len(v) == 1]
        todo, seen, out = [self.d.get("start") or (tips or list(self.at))[0]], set(), []
        for extra in tips + list(self.at):
            todo.insert(0, extra)
        while todo:
            n = todo.pop()
            nxt = [(g, e) for g, e in self.at[n] if g["i"] not in seen]
            if not nxt:
                continue
            last = unit(out[-1][0]["v"]) if out else V(0, 0, 0)
            g, e = max(nxt, key=lambda t: abs(unit(t[0]["v"]).dot(last)))
            seen.add(g["i"])
            out.append((g, n))
            todo += [n, g["b"] if e == 0 else g["a"]]
        return out

    def weld_stations(self):
        """Shared weld order in model space. Elbow ends stay identifiable without a known radius."""
        for g, start in self.route():
            stations = iso_parts.valve_welds(g)
            for s in g["g"].get("welds", []):
                if all(abs(t - s) >= 2 for t in stations):
                    stations.append(s)
            ends = [e for e in ("a", "b") if self.corner(g[e]) and g[e] not in g["g"].get("bare", [])]
            order = (["a"] if "a" in ends else []) + sorted(stations) + (["b"] if "b" in ends else [])
            for station in (order if start == g["a"] else reversed(order)):
                yield g, station

    def named_welds(self):
        names = self.d.get("weld_names", [])
        prefix = self.d.get("weld_prefix", self.words["weld"])
        for i, (g, station) in enumerate(self.weld_stations()):
            name = str(names[i]) if i < len(names) else f"{prefix}{self.d.get('weld_from', 1) + i}"
            yield name, g, station

    def slope(self, g):
        """Fall of a nearly level leg from its start to its end, mm per mm; 0 when it is level or drawn as it runs."""
        if "slope" in g["g"]:
            return g["g"]["slope"]
        x, y, z = self.pts[g["b"]] - self.pts[g["a"]]
        run = math.hypot(x, y)
        fall = -z / run if run > 1e-6 and 2 not in g["axes"] else 0.0
        return fall if abs(fall) >= .0005 and abs(z) >= .5 else 0.0      # less is the noise of a model

    def weld_list(self):
        for name, g, station in self.named_welds():
            distance = None
            if not isinstance(station, str):
                rough = g["g"].get("approx") or any(min(abs(station - q) for q in it["s"]) < 2
                                                    for it in g["items"] if it.get("approx"))
                distance = ("~" if rough else "") + str(math.floor(station + .5))
            yield name, g["a"], g["b"], distance

    def corner(self, n):
        """Two legs meeting at an angle: an elbow."""
        if len(self.at[n]) != 2 or self.d.get("nodes", {}).get(n, {}).get("olet"):
            return False
        (g, _), (h, _) = self.at[n]
        return abs(unit(g["v"]).dot(unit(h["v"]))) < 0.999    # in space: on paper NE and U look the same
