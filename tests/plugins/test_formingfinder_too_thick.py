"""922 FormingFinder v1.9.0 - a plate 1" or thicker is never formed.

Relayed 2026-12-18: "we can only form plates under 1" but sometimes they still
put it on the po." Anthony: those are sent to us in error, so they stay on Bent
Plates grouped at the bottom with ERROR on each line, their drawings go into
`_Problem Drawings.pdf` instead of the forming binder, and 922 Kitting ignores
them. Plates only - a formed flat bar is never held back.

Batches 511-530 had four: 512 H6454666-H1-2 and 520 R7212590-H8-2
(262028653-92, OSS 1.00 THK), and the 522/523 -89 plates.
"""

import importlib.util
import threading
from pathlib import Path

import fitz
import openpyxl
import pytest

from techdeck.core import plugin_sdk as sdk

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"

THIN = ("262028653-50", "OSS 0.625 THK / 0.625 THK X 9.60 X 6.60 Length")
THICK = ("262028653-92", "OSS 1.00 THK / 1.00 THK X 11.50 X 9.75 Length")
BAR = ("EB218099999", "OSS 1.0 THK / 1.0 Width X 1.0 THK")


@pytest.fixture(scope="module")
def ff():
    spec = importlib.util.spec_from_file_location(
        "ff_too_thick", PLUGINS / "922_formingfinder" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def kit():
    spec = importlib.util.spec_from_file_location(
        "kit_too_thick", PLUGINS / "922_kitting" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- reading the thickness ---------------------------------------------------

@pytest.mark.parametrize("desc, thk", [
    ("OSS 1.00 THK / 1.00 THK X 11.50 X 9.75 Length", "1.00"),
    ("OSS 0.50 THK / 0.50 THK X 10.60 X 4.25 Length", "0.50"),
    ("0SS .625 THK / 0.625THK2.0W THK", ".625"),
    ("0.625THK1.5W THK / 0.625THK1.5W THK", "0.625"),
    ("OSS 1.375 THK / 1.375 THK X 11.60 X 11.40 Length", "1.375"),
    ("OSS 1.0 THK ASTM A36 / 1 X 1 X 1.0 THK", "1.0"),
    ("OSS 0.75 THK / 2.0 Width X 0.75 THK", "0.75"),
    ("OSS 0.625 OD ASTM A36", None),
    ("", None),
])
def test_the_thickness_is_the_number_written_against_thk(ff, desc, thk):
    assert ff._plate_thickness(desc) == thk


def test_a_plate_1_inch_or_thicker_is_an_error(ff):
    assert ff._too_thick("H2-2 PLT F.pdf", THICK[1]) == "ERROR - 1.00 THK"
    assert ff._too_thick("H2-2 PLT F.pdf",
                         "OSS 1.375 THK / 1.375 THK X 11.60") == "ERROR - 1.375 THK"


def test_a_plate_under_1_inch_is_formed(ff):
    assert ff._too_thick("H1-2 PLT F.pdf", THIN[1]) is None
    assert ff._too_thick("H1-2 PLT F.pdf", "OSS 0.99 THK") is None


def test_a_flat_bar_is_never_held_back(ff):
    # Only plate was asked for (Anthony, 2026-12-18: plates only).
    assert ff._too_thick("H3-2 BAR F.pdf", BAR[1]) is None
    assert ff._too_thick("H3-2 PLT F.pdf", "OSS 1.0 FLAT BAR") is None


def test_no_thickness_is_not_an_error(ff):
    assert ff._too_thick("H1-2 PLT F.pdf", "") is None


# Code review, 0.8.14: a fraction read only as its last number ('3/4 THK' -> 4),
# and a FLAT BAR described with THK, both came out as ERROR.
@pytest.mark.parametrize("desc, written, inches", [
    ("OSS 3/4 THK X 6 X 10", "3/4", 0.75),
    ('OSS 1/2" THK', "1/2", 0.5),
    ("OSS 1-1/4 THK", "1-1/4", 1.25),
    ("OSS 1 1/2 THK", "1 1/2", 1.5),
])
def test_a_fraction_is_read_as_a_fraction(ff, desc, written, inches):
    assert ff._plate_thickness(desc) == written
    assert ff._thk_inches(written) == inches


def test_a_fraction_under_1_inch_is_formed_and_over_is_held_back(ff):
    assert ff._too_thick("H1-2 PLT F.pdf", "OSS 3/4 THK X 6 X 10") is None
    assert ff._too_thick("H1-2 PLT F.pdf", "OSS 1-1/4 THK") == "ERROR - 1-1/4 THK"


def test_a_flat_bar_described_with_thk_is_never_held_back(ff):
    # _material_kind calls THK + FLAT BAR a plate; the bar test must not.
    assert ff._material_kind("FLAT BAR 1.00THK2.0W THK") == "plate"
    assert ff._too_thick("H3-2 PLT F.pdf", "FLAT BAR 1.00THK2.0W THK") is None


# --- the shared ERROR word ---------------------------------------------------

@pytest.mark.parametrize("note, is_error", [
    ("ERROR - 1.00 THK", True),
    ("error", True),
    ("H22-3 BEND", False),
    ("TERRORS", False),
    (None, False),
    ("", False),
])
def test_bent_plates_error(note, is_error):
    assert sdk.bent_plates_error(note) is is_error


# --- the run, end to end -----------------------------------------------------

def _pdf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()


def _pages(path: Path) -> list[str]:
    doc = fitz.open(str(path))
    try:
        return [p.get_text().strip() for p in doc]
    finally:
        doc.close()


def _batch(tmp_path: Path, thick_desc: str = THICK[1]) -> Path:
    """Batch 900: a thin plate, a 1.00 THK plate and a 1.0 THK flat bar, each
    in its own order folder, and an organizer with PO Info Drop, Source
    Material Info and an empty Bent Plates sheet."""
    batch = tmp_path / "Batch 900"
    doc = batch / "Batch 900 - Documentation"
    doc.mkdir(parents=True)
    parts = [("FA000001", "H1111111-H1", "H1111111-H1-2", THIN[0], "PLT F"),
             ("FA000002", "H2222222-H2", "H2222222-H2-2", THICK[0], "PLT F"),
             ("FA000003", "H3333333-H3", "H3333333-H3-2", BAR[0], "BAR F")]
    for order, ppn, dypn, _serial, kind in parts:
        _pdf(batch / f"{order}-{ppn}" / f"{dypn} {kind}.pdf", dypn)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PO Info Drop"
    for _ in range(4):
        ws.append([])
    ws.append(["P.O ITEM", "QTY", "BATCH#", "ORDER", "PPN", "DYPN", "NOTES",
               "SOURCE MATERIAL"])
    for order, ppn, dypn, serial, _kind in parts:
        ws.append([None, 1, 900, order, ppn, dypn, "BEND", serial])
    mat = wb.create_sheet("Source Material Info")
    mat.append(["Material ID", "Part Description", "SCRIBE DESCRIPTION"])
    for serial, desc in (THIN, (THICK[0], thick_desc), BAR):
        scribe, _, part = desc.partition(" / ")
        mat.append([serial, part, scribe])
    bent = wb.create_sheet("Bent Plates")
    bent.append(["BATCH 900: FORMED PARTS"])
    bent.append(["ORDER", "PPN", "DYPN", "SOURCE MATERIAL", "NOTES"])
    wb.save(doc / "PO H900 Pallet & Rod Organizer.xlsx")
    return batch


def _run(ff, monkeypatch, batch: Path):
    monkeypatch.setattr(sdk, "request_922_batch_folder",
                        lambda *_a, **_k: ("900", batch))
    monkeypatch.setattr(ff, "_export_list_pdf", lambda *_a, **_k: True)
    monkeypatch.setattr("builtins.input", lambda *_a: "y")
    lines: list[str] = []
    params = {"log": lines.append, "settings": {}, "console": None}
    ff.run(params, lambda *_a: None, threading.Event())
    return lines


def _bent_rows(batch: Path) -> list[tuple]:
    wb = openpyxl.load_workbook(
        batch / "Batch 900 - Documentation" / "PO H900 Pallet & Rod Organizer.xlsx")
    try:
        ws = wb["Bent Plates"]
        return [tuple(c.value for c in row[:5])
                for row in ws.iter_rows(min_row=3)
                if row[2].value]
    finally:
        wb.close()


def test_the_thick_plate_is_an_error_row_at_the_bottom(ff, tmp_path, monkeypatch):
    batch = _batch(tmp_path)
    _run(ff, monkeypatch, batch)
    rows = _bent_rows(batch)
    assert [r[2] for r in rows] == ["H1111111-H1-2", "H3333333-H3-2",
                                    "H2222222-H2-2"]
    assert rows[-1][3] == THICK[0]
    assert rows[-1][4] == "ERROR - 1.00 THK"
    assert all(not sdk.bent_plates_error(r[4]) for r in rows[:-1])


def test_the_error_note_is_red_and_the_rest_stay_purple(ff, tmp_path, monkeypatch):
    batch = _batch(tmp_path)
    _run(ff, monkeypatch, batch)
    wb = openpyxl.load_workbook(
        batch / "Batch 900 - Documentation" / "PO H900 Pallet & Rod Organizer.xlsx")
    try:
        ws = wb["Bent Plates"]
        colors = {row[2].value: row[4].font.color.rgb
                  for row in ws.iter_rows(min_row=3) if row[2].value}
    finally:
        wb.close()
    assert colors.pop("H2222222-H2-2") == ff.RED_HEX
    assert set(colors.values()) == {ff.PURPLE_HEX}


def test_the_thick_plate_goes_to_problem_drawings_not_the_binder(
        ff, tmp_path, monkeypatch):
    batch = _batch(tmp_path)
    forming = batch / "Batch 900 - Documentation" / "Forming 900"
    # An older run copied the thick plate into the folder with the rest.
    _pdf(forming / "H2222222-H2-2 PLT F.pdf", "old copy")
    _run(ff, monkeypatch, batch)

    assert _pages(forming / "Forming 900.pdf") == ["H1111111-H1-2",
                                                   "H3333333-H3-2"]
    assert _pages(forming / "_Problem Drawings.pdf") == ["H2222222-H2-2"]
    assert sorted(p.name for p in forming.glob("H*.pdf")) == [
        "H1111111-H1-2 PLT F.pdf", "H3333333-H3-2 BAR F.pdf"]


def test_a_rerun_with_no_thick_plate_removes_the_old_problem_binder(
        ff, tmp_path, monkeypatch):
    batch = _batch(tmp_path, thick_desc="OSS 0.75 THK / 0.75 THK X 11.50")
    forming = batch / "Batch 900 - Documentation" / "Forming 900"
    _pdf(forming / "_Problem Drawings.pdf", "from an earlier run")
    _run(ff, monkeypatch, batch)
    assert not (forming / "_Problem Drawings.pdf").exists()
    assert len(_pages(forming / "Forming 900.pdf")) == 3
    assert not any(sdk.bent_plates_error(r[4]) for r in _bent_rows(batch))


# --- 922 Kitting ignores the ERROR rows --------------------------------------

class _Cell:
    def __init__(self, value):
        self.Value = value


class _Count:
    def __init__(self, n):
        self.Count = n


class _UsedRange:
    def __init__(self, rows, cols):
        self.Rows, self.Columns = _Count(rows), _Count(cols)


class _BentSheet:
    """Bent Plates through COM: Cells(r, c).Value and UsedRange counts."""

    def __init__(self, rows):
        self._grid = {}
        for r, row in enumerate(rows, start=1):
            for c, v in enumerate(row, start=1):
                self._grid[(r, c)] = v
        self.UsedRange = _UsedRange(len(rows), 5)

    def Cells(self, r, c):
        return _Cell(self._grid.get((r, c)))


class _Book:
    def __init__(self, sheet):
        self._sheet = sheet

    def Worksheets(self, name):
        assert name == "Bent Plates"
        return self._sheet


def test_kitting_gives_an_error_row_no_formed_tag(kit):
    sheet = _BentSheet([
        ["BATCH 900: FORMED PARTS"],
        ["ORDER", "PPN", "DYPN", "SOURCE MATERIAL", "NOTES"],
        ["FA000001", "H1111111-H1", "H1111111-H1-2", THIN[0], "H1-2 BEND"],
        ["FA000002", "H2222222-H2", "H2222222-H2-2", THICK[0],
         "ERROR - 1.00 THK"],
    ])
    lines: list[str] = []
    bent = kit._collect_bent_plates(_Book(sheet), lines.append, {})
    assert bent == {"h1111111-h1-2": {THIN[0].casefold()}}
    assert any("H2222222-H2-2" in line and "ERROR" in line for line in lines)
