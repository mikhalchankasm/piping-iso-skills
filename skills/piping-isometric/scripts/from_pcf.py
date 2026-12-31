"""PCF (piping component file, exported by most plant design systems) -> iso.json.

usage: python from_pcf.py line.pcf [-o line.json] [--lang en|ru]
"""
import argparse
import json
import os
import math

import route

KIND = {"VT": "gate", "VG": "globe", "VB": "ball", "VC": "check", "VY": "butterfly", "VN": "needle", "VP": "plug", "VK": "plug",
        "V3": "3way", "VR": "gate"}
ENDS = {"FL": "flanged", "BW": "bw", "SW": "sw", "SC": "threaded"}
TYPE = {"PIPE": "pipe", "PIPE-FIXED": "pipe", "ELBOW": "elbow", "BEND": "elbow", "ELBOW-REDUCING": "elbow", "TEE": "tee",
        "TEE-SET-ON": "tee", "TEE-STUB": "tee", "CROSS": "tee", "OLET": "olet", "REDUCER-CONCENTRIC": "reducer",
        "REDUCER-ECCENTRIC": "reducer", "FLANGE": "flange", "FLANGE-BLIND": "flange", "FLANGE-REDUCING-CONCENTRIC": "flange",
        "VALVE": "valve", "VALVE-3WAY": "valve", "INSTRUMENT": "box", "CAP": "cap", "SUPPORT": "support", "GASKET": "gasket",
        "COUPLING": "box", "UNION": "box", "FILTER": "box", "MISC-COMPONENT": "box", "ORIFICE": "orifice"}
SKIP = {"BOLT", "WELD", "MATERIALS", "MESSAGE", "MESSAGE-ROUND", "MESSAGE-SQUARE", "ISOGEN-FILES", "PIPELINE-REFERENCE",
        "END-POSITION-OPEN", "END-POSITION-CLOSED", "END-CONNECTION-PIPELINE", "END-CONNECTION-EQUIPMENT", "FLOW-ARROW"}
LENGTH = {"MM": 1.0, "MM-HUNDREDTHS": 0.01, "INCH": 25.4, "INCHES": 25.4}             # UNITS-CO-ORDS -> mm
BORE = {"MM": None, "INCH": 1.0, "INCHES": 1.0, "INCH-SIXTEENTH": 1 / 16}             # UNITS-BORE -> inches, None: already DN
DN = {0.125: 6, 0.25: 8, 0.375: 10, 0.5: 15, 0.75: 20, 1: 25, 1.25: 32, 1.5: 40, 2: 50, 2.5: 65, 3: 80, 3.5: 90}


def blocks(path):
    """[(keyword, value, [(sub keyword, value), ...]), ...]"""
    raw = open(path, "rb").read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1251", "replace")
    out = []
    for ln in text.splitlines():
        if not ln.strip():
            continue
        k, v = (ln.split(None, 1) + [""])[:2]
        if ln[0].isspace() and out:
            out[-1][2].append((k.upper(), v.strip()))
        else:
            out.append((k.upper(), v.strip(), []))
    return out


def units(bl):
    """(coordinate factor to mm, bore factor to inches or None, warnings). An unknown unit would give a wrong scale: refuse."""
    unit, warn = {}, []
    for k, v, sub in bl:
        for k2, v2 in [(k, v), *sub]:
            if k2.startswith("UNITS-"):
                unit[k2] = v2.upper()
    out = []
    for key, known in (("UNITS-CO-ORDS", LENGTH), ("UNITS-BORE", BORE)):
        if key not in unit:
            warn.append(f"{key} missing, millimetres assumed: check the sizes")
        value = unit.get(key, "MM")
        if value not in known:
            raise ValueError(f"{key} {value or '(empty)'}: unknown unit, expected one of {', '.join(known)}")
        out.append(known[value])
    return *out, warn


def nominal(inches):
    """DN of a nominal size in inches, None when there is no such size."""
    size = round(inches, 4)
    return DN.get(size) or (int(size * 25) if size >= 4 and size.is_integer() else None)


def material_list(bl):
    """{ITEM-CODE: description}, {MATERIAL-IDENTIFIER: (code, description)}. Both spellings exist, indented or not."""
    desc, listed = {}, {}
    code = ident = None
    listing = False
    for k, v, sub in bl:
        if k in TYPE or k in SKIP:                                    # a new record: nothing carries over
            listing, code, ident = k == "MATERIALS", None, None
        for k2, v2 in [(k, v), *sub]:
            if k2 == "MATERIAL-IDENTIFIER" and listing:
                ident, code = v2, None
                listed[ident] = ("", "")
            elif k2 == "ITEM-CODE":
                code = v2
                if ident is not None:
                    listed[ident] = (v2, listed[ident][1])
            elif k2 == "DESCRIPTION":
                if ident is not None:
                    listed[ident] = (listed[ident][0], v2)
                if code:
                    desc[code] = v2
    return desc, listed


def convert(path, lang="en"):
    bl = blocks(path)
    ks, kb, issues = units(bl)
    desc, listed = material_list(bl)
    parts, ends, unknown, title = [], [], [], ""
    odd, unlisted, guessed = set(), set(), 0

    def pt(v):
        f = v.split()
        bore = float(f[3]) if len(f) > 3 and f[3].replace(".", "", 1).isdigit() else None
        if bore and kb:
            inches = bore * kb
            bore = float(nominal(inches) or round(inches * 25.4, 1))
            if not nominal(inches):
                odd.add(f"{inches:g}")
        return [round(float(x) * ks, 6) for x in f[:3]], int(bore) if bore and bore.is_integer() else bore

    pos = {}
    for k, v, sub in bl:
        a = {}
        for k2, v2 in sub:
            a.setdefault(k2, []).append(v2)
        if k == "PIPELINE-REFERENCE":
            title = v
        elif k.startswith("END-") and "CO-ORDS" in a:
            ref = (a.get("PIPELINE-REFERENCE") or a.get("CONNECTION-REFERENCE") or [""])[0]
            what = {"en": "CONTINUES", "ru": "ПРОДОЛЖЕНИЕ"}[lang]
            open_ = k.startswith("END-POSITION")
            ends.append({"c": pt(a["CO-ORDS"][0])[0], "type": "open" if open_ else "cont",
                         "text": [] if open_ else [f"{what} {ref}".strip()]})
        if k not in TYPE:
            if ("END-POINT" in a or "CENTRE-POINT" in a) and k not in SKIP:
                unknown.append(k)
                k = "MISC-COMPONENT" if len(a.get("END-POINT", [])) > 1 else k
            if k not in TYPE:
                continue
        t, skey = TYPE[k], (a.get("SKEY") or [""])[0].upper()
        e = [pt(x) for x in a.get("END-POINT", [])]
        c = pt((a.get("CENTRE-POINT") or a.get("CO-ORDS") or ["0 0 0"])[0])[0]
        p = {"type": t, "name": skey or k, "dn": e[0][1] if e else None}
        for attr in a.get("COMPONENT-ATTRIBUTE7", []):
            if attr.startswith("ISO-APPROXIMATE="):                   # written by to_pcf.py
                p["approx"] = attr.split("=", 1)[1].lower()
        it, tag = (a.get("ITEM-CODE") or [None])[0], (a.get("TAG") or a.get("NAME") or [None])[0]
        about, ident = desc.get(it, ""), (a.get("MATERIAL-IDENTIFIER") or [None])[0]
        if ident in listed:
            it, about = listed[ident][0] or it or ident, listed[ident][1] or about
        elif ident:
            it = it or ident
            if not about:
                unlisted.add(ident)
        if it and t not in ("pipe", "gasket"):
            p["pos"] = pos.setdefault((it, about), len(pos) + 1)
        if t in ("elbow", "tee"):
            if len(e) < 2:
                continue
            p.update(p=e[0][0], q=e[1][0], c=c)
            if t == "tee":
                b = pt(a["BRANCH1-POINT"][0]) if a.get("BRANCH1-POINT") else (e[2] if len(e) > 2 else None)
                if b is None:
                    continue
                p["b"], p["branch_dn"] = b
            reaches = [math.dist(c, p[key]) for key in ("p", "q", "b") if key in p]
            if p.get("approx") == "size":
                guessed += 1
            elif min(reaches) > 0 and max(reaches) - min(reaches) < .001:
                p["size"] = round(reaches[0], 4)
            elif min(reaches) > 0:
                p["asymmetric"] = True
            else:
                issues.append(f"{k} at {c}: zero takeout, check each port before re-export")
        elif t == "olet":
            p.update(c=c, b=pt((a.get("BRANCH1-POINT") or a.get("END-POINT"))[0])[0])
        elif t == "support":
            p.update(c=c, text=[x for x in (tag,) if x])
            for attr in a.get("COMPONENT-ATTRIBUTE8", []):
                if attr.startswith("ISO-SUPPORT-ID="):
                    p["support_id"] = attr.split("=", 1)[1]
            for attr in a.get("COMPONENT-ATTRIBUTE10", []):
                if attr.startswith("ISO-SUPPORT-KIND="):
                    p["kind"] = attr.split("=", 1)[1]
        else:
            if len(e) < 2:
                if t != "cap" and len(e) == 1 and "CENTRE-POINT" in a:
                    e.append((c, None))
                elif t == "cap" and e:
                    continue
                else:
                    unknown.append(k)
                    continue
            p.update(p=e[0][0], q=e[1][0])
            if t == "pipe" and e[0][1]:
                p["pipe_dn"] = e[0][1]
            if t == "gasket":
                p["type"] = "gasket"
            if t in ("valve", "box", "cap", "orifice"):
                p["text"] = [x for x in (tag, about) if x] or ([k.title()] if t == "box" else [])
                p["ends"] = ENDS.get(skey[2:4], "bw" if t == "cap" else "flanged")
            if t == "valve":
                p["kind"] = "3way" if k == "VALVE-3WAY" else KIND.get(skey[:2], "gate")
                for attr in a.get("COMPONENT-ATTRIBUTE9", []):
                    if not skey and attr.startswith("ISO-VALVE-KIND="):
                        p["kind"] = attr.split("=", 1)[1]
                codes = [row.split()[-1].upper() for row in a.get("END-POINT", [])]
                if len(codes) == 2 and codes[0] == codes[1] and codes[0] in ENDS:
                    p["ends"] = ENDS[codes[0]]
                elif len(codes) == 2 and all(code in ENDS for code in codes):
                    p["ends"] = [ENDS[code] for code in codes]
                    if skey:
                        p["skey"] = skey
                elif any(code in ENDS for code in codes):
                    issues.append(f"{k} at {p['p']}: incomplete end types {codes}, check both joints")
                if skey[:2] == "VR":
                    p["drive"] = "relief"
            if t == "reducer":
                p.update(bore_p=e[0][1] or 0, bore_q=e[1][1] or 0, ecc=k.endswith("ECCENTRIC") or None)
                if e[0][1] and e[1][1]:
                    p["text"] = [f"DN{e[0][1]:.0f}x{e[1][1]:.0f}"]
                if not all((p["bore_p"], p["bore_q"])) or p["bore_p"] == p["bore_q"]:
                    issues.append(f"{k} at {p['p']}: missing or identical reducer bores, confirm both sizes")
            if t == "flange":
                p["neck"] = skey[2:4] == "WN"
                faces = [side for side, row in zip(("p", "q"), a.get("END-POINT", []))
                         if row.split()[-1].upper() == "FL"]
                if len(faces) == 1:
                    p["face"] = faces[0]
        parts.append(p)
    parts, gaskets = join_gaskets(parts)
    doc, warn = route.build(parts, 1.0, lang, ends_info=ends)
    if unknown:
        warn.append("drawn as a box or left out: " + ", ".join(sorted(set(unknown))))
    if odd:
        issues.append("no standard DN for bore, inches: " + ", ".join(sorted(odd, key=float)) + ". Written in mm, check it")
    if guessed:
        issues.append(f"{guessed} elbows or tees of assumed size: no cut lengths next to them, give elbow and tee")
    if unlisted:
        issues.append("MATERIAL-IDENTIFIER without a description in MATERIALS: " + ", ".join(sorted(unlisted)))
    if issues:
        doc["import_warnings"] = issues
        warn.extend(issues)
    mats = [{"pos": n, "code": c, "text": text} for (c, text), n in pos.items()]
    return {"title": title, "source": "PCF: " + os.path.basename(path), **doc, "materials": mats}, warn


def join_gaskets(parts):
    """A gasket is 2-5 mm long: it has no symbol of its own, its joint partner grows by its thickness."""
    out, n = [p for p in parts if p["type"] != "gasket"], 0
    for g in parts:
        if g["type"] != "gasket":
            continue
        n += 1
        for p in out:
            for k in ("p", "q"):
                if p["type"] in ("valve", "flange", "box", "orifice") and math_close(p.get(k), g["q"]):
                    p[k] = g["p"]
                    break
            else:
                continue
            break
    return out, n


def math_close(a, b):
    return a is not None and sum((x - y) ** 2 for x, y in zip(a, b)) < 1


def main():
    ap = argparse.ArgumentParser(description="PCF -> iso.json")
    ap.add_argument("src")
    ap.add_argument("-o", "--out")
    ap.add_argument("--lang", default="en", choices=("en", "ru"))
    a = ap.parse_args()
    try:
        doc, warn = convert(a.src, a.lang)
    except ValueError as exc:
        ap.error(str(exc))
    out = a.out or os.path.splitext(a.src)[0] + ".json"
    json.dump(doc, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{out}: {len(doc['legs'])} legs")
    for w in warn:
        print("  WARNING:", w)


if __name__ == "__main__":
    main()
