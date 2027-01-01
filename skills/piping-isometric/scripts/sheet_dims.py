"""Dimension rows beside the pipe and where they find room."""
import math

import numpy as np
from iso_dims import dimension_label
from iso_line import V
from iso_paper import GAP, H_DIM, LW_THIN, Paper, seg_poly, tw

DIM_FIRST, DIM_STEP = 11.0, 7.0             # offset of the first chain, distance to the overall one
KEEP_ROWS = 300.0                           # cost of a support row that is not next to the pipe; less than one overlap


class Rows:
    def dim_shapes(self, g, stops, e, off):
        """Shapes of one chain: extension lines, dimension lines, values (skewed into the pipe's plane)."""
        points = [self.P(g, s) for s in stops]
        texts = [self.iso.dim_label(g, a, b) for a, b in zip(stops, stops[1:])]
        return self.dimension_row(g["u"], points, texts, e, off)

    def dimension_row(self, u, q, texts, e, off):
        shapes, draw = [], []
        for p in q:
            shapes.append(("ext", seg_poly(p + e * 5.5, p + e * (off + 1.5), 0.15)))
        for pa, pb, (txt, changed) in zip(q, q[1:], texts):
            A, B = pa + e * off, pb + e * off
            m = (A + B) / 2
            r = u if (u[0] > 1e-6 or (abs(u[0]) <= 1e-6 and u[1] > 0)) else -u
            n = V(-r[1], r[0])
            up = e if e.dot(n) > 0 else -e
            w, h = tw(txt, H_DIM), H_DIM
            obl = math.degrees(math.atan2(up.dot(r), up.dot(n)))
            if self.iso.above:
                m = m + up * (h / 2 + GAP) / max(up.dot(n), .5)
            t = np.array([m + r * sx * (w / 2 + .5) + up * sy * (h / 2 + .4) / max(up.dot(n), .5)
                          for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
            shapes.append(("text", t))
            half = w / 2 + GAP
            if self.iso.above:
                shapes.append(("dim", seg_poly(A, B, 0.3)))
            else:
                shapes += [("dim", seg_poly(A, m - u * half, 0.3)), ("dim", seg_poly(m + u * half, B, 0.3))]
            draw.append((pa, pb, A, B, m, r, obl, half, txt, changed))
        return shapes, draw

    def dim_dirs(self, g):
        out = []
        for k in range(3):
            if k in g["axes"] and len(g["axes"]) == 1:
                continue
            a = self.iso.ax[k]
            if abs(a.dot(g["u"])) > 0.95:
                continue
            out += [(a, k), (-a, k)]
        return out

    def dimensions(self):
        chains, total = [], self.iso.dimensions.get("total", True)
        for g in self.iso.legs:
            if g["g"].get("dim") is False:
                continue
            chains.append({"g": g, "in": g["stops"], "all": [0.0, g["L"]] if len(g["stops"]) > 2 and total else None})
        placed = {}

        def rows(c, e, off):
            sh, dr = self.dim_shapes(c["g"], c["in"], e, off)
            if c["all"]:
                s2, d2 = self.dim_shapes(c["g"], c["all"], e, off + DIM_STEP)
                sh, dr = sh + s2, dr + d2
            return sh, dr

        def best(c, own):
            g, top = c["g"], None
            mid = (self.P(g, 0) + self.P(g, g["L"])) / 2
            for e, k in self.dim_dirs(g):
                for off in (DIM_FIRST, 14.0, 17.5, 21.0, 25.0, 30.0):
                    sh, dr = rows(c, e, off)
                    base = off * 1.5 + (0 if e.dot(mid - self.centre) > 0 else 14)
                    if top is None or base < top[0]:
                        v = base + self.paper.cost(sh, {own, f"leg{g['i']}"}, 1e18 if top is None else top[0])
                        if top is None or v < top[0]:
                            top = (v, sh, dr, e, off)
            return top
        for _ in range(3):
            for i, c in sorted(enumerate(chains), key=lambda t: t[1]["g"]["map"][1][-1]):
                own = f"dim{i}"
                self.paper.drop(own)
                placed[i] = best(c, own)
                for kind, p in placed[i][1]:
                    self.paper.add(own, kind, p)
        chosen = {c["g"]["i"]: {"own": f"dim{i}", "pipe": f"leg{c['g']['i']}", "e": placed[i][3], "off": placed[i][4], "draw": placed[i][2],
                                "rows": lambda e, off, c=c: rows(c, e, off)} for i, c in enumerate(chains)}
        supports = self.support_dimensions(chosen)
        for c in chosen.values():
            for d in c["draw"]:
                self.draw_dim(c["e"], *d)
        if supports and "ISO_DIM_SUPPORT" not in self.doc.layers:
            self.doc.layers.add("ISO_DIM_SUPPORT", lineweight=LW_THIN)
        for e, args in supports:
            self.draw_dim(e, *args, layer="ISO_DIM_SUPPORT")

    def support_dimensions(self, chosen):
        """Dimension support axes. On the side of a leg's own rows they go next to the pipe and push those rows out."""
        placed = []
        baseline = self.iso.support_mode == "baseline"
        for run in self.iso.support_runs():
            g0, reverse = run[0]
            u = g0["u"] * (-1 if reverse else 1)
            origin = self.pos[g0["b" if reverse else "a"]]
            distance = 0.0
            if "support_span" in g0:
                lo, hi = g0["support_span"]
                origin = self.P(g0, lo)
                distance = -lo
            last, last_at, uncertain = origin, 0.0, False
            spans = []
            for g, back in run:
                uncertain |= bool(g["g"].get("approx"))
                for it in (reversed(g["supports"]) if back else g["supports"]):
                    at = distance + (g["L"] - it["at"] if back else it["at"])
                    if at - last_at < 1e-6:
                        continue
                    p = self.P(g, it["at"])
                    value = at if baseline else at - last_at
                    label = dimension_label(value, self.iso.rounding, precise=True, approx=uncertain or it.get("approx"),
                                            start=0 if baseline else last_at)
                    spans.append((origin if baseline else last, p, label))
                    last, last_at = p, at
                    if not baseline:
                        uncertain = bool(it.get("approx") or g["g"].get("approx"))
                distance += g["L"]
            if not spans:
                continue
            closure = self.iso.support_closure(run)
            if closure:
                label = dimension_label(closure[-1] - closure[-2], self.iso.rounding, precise=True, approx=uncertain,
                                        start=last_at)
                spans.append((last, self.P(g0, closure[-1]), label))
            best = None
            legs = [chosen[g["i"]] for g, _ in run if g["i"] in chosen]
            depth = DIM_STEP * (len(spans) if baseline else 1)
            for e, _ in self.dim_dirs(g0):
                # Two paper axes can point to the same side of a pipe, so compare sides, not directions.
                near = [c for c in legs if (u[0] * e[1] - u[1] * e[0]) * (u[0] * c["e"][1] - u[1] * c["e"][0]) > 0]
                for off in (11, 15, 19, 23, 27, 31, 36, 42, 49, 57):
                    if best and off * 1.5 >= best[0]:
                        continue
                    shapes, draw = [], []
                    for i, (a, b, text) in enumerate(spans):
                        height = off + (i * DIM_STEP if baseline else 0)
                        sh, dr = self.dimension_row(u, [a, b], [text], e, height)
                        shapes.extend(sh)
                        draw.extend(dr)
                    # A crowded leg may have no clean place further out: then its rows stay where they are.
                    cost = off * 1.5 + self.paper.cost(shapes) + (KEEP_ROWS if near else 0)
                    if best is None or cost < best[0]:
                        best = cost, shapes, draw, e, []
                    if not near:
                        continue
                    skip = {c["own"] for c in near}
                    moved = [(c, max(off + depth, c["off"])) for c in near]
                    cost = off * 1.5 + self.paper.cost(shapes, skip) + sum(1.5 * (to - c["off"]) for c, to in moved)
                    moved = [(c, to, *c["rows"](e, to)) for c, to in moved]
                    values = Paper((-1e9, -1e9, 1e9, 1e9))   # the pushed rows must not run through the support values
                    for kind, poly in shapes:
                        if kind == "text":
                            values.add("support", kind, poly)
                    cost += sum(self.paper.cost(sh, skip | {c["pipe"]}) + values.cost(sh) for c, _, sh, _ in moved)
                    if cost < best[0]:
                        best = cost, shapes, draw, e, moved
            _, shapes, draw, e, moved = best
            for c, to, sh, dr in moved:
                self.paper.drop(c["own"])
                c["e"], c["off"], c["draw"] = e, to, dr
                for kind, poly in sh:
                    self.paper.add(c["own"], kind, poly)
            for kind, poly in shapes:
                self.paper.add(f"support-dim{g0['i']}", kind, poly)
            placed += [(e, args) for args in draw]
        return placed
