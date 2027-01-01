"""The whole way in one command: check the description, draw, check the drawing, write the lists.

usage: python iso_run.py line.json [-o out] [--source sketch.jpg]
  --source   also writes *_compare.png: the source picture next to the new sheet, for a human eye
exit code 1 if the description has errors or anything on the sheet overlaps
"""
import argparse
import os
import sys

import iso_check
import iso_draw
import iso_lists
import iso_settings
import iso_validate


def compare(source, sheet, out):
    from PIL import Image
    a, b = Image.open(source).convert("RGB"), Image.open(sheet).convert("RGB")
    h = 1200
    a, b = (im.resize((round(im.width * h / im.height), h)) for im in (a, b))
    both = Image.new("RGB", (a.width + b.width + 20, h), (120, 120, 120))
    both.paste(a, (0, 0))
    both.paste(b, (a.width + 20, 0))
    both.save(out)


def main():
    ap = argparse.ArgumentParser(description="iso.json -> checked isometric with lists")
    ap.add_argument("src")
    ap.add_argument("-o", "--out", default="out")
    ap.add_argument("--source", help="picture the description was read from")
    ap.add_argument("--split", nargs="+", metavar="WELD", help="issue a book at named welds in route order")
    ap.add_argument("--reuse-split", metavar="CHECK_JSON", help="repeat prior sheet boundaries after checking welds and coordinates")
    ap.add_argument("--paper", choices=["A3", "A2", "A1", "A0"], help="landscape format")
    ap.add_argument("--auto-sheets", type=int, help="balance the line across N sheets, keeping --split breaks")
    ap.add_argument("--overview", action="store_true", help="one sheet without dimension lines")
    ap.add_argument("--a0", action="store_true", help="also compose an A0 board with up to three details")
    a = ap.parse_args()
    data = iso_draw.load(a.src)
    try:
        paper, used, clash = iso_settings.apply(data, a.src)
    except ValueError as exc:
        ap.error(str(exc))
    for file in used:
        print("settings:", file)
    for key, mine, theirs in clash:
        print(f"note: {key} is {mine!r} in the line itself, the settings say {theirs!r}")
    if not (a.paper or a.reuse_split):
        a.paper = paper
    if "traverses" in data:
        import iso_traverse
        if a.source or a.split or a.reuse_split or a.auto_sheets is not None or a.overview or a.a0:
            ap.error("use book options inside each line of a traverse project")
        out = os.path.join(a.out, os.path.splitext(os.path.basename(a.src))[0])
        try:
            result = iso_traverse.release(data, out, a.paper)
        except ValueError as exc:
            ap.error(str(exc))
        for warning in result["warnings"]:
            print("warning:", warning)
        print(f"{out}.pdf: {len(result['traverses'])} traverses, {len(result['lines'])} lines, "
              f"{result['contacts']} contacts. Report: {out}_check.json")
        if not result["clean"]:
            sys.exit("Check the reported drawing conflicts before use.")
        return
    err, warn = iso_validate.check(data)
    for w in warn:
        print("warning:", w)
    if err:
        print(*("ERROR:   " + e for e in err), sep="\n")
        print("Not drawn. Fix the description (go back to the source, do not bend the numbers until they fit).")
        sys.exit(1)
    os.makedirs(a.out, exist_ok=True)
    out = os.path.join(a.out, os.path.splitext(os.path.basename(a.src))[0])
    import iso_book
    options = data.get("book", {})
    if not isinstance(options, dict):
        ap.error("book must be an object")
    if a.reuse_split:
        if a.split or a.auto_sheets is not None or a.overview:
            ap.error("--reuse-split conflicts with --split, --auto-sheets and --overview")
        try:
            previous = iso_draw.load(a.reuse_split)
            a.split = iso_book.repeat_breaks(data, previous)
            a.paper = a.paper or previous.get("format")
        except (ValueError, OSError) as exc:
            ap.error(str(exc))
    if a.overview:
        if a.split or a.auto_sheets or a.a0:
            ap.error("use --overview separately from book options")
        data = iso_book.overview(data, a.paper)
        out += "_overview"
    elif a.split or "book" in data or a.auto_sheets is not None or a.a0:
        explicit = a.split or a.auto_sheets is not None
        try:
            result = iso_book.release(data, out, (a.split or []) if explicit else options.get("welds", []),
                                      a.paper or options.get("paper"),
                                      a.auto_sheets if explicit else options.get("count"), a.a0 or options.get("a0", False))
        except ValueError as exc:
            ap.error(str(exc))
        for warning in result["warnings"]:
            if warning not in warn:
                print("warning:", warning)
        if result["transitions"]:
            print("Transitions:", ", ".join(link["weld"] for link in result["transitions"]))
        if a.source:
            try:
                for sheet in result["sheets"]:
                    stem = os.path.join(out + "_sheets", sheet["file"])
                    compare(a.source, stem + ".png", stem + "_compare.png")
            except OSError as exc:
                print(f"no comparison: {exc}")
        print(f"{out}.pdf: {len(result['sheets']) + len(result['plain_sheets'])} sheets, {result['welds']} welds, "
              f"{result['cuts']} cuts. Report: {out}_check.json")
        if not result["clean"]:
            sys.exit("Check the reported drawing conflicts before use.")
        return
    if a.paper:
        data["sheet"] = iso_book.PAPER[a.paper]
    try:
        r = iso_draw.draw(data, out)
    except ValueError as exc:                                    # the template
        ap.error(str(exc))
    for w in r["remarks"]:
        print("warning:", w)
    files = [out + e for e in (".dxf", ".pdf", ".png")] + iso_lists.write(data, out, r["weld_list"])
    _, pairs, struck = iso_check.check(out + ".dxf")
    if a.source:
        try:
            compare(a.source, out + ".png", out + "_compare.png")
            files.append(out + "_compare.png")
        except OSError:
            print(f"no comparison: {a.source} is not a picture (save the page as PNG or JPG first)")
    print(*files, sep="\n")
    print(f"{r['legs']} legs, {r['welds']} welds, pipes drawn behind others: {r['crossing']}, overlaps in the DXF: {len(pairs) + len(struck)}")
    for p in pairs + struck:
        print("   overlap:", p)
    if pairs or struck:
        print("Sheet is too tight: use a larger sheet or a book, --auto-sheets 2.")
        sys.exit(1)


if __name__ == "__main__":
    main()
