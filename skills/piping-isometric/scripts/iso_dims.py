"""Which dimensions a sheet shows and what they say. Millimetres only, no paper."""
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

import numpy as np
from iso_line import Line, unit


def round_length(length, rounding, start=0):
    """Round once from model mm. Discard floating point noise at exact multiples and ties."""
    value = Decimal(str(round(float(length), 9)))
    step = rounding["step"]
    rule = ROUND_CEILING if rounding.get("mode") == "up" else ROUND_HALF_UP
    if rounding.get("mode") == "balanced":
        # Differences of rounded cumulative stations telescope to the rounded total.
        origin = Decimal(str(round(float(start), 9)))
        finish = Decimal(str(round(float(start + length), 9)))
        shown = ((finish / step).to_integral_value(rounding=rule)
                 - (origin / step).to_integral_value(rounding=rule)) * step
    else:
        shown = (value / step).to_integral_value(rounding=rule) * step
    # Never label a positive interval as zero.
    return (shown, shown != value) if shown else (value, False)


def dimension_label(length, rounding, precise=False, approx=False, start=0):
    """Text and change flag stay together through placement and DXF export."""
    if rounding:
        shown, changed = round_length(length, rounding, start)
        text = format(shown.normalize(), "f")
    else:
        changed = False
        text = f"{length:.2f}".rstrip("0").rstrip(".") if precise else f"{length:.0f}"
    return ("~" if approx else "") + text, changed


class Dimensions(Line):
    def __init__(self, data):
        self.dimensions = data.get("dimensions", {})
        self.rounding = self.dimensions.get("rounding")
        self.detail = self.dimensions.get("detail", "standard")
        self.support_mode = self.dimensions.get("supports", "chain")
        super().__init__(data)
        for g in self.legs:
            self.choose_stops(g)

    def dimension_node(self, n):
        if self.detail == "overall" or self.d.get("nodes", {}).get(n, {}).get("olet") or (not self.corner(n) and len(self.at[n]) <= 2):
            return False
        key = "elbows" if self.corner(n) else "tees"
        enabled = self.dimensions.get(key, self.detail == "all")
        return self.d.get("nodes", {}).get(n, {}).get("dim", enabled)

    def choose_stops(self, g):
        """Where the dimension chain of a leg stops, and which supports are dimensioned."""
        L = g["L"]
        stops = {0.0, L}
        g["faces"] = {}
        g["detailed"] = self.detail in ("all", "composite")
        if self.detail != "overall" and g["g"].get("dim") is not False:
            for end in ("a", "b"):
                n = g[end]
                if self.dimension_node(n):
                    size = self.takeout(n, g)
                    if size and 0 < size < L:
                        face = size if end == "a" else L - size
                        g["faces"][end] = face
                        stops.add(face)
            assemblies = []
            for it in g["items"]:
                t = it["type"]
                if t in ("mark", "weld", "support"):
                    continue
                if t == "valve" and self.dimensions.get("valves") == "center" and "dim" not in it:
                    stops.add(it["at"])
                    continue
                if t == "flange" and self.dimensions.get("flanges") == "face" and "dim" not in it:
                    if not it.get("len"):
                        raise ValueError("flange face dimensions require a known flange length")
                    stops.add(it["s"][int(it.get("face", "b") == "b")])
                    continue
                if (self.detail == "composite" and t not in ("olet", "orifice") and it.get("len")
                        and not it.get("overlay") and it.get("dim", True)):
                    left, right = it["s"]
                    if assemblies and abs(left - assemblies[-1][1]) < 1e-6:
                        assemblies[-1][1] = right
                    else:
                        assemblies.append([left, right])
                    if it.get("dim") is True:
                        stops.update(it["s"])
                    continue
                show = self.detail == "all" or t in ("valve", "reducer", "olet", "orifice", "bellows", "box")
                if it.get("dim", show):
                    point = t in ("olet", "orifice") and not (self.detail == "all" and it.get("len"))
                    stops |= {it["at"]} if point else set(it["s"])
            for left, right in assemblies:
                stops.update((left, right))
        out = []
        for t in sorted(stops):
            if not out or t - out[-1] > (1e-6 if self.detail in ("all", "composite") or g["faces"] else 3):
                out.append(t)
            elif t == L:
                out[-1] = L
        g["stops"] = out
        g["rounding"] = self.rounding
        g["supports"] = [it for it in g["items"] if it["type"] == "support" and it.get("dim", True)
                         and self.support_mode != "none" and self.detail != "overall" and g["g"].get("dim", True)]

    def support_runs(self):
        """Follow a straight 3D axis across tees. The first listed leg sets the positive sense."""
        if not any(g["supports"] for g in self.legs):
            return
        # Use model vectors here. The paper projection hides small changes of slope.
        axes = [unit(self.pts[g["b"]] - self.pts[g["a"]]) for g in self.legs]

        def continuation(g, end):
            if "support_span" in g:
                return None
            n = g["b" if end else "a"]
            v = axes[g["i"]] * (1 if end else -1)
            hits = [(h, e) for h, e in self.at[n] if h is not g and "support_span" not in h and h["g"].get("dim", True)
                    and v.dot(axes[h["i"]]) * (-1 if e else 1) > 1 - 1e-9]
            return hits[0] if len(hits) == 1 else None

        seen = set()
        for first in self.legs:
            if first["i"] in seen or not first["g"].get("dim", True):
                continue
            seen.add(first["i"])
            run = [(first, 0)]
            for side in (0, 1):
                g, end = first, side
                while (hit := continuation(g, end)) is not None:
                    h, e = hit
                    if h["i"] in seen:
                        break
                    seen.add(h["i"])
                    if side:
                        run.append((h, e))
                    else:
                        run.insert(0, (h, 1 - e))
                    g, end = h, 1 - e
            if any(g["supports"] for g, _ in run):
                yield run

    def support_closure(self, run):
        """Keep the last interval when the source dimensions follow all support axes."""
        if self.support_mode != "chain" or len(run) != 1:
            return None
        g = run[0][0]
        if "support_span" in g:
            lo, hi = g["support_span"]
            return [lo] + [it["at"] for it in g["supports"]] + [hi]
        read = g["g"].get("read", [])
        stops = [0.0] + [it["at"] for it in g["supports"]] + [g["L"]]
        if (len(read) == len(stops) - 1 and all(b - a >= 1e-6 for a, b in zip(stops, stops[1:]))
                and np.allclose(np.cumsum(read), stops[1:], rtol=0, atol=1e-6)):
            return stops
        return None

    def rounding_differences(self):
        """Compare displayed totals with complete chains, never sum baseline offsets."""
        if not self.rounding:
            return
        chains = [g["stops"] for g in self.legs if len(g["stops"]) > 2]
        chains.extend(self.support_closure(run) for run in self.support_runs())
        for stops in chains:
            if stops:
                total = round_length(stops[-1] - stops[0], self.rounding)[0]
                parts = sum(round_length(b - a, self.rounding, a - stops[0])[0] for a, b in zip(stops, stops[1:]))
                if parts != total:
                    yield parts, total

    @staticmethod
    def dim_label(g, a, b):
        near = any(abs(t - s) < 1 for it in g["items"] if it.get("approx") for t in (*it["s"], it["at"]) for s in (a, b) if 0 < s < g["L"])
        return dimension_label(b - a, g.get("rounding"), g.get("detailed") or g.get("faces"), g["g"].get("approx") or near, start=a)

    @staticmethod
    def dim_text(g, a, b):
        return Dimensions.dim_label(g, a, b)[0]
