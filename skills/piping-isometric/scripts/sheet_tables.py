"""Everything that stands apart from the pipe: frame, axes, notes, bill of materials, cut table, dot grid."""
import iso_parts
from iso_line import V
from iso_paper import C30, H_TXT, LW_BOX, LW_SYM, LW_THIN, box_poly, seg_poly, tw


class Tables:
    def north(self):
        x0, _, _, y1 = self.area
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
                out[-1] += " " + w["pos"]
        if any(x.get("approx") for g in d["legs"] for x in (g, *g.get("items", []))):
            out.append(w["approx"])
        ask = [w["sum"].format(" + ".join(f"{v:g}" for v in g["read"]), sum(g["read"]), g["read_total"]) for g in d["legs"]
               if g.get("read") and g.get("read_total") and abs(sum(g["read"]) - g["read_total"]) > 2]
        return self.wrap([w["unsure"] + s for s in ask + d.get("unsure", [])] + out, self.area[2] - 27)

    def specification(self):
        """A reserved right-hand column. Keep every row editable and checkable as DXF text."""
        parts, words = iso_parts.collect(self.iso), self.iso.words
        x, y = self._size[0] - 16 - self.table_width, self.table_top
        right, a, b = x + self.table_width, x + 13, x + self.table_width - 23
        grid = "ISO_SPEC"

        def row(height, columns=False, weight=LW_THIN):
            nonlocal y
            if y - height < 15:
                raise SystemExit("Specification too tall for this sheet. Increase the sheet height or split the route.")
            for col in ([x, a, b, right] if columns else [x, right]):
                self.line((col, y), (col, y - height), grid, LW_SYM if col in (x, right) else LW_THIN)
            y -= height
            self.line((x, y), (right, y), grid, weight)
            return y + height / 2

        def cells(pos, desc, qty, name_layer, header=False):
            h = 2.3
            if tw(pos, h) > a - x - 2 or tw(qty, h) > right - b - 2:
                raise SystemExit(f"Specification position or quantity too wide: {pos} / {qty}")
            lines = [""]
            for word in desc.split():
                if tw(word, h) > b - a - 4:
                    raise SystemExit(f"Specification word too wide, add spaces: {word}")
                joined = (lines[-1] + " " + word).strip()
                if tw(joined, h) > b - a - 4:
                    lines.append(word)
                else:
                    lines[-1] = joined
            mid = row(8 + (len(lines) - 1) * 4, True, LW_SYM if header else LW_THIN)
            self.text(((x + a) / 2, mid), pos, h, name_layer)
            self.text(((b + right) / 2, mid), qty, h, name_layer)
            for i, line in enumerate(lines):
                self.text((a + 2, mid + (len(lines) - 1 - 2 * i) * 2), line, h, name_layer, align="MIDDLE_LEFT")

        self.line((x, y), (right, y), grid, LW_SYM)
        self.text(((x + right) / 2, row(11, weight=LW_SYM)), words["bill"], 3.3, grid)
        cells(*words["bill_head"], grid, header=True)
        group = None
        for part in parts:
            if part.group != group:
                group = part.group
                self.text((x + 2, row(8, weight=LW_BOX)), group.upper(), 2.5, part.layer, align="MIDDLE_LEFT")
            qty = part.qty
            if part.layer != "ISO_PIPE":
                qty += words["set" if part.layer == "ISO_FASTENERS" else "piece"]
            cells(part.pos or "-", part.text or part.kind, qty, part.layer)
        if any(p.qty.endswith("*") for p in parts):
            self.text((x + 2, row(8)), words["partial"], 2.1, "ISO_PIPE", align="MIDDLE_LEFT")
        if any(p.qty == "?" for p in parts):
            self.text((x + 2, row(8)), words["unknown"], 2.1, "ISO_PIPE", align="MIDDLE_LEFT")

        self.table_top = y - 6

    def cut_table(self):
        right, y = self._size[0] - 16, self.table_top
        x = right - self.table_width
        cols = [x, x + 32, x + 62, right]
        bottom = y - 10 - 7 * (1 + len(self.cut_rows))
        if bottom < 15:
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
        x0, _, x1, y1 = self.area
        y0 = 20 + 4.4 * len(self.notes())
        step = 5
        for offset in (0, .5):
            x, y = x0 + offset * step * 2 * C30, y0 + offset * step
            rows, cols = int((y1 - y) // step) + 1, int((x1 - x) // (step * 2 * C30)) + 1
            if rows > 0:
                self.msp.add_blockref(dot.name, (x, y), dxfattribs={"layer": "ISO_GRID"}).grid(
                    (rows, cols), (step, step * 2 * C30))

    def frame(self):
        self.border()
        t = self.iso.d.get("title")
        if t:
            w = tw(t, 4)
            c = V(self.area[2] - 3 - w / 2, self._size[1] - 17)
            self.text(c, t, 4)
            self.paper.add("title", "text", box_poly(c, w + 2, 6))
        for c, w in self.write_notes(self.notes()):
            self.paper.add("title", "text", box_poly(c, w + 1, 3.6))
