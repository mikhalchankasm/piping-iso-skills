"""iso.json -> PCF, to hand the line on to stress analysis or an isometric package.

Geometry, bores, SKEYs, tags, gaskets, bolts, caps and the material list of the file: a position becomes the
MATERIAL-IDENTIFIER of its parts, which also carry the ITEM-DESCRIPTION for programs that do not read the list.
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
STUB = 0.1        # mm, a cap of unknown length: Plant 3D puts a cap with both ends at one point into the origin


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

    positions = iso_parts.pipe_positions(iso)
    listed = {str(m["pos"]): m for m in data.get("materials", [])}
    used, masters = {}, []                                            # material identifier -> position; parts that own others
    unmeasured = {"gasket": 0, "cap": 0, "bolt set": 0}

    def material(q):
        if q is None:
            return []
        ident = "_".join(str(q).split()) or "0"
        used[ident] = str(q)
        about = " ".join((listed.get(str(q), {}).get("text") or "").split())
        return ["MATERIAL-IDENTIFIER " + ident] + ([f"ITEM-DESCRIPTION {about}"] if about else [])

    def comp(name, pts, skey=None, extra=(), pos=None):
        """pos: one position or a list; the parts after the first belong to this component."""
        first, *rest = pos if isinstance(pos, list) and pos else [pos]
        rest = [q for q in rest if q is not None]
        out.append(name)
        if rest:
            masters.append(name)
            out.append(f"    COMPONENT-IDENTIFIER {len(masters)}")
        out.extend("    " + s for s in pts)
        if skey:
            out.append(f"    SKEY {skey}")
        out.extend("    " + s for s in [*material(first), *extra])
        for q in rest:
            out.extend(["ADDITIONAL-ITEM", f"    MASTER-COMPONENT-IDENTIFIER {len(masters)}", *("    " + s for s in material(q)), "    QUANTITY 1"])

    def tag(it):
        """The first label row, unless it only repeats the material."""
        text = it.get("text") or []
        said = [m.get("text") for m in data.get("materials", []) if str(m["pos"]) == str(it.get("pos"))]
        return [f"TAG {text[0]}"] if text and text[0] not in said else []

    def joint(p, d, away, thick, gasket, bolts):
        """Gasket and bolts of one joint. p: the face; away: from there back over the gasket."""
        if gasket is not None or thick:
            unmeasured["gasket"] += not thick
            comp("GASKET", [end(p + away * thick, d), end(p, d)], pos=gasket)
        if bolts is not None:
            size = next((m.get("bolts") for m in data.get("materials", []) if str(m["pos"]) == str(bolts)), None) or {}
            unmeasured["bolt set"] += not all(size.get(k) for k in ("dia", "len", "count"))
            comp("BOLT", ["CO-ORDS " + P(p)] + [f"{key} {size[k]:g}" for key, k in (("BOLT-DIA", "dia"), ("BOLT-LENGTH", "len"),
                                                                                 ("BOLT-QUANTITY", "count")) if size.get(k)], pos=bolts)

    def end(p, d, t=""):
        return "END-POINT " + P(p, d) + (f" {t}" if t else "")

    def stub(p, d, out_of_line):
        """Ends of a cap of unknown length, the welded one first."""
        unmeasured["cap"] += 1
        return [end(p, d, "BW"), end(p + out_of_line * STUB, d)]

    def way(g, e):
        v = (iso.pts[g["b"]] - iso.pts[g["a"]]) / g["L"]
        return v if e == 0 else -v

    def is_olet(n):
        return bool(data.get("nodes", {}).get(n, {}).get("olet"))

    def olet_branch(n, v):
        hit = next(((g, e) for g, e in v if iso.takeout(n, g)), None)
        if hit or len(v) != 3:
            return hit or v[-1]
        ways = [way(g, e) for g, e in v]
        i, j = min(((i, j) for i in range(3) for j in range(i)), key=lambda t: ways[t[0]].dot(ways[t[1]]))
        return v[({0, 1, 2} - {i, j}).pop()]

    cut, assumed = {}, set()                                          # what elbows and tees take from each leg end
    for n, v in iso.at.items():
        if is_olet(n) and len(v) >= 2:
            bg, be = olet_branch(n, v)
            for g, e in v:
                if g is bg and e == be:
                    size = iso.takeout(n, g) or max(bore(h, f) for h, f in v)
                    if not iso.takeout(n, g):
                        assumed.add(n)
                    cut[g["i"], e] = size if iso.takeout(n, g) else min(size, g["L"] * .49)
                else:
                    cut[g["i"], e] = 0.0
        elif iso.corner(n) or len(v) == 3:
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
    def node_pos(n):
        return data.get("nodes", {}).get(n, {}).get("pos")

    if assumed:
        notes.append("fitting size not given, taken as 1.5 bores for an elbow and one bore for a tee: " + ", ".join(sorted(assumed)))
    for n, v in iso.at.items():
        if is_olet(n) and len(v) >= 2:
            rough = [GUESS + "SIZE"] if n in assumed else []
            bg, be = olet_branch(n, v)
            comp("OLET", ["CENTRE-POINT " + P(iso.model_nodes[n]),
                          "BRANCH1-POINT " + P(iso.model_nodes[n] + way(bg, be) * cut[bg["i"], be], bore(bg, be))],
                 "WTBW", rough, node_pos(n))
        elif iso.corner(n) or len(v) == 3:
            rough = [GUESS + "SIZE"] if n in assumed else []
            pts = [(iso.model_nodes[n] + way(g, e) * cut[g["i"], e], bore(g, e), way(g, e)) for g, e in v]
            if len(v) == 2:
                comp("ELBOW", [end(p, d, "BW") for p, d, _ in pts] + ["CENTRE-POINT " + P(iso.model_nodes[n])], "ELBW", rough, node_pos(n))
            else:
                i, j = min(((i, j) for i in range(3) for j in range(i)), key=lambda t: pts[t[0]][2].dot(pts[t[1]][2]))
                b = ({0, 1, 2} - {i, j}).pop()
                comp("TEE", [end(*pts[k][:2], "BW") for k in (j, i)] + ["CENTRE-POINT " + P(iso.model_nodes[n]), "BRANCH1-POINT " + P(pts[b][0], pts[b][1])], "TEBW", rough, node_pos(n))
    capped = set()
    for g in iso.legs:
        def point(station):
            return iso.model_point(g, station)
        t, stop = cut.get((g["i"], 0), 0.0), g["L"] - cut.get((g["i"], 1), 0.0)
        if t > stop + .5:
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
                    d, middle = iso_parts.bore_at(g, (x + y) / 2, dn0), (x + y) / 2
                    piece = next((p for p in g["g"].get("pieces", []) if p["a"] < middle < p["b"]), None)
                    comp("PIPE", [end(point(x), d), end(point(y), d)], None, mark, iso_parts.pipe_pos(iso, g, piece, positions))
        loose = g["a"] in assumed                                     # the last joint passed is a guess
        for it in g["items"]:
            a, b = it["s"]
            d = iso_parts.bore_at(g, it["at"], dn0)
            text = it.get("text") or []
            mark = guess(it)
            pos, extra = it.get("pos"), tag(it) + mark
            if it["type"] == "support":
                attrs = [f"NAME {text[0]}"] if text else []
                attrs.append("COMPONENT-ATTRIBUTE8 ISO-SUPPORT-ID=" + it["support_id"])
                if it.get("kind"):
                    attrs.append("COMPONENT-ATTRIBUTE10 ISO-SUPPORT-KIND=" + it["kind"])
                if it.get("traverse_id"):
                    attrs.append("COMPONENT-ATTRIBUTE11 ISO-TRAVERSE-ID=" + it["traverse_id"])
                if it.get("od"):
                    attrs.append(f"COMPONENT-ATTRIBUTE12 ISO-OUTSIDE-DIAMETER={it['od']:g}")
                comp("SUPPORT", ["CO-ORDS " + P(point(it["at"]), d)], "01HG", attrs + mark, pos)
                continue
            if it["type"] == "olet":
                comp("OLET", ["CENTRE-POINT " + P(point(it["at"])), "BRANCH1-POINT " + P(point(it["at"]) + direction(it.get("go", "U")) * d, it.get("dn", d))], "WTBW", extra, pos)
                continue
            if it["type"] == "mark" and it.get("joint"):
                joint(point(it["at"]), d, way(g, 1), 0.0, *[*it["joint"], None, None][1:3])
                continue
            if it["type"] == "cap":
                e = int(it["at"] > g["L"] / 2)
                if not iso.at[g[("a", "b")[e]]][1:] and min(abs(s - e * g["L"]) for s in (a, b)) < 2:
                    capped.add(g[("a", "b")[e]])
                if b - a < .5:
                    ports = stub(point(it["at"]), d, -way(g, e))
                else:
                    pipe(t, a, loose or it.get("approx"))
                    t, loose = b, it.get("approx")
                    ports = [end(point(a), d), end(point(b), d)]
                    ports[1 - e] += " BW"
                comp("CAP", ports, "KABW", extra, pos)
                continue
            if b - a < .5:
                if it["type"] not in ("mark", "weld") or it["type"] == "mark" and it.get("pos") is not None:
                    notes.append(f"leg {g['a']}-{g['b']}: {it['type']} at {it['at']:g} mm has no length, left out (field len)")
                continue
            pipe(t, a, loose or it.get("approx"))
            t, loose = b, it.get("approx")
            e = [end(point(a), d), end(point(b), d)]
            if it["type"] == "valve":
                codes = [END[t] for t in iso_parts.valve_ends(it)]
                symbol = "VR" if it.get("drive") == "relief" else VALVE.get(it.get("kind", "gate"), "VV")
                skey = symbol + codes[0] if codes[0] == codes[1] else it.get("skey")
                if not skey or symbol == "VR" and it.get("kind", "gate") != "gate":     # no SKEY says it
                    extra.append("COMPONENT-ATTRIBUTE9 ISO-VALVE-KIND=" + it.get("kind", "gate"))
                if it.get("drive") == "actuator":
                    extra.append("COMPONENT-ATTRIBUTE9 ISO-VALVE-DRIVE=actuator")
                comp("VALVE", [x + " " + code for x, code in zip(e, codes)], skey, extra, pos)
            elif it["type"] == "flange":
                f = ["BW", "FL"] if it.get("face", "b") == "b" else ["FL", "BW"]
                parts = it.get("joint") or (pos if isinstance(pos, list) else [pos])
                if len(parts) > 3:
                    notes.append(f"leg {g['a']}-{g['b']}: position {parts[3]} of the joint at {it['at']:g} mm has no place of its own, left out")
                thick, face = max(0.0, min(it.get("gasket", 0.0), b - a - 1)), int(f[1] == "FL")
                away = way(g, face)
                e[face] = end(point((a, b)[face]) + away * thick, d)
                comp("FLANGE", [x + " " + y for x, y in zip(e, f)], "FLWN" if it.get("neck", True) else "FLSO", mark, parts[0])
                joint(point((a, b)[face]), d, away, thick, *[*parts, None, None][1:3])
            elif it["type"] == "reducer":
                if not it.get("dn"):
                    raise ValueError(f"leg {g['a']}-{g['b']}: specify both reducer bores in dn [large, small]")
                pair = [iso_parts.bore_at(g, x, dn0) for x in (a, b)]
                comp("REDUCER-" + ("ECCENTRIC" if it.get("ecc") else "CONCENTRIC"), [end(point(x), y, "BW") for x, y in zip((a, b), pair)],
                     "REBW" if it.get("ecc") else "RCBW", mark, pos)
            else:
                if it["type"] in ("bellows", "orifice"):
                    extra.append("COMPONENT-ATTRIBUTE9 ISO-ITEM=" + it["type"])
                comp("MISC-COMPONENT", e, None, extra, pos)
        pipe(t, stop, loose or g["b"] in assumed)
    for n, e in iso.ends.items():
        if e.get("type") == "cap" and n not in capped and len(iso.at.get(n, [])) == 1:
            (g, side), = iso.at[n]
            capped.add(n)
            comp("CAP", stub(iso.model_nodes[n], bore(g, side), -way(g, side)), "KABW")
        comp("END-CONNECTION-PIPELINE" if e.get("type", "cont") == "cont" else "END-POSITION-CLOSED" if n in capped else "END-POSITION-OPEN", ["CO-ORDS " + P(iso.model_nodes[n])], None,
             [f"PIPELINE-REFERENCE {e['text'][0].split()[-1]}"] if e.get("type", "cont") == "cont" and e.get("text") else [])
    for kind, words in (("gasket", "gasket thickness not given, both faces written at one point (flange field gasket)"),
                        ("cap", f"cap length not given, written {STUB:g} mm long (cap field len)"),
                        ("bolt set", "bolt size or number not given (material field bolts)")):
        if unmeasured[kind]:
            notes.append(f"{words}: {unmeasured[kind]}")
    if used:
        out.append("MATERIALS")
        order = list(listed)
        for ident, q in sorted(used.items(), key=lambda t: order.index(t[1]) if t[1] in listed else len(order)):
            m = listed.get(q, {})
            out.append("MATERIAL-IDENTIFIER " + ident)
            out.extend(f"    {key} {' '.join(m[k].split())}" for key, k in (("ITEM-CODE", "code"), ("DESCRIPTION", "text")) if (m.get(k) or "").strip())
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
    if GUESS in text:
        print("PCF cannot say 'approximate': these parts are marked with COMPONENT-ATTRIBUTE7 ISO-APPROXIMATE. "
              "Confirm the lengths before anyone cuts pipe or runs an analysis.")


if __name__ == "__main__":
    main()
