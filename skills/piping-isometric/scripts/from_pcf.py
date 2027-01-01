"""PCF (piping component file, exported by most plant design systems) -> iso.json.

usage: python from_pcf.py line.pcf [-o line.json] [--lang en|ru]
"""
import argparse
import json
import os
import math

import iso_parts
import route

KIND = {"VT": "gate", "VG": "globe", "VV": "globe", "VB": "ball", "VC": "check", "VY": "butterfly", "VN": "needle",
        "VP": "plug", "VK": "plug", "V3": "3way", "VR": "gate", "VE": "gate"}
ENDS = {"FL": "flanged", "BW": "bw", "SW": "sw", "SC": "threaded"}
TYPE = {"PIPE": "pipe", "PIPE-FIXED": "pipe", "ELBOW": "elbow", "BEND": "elbow", "ELBOW-REDUCING": "elbow", "TEE": "tee",
        "TEE-SET-ON": "tee", "TEE-STUB": "tee", "CROSS": "tee", "OLET": "olet", "REDUCER-CONCENTRIC": "reducer",
        "REDUCER-ECCENTRIC": "reducer", "FLANGE": "flange", "FLANGE-BLIND": "flange", "FLANGE-REDUCING-CONCENTRIC": "flange",
        "VALVE": "valve", "VALVE-3WAY": "valve", "INSTRUMENT": "box", "CAP": "cap", "SUPPORT": "support", "GASKET": "gasket",
        "COUPLING": "box", "UNION": "box", "FILTER": "box", "MISC-COMPONENT": "box", "ORIFICE": "orifice"}
SKIP = {"BOLT", "ADDITIONAL-ITEM", "WELD", "MATERIALS", "MESSAGE", "MESSAGE-ROUND", "MESSAGE-SQUARE", "ISOGEN-FILES", "PIPELINE-REFERENCE",
        "END-POSITION-OPEN", "END-POSITION-CLOSED", "END-CONNECTION-PIPELINE", "END-CONNECTION-EQUIPMENT", "FLOW-ARROW"}
LENGTH = {"MM": 1.0, "MM-HUNDREDTHS": 0.01, "INCH": 25.4, "INCHES": 25.4}             # UNITS-CO-ORDS -> mm
BOLT = {"MM": 1.0, "INCH": 25.4, "INCHES": 25.4}                                      # UNITS-BOLT-DIA, UNITS-BOLT-LENGTH -> mm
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


def bolt_units(bl):
    """Factors to mm for the diameter and the length of bolts, and warnings. Only files with bolts need them."""
    unit = {k2: v2.upper() for k, v, sub in bl for k2, v2 in [(k, v), *sub] if k2.startswith("UNITS-BOLT-")}
    out, warn = {}, []
    given = {k2 for _, _, sub in bl for k2, _ in sub}
    for field in ("BOLT-DIA", "BOLT-LENGTH"):
        key = "UNITS-" + field
        if field in given and key not in unit:
            warn.append(f"{key} missing, millimetres assumed: check the bolts")
        value = unit.get(key, "MM")
        if value not in BOLT and field in given:
            raise ValueError(f"{key} {value or '(empty)'}: unknown unit, expected one of {', '.join(BOLT)}")
        out[field] = BOLT.get(value, 1.0)
    return out, warn


def not_read(bl):
    """One warning about insulation, tracing and WELD records, or none. Empty fields and OFF say there is nothing to read."""
    found = []
    for word in ("INSULATION", "TRACING"):
        specs, seen = [], False
        for k, v, sub in bl:
            for k2, v2 in [(k, v), *sub]:
                if k2 in (word + "-ON", word + "-SYMBOL") or k2.split("-")[0] == word and v2.upper() not in ("", "OFF", "NO", "NONE", "0"):
                    seen = True
                    if k2 == word + "-SPEC" and v2 and v2 not in specs:
                        specs.append(v2)
        if seen:
            found.append(word.lower() + (f" ({', '.join(specs)})" if specs else ""))
    welds = sum(k == "WELD" for k, _, _ in bl)
    if welds:
        found.append(f"WELD records: {welds} (welds are set at the joints of the parts, check their number)")
    return ["in the file but not read: " + "; ".join(found)] if found else []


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


class Materials:
    """Position numbers. A numeric MATERIAL-IDENTIFIER keeps its number, everything else gets the next free one."""

    def __init__(self, listed):
        self.rows, self.kept = {}, {int(i) for i in listed if self.small(i)}

    @staticmethod
    def small(ident):
        return ident.isascii() and ident.isdigit() and 0 < int(ident) < 1000

    def position(self, key, code, text, ident=None, **more):
        """key: what makes two parts the same material."""
        if key not in self.rows:
            taken = {row["pos"] for row in self.rows.values()}
            n = int(ident) if ident and self.small(ident) else None
            if n is None or n in taken:
                n = next(i for i in range(1, len(taken | self.kept) + 2) if i not in taken | self.kept)
            row = {"pos": n, "text": text, **more}
            if code and code != str(n):
                row = {"pos": n, "code": code, "text": text, **more}
            self.rows[key] = row
        return self.rows[key]["pos"]

    def list(self):
        """Pipes of one code and several sizes are told apart by their DN."""
        codes = [key[1:3] for key in self.rows if key[0] == "pipe"]
        for key, row in self.rows.items():
            if key[0] == "pipe" and key[-1] and codes.count(key[1:3]) > 1 and f"DN{key[-1]:g}" not in row["text"]:
                row["text"] = f"{row['text']} DN{key[-1]:g}".strip()
        return sorted(self.rows.values(), key=lambda row: row["pos"])


def bolt_data(a, factor):
    """{count, dia, len} of one BOLT record, or of the bolt fields of a gasket. What cannot be read is left out."""
    out = {}
    for name, field in (("count", "BOLT-QUANTITY"), ("dia", "BOLT-DIA"), ("len", "BOLT-LENGTH")):
        try:
            v = float((a.get(field) or ["0"])[0]) * factor.get(field, 1)
        except ValueError:
            continue
        if math.isfinite(v) and v > 0:
            out[name] = round(v) if name == "count" else round(v, 3)
    return {k: v for k, v in out.items() if v}


def convert(path, lang="en"):
    bl = blocks(path)
    ks, kb, issues = units(bl)
    kbolt, more = bolt_units(bl)
    issues += more + not_read(bl)
    ru = lang == "ru"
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

    mats, bolts, owner, extras = Materials(listed), [], {}, []

    def material(a):
        """(code, description, identifier) of a component."""
        it, ident = (a.get("ITEM-CODE") or [None])[0], (a.get("MATERIAL-IDENTIFIER") or [None])[0]
        about = desc.get(it) or (a.get("ITEM-DESCRIPTION") or [""])[0]
        if ident in listed:
            it, about = listed[ident][0] or it or ident, listed[ident][1] or about
        elif ident:
            it = it or ident
            if not about:
                unlisted.add(ident)
        return it, about, ident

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
        elif k in ("BOLT", "ADDITIONAL-ITEM"):
            (bolts if k == "BOLT" else extras).append(
                {"c": pt(a["CO-ORDS"][0])[0] if "CO-ORDS" in a else None, "master": (a.get("MASTER-COMPONENT-IDENTIFIER") or [None])[0],
                 "material": material(a), "bolts": bolt_data(a, kbolt), "count": (a.get("QUANTITY") or ["1"])[0]})
        if k not in TYPE:
            if ("END-POINT" in a or "CENTRE-POINT" in a) and k not in SKIP:
                unknown.append(k)
                k = "MISC-COMPONENT" if len(a.get("END-POINT", [])) > 1 else k
            if k not in TYPE:
                continue
        t, skey = TYPE[k], (a.get("SKEY") or [""])[0].upper()
        e = [pt(x) for x in a.get("END-POINT", [])]
        c = pt((a.get("CENTRE-POINT") or a.get("CO-ORDS") or ["0 0 0"])[0])[0]
        for kind in ("bellows", "orifice"):
            if t == "box" and "ISO-ITEM=" + kind in a.get("COMPONENT-ATTRIBUTE9", []):  # written by to_pcf.py
                t = kind
        p = {"type": t, "name": skey or k, "dn": e[0][1] if e else None}
        for attr in a.get("COMPONENT-ATTRIBUTE7", []):
            if attr.startswith("ISO-APPROXIMATE="):                   # written by to_pcf.py
                p["approx"] = attr.split("=", 1)[1].lower()
        tag = (a.get("TAG") or a.get("NAME") or [None])[0]
        it, about, ident = material(a)
        if t == "gasket":
            name = ("Прокладка" if ru else "Gasket") + (f" DN{p['dn']:g}" if p["dn"] else "")
            p["pos"] = mats.position(("gasket", it, about or name), it, about or name, ident)
        elif it or t == "pipe" and about:
            key = ("pipe", it, about, p["dn"]) if t == "pipe" else ("part", it, about)
            p["pos"] = mats.position(key, it, about, ident)
        if a.get("COMPONENT-IDENTIFIER"):
            owner[a["COMPONENT-IDENTIFIER"][0]] = p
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
            for attr in a.get("COMPONENT-ATTRIBUTE11", []):
                if attr.startswith("ISO-TRAVERSE-ID="):
                    p["traverse_id"] = attr.split("=", 1)[1]
            for attr in a.get("COMPONENT-ATTRIBUTE12", []):
                if attr.startswith("ISO-OUTSIDE-DIAMETER="):
                    p["od"] = float(attr.split("=", 1)[1])
        else:
            if len(e) < 2:
                if t != "cap" and len(e) == 1 and "CENTRE-POINT" in a:
                    e.append((c, None))
                elif t in ("cap", "orifice", "box") and (len(e) == 1 or "CO-ORDS" in a or "CENTRE-POINT" in a):
                    pt0 = e[0][0] if e else c
                    e = [(pt0, e[0][1] if e else None), (pt0, None)]
                else:
                    unknown.append(k)
                    continue
            if t in ("valve", "box", "bellows", "cap", "orifice"):
                rows = [tag] if tag and p.get("pos") else list(dict.fromkeys(x for x in (tag, about) if x))
                p["text"] = rows or ([k.title()] if t == "box" else [])
            if t in ("cap", "orifice", "box") and math.dist(e[0][0], e[1][0]) < .5:       # its length is not known
                if t == "box":
                    p["type"] = t = "mark"
                p["c"] = e[0][0]
            else:
                p.update(p=e[0][0], q=e[1][0])
            if t == "pipe" and e[0][1]:
                p["pipe_dn"] = e[0][1]
            if t == "gasket" and any(field in a for field in ("BOLT-DIA", "BOLT-QUANTITY", "BOLT-ITEM-CODE")):
                code = (a.get("BOLT-ITEM-CODE") or [None])[0]
                bolts.append({"c": p["q"], "master": None, "bolts": bolt_data(a, kbolt),
                              "material": (code, desc.get(code) or (a.get("BOLT-ITEM-DESCRIPTION") or [""])[0], None)})
            if t in ("valve", "box", "bellows", "cap", "orifice"):
                p["ends"] = ENDS.get(skey[2:4], "bw" if t == "cap" else "flanged")
            if t == "valve":
                p["kind"] = "3way" if k == "VALVE-3WAY" else KIND.get(skey[:2], "gate")
                for attr in a.get("COMPONENT-ATTRIBUTE9", []):
                    if skey[:2] in ("", "VR", "VE") and attr.startswith("ISO-VALVE-KIND="):
                        p["kind"] = attr.split("=", 1)[1]
                    if attr.startswith("ISO-VALVE-DRIVE="):
                        p["drive"] = attr.split("=", 1)[1]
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
                elif skey[:2] == "VE":
                    p.setdefault("drive", "actuator")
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
    for x in extras:
        p, (it, about, ident) = owner.get(x["master"]), x["material"]
        if p and p["type"] == "support" and (it or about) and x["count"].isdigit():
            p["pos"] = (p["pos"] if isinstance(p.get("pos"), list) else [p.get("pos")]) + [mats.position(("part", it, about), it, about, ident)] * int(x["count"])
        else:
            issues.append(f"additional item left out: {about or it or 'no description'}")
    parts, more = join(parts, bolts, owner, mats, ru)
    issues += more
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
    return {"title": title, "source": "PCF: " + os.path.basename(path), **doc, "materials": mats.list()}, warn


def join(parts, bolts, owner, mats, ru):
    """Gaskets and bolts have no symbol of their own: they go to the flange of their joint, which grows by the gasket.

    A joint without a flange, such as a valve on a nozzle, is kept by a mark. Returns (parts, warnings).
    """
    out, joints, issues = [], [], []
    for p in parts:
        if p["type"] == "gasket":
            joints.append({"at": (p["p"], p["q"]), "part": p, "gasket": p["pos"], "bolts": []})
        else:
            out.append(p)
    lost = 0
    for b in bolts:
        host = owner.get(b["master"])
        j = next((j for j in joints if j["part"] is host), None) if host else None
        if host and j is None and not b["c"]:
            b["c"] = host.get(host.get("face", ""))                   # a flange with a known face
        if j is None and b["c"]:
            j = next((j for j in joints if any(math_close(b["c"], x) for x in j["at"])), None)
            if j is None:
                j = {"at": (b["c"], b["c"]), "part": None, "gasket": None, "bolts": []}
                joints.append(j)
        if j:
            j["bolts"].append(b)
        else:
            lost += 1
    if lost:
        issues.append(f"{lost} BOLT records without a place, left out")
    several = 0
    for j in joints:
        positions = [None, j["gasket"], None]
        if j["bolts"]:
            rows = []
            for b in j["bolts"]:
                it, about, ident = b["material"]
                rows.append((it, about or ("Комплект крепежа" if ru else "Bolt set"), ident, b["bolts"]))
            it, about, ident, data = rows[0]
            if len(rows) > 1:
                several += 1
                it, ident, data = " + ".join(r[0] for r in rows if r[0]), None, {}
                about = " + ".join(iso_parts.material_text({"text": r[1], "bolts": r[3]}, ru) for r in rows)
            positions[2] = mats.position(("bolts", it, about, *sorted(data.items())), it, about, ident, **({"bolts": data} if data else {}))
        def near(p):
            """Ends of a part at this joint: (end, face of the joint it touches)."""
            return [(k, x) for k in ("p", "q") for x in (0, 1) if math_close(p.get(k), j["at"][x])]
        hosts = [(p, *near(p)[0]) for p in out if p["type"] in ("flange", "valve", "box", "bellows", "orifice") and near(p)]
        flange = next((h for h in hosts if h[0]["type"] == "flange" and "joint" not in h[0]), None)
        host = flange or (hosts[0] if hosts else None)
        thick = math.dist(*j["at"])
        if host and thick > .01:
            p, k, x = host
            p[k] = j["at"][1 - x]
            if flange:
                p["gasket"] = round(thick, 3)
        while positions[-1] is None and positions:
            positions.pop()
        if flange:
            p = flange[0]
            p.setdefault("face", flange[1])
            p["joint"] = [p.pop("pos", None), *positions[1:]]
        elif positions:
            out.append({"type": "mark", "c": j["at"][0], "joint": positions, "name": "joint"})
    if several:
        issues.append(f"{several} joints with more than one BOLT record: taken as one set, check the list")
    return out, issues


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
