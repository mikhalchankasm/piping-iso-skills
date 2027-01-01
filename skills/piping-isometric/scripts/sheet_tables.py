"""Everything that stands apart from the pipe: frame, axes, notes, bill of materials, cut table, dot grid."""
import iso_parts
from iso_line import V
from iso_paper import C30, H_TXT, LW_BOX, LW_SYM, LW_THIN, box_poly, seg_poly, tw


class Bill:
    """The bill of materials. Every row stays editable and checkable as DXF text."""

    def bill_table(self, parts, x, width, top, bottom, title, words, more=None, where=None):
        """Draw rows downwards from top. more: the sheet that takes what does not fit; without it a long list is refused.
        where: position -> text of an extra column. Returns the lower edge and the rows left over."""
        grid, h, right = "ISO_SPEC", 2.3, x + width
        a, b = x + 13, right - 23
        c = b - 34 if where is not None else b
        columns = [x, a, *([c] if c < b else []), b, right]

        def split(text, wide):
            lines = [""]
            for word in text.split():
                if tw(word, h) > wide:
                    raise SystemExit(f"Specification word too wide, add spaces: {word}")
                joined = (lines[-1] + " " + word).strip()
                if tw(joined, h) > wide:
                    lines.append(word)
                else:
                    lines[-1] = joined
            return lines

        rows, group = [], None                                    # (height, cells or group name, part)
        for part in parts:
            qty = part.qty
            if part.layer != "ISO_PIPE":
                qty += words["set" if part.layer == "ISO_FASTENERS" else "piece"]
            pos = part.pos or "-"
            if tw(pos, h) > a - x - 2 or tw(qty, h) > right - b - 2:
                raise SystemExit(f"Specification position or quantity too wide: {pos} / {qty}")
            desc = split(part.text or part.kind, c - a - 4)
            place = split(where.get(part, ""), b - c - 3) if where is not None else [""]
            if part.group != group:
                group = part.group
                rows.append((8, group, part))
            rows.append((8 + (max(len(desc), len(place)) - 1) * 4, (pos, desc, place, qty), part))
        foot = [words[k] for k, found in (("partial", any(p.qty.endswith("*") for p in parts)), ("unknown", any(p.qty == "?" for p in parts))) if found]
        room = top - bottom - 11 - 8 - 8 * len(foot)
        if sum(r[0] for r in rows) > room + 1e-6:
            if more is None:
                raise SystemExit("Specification too tall for this sheet. Increase the sheet height, split the route, "
                                 "or add \"book\": {} to continue the list on sheet 1A.")
            keep, used = 0, 8
            while used + rows[keep][0] <= room:
                used += rows[keep][0]
                keep += 1
            while keep and isinstance(rows[keep - 1][1], str):    # no group name without a row below it
                keep -= 1
            if not keep:
                raise SystemExit("Not enough room for the specification. Use a larger sheet or a larger ISO_BILL place.")
            drawn = {id(r[2]) for r in rows[:keep] if not isinstance(r[1], str)}
            rest, rows = [p for p in parts if id(p) not in drawn], rows[:keep]
            if more:
                foot.append(words["bill_more"].format(more))
        else:
            rest = []

        y = top

        def row(height, inner=False, weight=LW_THIN):
            nonlocal y
            for col in columns if inner else (x, right):
                self.line((col, y), (col, y - height), grid, LW_SYM if col in (x, right) else LW_THIN)
            y -= height
            self.line((x, y), (right, y), grid, weight)
            return y + height / 2

        def cells(height, pos, desc, place, qty, layer, header=False):
            mid = row(height, True, LW_SYM if header else LW_THIN)
            self.text(((x + a) / 2, mid), pos, h, layer)
            self.text(((b + right) / 2, mid), qty, h, layer)
            for left, lines in ((a, desc), (c, place)):
                for i, line in enumerate(lines):
                    if line:
                        self.text((left + 2, mid + (len(lines) - 1 - 2 * i) * 2), line, h, layer, align="MIDDLE_LEFT")

        self.line((x, y), (right, y), grid, LW_SYM)
        self.text(((x + right) / 2, row(11, weight=LW_SYM)), title, min(3.3, 3.3 * (width - 4) / tw(title, 3.3)), grid)
        pos, desc, qty = words["bill_head"]
        cells(8, pos, [desc], [words["bill_local" if any("/" in v for v in where.values()) else "bill_sheets"]] if where is not None else [""], qty, grid, True)
        for height, content, part in rows:
            if isinstance(content, str):
                self.text((x + 2, row(height, weight=LW_BOX)), content.upper(), 2.5, part.layer, align="MIDDLE_LEFT")
            else:
                cells(height, *content, part.layer)
        for note in foot:
            self.text((x + 2, row(8)), note, 2.1, "ISO_PIPE", align="MIDDLE_LEFT")
        return y, rest


class Tables(Bill):
    def north(self):
        x0, _, _, y1 = self.free
        o = V(x0 + 24, y1 - 22)
        names = {"x": "E", "y": "N", "z": "UP", **self.iso.d.get("axes", {})}
        for a, k in zip(self.iso.ax, "xyz"):
            self.line(o, o + a * 11, "ISO_LABEL")
            self.arrow(o + a * 11, a, "ISO_LABEL", 3, .7)
            t = o + a * 14.5 + V(0, 0 if k != "z" else .5)
            self.text(t, names[k], H_TXT)
            self.paper.add("north", "text", box_poly(t, tw(names[k], H_TXT) + 1, 4))
            self.paper.add("north", "sym", seg_poly(o, o + a * 12, .8))

    def notes(self):
        d, w = self.iso.d, self.iso.words
        out = list(d.get("notes", []))
        if self.iso.rounding and any(g["g"].get("dim", True) for g in self.iso.legs):
            step = self.iso.rounding["step"]
            mode = w[self.iso.rounding.get("mode", "nearest")]
            out.append(w["rounded"].format(mode, step) + (w["red"] if self.iso.highlight else ""))
            for parts, total in dict.fromkeys(self.iso.rounding_differences()):
                out.append(w["rounded_sum"].format(parts, total))
        if d.get("legend", True):
            out.append(w[{"plain": "legend_plain", "number": "legend_number"}.get(self.piece_label, "legend")])
            if (self.spec or d.get("materials")) and self.has_positions():
                out[-1] += " " + w["pos" if self.spec or "rows" in self.bill else "pos_file"]
        if d.get("symbols") == "gost" and d.get("legend", True):
            out.append(w["gost"])
        if d.get("field_welds"):
            out.append(w["field"])
        if self.bill.get("see"):
            out.append(w["bill_see"].format(self.bill["see"]))
        if any(x.get("approx") for g in d["legs"] for x in (g, *g.get("items", []))):
            out.append(w["approx"])
        ask = [w["sum"].format(" + ".join(f"{v:g}" for v in g["read"]), sum(g["read"]), g["read_total"]) for g in d["legs"]
               if g.get("read") and g.get("read_total") and abs(sum(g["read"]) - g["read_total"]) > 2]
        return self.wrap([w["unsure"] + s for s in ask + d.get("unsure", [])] + out, self.free[2] - self.free[0] - 14)

    def table_place(self):
        """The tables take a column on the right, or the place marked in the template. Returns x, width, top, bottom."""
        if self.template and self.template.bill:
            x0, y0, x1, y1 = self.template.bill
            self.zones.append((x0, y0, x1, y1))
            return x0, x1 - x0, y1, y0
        x0, y0, x1, y1 = self.box
        width, right = 112, x1 - 6
        x = right - width
        # between the reserved places that stand in this column, such as a title block below
        stops = sorted([(y1 - 6, y1), *((b, d) for a, b, c, d in self.zones if a < right and c > x)])
        low, gaps = y0 + 5, []
        for bottom, top in stops:
            gaps.append((bottom - low, low, bottom))
            low = max(low, top + 2)
        _, bottom, top = max(gaps)
        self.area = (*self.area[:2], x - 6, self.area[3])
        return x, width, top, bottom

    def specification(self):
        """The parts of this sheet, or the rows given by the book."""
        words, bill = self.iso.words, self.bill
        parts = [iso_parts.Part(*r) for r in bill["rows"]] if bill.get("rows") else iso_parts.collect(self.iso)
        x, width, top, bottom = self.table
        if self.cut_rows and bill.get("more"):                  # the cut table stays on this sheet
            bottom += 23 + 7 * len(self.cut_rows)
        y, self.bill_rest = self.bill_table(parts, x, width, top, bottom, bill.get("title", words["bill"]), words, bill.get("more"))
        self.table = x, width, y - 6, self.table[3]

    def cut_table(self):
        x, width, y, floor = self.table
        right = x + width
        cols = [x, x + width * 2 / 7, x + width * 31 / 56, right]
        bottom = y - 10 - 7 * (1 + len(self.cut_rows))
        if bottom < floor:
            raise SystemExit("Cut table too tall. Increase the sheet height or split the route.")
        layer = "ISO_CUTS"
        for i, col in enumerate(cols):
            self.line((col, y if i in (0, 3) else y - 10), (col, bottom), layer)
        self.line((x, y), (right, y), layer, LW_SYM)
        self.text(((x + right) / 2, y - 5), self.iso.words["cuts"], 3.0, layer)
        y -= 10
        rows = [(f"<{no}>", str(dn) or "-", str(length)) for no, length, _, _, dn in self.cut_rows]
        for values in [self.iso.words["cuts_head"], *rows]:
            self.line((x, y), (right, y), layer)
            for a, b, value in zip(cols, cols[1:], values):
                if tw(value, 2.3) > b - a - 2:
                    raise SystemExit(f"Cut table value too wide: {value}")
                self.text(((a + b) / 2, y - 3.5), value, 2.3, layer)
            y -= 7
        self.line((x, y), (right, y), layer, LW_SYM)

    def dot_grid(self):
        """Two staggered DXF arrays of dots, 5 mm apart along all three isometric axes."""
        layer = self.doc.layers.add("ISO_GRID", lineweight=18)
        layer.rgb = (166, 185, 199)
        dot = self.doc.blocks.new("ISO_GRID_DOT")
        dot.add_circle((0, 0), .09, dxfattribs={"layer": "ISO_GRID"})
        x0, y0, x1, y1 = self.free
        y0 += 7 + 4.4 * len(self.notes())
        step = 5
        for offset in (0, .5):
            x, y = x0 + offset * step * 2 * C30, y0 + offset * step
            rows, cols = int((y1 - y) // step) + 1, int((x1 - x) // (step * 2 * C30)) + 1
            if rows > 0:
                self.msp.add_blockref(dot.name, (x, y), dxfattribs={"layer": "ISO_GRID"}).grid(
                    (rows, cols), (step, step * 2 * C30))

    def frame(self):
        self.border()
        x0, y0, x1, y1 = self.free
        t, known = self.iso.d.get("title"), self.template.fields if self.template else ()
        if t and not ("title" in known and ("sheet" in known or self.iso.d.get("sheets", 1) == 1)):
            w = tw(t, 4)
            c = V(x1 - 3 - w / 2, y1 - 4)
            self.text(c, t, 4)
            self.paper.add("title", "text", box_poly(c, w + 2, 6))
        for c, w in self.write_notes(self.notes(), (x0 + 3, y0 + 3)):
            self.paper.add("title", "text", box_poly(c, w + 1, 3.6))
