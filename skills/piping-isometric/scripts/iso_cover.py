"""Sheets of a book without pipe: the title sheet, and the sheets that take the rest of a long bill of materials."""
import iso_parts
from iso_canvas import Canvas
from iso_paper import LW_BOX, LW_SYM, LW_THIN, tw
from iso_template import Template, choose, free_box, values
from sheet_tables import Bill

H = 2.5                                     # text height in the tables


class Plain(Bill, Canvas):
    def __init__(self, page, words):
        """page: sheet, sheet_label, sheets, title, line_title, info, template, as in a page of the book."""
        spec = choose(page.get("template"))
        super().__init__(tuple(page["sheet"]), template=Template(spec) if spec else None, values=values(page))
        self.page, self.words = page, words
        self.doc.layers.add("ISO_SPEC", lineweight=LW_THIN)
        for group in iso_parts.GROUPS:
            if group != "PIPE":
                self.doc.layers.add("ISO_" + group, lineweight=LW_SYM)
        x0, y0, x1, y1 = free_box(self.box, self.zones) if self.zones else self.box
        self.room = x0 + 6, y0 + 6, x1 - 6, y1 - 6
        self.border()

    def heading(self, title, height=4):
        """Name of the sheet in the upper right corner. Returns the top of the tables."""
        x0, _, x1, y1 = self.room
        height = min(height, height * (x1 - x0) / tw(title, height))
        self.text((x1, y1 - height / 2), title, height, align="MIDDLE_RIGHT")
        return y1 - height - 5

    def table(self, x, width, top, title, head, weights, rows):
        """Ruled rows with wrapped text. Returns the lower edge."""
        layer, floor = "ISO_SPEC", self.room[1]
        cols = [x]
        for w in weights:
            cols.append(cols[-1] + width * w / sum(weights))

        def wrap(text, wide):
            lines = [""]
            for word in str(text).split():
                joined = (lines[-1] + " " + word).strip()
                if lines[-1] and tw(joined, H) > wide:
                    lines.append(word)
                else:
                    lines[-1] = joined
            return lines

        y = top
        self.text((x, y - 4), title, 3.3, layer, align="MIDDLE_LEFT")
        y -= 9
        self.line((x, y), (cols[-1], y), layer, LW_SYM)
        for number, row in enumerate(([head] if head else []) + rows):
            cells = [wrap(v, b - a - 4) for v, a, b in zip(row, cols, cols[1:])]
            low = y - 3.5 - 4 * max(map(len, cells))
            if low < floor:
                raise ValueError(f"{title}: too many rows for this sheet, use a larger one")
            for a, b, lines in zip(cols, cols[1:], cells):
                self.line((a, y), (a, low), layer)
                for i, line in enumerate(lines):
                    if line:
                        text = self.text((a + 2, (y + low) / 2 + (len(lines) - 1 - 2 * i) * 2), line, H, layer, align="MIDDLE_LEFT")
                        text.dxf.width = min(1, (b - a - 3) / tw(line, H))
            self.line((cols[-1], y), (cols[-1], low), layer)
            y = low
            self.line((x, y), (cols[-1], y), layer, LW_BOX if head and not number else LW_THIN)
        return y


def cover(page, words, facts, index, bill):
    """The title sheet. facts: [(name, value)]; index(rest) -> rows of the sheet list; bill: None or (parts, where, sheet that takes the rest)."""
    sheet = Plain(page, words)
    x0, y0, x1, _ = sheet.room
    known = sheet.template.fields if sheet.template else ()
    top = sheet.heading(page["title"], 4)
    left = (x1 - x0) * (.42 if bill else 1)
    rest = []
    if bill:
        parts, where, more = bill
        _, rest = sheet.bill_table(parts, x0 + left + 8, x1 - x0 - left - 8, top, y0, words["bill_line"], words, more, where)
    rows = [(words["info"].get(k, k), v) for k, v in facts if k not in known]
    y = sheet.table(x0, left, top, words["line_data"], None, (2, 3), rows)
    sheet.table(x0, left, y - 8, words["index"], words["index_head"], (1.1, 4, 1.3), index(bool(rest)))
    return sheet, rest


def bill_sheet(page, words, parts, title, more, where=None):
    """One sheet with as many columns of the list as fit. Returns it and the parts still left."""
    sheet = Plain(page, words)
    x0, y0, x1, _ = sheet.room
    top = sheet.heading(page["title"])
    count = max(1, int((x1 - x0 + 8) // 158))
    width = (x1 - x0 - 8 * (count - 1)) / count
    for i in range(count):
        if parts:
            _, parts = sheet.bill_table(parts, x0 + i * (width + 8), width, top, y0, words["bill_next"].format(title), words,
                                        more if i == count - 1 else "", where)
    return sheet, parts
