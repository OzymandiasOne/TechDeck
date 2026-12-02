"""A PO NOTES cell is read for 'bend' through the SDK, never by a bare
substring test.

Batch 518 (2026-11-30): somebody typed 'BEND?' on two flat plates to ASK
whether they were bent. 922 FormingFinder and the Batch Auditor each tested
``'bend' in str(notes).lower()``, so the question read as an instruction - two
flat plates went into the forming binder and onto the Bent Plates sheet, the
sheet 922 Kitting stamps FORMED from. ``sdk.note_says_bend`` is the one place
that decides, so the apps cannot disagree about what counts.
"""
import re
from pathlib import Path

import pytest

from techdeck.core import plugin_sdk as sdk

ROOT = Path(__file__).resolve().parents[2]

# 'bend' in <something>   /   <something>.find('bend')   /   'bend' not in ...
_RAW_TEST = re.compile(r"""['"]bend['"]\s+(?:not\s+)?in\b|\.find\(\s*['"]bend['"]""",
                       re.IGNORECASE)


def _sources():
    yield from sorted((ROOT / "plugins").glob("*/run.py"))


def test_no_plugin_tests_a_note_for_bend_by_hand():
    offenders = []
    for path in _sources():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _RAW_TEST.search(line.split("#", 1)[0]):
                offenders.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not offenders, (
        "Read a PO note for 'bend' with sdk.note_says_bend(note) - a bare "
        "substring test takes 'BEND?' (a question) as a bend:\n  "
        + "\n  ".join(offenders))


@pytest.mark.parametrize("note, says, asks", [
    ("BEND", True, False),
    ("H17-2 BEND", True, False),
    ("bend", True, False),
    ("BEND?", False, True),
    ("H452-2 BEND ?", False, True),
    ("bend??", False, True),
    ("", False, False),
    (None, False, False),
    ("CHECK QTY?", False, False),
    ("WELD", False, False),
])
def test_note_says_bend(note, says, asks):
    assert sdk.note_says_bend(note) is says
    assert sdk.note_asks_bend(note) is asks
