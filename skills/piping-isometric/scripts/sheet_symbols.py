"""Symbols of the components in common use, one method per item type. sheet_gost.py has those of GOST."""
import math

import iso_parts
import numpy as np
from iso_line import GO, V, unit
from iso_paper import LW_BOX, LW_PIPE, LW_SYM, LW_THIN, box_poly, seg_poly

FLANGE_W, FLANGE_H = 1.3, 3.6               # flange plate: thickness, half height


class Symbols:
    def plate(self, c, u, x, t=FLANGE_W, h=FLANGE_H):
        q = [c - u * t / 2 - x * h, c + u * t / 2 - x * h, c + u * t / 2 + x * h, c - u * t / 2 + x * h]
        self.poly(q, self.symbol)
        self.sym("sym", q)

    @property
    def gost(self):
        return self.iso.d.get("symbols") == "gost"

    def draw_item(self, g, it, c, x):
        """The symbol of the chosen set; what the standard does not have keeps its common symbol."""
        own = getattr(self, "gost_" + it["type"], None) if self.gost else None
        (own or getattr(self, "s_" + it["type"]))(g, it, c, g["u"], x)

    def s_valve(self, g, it, c, u, x):
        """Flanged / welded valve between its two faces: [flange][body][flange], stem towards the operator."""
        a, b = self.P(g, it["s"][0]), self.P(g, it["s"][1])
        pair = iso_parts.valve_ends(it)
        pad = max({"flanged": 1.0, "sw": 0.9, "threaded": 0.9}.get(e, 0.0) for e in pair)
        for f, t, ends in zip((a, b), it["s"], pair):
            if ends == "flanged":
                self.line(f - x * FLANGE_H, f + x * FLANGE_H, self.symbol)
            elif ends in ("sw", "threaded"):
                self.socket(f, u, x, ends)
            else:
                self.weld_at(f, g, t)
        fa, fb = a + u * pad, b - u * pad
        h = 2.9
        A, B = [fa - x * h, fa + x * h], [fb - x * h, fb + x * h]
        if g["g"].get("flow") == -1:                           # A is where the flow comes in
            A, B = B, A
        k = it.get("kind", "gate")
        mid = (fa + fb) / 2
        (self.gost_body if self.gost else self.valve_body)(k, it, A, B, mid, u, x)
        self.sym("sym", [A[0], B[0], B[1], A[1]])
        self.stem(g, it, k, mid, u)

    def socket(self, f, u, x, ends):
        if self.gost and ends == "threaded":                   # a coupling: a dash on each side of the pipe
            for s in (1, -1):
                self.line(f - u * 1.2 + x * s, f + u * 1.2 + x * s, self.symbol)
        else:
            self.line(f - x * 1.5, f + x * 1.5, self.symbol)

    def valve_body(self, k, it, A, B, mid, u, x):
        """A: two corners where the flow comes in, B: where it leaves."""
        if k == "butterfly":
            self.line(A[0], A[1], self.symbol); self.line(B[0], B[1], self.symbol)
            self.line(A[0], B[1], self.symbol); self.dot(mid, 0.7, self.symbol)
        elif k == "check":
            self.poly([A[0], A[1], mid], self.symbol, fill=True)       # the filled half is the inlet side
            self.poly([B[0], B[1], mid], self.symbol)
        else:
            for T in (A, B):
                if k == "ball":
                    self.poly([mid + unit(T[0] - mid) * 1.45, T[0], T[1], mid + unit(T[1] - mid) * 1.45], self.symbol, close=False)
                else:
                    self.poly([T[0], T[1], mid], self.symbol)
            if k == "plug":
                self.poly(box_poly(mid, 2.4, 2.4), self.symbol, fill=True)
            if k == "3way":
                self.third(mid, u, x)
            if k == "globe":
                self.dot(mid, 1.0, self.symbol)
            if k == "ball":
                self.msp.add_circle(tuple(mid), 1.45, dxfattribs={"layer": self.symbol})

    def third(self, mid, u, x):
        """The third way of a valve, to the side of the pipe."""
        q = [mid, mid - x * 5.4 - u * 2.4, mid - x * 5.4 + u * 2.4]
        self.poly(q, self.symbol)
        self.sym("sym", q)

    def stem(self, g, it, k, mid, u):
        o = it.get("operator", "U" if 2 not in g["axes"] else "E")
        if k != "check" and o:
            up = unit(sum(GO[o][n] * self.iso.ax[n] for n in range(3)))
            bar = self.iso.ax[1] if abs(u.dot(self.iso.ax[1])) < 0.9 else self.iso.ax[0]
            top = mid + up * 6.2
            low = mid + up * (1.45 if k == "ball" and not (self.gost and it.get("drive") == "relief") else 0)
            if self.gost and it.get("drive") == "relief":
                self.spring(low, top, up, bar)
                self.sym("sym", seg_poly(mid, top + up * 2.6, 1.2))
                return
            self.line(low, top, self.symbol, LW_BOX)
            if it.get("drive") == "relief":
                for q in (3.2, 4.2, 5.2):
                    self.line(mid + up * q - u * 1.3, mid + up * (q + .8) + u * 1.3, self.symbol, LW_BOX)
            elif k == "needle" and not self.gost:
                q = [mid + up * 4.6, top + up * 1.2 - bar * 1.7, top + up * 1.2 + bar * 1.7]
                self.poly(q, self.symbol)
                self.sym("sym", q)
            elif it.get("drive") == "actuator":
                self.msp.add_circle(tuple(mid + up * 7.4), 2.0, dxfattribs={"layer": self.symbol, "lineweight": LW_BOX})
                self.sym("sym", box_poly(mid + up * 7.4, 4, 4))
            else:
                self.line(top - bar * 2.4, top + bar * 2.4, self.symbol)
                self.sym("sym", seg_poly(top - bar * 2.4, top + bar * 2.4, 0.4))
            self.sym("sym", seg_poly(mid, top, 0.4))

    def s_flange(self, g, it, c, u, x):
        """Plate at the joint face; a weld neck tapers from the plate to its weld."""
        a, b = self.P(g, it["s"][0]), self.P(g, it["s"][1])
        side = 1 if it.get("face", "b") == "b" else -1         # which end of the span is the joint face
        face, neck = (b, a) if side > 0 else (a, b)
        n = u * side
        pl = face - n * (FLANGE_W / 2 + it.get("gap", 0.0))
        self.plate(pl, u, x)
        if np.linalg.norm(neck - pl) > .05:
            self.paper.add("sym", "pipe", seg_poly(neck, pl, .5))
        if it.get("neck", True) and np.linalg.norm(neck - pl) > FLANGE_W:
            r = pl - n * FLANGE_W / 2
            if np.linalg.norm(neck - r) > 3.2:
                self.line(neck, r - n * 3.2, self.symbol if self.spec else "ISO_PIPE", LW_PIPE)
                neck = r - n * 3.2
            q = [r - x * 1.7, neck, r + x * 1.7]
            self.poly(q, self.symbol, close=False)
            self.sym("sym", q)
        else:
            self.line(neck, pl - n * FLANGE_W / 2, self.symbol if self.spec else "ISO_PIPE", LW_PIPE)

    def s_reducer(self, g, it, c, u, x):
        a, b = self.P(g, it["s"][0]), self.P(g, it["s"][1])
        big, small = (a, b) if it.get("big", "a") == "a" else (b, a)
        H, h = 2.8, 1.2
        flat = {"bottom": -1, "top": 1}.get(it.get("flat"), 0) if it.get("ecc") else 0
        off = x * (H - h) * flat
        q = [big - x * H, big + x * H, small + off + x * h, small + off - x * h]
        self.poly(q, self.symbol)
        self.sym("sym", q)

    def s_bellows(self, g, it, c, u, x):
        a, b = self.P(g, it["s"][0]), self.P(g, it["s"][1])
        n, pts = 4, []
        for i in range(2 * n + 1):
            pts.append(a + (b - a) * i / (2 * n) + x * (2.8 if i % 2 else 1.6))
        self.poly(pts, self.symbol, close=False)
        self.poly([p - x * 2 * (p - a - (b - a) * ((p - a).dot(b - a) / (b - a).dot(b - a))).dot(x) for p in pts], self.symbol, close=False)
        self.sym("sym", [a - x * 2.8, b - x * 2.8, b + x * 2.8, a + x * 2.8])

    def s_box(self, g, it, c, u, x):
        """Any other in-line component: strainer, flow meter, coupling. Its label says what it is."""
        a, b = self.P(g, it["s"][0]), self.P(g, it["s"][1])
        q = [a - x * 2.6, b - x * 2.6, b + x * 2.6, a + x * 2.6]
        self.poly(q, self.symbol)
        self.line(q[0], q[2], self.symbol, LW_THIN)
        self.sym("sym", q)

    def through(self, a, b):
        """The axis of a part whose symbol stands on the pipe: a part with a length interrupts the pipe itself."""
        if np.linalg.norm(b - a) > .05:
            self.line(a, b, self.symbol if self.spec else "ISO_PIPE", LW_PIPE)
            self.paper.add("sym", "pipe", seg_poly(a, b, .5))

    def s_orifice(self, g, it, c, u, x):
        for s in it["s"]:                                      # close to a flange the plate stands alone
            face = self.P(g, s)
            flange = any(f["type"] == "flange" and min(abs(s - e) for e in f["s"]) < 1 for f in g["items"])
            if not flange or np.linalg.norm(face - c) > 2:
                self.through(face, c)
        self.plate(c, u, x, 0.7, 3.8)
        self.line(c + x * 3.8, c + x * 6, self.symbol)

    def s_cap(self, g, it, c, u, x):
        s = 1 if it["at"] > g["L"] / 2 else -1
        if it.get("len"):                                      # the pipe ends where the cap begins
            c = self.P(g, it["s"][0 if s > 0 else 1])
        self.msp.add_ellipse(tuple(c), tuple(x * 2.0), 0.7, dxfattribs={"layer": self.symbol},
                             start_param=math.pi if s * (x[0] * u[1] - x[1] * u[0]) < 0 else 0,
                             end_param=2 * math.pi if s * (x[0] * u[1] - x[1] * u[0]) < 0 else math.pi)
        self.line(c - x * 2, c + x * 2, self.symbol)
        self.sym("sym", box_poly(c, 4, 4))

    def s_support(self, g, it, c, u, x):
        """Guide: a short bar on each side of the pipe; anchor: a cross; rest: a shoe under the pipe."""
        k = it.get("kind", "guide")
        if k == "clamp":
            # A band around the pipe, without assuming the restraint type.
            band = [c + u * a + x * b for a, b in ((-.85, -2.6), (.85, -2.6), (.85, 2.6), (-.85, 2.6))]
            self.poly(band, self.symbol)
            self.sym("sym", band)
            return
        if k == "anchor":
            for s in (1, -1):
                self.line(c - unit(u + x * s) * 2.6, c + unit(u + x * s) * 2.6, self.symbol)
            self.sym("sym", box_poly(c, 4, 4))
            return
        sides = (1, -1) if k == "guide" else (-1,)
        for s in sides:
            m = c + x * 1.9 * s
            self.line(m - u * 2.6, m + u * 2.6, self.symbol)
            self.sym("sym", seg_poly(m - u * 2.6, m + u * 2.6, 0.3))
        if k in ("rest", "bearing"):
            m = c - x * 3.1
            self.line(m - u * 3.4, m + u * 3.4, self.symbol, 50)

    def s_olet(self, g, it, c, u, x):
        """Branch boss with a dashed stub of the other line."""
        d = V(*GO[it.get("go", "U")])
        b = unit(sum(d[n] * self.iso.ax[n] for n in range(3)))
        q = [c - u * 1.9 + b * .4, c + u * 1.9 + b * .4, c + u * .9 + b * 3, c - u * .9 + b * 3]
        self.poly(q, self.symbol)
        self.sym("sym", q)
        tip = c + b * 13
        self.line(c + b * 3, tip, "ISO_PIPE", LW_SYM, "DASHED")
        self.paper.add("sym", "pipe", seg_poly(c + b * 3, tip, 0.4))
        self.squiggle(tip, b, u)
        it["tip"], it["p"] = tip, c

    def s_weld(self, g, it, c, u, x):
        pass

    def s_mark(self, g, it, c, u, x):
        pass

    def squiggle(self, c, u, x):
        """Break mark at the end of a pipe that continues elsewhere."""
        x = unit(x - u * x.dot(u))
        pts = [c + x * 2.6 * (1 - 2 * t) + u * 0.9 * math.sin(2 * math.pi * t) for t in np.linspace(0, 1, 15)]
        self.poly(pts, "ISO_SYMBOL", close=False, lw=LW_BOX)
        self.sym("sym", box_poly(c, 5.5, 5.5))
