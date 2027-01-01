"""One sheet: the pipe line work, and the order in which everything is put down."""
import math

import iso_parts
import numpy as np
from iso_canvas import Canvas
from iso_layout import ELBOW
from iso_line import V, unit
from iso_paper import LW_PIPE, LW_SYM, LW_THIN, Paper, box_poly, meet, seg_poly
from iso_template import Template, choose, free_box, values
from sheet_dims import Rows
from sheet_gost import Gost
from sheet_labels import Labels
from sheet_skew import Skew
from sheet_symbols import Symbols
from sheet_tables import Tables


class Sheet(Symbols, Gost, Skew, Rows, Labels, Tables, Canvas):
    def __init__(self, iso, size=None):
        """size: of the paper; without it that of the template, or A3."""
        spec = choose(iso.d.get("template"))
        template = Template(spec) if spec else None
        size = tuple(size or (template.size if template else (420, 297)))
        super().__init__(size, iso.above, iso.highlight, template, values({**iso.d, "sheet": size}))
        self.iso = iso
        x0, y0, x1, y1 = self.box
        self.area = (x0 + 3, y0 + 3, x1 - 3, y1 - 3)
        self.spec = bool(iso.d.get("specification"))
        self.symbol = "ISO_SYMBOL"
        self.piece_label = iso.d.get("piece_label", "length")
        self.cut_rows = iso_parts.cuts(iso) if self.piece_label == "number" else []
        self.bill = iso.d.get("bill", {})                       # given by the book of sheets
        self.bill_rest = []                                     # rows that go on to another sheet
        self.table = None
        if self.spec and self.bill.get("rows") != [] or self.cut_rows:
            self.table = self.table_place()
            if self.free[2] - self.free[0] <= 2 * iso.d.get("side", 52) + 30:
                raise SystemExit("Not enough room for the specification. Use a wider sheet.")
        self.paper = Paper(self.area)
        for x0, y0, x1, y1 in self.zones:
            self.paper.add("template", "sym", box_poly(((x0 + x1) / 2, (y0 + y1) / 2), x1 - x0, y1 - y0))
        doc = self.doc
        if self.spec:
            doc.layers.add("ISO_SPEC", lineweight=LW_THIN)
            for group in iso_parts.GROUPS:
                if group != "PIPE":
                    doc.layers.add("ISO_" + group, lineweight=LW_SYM)
        if self.cut_rows:
            doc.layers.add("ISO_CUTS", lineweight=LW_THIN)
        self.labels = []
        self.pipe_lines, self.leaders = [], []

    @property
    def free(self):
        """The part of the area where the pipe, the notes and the north arrow go."""
        return free_box(self.area, self.zones) if self.zones else self.area

    # -- pipe
    def place(self):
        iso = self.iso
        x0, y0, x1, y1 = self.free
        room = (x1 - x0 - 2 * self.iso.d.get("side", 52), y1 - y0 - 2 * 36)
        pos = iso.fit(*room)
        p = np.array(list(pos.values()))
        shift = V((x0 + x1) / 2, (y0 + y1) / 2) - (p.max(axis=0) + p.min(axis=0)) / 2
        self.pos = {k: v + shift for k, v in pos.items()}
        self.centre = V((x0 + x1) / 2, (y0 + y1) / 2)

    def P(self, g, s):
        return self.pos[g["a"]] + g["u"] * float(np.interp(s, *g["map"]))

    def cross(self, g):
        """Paper direction of a flange face / valve width: the vertical, or a horizontal axis on risers."""
        if 2 not in g["axes"]:
            return V(0, 1)
        return self.iso.ax[0]

    def sym(self, owner, pts, kind="sym"):
        self.paper.add(owner, kind, np.array(pts))

    def draw_pipe(self):
        """Pipe line work: every stretch between symbols, corners square, weld dots at the ends."""
        iso = self.iso
        self.weld_dots = {}
        for g in iso.legs:
            own = f"leg{g['i']}"
            cuts = [(it["s"], it) for it in g["items"] if it["type"] in ("valve", "reducer", "flange", "bellows", "box")
                    or it["type"] == "cap" and it.get("len")]
            t = 0.0
            for (a, b), it in sorted(cuts, key=lambda c: c[0][0]) + [((g["L"], g["L"]), None)]:
                pa, pb = self.P(g, t), self.P(g, a)
                if np.linalg.norm(pb - pa) > 0.05:
                    for qa, qb in self.broken(g, pa, pb):
                        self.pipe_span(g, qa, qb)
                    self.paper.add(own, "pipe", seg_poly(pa, pb, 0.5))
                    self.cover(g, pa, pb)
                t = b
            for it in g["items"]:
                if self.spec:
                    self.symbol = iso_parts.layer(it["type"])
                self.draw_item(g, it, self.P(g, it["at"]), self.cross(g))
            self.symbol = "ISO_SYMBOL"
        for g in iso.legs:
            for end, s in (("a", 0), ("b", 1)):
                if iso.corner(g[end]) and g[end] not in g["g"].get("bare", []):
                    c = self.pos[g[end]] + g["u"] * self.elbow_reach(g, end) * (1 if s == 0 else -1)
                    self.weld_at(c, g, end)

    def elbow_reach(self, g, end):
        """Paper distance from a corner to its weld. Without pipe behind the elbow the weld sits on the next part."""
        if end in g["faces"]:
            return np.linalg.norm(self.P(g, g["faces"][end]) - self.pos[g[end]])
        size, far, other = self.iso.takeout(g[end], g), "b" if end == "a" else "a", 0.0
        if not size:
            return ELBOW
        if self.iso.corner(g[far]):
            if g[far] not in g["g"].get("bare", []):
                return ELBOW                                 # the far elbow has a weld dot of its own
            other = self.iso.takeout(g[far], g) or 0.0
        elif len(self.iso.at[g[far]]) > 2:
            other = self.iso.takeout(g[far], g) or 0.0
        room = [g["L"] - other]
        for it in g["items"]:
            if not it.get("overlay") and it["type"] in ("valve", "reducer", "flange", "bellows", "box", "cap"):
                room.append(it["s"][0] if end == "a" else g["L"] - it["s"][1])
        if size <= min(room) - 3:                            # cut_pipe() also ignores gaps under 3 mm
            return ELBOW
        at = min([size, *room])
        return np.linalg.norm(self.P(g, at if end == "a" else g["L"] - at) - self.pos[g[end]])

    def pipe_span(self, g, a, b):
        """Keep elbows and tee arms on the fitting layer, including around crossing gaps."""
        self.pipe_lines.append((a, b))
        if not self.spec:
            self.line(a, b, "ISO_PIPE")
            return

        def reach(n, s, sign):
            end = "a" if sign > 0 else "b"
            if end in g["faces"] or self.iso.corner(n):
                return self.elbow_reach(g, end)
            if len(self.iso.at[n]) > 2:
                size = self.iso.takeout(n, g)
                return np.linalg.norm(self.P(g, s + sign * size) - self.pos[n]) if size else ELBOW
            return 0

        u, start = g["u"], self.pos[g["a"]]
        left = reach(g["a"], 0, 1)
        right = (self.pos[g["b"]] - start).dot(u) - reach(g["b"], g["L"], -1)
        lo, hi = (a - start).dot(u), (b - start).dot(u)
        stops = [lo] + sorted(v for v in (left, right) if lo < v < hi) + [hi]
        for x, y in zip(stops, stops[1:]):
            if y - x > 1e-6:
                ly = "ISO_FITTINGS" if x < left or y > right else "ISO_PIPE"
                self.line(start + x * u, start + y * u, ly, LW_PIPE)

    def broken(self, g, pa, pb, gap=2.4):
        """A pipe that passes behind another one is interrupted there."""
        if self.iso.d.get("crossing") == "none":
            return [(pa, pb)]
        ax = np.array(self.iso.ax).T                                  # 2 x 3; its null space is the viewing direction
        d = np.linalg.svd(ax)[2][2]
        d = d if d[2] > 0 else -d
        L, u, cuts = np.linalg.norm(pb - pa), unit(pb - pa), []
        for h in self.iso.legs:
            if h is g or {g["a"], g["b"]} & {h["a"], h["b"]}:
                continue
            c, e = self.pos[h["a"]], self.pos[h["b"]]
            m = np.array([pb - pa, c - e]).T
            if abs(np.linalg.det(m)) < 1e-6:
                continue
            s, t = np.linalg.solve(m, c - pa)
            if not (0 < s < 1 and 0 < t < 1):
                continue
            tg = np.interp(np.linalg.norm(pa + (pb - pa) * s - self.pos[g["a"]]), g["map"][1], g["map"][0])
            th = np.interp(np.linalg.norm(e - c) * t, h["map"][1], h["map"][0])
            mine = (self.iso.pts[g["a"]] + unit(g["v"]) * tg).dot(d)
            if mine < (self.iso.pts[h["a"]] + unit(h["v"]) * th).dot(d):
                cuts.append(s * L)
        out, x = [], 0.0
        for c in sorted(cuts):
            if c - gap > x:
                out.append((pa + u * x, pa + u * (c - gap)))
            x = c + gap
        return out + ([(pa + u * x, pb)] if x < L else [])

    def cover(self, g, pa, pb):
        u, n = g["u"], V(-g["u"][1], g["u"][0])
        L = np.linalg.norm(pb - pa)
        for key, side, lt in (("insulated", -1, "DASHED"), ("traced", 1, "DASHDOT")):
            if g["g"].get(key) and L > 9:
                a, b = pa + u * 2.2 + n * 1.5 * side, pb - u * 2.2 + n * 1.5 * side
                self.line(a, b, "ISO_LABEL", lt=lt)
                self.paper.add(f"leg{g['i']}", "pipe", seg_poly(a, b, 0.15))

    def weld_at(self, c, g, s):
        """Key each dot by leg and model station or elbow end."""
        self.dot(c, 0.62, "ISO_WELD")
        self.paper.add("weld", "dot", box_poly(c, 1.3, 1.3))
        self.weld_dots[g["i"], s] = c

    def draw_welds(self):
        for g, w in self.iso.weld_stations():
            if (g["i"], w) not in self.weld_dots:
                self.weld_at(self.P(g, w), g, w)

    def cross_field_welds(self):
        """A field weld has a cross through its dot; the notes explain it."""
        site = set(map(str, self.iso.d.get("field_welds", [])))
        for name, g, s in self.iso.named_welds() if site else ():
            if name in site:
                c, u = self.weld_dots[g["i"], s], g["u"]
                for turn in (math.pi / 4, -math.pi / 4):
                    v = V(u[0] * math.cos(turn) - u[1] * math.sin(turn), u[0] * math.sin(turn) + u[1] * math.cos(turn)) * 1.9
                    self.line(c - v, c + v, "ISO_WELD", LW_SYM)
                    self.paper.add("weld", "dot", seg_poly(c - v, c + v, .2))

    def weld_order(self):
        """Weld dots along the route, walking from the start of the line."""
        return [(self.weld_dots[g["i"], s], g, None if isinstance(s, str) else s)
                for g, s in self.iso.weld_stations()]

    def draw_ends(self):
        for n, e in self.iso.ends.items():
            g, s = self.iso.at[n][0]
            u = g["u"] if s else -g["u"]
            p = self.pos[n]
            if e.get("type", "cont") == "cont":
                self.line(p, p + u * 7, "ISO_PIPE", LW_SYM, "DASHED")
                self.paper.add("sym", "pipe", seg_poly(p, p + u * 7, 0.4))
                self.squiggle(p + u * 8, u, self.cross(g))
            elif e["type"] == "cap":
                if any(it["type"] == "cap" and min(abs(t - g["L"] * s) for t in it["s"]) < 2 for it in g["items"]):
                    continue                                 # drawn as a part of the leg
                if self.spec:
                    self.symbol = "ISO_FITTINGS"
                self.draw_item(g, {"type": "cap", "at": g["L"] * s}, p, self.cross(g))
                self.symbol = "ISO_SYMBOL"

    def flow(self):
        """One solid arrow on the longest free pipe stretch of every leg long enough."""
        for g in self.iso.legs:
            f = g["g"].get("flow")
            if not f:
                continue
            busy = [0.0] + [t for it in g["items"] for t in it["s"]] + [g["L"]]
            # Rounded, so that of two equal stretches the last is taken and not the one a rounding error prefers.
            a, b = max(reversed(list(zip(busy, busy[1:]))), key=lambda q: round(float(np.interp(q[1], *g["map"]) - np.interp(q[0], *g["map"])), 3))
            pa, pb = self.P(g, a), self.P(g, b)
            if np.linalg.norm(pb - pa) < 16:
                continue
            u = g["u"] * f
            c = pa + (pb - pa) * 0.68
            self.arrow(c + u * 2, u, "ISO_SYMBOL", 4.0, 1.15)
            self.sym("sym", [c + u * 2, c - u * 2 + V(-u[1], u[0]) * 1.2, c - u * 2 - V(-u[1], u[0]) * 1.2])

    # -- the whole sheet
    def compose(self):
        """Build all entities in memory so alternative sheets can be checked before export."""
        if self.iso.d.get("dot_grid"):
            self.dot_grid()
        self.frame()
        if self.spec and self.bill.get("rows") != []:
            self.specification()
        if self.cut_rows:
            self.cut_table()
        self.north()
        self.place()
        self.skew_planes()
        self.draw_pipe()
        self.draw_welds()
        self.cross_field_welds()
        self.draw_ends()
        self.flow()
        self.dimensions()
        self.annotate()
        self.place_labels()
        self.hatch_planes()
        self.doc.header["$LWDISPLAY"] = 1

    def check(self):
        """Independent count on the finished sheet: values and labels touching anything they must not."""
        it, bad = self.paper.items, []
        for i, (o, k, p, lo, hi) in enumerate(it):
            if k != "text":
                continue
            x0, y0, x1, y1 = self.area
            if lo[0] < x0 - 3 or lo[1] < y0 - 3 or hi[0] > x1 + 3 or hi[1] > y1 + 3:
                bad.append((o, "sheet edge"))
            for j, (o2, k2, q, lo2, hi2) in enumerate(it):
                if i == j or (k2 == "text" and j < i) or (o == o2 and k2 != "text") or k2 == "ext" and o2 == o:
                    continue
                if lo[0] < hi2[0] and hi[0] > lo2[0] and lo[1] < hi2[1] and hi[1] > lo2[1] and meet(p, q):
                    bad.append((o, k, o2, k2))
        return bad

    def build(self, out):
        self.compose()
        self.save(out)
        return self.check()
