"""Paper geometry: letter widths, shapes and what it costs to put one on another. Millimetres on the sheet."""
import math

import numpy as np
from ezdxf.fonts import fonts
from iso_line import V, unit

FONTS = ("isocpeur.ttf", "osifont.ttf", "DejaVuSans.ttf")     # the first one installed is used
C30, S30 = math.cos(math.radians(30)), 0.5
# line weights, 1/100 mm: pipe / symbols / lettering boxes / thin
LW_PIPE, LW_SYM, LW_BOX, LW_THIN = 70, 35, 25, 18
H_DIM, H_TXT, H_SMALL = 3.0, 2.5, 2.0       # text heights, mm
ARROW, GAP = 2.6, 1.0                       # dimension arrow length; gap round a value in its line
_font = {}


def pick_font():
    """ISOCPEUR comes with CAD programs and cannot be shipped here; DejaVu Sans comes with matplotlib."""
    fm = fonts.font_manager
    for f in FONTS[:-1]:
        if fm.has_font(f):
            return f
    if not fm.has_font(FONTS[-1]):
        import matplotlib
        from pathlib import Path
        fm.scan_folder(Path(matplotlib.get_data_path()) / "fonts" / "ttf")
    return FONTS[-1]


FONT = pick_font()


def tw(text, h):
    if h not in _font:
        _font[h] = fonts.make_font(FONT, h)
    return _font[h].text_width(text)


def box_poly(c, w, h, ang=0.0):
    ca, sa = math.cos(ang), math.sin(ang)
    return np.array([(c[0] + x * ca - y * sa, c[1] + x * sa + y * ca)
                     for x, y in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))])


def seg_poly(a, b, r):
    a, b = np.asarray(a, float), np.asarray(b, float)
    u = unit(b - a) if np.linalg.norm(b - a) > 1e-6 else V(1, 0)
    n = V(-u[1], u[0]) * r
    return np.array([a - u * r * .2 - n, b + u * r * .2 - n, b + u * r * .2 + n, a - u * r * .2 + n])


def meet(p, q):
    """Convex polygons overlap (separating axis test)."""
    for P in (p, q):
        e = np.roll(P, -1, axis=0) - P
        for nx, ny in zip(-e[:, 1], e[:, 0]):
            a, b = p[:, 0] * nx + p[:, 1] * ny, q[:, 0] * nx + q[:, 1] * ny
            if a.max() <= b.min() + 1e-9 or b.max() <= a.min() + 1e-9:
                return False
    return True


def seg_gap(a, b, c, d):
    def cr(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def pt(p, s, e):
        v = e - s
        t = np.clip((p - s).dot(v) / max(v.dot(v), 1e-9), 0, 1)
        return np.linalg.norm(p - s - v * t)
    if cr(a, b, c) * cr(a, b, d) < 0 and cr(c, d, a) * cr(c, d, b) < 0:
        return 0.0
    return min(pt(a, c, d), pt(b, c, d), pt(c, a, b), pt(d, a, b))


def crossing_points(lines, pipes):
    """Unique transverse intersections on paper, excluding tips and shared endpoints."""
    hits = set()
    for a, b in lines:
        u = b - a
        for c, d in pipes:
            v, w = d - c, c - a
            det = u[0] * v[1] - u[1] * v[0]
            if abs(det) < 1e-8:
                continue
            s = (w[0] * v[1] - w[1] * v[0]) / det
            t = (w[0] * u[1] - w[1] * u[0]) / det
            if 1e-7 < s < 1 - 1e-7 and 1e-7 < t < 1 - 1e-7:
                # Adjacent dimensions share an extension. Count that location once.
                hits.add(tuple(round(float(x), 3) for x in a + s * u))
    return sorted(hits)


# cost of a moving part (row) touching something on the sheet (column)
COST = {
    "text": {"text": 1000, "sym": 700, "pipe": 700, "dot": 500, "lead": 400, "dim": 260, "ext": 200},
    "lead": {"text": 1000, "sym": 90, "pipe": 120, "dot": 60, "lead": 200, "dim": 25, "ext": 12},
    "dim": {"text": 1000, "sym": 250, "pipe": 200, "dot": 100, "lead": 60, "dim": 150, "ext": 30},
    "ext": {"text": 700, "sym": 60, "pipe": 45, "dot": 60, "lead": 15, "dim": 40, "ext": 6},
}


class Paper:
    """Everything on the sheet as convex shapes with an owner, for placement and for the final check."""

    def __init__(self, area):
        self.area, self.items = area, []

    def add(self, owner, kind, poly):
        self.items.append((owner, kind, poly, poly.min(axis=0), poly.max(axis=0)))

    def drop(self, owner):
        self.items = [i for i in self.items if i[0] != owner]

    def cost(self, shapes, skip=(), limit=1e18):
        total = 0.0
        for kind, poly in shapes:
            lo, hi = poly.min(axis=0), poly.max(axis=0)
            x0, y0, x1, y1 = self.area
            if lo[0] < x0 or lo[1] < y0 or hi[0] > x1 or hi[1] > y1:
                total += 3000 if kind in ("text", "dim") else 1500
            row = COST[kind]
            for owner, k, q, qlo, qhi in self.items:
                if owner in skip or lo[0] >= qhi[0] or hi[0] <= qlo[0] or lo[1] >= qhi[1] or hi[1] <= qlo[1]:
                    continue
                if meet(poly, q):
                    total += row[k]
                    if total > limit:
                        return total
        return total
