"""The crash grid (crash_grid.py): every crash point x every payment, real code and mutants.

The full grid (7 codes x 24 cells) is marked slow: run it with `--run-slow` (CI does).
The fast tests check the mutant patches and one cell each of the real code and M1.
"""

import py_compile

import pytest

import crash_grid
from crash_grid import MUTANTS, POINTS, PatchError, apply_patch, build_mutant, run_grid

ROOT = crash_grid.ROOT


@pytest.mark.parametrize("mutant", MUTANTS, ids=[m.key for m in MUTANTS])
def test_each_mutant_patch_applies_exactly_once(mutant, tmp_path):
    original = (ROOT / mutant.file).read_text()
    for old, _ in mutant.patches:
        assert original.count(old) == 1

    code = build_mutant(mutant, tmp_path / "code")

    patched = (code / mutant.file).read_text()
    assert patched != original
    assert f"MUTANT {mutant.key}" in patched
    py_compile.compile(str(code / mutant.file), doraise=True)
    for name in crash_grid.CORE_FILES:
        if name != mutant.file:
            assert (code / name).read_text() == (ROOT / name).read_text()
    # The originals are never written to.
    assert (ROOT / mutant.file).read_text() == original


def test_patch_refuses_a_missing_or_repeated_target():
    with pytest.raises(PatchError, match="found it 0 times"):
        apply_patch("a = 1\n", "b = 2\n", "b = 3\n")
    with pytest.raises(PatchError, match="found it 2 times"):
        apply_patch("a = 1\na = 1\n", "a = 1\n", "a = 2\n")


def test_one_window_c_cell_passes_on_real_code_and_catches_m1():
    report = run_grid(keys={"real", "M1"}, points=("after_effect",), steps=[3])

    real, m1 = report["codes"]
    assert [c["result"] for c in real["cells"]] == ["PASS"]
    assert [c["result"] for c in m1["cells"]] == ["DUP"]
    assert m1["cells"][0]["details"] == ["payment 3: 2 requests recorded"]


@pytest.fixture(scope="module")
def grid():
    return run_grid()


def results(grid, key):
    code = next(c for c in grid["codes"] if c["key"] == key)
    return {(c["point"], c["step"]): c["result"] for c in code["cells"]}


@pytest.mark.slow
def test_real_code_passes_all_24_cells(grid):
    cells = results(grid, "real")
    assert len(cells) == 24
    assert set(cells.values()) == {"PASS"}


@pytest.mark.slow
@pytest.mark.parametrize("key", [m.key for m in MUTANTS])
def test_every_mutant_is_caught_by_some_cell(grid, key):
    assert any(r != "PASS" for r in results(grid, key).values())


@pytest.mark.slow
@pytest.mark.parametrize("key", ["M1", "M2"])
def test_m1_and_m2_are_caught_only_in_window_c_on_every_payment(grid, key):
    cells = results(grid, key)
    for (point, step), result in cells.items():
        if point == "after_effect":
            assert result == "DUP", (point, step)
        else:
            assert result == "PASS", (point, step)


@pytest.mark.slow
def test_grid_passes_its_own_check_and_renders(grid):
    assert crash_grid.ok(grid)
    text = crash_grid.render(grid)
    assert "real: guarantee held in 24/24 cells" in text
    assert len([p for p in POINTS if p in text]) == 4
