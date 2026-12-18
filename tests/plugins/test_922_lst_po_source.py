"""Where the 922 LST Organizer takes its PO data from, and how it reads it (v3.4.0).

Built first on 2026-08-27 against the REAL Batch 489 Documentation folder, on a
side branch that never shipped; re-done on the current code 2026-12-14. Every
behaviour here fails SILENTLY - a tube quietly leaves the target list, or the
wrong one joins it - which is exactly what this app exists to catch:

1. The Pallet & Rod Organizer is read FIRST, the QF-QU-09 REV C only as the
   fallback. The organizer is kept up to date while the batch runs; the
   QF-QU-09 is a quote-time snapshot. Batch 524's QF-QU-09 still filed order
   BK623307 as R6511264-H15 while the drawings and the corrected organizer say
   H1, so the old read counted the other order's saw-cut tube as a missing
   laser tube.
2. A part built from several materials spans several PO rows (a tube plus its
   mount plates). Last-row-wins landed on the tube in the QF-QU-09's row order
   but NOT the organizer's: switching source dropped 15 of Batch 489's 59
   tubes. The TUBE row wins.
3. The batch-wide search reached REPEAT BATCHES, which hold earlier batches'
   PO workbooks (Batch 489 carries fourteen).
4. The order-folder workbook step is gone: that `.xlsx` is a stale copy of the
   whole batch PO, and with the organizer first it caught nothing on batches
   520-530.
"""

import importlib.util
from pathlib import Path

import pytest
from openpyxl import Workbook

from techdeck.core import plugin_sdk as sdk

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"

# Real serials.
TUBE_STD = "218019939"      # standard laser tube
TUBE_STD2 = "218019941"     # standard laser tube (2.0 X 2.0 X 0.188)
TUBE_OVER = "218026338"     # 3.5 X 3.5 X 0.375 - oversized, saw cut
PLATE = "262028653-50"      # 150LB mount plate - not a tube


@pytest.fixture(scope="module")
def lst922():
    spec = importlib.util.spec_from_file_location(
        "lst922_po_run", PLUGINS / "922_lst_organizer" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _quiet(*_a, **_k):
    pass


def _organizer(folder, rows, mat_rows=(), batch="489"):
    """A workbook shaped like 'PO H{n} Pallet & Rod Organizer.xlsx'."""
    wb = Workbook()
    ws = wb.active
    ws.title = "PO Info Drop"
    for _ in range(4):                       # the header sits on row 5
        ws.append([])
    ws.append(["P.O ITEM", "QTY", "BATCH#", "ORDER", "PPN", "DYPN",
               "NOTES", "SOURCE MATERIAL", "Base Material"])
    for order, dypn, serial in rows:
        ws.append([None, 1, None, order, None, dypn, None, serial, None])
    mat = wb.create_sheet("Source Material Info")
    mat.append(["Material ", "Material 2", "Material ID", "Weight/FT",
                "Quanity", "Part Description", "SCRIBE DESCRIPTION "])
    for serial, desc in mat_rows:
        mat.append([serial, None, serial, None, 1, desc, "OSS"])
    p = folder / f"PO H{batch} Pallet & Rod Organizer.xlsx"
    wb.save(p)
    return p


def _qf_qu(folder, rows, mat_rows=(), batch="489"):
    """A workbook shaped like 'PO H{n} QF-QU-09 REV C.xlsx'."""
    wb = Workbook()
    ws = wb.active
    ws.title = "PO"
    for _ in range(4):
        ws.append([])
    ws.append(["P.O ITEM", "QTY", "BATCH#", "ORDER", "PPN", "DYPN",
               "SOURCE MATERIAL"])
    for order, dypn, serial in rows:
        ws.append([None, 1, None, order, None, dypn, serial])
    mat = wb.create_sheet("SOURCE MATERIAL")
    mat.append(["Source Material", None, "Weight/FT", "Quanity",
                "Scribe Description", "Part Description"])
    for serial, desc in mat_rows:
        mat.append([serial, None, None, 1, "OSS", desc])
    p = folder / f"PO H{batch} QF-QU-09 REV C.xlsx"
    wb.save(p)
    return p


def _batch(tmp_path, batch="489"):
    doc = tmp_path / f"Batch {batch}" / f"Batch {batch} - Documentation"
    doc.mkdir(parents=True)
    return doc.parent, doc


# ── 1. organizer first, QF-QU-09 as the fallback ────────────────────────────

def test_the_organizer_is_tried_before_the_qf_qu(lst922, tmp_path):
    bp, doc = _batch(tmp_path)
    rows = [("FK389013", "H5222366-H27-2", TUBE_STD)]
    _qf_qu(doc, rows)
    _organizer(doc, rows)
    assert [p.name for p in lst922._po_candidates(bp, "489")] == [
        "PO H489 Pallet & Rod Organizer.xlsx", "PO H489 QF-QU-09 REV C.xlsx"]


def test_the_organizer_wins_on_batch_524(lst922, tmp_path):
    """Batch 524, the live disagreement: the QF-QU-09 files BOTH orders under
    R6511264-H15 (one serial each), the organizer was corrected to H1 for
    BK623307 - which is what its drawings are named."""
    bp, doc = _batch(tmp_path, "524")
    _qf_qu(doc, [("BK628794", "R6511264-H15-4A", TUBE_OVER),
                 ("BK623307", "R6511264-H15-4A", TUBE_STD2)], batch="524")
    _organizer(doc, [("BK628794", "R6511264-H15-4A", TUBE_OVER),
                     ("BK623307", "R6511264-H1-4A", TUBE_STD2)], batch="524")
    path, dmap, _ = lst922._read_batch_po(bp, "524", _quiet)
    assert "Organizer" in path.name
    assert dmap["R6511264-H1-4A"] == ("BK623307", TUBE_STD2)
    assert sdk.tube_class(dmap["R6511264-H15-4A"][1]) == "oversized"

    # so a file named after the drawing files as an exact match, and the
    # saw-cut H15 tube is not on the "missing laser tubes" list
    pulled, expected, _ = lst922._resolve(
        [("BK623307-R6511264-H15", tmp_path / "R6511264-H1-4A-STEP.lst")],
        dmap, {}, _quiet)
    assert pulled[0].how == "exact"
    missing = [d for d, v in expected.items()
               if v[2] == "standard" and d not in {p.part for p in pulled}]
    assert missing == []


def test_an_unreadable_organizer_falls_back_and_says_so(lst922, tmp_path):
    bp, doc = _batch(tmp_path)
    rows = [("FK389013", "H5222366-H27-2", TUBE_STD)]
    org = Workbook()
    org.active.title = "PO Info Drop"        # the sheet, but no header row
    org.save(doc / "PO H489 Pallet & Rod Organizer.xlsx")
    _qf_qu(doc, rows)
    seen = []
    path, dmap, _ = lst922._read_batch_po(bp, "489", seen.append)
    assert path.name == "PO H489 QF-QU-09 REV C.xlsx"
    assert any("could not read PO H489 Pallet & Rod Organizer" in s
               for s in seen)
    assert any("not the Pallet & Rod Organizer" in s for s in seen)
    assert dmap["H5222366-H27-2"] == ("FK389013", TUBE_STD)


def test_an_organizer_with_no_rows_yet_falls_back(lst922, tmp_path):
    """Code review, 0.8.14: headers but nothing pasted reads fine and gives
    no rows; it must not stand in for a full QF-QU-09."""
    bp, doc = _batch(tmp_path)
    rows = [("FK389013", "H5222366-H27-2", TUBE_STD)]
    _organizer(doc, [])
    _qf_qu(doc, rows)
    seen = []
    path, dmap, _ = lst922._read_batch_po(bp, "489", seen.append)
    assert path.name == "PO H489 QF-QU-09 REV C.xlsx"
    assert any("has no PO rows yet" in s for s in seen)
    assert dmap["H5222366-H27-2"] == ("FK389013", TUBE_STD)


def test_only_empty_po_workbooks_is_a_plain_stop(lst922, tmp_path):
    bp, doc = _batch(tmp_path)
    _organizer(doc, [])
    with pytest.raises(sdk.UserFacingError):
        lst922._read_batch_po(bp, "489", _quiet)


def test_no_po_workbook_is_a_plain_stop(lst922, tmp_path):
    bp, _doc = _batch(tmp_path)
    with pytest.raises(sdk.UserFacingError):
        lst922._read_batch_po(bp, "489", _quiet)


def test_no_readable_po_workbook_is_a_plain_stop(lst922, tmp_path):
    bp, doc = _batch(tmp_path)
    org = Workbook()
    org.active.title = "PO Info Drop"
    org.save(doc / "PO H489 Pallet & Rod Organizer.xlsx")
    with pytest.raises(sdk.UserFacingError):
        lst922._read_batch_po(bp, "489", _quiet)


def test_the_batch_wide_search_waits_until_it_is_needed(lst922, tmp_path,
                                                         monkeypatch):
    """The walk over the whole batch tree is slow on OneDrive; it must not
    run when the Documentation folder already has the organizer."""
    bp, doc = _batch(tmp_path)
    _organizer(doc, [("FK389013", "H5222366-H27-2", TUBE_STD)])

    def _no_walk(self, *_a, **_k):
        raise AssertionError("walked the whole batch tree")
    monkeypatch.setattr(Path, "rglob", _no_walk)
    path, _map, _ = lst922._read_batch_po(bp, "489", _quiet)
    assert "Organizer" in path.name


# ── 2. multi-material DYPN: the TUBE row wins, whatever the row order ───────

@pytest.mark.parametrize("builder", [_organizer, _qf_qu])
@pytest.mark.parametrize("tube_pos", [0, 2, 4])
def test_tube_row_wins_regardless_of_row_order(lst922, tmp_path, builder,
                                               tube_pos):
    """Batch 489's H5222366-H27-2 is one tube plus four mount plates. The
    organizer lists the tube first and the QF-QU-09 lists it last; neither
    ordering may decide what the part counts as."""
    rows = [("FK389013", "H5222366-H27-2", PLATE)] * 5
    rows[tube_pos] = ("FK389013", "H5222366-H27-2", TUBE_STD)
    dmap, _ = lst922._read_po(builder(tmp_path, rows))
    assert dmap["H5222366-H27-2"][1] == TUBE_STD


def test_oversized_tube_also_beats_a_plate(lst922, tmp_path):
    rows = [("BM341085", "R7212590-H2-4A", PLATE),
            ("BM341085", "R7212590-H2-4A", TUBE_OVER),
            ("BM341085", "R7212590-H2-4A", PLATE)]
    dmap, _ = lst922._read_po(_organizer(tmp_path, rows))
    assert sdk.tube_class(dmap["R7212590-H2-4A"][1]) == "oversized"


def test_non_tube_part_keeps_its_first_serial(lst922, tmp_path):
    rows = [("BM338958", "R6543270-H6-3", None),
            ("BM338958", "R6543270-H6-3", PLATE)]
    dmap, _ = lst922._read_po(_organizer(tmp_path, rows))
    assert dmap["R6543270-H6-3"][1] == PLATE


def test_tube_row_wins_helper():
    beats = sdk.tube_row_wins
    assert beats(PLATE, TUBE_STD) is True         # a tube displaces a plate
    assert beats(TUBE_STD, PLATE) is False        # a plate never displaces one
    assert beats(TUBE_STD, TUBE_OVER) is False    # the first tube sticks
    assert beats(None, PLATE) is True             # fill an empty serial
    assert beats(PLATE, None) is False


def test_the_sdk_qf_qu_reader_lets_the_tube_row_win_too(tmp_path):
    rows = [("FK389013", "H5222366-H27-2", TUBE_STD),
            ("FK389013", "H5222366-H27-2", PLATE)]
    _orders, dmap = sdk.read_qf_qu_09(_qf_qu(tmp_path, rows))
    assert dmap["H5222366-H27-2"] == ("FK389013", TUBE_STD)


# ── 3. both workbook layouts read, descriptions included ───────────────────

@pytest.mark.parametrize("builder", [_organizer, _qf_qu])
def test_both_layouts_yield_rows_and_descriptions(lst922, tmp_path, builder):
    rows = [("FK389013", "H5222366-H27-2", TUBE_STD)]
    mats = [(TUBE_STD, "2.5 X 2.5 X 0.25 NOM")]
    dmap, desc = lst922._read_po(builder(tmp_path, rows, mats))
    assert dmap["H5222366-H27-2"] == ("FK389013", TUBE_STD)
    assert desc[TUBE_STD] == "2.5 X 2.5 X 0.25 NOM"


def test_workbook_without_po_rows_is_rejected(lst922, tmp_path):
    wb = Workbook()
    wb.active.title = "Bin Label & Checklist"
    p = tmp_path / "not a po.xlsx"
    wb.save(p)
    with pytest.raises(ValueError):
        lst922._read_po(p)
    assert lst922._has_po_sheet(p) is False


# ── 4. only THIS batch's workbooks ─────────────────────────────────────────

def test_repeat_batches_workbooks_are_never_candidates(lst922, tmp_path):
    """No Documentation workbook at all, so the batch-wide search runs - and
    must not take an earlier batch's PO out of REPEAT BATCHES."""
    bp, _doc = _batch(tmp_path)
    rows = [("FK389013", "H5222366-H27-2", TUBE_STD)]
    old = bp / "REPEAT BATCHES" / "Batch 481"
    old.mkdir(parents=True)
    _qf_qu(old, rows, batch="481")
    _organizer(old, rows, batch="481")
    untagged = bp / "REPEAT BATCHES" / "Batch 470"
    untagged.mkdir(parents=True)
    _qf_qu(untagged, rows).rename(untagged / "QF-QU-09 REV C.xlsx")
    assert list(lst922._po_candidates(bp, "489")) == []


def test_belongs_to_batch(lst922, tmp_path):
    ok = lst922._belongs_to_batch
    assert ok(tmp_path / "PO H489 Pallet & Rod Organizer.xlsx", "489")
    assert ok(tmp_path / "PO H489 QF-QU-09 REV C.xlsx", "489")
    assert not ok(tmp_path / "PO H481 QF-QU-09 REV C.xlsx", "489")
    assert ok(tmp_path / "Pallet & Rod Organizer.xlsx", "489")
    assert not ok(tmp_path / "REPEAT BATCHES" / "Pallet & Rod Organizer.xlsx",
                  "489")


# ── 5. the order-folder workbook is not read any more ──────────────────────

def test_a_stale_order_folder_copy_does_not_file_a_part(lst922, tmp_path):
    """Batch 499's order-folder `H7931062-H13.xlsx` still listed an
    H7931062-H3-3 deleted from the batch PO on purpose. A file the batch PO
    does not know goes to review - it is never filed off that copy."""
    bp, doc = _batch(tmp_path)
    order = bp / "FK111111-H7931062-H13"
    order.mkdir()
    _qf_qu(order, [("FK111111", "H7931062-H3-3", TUBE_STD)]).rename(
        order / "H7931062-H13.xlsx")
    pulled, _expected, _ = lst922._resolve(
        [(order.name, tmp_path / "H7931062-H3-3.lst")], {}, {}, _quiet)
    assert not pulled[0].resolved
    assert "foreign" in pulled[0].reason
