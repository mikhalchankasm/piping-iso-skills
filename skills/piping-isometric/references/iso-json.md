# iso.json

All lengths in millimetres. Start with the shortest file that works and add detail.

```json
{
  "title": "100-CW-1001",
  "legs": [
    {"from": "A", "to": "B", "go": "U", "len": 1500},
    {"from": "B", "to": "C", "go": "E", "len": 3200,
     "items": [{"type": "valve", "kind": "gate", "at": 1314, "len": 229, "text": ["HV-101"]}]}
  ],
  "ends": {"A": {"type": "open", "text": ["PUMP P-1"]}, "C": {"type": "cont", "text": ["CONTINUES ON SHEET 2"]}}
}
```

The check knows every field and its type. A misspelt name is an error with a suggestion, any other unknown name is reported as not used. `"version": 1` is the version of this format. It is optional; the importers write it.

## Legs
A leg is a straight pipe run between two nodes: elbow corners, tee centres, free ends. Name nodes as you like.

| Field | Meaning |
|---|---|
| `from`, `to` | nodes. `from` must be reached by an earlier leg |
| `go`, `len` | direction: `E W N S U D`, 45 degrees as two letters (`NE`, `EU`); length centre to centre |
| `read` | the dimensions exactly as written in the source, in order: `[1200, 229, 1771]`. The check adds them up |
| `read_total` | the overall dimension as written, if it **disagrees** with the sum of `read`. Set `len` to the one you trust; the conflict is printed under TO CONFIRM by itself |
| `approx` | `true`: the whole length is a guess. Drawn as `~1500` |
| `flow` | `1` along the leg, `-1` against it |
| `dn` | nominal size, if it differs from the line's `dn` |
| `insulated`, `traced` | `true`: dashed and dash-dot line along the pipe |
| `items`, `welds`, `pieces` | below, `pieces` rarely needed; every position is counted from `from` |
| `text` | lettering along the pipe, such as a line number |
| `slope` | fall from `from` to `to` as a fraction, `0.003` for 3 mm in a metre, when the source states it. With `points` it is worked out |
| `bare` | nodes of this leg whose elbow has no weld here |
| `uncut` | `true`: `pieces` do not list all the pipe of this leg, the pipe total is partial |

Models use coordinates instead of `go`: `"points": {"N1": [x, y, z], ...}`, X = east, Y = north, Z = up. A slope under 3 % is drawn level and gets a slope sign with its value, sharp end downhill. The check names any other deviation that is drawn straight.

Two legs meeting at an angle make an elbow with its two welds; three legs make a tee. Nothing else is needed for them.

## Items
`at` is the **middle** of the part, `len` its length along the pipe.

| `type` | Options |
|---|---|
| `valve` | `kind`: gate globe ball plug butterfly check needle 3way; `ends`: flanged (default) bw sw threaded; `drive`: actuator relief; `operator`: E W N S U D or null for no stem |
| `flange` | `face`: `a` or `b`, the leg end the joint face looks at; `neck`: false for a flat or blind flange |
| `reducer` | `big`: `a` or `b`; `ecc`: true; `flat`: top or bottom; `dn`: [large, small] |
| `support` | `kind`: guide anchor rest clamp bearing. Place `at` on the support or clamp axis. |
| `olet` | branch boss; `go`: direction of the branch; `branch`: label rows |
| `orifice` | `len` is the thickness of the plate between its flanges. Without it the plate is only a symbol on the pipe and is left out of PCF |
| `bellows` | |
| `cap` | at the end of a leg. With `len` the pipe ends where the cap begins; without it the cap takes no length |
| `box` | anything else; label it |
| `mark` | no symbol, only a label |

Common: `text` (list of label rows), `pos` (number in a box, or a list of them), `dim` (true or false: is the part dimensioned), `approx` (true: place or length of the part is assumed; its dimensions get `~`, no cut lengths next to it).

A flanged valve on welded pipe is three items: flange (`face: b`), valve, flange (`face: a`). `at` of a flange is half its length away from the valve face. `"joint": [3, 7, 8]` on a flange gives the positions of the flange, its gasket and its bolt set, one of each per joint; with two flanges bolted together put it on one of them and `pos` on the other. `null` for the gasket or the bolts means the source does not list them. For a joint without a flange, such as a valve bolted to a nozzle, put `"joint": [null, 7, 8]` on a `mark`. `"gasket": 3` on the flange is the gasket thickness in mm, included in its `len`; it matters for PCF.

The stem of a valve points up, or sideways on a vertical pipe, unless `operator` says otherwise; `null` means no stem.

## Cut lengths and welds
Give the size of the fittings once and the rest follows:

`"elbow": 114, "tee": 86`: centre to end of the line's 90 degree elbows and of its tees, mm (`nodes.X.size` for a single one that differs).

Then every pipe piece gets its number and cut length, and the welds at flanges, reducers, tees and caps appear by themselves. Left out, because the length is not known: legs and parts with `approx`, and legs at a tee without `tee`. Cut lengths do not include weld gaps, gaskets or allowances.

- `"welds": [3000]`: only what is left: field joints in a straight pipe (they divide the piece) and welds between two fittings. Distances from `from`. Without `elbow` list every weld except those at elbows and `bw` valves.
- Two elbows welded directly to each other share one weld. This needs their size: without `elbow` or `nodes.X.size` both ends are counted, so give the size or name one of the nodes in `bare`.
- `"pieces": [{"no": 1, "a": 152, "b": 848, "cut": 696}]`: only if the source gives them. `cut` is checked against the place.

Usual sizes, centre to end, mm. **Take the pipe class of the project first**; when you use this table, say so in `unsure`.

| DN | 25 | 40 | 50 | 80 | 100 | 150 | 200 | 250 | 300 |
|---|---|---|---|---|---|---|---|---|---|
| long radius elbow, ASME B16.9 | 38 | 57 | 76 | 114 | 152 | 229 | 305 | 381 | 457 |
| elbow 1.5D, GOST 17375 | | | 75 | 120 | 150 | 225 | 300 | 375 | 450 |
| equal tee, ASME B16.9 | 38 | 57 | 64 | 86 | 105 | 143 | 178 | 216 | 254 |
| weld neck flange, ASME B16.5 Class 150 | 54 | 60 | 62 | 68 | 75 | 87 | 100 | 100 | 113 |

## Nodes and ends
- `"nodes": {"B": {"pos": 2, "text": "EL +3.200", "elev": 3200}}` (`"olet": true` when a branch leg leaves a boss at `B`)
- `"ends"`: `type` is `cont` (break mark), `open` or `cap`; `text` rows.
- `elev` (mm) or `xyz` ([x, y, z], `null` where not given) in either: values **written in the source**. The check compares differences between nodes with the route. Give them whenever the source has them.

## Sheet
| Field | Meaning |
|---|---|
| `title`, `source`, `notes` | `notes` are lines in the lower left corner |
| `unsure` | list of open questions; printed as TO CONFIRM. Name places by words, weld or piece numbers: node names are not on the sheet |
| `lang` | `en` or `ru` |
| `sheet` | `[width, height]`, default A3 `[420, 297]` |
| `side` | free margin left and right for labels, default 52 |
| `view` | where X and Y point: `up-right up-left down-right down-left`. Default X up-right, Y up-left |
| `axes` | names on the axis mark, `{"x": "E", "y": "N", "z": "UP"}` |
| `start` | node the weld and piece numbers start from |
| `weld_prefix`, `weld_from`, `weld_names`, `weld_numbers` | numbering; `weld_names` lists them all, `weld_numbers: false` hides them |
| `legend` | `false` removes the legend line |
| `materials` | `[{"pos": 1, "text": "Pipe DN100"}]`, texts for the parts list. The row that starts with *Pipe* or *Труба* gets the total length. `code` is the item code. For a bolt set `"bolts": {"count": 8, "dia": 16, "len": 90}` gives one joint in mm; the parts list adds it to the text unless the text says it |

## Drawing options

The user can choose most of these [once per project](../SKILL.md#settings-the-user-has-saved); a field in iso.json beats the saved one. These settings live at the top level. Defaults include chained support dimensions, cut labels and a four-column parts CSV. See [the Russian sketch example](../../../examples/sketch-spec-ru.json).

```json
{
  "specification": true,
  "materials": [{"pos": 1, "text": "Т-01 / DN80"}],
  "pipe_pos": 1,
  "dot_grid": true,
  "piece_label": "number",
  "dimensions": {"text": "above", "detail": "all", "elbows": false}
}
```

| Setting | Choices |
|---|---|
| `specification` | `true` adds the grouped bill of materials on the right and a final Group column in the parts CSV. Default `false`. |
| `pipe_pos` | Pipe material position for the line. A leg can override it, including for a different material of the same DN, and so can `pos` on one of its `pieces`. Use distinct positions for different sizes. |
| `dot_grid` | `true` for a light 5 mm isometric dot grid on layer `ISO_GRID`. Default `false`. |
| `symbols` | `common` (default) or `gost`: valves, flanged and threaded joints, reducers, caps, orifices, bellows, guide and sliding supports after GOST 21.205-2016 and GOST 2.784-96. A note on the sheet names the standards. See [symbols](#symbols-after-gost). |
| `piece_label` | `length` (default) prints `<3> L=6805`, `plain` prints `<3> 6805`, `number` prints `<3>` and adds a separate cut table on the sheet. All three keep the cuts CSV when cuts are known. |
| `dimensions.text` | `inline` (default) leaves a gap for the value. `above` keeps a continuous line with the value above it. |
| `dimensions.rounding` | Optional object with `step` in whole mm, `mode` and `highlight`. Omit for the original precision. See [rounding](#rounding). |
| `dimensions.total` | `true` (default) adds a second row with the full length of a leg that is divided into parts; `false` leaves it out. |
| `dimensions.detail` | `standard` (default) uses the usual item stops. `all` adds component faces, including flange faces and known elbow and tee takeouts. `composite` measures adjacent inline bodies as a single assembly. `overall` shows only the full length of each leg. |
| `dimensions.supports` | `chain` (default) measures to the first support axis and between successive axes. `baseline` measures each axis from the same origin. `none` keeps the symbols, labels and quantities and hides only their dimensions. |
| `dimensions.valves`, `dimensions.flanges` | Use `center` for valve centrelines and `face` for flange joint faces. Both default to `standard`. A specific item's `dim` takes priority. |
| `support_tags` | Show support IDs on the leaders. Defaults to false. The schedule includes the IDs even if hidden. |
| `dimensions.elbows`, `dimensions.tees` | Set either to `true` or `false` to override the detail level for that fitting type. A node or inline item's `dim` flag takes priority. `overall` suppresses all intermediate stops. A leg with `dim: false` has no dimensions. |

Use the user's wording verbatim in `materials[].text`. Grouping follows component type, independent of language and spelling. Give each distinct part its own position. Reuse a position for identical parts. A flange `joint` counts one gasket and one fastener **set** per joint. Do not infer individual bolt counts. The pipe total is the sum of listed cuts. In a grouped list, `*` means a partial total and `?` means no lengths are available. A boxed material position and a piece number in angle brackets have different meanings.

With the specification enabled, the component layers are `ISO_PIPE`, `ISO_FITTINGS`, `ISO_VALVES`, `ISO_SUPPORTS`, `ISO_GASKETS`, `ISO_FASTENERS` and `ISO_OTHER`. Each carries the respective table entries and symbols or callouts. Gaskets and fasteners are references on the flange leader. The grid of the parts table is on `ISO_SPEC` and the cut table is on `ISO_CUTS`.

Use `{"type": "support", "kind": "clamp", "at": 450, "text": ["Clamp"]}` for a clamp. This records the hardware without assigning a restraint type. For a label alone use `mark`. To omit a single support from the chain, set `dim: false` on it.

Use `kind: "bearing"` for a confirmed bearing surface with unknown restraint. It uses the rest symbol. Record the basis for its axis in the sheet notes. For an assembly with two identical uprights and a crossbar, use one support with `"pos": [7, 7, 8]`. The leader shows each position once. The parts list counts two of 7 and one of 8. Use either assembly or component positions to avoid double counting.

Support dimensions use layer `ISO_DIM_SUPPORT`. The origin is the start of the straight run in the direction of its first listed leg. Follow the straight continuation through a tee, restart at a bend, branch or a leg with dimensions disabled. For axes at 200, 650 and 950 mm, the chain reads 200, 450, 300 while the baseline reads 200, 650, 950. On a single leg, a complete `read` chain matching these axes also keeps its last interval to the end. The `overall` setting hides support dimensions in both modes.

The optional `support_id` is a unique string per support axis. Unnamed supports receive route-order IDs before splitting. To retain the same tag after changing the route, supply the ID explicitly. The separate `*_supports.csv` contains all axes, including those with `dim: false`. Its station is measured from the listed leg start, local to that fragment on individual sheets. Both the local and full-line schedules use the same model coordinates, member IDs, quantities and owning sheet. For sketches without a model origin the coordinates are relative to the drawing origin. See [references.json](../../../examples/books/references.json).

### Symbols after GOST

`"symbols": "gost"` changes the picture only; dimensions, welds, cuts and lists stay the same. See [gost.json](../../../examples/gost.json); `python iso_symbols.py out en gost` draws every symbol.

- Check valve: the flow goes from the white half to the black one, so the **outlet** is filled. In the common set the inlet is filled. Both follow `flow` of the leg; without it the flow runs from `from` to `to`.
- Gate valve: a bar through the middle. Stop valve: two plain triangles. Plug and three-way valve: a dot. Ball valve: a circle. Butterfly valve: a rectangle with a disc. Safety valve (`drive: relief`): a spring.
- Flanged joint: two bars, one from each side. A single flange is one bar.
- Reducer: a triangle pointing to the small end. An eccentric one has a side along the pipe; this is our choice, the standards show only the general symbol.
- Not in these standards and drawn as in the common set: socket weld, clamp, `bearing`, olet, box, weld dots. A needle valve is drawn as a stop valve.

### Port geometry

See [offset.json](../../../examples/books/offset.json). A valve's `ends` may also be a two-element array in leg order. For example `["threaded", "bw"]` adds a butt weld at the second port only. A leg's `takeouts` maps fitting node names to individual centre-to-face distances in mm. It overrides a shared node size on that leg.

For a straightened eccentric reducer, `offset_xyz` is the transverse displacement from the first face to the second in world XYZ, in mm. Its `len` is the axial length. On each downstream leg, `origin_offset` gives the accumulated displacement at its start. The schematic `points` stay on the straightened axes. The physical coordinates used in PCF, transitions and support schedules include both offsets. Adjacent legs must agree at the shared node. Use the measured vector from the model. A nominal size difference alone cannot determine it.

A fitting dimension is from its centre to the connection face along each run. Supply `elbow`, `tee` or local `nodes.X.size`. Missing takeouts are reported and omitted. If a table does not fit, increase `sheet` or split the drawing. Check the totals on each sheet separately.

For a flange–valve–flange assembly use `composite` to show the outside span. A gap between bodies starts a new span. An explicit `dim: true` keeps that item's own faces. Positions, welds and cuts remain separate. See [assembly.json](../../../examples/books/assembly.json).

For each reducer specify `dn` in descending order. Set `big` to the end of the leg towards the large face. The bores between successive reducers must agree. The cut table and pipe totals use the bore at each piece. Omit a shared `pipe_pos` on mixed-size legs and use unambiguous material names such as `Pipe DN80` and `Pipe DN50`. See [reducers.json](../../../examples/books/reducers.json).

### Rounding

```json
{
  "dimensions": {
    "text": "above",
    "supports": "chain",
    "rounding": {"step": 5, "mode": "nearest", "highlight": true}
  }
}
```

- `step` is a positive integer in mm. Each dimension is rounded directly from the model before formatting. This applies to overall, fitting and support dimensions, including baseline offsets.
- `nearest` (default) rounds to the nearest multiple, with ties going up. A positive dimension that would become zero keeps its original value. `up` rounds to the next multiple unless the value is already a multiple.
- `highlight` (default `true`) makes only the changed dimension text red in DXF, PDF and PNG. Use `false` for black text. The `~` prefix still denotes an assumed value.

| Model, mm | Nearest 5 mm | Up to 5 mm |
|---:|---:|---:|
| 686 | 685 | 690 |
| 687.5 | 690 | 690 |
| 688 | 690 | 690 |
| 690 | 690 | 690 |

With `nearest` and `up`, each interval and total is rounded independently. Two intervals of 687 mm display as 685 + 685 with `nearest` at 5 mm, while 1374 displays as 1375. With `balanced`, adjacent values are differences of rounded distances from the chain origin. This gives 685 + 690. Identical parts can have different labels. Baseline offsets stay independent. An interval that would display as zero retains its exact length. The sheet flags any residual discrepancy for complete chains. Geometry, source checks, coordinates, cut labels, weld lists and material quantities keep their own precision.

## Sheet books

```json
{
  "book": {"paper": "A3", "welds": ["W2", "W4"], "cover": true, "numbering": "sheet"},
  "reference_pipe_mm": 7600
}
```

Use the weld names printed in the full-line list. Each break must be an actual joint inside a leg, outside items and cut pieces. An elbow weld requires a known takeout. The tool rejects disconnected routes and cuts that leave a loop connected. It keeps a component on one sheet and reports the same weld and XYZ on both sides. Material positions must identify the same part across the entire line.

- `paper` defaults to landscape A3. A2, A1 and A0 are also available.
- Optional `count` sets a target number of sheets. The generator keeps any listed breaks and compares up to three layouts after placing annotations. It favours readable text, intact support chains and fewer crossings. Inspect `alternatives`, `support_breaks` and the paper coordinates `leaders_mm` and `extensions_mm` in the check report. This limited search does not guarantee an optimum.
- Use `--reuse-split prior/line_check.json` to repeat the previous boundaries and format. It checks the line title when available, weld names, sheet pairs and transition coordinates within 0.001 mm per axis. Recheck the contents of every sheet after a revision.
- `a0` additionally combines the overview and up to three detail panels into an A0 PDF with one overall bill of materials.
- `materials`: `"sheet"` (default) prints the parts of each sheet under a title that says so; `"first"` prints the list of the whole line on sheet 1 and a reference to it on the others.
- `numbering`: `"line"` (default) keeps one position per part through the line; `"sheet"` numbers the parts of every sheet 1, 2, 3. The list of the whole line and `*_parts.csv` then show both, `3/2` being position 2 on sheet 3. Weld and cut numbers always run through the line.
- `cover`: `true` puts a title sheet in front as sheet 1: line data from `info`, an index of the sheets and the list of the whole line.
- A list too long for its sheet goes on to sheet 1A, 1B and so on; the numbers of the other sheets stay. `"book": {}` allows this for a line on one sheet.
- `numbering: "sheet"` needs a list on every sheet, so it cannot be combined with `materials: "first"` or `a0`. Both settings need `specification: true`.
- `reference_pipe_mm` is an optional full-line comparison value. The validator reports a difference against known cuts without changing geometry or quantities.
- A leg may use `"support_span": ["weld", "node"]` for an independent support chain. Each limit can be `node` (leg endpoint), `face` (known elbow or tee takeout), `valve_center`, `flange_face`, `weld`, `transition` (existing continuation endpoint) or a station in mm from the leg start. The nearest bounding valve, flange or weld on that leg is used. Bounds must enclose all dimensioned supports. Baseline offsets use the first limit. When a sheet cuts this span, the new boundary becomes its local limit. Omit the field to follow straight runs through tees.

Run `iso_run.py line.json --split W2 W4 -o out` or use `--auto-sheets 3`. Use both to pin specific breaks. CLI break settings replace JSON break settings. The combined PDF has bookmarks, and each sheet has its own JSON, DXF, PDF, PNG and applicable CSVs. Global weld and cut rows carry their sheet numbers. The check JSON preserves the original read dimensions and shows transitions, warnings and per-sheet layout results. Inspect crowded labels and pipe crossings separately from text collisions. Use a different output folder for each variant.

For an overview use `--overview --paper A2`. For the [worked example](../../../examples/books/header.json) use `iso_run.py examples/books/header.json -o out/demo`.


## Title block and own sheet

```json
{
  "info": {"number": "100-WS-1501", "fluid": "Water", "project": "Training", "drawn": "A. Smith", "date": "01.27"},
  "template": {"first": "stamp-first.dxf", "next": "stamp-next.dxf"}
}
```

`template` puts the user's frame, title block and tables under the drawing. A single file name serves all sheets; `first`, `next` and `cover` name separate ones. Paths count from the folder of iso.json. Worked example: [title-sheet.json](../../../examples/books/title-sheet.json).

Ask for a DXF (a DWG must be saved as DXF), drawn 1:1 in mm. The sheet may stand in the model or in a layout tab. The size of the paper is read from it. Look at what was understood before issuing a book:

```bash
python iso_template.py stamp.dxf -o check.png
```

- The drawing goes inside the innermost frame and keeps clear of everything drawn there, such as the title block. To decide yourself, draw rectangles on the layers `ISO_AREA` (where the drawing may go), `ISO_RESERVED` (places to keep clear) and `ISO_BILL` (the parts list and the cut table). They are not printed.
- Fields: write `{number}` in any text, or use a block attribute with the tag `NUMBER`. Every name in `info` works, also your own ones. The program adds `title`, `sheet`, `sheets`, `format`, `dn` and `source`. A long value is narrowed to its cell; one that still does not fit is reported.
- For attributes with other names: `"template": {"file": "stamp.dxf", "attributes": {"DWG_NO": "number"}}`. The object form also takes `size`, `area`, `bill`, `reserved` and `fields` (`name`, `at`, `height`, `width`, `align`) in mm from the lower left corner, for a file that cannot be changed.
- A field without a value stays empty. Do not invent names, dates or approvals.

## Marks

- Pipe that runs along no axis gets hatched right triangles with the offset along each axis; without them NE and U look the same on paper. An offset that would lie on the pipe is written as `UP 900`. `"skew": "none"` turns them off.
- `"field_welds": ["W3", "W7"]` marks field welds with a crossed dot, a note and a column in the weld list. All others count as shop welds. Take them from the source or from the user.
- `slope` on the line: `decimal` (default, `i=0.003`), `percent`, `ratio` or `none`.
- `crossing`: `rear` (default) interrupts the pipe behind, `none` draws both through.

## Shared crossbeams

Run the [three-line project](../../../examples/books/traverse.json) through `iso_run.py`. Its root contains `lang`, `traverses` and `lines`. Each line is a connected iso.json with a unique string `id`, at least one world point in `points` and its own optional `book`. Use the same XYZ frame in mm, with Z up. The optional CLI `--paper` overrides paper size across the set.

- Give each traverse a unique string `id`, `axis` as the two top centreline endpoints A and B in world coordinates and a single list of `members`. Each member has a distinct `pos`, description in `text` and a positive integer `qty`. Optional STEP `member_ids` identify individual steel occurrences.
- At each bearing add `traverse_id` and the actual outside diameter `od` to a normal support item. Prefer an explicit `support_id` for revisions. Only assign `pos` for local hardware. A bare shared contact has no local billable part. Identify the contact by line ID and support ID together.
- Use at least two participating lines per frame. Direct bearing assumes horizontal pipes perpendicular to the horizontal beam. The bottom of the pipe must meet its top axis within 0.5 mm. Pipe-axis coordinates include model offsets. The common sheet dimensions run from A to B, independent of line direction and local dimension settings.
- The project PDF begins with one cross-section per traverse. The sheet column in `*_contacts.csv` refers to the local line sheet. `*_steel.csv` contains one row per position per traverse. Check `*_check.json` for geometry, source references, warnings and drawing conflicts.
