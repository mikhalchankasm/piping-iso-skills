"""Pipe that follows no axis: hatched right triangles show the plane it lies in, their sides carry the offsets.

On an isometric sheet a skewed pipe has no readable direction of its own: NE looks like U. ISO 6412-2 asks for the
triangles; those in vertical planes are hatched vertically, those in a horizontal one along an axis.
"""
import itertools

import numpy as np
from iso_dims import dimension_label
from iso_line import V, unit
from iso_paper import H_SMALL, LW_THIN, box_poly, meet, seg_poly

STEP = 3.0                                  # between hatch lines, mm on paper


class Skew:
    def skew_planes(self):
        """The triangles go down before the dimensions and labels, which then keep clear of their sides."""
        self.planes, self.planes_text = [], []
        if self.iso.d.get("skew") == "none":
            return
        for g in self.iso.legs:
            if len(g["axes"]) < 2:
                continue
            a, b, ax = self.pos[g["a"]], self.pos[g["b"]], np.array(self.iso.ax)
            scale = np.linalg.norm(b - a) / max(np.linalg.norm(g["v"] @ ax), 1e-9)
            part = {k: g["v"][k] * scale * ax[k] for k in g["axes"]}
            flat = [k for k in g["axes"] if k != 2]
            if len(g["axes"]) == 3:
                foot = a + part[flat[0]] + part[flat[1]]
                self.plane(g, a, foot, flat, part)
                self.plane(g, a, b, [None, 2], {None: foot - a, 2: part[2]}, fixed=True)
            else:
                self.plane(g, a, b, g["axes"], part)

    def plane(self, g, a, b, sides, part, fixed=False):
        """One right triangle over a-b. sides: axes of its legs, None for a horizontal diagonal. fixed: keep their order."""
        area = abs(np.linalg.det(np.array([part[sides[0]], part[sides[1]]])))
        if area < 2 * np.linalg.norm(b - a):                 # seen edge-on: its sides would lie on the pipe
            self.planes_text += [(g, k, a, b, True) for k in sides if k is not None]
            return
        def cost(order):
            c = a + part[order[0]]
            return self.paper.cost([("ext", seg_poly(p, q, .15)) for p, q in ((a, c), (c, b))]) + sum(
                50 for h in self.iso.legs if h is not g for p, q in ((a, c), (c, b))
                if meet(seg_poly(p, q, .5), seg_poly(self.pos[h["a"]], self.pos[h["b"]], .5)))
        order = sides if fixed else min((sides, sides[::-1]), key=cost)
        c = a + part[order[0]]
        for k, p, q in ((order[0], a, c), (order[1], c, b)):
            self.line(p, q, "ISO_LABEL", LW_THIN)
            self.paper.add("skew", "ext", seg_poly(p, q, .15))
            if k is not None:
                self.planes_text.append((g, k, p, q, False))
        along = part[2] if 2 in sides else part[order[1]]
        if area > 5 * np.linalg.norm(b - a):                 # a thin triangle has no room for lines
            self.planes.append(((a, c, b), unit(along)))

    def offsets(self):
        """The sides of the triangles: how far the pipe goes along each axis."""
        names = {"x": "E", "y": "N", "z": "UP", **self.iso.d.get("axes", {})}
        for g, k, p, q, hidden in self.planes_text:
            rough = bool(g["g"].get("approx"))
            text, _ = dimension_label(abs(float((self.iso.pts[g["b"]] - self.iso.pts[g["a"]])[k])), self.iso.rounding, approx=rough)
            if hidden:
                text = f"{names['xyz'[k]]} {text}"
            if g["g"].get("dim") is not False:
                self.beside(p, q, unit(q - p), g["axes"] if hidden else [k], text, H_SMALL + .3, 2, "skew")

    def hatch_planes(self):
        """Last of all, so that no hatch line runs through a text."""
        texts = [poly for _, kind, poly, _, _ in self.paper.items if kind == "text"]
        for corners, u in self.planes:
            n = V(-u[1], u[0])
            at = sorted(p.dot(n) for p in corners)
            for s in np.arange(at[0] + STEP / 2, at[2], STEP):
                hits = []
                for p, q in itertools.combinations(corners, 2):
                    d, e = p.dot(n) - s, q.dot(n) - s
                    if d * e < 0:
                        hits.append(p + (q - p) * d / (d - e))
                if len(hits) != 2:
                    continue
                p, q = hits
                if np.linalg.norm(q - p) < 1.5:
                    continue
                for x, y in self.gaps(p, q, texts):
                    self.line(x, y, "ISO_LABEL", LW_THIN)

    @staticmethod
    def gaps(p, q, texts, step=.5):
        """The parts of a line that touch no text."""
        L, u = np.linalg.norm(q - p), unit(q - p)
        near = [t for t in texts if meet(seg_poly(p, q, .6), t)]
        if not near:
            return [(p, q)]
        free = [not any(meet(box_poly(p + u * s, 1.2, 1.2), t) for t in near) for s in np.arange(0, L, step)]
        out, start = [], None
        for i, ok in enumerate(free + [False]):
            if ok and start is None:
                start = i
            elif not ok and start is not None:
                if i - start > 2:
                    out.append((p + u * start * step, p + u * min(i * step - step, L)))
                start = None
        return out
