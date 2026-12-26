"""Writes a small invented pipe line as a STEP assembly (for tests and for trying from_step.py)."""
import math
import sys

import numpy as np


def make(path):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeTorus
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    doc = TDocStd_Document(TCollection_ExtendedString("t"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    r, wall = 57.0, 6.0

    def ax(p, d, x=None):
        return gp_Ax2(gp_Pnt(*map(float, p)), gp_Dir(*map(float, d))) if x is None else gp_Ax2(gp_Pnt(*map(float, p)), gp_Dir(*map(float, d)), gp_Dir(*map(float, x)))

    def add(name, shape):
        TDataStd_Name.Set_s(tool.AddShape(shape, False), TCollection_ExtendedString(name))

    def cyl(p, d, L, rad):
        return BRepPrimAPI_MakeCylinder(ax(p, d), rad, L).Shape()

    def ring(p, d, L, ro=r, ri=r - wall):
        return BRepAlgoAPI_Cut(cyl(p, d, L, ro), cyl(p, d, L, ri)).Shape()

    def elbow(corner, d1, d2, R=152.0):
        """Turn at a corner from direction d1 to d2."""
        c, d1, d2 = np.array(corner, float), np.array(d1, float), np.array(d2, float)
        o, n = c - d1 * R + d2 * R, np.cross(-d2, d1)
        a = ax(o, n, -d2)
        return BRepAlgoAPI_Cut(BRepPrimAPI_MakeTorus(a, R, r, math.pi / 2).Shape(), BRepPrimAPI_MakeTorus(a, R, r - wall, math.pi / 2).Shape()).Shape()

    def flange(p, d):
        s = ring(p, d, 24, 110)
        e = np.cross(d, (0, 0, 1) if abs(d[2]) < .5 else (1, 0, 0))
        f = np.cross(d, e)
        for k in range(8):
            q = np.array(p, float) + 90 * (e * math.cos(k * math.pi / 4) + f * math.sin(k * math.pi / 4))
            s = BRepAlgoAPI_Cut(s, cyl(q, d, 24, 9)).Shape()
        return s
    X, Y, Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)
    # riser 0..1000, along X with a valve, reducer, along Y, tee with a branch down
    add("P-1", ring((0, 0, 0), Z, 848))
    add("ELL-1", elbow((0, 0, 1000), Z, X))
    add("P-2", ring((152, 0, 1000), X, 424))
    add("FL-1", flange((576, 0, 1000), X))
    add("Gasket", ring((600, 0, 1000), X, 2, 80))
    add("Ball valve HV-7", BRepAlgoAPI_Fuse(ring((602, 0, 1000), X, 300, 100), cyl((752, 0, 1000), Z, 250, 15)).Shape())
    add("Gasket", ring((902, 0, 1000), X, 2, 80))
    add("FL-2", flange((904, 0, 1000), X))
    add("P-3", ring((928, 0, 1000), X, 920))
    add("ELL-2", elbow((2000, 0, 1000), X, Y))
    add("P-4", ring((2000, 152, 1000), Y, 743))
    t = BRepAlgoAPI_Fuse(cyl((2000, 895, 1000), Y, 210, r), cyl((2000, 1000, 1000), (0, 0, -1), 105, r)).Shape()
    t = BRepAlgoAPI_Cut(BRepAlgoAPI_Cut(t, cyl((2000, 895, 1000), Y, 210, r - wall)).Shape(), cyl((2000, 1000, 1000), (0, 0, -1), 105, r - wall)).Shape()
    add("Tee 114", t)
    add("P-5", ring((2000, 1000, 295), Z, 600))
    add("P-6", ring((2000, 1105, 1000), Y, 895))
    add("Reducer 114x60", BRepAlgoAPI_Cut(BRepPrimAPI_MakeCone(ax((2000, 2000, 1000), Y), r, 30, 102).Shape(),
                                          BRepPrimAPI_MakeCone(ax((2000, 2000, 1000), Y), r - wall, 25, 102).Shape()).Shape())
    add("P-7", ring((2000, 2102, 1000), Y, 898, 30, 25))
    add("Shoe support", BRepPrimAPI_MakeBox(gp_Pnt(1350, -50, 843), 100, 100, 100).Shape())
    w = STEPCAFControl_Writer()
    w.SetNameMode(True)
    w.Transfer(doc)
    w.Write(path)


if __name__ == "__main__":
    make(sys.argv[1])
