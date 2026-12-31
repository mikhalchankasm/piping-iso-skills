"""iso.json -> PCF, to hand the line on to stress analysis or an isometric package.

Geometry, bores, SKEYs, tags. No material codes beyond the descriptions in the file.
usage: python to_pcf.py line.json [-o line.pcf] [--dn 100] [--elbow-r 1.5]
"""
import argparse
import os

import numpy as np

import iso_parts
from iso_draw import Iso, load

VALVE = {"gate": "VT", "globe": "VG", "ball": "VB", "check": "VC", "butterfly": "VY", "needle": "VN", "plug": "VP", "3way": "V3"}
END = {"flanged": "FL", "bw": "BW", "sw": "SW", "threaded": "SC"}


def convert(data, dn=None, elbow_r=1.5):
    iso = Iso(data)
    out = ["ISOGEN-FILES ISOGEN.FLS", "UNITS-BORE MM", "UNITS-CO-ORDS MM", "UNITS-BOLT-LENGTH MM", "UNITS-BOLT-DIA MM", "UNITS-WEIGHT KGS",
           f"PIPELINE-REFERENCE {data.get('title') or 'LINE'}"]
    dn0 = dn or data.get("dn")
    if not dn0 and not all(g["g"].get("dn") or g["bores"] for g in iso.legs):
        raise SystemExit("no pipe size: give --dn, or dn for the line or for every leg")

    def bore(g, e):
        return iso_parts.bore_at(g, e * g["L"], dn0)

    def P(p, d=None):
        return " ".join(f"{v:.4f}" for v in p) + (f" {d:.4f}" if d else "")

    def comp(name, pts, skey=None, extra=()):
        out.append(name)
        out.extend("    " + s for s in pts)
        if skey:
            out.append(f"    SKEY {skey}")
        out.extend("    " + s for s in extra)

    def end(p, d, t=""):
        return "END-POINT " + P(p, d) + (f" {t}" if t else "")

    def way(g, e):
        v = (iso.pts[g["b"]] - iso.pts[g["a"]]) / g["L"]
        return v if e == 0 else -v

    cut = {}                                                          # what elbows and tees take from each leg end
    for n, v in iso.at.items():
        if iso.corner(n) or len(v) == 3:
            for g, e in v:
                d = bore(g, e)
                if iso.corner(n):
                    c = way(*v[0]).dot(way(*v[1]))
                    turn = np.pi - np.arccos(np.clip(c, -1, 1))
                    size = iso.takeout(n, g) or elbow_r * d * np.tan(turn / 2)
                else:
                    size = iso.takeout(n, g) or d
                # A fitting may occupy the entire leg, e.g. an open elbow face.
                cut[g["i"], e] = size if iso.takeout(n, g) else min(size, g["L"] * .49)
    for n, v in iso.at.items():
        if iso.corner(n) or len(v) == 3:
            pts = [(iso.model_nodes[n] + way(g, e) * cut[g["i"], e], bore(g, e), way(g, e)) for g, e in v]
            if len(v) == 2:
                comp("ELBOW", [end(p, d, "BW") for p, d, _ in pts] + ["CENTRE-POINT " + P(iso.model_nodes[n])], "ELBW")
            else:
                i, j = min(((i, j) for i in range(3) for j in range(i)), key=lambda t: pts[t[0]][2].dot(pts[t[1]][2]))
                b = ({0, 1, 2} - {i, j}).pop()
                comp("TEE", [end(*pts[k][:2], "BW") for k in (j, i)] + ["CENTRE-POINT " + P(iso.model_nodes[n]), "BRANCH1-POINT " + P(pts[b][0], pts[b][1])], "TEBW")
    for g in iso.legs:
        def point(station):
            return iso.model_point(g, station)
        t, stop = cut.get((g["i"], 0), 0.0), g["L"] - cut.get((g["i"], 1), 0.0)
        if t > stop + 1e-4:
            raise ValueError(f"fittings exceed leg {g['a']}-{g['b']}")

        def pipe(a, b):
            s = [a] + sorted(w for w in g["g"].get("welds", []) if a + 1 < w < b - 1) + [b]
            for x, y in zip(s, s[1:]):
                if y - x > .5:
                    d = iso_parts.bore_at(g, (x + y) / 2, dn0)
                    comp("PIPE", [end(point(x), d), end(point(y), d)])
        for it in g["items"]:
            a, b = it["s"]
            d = iso_parts.bore_at(g, it["at"], dn0)
            text = it.get("text") or []
            extra = [f"TAG {text[0]}"] if text else []
            if it["type"] == "support":
                attrs = [f"NAME {text[0]}"] if text else []
                attrs.append("COMPONENT-ATTRIBUTE8 ISO-SUPPORT-ID=" + it["support_id"])
                if it.get("kind"):
                    attrs.append("COMPONENT-ATTRIBUTE10 ISO-SUPPORT-KIND=" + it["kind"])
                comp("SUPPORT", ["CO-ORDS " + P(point(it["at"]), d)], "01HG", attrs)
                continue
            if it["type"] == "olet":
                from iso_draw import direction
                comp("OLET", ["CENTRE-POINT " + P(point(it["at"])), "BRANCH1-POINT " + P(point(it["at"]) + direction(it.get("go", "U")) * d, it.get("dn", d))], "WTBW", extra)
                continue
            if b - a < .5:
                continue
            pipe(t, a)
            t = b
            e = [end(point(a), d), end(point(b), d)]
            if it["type"] == "valve":
                codes = [END[t] for t in iso_parts.valve_ends(it)]
                symbol = "VR" if it.get("drive") == "relief" else VALVE.get(it.get("kind", "gate"), "VV")
                skey = symbol + codes[0] if codes[0] == codes[1] else it.get("skey")
                if not skey:
                    extra.append("COMPONENT-ATTRIBUTE9 ISO-VALVE-KIND=" + it.get("kind", "gate"))
                comp("VALVE", [x + " " + code for x, code in zip(e, codes)], skey, extra)
            elif it["type"] == "flange":
                f = ["BW", "FL"] if it.get("face", "b") == "b" else ["FL", "BW"]
                comp("FLANGE", [x + " " + y for x, y in zip(e, f)], "FLWN" if it.get("neck", True) else "FLSO")
            elif it["type"] == "reducer":
                if not it.get("dn"):
                    raise ValueError(f"leg {g['a']}-{g['b']}: specify both reducer bores in dn [large, small]")
                pair = [iso_parts.bore_at(g, x, dn0) for x in (a, b)]
                comp("REDUCER-" + ("ECCENTRIC" if it.get("ecc") else "CONCENTRIC"), [end(point(x), y, "BW") for x, y in zip((a, b), pair)],
                     "REBW" if it.get("ecc") else "RCBW")
            else:
                comp("MISC-COMPONENT", e, None, extra)
        pipe(t, stop)
    for n, e in iso.ends.items():
        comp("END-CONNECTION-PIPELINE" if e.get("type", "cont") == "cont" else "END-POSITION-OPEN", ["CO-ORDS " + P(iso.model_nodes[n])], None,
             [f"PIPELINE-REFERENCE {e['text'][0].split()[-1]}"] if e.get("type", "cont") == "cont" and e.get("text") else [])
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description="iso.json -> PCF")
    ap.add_argument("src")
    ap.add_argument("-o", "--out")
    ap.add_argument("--dn", type=float, help="nominal bore, mm, where the file does not give one")
    ap.add_argument("--elbow-r", type=float, default=1.5, help="elbow radius in bores (1.5)")
    a = ap.parse_args()
    out = a.out or os.path.splitext(a.src)[0] + ".pcf"
    try:
        text = convert(load(a.src), a.dn, a.elbow_r)
    except ValueError as exc:
        ap.error(str(exc))
    with open(out, "w", encoding="utf-8") as stream:
        stream.write(text)
    print(out)


if __name__ == "__main__":
    main()
