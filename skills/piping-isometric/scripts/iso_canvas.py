"""An empty sheet and the pen: lines, texts, dimensions, frame, and the files. It knows nothing about pipe."""
import math

import ezdxf
import iso_paper
from ezdxf.enums import TextEntityAlignment
from iso_line import V, unit
from iso_paper import ARROW, H_DIM, H_TXT, LW_BOX, LW_PIPE, LW_SYM, LW_THIN, tw


class Canvas:
    def __init__(self, size, above=False, highlight=False, template=None, values=None):
        """above: dimension values stand over the line. highlight: changed values are red.
        template: the user's sheet, see iso_template.py; values fill its fields."""
        if template and max(abs(a - b) for a, b in zip(size, template.size)) > 1.5:
            raise ValueError(f"the sheet is {size[0]:g} x {size[1]:g} mm, but the template is {template.size[0]:g} x {template.size[1]:g}")
        self.template, self.values, self.remarks = template, values or {}, []
        W, H = size
        self.box = template.area if template else (10, 10, W - 10, H - 10)       # inside the frame
        self.zones = list(template.reserved) if template else []
        self._size, self.above, self.highlight = size, above, highlight
        self.doc = doc = ezdxf.new("R2018", setup=True)
        doc.units = 4
        doc.styles.add("ISO", font=iso_paper.FONT)
        for name, lw in (("ISO_PIPE", LW_PIPE), ("ISO_SYMBOL", LW_SYM), ("ISO_DIM", LW_THIN), ("ISO_LABEL", LW_THIN),
                         ("ISO_WELD", LW_THIN), ("ISO_TEXT", LW_BOX), ("ISO_FRAME", LW_BOX)):
            doc.layers.add(name, lineweight=lw)
        self.msp = doc.modelspace()
        self.extensions = []

    def line(self, a, b, layer, lw=None, lt=None, to=None):
        at = {"layer": layer}
        if lw:
            at["lineweight"] = lw
        if lt:
            at["linetype"], at["ltscale"] = lt, 2.5
        (self.msp if to is None else to).add_line(tuple(a), tuple(b), dxfattribs=at)

    def poly(self, pts, layer, close=True, fill=False, lw=None):
        at = {"layer": layer, **({"lineweight": lw} if lw else {})}
        if fill:
            self.msp.add_solid([tuple(p) for p in (pts if len(pts) == 3 else [pts[0], pts[1], pts[3], pts[2]])], dxfattribs=at)
        self.msp.add_lwpolyline([tuple(p) for p in pts], close=close, dxfattribs=at)

    def dot(self, c, r, layer):
        h = self.msp.add_hatch(color=256, dxfattribs={"layer": layer})
        h.paths.add_edge_path().add_arc(tuple(c), r, 0, 360)
        self.msp.add_circle(tuple(c), r, dxfattribs={"layer": layer})

    def arrow(self, tip, u, layer, L=ARROW, w=0.42, to=None):
        n = V(-u[1], u[0]) * w
        (self.msp if to is None else to).add_solid([tuple(tip), tuple(tip - u * L + n), tuple(tip - u * L - n)], dxfattribs={"layer": layer})

    def text(self, c, s, h, layer="ISO_TEXT", rot=0.0, obl=0.0, align="MIDDLE_CENTER", to=None):
        t = (self.msp if to is None else to).add_text(s, height=h, rotation=rot, dxfattribs={"layer": layer, "style": "ISO", "oblique": obl})
        t.set_placement(tuple(c), align=TextEntityAlignment[align])
        return t

    def draw_dim(self, e, pa, pb, A, B, m, r, obl, half, txt, changed, layer="ISO_DIM"):
        """A real DIMENSION entity whose picture is ours: oblique extension lines and the chosen text offset."""
        ang = math.degrees(math.atan2(r[1], r[0]))
        dim = self.msp.add_linear_dim(base=tuple(A), p1=tuple(pa), p2=tuple(pb), angle=ang, text=txt, dimstyle="EZDXF",
                                      override={"dimtxsty": "ISO", "dimtxt": H_DIM, "dimasz": ARROW, "dimtad": int(self.above)},
                                      dxfattribs={"layer": layer})
        red = changed and self.highlight
        if red:
            dim["dimclrt"] = 1
        dim.render()
        ent = dim.dimension
        ent.dxf.oblique_angle = math.degrees(math.atan2(e[1], e[0]))
        ent.dxf.text_midpoint = (*m, 0)
        b = self.doc.blocks[ent.dxf.geometry]
        b.delete_all_entities()
        u = unit(B - A)
        for p, q in ((pa, A), (pb, B)):
            line = p + e * 5.5, q + e * 1.5
            self.extensions.append(line)
            self.line(*line, layer, to=b)
        if self.above:
            self.line(A, B, layer, to=b)
        else:
            self.line(A, m - u * half, layer, to=b)
            self.line(m + u * half, B, layer, to=b)
        self.arrow(A, -u, layer, to=b)
        self.arrow(B, u, layer, to=b)
        text = self.text(m, txt, H_DIM, "ISO_TEXT" if layer == "ISO_DIM" else layer, ang, obl, to=b)
        if red:
            text.dxf.color = 1

    def border(self):
        if self.template:                                    # it is put under the drawing when the sheet is saved
            return
        x0, y0, x1, y1 = self.box
        self.msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True,
                                dxfattribs={"layer": "ISO_FRAME", "lineweight": 50})

    @staticmethod
    def wrap(notes, width):
        rows = []
        for s in notes:
            row = ""
            for word in s.split():
                if row and tw(row + " " + word, H_TXT) > width:
                    rows.append(row)
                    row = "   "
                row += (" " if row else "") + word
            rows.append(row)
        return rows

    def write_notes(self, rows, corner=(16, 16)):
        """Rows in the lower left corner; returns the centre and width of each."""
        places = []
        for k, s in enumerate(reversed(rows)):
            c = V(corner[0] + tw(s, H_TXT) / 2, corner[1] + 4.4 * k)
            self.text(c, s, H_TXT)
            places.append((c, tw(s, H_TXT)))
        return places

    def save(self, out):
        if self.template:
            self.remarks += self.template.put(self, self.values)
            under = self.msp.entity_space.entities                # below everything else
            under.insert(0, next(under.pop(i) for i, e in enumerate(under)
                                 if e.dxftype() == "INSERT" and e.dxf.name == "ISO_TEMPLATE"))
        self.doc.saveas(out + ".dxf")
        self.render(out)

    def render(self, out):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from ezdxf.addons.drawing import Frontend, RenderContext
        from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration, LineweightPolicy
        from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
        W, H = self._size
        fig = plt.figure(figsize=(W / 25.4, H / 25.4))
        ax = fig.add_axes([0, 0, 1, 1])
        policy = ColorPolicy.COLOR if self.highlight else ColorPolicy.BLACK
        cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=policy,
                            lineweight_policy=LineweightPolicy.ABSOLUTE,
                            lineweight_scaling=72 / 25.4, min_lineweight=0.2)     # the backend wants points, DXF has mm
        # Plot the two arrays as one marker collection so the monochrome drawing retains a pale grid.
        xy = [ref.dxf.insert for array in self.msp.query('INSERT[layer=="ISO_GRID"]') for ref in array.multi_insert()]
        if xy:
            ax.scatter([v.x for v in xy], [v.y for v in xy], s=1.1, linewidths=0, zorder=-1,
                       color=tuple(c / 255 for c in self.doc.layers.get("ISO_GRID").rgb))
        Frontend(RenderContext(self.doc), MatplotlibBackend(ax), config=cfg).draw_layout(
            self.msp, filter_func=lambda entity: entity.dxf.layer != "ISO_GRID")
        fig.set_size_inches(W / 25.4, H / 25.4)                # the backend resizes the figure: back to 1:1
        ax.set_position([0, 0, 1, 1])
        ax.set_aspect("auto")
        ax.set_xlim(0, W)
        ax.set_ylim(0, H)
        ax.set_axis_off()
        fig.savefig(out + ".pdf", metadata={"Creator": None, "Producer": None, "CreationDate": None})
        fig.savefig(out + ".png", dpi=150)
        plt.close(fig)
