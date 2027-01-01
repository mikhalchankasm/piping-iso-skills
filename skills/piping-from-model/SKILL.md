---
name: piping-from-model
description: Converts a STEP model or a PCF file of a pipe line into iso.json for the piping-isometric skill and exports PCF back. Use when a piping isometric should be made from a 3D model, a STEP/STP file, or a PCF exported from a plant design system. Also for Russian requests - изометрия из модели, изометрия из STEP, изометрия из PCF.
---

# Isometric from a model

Scripts are in `../piping-isometric/scripts/`.

**If the model lives in a plant design system, ask for a PCF first.** It carries bores, component types and tags; STEP carries only shapes and names.

## PCF
```
python from_pcf.py line.pcf -o line.json
python iso_run.py line.json -o out
```
Read the warnings: unknown components are drawn as boxes. Coordinates may be in `MM`, `MM-HUNDREDTHS` or `INCH`, bores in `MM`, `INCH` or `INCH-SIXTEENTH`; inch bores become DN. Any other unit stops the conversion: ask for a new export, do not guess the scale. Materials are read from `ITEM-CODE` or from `MATERIAL-IDENTIFIER` with the `MATERIALS` section.

- Numeric identifiers up to 999 stay as position numbers, all other materials are numbered in order. One pipe code in two sizes gets two positions.
- `GASKET` and `BOLT` go to the flange of their joint, or to a mark where there is no flange. The number and size of bolts come only from the file. Several `BOLT` records at one joint become one set with a warning: check that row of the parts list.
- Not read, but reported when the file has them: insulation, tracing, `WELD` records. Not read and not reported: shop or field category, spool numbers. Ask for them if the drawing needs them.

## STEP
Needs a CAD kernel once: `pip install -r <piping-isometric>/requirements-step.txt`.

```
python from_step.py model.step --list                      # what each part was taken for
python from_step.py model.step -o line.json --under "LINE 1001" --as "KV-7=valve:ball" --start 0,0,1200
python iso_run.py line.json -o out
```

1. `--list` first. Parts are recognised by name, then by shape; `by shape` deserves a second look, `?` needs `--as "NAME=TYPE[:KIND]"`.
2. Select one connected line with `--under` or `--occurrences`. For multiple lines on shared steel use the manifest below.
3. After conversion read the warnings. *Separate pieces of pipe* means a part between two pipes was missed: find it in `--list` and name it with `--as`. Do not draw a line that fell apart.
4. Compare with the model: number of elbows and tees, overall lengths, the ends.
5. Complete `iso.json` by hand where the model is silent: line number in `title`, continuations in `ends`, flow, positions.

Limits: the sizes come from outside diameters; fillet welds, threads and slopes are not recognised; an eccentric reducer is straightened and labelled with its offset; elbows must be exact tori (faceted or meshed models do not work - get a PCF or read a drawing instead).

## Shared crossbeam in STEP

Run `from_step.py model.step --traverses manifest.json -o rack.json`, then `iso_run.py rack.json -o out`. Use the same `--under` scope as for `--list`. Give each line an `id`, disjoint `occurrences` and an optional XYZ `start`. For each traverse provide the top axis and steel schedule as in [the project format](../piping-isometric/references/iso-json.md), plus `member_ids` from the same listing. Use `lines` on a traverse to select participating line IDs, defaulting to all. Confirm one finite tangent contact per participating line and frame, and review the restraint separately. The [worked example](../../docs/traverses.ru.md) includes a manifest.

## Out to PCF
```
python to_pcf.py line.json --dn 100 -o line.pcf
```
Elbow sizes come from `elbow` or `nodes.X.size`. Without them 1.5 D is assumed and marked, unless you state the radius with `--elbow-r`; reducers need `"dn": [large, small]`. A position becomes the `MATERIAL-IDENTIFIER` of its parts, and `materials` become the `MATERIALS` section; the description is repeated at every part as `ITEM-DESCRIPTION`. Joints are written as `GASKET` and `BOLT`, capped ends as `CAP`.

PCF wants a gasket thickness, the size and number of bolts and a cap length. Where `iso.json` does not give them (`gasket` on the flange, `bolts` in the material, `len` of the cap), the script says so, writes both gasket faces at one point, makes the cap 0.1 mm long and leaves the bolt fields out. A part without `len`, such as an orifice plate given only by its place, is left out and named. Pass these warnings on. AutoCAD Plant 3D 2027 (command `PLANTPCFTOPIPE`) placed the pipes of seven of eight test files correctly. At an eccentric reducer its import stops with `eNullObjectId`, in a changed Autodesk sample as well: tell the user, do not write the reducer as concentric. It made no gaskets or bolts from our records. Have the receiving program check the file.

PCF has no way to say that a length is a guess. The script lists such lengths as warnings and marks the parts with `COMPONENT-ATTRIBUTE7 ISO-APPROXIMATE=`, which `from_pcf.py` reads back. Other programs ignore the mark, so tell the user which lengths to confirm.

Check each reducer's `big` end against the direction of its leg. Compare DN at both ends of the leg, at supports and on individual cuts. Threaded valves with two SC ends use `ends: threaded`. Check each mixed valve end separately. Verify unequal fitting takeouts and eccentric offsets against physical port coordinates before re-export. Keep the source SKEY when supplied. A mixed valve without an SKEY carries its kind in a custom attribute for local round trips. Verify the symbol in the receiving program.

## Saved Navis Helper export

Keep Navis Helper separate from the drawing engine. With the intended model active, export a bounded subtree via `export_subtree_bounding_boxes`. Verify the document, frame, units in mm, scope, row count and any skipped or truncated results. Keep the CSV and source references local.

Run `python from_navis.py bounds.csv selection.json -o line.json` from the scripts folder. The selection identifies the intended occurrences by exact `source_file` and `path`. For each occurrence supply confirmed model coordinates from properties, engineering data or a matched STEP model. Keep the source of those coordinates with each record. The example below describes a single straight pipe in a matching CSV.

```json
{
  "document": "Demo.nwd", "frame": "XYZ Z-up", "units": "mm", "title": "Demo",
  "components": [
    {"source_file": "Plant", "path": "Main / tube", "source": "confirmed connectors",
     "geometry": {"type": "pipe", "dn": 32, "p": [0,0,0], "q": [1000,0,0]}}
  ]
}
```

Use `p` and `q` for ports, `c` for elbow and tee centre, `b` for a tee branch port. A support needs `c` at the pipe axis. Bounds alone are insufficient for a route. The adapter checks identities and bounds and reports missing or ambiguous geometry. The CSV contains no independent proof of coordinate frame. Confirm registration before mixing exports. Always review the result against a trusted source before adding drawing options.

### Property-based ports

Use `from_navis.py bounds.csv selection.json --properties snapshot.json -o line.json` when verified world coordinates are present on the selected occurrences. Save the complete `results` array and `partial` flag from `item_properties_by_handle` with the same `document` and `frame` as the selection. Remove runtime handles. Resolve every item by `sourceFile` and `path`. A truncated response or ambiguous field requires a narrower export.

In the selection, give each mapped component its type in `geometry` and omit the mapped coordinates. Here is a fictitious top-level field for properties in metres and nominal size in mm.

```json
{
  "property_map": {
    "pipe": {"category": "Ports", "mm_per_unit": 1000,
             "p": ["StartX", "StartY", "StartZ"], "q": ["EndX", "EndY", "EndZ"], "dn": "DN"}
  }
}
```

Use exact category and property names (display or internal). Add `c` for an elbow or tee centre and `b` for a tee branch. Confirm the numeric units and world frame independently. Instance translation, rotation and bounding boxes do not specify ports.

## Review of occurrences and exchanges

STEP import records assembly ancestry and occurrence IDs in `source_items`. Use `--list` and then `--occurrences 2 3 5` to keep specific occurrences from the same file and `--under` scope. Recheck IDs after any revision. The converter reports nominal pipe lengths that differ from the measured length by more than 0.5 mm. Inspect warnings about overlapping flat flanges. It treats an overlaid flange at a pipe end as a slip-on candidate and retains the pipe cut. Confirm its joint with the engineer.

The converter groups touching structural profiles under the same parent path. Use `--as "Profile name=structure"` for unrecognised profiles. A unique contact with the trimmed bearing face may be off-centre. The contact midpoint defines the axis. Check the reported member IDs, pipe ID and restraint. Multiple candidate contacts are reported and omitted. Enter reviewed material positions separately. A repeated position in one support's list counts multiple identical parts at that axis.

On PCF exchange the local attributes `COMPONENT-ATTRIBUTE8 ISO-SUPPORT-ID=...` and `COMPONENT-ATTRIBUTE10 ISO-SUPPORT-KIND=...` carry the support ID and kind. Other readers may ignore them. Verify ports, bore, direction in model coordinates and cut lengths after a round trip. Local station values may reverse when the walk starts at the opposite end.
