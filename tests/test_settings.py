"""Settings kept per project: the catalogue, the files, what reaches the sheet, and the page's server."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/piping-isometric/scripts"
sys.path.insert(0, str(SCRIPTS))
import iso_draw
import iso_run
import iso_schema
import iso_settings as st

LINE = json.loads((ROOT / "examples/gost.json").read_text(encoding="utf-8"))
LINE = {k: v for k, v in LINE.items() if k not in ("symbols", "piece_label", "dimensions", "lang")}
STAMP = ROOT / "examples/templates/a3-first.dxf"


@pytest.fixture
def desk(tmp_path):
    return st.Desk(tmp_path)


def fields():
    """Every setting a line can have, with the kind the schema gives it."""
    for k, kind in iso_schema.LINE.items():
        if k not in ("dimensions", "book", "template", "info", "view"):
            yield k, kind
    for name, known in (("dimensions", iso_schema.DIMENSIONS), ("dimensions.rounding", iso_schema.ROUNDING), ("book", iso_schema.BOOK),
                        ("template", iso_schema.TEMPLATE), ("view", {"x": iso_schema.VIEW, "y": iso_schema.VIEW})):
        for k, kind in known.items():
            if (name, k) != ("dimensions", "rounding"):
                yield f"{name}.{k}", kind


def test_catalogue_and_schema_agree():
    """A new field must be offered on the page or named as one that does not belong there."""
    known = dict(fields())
    here = {k for k in st.ITEMS if not k.startswith("info.")} - {"paper"}
    assert here | st.NOT_HERE == set(known) and not here & st.NOT_HERE
    for k in here:
        s, (words, test) = st.ITEMS[k], known[k]
        if s["kind"] == "choice":
            assert "one of " + ", ".join(c["value"] for c in s["choices"]) == words or sorted(words[7:].split(", ")) == sorted(c["value"] for c in s["choices"])
        else:
            assert test({"flag": True, "number": 5}.get(s["kind"], "x")), k
        assert s["default"] is None or test(s["default"]), k


def test_defaults_are_those_of_the_program():
    """Choosing every default by hand changes nothing on the sheet."""
    d = copy.deepcopy(LINE)
    for k, s in st.ITEMS.items():
        if s["default"] is not None and not k.startswith(("book.", "dimensions.rounding")):
            st.put(d, k, s["default"])
    assert iso_schema.check(d)[0] == []
    a, b = iso_draw.Sheet(iso_draw.Iso(copy.deepcopy(LINE))), iso_draw.Sheet(iso_draw.Iso(d))
    a.compose(), b.compose()
    assert [(e.dxftype(), e.dxf.layer) for e in a.msp] == [(e.dxftype(), e.dxf.layer) for e in b.msp]


def test_overall_dimension_can_be_left_out():
    def shown(**dims):
        s = iso_draw.Sheet(iso_draw.Iso({**copy.deepcopy(LINE), "dimensions": dims}))
        s.compose()
        return [d.dxf.text for d in s.msp.query("DIMENSION")]
    assert "3600" in shown() and sorted(shown(total=True)) == sorted(shown())
    assert sorted(shown(total=False) + ["3600", "2400", "3000", "3200", "2600"]) == sorted(shown())


def test_line_beats_project_beats_common(tmp_path, desk):
    desk.save("", {"symbols": "gost", "dimensions.text": "above", "paper": "A2", "info.company": "Company", "lang": "ru"})
    desk.create("A")
    desk.save("A", {"dimensions.text": "inline", "dimensions.detail": "all", "info.project": "Plant", "lang": None})
    src = tmp_path / "A" / "lines" / "one.json"
    d = {**copy.deepcopy(LINE), "dimensions": {"detail": "overall"}, "info": {"project": "Own"}}
    paper, used, clash = st.apply(d, src)
    assert paper == "A2" and [f.parent.name for f in used] == ["A", tmp_path.name]
    assert d["symbols"] == "gost" and d["dimensions"] == {"detail": "overall", "text": "inline"}
    assert d["info"] == {"project": "Own", "company": "Company"} and "lang" not in d
    assert clash == [("info.project", "Own", "Plant"), ("dimensions.detail", "overall", "all")]
    assert iso_schema.check(d)[0] == []


def test_without_a_file_nothing_changes(tmp_path):
    d = copy.deepcopy(LINE)
    assert st.apply(d, tmp_path / "x.json") == (None, [], []) and d == LINE


def test_settings_that_would_do_nothing_stay_out(desk, tmp_path):
    """A set of sheets is not started, and rounding not switched on, by a side setting alone."""
    desk.save("", {"book.cover": False, "book.numbering": "sheet", "dimensions.rounding.mode": "up"})
    d = copy.deepcopy(LINE)
    st.apply(d, tmp_path / "x.json")
    assert "book" not in d and "rounding" not in d.get("dimensions", {}) and iso_schema.check(d)[0] == []


def test_own_rounding_and_template_of_a_line_are_not_mixed(desk, tmp_path):
    desk.save("", {"dimensions.rounding.step": 5, "dimensions.rounding.mode": "up"})
    d = {**copy.deepcopy(LINE), "dimensions": {"rounding": {"step": 10}}}
    _, _, clash = st.apply(d, tmp_path / "x.json")
    assert d["dimensions"]["rounding"] == {"step": 10} and len(clash) == 1


def test_own_sheet_decides_the_paper(desk, tmp_path):
    """A common A2 must not stop the project that has an A3 sheet of its own."""
    desk.save("", {"paper": "A2"})
    desk.create("A")
    desk.save("A", {"template.first": desk.upload("A", "stamp.dxf", STAMP.read_bytes())["file"]})
    assert st.apply(copy.deepcopy(LINE), tmp_path / "A/x.json")[0] is None and st.apply(copy.deepcopy(LINE), tmp_path / "x.json")[0] == "A2"


def test_lines_of_a_crossbeam_project(desk, tmp_path):
    desk.save("", {"lang": "ru", "symbols": "gost"})
    d = {"traverses": [], "lines": [copy.deepcopy(LINE), {**copy.deepcopy(LINE), "symbols": "common"}]}
    _, _, clash = st.apply(d, tmp_path / "x.json")
    assert d["lang"] == "ru" and [x["symbols"] for x in d["lines"]] == ["gost", "common"] and len(clash) == 1


@pytest.mark.parametrize("values, words", [
    ({"symbol": "gost"}, "do you mean symbols"), ({"symbols": "iso"}, "common, gost"), ({"dimensions.total": "yes"}, "not allowed"),
    ({"dimensions.rounding.step": 0}, "not allowed"), ({"dimensions.rounding.step": True}, "not allowed"), ({"info.project": 5}, "string"),
    ({"book.materials": "first", "book.numbering": "sheet"}, "book.numbering"), ({"view.x": "up-left"}, "one line"),
    ({"view.x": "down-left", "view.y": "up-right"}, "one line"), ({"template.first": "none.dxf"}, "no such file")])
def test_wrong_values_are_refused_and_nothing_is_written(desk, values, words):
    with pytest.raises(ValueError, match=words):
        desk.save("", values)
    assert not (desk.root / st.NAME).exists()


def test_project_cannot_contradict_the_common_settings(desk):
    desk.save("", {"book.materials": "first"})
    desk.create("A")
    with pytest.raises(ValueError, match="book.numbering"):
        desk.save("A", {"book.numbering": "sheet"})
    desk.save("A", {"book.numbering": "sheet", "book.materials": "sheet"})


def test_damaged_file_stops_the_issue(tmp_path):
    (tmp_path / st.NAME).write_text('{"settings": {"symbls": "gost"}}', encoding="utf-8")
    with pytest.raises(ValueError, match="symbols"):
        st.apply(copy.deepcopy(LINE), tmp_path / "x.json")
    (tmp_path / st.NAME).write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON"):
        st.chosen(tmp_path)
    assert "error" in st.Desk(tmp_path).state()["projects"][0]


@pytest.mark.parametrize("name", ["", "..", ".", "a/b", "a\\b", "C:", " a", "a.", "x\0"])
def test_project_name_cannot_leave_the_folder(desk, name):
    with pytest.raises(ValueError):
        desk.create(name) if name != " a" else desk.folder(name)
    assert list(desk.root.iterdir()) == []


def test_own_sheet(desk):
    body = STAMP.read_bytes()
    desk.create("A")
    got = desk.upload("A", "../../stamp.dxf", body)
    assert got["file"] == "templates/stamp.dxf" and "420x297" in got["size"] and "title" in got["auto"] and "project" in got["fields"]
    assert desk.upload("A", "stamp.dxf", body)["file"] == "templates/stamp.dxf"
    assert desk.upload("A", "stamp.dxf", body + b"\n")["file"] == "templates/stamp-2.dxf"
    for name, data in (("stamp.dwg", body), ("bad.dxf", b"nothing")):
        with pytest.raises(ValueError):
            desk.upload("A", name, data)
    assert not (desk.root / "A/templates/bad.dxf").exists()
    desk.save("A", {"template.next": "templates/stamp.dxf"})
    d = copy.deepcopy(LINE)
    st.apply(d, desk.root / "A/x.json")
    assert set(d["template"]) == {"first", "next"} and Path(d["template"]["next"]).is_file()


def test_issue_reads_the_file(tmp_path, monkeypatch, capsys):
    """From the page to the sheet without a word to the agent."""
    desk = st.Desk(tmp_path)
    desk.create("A")
    sheet = desk.upload("A", "stamp.dxf", STAMP.read_bytes())["file"]
    desk.save("A", {"template.first": sheet, "symbols": "gost", "lang": "ru", "info.project": "Учебный проект", "dimensions.total": False})
    src = tmp_path / "A/line.json"
    src.write_text(json.dumps(LINE), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["iso_run.py", str(src), "-o", str(tmp_path / "out")])
    iso_run.main()
    assert str(tmp_path / "A" / st.NAME) in capsys.readouterr().out
    import ezdxf
    doc = ezdxf.readfile(tmp_path / "out/line.dxf")
    texts = {t.dxf.text for b in doc.blocks for t in b if t.dxftype() == "TEXT"}
    assert "Учебный проект" in texts and any("ГОСТ 21.205" in t for t in texts) and "3600" not in {d.dxf.text for d in doc.modelspace().query("DIMENSION")}


def test_table_says_where_a_value_comes_from(desk, tmp_path):
    desk.save("", {"symbols": "gost"})
    src = tmp_path / "x.json"
    src.write_text(json.dumps({**LINE, "slope": "ratio"}), encoding="utf-8")
    rows = {k: (v, where) for k, _, v, where in st.table(src)}
    assert rows["symbols"] == ("gost", str(tmp_path / st.NAME)) and rows["slope"] == ("ratio", "line") and rows["legend"] == (True, "default")


@pytest.fixture
def server(tmp_path):
    s = st.serve(tmp_path)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown(), s.server_close()


def ask(url, body=None, **headers):
    data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_server(server, tmp_path):
    mine = {"X-Iso-Settings": "1"}
    assert ask(server + "/")[0] == 200 and ask(server + "/../iso_run.py")[0] == 404
    assert ask(server + "/api/create", {"name": "Проект А"}, **mine)[0] == 200
    code, body = ask(server + "/api/save", {"project": "Проект А", "values": {"symbols": "gost"}}, **mine)
    assert code == 200 and json.loads(body)["values"] == {"symbols": "gost"} and st.read(tmp_path / "Проект А" / st.NAME) == {"symbols": "gost"}
    assert ask(server + "/api/save", {"project": "..", "values": {}}, **mine)[0] == 400
    assert ask(server + "/api/save", [], **mine)[0] == 400
    assert [p["id"] for p in json.loads(ask(server + "/api/state")[1])["projects"]] == ["", "Проект А"]


def test_other_sites_are_refused(server, tmp_path):
    assert ask(server + "/api/save", {"project": "", "values": {"symbols": "gost"}})[0] == 403
    assert ask(server + "/api/state", Host="evil.example")[0] == 403
    assert not (tmp_path / st.NAME).exists()


def test_command_line(tmp_path):
    def run(*a):
        return subprocess.run([sys.executable, str(SCRIPTS / "iso_settings.py"), *a], capture_output=True, text=True, encoding="utf-8")
    out = run("--list").stdout
    assert all(k in out for k in st.ITEMS)
    assert "symbols" in run("--show", str(tmp_path)).stdout and run(str(tmp_path / "none")).returncode == 2
