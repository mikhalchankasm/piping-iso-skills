"""What the labels say and where they find room."""
import math

import iso_parts
import numpy as np
from iso_line import V, unit
from iso_paper import H_SMALL, H_TXT, LW_BOX, LW_THIN, box_poly, seg_poly, tw


class Labels:
    def annotate(self):
        iso = self.iso
        callouts = self.pipe_callouts()
        self.offsets()
        for g in iso.legs:
            # numbered pipe pieces with their cut length, right on the pipe
            for pc in g["g"].get("pieces", []):
                if id(pc) in callouts:
                    self.label(self.P(g, (pc["a"] + pc["b"]) / 2), [callouts[id(pc)]], box=True, layers=["ISO_PIPE"])
                label = f"<{pc['no']}>"
                if self.piece_label != "number" and pc.get("cut"):
                    label += (" L=" if self.piece_label == "length" else " ") + str(pc["cut"])
                self.along(g, pc["a"], pc["b"], label)
            self.slope_mark(g)
            if g["g"].get("text"):
                self.along(g, 0, g["L"], g["g"]["text"], H_TXT)
            for it in g["items"]:
                p = it.get("p", self.P(g, it["at"]))
                if it["type"] == "flange":
                    p = self.P(g, it["s"][1 if it.get("face", "b") == "b" else 0])
                rows, listed = [], [i for i, t in enumerate(it.get("joint") or []) if t is not None]
                if listed:
                    rows.append([(str(t), i == 0) for i, t in enumerate(it["joint"]) if t is not None])
                elif it.get("pos") is not None:
                    positions = it["pos"] if isinstance(it["pos"], list) else [it["pos"]]
                    # One leader per assembly. Repeated components still count in the BOM.
                    if it["type"] == "support":
                        positions = dict.fromkeys(map(str, positions))
                    rows.append([(str(v), True) for v in positions])
                if it["type"] == "support" and iso.d.get("support_tags") and it["support_id"] not in it.get("text", []):
                    rows.append([(it["support_id"], False)])
                rows += [[(s, False)] for s in it.get("text", [])]
                if rows:
                    layers = [iso_parts.layer(iso_parts.item_kind(it, i)) for i in listed or range(len(rows[0]))]
                    self.label(p, rows, pr=8 if len(rows) > 1 else 5, tip=1.2, layers=layers)
                if it.get("tip") is not None and it.get("branch"):
                    self.label(it["tip"], it["branch"], pr=9, tip=2.0)
        for node, e in iso.d.get("nodes", {}).items():
            row = ([(str(e["pos"]), True)] if e.get("pos") is not None else []) + ([(e["text"], False)] if e.get("text") else [])
            if row:
                self.label(self.pos[node], [row], tip=0.6, layers=["ISO_FITTINGS"] if "pos" in e else [])
        for node, e in iso.ends.items():
            if e.get("text"):
                self.label(self.pos[node], e["text"], pr=9, tip=0.8)
        self.weld_list = list(iso.weld_list())
        self.n_welds = len(self.weld_list)
        if iso.d.get("weld_numbers", True):
            for name, g, station in iso.named_welds():
                self.label(self.weld_dots[g["i"], station], [name], h=H_SMALL, pr=1, near=True)

    def pipe_callouts(self):
        """Pipe pieces that carry a boxed position: the first piece of every position."""
        by_dn, out, seen = iso_parts.pipe_positions(self.iso) if self.spec else {}, {}, set()
        for g in self.iso.legs if self.spec else []:
            for pc in g["g"].get("pieces", []):
                q = iso_parts.pipe_pos(self.iso, g, pc, by_dn)
                if q is not None and str(q) not in seen:
                    seen.add(str(q))
                    out[id(pc)] = str(q)
        return out

    def has_positions(self):
        """Whether any boxed position number is printed: parts, elbows and tees, pipes."""
        parts = [it for g in self.iso.legs for it in g["items"]] + list(self.iso.d.get("nodes", {}).values())
        return any(x.get("pos") is not None or x.get("joint") for x in parts) or bool(self.pipe_callouts())

    def label(self, p, lines, box=False, h=H_TXT, pr=5, near=False, tip=1.0, free=None, layers=()):
        """Queue a leader label. lines: list of rows; a row is a string or [(text, boxed), ...]."""
        self.labels.append({"p": np.asarray(p, float), "rows": [r if isinstance(r, list) else [(r, box)] for r in lines],
                            "h": h, "pr": pr, "near": near, "tip": tip, "free": free, "layers": layers if self.spec else ()})

    def size(self, lb):
        h = lb["h"]
        ws = [sum(tw(t, h) + (2.0 if bx else 0) for t, bx in r) + 1.2 * (len(r) - 1) for r in lb["rows"]]
        step = h * 1.65
        any_box = any(bx for r in lb["rows"] for _, bx in r)
        return max(ws), step * (len(ws) - 1) + h + (1.8 if any_box else 0.4), step

    def candidates(self, lb):
        w, hh, _ = self.size(lb)
        dists = (2.2, 3.2, 4.2) if lb["near"] else (8, 11, 15, 20, 26, 33, 42, 54)
        for d in dists:
            for a in range(0, 360, 15):
                v = V(math.cos(math.radians(a)), math.sin(math.radians(a)))
                q = lb["p"] + v * d                        # leader end, on the box edge
                if lb["near"]:
                    c = q + V(v[0] * w / 2, v[1] * hh / 2)
                elif abs(v[0]) < 0.3 and len(lb["rows"]) == 1:
                    c = q + V(0, math.copysign(hh / 2, v[1]))
                else:
                    c = q + V(math.copysign(w / 2 + .6, v[0]), 0)
                yield d, a, q, c, w, hh

    def lab_shapes(self, lb, q, c, w, hh):
        sh = [("text", box_poly(c, w + 0.8, hh + 0.6))]
        if not lb["near"]:
            v = unit(q - lb["p"])
            sh.append(("lead", seg_poly(lb["p"] + v * 2.4, q, 0.2)))
        return sh

    def place_labels(self):
        order = sorted(range(len(self.labels)), key=lambda i: -self.labels[i]["pr"])
        for rnd in range(6):
            moved = False
            for i in order:
                lb, own = self.labels[i], f"lab{i}"
                self.paper.drop(own)
                top = None
                for d, a, q, c, w, hh in self.candidates(lb):
                    base = d * 2.2 + (0 if a % 90 else 1.5)
                    if top is not None and base >= top[0]:
                        continue
                    sh = self.lab_shapes(lb, q, c, w, hh)
                    v = base + self.paper.cost(sh, (), 1e18 if top is None else top[0])
                    if top is None or v < top[0]:
                        top = (v, q, c, w, hh, sh)
                if lb["near"] and top[0] > 100:
                    lb["near"], lb["tip"], moved = False, 0.8, True
                    continue
                if lb.get("at") is None or np.linalg.norm(lb["at"][1] - top[2]) > 0.1:
                    moved = True
                lb["at"] = top[1:5]
                lb["cost"] = top[0]
                for kind, p in top[5]:
                    self.paper.add(own, kind, p)
            if not moved:
                break
        for lb in self.labels:
            self.draw_label(lb)

    def draw_label(self, lb):
        q, c, w, hh = lb["at"]
        h, (_, _, step) = lb["h"], self.size(lb)
        layers = lb["layers"]
        leader = layers[0] if layers else "ISO_LABEL"
        if not lb["near"]:
            v = unit(q - lb["p"])
            start = lb["p"] + v * lb["tip"]
            self.leaders.append((start, q))
            self.line(start, q, leader, LW_THIN)
            self.arrow(start, -v, leader, 2.0, 0.36)
        y = c[1] + step * (len(lb["rows"]) - 1) / 2
        right = q[0] > c[0] + 0.1
        for r in lb["rows"]:
            rw = sum(tw(t, h) + (2.0 if bx else 0) for t, bx in r) + 1.2 * (len(r) - 1)
            x = c[0] + w / 2 - rw if right else c[0] - w / 2
            if lb["near"] or len(lb["rows"]) == 1:
                x = c[0] - rw / 2
            for i, (t, bx) in enumerate(r):
                layer = layers[min(i, len(layers) - 1)] if layers else "ISO_TEXT"
                cw = tw(t, h) + (2.0 if bx else 0)
                self.text(V(x + cw / 2, y), t, h, layer)
                if bx:
                    self.poly(box_poly(V(x + cw / 2, y), cw, h + 1.8), leader, lw=LW_BOX)
                x += cw + 1.2
            y -= step

    def slope_mark(self, g):
        """A right triangle with its sharp end downhill, and the value: the pipe itself is drawn level."""
        fall, style = self.iso.slope(g), self.iso.d.get("slope", "decimal")
        if not fall or style == "none":
            return
        size = abs(fall)
        text = {"decimal": f"i={size:.4f}".rstrip("0") if size < .001 else f"i={size:.3f}",
                "percent": f"{size * 100:.2g}%", "ratio": f"1:{1 / size:.0f}"}[style]
        if self.iso.d.get("lang") == "ru":
            text = text.replace(".", ",")
        down = g["u"] * (1 if fall > 0 else -1)
        spot = self.along(g, 0, g["L"], text, H_TXT, sign=7)
        if spot is None:                                     # the value went to a leader: the sign stands on the pipe
            c = self.labels[-1]["p"]
            n = V(-down[1], down[0]) * (1 if down[0] >= 0 else -1)
            spot, up = c + n * .9, n
        else:
            spot, up = spot
        base, tip = spot - down * 2.5, spot + down * 2.5
        self.poly([base, tip, base + up * 2.0], "ISO_LABEL", lw=LW_BOX)
        self.paper.add("along", "sym", np.array([base, tip, base + up * 2.0]))

    def along(self, g, a, b, txt, h=H_SMALL + .3, pr=3, sign=0):
        """Text along a pipe stretch, in the plane of the pipe; falls back to a leader label if it has no room.
        sign: room kept before the text; returns the middle of its lower edge and the way up."""
        return self.beside(self.P(g, a), self.P(g, b), g["u"], g["axes"], txt, h, pr, f"leg{g['i']}", sign)

    def beside(self, pa, pb, u, axes, txt, h, pr, owner, sign=0):
        r = u if (u[0] > 1e-6 or (abs(u[0]) <= 1e-6 and u[1] > 0)) else -u
        n, w = V(-r[1], r[0]), tw(txt, h) + sign
        top = None
        for k in range(3):
            e0 = self.iso.ax[k]
            if abs(e0.dot(u)) > 0.95 or k in axes:
                continue
            up = e0 if e0.dot(n) > 0 else -e0
            for s in (1, -1):
                for t in np.linspace(0.1, 0.9, 17):
                    m = pa + (pb - pa) * t
                    if min(np.linalg.norm(m - pa), np.linalg.norm(m - pb)) < w / 2 + 1:
                        continue
                    m = m + up * s * (h / 2 + 1.7) / up.dot(n)
                    q = np.array([m + r * sx * (w / 2 + 1.0) + up * sy * (h / 2 + .3) / up.dot(n)
                                  for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
                    v = self.paper.cost([("text", q)]) + abs(t - .5) * 10 + (0 if s > 0 else 2)
                    if top is None or v < top[0]:
                        top = (v, m, up, q)
        if top is None or top[0] >= 200:
            spot = max((pa + (pb - pa) * t for t in np.linspace(.15, .85, 15)),
                       key=lambda q: -self.paper.cost([("text", box_poly(q, 3, 3))], (owner,)) - np.linalg.norm(q - (pa + pb) / 2))
            self.label(spot, [txt], h=h, pr=pr)
            return None
        _, m, up, q = top
        self.paper.add("along", "text", q)
        self.text(m + r * sign / 2, txt, h, "ISO_TEXT", math.degrees(math.atan2(r[1], r[0])), math.degrees(math.atan2(up.dot(r), up.dot(n))))
        return m - r * (w - sign) / 2 - up * (h / 2) / up.dot(n), up
