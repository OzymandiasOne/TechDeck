"""922 FormingFinder v1.8.0 - the PO comes off the Pallet & Rod Organizer first.

Anthony, 2026-12-14: "the team is going to focus on updating the Pallet and Rod
Organizer when there are discrepancies. We do still want to fall back to the
other in case though." So the organizer's 'PO Info Drop' is read first and the
QF-QU-09 REV C's 'PO' only when the organizer is missing or gives no rows - the
same rule as 922 LST Organizer v3.4.0.

The organizer keeps the same PO columns, but its material sheet is 'Source
Material Info' keyed by 'Material ID', so a reader keyed to the QF-QU-09's
names loses every description - and with them the plate-vs-rod pick that
decides which kit row 922 Kitting stamps FORMED.
"""

import importlib.util
from pathlib import Path

import openpyxl
import pytest

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"

PLATE = "262028653-50"      # OSS 0.625 THK - a plate
ROD = "262028653-48"        # OSS 0.625 OD ASTM A36 - a rod
TUBE_STD2 = "218019941"
TUBE_OVER = "218026338"


@pytest.fixture(scope="module")
def ff():
    spec = importlib.util.spec_from_file_location(
        "ff_po_source", PLUGINS / "922_formingfinder" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _quiet(*_a, **_k):
    pass


def _organizer(doc, batch, rows, materials=()):
    """A workbook laid out like 'PO H{n} Pallet & Rod Organizer.xlsx' - the
    real header row of batches 520-530, on row 5."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PO Info Drop"
    for _ in range(4):
        ws.append([])
    ws.append(["P.O ITEM", "QTY", "BATCH#", "ORDER", "PPN", "DYPN", "NOTES",
               "SOURCE MATERIAL", "DUE DATE", "Hours", "NEED DATE",
               "Date to Offload", "Base Material", "Source Check",
               "Filtered For Rods"])
    for order, ppn, dypn, serial, notes in rows:
        ws.append([None, 1, batch, order, ppn, dypn, notes, serial])
    mat = wb.create_sheet("Source Material Info")
    mat.append(["Material ", "Material 2", "Material ID", "Weight/FT",
                "Quanity", "Part Description", "SCRIBE DESCRIPTION "])
    for serial, part_desc, scribe in materials:
        mat.append([serial, None, serial, None, 1, part_desc, scribe])
    wb.create_sheet("Bent Plates")
    p = doc / f"PO H{batch} Pallet & Rod Organizer.xlsx"
    wb.save(p)
    return p


def _qf_qu(doc, batch, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PO"
    for _ in range(4):
        ws.append([])
    ws.append(["P.O ITEM", "QTY", "BATCH#", "ORDER", "PPN", "DYPN", "NOTES",
               "SOURCE MATERIAL"])
    for order, ppn, dypn, serial, notes in rows:
        ws.append([None, 1, batch, order, ppn, dypn, notes, serial])
    p = doc / f"PO H{batch} QF-QU-09 REV C.xlsx"
    wb.save(p)
    return p


ROWS = [("FK389013", "H5222366-H27", "H5222366-H27-2", PLATE, None)]


def test_the_organizer_is_read_first(ff, tmp_path):
    _qf_qu(tmp_path, "530", ROWS)
    _organizer(tmp_path, "530", ROWS)
    seen = []
    path, rows, _descs = ff._read_batch_po(tmp_path, "530", seen.append)
    assert path.name == "PO H530 Pallet & Rod Organizer.xlsx"
    assert rows[0]["DYPN"] == "H5222366-H27-2"
    assert not any("NOTE" in s for s in seen)


def test_the_qf_qu_is_the_fallback_when_there_is_no_organizer(ff, tmp_path):
    _qf_qu(tmp_path, "530", ROWS)
    seen = []
    path, rows, _descs = ff._read_batch_po(tmp_path, "530", seen.append)
    assert path.name == "PO H530 QF-QU-09 REV C.xlsx"
    assert rows and any("not the Pallet & Rod Organizer" in s for s in seen)


def test_an_organizer_with_no_po_rows_falls_back_and_says_so(ff, tmp_path):
    _organizer(tmp_path, "530", [])            # the template, never pasted
    _qf_qu(tmp_path, "530", ROWS)
    seen = []
    path, rows, _descs = ff._read_batch_po(tmp_path, "530", seen.append)
    assert path.name == "PO H530 QF-QU-09 REV C.xlsx"
    assert any("no PO rows in PO H530 Pallet & Rod Organizer" in s
               for s in seen)


def test_neither_workbook_is_no_po(ff, tmp_path):
    assert ff._read_batch_po(tmp_path, "530", _quiet) == (None, [], {})


def test_the_organizers_descriptions_are_read(ff, tmp_path):
    """'Source Material Info', keyed by 'Material ID'. Without them a
    dual-material part's plate-vs-rod pick has nothing to go on."""
    _organizer(tmp_path, "530", ROWS, [
        (PLATE, "0.625 THK X 6.00 X 4.00 Length", "OSS 0.625 THK"),
        (ROD, "0.625 OD X 24.00 Length", "OSS 0.625 OD ASTM A36")])
    _path, _rows, descs = ff._read_batch_po(tmp_path, "530", _quiet)
    assert ff._material_kind(descs[PLATE.casefold()]) == "plate"
    assert ff._material_kind(descs[ROD.casefold()]) == "rod"


def test_a_dual_material_part_picks_the_plate_off_the_organizer(ff, tmp_path):
    """Batch 485's case (one DYPN, a plate row and a rod row, no BEND note),
    read off the organizer: the plate is the formed part."""
    rows = [("BM341085", "H7441366-H417", "H7441366-H417-3", ROD, None),
            ("BM341085", "H7441366-H417", "H7441366-H417-3", PLATE, None)]
    _organizer(tmp_path, "530", rows, [
        (PLATE, "0.625 THK X 6.00 X 4.00 Length", "OSS 0.625 THK"),
        (ROD, "0.625 OD X 24.00 Length", "OSS 0.625 OD ASTM A36")])
    path, po_rows, descs = ff._read_batch_po(tmp_path, "530", _quiet)
    lookup = ff._load_po_lookup(path, _quiet, po_rows, descs)
    chosen = lookup[("bm341085", "h7441366-h417-3")]
    assert ff._serial(chosen["SOURCE MATERIAL"]) == PLATE


def test_a_correction_made_on_the_organizer_wins(ff, tmp_path):
    """Batch 524: the QF-QU-09 still files order BK623307 as R6511264-H15; the
    team corrected the organizer to H1, which is what the drawings say."""
    _qf_qu(tmp_path, "524", [
        ("BK623307", "R6511264-H15", "R6511264-H15-2", PLATE, None)])
    _organizer(tmp_path, "524", [
        ("BK623307", "R6511264-H1", "R6511264-H1-2", PLATE, None)])
    path, po_rows, descs = ff._read_batch_po(tmp_path, "524", _quiet)
    lookup = ff._load_po_lookup(path, _quiet, po_rows, descs)
    assert ("bk623307", "r6511264-h1-2") in lookup
    assert ("bk623307", "r6511264-h15-2") not in lookup


# ── a formed part is never a rod: the organizer's line is missing ──────────

MOUNT_PLATE = "262028653-89"    # OSS 1.00 THK - Batch 522's mount plate
MOUNT_ROD = "262028653-90"      # OSS 0.75 OD ASTM A36
_MOUNT_MATS = [
    (MOUNT_PLATE, "1.00 THK X 11.60 X 6.50 Length", "OSS 1.00 THK"),
    (MOUNT_ROD, "0.75 OD X 24.00 Length", "OSS 0.75 OD ASTM A36"),
]
# The real Batch 522 lines for R7423162-H25. The drawings are -2 PLT F (the
# -89 plate) + -2 ROD and -3 PLT + -3 ROD; the organizer has -2 only as the
# rod, the QF-QU-09 has -2 only as the plate.
_B522_ORGANIZER = [
    ("BK566923", "R7423162-H25", "R7423162-H25-4A", "218012959", None),
    ("BK566923", "R7423162-H25", "R7423162-H25-3", MOUNT_PLATE, None),
    ("BK566923", "R7423162-H25", "R7423162-H25-3", MOUNT_ROD, None),
    ("BK566923", "R7423162-H25", "R7423162-H25-2", MOUNT_ROD, None),
]
_B522_QF_QU = [
    ("BK566923", "R7423162-H25", "R7423162-H25-3", MOUNT_ROD, None),
    ("BK566923", "R7423162-H25", "R7423162-H25-3", MOUNT_PLATE, None),
    ("BK566923", "R7423162-H25", "R7423162-H25-2", MOUNT_PLATE, None),
    ("BK566923", "R7423162-H25", "R7423162-H25-4A", "218012959", None),
]


def _qf_qu_with_materials(doc, batch, rows, materials):
    p = _qf_qu(doc, batch, rows)
    wb = openpyxl.load_workbook(p)
    sm = wb.create_sheet("SOURCE MATERIAL")
    sm.append(["Source Material", "Weight/FT", "Quanity", "Scribe Description",
               "Part Description"])
    for serial, part_desc, scribe in materials:
        sm.append([serial, None, 1, scribe, part_desc])
    wb.save(p)
    return p


def _sources(ff, doc, batch, log=_quiet):
    path, rows, descs = ff._read_batch_po(doc, batch, log)
    lookup = ff._load_po_lookup(path, log, rows, descs)
    return ff._PoSources(doc, batch, path, rows, descs, lookup, log)


def test_batch_522_the_organizers_rod_line_is_never_the_formed_part(ff, tmp_path):
    _organizer(tmp_path, "522", _B522_ORGANIZER, _MOUNT_MATS)
    _qf_qu_with_materials(tmp_path, "522", _B522_QF_QU, _MOUNT_MATS)
    seen = []
    pos = _sources(ff, tmp_path, "522", seen.append)
    meta, rod_line = ff._resolve_part("R7423162-H25-2", "BK566923", pos,
                                      seen.append)
    assert ff._serial(meta["SOURCE MATERIAL"]) == MOUNT_PLATE, \
        "the drawing's plate, never the rod"
    assert rod_line and MOUNT_ROD in rod_line and "rod" in rod_line
    assert any("WARNING" in s and "only as 262028653-90, a rod" in s for s in seen)
    assert any("from PO H522 QF-QU-09 REV C.xlsx" in s for s in seen)


def test_a_rod_only_part_on_both_workbooks_is_left_blank(ff, tmp_path):
    """Neither workbook has the plate: the PPN step may still find it, and
    when it cannot, the row stays blank for the user - never the rod."""
    rows = [("BK566923", "R7423162-H25", "R7423162-H25-2", MOUNT_ROD, None),
            ("BK566923", "R7423162-H25", "R7423162-H25-3", MOUNT_ROD, None)]
    _organizer(tmp_path, "522", rows, _MOUNT_MATS)
    _qf_qu_with_materials(tmp_path, "522", rows, _MOUNT_MATS)
    pos = _sources(ff, tmp_path, "522")
    meta, rod_line = ff._resolve_part("R7423162-H25-2", "BK566923", pos, _quiet)
    assert not meta.get("SOURCE MATERIAL")
    assert rod_line


def test_a_good_organizer_line_never_reads_the_fallback(ff, tmp_path, monkeypatch):
    _organizer(tmp_path, "522", _B522_QF_QU, _MOUNT_MATS)   # -2 = the plate
    pos = _sources(ff, tmp_path, "522")

    def _no_fallback(*_a, **_k):
        raise AssertionError("the fallback workbook was read")
    monkeypatch.setattr(ff, "_read_batch_po", _no_fallback)
    meta, rod_line = ff._resolve_part("R7423162-H25-2", "BK566923", pos, _quiet)
    assert ff._serial(meta["SOURCE MATERIAL"]) == MOUNT_PLATE
    assert rod_line is None


def test_a_part_missing_from_the_organizer_comes_off_the_qf_qu(ff, tmp_path):
    _organizer(tmp_path, "522", [
        ("BM378638", "R7653963-H9", "R7653963-H9-3", "262028653-11", None)])
    _qf_qu(tmp_path, "522", [
        ("BM378638", "R7653963-H9", "R7653963-H9-2", "262028653-11", "BEND")])
    pos = _sources(ff, tmp_path, "522")
    meta, rod_line = ff._resolve_part("R7653963-H9-2", "BM378638", pos, _quiet)
    assert ff._serial(meta["SOURCE MATERIAL"]) == "262028653-11"
    assert rod_line is None
