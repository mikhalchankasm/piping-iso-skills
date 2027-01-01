"""Weld list, cut list and component list of iso.json as CSV files (open in Excel). usage: python iso_lists.py line.json [-o out]"""
import argparse
import csv
import os
from collections import Counter

import iso_parts
import iso_schema
from iso_line import Line

HEAD = {"en": {"welds": ["Weld", "Leg from", "Leg to", "Distance from leg start, mm"], "cuts": ["Piece", "Cut length, mm", "Leg from", "Leg to", "DN"],
               "parts": ["Pos", "Type", "Description", "Qty"], "elbow": "at the elbow"},
        "ru": {"welds": ["Шов", "Участок от", "Участок до", "Расстояние от начала участка, мм"], "cuts": ["Отрезок", "Длина реза, мм", "Участок от", "Участок до", "DN"],
               "parts": ["Поз.", "Тип", "Описание", "Кол-во"], "elbow": "у отвода"}}


def support_table(iso, sheets=None):
    """One row per model axis. Sheet labels, rounding and dimension visibility have no effect."""
    ru = iso.d.get("lang") == "ru"
    head = (["Марка", "Участок от", "Участок до", "От начала, мм", "X, мм", "Y, мм", "Z, мм",
             "DN", "Тип", "Позиции × кол-во", "Описание", "Основание привязки", "Детали модели",
             "Труба модели", "Приблизительно", "Лист"] if ru else
            ["Tag", "Leg from", "Leg to", "Station, mm", "X, mm", "Y, mm", "Z, mm",
             "DN", "Kind", "Positions × qty", "Description", "Axis basis", "Source members",
             "Source pipe", "Approximate", "Sheet"])

    def mm(value):
        return f"{round(float(value), 6) or 0:.6f}".rstrip("0").rstrip(".")

    rows = []
    for g, it in iso.supports:
        tag, at = it["support_id"], it["at"]
        xyz = iso.model_point(g, at)
        pos = it.get("pos", [])
        counts = Counter(map(str, pos if isinstance(pos, list) else [pos]))
        members = it.get("member_ids", [it["source_id"]] if "source_id" in it else [])
        kind = it.get("kind", "unspecified")
        basis = it.get("basis", "")
        if ru:
            basis = {"tangent contact midpoint": "середина линии касания", "tangent face": "касательная плоскость",
                     "coaxial cylinder": "соосный цилиндр"}.get(basis, basis)
            kind = {"clamp": "хомут", "bearing": "опирание, закрепление уточнить",
                    "unspecified": "не задан"}.get(kind, iso_parts.RU.get(kind, kind))
        sheet = sheets[tag] if sheets is not None else iso.d.get("sheet_number", 1)
        approx = bool(g["g"].get("approx") or it.get("approx"))
        rows.append([tag, g["a"], g["b"], mm(at), *map(mm, xyz), iso_parts.bore_at(g, at, iso.d.get("dn", "")),
                     kind, ", ".join(f"{p} × {n}" for p, n in counts.items()), " / ".join(it.get("text", [])),
                     basis, ", ".join(map(str, members)), it.get("pipe_id", ""),
                     ("да" if ru else "yes") if approx else "", sheet])
    return head, rows


def write(data, out, weld_list=None, *, support_sheets=None):
    """weld_list comes from iso_draw.draw(), so that the numbers are those on the sheet."""
    head, iso = HEAD[data.get("lang", "en")], Line(data)
    if weld_list is None:
        weld_list = iso.weld_list()
    rows = {"welds": [(t, a, b, head["elbow"] if s is None else s) for t, a, b, s in weld_list]}
    heads = dict(head)
    if data.get("field_welds"):
        words, site = iso.words["fields"], set(map(str, data["field_welds"]))
        heads["welds"] = head["welds"] + [words["head"]]
        rows["welds"] = [(*r, words["field" if r[0] in site else "shop"]) for r in rows["welds"]]
    rows["cuts"] = iso_parts.cuts(iso)
    parts = iso_parts.collect(iso)
    if data.get("specification"):
        heads["parts"] = head["parts"] + ["Раздел" if data.get("lang") == "ru" else "Group"]
        rows["parts"] = [(p.pos, p.kind, p.text, p.qty, p.group) for p in parts]
    else:
        rows["parts"] = [(p.pos, p.kind, p.text, p.qty) for p in parts]
    heads["supports"], rows["supports"] = support_table(iso, support_sheets)
    files = []
    for name, r in rows.items():
        if r:
            files.append(f"{out}_{name}.csv")
            with open(files[-1], "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f, delimiter=";").writerows([heads[name], *r])
    return files


def main():
    ap = argparse.ArgumentParser(description="CSV lists from iso.json")
    ap.add_argument("src")
    ap.add_argument("-o", "--out", default="out")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    print(*write(iso_schema.read(a.src), os.path.join(a.out, os.path.splitext(os.path.basename(a.src))[0])), sep="\n")


if __name__ == "__main__":
    main()
