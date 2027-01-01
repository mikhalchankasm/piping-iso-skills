"""Settings of the drawings: one catalogue, one page to choose them, one file per project that every script run reads.

usage: python iso_settings.py [folder]            opens the page; each project is a subfolder of this folder
       python iso_settings.py --show line.json    the settings in force for a line or folder, and where each comes from
       python iso_settings.py --list              the catalogue

A saved file is called iso-settings.json. iso_run.py takes it from the folder of the line and from the folders above:
a field of iso.json beats the project, the project beats the common settings, these beat the defaults.
"""
import argparse
import difflib
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import iso_schema
from iso_schema import beside

NAME = "iso-settings.json"
RU, EN = "ru", "en"


def S(key, kind, ru, en, default=None, choices=(), needs=None):
    """One setting. ru, en: (label, explanation). choices: (value, ru, en). needs: a flag without which it has no effect."""
    return {"key": key, "kind": kind, RU: ru, EN: en, "default": default, "needs": needs,
            "choices": [{"value": v, RU: r, EN: e} for v, r, e in choices]}


WAYS = [("up-right", "вправо вверх", "up right"), ("up-left", "влево вверх", "up left"),
        ("down-right", "вправо вниз", "down right"), ("down-left", "влево вниз", "down left")]
CATALOGUE = [
    {"id": "sheet", RU: "Бланк и лист", EN: "Sheet", "items": [
        S("template.first", "file", ("Бланк первого листа", "Рамка и штамп в DXF, масштаб 1:1. Файл копируется в папку проекта."),
          ("Your sheet, first page", "Frame and title block as DXF, 1:1. The file is copied to the project folder.")),
        S("template.next", "file", ("Бланк следующих листов", "Без него берётся бланк первого листа."),
          ("Your sheet, next pages", "Without it the first one is used.")),
        S("template.cover", "file", ("Бланк титульного листа", "Без него берётся бланк первого листа."),
          ("Your sheet, title page", "Without it the first one is used.")),
        S("paper", "choice", ("Формат", "Если выбран свой бланк, размер берётся из него. Без выбора A3."),
          ("Paper", "Your own sheet, if there is one, decides. A3 if not chosen."), None, [(p, p, p) for p in ("A3", "A2", "A1", "A0")]),
        S("lang", "choice", ("Язык надписей", ""), ("Language of the sheet", ""), "en", [("ru", "русский", "Russian"), ("en", "английский", "English")]),
        S("dot_grid", "flag", ("Изометрическая сетка", "Светлые точки через 5 мм."), ("Isometric grid", "Pale dots every 5 mm."), False),
        S("view.x", "choice", ("Куда идёт ось X", ""), ("Direction of axis X", ""), "up-right", WAYS),
        S("view.y", "choice", ("Куда идёт ось Y", ""), ("Direction of axis Y", ""), "up-left", WAYS)]},
    {"id": "info", RU: "Штамп", EN: "Title block", "items": [
        S("info." + k, "text", (ru, ""), (en, "")) for k, ru, en in (
            ("project", "Проект", "Project"), ("client", "Заказчик", "Client"), ("company", "Организация", "Company"),
            ("stage", "Стадия", "Stage"), ("area", "Участок", "Area"), ("unit", "Установка", "Unit"),
            ("drawn", "Разработал", "Drawn"), ("checked", "Проверил", "Checked"), ("approved", "Утвердил", "Approved"))]},
    {"id": "dims", RU: "Размеры", EN: "Dimensions", "items": [
        S("dimensions.total", "flag", ("Общий размер участка", "Второй ряд с полной длиной от узла до узла, если участок разбит на части."),
          ("Overall dimension", "A second row with the full length of a leg that is divided into parts."), True),
        S("dimensions.detail", "choice", ("Что образмеривать", ""), ("What is dimensioned", ""), "standard",
          [("standard", "арматуру и переходы", "valves and reducers"), ("all", "все детали, фланцы и отводы", "every part, flanges and elbows"),
           ("composite", "сборки одним размером", "assemblies as one"), ("overall", "только полную длину", "full length only")]),
        S("dimensions.text", "choice", ("Число на размерной линии", ""), ("Place of the value", ""), "inline",
          [("inline", "в разрыве", "in a gap"), ("above", "над линией", "above the line")]),
        S("dimensions.supports", "choice", ("Размеры до опор", ""), ("Supports", ""), "chain",
          [("chain", "цепочкой", "chained"), ("baseline", "от одного начала", "from one origin"), ("none", "не показывать", "not shown")]),
        S("dimensions.valves", "choice", ("Размеры до арматуры", ""), ("Valves", ""), "standard",
          [("standard", "до торцов", "to the faces"), ("center", "до центра", "to the centre")]),
        S("dimensions.flanges", "choice", ("Размеры до фланцев", ""), ("Flanges", ""), "standard",
          [("standard", "отдельно не ставить", "none of their own"), ("face", "до уплотнительной поверхности", "to the joint face")]),
        S("dimensions.elbows", "flag", ("Размеры отводов", "Если не выбрано, решает настройка «Что образмеривать»."),
          ("Elbow sizes", "If not chosen, 'What is dimensioned' decides.")),
        S("dimensions.tees", "flag", ("Размеры тройников", "Если не выбрано, решает настройка «Что образмеривать»."),
          ("Tee sizes", "If not chosen, 'What is dimensioned' decides.")),
        S("dimensions.rounding.step", "number", ("Округлять до, мм", "Пусто: не округлять. Длины резов не меняются."),
          ("Round to, mm", "Empty: no rounding. Cut lengths do not change.")),
        S("dimensions.rounding.mode", "choice", ("Как округлять", ""), ("Rounding", ""), "nearest",
          [("nearest", "до ближайшего", "to the nearest"), ("up", "вверх", "up"), ("balanced", "так, чтобы сходилась сумма", "so that the sum is right")],
          needs="dimensions.rounding.step"),
        S("dimensions.rounding.highlight", "flag", ("Округлённые размеры красным", ""), ("Rounded values in red", ""), True,
          needs="dimensions.rounding.step")]},
    {"id": "marks", RU: "Обозначения и подписи", EN: "Symbols and labels", "items": [
        S("symbols", "choice", ("Условные обозначения", ""), ("Symbols", ""), "common",
          [("common", "общепринятые", "in common use"), ("gost", "по ГОСТ 21.205-2016 и 2.784-96", "GOST 21.205-2016 and 2.784-96")]),
        S("piece_label", "choice", ("Подпись отрезка трубы", ""), ("Label of a pipe piece", ""), "length",
          [("length", "<3> L=6805", "<3> L=6805"), ("plain", "<3> 6805", "<3> 6805"), ("number", "<3> и таблица резов на листе", "<3> and a cut table on the sheet")]),
        S("weld_numbers", "flag", ("Номера швов", ""), ("Weld numbers", ""), True),
        S("weld_prefix", "text", ("Буква перед номером шва", "Без выбора: Ш или W, по языку листа."), ("Letter of the weld numbers", "If not given: W.")),
        S("support_tags", "flag", ("Марки опор", ""), ("Support tags", ""), False),
        S("crossing", "choice", ("Пересечение труб", ""), ("Crossing pipes", ""), "rear",
          [("rear", "заднюю прервать", "break the rear one"), ("none", "не прерывать", "no break")]),
        S("skew", "choice", ("Косые участки", ""), ("Skewed pipe", ""), "hatch",
          [("hatch", "заштрихованный треугольник", "hatched triangle"), ("none", "без пометки", "no mark")]),
        S("slope", "choice", ("Уклон", ""), ("Slope", ""), "decimal",
          [("decimal", "i=0.003", "i=0.003"), ("percent", "в процентах", "percent"), ("ratio", "1:n", "1:n"), ("none", "не показывать", "not shown")]),
        S("legend", "flag", ("Пояснение к обозначениям внизу листа", ""), ("Legend at the foot of the sheet", ""), True)]},
    {"id": "lists", RU: "Спецификация и комплект", EN: "Lists and sets", "items": [
        S("specification", "flag", ("Спецификация на листе", ""), ("Bill of materials on the sheet", ""), False),
        S("book.materials", "choice", ("Где спецификация в комплекте", ""), ("Bill of materials in a set", ""), "sheet",
          [("sheet", "своя на каждом листе", "on every sheet"), ("first", "общая на первом", "one on the first")], needs="specification"),
        S("book.numbering", "choice", ("Номера позиций", ""), ("Item numbers", ""), "line",
          [("line", "сквозные по линии", "through the line"), ("sheet", "с единицы на каждом листе", "from 1 on every sheet")], needs="specification"),
        S("book.cover", "flag", ("Титульный лист", "Данные линии, состав листов, общая спецификация."),
          ("Title sheet", "Line data, index, list of the whole line."), False)]}]
ITEMS = {s["key"]: s for group in CATALOGUE for s in group["items"]}
# fields of iso.json that describe one line or are left to the agent, so the page does not offer them
NOT_HERE = {
    "version", "title", "source", "dn", "elbow", "tee", "points", "legs", "nodes", "ends", "start", "materials", "pipe_pos", "notes",
    "unsure", "sheet", "side", "axes", "weld_from", "weld_names", "field_welds", "reference_pipe_mm", "id", "sheet_number",
    "sheet_label", "sheets", "line_title", "line_positions", "bill", "import_warnings", "source_items", "frame", "property_map",
    "book.paper", "book.welds", "book.count", "book.a0"}
WHOLE = "template", "dimensions.rounding"     # a line that has its own takes nothing of these from the settings


def get(d, key):
    for part in key.split("."):
        if not isinstance(d, dict) or part not in d:
            return None
        d = d[part]
    return d


def put(d, key, value):
    *path, last = key.split(".")
    for part in path:
        d = d.setdefault(part, {})
    d[last] = value


def leaves(d, at=""):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from leaves(v, at + k + ".")
        else:
            yield at + k, v


def faults(values):
    """What is wrong with {key: value}. None means: back to the default."""
    out = []
    for key, v in values.items():
        if re.fullmatch(r"info\.[^.]+", key):
            if not (v is None or isinstance(v, str)):
                out.append(f"{key} must be a string")
            continue
        s = ITEMS.get(key)
        if s is None:
            near = difflib.get_close_matches(key, ITEMS, 1)
            out.append(f"{key}: no such setting" + (f", do you mean {near[0]}?" if near else ""))
        elif v is not None and not {
                "flag": isinstance(v, bool), "choice": v in [c["value"] for c in s["choices"]],
                "number": type(v) is int and v > 0}.get(s["kind"], isinstance(v, str)):
            out.append(f"{key}: {v!r} is not allowed" + (", use one of " + ", ".join(c["value"] for c in s["choices"]) if s["choices"] else ""))
    return out


def disagree(values):
    """Settings that exclude each other, looked at together with the defaults."""
    v = {k: s["default"] for k, s in ITEMS.items()} | {k: x for k, x in values.items() if x is not None}
    if v["book.materials"] == "first" and v["book.numbering"] == "sheet":
        raise ValueError("numbers from 1 on every sheet (book.numbering) need a list on every sheet (book.materials)")
    if {v["view.x"], v["view.y"]} in ({"up-right", "down-left"}, {"up-left", "down-right"}) or v["view.x"] == v["view.y"]:
        raise ValueError("axes X and Y (view.x, view.y) would lie on one line")


def read(file):
    """{key: value} of one settings file."""
    file = Path(file)
    try:
        d = json.loads(file.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"{file}: not readable as JSON ({exc})") from exc
    if not isinstance(d, dict) or not isinstance(d.get("settings", {}), dict):
        raise ValueError(f"{file}: must be an object with settings")
    values = dict(leaves(d.get("settings", {})))
    wrong = faults(values)
    if wrong:
        raise ValueError(f"{file}: " + "; ".join(wrong))
    return values


def write(folder, values, name=None):
    values = {k: v for k, v in values.items() if v != ""}
    wrong = faults(values)
    if wrong:
        raise ValueError("; ".join(wrong))
    tree = {}
    for key in [k for k in ITEMS if k in values] + sorted(k for k in values if k not in ITEMS):
        put(tree, key, values[key])
    file = Path(folder) / NAME
    text = json.dumps({"version": iso_schema.VERSION, **({"name": name} if name else {}), "settings": tree}, ensure_ascii=False, indent=2)
    draft = file.with_suffix(".tmp")
    draft.write_text(text + "\n", encoding="utf-8")
    draft.replace(file)
    return file


def files(start):
    """Settings files for a line or folder, the nearest first."""
    start = Path(start).resolve()
    folder = start if start.is_dir() else start.parent
    return [f / NAME for f in (folder, *folder.parents) if (f / NAME).is_file()]


def chosen(start):
    """{key: (value, file)}; the nearest file wins, file names made absolute."""
    out = {}
    for file in files(start):
        for key, v in read(file).items():
            if key.startswith("template.") and v:
                v = beside(v, file.parent)
            out.setdefault(key, (v, file))
    return {k: out[k] for k in [*ITEMS, *sorted(out.keys() - ITEMS)] if out.get(k, (None,))[0] is not None}


def apply(data, start):
    """Put the chosen settings into a line. Returns (paper, files used, [(key, the line's own value, the setting)])."""
    found, clash = chosen(start), []
    if not found:
        return None, [], []
    disagree({k: v for k, (v, _) in found.items()})
    for line in data["lines"] if isinstance(data.get("lines"), list) else [data]:
        if not isinstance(line, dict):
            continue
        own = {w for w in WHOLE if get(line, w) is not None}
        new = {}
        for key, (v, _) in found.items():
            if key == "paper" or key == "lang" and "lang" in data and line is not data:
                continue
            whole = next((w for w in own if key.startswith(w + ".")), None)
            mine = get(line, whole or key)
            if mine is None:
                new[key] = v
            elif not whole and mine != v:
                clash.append((key, mine, v))
            elif whole and not any(c[0] == whole for c in clash):
                clash.append((whole, mine, "..."))
        if "dimensions.rounding.step" not in new:
            new = {k: v for k, v in new.items() if not k.startswith("dimensions.rounding.")}
        if not (new.get("specification") or line.get("specification")):
            new = {k: v for k, v in new.items() if k not in ("book.materials", "book.numbering")}
        if "template.next" in new and "template.first" not in new or "template.cover" in new and not {"template.first", "template.next"} & new.keys():
            new["template.first"] = new.get("template.first") or new.get("template.next") or new["template.cover"]
        for key, v in new.items():
            if not (key.startswith("book.") and v == ITEMS[key]["default"]):      # a book of its own only when it changes something
                put(line, key, v)
    if "lines" in data and "lang" in found and "lang" not in data:
        data["lang"] = found["lang"][0]
    if any(isinstance(x, dict) and x.get("template") for x in [data, *(data.get("lines") or [])]):
        found.pop("paper", None)                             # the user's own sheet has a size already
    own_paper = data.get("sheet") or get(data, "book.paper")
    paper = found.get("paper", (None,))[0]
    if own_paper and paper:
        clash.append(("paper", own_paper, paper))
    return None if own_paper else paper, sorted({f for _, f in found.values()}, key=lambda f: -len(f.parts)), clash


def table(start, lang=EN):
    """Rows for a reader: (key, label, value, where it comes from)."""
    found = chosen(start)
    line = iso_schema.load(start) if Path(start).is_file() and Path(start).name != NAME else {}
    for key in [*ITEMS, *sorted({k for k in found if k not in ITEMS} | {f"info.{k}" for k in line.get("info", {}) if f"info.{k}" not in ITEMS})]:
        s = ITEMS.get(key, {"default": None, lang: (key,)})
        mine = (line.get("sheet") or get(line, "book.paper")) if key == "paper" else get(line, key)
        if key.startswith("template.") and isinstance(line.get("template"), str):
            mine = line["template"] if key == "template.first" else None
        value, where = (mine, "line") if mine is not None else found.get(key, (s["default"], "default"))
        yield key, s[lang][0], value, str(where)


# ---- the page
def stamp(path):
    """What the program understood in a user's sheet."""
    from iso_template import Template, standard
    t = Template({"file": str(path)})
    known = {"title", "sheet", "sheets", "format", "dn", "source"}
    w, h = t.size
    return {"size": f"{standard(w, h) or ''} {w:g}x{h:g}".strip(), "fields": sorted(t.fields - known), "auto": sorted(t.fields & known)}


class Desk:
    """Projects under one folder. '' is the folder itself: the settings common to all of them."""
    def __init__(self, root):
        self.root = Path(root).resolve()

    def folder(self, project):
        if project == "":
            return self.root
        if project in (".", "..") or re.search(r'[\\/:*?"<>|\x00-\x1f]', project) or project != project.strip(" ."):
            raise ValueError("a project name is a plain folder name")
        return self.root / project

    def subfolders(self):
        return sorted(f for f in self.root.iterdir() if f.is_dir() and not f.name.startswith("."))

    def one(self, project):
        folder = self.folder(project)
        values = read(folder / NAME) if (folder / NAME).is_file() else {}
        sheets = {}
        for key in "template.first", "template.next", "template.cover":
            if values.get(key):
                try:
                    sheets[key] = stamp(folder / values[key])
                except ValueError as exc:
                    sheets[key] = {"error": str(exc)}
        return {"id": project, "file": str(folder / NAME), "saved": (folder / NAME).is_file(), "values": values, "sheets": sheets}

    def state(self):
        subs = self.subfolders()
        names = ["", *(f.name for f in subs if (f / NAME).is_file())]
        out = []
        for n in names:
            try:
                out.append(self.one(n))
            except ValueError as exc:
                out.append({"id": n, "file": str(self.folder(n) / NAME), "saved": True, "values": {}, "sheets": {}, "error": str(exc)})
        return {"catalogue": CATALOGUE, "root": str(self.root), "projects": out, "free": [f.name for f in subs if f.name not in names]}

    def create(self, name):
        name = name.strip()
        folder = self.folder(name)
        if not name:
            raise ValueError("a project needs a name")
        if (folder / NAME).exists():
            raise ValueError(f"{name}: there is such a project already")
        folder.mkdir(exist_ok=True)
        write(folder, {}, name)
        return self.one(name)

    def save(self, project, values):
        folder = self.folder(project)
        if not folder.is_dir():
            raise ValueError(f"{folder}: no such folder")
        for key, v in values.items():
            if key.startswith("template.") and v and not (folder / v).is_file():
                raise ValueError(f"{v}: no such file in {folder}")
        common = read(self.root / NAME) if project and (self.root / NAME).is_file() else {}
        disagree(common | values)
        write(folder, values, project)
        return self.one(project)

    def upload(self, project, name, body):
        """Keep the user's sheet in the project. A file of that name with other contents is not overwritten."""
        name = Path(name.replace("\\", "/")).name
        if not name.lower().endswith(".dxf"):
            raise ValueError(f"{name}: a DXF is needed; save a DWG as DXF first")
        place = self.folder(project) / "templates"
        place.mkdir(exist_ok=True)
        file, n = place / name, 2
        while file.exists() and file.read_bytes() != body:
            file, n = place / f"{Path(name).stem}-{n}.dxf", n + 1
        fresh = not file.exists()
        file.write_bytes(body)
        try:
            return {"file": f"templates/{file.name}", **stamp(file)}
        except ValueError:
            if fresh:
                file.unlink()
            raise


def handler(desk, page):
    class Handler(BaseHTTPRequestHandler):
        def answer(self, body, code=200, kind="application/json"):
            body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for k, v in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def ours(self):
            """Only this page may talk to us: no other site, no other name for this address."""
            return self.headers.get("Host", "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost")

        def do_GET(self):
            where = urlsplit(self.path).path
            if not self.ours():
                self.answer({"error": "wrong host"}, 403)
            elif where == "/":
                self.answer(page.read_bytes(), kind="text/html")
            elif where == "/api/state":
                self.answer(desk.state())
            else:
                self.answer({"error": "not found"}, 404)

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if not self.ours() or self.headers.get("X-Iso-Settings") != "1" or size > 64 << 20:
                self.rfile.read(min(size, 64 << 20))         # a closed line would hide the answer
                self.close_connection = True
                return self.answer({"error": "refused"}, 403)
            body, url = self.rfile.read(size), urlsplit(self.path)
            try:
                if url.path == "/api/upload":
                    q = parse_qs(url.query, keep_blank_values=True)
                    return self.answer(desk.upload(q["project"][0], q["name"][0], body))
                d = json.loads(body)
                if url.path == "/api/create":
                    return self.answer(desk.create(d["name"]))
                if url.path == "/api/save":
                    return self.answer(desk.save(d["project"], d["values"]))
                self.answer({"error": "not found"}, 404)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                self.answer({"error": str(exc)}, 400)

        def log_message(self, *args):
            pass
    return Handler


def serve(root, port=0):
    return ThreadingHTTPServer(("127.0.0.1", port), handler(Desk(root), Path(__file__).with_suffix(".html")))


def main():
    ap = argparse.ArgumentParser(description="Settings of the drawings, kept per project")
    ap.add_argument("folder", nargs="?", default=".", help="folder that holds the projects")
    ap.add_argument("--show", metavar="LINE_OR_FOLDER", help="print the settings in force and where they come from")
    ap.add_argument("--list", action="store_true", help="print every setting with its choices")
    ap.add_argument("--lang", choices=[EN, RU], default=EN, help="of --show and --list")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if a.list:
            for group in CATALOGUE:
                print(f"\n{group[a.lang]}")
                for s in group["items"]:
                    kinds = " | ".join(f"{c['value']} ({c[a.lang]})" for c in s["choices"]) or s["kind"]
                    print(f"  {s['key']}: {s[a.lang][0]} [{kinds}] default: {json.dumps(s['default'])}")
            return
        if a.show:
            for key, label, value, where in table(a.show, a.lang):
                print(f"{key}: {json.dumps(value, ensure_ascii=False)}   [{where}]   {label}")
            return
    except (ValueError, OSError) as exc:
        ap.error(str(exc))
    if not Path(a.folder).is_dir():
        ap.error(f"{a.folder}: no such folder")
    try:
        server = serve(a.folder, a.port)
    except OSError:                                          # the port is taken
        server = serve(a.folder)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"{url}\nProjects in {Path(a.folder).resolve()}. Stop with Ctrl+C.", flush=True)
    if not a.no_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
