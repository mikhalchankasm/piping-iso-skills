"""iso.json -> PCF, to hand the line on to stress analysis or an isometric package.

Geometry, bores, SKEYs, tags. No material codes beyond the descriptions in the file.
PCF has no field for a guessed length. Such parts carry COMPONENT-ATTRIBUTE7 ISO-APPROXIMATE=..., which from_pcf.py
reads back: LENGTH, the whole leg is a guess; PLACE, the pipe or part next to a guess; SIZE, an assumed fitting.
usage: python to_pcf.py line.json [-o line.pcf] [--dn 100] [--elbow-r 1.5]
"""
import argparse
import os

import numpy as np

import iso_parts
import iso_schema
from iso_line import Line, direction

VALVE = {"gate": "VT", "globe": "VG", "ball": "VB", "check": "VC", "butterfly": "VY", "needle": "VN", "plug": "VP", "3way": "V3"}
END = {"flanged": "FL", "bw": "BW", "sw": "SW", "threaded": "SC"}
GUESS = "COMPONENT-ATTRIBUTE7 ISO-APPROXIMATE="


def convert(data, dn=None, elbow_r=None, notes=None):
    """PCF text. notes: a list that receives what was not known exactly. elbow_r: None assumes 1.5 bores."""
    iso, notes = Line(data), [] if notes is None else notes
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

    cut, assumed = {}, set()                                          # what elbows and tees take from each leg end
    for n, v in iso.at.items():
        if iso.corner(n) or len(v) == 3:
            for g, e in v:
                d = bore(g, e)
                if iso.corner(n):
                    c = way(*v[0]).dot(way(*v[1]))
                    turn = np.pi - np.arccos(np.clip(c, -1, 1))
                    size = iso.takeout(n, g) or (elbow_r or 1.5) * d * np.tan(turn / 2)
                else:
                    size = iso.takeout(n, g) or d
                if not iso.takeout(n, g) and not (iso.corner(n) and elbow_r):
                    assumed.add(n)
                # A fitting may occupy the entire leg, e.g. an open elbow face.
                cut[g["i"], e] = size if iso.takeout(n, g) else min(size, g["L"] * .49)
    if assumed:
        notes.append("fitting size not given, taken as 1.5 bores for an elbow and one bore for a tee: " + ", ".join(sorted(assumed)))
    for n, v in iso.at.items():
        if iso.corner(n) or len(v) == 3:
            rough = [GUESS + "SIZE"] if n in assumed else []
            pts = [(iso.model_nodes[n] + way(g, e) * cut[g["i"], e], bore(g, e), way(g, e)) for g, e in v]
            if len(v) == 2:
                comp("ELBOW", [end(p, d, "BW") for p, d, _ in pts] + ["CENTRE-POINT " + P(iso.model_nodes[n])], "ELBW", rough)
            else:
                i, j = min(((i, j) for i in range(3) for j in range(i)), key=lambda t: pts[t[0]][2].dot(pts[t[1]][2]))
                b = ({0, 1, 2} - {i, j}).pop()
                comp("TEE", [end(*pts[k][:2], "BW") for k in (j, i)] + ["CENTRE-POINT " + P(iso.model_nodes[n]), "BRANCH1-POINT " + P(pts[b][0], pts[b][1])], "TEBW", rough)
    for g in iso.legs:
        def point(station):
            return iso.model_point(g, station)
        t, stop = cut.get((g["i"], 0), 0.0), g["L"] - cut.get((g["i"], 1), 0.0)
        if t > stop + 1e-4:
            raise ValueError(f"fittings exceed leg {g['a']}-{g['b']}")

        whole = g["g"].get("approx")
        if whole:
            notes.append(f"leg {g['a']}-{g['b']}: approximate length {g['L']:g} mm")

        def guess(it):
            """The mark of a part whose place or length is assumed."""
            if not it.get("approx") and not whole:
                return []
            if it.get("approx"):
                notes.append(f"leg {g['a']}-{g['b']}: approximate {it['type']} at {it['at']:g} mm")
            return [GUESS + ("PLACE" if it.get("approx") else "LENGTH")]

        def pipe(a, b, rough):
            mark = [GUESS + "LENGTH"] if whole else [GUESS + "PLACE"] if rough else []
            s = [a] + sorted(w for w in g["g"].get("welds", []) if a + 1 < w < b - 1) + [b]
            for x, y in zip(s, s[1:]):
                if y - x > .5:
                    d = iso_parts.bore_at(g, (x + y) / 2, dn0)
                    comp("PIPE", [end(point(x), d), end(point(y), d)], None, mark)
        loose = g["a"] in assumed                                     # the last joint passed is a guess
        for it in g["items"]:
            a, b = it["s"]
            d = iso_parts.bore_at(g, it["at"], dn0)
            text = it.get("text") or []
            mark = guess(it)
            extra = ([f"TAG {text[0]}"] if text else []) + mark
            if it["type"] == "support":
                attrs = [f"NAME {text[0]}"] if text else []
                attrs.append("COMPONENT-ATTRIBUTE8 ISO-SUPPORT-ID=" + it["support_id"])
                if it.get("kind"):
                    attrs.append("COMPONENT-ATTRIBUTE10 ISO-SUPPORT-KIND=" + it["kind"])
                comp("SUPPORT", ["CO-ORDS " + P(point(it["at"]), d)], "01HG", attrs + mark)
                continue
            if it["type"] == "olet":
                comp("OLET", ["CENTRE-POINT " + P(point(it["at"])), "BRANCH1-POINT " + P(point(it["at"]) + direction(it.get("go", "U")) * d, it.get("dn", d))], "WTBW", extra)
                continue
            if b - a < .5:
                continue
            pipe(t, a, loose or it.get("approx"))
            t, loose = b, it.get("approx")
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
                comp("FLANGE", [x + " " + y for x, y in zip(e, f)], "FLWN" if it.get("neck", True) else "FLSO", mark)
            elif it["type"] == "reducer":
                if not it.get("dn"):
                    raise ValueError(f"leg {g['a']}-{g['b']}: specify both reducer bores in dn [large, small]")
                pair = [iso_parts.bore_at(g, x, dn0) for x in (a, b)]
                comp("REDUCER-" + ("ECCENTRIC" if it.get("ecc") else "CONCENTRIC"), [end(point(x), y, "BW") for x, y in zip((a, b), pair)],
                     "REBW" if it.get("ecc") else "RCBW", mark)
            else:
                comp("MISC-COMPONENT", e, None, extra)
        pipe(t, stop, loose or g["b"] in assumed)
    for n, e in iso.ends.items():
        comp("END-CONNECTION-PIPELINE" if e.get("type", "cont") == "cont" else "END-POSITION-OPEN", ["CO-ORDS " + P(iso.model_nodes[n])], None,
             [f"PIPELINE-REFERENCE {e['text'][0].split()[-1]}"] if e.get("type", "cont") == "cont" and e.get("text") else [])
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description="iso.json -> PCF")
    ap.add_argument("src")
    ap.add_argument("-o", "--out")
    ap.add_argument("--dn", type=float, help="nominal bore, mm, where the file does not give one")
    ap.add_argument("--elbow-r", type=float, help="elbow radius in bores where the file gives no elbow size; without it 1.5 is assumed and marked")
    a = ap.parse_args()
    out = a.out or os.path.splitext(a.src)[0] + ".pcf"
    notes = []
    try:
        text = convert(iso_schema.read(a.src), a.dn, a.elbow_r, notes)
    except ValueError as exc:
        ap.error(str(exc))
    with open(out, "w", encoding="utf-8") as stream:
        stream.write(text)
    print(out)
    for note in notes:
        print("warning:", note)
    if notes:
        print("PCF cannot say 'approximate': these parts are marked with COMPONENT-ATTRIBUTE7 ISO-APPROXIMATE. "
              "Confirm the lengths before anyone cuts pipe or runs an analysis.")


if __name__ == "__main__":
    main()
