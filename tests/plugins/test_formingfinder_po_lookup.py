"""FormingFinder's PO lookup — picking the PLATE on dual-material DYPNs.

The fixture replicates the real Batch 485 PO: a part number can appear on two
PO rows with different source materials — a formed PLATE ('OSS 0.625 THK') and
a ROD ('OSS 0.625 OD ASTM A36') sharing one DYPN. First-row-wins recorded the
rod's serial on the Bent Plates sheet, and 922 Kitting (whose raw-material
guard trusts that sheet) stamped FORMED on the rods of Kitting 485 pages 30/35
(2026-08-05). A BEND note still wins outright; with the PO silent, the
source-material DESCRIPTION decides; conflicting evidence warns instead of
guessing.

The lookup is keyed by (ORDER, DYPN): one batch can build the same part for two
orders, and each order needs its own binder copy and Bent Plates row (Batch 490:
BL427447 and BM352088 both build R7211262-H2-3, and DYPN-only keying silently
dropped the second - only 922 Kitting, which walks per order, caught it).
"""

import importlib.util
from pathlib import Path

import openpyxl
import pytest

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"


@pytest.fixture(scope="module")
def ff():
    spec = importlib.util.spec_from_file_location(
        "ff_run", PLUGINS / "922_formingfinder" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _po_workbook(tmp_path, po_rows, materials):
    """A minimal QF-QU-09 lookalike: PO sheet (header on row 5, like the real
    485 workbook) + SOURCE MATERIAL sheet."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PO"
    ws.append([]); ws.append([]); ws.append([]); ws.append([])
    ws.append(["ORDER", "PPN", "DYPN", "SOURCE MATERIAL", "NOTES"])
    for row in po_rows:
        ws.append(row)
    sm = wb.create_sheet("SOURCE MATERIAL")
    sm.append(["Source Material", "", "Weight/FT", "Quanity",
               "Scribe Description", "Part Description"])
    for serial, scribe, part in materials:
        sm.append([serial, "", "1LB", 1, scribe, part])
    path = tmp_path / "PO H485 QF-QU-09 REV C.xlsx"
    wb.save(path)
    return path


# Real Batch 485 material descriptions.
_MATERIALS = [
    ("262028653-11", "OSS 0.50 THK ", "0.50 THK X 10.60 X 4.25 Length"),
    ("262028653-12", "OSS 0.375 OD ASTM A36", "0.375 OD X 18.00 Length"),
    ("262028653-48", "OSS 0.625 OD ASTM A36", "0.625 OD X 24.00 Length"),
    ("262028653-50", "OSS 0.625 THK", "0.625 THK X 9.60 X 6.60 Length"),
    ("262028653-18", "OSS 0.50 THK ", "0.375 OD X 2.00 Length"),  # conflict
]


def test_bend_note_still_wins(ff, tmp_path):
    # BK499434's H51: the rod row comes FIRST, but -11 carries the BEND note.
    po = _po_workbook(tmp_path, [
        ["BK499434", "R6455461-H51", "R6455461-H51-2", "262028653-12", ""],
        ["BK499434", "R6455461-H51", "R6455461-H51-2", "262028653-11", "BEND"],
    ], _MATERIALS)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    assert lookup[("bk499434", "r6455461-h51-2")]["SOURCE MATERIAL"] == "262028653-11"


def test_silent_po_picks_the_plate_over_the_rod(ff, tmp_path):
    # X7371983's H417-3 (Kitting 485 page 30): rod -48 listed FIRST, no notes.
    po = _po_workbook(tmp_path, [
        ["X7371983", "H7441366-H417", "H7441366-H417-3", "262028653-48", ""],
        ["X7371983", "H7441366-H417", "H7441366-H417-3", "262028653-50", ""],
    ], _MATERIALS)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    row = lookup[("x7371983", "h7441366-h417-3")]
    assert row["SOURCE MATERIAL"] == "262028653-50"
    # The choice note is stashed for the caller to log when the part is
    # actually discovered as formed (not spammed for every PO DYPN).
    assert "using plate 262028653-50" in row["_PICK_NOTE"]


def test_silent_po_picks_the_plate_in_either_row_order(ff, tmp_path):
    # BL392386's H10-2 (page 35): rod -12 first there too, but don't rely on it.
    po = _po_workbook(tmp_path, [
        ["BL392386", "R7653561-H10", "R7653561-H10-2", "262028653-11", ""],
        ["BL392386", "R7653561-H10", "R7653561-H10-2", "262028653-12", ""],
    ], _MATERIALS)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    assert lookup[("bl392386", "r7653561-h10-2")]["SOURCE MATERIAL"] == "262028653-11"


def test_single_row_needs_no_description(ff, tmp_path):
    po = _po_workbook(tmp_path, [
        ["X8390862", "H7655461-H12", "H7655461-H12-4", 218019941, ""],
    ], _MATERIALS)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    assert lookup[("x8390862", "h7655461-h12-4")]["SOURCE MATERIAL"] == 218019941


def test_conflicting_descriptions_warn_instead_of_guessing(ff, tmp_path):
    # -18's scribe says THK, its part description says OD (real 485 row) -> no
    # unambiguous plate; keep a deterministic pick but tell the user to verify.
    po = _po_workbook(tmp_path, [
        ["X1", "P-1", "P-1-2", "262028653-18", ""],
        ["X1", "P-1", "P-1-2", "262028653-12", ""],
    ], _MATERIALS)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    row = lookup[("x1", "p-1-2")]
    assert row["SOURCE MATERIAL"] == "262028653-18"  # not the rod
    assert "verify the FORMED tag" in row["_PICK_WARN"]


def test_two_plates_warn_instead_of_guessing(ff, tmp_path):
    po = _po_workbook(tmp_path, [
        ["X1", "P-1", "P-1-2", "262028653-11", ""],
        ["X1", "P-1", "P-1-2", "262028653-50", ""],
    ], _MATERIALS)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    row = lookup[("x1", "p-1-2")]
    assert row["SOURCE MATERIAL"] == "262028653-11"
    assert "_PICK_WARN" in row


def test_missing_source_material_sheet_degrades_to_first_row(ff, tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PO"
    ws.append(["ORDER", "PPN", "DYPN", "SOURCE MATERIAL", "NOTES"])
    ws.append(["X1", "P-1", "P-1-2", "262028653-48", ""])
    ws.append(["X1", "P-1", "P-1-2", "262028653-50", ""])
    path = tmp_path / "po.xlsx"
    wb.save(path)
    lookup = ff._load_po_lookup(path, lambda *a: None)
    row = lookup[("x1", "p-1-2")]
    assert row["SOURCE MATERIAL"] == "262028653-48"
    assert "_PICK_WARN" in row


@pytest.mark.parametrize("desc,kind", [
    ("OSS 0.625 THK", "plate"),
    ("OSS 0.625 OD ASTM A36", "rod"),
    ("0.50 THK X 10.60 X 4.25 Length", "plate"),
    ("HSS 1.5 THK / 1.75 X 1.50 THK X 15.00 Length", "plate"),
    ("OSS 0.50 THK  / 0.375 OD X 2.00 Length", "unknown"),   # conflict
    ("", "unknown"),
])
def test_material_kind(ff, desc, kind):
    assert ff._material_kind(desc) == kind


# --- flat bars are formable too (formed in-house since 2026-08) ---------------

@pytest.mark.parametrize("desc,kind", [
    ("OSS 0.375 X 2.00 FLAT BAR ASTM A36", "bar"),
    ("0.375 X 2.00 FLATBAR", "bar"),
    ("OSS 0.375 OD FLAT BAR", "unknown"),   # bar + rod evidence = conflict
])
def test_material_kind_flat_bar(ff, desc, kind):
    assert ff._material_kind(desc) == kind


def test_silent_po_picks_the_flat_bar_over_the_rod(ff, tmp_path):
    materials = _MATERIALS + [
        ("262028652-77", "OSS 0.375 X 2.00 FLAT BAR",
         "0.375 X 2.00 FLAT BAR X 24.00 Length"),
    ]
    po = _po_workbook(tmp_path, [
        ["X1", "P-2", "P-2-3", "262028653-48", ""],   # rod
        ["X1", "P-2", "P-2-3", "262028652-77", ""],   # flat bar
    ], materials)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    row = lookup[("x1", "p-2-3")]
    assert row["SOURCE MATERIAL"] == "262028652-77"
    assert "using flat bar 262028652-77" in row["_PICK_NOTE"]


@pytest.mark.parametrize("name,dypn", [
    ("E6492162-H22-3 PLT F.pdf", "E6492162-H22-3"),
    ("E6492162-H22-3 BAR F.pdf", "E6492162-H22-3"),
    ("E6492162-H22-3 BAR.pdf", "E6492162-H22-3"),
])
def test_dypn_from_filename(ff, name, dypn):
    assert ff._dypn_from_filename(name) == dypn


@pytest.mark.parametrize("name,formed", [
    ("E6492162-H22-3 PLT F.pdf", True),
    ("E6492162-H22-3 BAR F.pdf", True),
    ("E6492162-H22-3 PLT.pdf", False),
    ("E6492162-H22-3 BAR.pdf", False),
])
def test_formed_suffix(ff, name, formed):
    assert ff._has_formed_suffix(name) is formed


# --- the same part built for two orders --------------------------------------

def test_same_dypn_in_two_orders_keeps_both(ff, tmp_path):
    """Batch 490: BL427447 and BM352088 both build R7211262-H2-3, each with the
    same plate/rod pair. Keying by DYPN alone collapsed them to one row."""
    po = _po_workbook(tmp_path, [
        ["BL427447", "R7211262-H2", "R7211262-H2-3", "262028653-48", ""],
        ["BL427447", "R7211262-H2", "R7211262-H2-3", "262028653-50", ""],
        ["BM352088", "R7211262-H2", "R7211262-H2-3", "262028653-48", ""],
        ["BM352088", "R7211262-H2", "R7211262-H2-3", "262028653-50", ""],
    ], _MATERIALS)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    assert ("bl427447", "r7211262-h2-3") in lookup
    assert ("bm352088", "r7211262-h2-3") in lookup
    # Each order still picks the PLATE over the rod, independently.
    for order in ("bl427447", "bm352088"):
        row = lookup[(order, "r7211262-h2-3")]
        assert row["SOURCE MATERIAL"] == "262028653-50"
        assert row["ORDER"].casefold() == order


def test_row_with_no_order_still_indexes(ff, tmp_path):
    po = _po_workbook(tmp_path, [
        [None, "P-9", "P-9-1", "262028653-50", ""],
    ], _MATERIALS)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    assert lookup[("", "p-9-1")]["SOURCE MATERIAL"] == "262028653-50"


@pytest.mark.parametrize("folder,expected", [
    ("BL427447-R7211262-H2", "BL427447"),
    ("X6524642-H7918266-H27", "X6524642"),
    ("BM347140-R8653362-H15L", "BM347140"),
])
def test_order_from_folder_name(ff, folder, expected):
    assert ff._order_from_folder_name(folder) == expected


def test_order_for_pdf_uses_the_top_level_folder(ff, tmp_path):
    batch = tmp_path / "Batch 490"
    pdf = batch / "BL427447-R7211262-H2" / "CAD-AND-SHOP-PRINTS" / "x PLT F.pdf"
    assert ff._order_for_pdf(pdf, batch, {"bl427447"}) == "BL427447"
    # No PO to check against -> still splits on the first hyphen.
    assert ff._order_for_pdf(pdf, batch, set()) == "BL427447"
    # A PDF sitting loose in the batch root belongs to no order.
    assert ff._order_for_pdf(batch / "loose.pdf", batch, set()) == ""


def test_unique_dest_suffixes_repeat_filenames(ff, tmp_path):
    used: set[str] = set()
    names = [ff._unique_dest(tmp_path, "R7211262-H2-3 PLT F.pdf", used).name
             for _ in range(3)]
    assert names == ["R7211262-H2-3 PLT F.pdf",
                     "R7211262-H2-3 PLT F (2).pdf",
                     "R7211262-H2-3 PLT F (3).pdf"]


def test_dypn_that_disagrees_with_its_ppn_matches_by_ppn(ff, tmp_path):
    # Batch 496, order X6514350: the PO's DYPN column dropped the 'DR' its PPN
    # column carries. The drawing is 'H7658162-H3DR-2 PLT F.pdf', so the
    # exact key missed and the Bent Plates row went out blank - and Kitting
    # stamped FORMED on the part's 0.375 OD NICU rods.
    mats = _MATERIALS + [("262028653-143", "OSS 0.375 OD NICU",
                          "0.375 OD X 12.00 Length")]
    po = _po_workbook(tmp_path, [
        ["X6514350", "H7658162-H3DR", "H7658162-H3-2", "262028653-143", "NICU"],
        ["X6514350", "H7658162-H3DR", "H7658162-H3-2", "262028653-11", ""],
    ], mats)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    row = lookup[("x6514350", "h7658162-h3dr-2")]
    assert row["SOURCE MATERIAL"] == "262028653-11"
    assert row["PPN"] == "H7658162-H3DR"
    assert "_ALIAS_NOTE" in row
    # The PO's own spelling still resolves, with no alias note on it.
    assert "_ALIAS_NOTE" not in lookup[("x6514350", "h7658162-h3-2")]


def test_agreeing_dypn_gets_no_alias(ff, tmp_path):
    po = _po_workbook(tmp_path, [
        ["X3607697", "H7656366-H12", "H7656366-H12-2", "262028653-11", ""],
        ["X3607696", "E6433278-H23", "E6433278-H23-2-1", "262028653-11", ""],
    ], _MATERIALS)
    lookup = ff._load_po_lookup(po, lambda *a: None)
    assert set(lookup) == {("x3607697", "h7656366-h12-2"),
                           ("x3607696", "e6433278-h23-2-1")}


@pytest.mark.parametrize("ppn, dypn, alias", [
    ("H7658162-H3DR", "H7658162-H3-2", "H7658162-H3DR-2"),
    ("H7658162-H3DR", "H7658162-H3-4A", "H7658162-H3DR-4A"),
    ("H7656366-H12", "H7656366-H12-2", ""),       # already agrees
    ("E6433278-H23", "E6433278-H23-2-1", ""),     # multi-segment item
    (None, "H7658162-H3-2", ""),                  # no PPN to build from
])
def test_ppn_dypn(ff, ppn, dypn, alias):
    assert ff.sdk.ppn_dypn(ppn, dypn) == alias


# --- Bent Plates finish: All Borders + yellow header ------------------------

def _organizer(tmp_path, stale_rows=0):
    """The organizer's Bent Plates sheet as the template ships it: A1:E1
    merged title, headers on row 2 - plus `stale_rows` of an earlier run."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Bent Plates"
    ws.merge_cells("A1:E1")
    for c, h in enumerate(["ORDER", "PPN", "DYPN", "SOURCE MATERIAL", "NOTES"], 1):
        ws.cell(row=2, column=c, value=h)
    thin = openpyxl.styles.Side(style="thin")
    for r in range(3, 3 + stale_rows):
        for c in range(1, 6):
            ws.cell(row=r, column=c, value="old").border = openpyxl.styles.Border(
                left=thin, right=thin, top=thin, bottom=thin)
    path = tmp_path / "PO H496 Pallet & Rod Organizer.xlsx"
    wb.save(path)
    return path


def _row(dypn):
    return {"ORDER": "X1", "PPN": dypn.rsplit("-", 1)[0], "DYPN": dypn,
            "SOURCE MATERIAL": "262028653-11", "NOTES": "BEND"}


def _sides(cell):
    b = cell.border
    return tuple(s.style if s else None for s in (b.left, b.right, b.top, b.bottom))


def test_bent_plates_gets_the_hand_finish(ff, tmp_path):
    # What the user applied by hand to 494-496: All Borders on every filled
    # cell, yellow on row 2's five headers.
    path = _organizer(tmp_path)
    ff._update_bent_plates(path, "496", [_row("H1-H12-2"), _row("H1-H12-3")],
                           lambda *a: None)
    ws = openpyxl.load_workbook(path)["Bent Plates"]
    for r in (2, 3, 4):
        for c in range(1, 6):
            assert _sides(ws.cell(r, c)) == ("thin",) * 4, ws.cell(r, c).coordinate
    for c in range(1, 6):
        assert ws.cell(2, c).fill.fgColor.rgb == "FFFFFF00"
        assert ws.cell(3, c).fill.fill_type is None
    # Merged title: an outline - cell for cell what the hand-finished Batch
    # 494-496 sheets carry (Excel stores the top-left cell fully boxed).
    assert _sides(ws["A1"]) == ("thin",) * 4
    assert _sides(ws["C1"]) == (None, None, "thin", "thin")
    assert _sides(ws["E1"]) == (None, "thin", "thin", "thin")
    assert _sides(ws["F2"]) == (None,) * 4


def test_rerun_with_fewer_parts_leaves_no_empty_boxes(ff, tmp_path):
    path = _organizer(tmp_path, stale_rows=5)
    ff._update_bent_plates(path, "496", [_row("H1-H12-2")], lambda *a: None)
    ws = openpyxl.load_workbook(path)["Bent Plates"]
    assert _sides(ws["C3"]) == ("thin",) * 4
    for r in range(4, 8):
        assert ws.cell(r, 3).value is None
        assert _sides(ws.cell(r, 3)) == (None,) * 4


# ── Batch 499: the drawing's item number and the PO's disagree ──────────────
#
# CAD named the formed bar 'H6512163-H17-2 BAR.pdf'. Order FK411600's PO calls
# the same piece '-1' and numbers the order's two tubes '-3A'/'-3B'; the BATCH
# master PO, which had gone stale, numbered those tubes '-2A'/'-2B'. So the
# exact (order, DYPN) key misses, and so does the PPN+item alias. The PPN is the
# part both sides always agree on, and once the tube rows are dropped exactly one
# row of that PPN is left - which is the answer.

_B499_ORDER_PO = [
    ["FK411600", "H6512163-H17", "H6512163-H17-1", "262028652-A231", ""],
    ["FK411600", "H6512163-H17", "H6512163-H17-3A", "218002191", ""],
    ["FK411600", "H6512163-H17", "H6512163-H17-3B", "218002191", ""],
]
_B499_MASTER_PO = [
    ["FK411600", "H6512163-H17", "H6512163-H17-1", "262028652-A231", ""],
    ["FK411600", "H6512163-H17", "H6512163-H17-2A", "218002191", ""],
    ["FK411600", "H6512163-H17", "H6512163-H17-2B", "218002191", ""],
]


def _as_po_rows(rows):
    """Spreadsheet rows in the shape _read_po_sheet hands back."""
    return [{"ORDER": o, "PPN": p, "DYPN": d, "SOURCE MATERIAL": sm, "NOTES": n}
            for o, p, d, sm, n in rows]


def _batch_tree(tmp_path, order_rows):
    """A batch folder with one order folder carrying its own PO workbook."""
    order_dir = tmp_path / "FK411600-H6512163-H17"
    order_dir.mkdir(parents=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PO"
    for _ in range(4):
        ws.append([])
    ws.append(["ORDER", "PPN", "DYPN", "SOURCE MATERIAL", "NOTES"])
    for row in order_rows:
        ws.append(row)
    wb.save(order_dir / "H6512163-H17.xlsx")
    return tmp_path


def test_ppn_is_the_dypn_minus_its_last_segment(ff):
    """The rule the Bent Plates PPN column is filled from - so column B is never
    blank while C has a part number in it."""
    assert ff.sdk.split_dypn("H6512163-H17-2")[0] == "H6512163-H17"
    assert ff.sdk.split_dypn("H7931062-H3-5")[0] == "H7931062-H3"
    assert ff.sdk.split_dypn("H6512163-H17-2A")[0] == "H6512163-H17"
    assert ff.sdk.split_dypn("H7658162-H3DR-2")[0] == "H7658162-H3DR"


def test_the_master_po_resolves_the_source_material(ff, tmp_path):
    """The master PO is the authority - it is what the user maintains and what
    every other app reads."""
    batch = _batch_tree(tmp_path, _B499_ORDER_PO)
    row, note = ff._resolve_by_ppn("H6512163-H17-2", "FK411600", batch,
                                   _as_po_rows(_B499_MASTER_PO), {}, {},
                                   lambda *a: None)
    assert row is not None, "the bar's source material is findable"
    assert ff._serial(row["SOURCE MATERIAL"]) == "262028652-A231"
    assert "H6512163-H17-1" in note and "not a tube" in note
    assert "the batch PO" in note


def test_a_stale_order_folder_copy_gives_the_same_answer(ff, tmp_path):
    """The order folder's workbook holds the WHOLE batch PO as it stood when the
    folder was built, so an older one carries rows the master has had corrected
    out. The non-tube filter makes that harmless: the numbering only ever shifts
    on the rows being discarded, so both copies leave the same one row."""
    batch = _batch_tree(tmp_path, _B499_ORDER_PO)        # the stale -3A/-3B copy
    row, note = ff._resolve_by_ppn("H6512163-H17-2", "FK411600", batch,
                                   [], {}, {}, lambda *a: None)
    assert ff._serial(row["SOURCE MATERIAL"]) == "262028652-A231"
    assert "order FK411600's folder" in note


def test_a_tube_serial_can_never_be_the_formed_part(ff, tmp_path):
    """218002191 is an OVERSIZED TUBE serial. The 499 PO carries no SOURCE
    MATERIAL sheet at all, so there are no descriptions to judge by - the serial
    sets are the only signal, and they are enough."""
    assert "218002191" in ff.sdk.ALL_TUBE_MATERIALS
    for row in _B499_ORDER_PO[1:]:
        assert ff._row_kind({"SOURCE MATERIAL": row[3]}, {}) == "tube"
    assert ff._row_kind({"SOURCE MATERIAL": "262028652-A231"}, {}) != "tube"


def test_the_order_folder_is_only_read_when_the_master_has_no_rows(ff, tmp_path):
    """A stale copy must never override the master - it is a last resort."""
    batch = _batch_tree(tmp_path, [
        ["FK411600", "H6512163-H17", "H6512163-H17-9", "WRONG-9", ""],
    ])
    row, note = ff._resolve_by_ppn("H6512163-H17-2", "FK411600", batch,
                                   _as_po_rows(_B499_MASTER_PO), {}, {},
                                   lambda *a: None)
    assert ff._serial(row["SOURCE MATERIAL"]) == "262028652-A231"
    assert "the batch PO" in note, "the master won, not the folder copy"


def test_two_formable_rows_is_a_coin_flip_so_it_refuses(ff, tmp_path):
    """A coin flip here puts FORMED on the wrong kit row, so no answer beats a
    guess - the caller tells the user instead."""
    ambiguous = [
        ["FK411600", "H6512163-H17", "H6512163-H17-1", "262028652-A231", ""],
        ["FK411600", "H6512163-H17", "H6512163-H17-4", "262028653-50", ""],
    ]
    batch = _batch_tree(tmp_path, ambiguous)
    row, note = ff._resolve_by_ppn("H6512163-H17-2", "FK411600", batch,
                                   [], {}, {}, lambda *a: None)
    assert row is None and note == ""


def test_a_part_with_no_rows_for_its_ppn_resolves_to_nothing(ff, tmp_path):
    batch = _batch_tree(tmp_path, _B499_ORDER_PO)
    row, _note = ff._resolve_by_ppn("R9999999-H1-2", "FK411600", batch,
                                    _as_po_rows(_B499_MASTER_PO), {}, {},
                                   lambda *a: None)
    assert row is None


# ── a re-run must not wipe what the user typed in ──────────────────────────

def _filled_organizer(tmp_path, data_rows):
    """A Bent Plates sheet that already HAS rows on it - the re-run case."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Bent Plates"
    ws.append(["BATCH 499: FORMED PARTS"])
    ws.append(["ORDER", "PPN", "DYPN", "SOURCE MATERIAL", "NOTES"])
    for row in data_rows:
        ws.append(row)
    path = tmp_path / "PO H499 Pallet & Rod Organizer.xlsx"
    wb.save(path)
    return path


def test_a_rerun_keeps_a_hand_typed_source_material(ff, tmp_path):
    """The app clears rows 3 down and rewrites them, so a value the user filled
    in by hand used to come back blank on the next run - and the row quietly went
    wrong again."""
    path = _filled_organizer(tmp_path, [
        ["FK411600", "H6512163-H17", "H6512163-H17-2", "262028652-A231",
         "H17-2 BEND"],
    ])
    logs = []
    # the app still cannot find it, so it writes a blank into that cell
    ff._update_bent_plates(path, "499", [{
        "ORDER": "FK411600", "PPN": "H6512163-H17",
        "DYPN": "H6512163-H17-2", "SOURCE MATERIAL": None,
        "NOTES": "H17-2 BEND",
    }], logs.append)

    ws = openpyxl.load_workbook(path)["Bent Plates"]
    assert ws.cell(3, 4).value == "262028652-A231", "hand-typed value survived"
    assert any("kept what was already" in m for m in logs), logs


def test_a_rerun_still_overwrites_with_a_real_value(ff, tmp_path):
    """Keeping a hand-typed cell must not freeze a WRONG one: a run that now
    knows the answer writes it."""
    path = _filled_organizer(tmp_path, [
        ["FK411600", "H6512163-H17", "H6512163-H17-2", "WRONG-1", "H17-2 BEND"],
    ])
    ff._update_bent_plates(path, "499", [{
        "ORDER": "FK411600", "PPN": "H6512163-H17",
        "DYPN": "H6512163-H17-2", "SOURCE MATERIAL": "262028652-A231",
        "NOTES": "H17-2 BEND",
    }], lambda *a: None)
    ws = openpyxl.load_workbook(path)["Bent Plates"]
    assert ws.cell(3, 4).value == "262028652-A231"


# ── 'BEND?' is a question, not a bend (Batch 518, 2026-11-30) ────────────────
# Somebody typed 'BEND?' in the PO NOTES of two flat plates to ASK. Method 2
# matched the substring 'bend' and put both in the forming binder and on the
# Bent Plates sheet - which is what tells 922 Kitting to stamp FORMED.

def _batch_with_plate(tmp_path, order, dypn):
    cad = tmp_path / "Batch 518" / f"{order}-X" / "CAD-AND-SHOP-PRINTS"
    cad.mkdir(parents=True)
    (cad / f"{dypn} PLT.pdf").write_bytes(b"%PDF-1.4")
    return tmp_path / "Batch 518"


def test_a_bend_question_is_not_taken_by_method2(ff, tmp_path):
    batch = _batch_with_plate(tmp_path, "FJ325603", "H7212585-H452-2")
    po = _po_workbook(tmp_path, [
        ["FJ325603", "H7212585-H452", "H7212585-H452-2", "262028653-92", "BEND?"],
    ], _MATERIALS)
    lines = []
    lookup = ff._load_po_lookup(po, lines.append)
    assert ff._method2(batch, lookup, lines.append) == {}
    said = [l for l in lines if "H7212585-H452-2" in l and "BEND?" in l]
    assert len(said) == 1, lines          # told once, never silently dropped


def test_a_plain_bend_note_is_still_taken_by_method2(ff, tmp_path):
    batch = _batch_with_plate(tmp_path, "FJ325603", "H7212585-H452-2")
    po = _po_workbook(tmp_path, [
        ["FJ325603", "H7212585-H452", "H7212585-H452-2", "262028653-92", "H452-2 BEND"],
    ], _MATERIALS)
    found = ff._method2(batch, ff._load_po_lookup(po, print), print)
    assert [e["dypn"] for e in found.values()] == ["H7212585-H452-2"]


def test_a_bend_question_does_not_win_the_row_pick(ff, tmp_path):
    # Rod row carries the question; the silent plate row must still be chosen.
    po = _po_workbook(tmp_path, [
        ["BK499434", "R6455461-H51", "R6455461-H51-2", "262028653-12", "BEND?"],
        ["BK499434", "R6455461-H51", "R6455461-H51-2", "262028653-11", ""],
    ], _MATERIALS)
    lookup = ff._load_po_lookup(po, print)
    assert lookup[("bk499434", "r6455461-h51-2")]["SOURCE MATERIAL"] == "262028653-11"
