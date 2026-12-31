"""From model millimetres to the sheet: axes, symbol sizes, stretched pipe, scale. Not to scale by design."""
import math

import numpy as np
from iso_dims import Dimensions, dimension_label
from iso_line import V, unit
from iso_paper import ARROW, C30, GAP, H_DIM, S30, seg_gap, tw

PAPER = {"up-right": (C30, S30), "up-left": (-C30, S30), "down-right": (C30, -S30), "down-left": (-C30, -S30)}
ELBOW = 5.0                                 # paper length of an elbow leg (corner to weld dot)
SYM_LEN = {"valve": 11.0, "reducer": 7.0, "flange": 3.4, "orifice": 3.0, "bellows": 11.0, "cap": 3.0,
           "box": 9.0, "support": 0.0, "olet": 0.0, "weld": 0.0, "mark": 0.0}


class Iso(Dimensions):
    """A line laid out on paper: every leg gets u (its direction there), k (its foreshortening) and map."""

    def __init__(self, data):
        super().__init__(data)
        self.highlight = bool(self.rounding and self.rounding.get("highlight", True))
        self.above = self.dimensions.get("text") == "above"
        view = {"x": "up-right", "y": "up-left", **data.get("view", {})}
        self.ax = [V(*PAPER[view["x"]]), V(*PAPER[view["y"]]), V(0, 1)]
        self.view = view
        for g in self.legs:
            p2 = sum(g["v"][k] * self.ax[k] for k in range(3))
            g.update(u=unit(p2), k=np.linalg.norm(p2) / max(np.linalg.norm(g["v"]), 1e-9), f=1.0)
            ends = [("node", s, s, ELBOW if self.corner(n) else 0.0, None) for n, s in ((g["a"], 0.0), (g["b"], g["L"]))]
            g["blocks"] = [ends[0], *((it["type"], *it["s"], it.get("size", SYM_LEN[it["type"]]), it) for it in g["items"]), ends[1]]

    def paper_map(self, g, k):
        """Model distance -> paper distance along the leg: fixed sizes for symbols, k*sqrt(len) for pipe."""
        xs, ys, y = [0.0], [0.0], 0.0
        bl = g["blocks"]
        free = []                                            # indices of stretchable pieces
        prev = bl[0]
        for cur in bl[1:]:
            start = prev[3] if prev[0] == "node" else 0.0
            stop = cur[3] if cur[0] == "node" else 0.0
            ln = max(cur[1] - prev[2], 0)
            pipe = start + stop + (0 if ln < 1 else max(k * math.sqrt(ln) * g["f"] * g["k"], 14.0 if len(bl) > 3 else 6.0))
            y += pipe
            xs.append(cur[1]); ys.append(y); free.append(len(xs) - 1)
            if cur[2] > cur[1]:
                y += cur[3]
                xs.append(cur[2]); ys.append(y)
            prev = cur
        xs, ys = np.array(xs), np.array(ys)
        keep = np.concatenate([[True], np.diff(xs) > 1e-6])
        xs, ys = xs[keep], ys[keep]
        # Insert fitting faces before stretching short dimension intervals.
        layout_stops = sorted(set(g["stops"]) | {it["at"] for it in g["supports"]})
        if g["supports"] and "support_span" in g:
            layout_stops = sorted(set(layout_stops).union(g["support_span"]))
        if g["faces"] or g["supports"] or self.dimensions.get("valves") == "center":
            stations = np.union1d(xs, layout_stops)
            xs, ys = stations, np.interp(stations, xs, ys)
        # Inline values need room between the arrows. Above-line values can span the arrows.
        for a, b in zip(layout_stops, layout_stops[1:]):
            if g["supports"] or self.rounding:
                label, _ = dimension_label(b - a, self.rounding, precise=True, approx=True)
                width = tw(label, H_DIM) + 2 * GAP + 1
                need = max(width, 2 * ARROW + 2) if self.above else width + 2 * ARROW
            elif self.above or g["detailed"] or g["faces"]:
                width = tw(self.dim_text(g, a, b), H_DIM) + 2 * GAP + 1
                need = max(width, 2 * ARROW + 2) if self.above else width + 2 * ARROW
            else:
                need = tw(f"~{b - a:.0f}", H_DIM) + 2 * ARROW + 2 * GAP + 1.0
            pa, pb = np.interp([a, b], xs, ys)
            if pb - pa < need:
                m = (xs >= b - 1e-6)
                inside = (xs > a + 1e-6) & (xs < b - 1e-6)
                scale = need / max(pb - pa, 1e-6)
                ys[inside] = pa + (ys[inside] - pa) * scale
                ys[m] += need - (pb - pa)
        # A centre reference must still hit the stem after stretching either side for text.
        for it in g["items"]:
            if it["type"] != "valve" or not it.get("len") or it["at"] not in layout_stops:
                continue
            a, b = it["s"]
            left, mid, right = np.interp([a, it["at"], b], xs, ys)
            extra = (mid - left) - (right - mid)
            if extra > 0:
                ys[xs >= b - 1e-6] += extra
            else:
                ys[xs >= it["at"] - 1e-6] -= extra
        return xs, ys

    def layout(self, k):
        pos, todo = {}, []
        first = self.legs[0]["a"]
        for g in self.legs:
            g["map"] = self.paper_map(g, k)
        for root in [first] + list(self.at):
            if root in pos:
                continue
            pos[root] = V(0, 0) if not pos else V(max(p[0] for p in pos.values()) + 40, 0)
            todo = [root]
            while todo:
                n = todo.pop()
                for g, e in self.at[n]:
                    m = g["b"] if e == 0 else g["a"]
                    if m not in pos:
                        pos[m] = pos[n] + g["u"] * g["map"][1][-1] * (1 if e == 0 else -1)
                        todo.append(m)
        return pos

    def tangle(self, pos, clear=14.0):
        """Unrelated legs that cross or run close: total depth, 0 when the layout is clean."""
        bad = 0.0
        for i, g in enumerate(self.legs):
            for h in self.legs[i + 1:]:
                if {g["a"], g["b"]} & {h["a"], h["b"]}:
                    continue
                d = seg_gap(pos[g["a"]], pos[g["b"]], pos[h["a"]], pos[h["b"]])
                if d < clear:
                    bad += 1 + (clear - d) / clear
        return bad

    def fit(self, w, h, kmax=3.0):
        """Largest scale that fits, with crossing legs pulled apart first."""
        def scale():
            lo, hi = 0.02, kmax
            for _ in range(22):
                k = (lo + hi) / 2
                p = np.array(list(self.layout(k).values()))
                size = p.max(axis=0) - p.min(axis=0)
                lo, hi = (k, hi) if size[0] <= w and size[1] <= h else (lo, k)
            return lo
        k = scale()
        bad = self.tangle(self.layout(k))
        for _ in range(4):
            if not bad:
                break
            best = None
            for g in self.legs:
                f0 = g["f"]
                for m in (0.6, 1.25, 1.5, 2.2):
                    g["f"] = f0 * m
                    if 0.3 <= g["f"] <= 4:
                        kk = scale()
                        t = self.tangle(self.layout(kk)) + 0.1 * abs(math.log(g["f"]))
                        if best is None or t < best[0]:
                            best = (t, g, g["f"], kk)
                g["f"] = f0
            if best is None or best[0] >= bad - 0.05:
                break
            bad, best[1]["f"], k = best[0], best[2], best[3]
        pos = self.layout(k)
        self.crossed = sum(seg_gap(pos[g["a"]], pos[g["b"]], pos[h["a"]], pos[h["b"]]) == 0 for i, g in enumerate(self.legs)
                           for h in self.legs[i + 1:] if not {g["a"], g["b"]} & {h["a"], h["b"]})
        return pos
