"""The examples come out as accepted. After a wanted change look at the sheets, then run: python tests/golden.py --update"""
import copy

import pytest

import golden


@pytest.mark.parametrize("name", golden.EXAMPLES)
def test_sheets_of_the_examples(name):
    diff = golden.differences(golden.load(name), golden.snapshot(name))
    assert not diff, "\n".join(diff)


def test_every_snapshot_has_an_example():
    assert {f.stem for f in golden.STORE.glob("*.json")} == set(golden.EXAMPLES)


def swap_rows(s):
    run = next(r for r in s["dimensions"] if len(r) > 1)
    run[0], run[1] = run[1], run[0]


@pytest.mark.parametrize("change, message", [
    (swap_rows, "dimensions new"),
    (lambda s: s["dimensions"][0][0][2].__setitem__(0, "999"), "999"),
    (lambda s: s["welds"].pop(), "weld dot gone"),
    (lambda s: s["welds"][0].__setitem__(0, s["welds"][0][0] + 2), "weld dot moved 2.0 mm"),
    (lambda s: s["texts"][0].__setitem__(1, "?"), "text new: ISO"),
])
def test_a_change_is_seen(change, message):
    old = golden.load("sketch-spec-ru")
    new = copy.deepcopy(old)
    change(new["sheets"]["sketch-spec-ru"])
    assert any(message in line for line in golden.differences(old, new))
    assert not golden.differences(old, old)
