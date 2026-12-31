# For agents

This repository draws piping isometrics from any source. Read `skills/piping-isometric/SKILL.md` first; it points to the other two skills:

- `skills/read-piping-drawing/SKILL.md` - sketch, photo, drawing or words -> `iso.json`
- `skills/piping-from-model/SKILL.md` - STEP or PCF -> `iso.json`

Quick start: `pip install -r skills/piping-isometric/requirements.txt`, then `python skills/piping-isometric/scripts/iso_run.py examples/pump-discharge.json -o out`.

Put the user's files and results into `work/` (ignored by git) or into the user's own folder. Never commit client drawings, models or line lists.

Changing the code: run `python -m pytest -q`, then look at the PNG files of the examples; a passing test does not show an ugly sheet.

`tests/golden/` holds what the example sheets show: dimension rows from the pipe outwards, texts, weld dots, symbols, CSV lists. `python tests/golden.py` prints what has changed. If the change is wanted, look at the PNG files first, then accept it with `--update` and commit the new files with the code.
