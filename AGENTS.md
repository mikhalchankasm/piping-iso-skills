# For agents

This repository draws piping isometrics from any source. Read `skills/piping-isometric/SKILL.md` first; it points to the other two skills:

- `skills/read-piping-drawing/SKILL.md` - sketch, photo, drawing or words -> `iso.json`
- `skills/piping-from-model/SKILL.md` - STEP or PCF -> `iso.json`

Quick start: `pip install -r skills/piping-isometric/requirements.txt`, then `python skills/piping-isometric/scripts/iso_run.py examples/pump-discharge.json -o out`.

Put the user's files and results into `work/` (ignored by git) or into the user's own folder. Never commit client drawings, models or line lists.

Layers of `skills/piping-isometric/scripts`, each may use only those above it:

| File | Knows about |
|---|---|
| `iso_schema.py`, `iso_words.py`, `iso_parts.py` | fields of `iso.json`; what is printed on a sheet, in both languages; one count of components |
| `iso_line.py` (`Line`) | the pipe in model millimetres: route, fittings, cuts, welds, supports |
| `iso_compare.py` | what has changed between two revisions of a line; stands on `Line` alone |
| `iso_settings.py`, `iso_settings.html` | the catalogue of settings, the files that keep them per project, the page; knows only the fields |
| `iso_dims.py` (`Dimensions`) | which dimensions are shown and how they are rounded |
| `iso_paper.py`, `iso_canvas.py` (`Canvas`) | letter widths, shapes, cost of an overlap; an empty sheet, its frame and files |
| `iso_template.py` (`Template`) | the user's own sheet as an underlay: free area, reserved places, fields |
| `iso_layout.py` (`Iso`) | the line on paper: axes, scale, stretched legs |
| `iso_sheet.py` (`Sheet`) with `sheet_symbols.py`, `sheet_gost.py`, `sheet_skew.py`, `sheet_dims.py`, `sheet_labels.py`, `sheet_tables.py` | the drawing |
| `iso_cover.py`, `iso_book.py` | sheets without pipe; a line on several sheets |

The check, the lists, the comparison and PCF take `Line` or `Dimensions` and never load the drawing library. `tests/test_layers.py` holds this.

A new field of `iso.json` goes into the catalogue of `iso_settings.py` or into its `NOT_HERE`; `tests/test_settings.py` holds this.

Changing the code: run `python -m pytest -q`, then look at the PNG files of the examples; a passing test does not show an ugly sheet.

`tests/golden/` holds what the example sheets show: dimension rows from the pipe outwards, texts, weld dots, symbols, CSV lists. `python tests/golden.py` prints what has changed. If the change is wanted, look at the PNG files first, then accept it with `--update` and commit the new files with the code.
