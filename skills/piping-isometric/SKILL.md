---
name: piping-isometric
description: Draws a clean, checked piping isometric (DXF, PDF, PNG) with weld, cut and component lists from any source - a hand sketch, photo, scan, flat drawing, PCF, STEP model or a verbal description of the route. Use when someone asks for a pipe isometric, spool drawing or iso, wants a sketch redrawn properly, or wants an existing isometric restyled. Also for Russian requests - изометрия трубопровода, аксонометрия, перерисовать изометрию, набросок трассы.
---

# Piping isometric

Every source becomes one small file, `iso.json`, that describes the pipe. One script draws it. You write or convert the description; you never draw lines yourself.

```
source  ->  iso.json  ->  iso_run.py  ->  DXF + PDF + PNG + CSV lists
```

## Steps

1. **Pick the way in.**
   | Source | How |
   |---|---|
   | Sketch, photo, scan, flat drawing (PDF, DWG), text | read it yourself: skill `read-piping-drawing` |
   | PCF, STEP | converters: skill `piping-from-model` |
   | Ready `iso.json` | go to step 3 |
2. **Write `iso.json`** in the folder of the user's files. If you work inside this repository, use its `work/` folder, which git ignores. Format: `references/iso-json.md`. Ready samples: `examples/` in the repository (`sketch.jpg` with `sketch.json` shows the whole way). For a cut list give the elbow and tee sizes, see *Cut lengths and welds* there.
3. **Run** (the scripts are in this skill's `scripts/` folder):
   ```
   python <skill>/scripts/iso_run.py line.json -o out --source sketch.jpg
   ```
   `--source` is for pictures: it also writes `*_compare.png` with the source and the new sheet side by side. The command stops with an error if the description contradicts itself.
4. **Look at the PNG** (and at `*_compare.png`). The overlap check is automatic; whether the route is *right* is yours to see: count the bends, compare every direction, valve and dimension with the source.
5. **Report**: the files, what was assumed or not legible, contradictions in the source, and that the sheet is not to scale.

## Rules that matter

- **Never invent a dimension.** A length that is not given gets `"approx": true` on its leg and a line in `unsure`; the sheet then shows `~` and a TO CONFIRM note.
- **Standard sizes are not inventions, but say so.** Elbow, tee and flange sizes may come from the pipe class or from the table in `references/iso-json.md`; list them in `unsure` as assumed.
- **Never bend a number to make the check pass.** An error from the check is either your misreading (look again, zoom in) or a mistake in the source. In the second case keep the more reliable value, write the conflict into `unsure`, and tell the user.
- An isometric made here is a working drawing for an engineer to check. Do not present it as approved for construction.
- Client drawings stay in the user's folder. Do not commit them to this repository or send them to outside services.

## Settings the user has saved

How a sheet looks is chosen by the user on one page and kept in `iso-settings.json`, not dictated in the chat:

```
python <skill>/scripts/iso_settings.py <folder of the projects>      the page; each project is a subfolder
python <skill>/scripts/iso_settings.py --show <line.json or folder>  what is in force and where it comes from
python <skill>/scripts/iso_settings.py --list --lang ru              every setting with its choices
```

- **Before the first sheet of a project run `--show`** on its folder. Do not ask about anything that is set there, and keep `iso.json` in the project folder: `iso_run.py` reads the file by itself and prints `settings: ...`.
- **Do not copy settings into `iso.json`.** A field there beats the project file. Write one only when the user wants this line to differ; `iso_run.py` prints a `note:` for each, pass it on.
- **When the user asks what can be set, or begins a project without a file,** start the page (it keeps running, so in the background) and give the address. Do not list options from memory; `--list` is the full list.
- **When the user names a wish for the whole project in the chat,** change it in `iso-settings.json` and say what you changed, so that the page shows it too.

## Optional sheet settings

Translate the user's preferences into [drawing options](references/iso-json.md#drawing-options). For a grouped specification set `specification: true`. Keep material positions, cut piece numbers and weld numbers distinct. Use `dot_grid` for isometric paper, `piece_label` for pipe labels, and `dimensions` for the position and detail of dimension text. Use `support` with `kind: "clamp"` for a clamp with a known axis. Keep support dimensions chained by default, or set `dimensions.supports` to `baseline` or `none` as requested. Check the tables against the sketch and the CSV files. Report partial pipe lengths and any omitted dimensions.

When the user requests rounded dimensions, set [dimensions.rounding](references/iso-json.md#rounding) with the requested step in mm. Use `nearest` for mathematical rounding, `up` for increasing to the next multiple, or `balanced` to carry the remainder through a chain. Highlight changed numbers in red unless the user wants monochrome. Keep the original dimensions and cuts in the input. Report any discrepancy between displayed chains and totals. Use `dimensions.detail: composite` for a single span across directly connected inline parts.

## Drawing sets

For a multi-sheet request use [sheet books](references/iso-json.md#sheet-books). Run `iso_run.py line.json --split W2 W4 --paper A3 -o out` using actual weld names. When the user gives a sheet count, `--auto-sheets N` can choose the remaining boundaries. Check the report, every page and all transitions. Use `--overview` for a dimensionless overview or `--a0` with a two- or three-sheet book for an additional summary. Ask who the set is for: `book.cover` adds a title sheet with line data, an index and the list of the whole line; `book.materials: "first"` keeps one list on sheet 1; `book.numbering: "sheet"` numbers the parts of every sheet from 1. When the user has a company sheet with a title block, [use it as an underlay](references/iso-json.md#title-block-and-own-sheet). Keep the input file intact. For a Navis Helper export follow the saved selection instructions in the model skill.

## Several lines on one crossbeam

Use [the traverse project](../../examples/books/traverse.json) with `iso_run.py`. Keep independent routes in one XYZ frame. Enter the actual outside diameter at each contact and count common steel only in `traverses`. Check the transverse dimension chain against the beam length, then match each line, support and sheet in `*_contacts.csv`. Check `*_steel.csv` once per assembly. Use the model skill for a STEP manifest.

## Two revisions of a line

```
python <skill>/scripts/iso_compare.py old.json new.json -o out --sheets old/line_check.json new/line_check.json
```

It lists added, removed and changed parts, supports that moved with the pipe or along it, changed dimensions, cuts, welds and quantities in `*_changes.csv`. `--sheets` is for books and adds sheet numbers. Node names and numbers may differ, so a sketch can be compared with a later PCF. Read every `note:` and pass it on: another origin, unknown cut lengths, weld numbers that now mean other welds, or too few recognised parts. Start the report with the cause (a dimension, a part) and mention the shift behind it once. A cut listed as changed is the piece in the same place, whatever its number.

## When the sheet does not look good

Check `alternatives` and `support_breaks` in the book report. For a revision with fixed transitions, supply `--reuse-split prior/line_check.json` and a fresh output directory. If the previous transitions fail verification, review the moved welds before issuing a new split.

- *Too tight, overlaps reported*: a larger sheet (`"sheet": [594, 420]`) or a book: `iso_run.py line.json --auto-sheets 2`.
- *Pipes cross*: the script stretches legs to separate them; where it cannot, the rear pipe is interrupted. Another `view` often helps (`"view": {"x": "down-right", "y": "up-right"}`).
- *A symbol is missing*: use `"type": "box"` with a text label. All symbols: `python <skill>/scripts/iso_symbols.py out`. Symbols after GOST: `"symbols": "gost"`, for a user who asks for GOST or sends a Russian drawing made to it.

## Other scripts

| Script | Does |
|---|---|
| `iso_validate.py line.json` | only the check of the description |
| `iso_draw.py line.json -o out` | only the drawing |
| `iso_check.py sheet.dxf` | overlaps in any DXF: lettering over lettering, lines through lettering |
| `iso_lists.py line.json -o out` | weld, cut, component and support lists as CSV. Match support IDs, sheet numbers and XYZ to the drawing. |
| `iso_settings.py folder` | the page with the settings of every project, see above |
| `iso_compare.py old.json new.json -o out` | changes between two revisions as CSV, see above |
| `to_pcf.py line.json --dn 100` | PCF for stress analysis or another isometric package. PCF has no "approximate": guessed lengths and fitting sizes are listed as warnings and marked with `COMPONENT-ATTRIBUTE7`. Pass the warnings on to the user |

Setup, once: `pip install -r <skill>/requirements.txt`.
