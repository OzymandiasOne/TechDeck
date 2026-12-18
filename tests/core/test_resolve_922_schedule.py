"""The 922 planning schedule was renamed on the share: 'EB 922 Schedule.xlsx'
became 'GDEB Schedule.xlsx' (2026-09-01). The three 911 apps that read it
(911 Setup, 911 Teams Cards, 911 Remove Ticket) hardcoded the old name, so
without a path typed into Settings they all reported "schedule not found".
The fix sat unshipped on a game branch until 0.8.14.

`sdk.resolve_922_schedule` is now the single home of the folder and both
names. These tests pin its order, and the gate at the bottom fails the build
if a plugin types either filename again."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from techdeck.core import plugin_sdk as sdk

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(sdk, "pilot_program_roots", lambda: [tmp_path])
    plan = tmp_path.joinpath(*sdk.SCHEDULE_DIR_REL)
    plan.mkdir(parents=True)
    return plan


def _touch(p: Path) -> Path:
    p.write_bytes(b"x")
    return p


def test_the_new_name_is_found(root):
    new = _touch(root / "GDEB Schedule.xlsx")
    assert sdk.resolve_922_schedule() == new


def test_the_new_name_wins_over_the_old_one(root):
    new = _touch(root / "GDEB Schedule.xlsx")
    _touch(root / "EB 922 Schedule.xlsx")
    assert sdk.resolve_922_schedule() == new


def test_the_old_name_still_works(root):
    old = _touch(root / "EB 922 Schedule.xlsx")
    assert sdk.resolve_922_schedule() == old


def test_a_copy_never_wins(root):
    _touch(root / "GDEB Schedule copy.xlsx")
    assert sdk.resolve_922_schedule() is None


def test_a_path_saved_before_the_rename_heals_itself(root):
    new = _touch(root / "GDEB Schedule.xlsx")
    stale = str(root / "EB 922 Schedule.xlsx")      # what Settings still holds
    assert sdk.resolve_922_schedule(stale) == new


def test_a_path_that_exists_wins(root, tmp_path):
    _touch(root / "GDEB Schedule.xlsx")
    mine = _touch(tmp_path / "my schedule.xlsx")
    assert sdk.resolve_922_schedule(str(mine)) == mine


def test_nothing_there_is_none(root):
    assert sdk.resolve_922_schedule() is None


def _string_literals(path: Path):
    """Every str constant in the module that is not a docstring."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(
                    getattr(body[0], "value", None), ast.Constant):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in docstrings):
            yield node.lineno, node.value


def test_no_plugin_types_the_schedule_filename():
    """Gate: the filename lives in sdk.SCHEDULE_FILENAMES only. A plugin
    that types it misses the next rename the way all three 911 apps missed
    this one."""
    hits = []
    for py in sorted((REPO / "plugins").glob("*/*.py")):
        for line, text in _string_literals(py):
            if text.strip().lower().endswith("schedule.xlsx"):
                hits.append(f"{py.relative_to(REPO)}:{line}: {text!r}")
    assert not hits, (
        "these plugins type the 922 schedule's filename; find it with "
        "sdk.resolve_922_schedule(override) instead:\n  " + "\n  ".join(hits))
