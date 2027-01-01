"""Symbols of GOST 21.205-2016 (valves, drives, supports, orifice, bellows) and GOST 2.784-96 (joints, reducers, caps,
guide and sliding support). Both leave the size free.

Not in these standards, so the common symbol stays: needle valve (drawn as a stop valve), socket weld, clamp, bearing of
unknown restraint, olet, box, eccentric reducer (a triangle with one side along the pipe), weld dots.
"""
import numpy as np
from iso_line import unit
from iso_paper import LW_BOX, LW_PIPE, LW_SYM, box_poly, seg_poly

BAR = 1.0                                     # from a joint face to the bar of its flange: two bars make a joint


class Gost:
    def bar(self, c, x, h, lw=LW_SYM):
        self.line(c - x * h, c + x * h, self.symbol, lw)
        self.sym("sym", seg_poly(c - x * h, c + x * h, .3))

    def gost_body(self, k, it, A, B, mid, u, x):
        if it.get("drive") == "relief":
            k = "globe"                                      # a safety valve: a plain body under a spring
        if k == "butterfly":
            self.poly([A[0], B[0], B[1], A[1]], self.symbol)
            v = unit(B[1] - A[1]) * 1.3 - x * 2
            self.line(mid - v, mid + v, self.symbol)
            self.dot(mid, .5, self.symbol)
            return
        if k == "ball":                                      # the same in both sets
            self.valve_body(k, it, A, B, mid, u, x)
            return
        self.poly([*A, mid], self.symbol)
        self.poly([*B, mid], self.symbol, fill=k == "check")  # from the white half to the black one
        if k == "gate":
            self.line(mid - x * 2.9, mid + x * 2.9, self.symbol, LW_SYM)
        if k in ("plug", "3way"):
            self.dot(mid, .9, self.symbol)
        if k == "3way":
            self.third(mid, u, x)

    def spring(self, low, top, up, bar):
        """Spring of a safety valve."""
        n, foot = 6, low + up * 3.2                         # clear of the body
        rise = (top + up * 1.6 - foot) / n
        pts = [low, foot, *(foot + rise * (.5 + i) + bar * (1.1 if i % 2 else -1.1) for i in range(n)), foot + rise * n, top + up * 2.6]
        self.poly(pts, self.symbol, close=False, lw=LW_BOX)

    def gost_flange(self, g, it, c, u, x):
        """One bar. It makes the double bar of a flanged joint with the next flange or valve face."""
        a, b = self.P(g, it["s"][0]), self.P(g, it["s"][1])
        face, back = (b, a) if it.get("face", "b") == "b" else (a, b)
        at = face + unit(back - face) * min(BAR, np.linalg.norm(back - face) / 2) if np.linalg.norm(back - face) > .1 else face
        self.line(back, at, self.symbol if self.spec else "ISO_PIPE", LW_PIPE)
        self.paper.add("sym", "pipe", seg_poly(back, face, .5))
        self.bar(at, x, 3.2)

    def gost_reducer(self, g, it, c, u, x):
        """A triangle pointing to the small end."""
        a, b = self.P(g, it["s"][0]), self.P(g, it["s"][1])
        big, small = (a, b) if it.get("big", "a") == "a" else (b, a)
        q = [big - x * 2.4, big + x * 2.4, small]
        if it.get("ecc") and it.get("flat"):
            q = [big, big + x * 3.6 * (1 if it["flat"] == "bottom" else -1), small]
        self.poly(q, self.symbol)
        self.sym("sym", q)

    def gost_bellows(self, g, it, c, u, x):
        a, b = self.P(g, it["s"][0]), self.P(g, it["s"][1])
        n = 6
        at = [a + (b - a) * i / n for i in range(n + 1)]
        high = [2.8 if i % 2 else 1.7 for i in range(n + 1)]
        for s in (1, -1):
            self.poly([p + x * h * s for p, h in zip(at, high)], self.symbol, close=False)
        for p, h in zip(at, high):
            self.line(p - x * h, p + x * h, self.symbol, LW_BOX)
        self.sym("sym", [a - x * 2.8, b - x * 2.8, b + x * 2.8, a + x * 2.8])

    def gost_orifice(self, g, it, c, u, x):
        """The pipe squeezed from both sides."""
        self.through(self.P(g, it["s"][0]), self.P(g, it["s"][1]))
        for s in (1, -1):
            q = [c + x * s * 3.4 - u * 2.2, c + x * s * 1, c + x * s * 3.4 + u * 2.2]
            self.poly(q, self.symbol, close=False)
            self.sym("sym", q)

    def gost_cap(self, g, it, c, u, x):
        """A bar behind the open end of the pipe."""
        s = 1 if it["at"] > g["L"] / 2 else -1
        if it.get("len"):
            c = self.P(g, it["s"][0 if s > 0 else 1])
        self.bar(c + u * s * 1.3, x, 2.4)
        self.sym("sym", box_poly(c + u * s * .7, 2, 2))

    def gost_support(self, g, it, c, u, x):
        """Fixed: a cross. Guide: a bar on each side and a stem. Sliding: one bar under the pipe."""
        k = it.get("kind", "guide")
        if k not in ("guide", "rest"):
            self.s_support(g, it, c, u, x)
            return
        for s in (1, -1) if k == "guide" else (-1,):
            m = c + x * 1.5 * s
            self.line(m - u * 2.6, m + u * 2.6, self.symbol)
            self.sym("sym", seg_poly(m - u * 2.6, m + u * 2.6, .3))
        if k == "guide":
            self.line(c - x * 1.5, c - x * 5, self.symbol)
            self.sym("sym", seg_poly(c - x * 1.5, c - x * 5, .3))
