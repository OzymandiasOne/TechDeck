"""
911 Setup Plugin
================
Automates the full 911 QTDR batch setup workflow:

  1. Prompt for batch number -> locate batch folder
  2. Read BATCH LIST -> extract unique nest numbers from "Nest Pkg Nbr" header column
  2.5 Show the nest-selection dialog -> user picks which nests to run (nests
     with an existing folder are flagged "already set up"). Nothing below runs
     until the user submits.
  3. Create a subfolder per selected nest inside the batch folder
  4. Copy "911 BATCH _.xlsx" template into each nest folder, rename it, and
     drop the scribe-verification doc (QF-QU-15 ... SHAPES.docx) into a
     PRODUCTION PAPERWORK subfolder of each
  5. Copy Working Forecast List -> extract rows for each nest -> paste into
     NEST sheet cols A-C starting row 4
  6. Parse the nest's own NEST PACKAGES packet PDF -> read the labeled
     MIL SPEC field (-> D4) and MATERIAL field (-> E4) off the MOVE TICKET page
  7. Read BATCH LIST -> filter rows by nest number -> paste into NEST cols F-K
     starting row 4
  8. Read part rows (Work Order / DYPN / DYPN QTY) from NEST -> copy
     INSPECTION SHEET tab for each row; fill one Part Number slot per piece
     (qty 3 -> slots A16/A18/A20) with the hull code (= work order's first
     2 chars) under the part number in every slot; slots 2+ mirror slot 1's
     description; template tab hidden afterwards (v1.6.0). Sheet name =
     suffix (e.g. "-80"); on collisions, both colliding sheets are renamed
     using the last 2 chars of the preceding segment (e.g. H4533321-80 ->
     "21-80", H4533322-80 -> "22-80").
  9. Save every nest excel, repeat for all nests in the batch
 10. Build MOVE TICKET OMIT PDF for each nest (removes MOVE TICKET pages, keeps
     MIL-SPEC/HULL); first page stamped BATCH/NEST + Material Type filled
     (v1.5.0, via the sibling 911_remove_ticket helpers)

v1.2.0 changes
  - Filesystem roots are configurable via plugin settings:
      * qtdr_base_path     -> 911 QTDR root
      * forecast_dir       -> Forecast and Inventory Reports root
      * template_subdir    -> subpath under QTDR for the 911 BATCH template
      * forecast_filename  -> name of the working forecast workbook
    Blank/missing values fall back to the original Path.home() defaults,
    so existing installs keep working without any setup.

  - DYPN QTY verification (v1.4.0): some upstream BATCH LISTs arrive with
    the 'DYPN QTY' and 'Material Amount (Total)' headers swapped. Before
    pasting batch rows, both columns are scored against the per-part
    quantities in each nest packet PDF's SUMMARY OF NEST page (keyed by
    DYPN + Work Order); the column the packets agree with feeds the nest
    workbooks regardless of its label, the swapped headers are repaired in
    the BATCH LIST file (skipped with a warning if it's open in Excel),
    and any row whose qty still disagrees with the packet keeps the BATCH
    LIST value but is flagged three ways: its DYPN QTY cell (NEST col I)
    is filled yellow in the workbook, a QTY MISMATCH console warning is
    logged, and an end-of-run QTY VERIFICATION summary repeats every
    mismatch. Parts missing from the packet summary are reported as
    UNVERIFIED in the same summary.

  - Nest number regex accepts legacy numeric and alphanumeric formats
    (case-insensitive):
      * P07866, S013      (P/S-prefixed format)
      * 503682            (digits-only format)
      * 5CDAVW, 9FANDR    (alphanumeric IDs, 4-8 chars with at least one
                           digit -- first seen in batch GX030)
    Rejects stray small numbers (< 3 digits) that could appear in totals
    or footer rows.

  - QTDR root existence is validated before trying to find the batch
    folder, with an error message that points the user at the relevant
    setting.

  - FIXED: forecast row matching used a raw `==` between the batch-list
    nest (str) and the forecast cell value. Digits-only nests like
    "503627" failed silently because the forecast stores them as int.
    Match now normalizes both sides to stripped, upper-cased strings.

v1.3.0 changes
  - Nest selection: after the batch number is entered, a dialog lists every
    nest in the batch with checkboxes (batch root toggles all; existing nest
    folders are flagged "already set up"). The user picks which nests to run
    and submits; the setup work runs only on the chosen nests. Cancelling the
    dialog runs nothing. With no console (CLI/test) the optional 'nests'
    param selects a subset, otherwise all nests run.

  - FIXED: MIL spec and MATERIAL (cols D4/E4) are now read from the nest's
    OWN packet PDF (the NEST PACKAGES file whose name contains the nest
    number) instead of scanning every PDF in NEST PACKAGES and taking the
    first match -- which let one nest inherit another nest's spec.

  - FIXED: both values are read from the labeled MOVE TICKET fields
    "MIL SPEC:" and "MATERIAL:". The old code read MIL via a bare
    `MIL-S-\\d+` token (missing QQ-/ASTM-/AISI- specs entirely) and read
    material from the PART SKETCH "MATL:" field, which is blank on many
    parts -- so the old `MATL:\\s*(\\S+)` regex skipped the blank and
    captured the next field's label (e.g. "LVL:"). A blank MATERIAL now
    stays blank.

  - Scribe-verification doc: "QF-QU-15 REV B - SCRIBE VERIFICATION -
    SHAPES.docx" is copied from the SACO template dir into a
    "PRODUCTION PAPERWORK" subfolder of every generated nest folder (one copy
    per nest -- skipped if already present; a loose copy in the nest root
    from an earlier version is moved into the subfolder). Missing source is
    logged as a warning and does not abort the run.

v1.3.1 changes
  - Nests are sorted in Windows Explorer ascending order (StrCmpLogicalW
    natural sort) so the selection dialog and processing match the file
    system's ordering instead of BATCH LIST order.

  - NEST cols A-E are filled down for every part row, not just row 4. The
    template ships D/E as formulas keyed off column C (the forecast BATCH),
    which is usually blank, so MIL spec / material never appeared below
    row 4. Now the row-4 values are written down every part row (formula
    cells in D/E overwritten with the literal value; blank A-C cells filled,
    real forecast data preserved). The SCRIBE VERIFICATION sheet mirrors
    NEST via formulas, so it fills automatically once Excel recalculates.

v1.8.0 changes
  - New FIRST stage, "Generate Teams Cards": one card per nest the EB 922
    Schedule marks NEED TEAMS/SETUP, posted to the MODELING bucket of the
    SOPO D911 PIPELINE plan (D922 channel) via a Power Automate webhook --
    the same indirection 922 Setup uses, so TechDeck never touches Planner.

    The stage is BATCH-INDEPENDENT: its work list is the schedule's
    CURRENT PIPELINE sheet (DEPT. 911 + STATUS NEED TEAMS/SETUP), which
    spans whatever batches are queued. It therefore runs BEFORE the batch
    prompt, and checking it alone is a complete run that never asks for a
    batch number.

    Card = "BATCH: {batch} - NEST: {nest} ({source material})", due on the
    schedule's DATE, labelled with its difficulty (SIMPLE / MEDIUM /
    DIFFICULT, read from the RATING cell's COLOUR by the same sibling
    911 Remove Ticket helpers that stamp the packet) and its machine
    (SAW CUT / TUBE LASER, decided from the NOTES text). The "(...)" is
    the nest's EB source-material stock code, which lives in the batch's
    own BATCH LIST 'Material' column -- not on the schedule -- so each
    referenced batch's BATCH LIST is read once and cached.

    The "Program" checklist item is dropped on non-tube stock. Card layout,
    checklist, label slots and the machine rules all live in the sibling
    card_template.json; the flow recipe is docs/TEAMS_CARDS.md (flow #3).

v2.3.0 changes (floor feedback 2026-09-18 -- the SCRIBE VERIFICATION sheet)
  - The sheet's table FITS the part count. Both SACO templates ship it fixed
    at rows 1-25, so part 25 onward never appeared (7 of 98 recent nests run
    past 24 parts, up to 37). `_fit_scribe_table` grows it (formulas + styles
    carried down) or shrinks it, table ref and autofilter together.
  - Parts are listed in the NEST PACKET's order (`_order_rows_like_packet`),
    which is how QA walks them at final inspection. The BATCH LIST order
    differed on 52 of 98 recent nests. Rows the packet does not list are kept,
    after the listed ones. The inspection sheets follow, since they read NEST.
  - On a QTY mismatch the PACKET's quantity is written (still yellow, both
    numbers logged). It used to keep the BATCH LIST value.
  - FIXED: the packet-summary parser only knew shape work orders ('XX700969'),
    so on PLATE nests ('3X24-814') the QTY check silently never ran for most
    rows (L022 5CDBBM: 4 of 34). With the plate shape added, 682 of 682 rows
    across 14 batches verify - and all 682 agree with the packet.
  - PLATE: MIL SPEC follows the packet's FERROUS flag - carbon ('F') is N/A,
    non-ferrous ('N' / 'A') gets each part's OWN spec, read off the 'FOR
    LABELING INFORMATION ONLY' block at the foot of that part's PART SKETCH page
    (it used to get the move ticket's single spec on every row); a part with no
    spec printed is left blank, and so is a packet with no flag at all - when
    the app cannot tell, it does not guess.

v2.1.0 changes (coworker feedback 2026-09-03 -- PLATE batches)
  - New "PLATE batch" toggle in the master window, default OFF (= SHAPE) and
    deliberately NOT remembered between runs (remember: False): plate-vs-
    shape belongs to the batch in front of you, not to the user. Everything
    the plugin produced before was tailored to SHAPE; ticked, the run now:
      * copies '911 PLATE BATCH _.xlsx' instead of '911 BATCH _.xlsx'
        (both live in the SACO template dir; the output workbook keeps the
        '911 BATCH {batch} {nest}.xlsx' name both ways -- sibling apps
        locate it by that name);
      * drops the PLATES scribe-verification form (QF-QU-15 ... PLATES.docx)
        instead of the SHAPES one;
      * writes MIL SPEC (NEST D4) as the literal 'N/A' when the packet's own
        MOVE TICKET 'FERROUS:' flag is 'F' (carbon steel -- the bulk of
        plate work); 'N' (stainless/nickel alloys) and 'A' (aluminum) keep
        the real spec, as does a packet with no flag at all;
      * fills the SCRIBE sheet's 'UNIQUE - TRACE' column from the forecast's
        TRACE/MIC column (blank stays blank for manual entry). The SHAPE
        template hardcodes that column to "N/A" by formula -- correct for
        shapes, and exactly the reported hazard for plate, where the trace
        is real data someone must enter. The plate template ships the
        column empty, so writing real values is additive.
"""

import ctypes
import datetime as _dt
import json
import re
import shutil
import threading
from functools import cmp_to_key
from pathlib import Path

from copy import copy

from openpyxl.cell.cell import MergedCell
from openpyxl.comments import Comment
from openpyxl.styles import PatternFill
from openpyxl.utils import get_column_letter, range_boundaries

try:
    from techdeck.core import plugin_sdk as sdk
except ModuleNotFoundError:
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
    from techdeck.core import plugin_sdk as sdk

try:
    import fitz  # PyMuPDF
    PYMUPDF_AVAILABLE = True
except ImportError:
    PYMUPDF_AVAILABLE = False



# ---------------------------------------------------------------------------
# Nest number pattern
#
# Two real-world formats:
#   - legacy numeric: optional P or S prefix, then 3+ digits (P0123, 503627)
#   - alphanumeric IDs: 4-8 letters/digits with at least one digit
#     (5CDAVW, 9FANDR -- first seen in batch GX030, May 2026)
# The at-least-one-digit requirement keeps footer/total text like "TOTALS"
# out, which is the whole reason this filter exists.
# ---------------------------------------------------------------------------
_NEST_RE = sdk.NEST_ID_RE  # single home in the SDK — never re-type the pattern


# ---------------------------------------------------------------------------
# Windows-style natural sort
#
# Nests are displayed (and processed) in the same ascending order Windows
# Explorer shows files: digit runs compared numerically, case-insensitive.
# StrCmpLogicalW is the exact shell API Explorer uses; off Windows we fall
# back to a manual natural-sort key.
# ---------------------------------------------------------------------------
try:
    _StrCmpLogicalW = ctypes.windll.shlwapi.StrCmpLogicalW
    _StrCmpLogicalW.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p)
    _StrCmpLogicalW.restype = ctypes.c_int
except (AttributeError, OSError):
    _StrCmpLogicalW = None


def _windows_natural_sorted(values: list) -> list:
    """Sort like Windows Explorer (logical/natural ascending order)."""
    if _StrCmpLogicalW is not None:
        return sorted(values, key=cmp_to_key(
            lambda a, b: _StrCmpLogicalW(str(a), str(b))))
    return sorted(
        values,
        key=lambda s: [int(t) if t.isdigit() else t.lower()
                       for t in re.split(r'(\d+)', str(s))],
    )


# ---------------------------------------------------------------------------
# Path helpers
#
# Each helper takes an optional override string. If the override is non-empty
# it wins; otherwise the helper falls back to the default Path.home() path
# that the plugin has always used. This means the new settings are purely
# additive - blank settings preserve the previous behavior exactly.
# ---------------------------------------------------------------------------

_DEFAULT_TEMPLATE_SUBDIR = "03 - Processing Forms & Templates\\00 - SACO"
_DEFAULT_FORECAST_FILENAME = "Working Forecast List.xlsx"

# Scribe-verification form dropped into a PRODUCTION PAPERWORK subfolder of
# every generated nest folder (subfolder per user feedback 2026-07-21). Lives
# in the same SACO template directory as the 911 BATCH template (template_dir).
# SHAPE and PLATE runs get different forms (same QMS number, different field
# layout — the PLATE one carries the trace fields); both ship in SACO.
_SCRIBE_DOC_FILENAME_SHAPES = "QF-QU-15 REV B - SCRIBE VERIFICATION - SHAPES.docx"
_SCRIBE_DOC_FILENAME_PLATES = "QF-QU-15 REV B - SCRIBE VERIFICATION - PLATES.docx"
_SCRIBE_SUBFOLDER = "PRODUCTION PAPERWORK"


def _scribe_doc_filename(plate: bool) -> str:
    """The scribe-verification form for this run's mode."""
    return _SCRIBE_DOC_FILENAME_PLATES if plate else _SCRIBE_DOC_FILENAME_SHAPES


def _base_qtdr(override: str = "") -> Path:
    """911 QTDR root. Override wins; otherwise auto-discover across every
    OneDrive path variant. Falls back to the canonical default path (which
    may not exist) so the caller's existence check reports something useful."""
    root = sdk.resolve_911_qtdr_root(override)
    if root is not None:
        return root
    return sdk.pilot_program_roots()[0] / "911 QTDR"


def _forecast_dir(override: str = "") -> Path:
    """Forecast and Inventory Reports root. Override wins; otherwise auto-discover."""
    root = sdk.resolve_forecast_dir(override)
    if root is not None:
        return root
    return sdk.pilot_program_roots()[0] / "Forecast and Inventory Reports"


def _template_dir(qtdr_override: str = "",
                  template_subdir: str = _DEFAULT_TEMPLATE_SUBDIR) -> Path:
    """Template directory, relative to the 911 QTDR root."""
    return _base_qtdr(qtdr_override) / template_subdir


# ---------------------------------------------------------------------------
# BATCH LIST helpers
# ---------------------------------------------------------------------------

def _find_batch_list(batch_folder: Path, batch_number: str) -> Path:
    """
    Locate the BATCH LIST excel inside the batch folder.
    Expected name: "<batch_number> BATCH LIST.xlsx" (case-insensitive).
    Falls back to any .xlsx containing 'BATCH LIST' if exact name not found.
    """
    exact = batch_folder / f"{batch_number} BATCH LIST.xlsx"
    if sdk.exists(exact):
        return exact

    for f in batch_folder.iterdir():
        if (sdk.is_file(f)
                and f.suffix.lower() == ".xlsx"
                and "BATCH LIST" in f.name.upper()
                and not f.name.startswith("~")):
            return f

    raise FileNotFoundError(
        f"No BATCH LIST file found in {batch_folder}. "
        f"Expected '{batch_number} BATCH LIST.xlsx'."
    )


def _find_header_col(ws, header_name: str, header_row: int):
    """
    Scan a specific row for a column whose value matches header_name
    (case-insensitive, stripped). Returns the 1-based column index or None.
    """
    for col in range(1, ws.max_column + 1):
        val = ws.cell(header_row, col).value
        if val is not None and str(val).strip().upper() == header_name.upper():
            return col
    return None


def _batch_sheet(wb, batch_list_path: Path):
    """The BATCH LIST's 'BATCH' sheet, or the visible sheet holding its
    headers when it was renamed - never just the one left open (v2.6.2)."""
    ws = sdk.sheet_by_headers(wb, ["Nest Pkg Nbr", "DYPN"], name="BATCH")
    if ws is None:
        wb.close()
        raise sdk.UserFacingError(
            f"{batch_list_path.name} has no 'BATCH' sheet.",
            "Check that the sheet with the 'Nest Pkg Nbr' and 'DYPN' columns "
            "is still there and isn't hidden, then run this again.")
    return ws


def _get_unique_nests_from_batch_list(batch_list_path: Path) -> list:
    """
    Read the BATCH LIST 'BATCH' sheet.
    Headers in row 3, data from row 4.
    Locates 'Nest Pkg Nbr' column by header name (case-insensitive).
    Returns the unique nest numbers matching _NEST_RE, sorted in
    Windows Explorer ascending order so the selection dialog and processing
    follow the same ordering the operator sees in the file system.
    """
    wb = sdk.load_workbook_resilient(batch_list_path, data_only=True)
    ws = _batch_sheet(wb, batch_list_path)

    nest_col = _find_header_col(ws, "Nest Pkg Nbr", header_row=3)
    if nest_col is None:
        wb.close()
        raise ValueError(
            f"Could not find 'Nest Pkg Nbr' column header in row 3 of {batch_list_path.name}."
        )

    seen = []
    seen_set = set()
    for row in range(4, ws.max_row + 1):
        val = ws.cell(row, nest_col).value
        if val is not None:
            val = str(val).strip()
            if val and _NEST_RE.match(val) and val not in seen_set:
                seen_set.add(val)
                seen.append(val)

    wb.close()
    return _windows_natural_sorted(seen)


# ---------------------------------------------------------------------------
# DYPN QTY verification against the nest packet PDFs
#
# Upstream BATCH LISTs sometimes ship with the 'DYPN QTY' and
# 'Material Amount (Total)' headers swapped, so the column labeled
# 'DYPN QTY' carries material amounts and vice versa (first confirmed in
# GX030, Jun 2026). The packet PDF's SUMMARY OF NEST page is the ground
# truth for per-part quantities, so before pasting batch rows we check
# both candidate columns against the packets, use whichever column the
# packets agree with, and repair the swapped headers in the BATCH LIST.
# ---------------------------------------------------------------------------

_SUMMARY_REF_RE = re.compile(r'^\d{1,4}$')
# A work order. Measured over 755 summary rows in 128 recent packets, there are
# exactly three shapes: 'XX700969' and 'X4604973' on shape batches, and
# '3X24-814' on PLATE batches. The pattern was shape-only until v2.3.0, so on a
# plate nest every '3X24-###' row failed the window test and the QTY check
# silently never ran for it (L022 5CDBBM: 4 of 34 rows read). Kept TIGHT on
# purpose: REF is '00' on every row of a shape packet, so nothing but these
# patterns stops a window that slipped two lines from reading a part number as
# a work order.
_SUMMARY_WO_RE = re.compile(r'^(?:[A-Z]{1,2}\d{5,8}|\d[A-Z]\d{1,3}-\d{2,5})$',
                            re.IGNORECASE)
_SUMMARY_PART_RE = re.compile(r'^[A-Z0-9][A-Z0-9.\-]{3,}$', re.IGNORECASE)


def _as_int(value):
    """Coerce a cell/PDF value to int, or None if it isn't numeric."""
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def _parse_packet_summary_qtys(pdf_path: Path) -> dict:
    """
    Parse the SUMMARY OF NEST table(s) in a nest packet PDF.

    Returns {(PART NUMBER, WORK ORDER): qty} (keys uppercased, qty summed
    across duplicate rows) IN THE PACKET'S OWN ORDER - dicts keep insertion
    order, and v2.3.0 sorts the nest's rows by it. The table renders as a flat
    line sequence -- REF / PART NUMBER / QTY / WORK ORDER / SK headers, then
    per part:
      <ref int> <part number> <qty int> <work order> [sk]
    -- so rows are recovered by sliding a 4-line window over the page text
    and keeping windows that match that shape.
    """
    qtys = {}
    if not PYMUPDF_AVAILABLE:
        return qtys
    sdk.ensure_local(pdf_path)  # OneDrive placeholder -> download first (Hard Rule 13)
    doc = fitz.open(sdk.long_path(pdf_path))
    try:
        for page in doc:
            text = page.get_text()
            if "SUMMARY OF NEST" not in text.upper():
                continue
            lines = [ln.strip() for ln in text.splitlines()]
            i = 0
            while i + 3 < len(lines):
                ref, part, qty, wo = lines[i:i + 4]
                if (_SUMMARY_REF_RE.match(ref)
                        and _SUMMARY_PART_RE.match(part)
                        and not _SUMMARY_REF_RE.match(part)
                        and _SUMMARY_REF_RE.match(qty)
                        and _SUMMARY_WO_RE.match(wo)):
                    key = (part.upper(), wo.upper())
                    qtys[key] = qtys.get(key, 0) + int(qty)
                    i += 4
                else:
                    i += 1
    finally:
        doc.close()
    return qtys


def _find_header_col_prefix(ws, prefix: str, header_row: int):
    """Like _find_header_col but matches on a case-insensitive prefix, so
    'Material Amount (Total)' and any future suffix variants both hit."""
    for col in range(1, ws.max_column + 1):
        val = ws.cell(header_row, col).value
        if val is not None and str(val).strip().upper().startswith(prefix.upper()):
            return col
    return None


def _resolve_dypn_qty_col(batch_list_path: Path, nest_packages_folder: Path,
                          nests: list, log, cancel_event=None) -> tuple:
    """
    Decide which BATCH LIST column truly holds the DYPN quantities by
    scoring the column labeled 'DYPN QTY' and the one labeled
    'Material Amount (Total)' against every available packet PDF's
    SUMMARY OF NEST quantities (keyed by DYPN + Work Order).

    Returns (qty_col, swap_with, packet_qtys):
      qty_col     -- 1-based column to read DYPN QTY from
      swap_with   -- column whose header must be swapped with qty_col in
                     the BATCH LIST file (None when the label is correct)
      packet_qtys -- {nest: {(part, wo): qty}} for later per-row warnings
    Falls back to the labeled column (with a warning) when there is
    nothing to verify against.
    """
    HEADER_ROW = 3
    wb = sdk.load_workbook_resilient(batch_list_path, data_only=True)
    ws = _batch_sheet(wb, batch_list_path)

    col_labeled = _find_header_col(ws, "DYPN QTY", HEADER_ROW)
    col_mat = _find_header_col_prefix(ws, "Material Amount", HEADER_ROW)
    col_dypn = _find_header_col(ws, "DYPN", HEADER_ROW)
    col_wo = _find_header_col(ws, "Work Order", HEADER_ROW)
    col_nest = _find_header_col(ws, "Nest Pkg Nbr", HEADER_ROW)

    packet_qtys = {}
    for nest in nests:
        sdk.raise_if_cancelled(cancel_event)
        pdf = _find_nest_pdf(nest_packages_folder, nest)
        if pdf is None:
            log(f"  WARNING: No packet PDF for nest {nest} -- skipping it in QTY verification.")
            continue
        try:
            qmap = _parse_packet_summary_qtys(pdf)
        except Exception as e:
            log(f"  WARNING: Could not parse {pdf.name} for quantities: {e}")
            continue
        if qmap:
            packet_qtys[nest] = qmap
        else:
            log(f"  WARNING: No SUMMARY OF NEST quantities found in {pdf.name}.")

    if col_labeled is None or None in (col_dypn, col_wo, col_nest) or not packet_qtys:
        wb.close()
        log("  WARNING: Could not verify the DYPN QTY column against the nest "
            "packets -- using the column labeled 'DYPN QTY' as-is.")
        return col_labeled, None, packet_qtys

    match_labeled = match_mat = compared = 0
    for row in range(HEADER_ROW + 1, ws.max_row + 1):
        nest_val = ws.cell(row, col_nest).value
        qmap = packet_qtys.get(str(nest_val).strip()) if nest_val is not None else None
        if not qmap:
            continue
        key = (str(ws.cell(row, col_dypn).value).strip().upper(),
               str(ws.cell(row, col_wo).value).strip().upper())
        pdf_qty = qmap.get(key)
        if pdf_qty is None:
            continue
        compared += 1
        if _as_int(ws.cell(row, col_labeled).value) == pdf_qty:
            match_labeled += 1
        if col_mat is not None and _as_int(ws.cell(row, col_mat).value) == pdf_qty:
            match_mat += 1

    mat_header = str(ws.cell(HEADER_ROW, col_mat).value).strip() if col_mat else ""
    wb.close()

    if compared == 0:
        log("  WARNING: No BATCH LIST rows could be matched to the nest packets "
            "(DYPN/Work Order mismatch?) -- using the column labeled 'DYPN QTY' as-is.")
        return col_labeled, None, packet_qtys

    log(f"  'DYPN QTY' column matches the packets on {match_labeled}/{compared} rows; "
        f"'{mat_header or 'Material Amount'}' on {match_mat}/{compared}.")

    if match_mat > match_labeled:
        log(f"  Headers are SWAPPED: true DYPN QTY is column "
            f"{get_column_letter(col_mat)} ('{mat_header}').")
        return col_mat, col_labeled, packet_qtys

    if match_labeled == 0:
        log("  WARNING: NEITHER column matches the packet quantities -- "
            "using the column labeled 'DYPN QTY'; verify the paperwork by hand.")
    else:
        log("  Verified: the column labeled 'DYPN QTY' holds the true quantities.")
    return col_labeled, None, packet_qtys


def _swap_batch_list_headers(batch_list_path: Path, col_a: int, col_b: int, log):
    """
    Swap the two row-3 header cells in the BATCH LIST file so 'DYPN QTY'
    sits over the column that actually matches the nest packets. A locked
    file (open in Excel) is non-fatal: setup still reads the verified
    column either way, only the on-disk label stays wrong.
    """
    try:
        wb = sdk.load_workbook_resilient(batch_list_path)
        ws = _batch_sheet(wb, batch_list_path)
        a, b = ws.cell(3, col_a).value, ws.cell(3, col_b).value
        ws.cell(3, col_a).value = b
        ws.cell(3, col_b).value = a
        sdk.save_workbook(wb, batch_list_path)
        wb.close()
        log(f"  Swapped BATCH LIST headers: '{b}' <-> '{a}' "
            f"(cols {get_column_letter(col_a)}/{get_column_letter(col_b)}).")
        return True
    except PermissionError:
        log("  WARNING: BATCH LIST is open or locked -- headers NOT swapped. "
            "Close it and re-run, or swap the two headers by hand.")
        return False
    except Exception as e:
        log(f"  WARNING: Could not swap BATCH LIST headers: {e}")
        return False


def _get_batch_rows_for_nest(batch_list_path: Path, nest_number: str,
                             qty_col_override: int = None) -> list:
    """
    Read the BATCH LIST 'BATCH' sheet and return rows matching nest_number
    in the 'Nest Pkg Nbr' column.

    Headers in row 3, data from row 4.
    Pulls these columns by header name (case-insensitive):
      Work Order, DYPN, Material, DYPN QTY, Nest Pkg Nbr, SCOPE OF WORK

    qty_col_override, when given, is the packet-verified DYPN QTY column
    from _resolve_dypn_qty_col and is used instead of the 'DYPN QTY'
    header lookup (the header can sit on the wrong column upstream).

    Returns list of 6-tuples in that order.
    """
    wb = sdk.load_workbook_resilient(batch_list_path, data_only=True)
    ws = _batch_sheet(wb, batch_list_path)

    HEADER_ROW = 3

    col_work_order = _find_header_col(ws, "Work Order",    HEADER_ROW)
    col_dypn       = _find_header_col(ws, "DYPN",          HEADER_ROW)
    col_material   = _find_header_col(ws, "Material",      HEADER_ROW)
    col_dypn_qty   = qty_col_override if qty_col_override is not None \
        else _find_header_col(ws, "DYPN QTY", HEADER_ROW)
    col_nest       = _find_header_col(ws, "Nest Pkg Nbr",  HEADER_ROW)
    col_scope      = _find_header_col(ws, "SCOPE OF WORK", HEADER_ROW)

    missing = [name for name, col in [
        ("Work Order",    col_work_order),
        ("DYPN",          col_dypn),
        ("Material",      col_material),
        ("DYPN QTY",      col_dypn_qty),
        ("Nest Pkg Nbr",  col_nest),
        ("SCOPE OF WORK", col_scope),
    ] if col is None]

    if missing:
        wb.close()
        raise ValueError(
            f"Could not find these column headers in row 3 of {batch_list_path.name}: "
            + ", ".join(missing)
        )

    rows = []
    for row in range(4, ws.max_row + 1):
        nest_val = ws.cell(row, col_nest).value
        if nest_val is not None and str(nest_val).strip().upper() == nest_number.upper():
            rows.append((
                ws.cell(row, col_work_order).value,
                ws.cell(row, col_dypn).value,
                ws.cell(row, col_material).value,
                ws.cell(row, col_dypn_qty).value,
                ws.cell(row, col_nest).value,
                ws.cell(row, col_scope).value,
            ))

    wb.close()
    return rows


def _order_rows_like_packet(batch_rows: list, pmap: dict) -> tuple:
    """
    (rows, moved): the nest's BATCH LIST rows re-ordered to match the packet's
    SUMMARY OF NEST (v2.3.0, floor feedback 2026-09-18 - QA walks the parts in
    packet order at final inspection, and the SCRIBE VERIFICATION sheet and the
    inspection sheets both follow NEST order). Measured before building: the
    BATCH LIST order differed from the packet on 20 of 35 recent nests.

    A row the packet summary does not list keeps its BATCH LIST place among the
    other unlisted rows and goes AFTER the listed ones - never dropped. With no
    packet summary at all the rows come back untouched. `moved` is True when
    the order actually changed.
    """
    if not pmap or not batch_rows:
        return batch_rows, False
    rank = {key: n for n, key in enumerate(pmap)}
    def _key(item):
        idx, (wo, dypn, *_rest) = item
        k = (str(dypn).strip().upper(), str(wo).strip().upper())
        return (0, rank[k], idx) if k in rank else (1, 0, idx)
    ordered = [row for _i, row in sorted(enumerate(batch_rows), key=_key)]
    return ordered, ordered != list(batch_rows)


def _paste_batch_rows_into_nest(nest_ws, batch_rows: list):
    """
    Paste batch_rows into NEST sheet cols F-K (6-11) starting at row 4.
    Each item is a 6-tuple:
      (Work Order, DYPN, Material, DYPN QTY, Nest Pkg Nbr, SCOPE OF WORK)
    """
    for i, row_data in enumerate(batch_rows):
        dest_row = 4 + i
        for j, val in enumerate(row_data):
            nest_ws.cell(dest_row, 6 + j).value = val  # F=6 through K=11


# Yellow fill marking a DYPN QTY cell that disagrees with the nest packet.
_QTY_MISMATCH_FILL = PatternFill("solid", fgColor="FFFF00")

# v2.5.0 (floor feedback 2026-10-19: two batches shipped with "the items that
# should have been referenced from the 911 Forecast missing"). Both nests were
# simply not in the Working Forecast List yet when they were set up -- the app
# warned in the console and then handed over a workbook whose three forecast
# columns are silently blank, after reporting a clean run. The gap is now
# carried BY THE ARTEFACT: the cells that would have held the values are
# filled and annotated, so the blank is visibly a known gap rather than an
# oversight, and the run no longer reports a plain success (see
# sdk.set_run_outcome at the end of run()).
_FORECAST_GAP_FILL = PatternFill("solid", fgColor="FFFF00")
_FORECAST_GAP_COLS = (1, 2, 3)   # NEST A/B/C: FORECAST PO / PO LINE / BATCH


def _flag_forecast_gap(nest_ws, nest: str, sheet_title: str, log) -> None:
    """Mark NEST A4:C4 as a known forecast gap: yellow fill plus one comment
    on A4 saying why it is blank and how to fill it.

    Row 4 only -- that is the row the forecast values land on, and
    _fill_nest_part_rows replicates it down the part rows, so a reader who
    sees blanks below is looking at the same single gap.
    """
    note = (f"No row for nest {nest} in the Working Forecast List "
            f"('{sheet_title}' sheet) when this nest was set up on "
            f"{_dt.date.today():%Y-%m-%d}.\n\n"
            "These three columns were left BLANK on purpose - nothing was "
            "guessed. Once the nest is in the forecast, re-run 911 Setup on "
            "it with ONLY 'Nest Workbook Data' ticked to fill them in; that "
            "leaves the rest of this workbook alone.")
    for col in _FORECAST_GAP_COLS:
        cell = nest_ws.cell(4, col)
        if isinstance(cell, MergedCell):
            continue
        cell.fill = _FORECAST_GAP_FILL
    anchor = nest_ws.cell(4, _FORECAST_GAP_COLS[0])
    if not isinstance(anchor, MergedCell) and anchor.comment is None:
        anchor.comment = Comment(note, "TechDeck", height=160, width=320)
    log(f"  Flagged NEST A4:C4 yellow in the workbook with a note explaining "
        f"the gap.")


def _flag_qty_mismatches(nest_ws, batch_rows: list, pmap: dict, nest: str,
                         workbook_name: str, log, mismatches: list,
                         unverified: list):
    """
    Compare each pasted batch row's qty against the nest packet's
    SUMMARY OF NEST quantities (pmap, keyed (DYPN, WORK ORDER) upper).

    A row whose qty disagrees with the packet gets THE PACKET'S qty written
    into its DYPN QTY cell (NEST col I), filled yellow, plus a console warning
    naming both numbers (v2.3.0, floor feedback 2026-09-18: QA checks the
    scribe sheet against the nest package, so the package is the number that
    has to be on it; until then the BATCH LIST value was kept). A row absent
    from a non-empty packet summary keeps the BATCH LIST qty and is reported
    as unverifiable. Both are appended to the run-level mismatches /
    unverified lists that feed the end-of-run summary block.
    """
    for i, (wo, dypn, _mat, qty, _nestval, _scope) in enumerate(batch_rows):
        pdf_qty = pmap.get((str(dypn).strip().upper(),
                            str(wo).strip().upper()))
        if pdf_qty is None:
            if pmap:
                unverified.append((nest, dypn, wo, qty))
                log(f"  WARNING: {dypn} / {wo} is not in the nest packet "
                    f"summary -- qty {qty} could NOT be verified.")
        elif _as_int(qty) != pdf_qty:
            mismatches.append((nest, dypn, wo, qty, pdf_qty))
            nest_ws.cell(4 + i, 9).value = pdf_qty             # col I = DYPN QTY
            nest_ws.cell(4 + i, 9).fill = _QTY_MISMATCH_FILL
            log(f"  WARNING: QTY MISMATCH for {dypn} / {wo}: BATCH LIST says "
                f"{qty}, nest packet says {pdf_qty} -- the packet's {pdf_qty} "
                f"was written, highlighted yellow in {workbook_name}.")


def _center_nest_sheet(nest_ws, num_parts: int = 0) -> int:
    """Center the whole NEST tab (v2.2.1, floor feedback 2026-09-18: "the top
    portion is centered and then further down it's left aligned").

    Both SACO templates (shape AND plate) only carry center alignment on a
    patch of the sheet: A-E down to row 25, and the batch-list columns F-K on
    the first few rows only. Everything the app pastes below that patch lands
    on unformatted cells, so a short nest looks right and a long one turns
    left-aligned partway down. Rather than depend on how far someone dragged
    the formatting in the template, the app centers the sheet itself:

      - every cell that holds a value, anywhere on the tab, and
      - the full data table (A..K) for every part row, blank cells included,
        so a value typed in by hand later is centered too.

    Only `horizontal` changes - wrap, vertical and the rest are kept. Merged
    follower cells carry no style of their own and are skipped. Returns the
    number of cells changed."""
    last_row = max(nest_ws.max_row, 3 + max(num_parts, 0))
    last_col = max(nest_ws.max_column, 11)
    table_last_row = 3 + max(num_parts, 0)
    changed = 0
    for row in nest_ws.iter_rows(min_row=1, max_row=last_row, max_col=last_col):
        for cell in row:
            if isinstance(cell, MergedCell):
                continue
            in_table = 4 <= cell.row <= table_last_row and cell.column <= 11
            if cell.value in (None, "") and not in_table:
                continue
            if cell.alignment.horizontal == "center":
                continue
            al = copy(cell.alignment)
            al.horizontal = "center"
            cell.alignment = al
            changed += 1
    return changed


def _fill_nest_part_rows(nest_ws, num_parts: int):
    """
    Replicate the row-4 header values (cols A-E: forecast PO/line/batch, MIL
    spec, material type) down to every part row so each part's row is fully
    populated.

    The template ships D5:E.. as formulas keyed off column C (=IF(C5<>"",
    $D$4,"")). Column C is the forecast BATCH, which is blank whenever the
    forecast has no matching row, so those formulas resolve to "" and the
    MIL spec / material never appear below row 4. We overwrite the formula
    cells (and fill any blank A-C cell) with the literal row-4 value.

    A-C cells that already hold real forecast data are left untouched (only
    blanks are filled); D-E formula cells are always replaced with the literal
    nest-level value, matching the template's own intent that MIL spec and
    material repeat per row.

    The SCRIBE VERIFICATION sheet is entirely formula-driven off NEST
    (D3=IF(ISBLANK(NEST!D5),"",NEST!D5), etc.), so filling NEST fills SCRIBE
    too once Excel recalculates (the inspection-sheet COM save does this).
    """
    if num_parts <= 1:
        return
    header = [nest_ws.cell(4, c).value for c in range(1, 6)]  # A4..E4
    for i in range(1, num_parts):
        row = 4 + i
        for c in range(1, 6):
            cur = nest_ws.cell(row, c).value
            is_blank = (
                cur is None
                or (isinstance(cur, str) and (cur.strip() == "" or cur.startswith("=")))
            )
            if is_blank:
                nest_ws.cell(row, c).value = header[c - 1]


# ---------------------------------------------------------------------------
# Step 3b: EB's NC (DSTV) files -> {nest}\Linear Inch Calcs\NC_DSTV\
#
# v2.5.0, floor feedback 2026-10-19 - two asks that turned out to be one job:
#   "create a folder in the nest folders called 'Linear Inch Calcs' and have
#    it contain a subfolder called 'NC_DSTV'", and
#   "extract the NC files for a respective batch from the 'DSTV FILES' folder
#    ... each NC file is contained in its own folder and it can get very
#    tedious to copy/paste each individual file on the larger batches."
#
# Layout, surveyed over all 225 live 911 batches (2026-10-19):
#   {batch}\DTSV FILES\X{nest}S\{work order}\{part}.NC
# The batch-level folder is spelled 'DTSV FILES' on 68 batches, 'DSTV FILES'
# on 4 and 'DSTV FILES-COMPLETE' on 4 - matched by what the name CONTAINS,
# never by a literal. The nest folder is X + the nest id + S ('X504047S', and
# 'XP07819S' / 'XS20085S' for lettered nests - same rule). 4,120 NC files sit
# one to two levels under the nest folder, so the walk is recursive and the
# result is FLAT, which is what the copy/paste by hand produces.
#
# Flattening can collide: 126 of 697 real nest folders hold two NC files with
# the same name in different work-order folders, and 353 of those 380 pairs
# are DIFFERENT FILES (only 27 are byte-identical). A flat copy that
# overwrote on a name clash would therefore have silently lost real parts, so
# nothing is ever overwritten: an identical file is skipped and a differing
# one is kept under '{work order}_{name}'. Both are counted in the log.
#
# This deliberately writes into a NEW 'NC_DSTV' subfolder and never touches a
# sibling: the nests that already have a 'Linear Inch Calcs' folder keep their
# hand-made 'DSTVs' folder (those hold the Voortman-programmed exports, not
# these EB-generated ones) and the filled calc workbooks beside it.
#
# EB's file names are KEPT, confirmed by the requester 2026-10-21: "we use
# changing it as a way to track work progress", so renaming them to the work
# order (the way the hand-made DSTVs folder does) would destroy that signal.
# The yard remnant is NOT copied, same message: "we do not use that file for
# anything." See _extract_nest_nc_files for why that is matched on the folder.
# ---------------------------------------------------------------------------

_LINEAR_INCH_DIRNAME = "Linear Inch Calcs"
_NC_DSTV_DIRNAME = "NC_DSTV"
# EB files each nest's remnant under a 'yard' folder. The requester asked for
# it to be left behind (2026-10-21): "we do not use that file for anything."
_NC_YARD_DIRNAME = "yard"
_NC_DEST_LABEL = f"{_LINEAR_INCH_DIRNAME}\\{_NC_DSTV_DIRNAME}"


def _find_dstv_root(batch_folder: Path):
    """The batch's DSTV/DTSV files folder, or None. Direct children only."""
    try:
        children = sorted(batch_folder.iterdir())
    except OSError:
        return None
    best = None
    for child in children:
        if not sdk.is_dir(child):          # Hard Rule 14: raw .is_dir() lies
            continue
        name = child.name.upper()
        if "DSTV" not in name and "DTSV" not in name:
            continue
        # A '-COMPLETE' copy is a parallel archive; prefer the plain folder
        # when both are present, but take whatever exists.
        if best is None or len(child.name) < len(best.name):
            best = child
    return best


def _find_nest_dstv_dir(dstv_root: Path, nest: str):
    """The 'X{nest}S' folder for this nest, or None. Matched case-insensitively,
    falling back to any folder whose name contains the nest id so a stray
    suffix still resolves."""
    want = f"X{nest}S".upper()
    fallback = None
    try:
        children = sorted(dstv_root.iterdir())
    except OSError:
        return None
    for child in children:
        if not sdk.is_dir(child):          # Hard Rule 14
            continue
        name = child.name.upper()
        if name == want:
            return child
        if fallback is None and nest.upper() in name:
            fallback = child
    return fallback


def _extract_nest_nc_files(batch_folder: Path, nest: str, dstv_root, log,
                           cancel_event=None) -> int:
    """Copy every .NC file for `nest` into
    {batch}\\{nest}\\Linear Inch Calcs\\NC_DSTV\\, flat. Returns the number
    copied. A nest with no NC files is a warning, not a stop - the folder is
    still created, because the ask was for the folder as much as the files.
    """
    dest_dir = batch_folder / nest / _LINEAR_INCH_DIRNAME / _NC_DSTV_DIRNAME
    sdk.ensure_dir(dest_dir)

    if dstv_root is None:
        log(f"  WARNING: no DSTV/DTSV files folder in this batch - "
            f"{nest}\\{_NC_DEST_LABEL} was created empty.")
        return 0

    nest_dir = _find_nest_dstv_dir(dstv_root, nest)
    if nest_dir is None:
        log(f"  WARNING: no 'X{nest}S' folder under {dstv_root.name} - "
            f"{nest}\\{_NC_DEST_LABEL} was created empty.")
        return 0

    sources = []
    left_in_yard = 0
    for path in sorted(nest_dir.rglob("*")):
        sdk.raise_if_cancelled(cancel_event)   # Hard Rule 14
        if not (sdk.is_file(path) and path.suffix.lower() == ".nc"):  # Hard Rule 14
            continue
        # The yard remnant is deliberately left behind (requester, 2026-10-21:
        # "we do not use that file for anything"). Matched on the FOLDER, not
        # the file name: surveying 60 live batches / 3,635 .NC files found 150
        # under a 'yard' folder and the same 150 named 'Rem. Sq..NC', so the
        # two rules pick identically today - but the folder is the structural
        # fact, and a name rule could drop a real part one day.
        if any(p.lower() == _NC_YARD_DIRNAME
               for p in path.relative_to(nest_dir).parts[:-1]):
            left_in_yard += 1
            continue
        sources.append(path)

    if not sources:
        extra = (f" ({left_in_yard} yard remnant(s) left behind)"
                 if left_in_yard else "")
        log(f"  WARNING: no .NC files under {dstv_root.name}\\{nest_dir.name} - "
            f"{nest}\\{_NC_DEST_LABEL} was created empty.{extra}")
        return 0

    copied = skipped = renamed = 0
    for src in sources:
        sdk.raise_if_cancelled(cancel_event)
        dest = dest_dir / src.name
        if sdk.is_file(dest):
            try:
                sdk.ensure_local(src)
                same = (src.stat().st_size == dest.stat().st_size
                        and src.read_bytes() == dest.read_bytes())
            except OSError:
                same = False
            if same:
                skipped += 1
                continue
            # Different file, same name: keep both, named by the work-order
            # folder it came from. Nothing is ever overwritten.
            dest = dest_dir / f"{src.parent.name}_{src.name}"
            if sdk.is_file(dest):
                skipped += 1
                continue
            renamed += 1
        try:
            sdk.copy_resilient(src, dest, log)   # hydrates + long-paths (HR 13/14)
            copied += 1
        except Exception as exc:
            log(f"  WARNING: could not copy {src.name}: {exc}")

    detail = []
    if renamed:
        detail.append(f"{renamed} renamed to avoid a name clash")
    if skipped:
        detail.append(f"{skipped} already there")
    if left_in_yard:
        detail.append(f"{left_in_yard} yard remnant(s) left behind")
    log(f"  NC files: {copied} copied into {nest}\\{_NC_DEST_LABEL}"
        + (f" ({', '.join(detail)})" if detail else ""))
    return copied


# ---------------------------------------------------------------------------
# Step 5: Working Forecast List -> NEST cols A-C
# ---------------------------------------------------------------------------

def _nest_matches(cell_val, target_upper: str) -> bool:
    """True if a forecast 'Nest' cell equals the batch-list nest. Compares as
    upper/stripped strings AND as integers, so a nest stored as a number
    (503712, or even 503712.0 on some machines) matches the string '503712'."""
    if cell_val is None:
        return False
    if str(cell_val).strip().upper() == target_upper:
        return True
    a, b = _as_int(cell_val), _as_int(target_upper)
    return a is not None and a == b


def _locate_forecast(forecast_wb, log):
    """Find the 911 forecast sheet, its header row, the 'Nest' match column, and
    the PO/Line/Batch output columns -- all by HEADER NAME (Hard Rules 1 & 2),
    never a fixed index, so an inserted/moved column can't silently break the
    lookup. Returns (ws, header_row, nest_col, (po, line, batch)). Raises a clear
    error if the sheet or the 'Nest' column is absent -- failing loudly beats
    silently leaving every nest's columns A-C blank."""
    ws = None
    for name in forecast_wb.sheetnames:
        if name.strip().lower() == "911 forecast":
            ws = forecast_wb[name]
            break
    if ws is None:                       # tolerate a renamed-but-recognizable sheet
        # Fuzzy fallback scans VISIBLE sheets only - a hidden old copy
        # ("Copy of 911 Forecast") must never shadow the live sheet.
        for name in sdk.visible_sheetnames(forecast_wb):
            low = name.lower()
            if "911" in low and "forecast" in low:
                ws = forecast_wb[name]
                break
    if ws is None:
        raise RuntimeError(
            "Could not find a '911 Forecast' sheet in the Working Forecast List. "
            f"Sheets present: {forecast_wb.sheetnames}")

    header_row = nest_col = None
    for r in range(1, min(ws.max_row, 8) + 1):
        col = _find_header_col(ws, "Nest", r)
        if col is not None:
            header_row, nest_col = r, col
            break
    if nest_col is None:
        raise RuntimeError(
            f"Could not find a 'Nest' column header in the '{ws.title}' sheet of "
            "the Working Forecast List (looked in the first 8 rows).")

    po = _find_header_col(ws, "PO", header_row) or 1
    line = _find_header_col(ws, "Line", header_row) or 2
    batch = _find_header_col_prefix(ws, "Batch", header_row) or 3
    # TRACE/MIC feeds the plate SCRIBE sheet's UNIQUE - TRACE column. Optional
    # (None when the column is missing) so a shape run never depends on it.
    trace = (_find_header_col(ws, "TRACE/MIC", header_row)
             or _find_header_col_prefix(ws, "TRACE", header_row))
    log(f"  Forecast lookup: sheet '{ws.title}', nest column "
        f"{get_column_letter(nest_col)} (headers in row {header_row}); A/B/C <- "
        f"{get_column_letter(po)}/{get_column_letter(line)}/{get_column_letter(batch)}"
        + (f"; trace <- {get_column_letter(trace)}." if trace else "."))
    return ws, header_row, nest_col, (po, line, batch, trace)


def _copy_forecast_rows(ws, header_row: int, nest_col: int,
                        out_cols: tuple, nest_number: str) -> list:
    """All (PO, Line, Batch, Trace) tuples whose 'Nest' cell matches
    nest_number, read from the header-located columns (see _locate_forecast).
    Tolerant of nests stored as int/str/float. PO/Line/Batch land in NEST
    cols A/B/C; Trace (None when the forecast has no TRACE/MIC column) feeds
    the plate SCRIBE sheet."""
    target = str(nest_number).strip().upper()
    po, line, batch, trace = out_cols
    rows = []
    for row in range(header_row + 1, ws.max_row + 1):
        if _nest_matches(ws.cell(row, nest_col).value, target):
            rows.append((
                ws.cell(row, po).value,
                ws.cell(row, line).value,
                ws.cell(row, batch).value,
                ws.cell(row, trace).value if trace else None,
            ))
    return rows


def _paste_forecast_into_nest(nest_ws, forecast_rows: list):
    """
    Paste forecast_rows into NEST sheet cols A, B, C starting at row 4.
    (The trace element rides along for the SCRIBE sheet; it is not a NEST column.)
    """
    for i, (a, b, c, _trace) in enumerate(forecast_rows):
        dest_row = 4 + i
        nest_ws.cell(dest_row, 1).value = a
        nest_ws.cell(dest_row, 2).value = b
        nest_ws.cell(dest_row, 3).value = c


def _fit_scribe_table(wb, num_parts: int, log) -> int:
    """
    Make the SCRIBE VERIFICATION table exactly `num_parts` rows long (v2.3.0,
    floor feedback 2026-09-18: "it seems to be fixed to 25 rows and on larger
    batches there are not enough lines"). Returns the data-row count it set.

    Both SACO templates - shape AND plate - ship the sheet as an Excel table
    `A1:?25` (24 part rows) of formulas mirroring NEST rows 4-27; part 25
    onward simply never appeared (4 of 35 recent nests have more than 24
    parts, up to 37). Growing: each new row is the row above it with every
    NEST row reference moved down one, styles copied. Shrinking: the spare
    formula rows are cleared, so a 6-part nest prints as 6 lines, not 24.

    The table ref and its autofilter move together (Excel repairs - loudly -
    a table whose two refs disagree). Everything is located by reading the
    sheet: the table is whichever one starts at row 1, columns come from its
    own ref - nothing is hardcoded to a template revision. Never raises.
    """
    try:
        ws = wb["SCRIBE VERIFICATION"] if "SCRIBE VERIFICATION" in wb.sheetnames else None
        if ws is None or num_parts < 1:
            return 0
        table = next((t for t in ws.tables.values()
                      if range_boundaries(t.ref)[1] == 1), None)
        if table is None:
            log("  WARNING: No table on the SCRIBE VERIFICATION sheet -- left as is.")
            return 0
        min_col, _r1, max_col, old_last = range_boundaries(table.ref)
        new_last = 1 + num_parts
        if new_last == old_last:
            return num_parts

        for row in range(old_last + 1, new_last + 1):          # grow
            for col in range(min_col, max_col + 1):
                src, dst = ws.cell(row - 1, col), ws.cell(row, col)
                val = src.value
                if isinstance(val, str) and val.startswith("="):
                    # NEST!I27 -> NEST!I28; absolute rows ($) are left alone
                    val = re.sub(r"(NEST!\$?[A-Z]{1,3})(\d+)",
                                 lambda m: f"{m.group(1)}{int(m.group(2)) + 1}", val)
                    dst.value = val
                # a literal (the plate sheet's hand-typed PART ID / trace) is not copied
                if src.has_style:
                    dst._style = copy(src._style)
            if ws.row_dimensions[row - 1].height is not None:
                ws.row_dimensions[row].height = ws.row_dimensions[row - 1].height
        for row in range(new_last + 1, old_last + 1):           # shrink
            for col in range(min_col, max_col + 1):
                ws.cell(row, col).value = None

        ref = (f"{get_column_letter(min_col)}1:"
               f"{get_column_letter(max_col)}{new_last}")
        table.ref = ref
        if table.autoFilter is not None:
            table.autoFilter.ref = ref
        log(f"  SCRIBE VERIFICATION table fitted to {num_parts} part row(s) "
            f"(was {old_last - 1}).")
        return num_parts
    except Exception as e:                                       # never cost the run
        log(f"  WARNING: Could not resize the SCRIBE VERIFICATION table: {e}")
        return 0


def _fill_scribe_trace(wb, forecast_rows: list, num_parts: int, log):
    """
    PLATE mode only: write the forecast's TRACE/MIC value into the SCRIBE
    VERIFICATION sheet's 'UNIQUE - TRACE' column, one value per part row.

    The plate template ships that column EMPTY (the shape template hardcodes
    it to "N/A" by formula, which is exactly the inaccuracy reported on
    2026-09-03: plate trace is real data, entered from the forecast). Rows
    beyond the forecast rows repeat the first row's trace, mirroring how
    _fill_nest_part_rows replicates row 4 down every part row. A blank
    forecast trace leaves the cell blank for manual entry -- never "N/A".

    Column is found by header NAME in row 1 (Hard Rule 1): the plate SCRIBE
    sheet has an extra PART ID column, so the position differs from shape.
    """
    ws = wb["SCRIBE VERIFICATION"] if "SCRIBE VERIFICATION" in wb.sheetnames else None
    if ws is None:
        log("  WARNING: No SCRIBE VERIFICATION sheet -- trace not written.")
        return
    trace_col = _find_header_col(ws, "UNIQUE - TRACE", header_row=1)
    if trace_col is None:
        log("  WARNING: No 'UNIQUE - TRACE' column on the SCRIBE VERIFICATION "
            "sheet -- trace not written.")
        return

    traces = [t for (_a, _b, _c, t) in forecast_rows]
    first = next((t for t in traces
                  if t is not None and str(t).strip() != ""), None)
    n_rows = max(num_parts, len(traces))
    if n_rows == 0 or (first is None and not traces):
        return

    written = 0
    for i in range(n_rows):
        val = traces[i] if i < len(traces) else first
        if val is None or str(val).strip() == "":
            val = first
        if val is None or str(val).strip() == "":
            continue
        ws.cell(2 + i, trace_col).value = val  # SCRIBE row 2 mirrors NEST row 4
        written += 1
    if written:
        log(f"  Trace -> SCRIBE '{get_column_letter(trace_col)}': "
            f"{written} row(s) from the forecast TRACE/MIC column.")
    else:
        log("  Forecast TRACE/MIC is blank for this nest -- UNIQUE - TRACE "
            "left blank for manual entry.")


# ---------------------------------------------------------------------------
# Step 6: PDF -> MIL spec + MATERIAL
#
# The authoritative source for both values is the MOVE TICKET page in the
# nest's own work packet, which carries explicit labeled fields:
#       MIL SPEC: MIL-S-22698
#       MATERIAL:
#       HSS
# (the value sits on the same line for MIL SPEC, the next line for MATERIAL).
#
# The previous version read MIL-S via a bare `MIL-S-\d+` scan across EVERY PDF
# in NEST PACKAGES (so a nest could inherit another nest's spec) and read the
# material from the PART SKETCH `MATL:` field -- which is blank on many parts,
# letting the old `MATL:\s*(\S+)` regex skip the blank and grab the next field
# label (e.g. "LVL:"). Both are fixed by scoping to the nest's own packet and
# reading the labeled MOVE TICKET fields.
# ---------------------------------------------------------------------------

_LABEL_RE = re.compile(r'^[A-Z][A-Z0-9 ./#-]*:')


def _looks_like_label(s: str) -> bool:
    """True if s reads as another field label (e.g. 'DRA REV:', 'LVL:')."""
    return bool(_LABEL_RE.match(s.strip()))


def _labeled_value(text: str, label: str):
    """
    Return the value following 'label:' in PDF text. Handles both
    'LABEL: value' (same line) and 'LABEL:\\nvalue' (value on the next line).
    Returns None when the field is blank or the following token is itself
    another field label.
    """
    pat = re.compile(
        re.escape(label) + r'\s*:[ \t]*(?P<same>[^\n]*)(?:\n[ \t]*(?P<next>[^\n]*))?',
        re.IGNORECASE,
    )
    m = pat.search(text)
    if not m:
        return None
    same = (m.group("same") or "").strip()
    if same and not _looks_like_label(same):
        return same
    nxt = (m.group("next") or "").strip()
    if nxt and not _looks_like_label(nxt):
        return nxt
    return None


def _find_nest_pdf(nest_packages_folder: Path, nest_number: str):
    """Return the PDF in NEST PACKAGES whose stem contains the nest number,
    or None. Shared by the MIL/MATERIAL read (Step 6) and the drawings
    extraction (Step 9) so both look at the same nest-scoped packet."""
    if not sdk.exists(nest_packages_folder):
        return None
    nest_upper = nest_number.upper()
    for f in nest_packages_folder.iterdir():
        if (sdk.is_file(f) and f.suffix.lower() == ".pdf"
                and nest_upper in f.stem.upper()):
            return f
    return None


def _extract_pdf_data(pdf_path: Path) -> tuple:
    """
    Parse a single nest packet PDF and return (mil_spec, matl_type, ferrous).

    MIL spec is read from the labeled 'MIL SPEC:' field, falling back to a
    bare 'MIL-S-...' token if the label is absent. Material is read from the
    labeled 'MATERIAL:' field only (no fallback -- a blank field stays blank).
    Ferrous is the MOVE TICKET's own 'FERROUS:' flag -- observed values on
    real packets: 'F' (ferrous steel: HSS, OSS, HY-80/100, STL), 'N'
    (non-ferrous: CRES, IN625, K-MONEL, CUNI, BRASS), 'A' (aluminum).
    Returns (None, None, None) if nothing is found.
    """
    if not PYMUPDF_AVAILABLE:
        raise ImportError(
            "PyMuPDF is required for PDF parsing. "
            "Install it with: pip install pymupdf"
        )

    sdk.ensure_local(pdf_path)  # OneDrive placeholder -> download first (Hard Rule 13)
    doc = fitz.open(sdk.long_path(pdf_path))
    full_text = "".join(page.get_text() for page in doc)
    doc.close()

    mil_spec = _labeled_value(full_text, "MIL SPEC")
    if not mil_spec:
        m = re.search(r'MIL-S-\S+', full_text, re.IGNORECASE)
        mil_spec = m.group(0) if m else None

    matl_type = _labeled_value(full_text, "MATERIAL")
    ferrous = _labeled_value(full_text, "FERROUS")

    return mil_spec, matl_type, ferrous


def _effective_mil_spec(mil_spec, ferrous, plate: bool):
    """
    The MIL spec value that goes to NEST D4.

    PLATE mode: the packet's own MOVE TICKET 'FERROUS:' flag decides.
      'F' (carbon)            -> the literal 'N/A' (coworker feedback 2026-09-03)
      'N' / 'A' (non-ferrous) -> None HERE, because the value is not one per
          nest: stainless, aluminum, copper nickel etc. DO need a MIL spec, and
          `_fill_part_mil_specs` writes each part row's own, read off that
          part's PART SKETCH labeling block (maintainer 2026-09-21). A part
          with no spec printed stays blank. v2.1.0-v2.2.1 wrote the MOVE
          TICKET's single spec down every row.
      flag missing            -> BLANK too (maintainer's rule, 2026-09-21: "can
          we tell ferrous from non-ferrous? if not, have the column blank").
          It is the rare case - 212 of 212 recent packets carry the flag
          (F 195, N 14, A 3, matching the material every time) - but when the
          app cannot tell, it must not guess a value someone has to catch.

    SHAPE mode: always the real spec, exactly as before.
    """
    if not plate:
        return mil_spec
    flag = str(ferrous).strip().upper() if ferrous else ""
    return "N/A" if flag == "F" else None


# Lines that can follow the labeling block's PART value without being a MIL spec.
_LABEL_NOT_A_SPEC = {"NC PROG", "HULL", "PART", "MIL-SPEC", "FINAL-INSP:",
                     "NOT TO SCALE", "FOR LABELING INFORMATION ONLY", "PART SKETCH"}
_PAGE_COUNTER_RE = re.compile(r"^\d+\s*/\s*\d+$")


def _parse_sketch_mil_specs(pdf_path: Path) -> dict:
    """
    {PART NUMBER (upper): (mil_spec, fer)} read off every PART SKETCH page of a
    nest packet (v2.3.0, maintainer 2026-09-21).

    Each part's sketch page ends in a 'FOR LABELING INFORMATION ONLY' block -
    four barcodes headed NC PROG / HULL / PART / MIL-SPEC with the value
    printed under each. It is the spec that goes on THAT part's label, so it is
    the per-part source for the MIL SPEC column; the MOVE TICKET field the app
    used until now is one value for the whole nest. The text layer gives the
    four headers, then the values in the same order:
        NC PROG, HULL, PART, MIL-SPEC, H4146707-1.A.01, FJ, H4146707-1, ASTM-B221
    The spec is taken as the line right AFTER the one equal to the page's own
    PART: value - not "the fourth value" - so a part with no HULL or no spec
    printed can never shift another field into the spec.

    `fer` is the page's own FER: flag (F / N / A). Measured on 212 recent
    packets: all 1,253 real parts carry the block (the 99 sketch pages without
    one are note-only pages with no PART: on them), and no packet's parts
    disagreed with each other or with the move ticket.
    """
    out = {}
    if not PYMUPDF_AVAILABLE:
        return out
    sdk.ensure_local(pdf_path)  # OneDrive placeholder -> download first (Hard Rule 6)
    doc = fitz.open(sdk.long_path(pdf_path))
    try:
        for page in doc:
            lines = [ln.strip() for ln in page.get_text().splitlines() if ln.strip()]
            if "PART SKETCH" not in lines or "MIL-SPEC" not in lines:
                continue
            part = next((ln.split(":", 1)[1].strip() for ln in lines
                         if ln.upper().startswith("PART:")), "")
            if not part:
                continue
            fer = next((ln.split(":", 1)[1].strip().upper() for ln in lines
                        if ln.upper().startswith("FER:")), "")
            after = lines[lines.index("MIL-SPEC") + 1:]
            spec = ""
            if part in after:
                at = after.index(part)
                nxt = after[at + 1: at + 2]
                if (nxt and nxt[0].upper() not in _LABEL_NOT_A_SPEC
                        and not _PAGE_COUNTER_RE.match(nxt[0])
                        and not nxt[0].upper().startswith("PART:")):
                    spec = nxt[0]
            key = part.upper()
            if key not in out or (spec and not out[key][0]):
                out[key] = (spec, fer)
    finally:
        doc.close()
    return out


def _fill_part_mil_specs(nest_ws, batch_rows: list, sketch_specs: dict, log) -> tuple:
    """
    PLATE + non-ferrous: write each part row's MIL SPEC (NEST col D) from that
    part's own PART SKETCH labeling block. Returns (filled, blank_parts).

    A part whose sketch page gave no spec is left BLANK - named in the log so
    it is filled in by hand, never given a neighbour's value. Every row is
    written, so a re-run over an older workbook cannot keep a stale spec.
    """
    filled, blank = 0, []
    for i, (_wo, dypn, *_rest) in enumerate(batch_rows):
        key = str(dypn).strip().upper()
        spec = (sketch_specs.get(key) or ("", ""))[0]
        nest_ws.cell(4 + i, 4).value = spec or None
        if spec:
            filled += 1
        else:
            blank.append(str(dypn))
    if filled:
        log(f"  MIL Spec -> col D: {filled} part row(s) filled from their PART "
            f"SKETCH labeling block.")
    if blank:
        log(f"  WARNING: No MIL-SPEC on the PART SKETCH page for {len(blank)} part(s) "
            f"-- left BLANK to fill in by hand: {', '.join(blank[:8])}"
            + (" ..." if len(blank) > 8 else ""))
    return filled, blank


def _get_pdf_data_for_nest(nest_packages_folder: Path, nest_number: str, log) -> tuple:
    """
    Read (mil_spec, matl_type, ferrous) from THIS nest's own packet PDF in
    NEST PACKAGES (the one whose filename contains the nest number). Scoping
    to the nest's own packet prevents one nest from inheriting another
    nest's MIL spec.
    """
    if not sdk.exists(nest_packages_folder):
        log(f"  WARNING: NEST PACKAGES folder not found: {nest_packages_folder}")
        return None, None, None

    nest_pdf = _find_nest_pdf(nest_packages_folder, nest_number)
    if nest_pdf is None:
        log(f"  WARNING: No packet PDF containing '{nest_number}' found in NEST PACKAGES.")
        return None, None, None

    log(f"  Parsing packet PDF: {nest_pdf.name}")
    try:
        return _extract_pdf_data(nest_pdf)
    except Exception as e:
        log(f"  WARNING: Could not parse {nest_pdf.name}: {e}")
        return None, None, None


# ---------------------------------------------------------------------------
# Step 7b: Part Sketch extraction -> MOVE TICKET OMIT PDF
# ---------------------------------------------------------------------------

_omit_stamps = None


def _load_omit_stamp_helpers(log):
    """
    Import the sibling 911_remove_ticket plugin, the single home of the
    cover-stamp helpers (batch/nest text box + Material Type fill). Both
    plugins ship in the same plugins dir so they update together. Returns
    the module, or None (with one logged warning) if unavailable.
    """
    global _omit_stamps
    if _omit_stamps is not None:
        return _omit_stamps or None
    try:
        _omit_stamps = sdk.load_sibling("911_remove_ticket", __file__)
    except Exception as e:
        log(f"  WARNING: 911 Remove Ticket helpers unavailable ({e}) - omit PDFs will not be stamped.")
        _omit_stamps = False
    return _omit_stamps or None


def _extract_nest_drawings(nest_packages_folder: Path, nest_number: str,
                            dest_path: Path, log, batch: str = "",
                            material_hint: str = "", difficulty=None,
                            batch_folder: Path | None = None) -> bool:
    """
    Build the MOVE TICKET OMIT PDF for a nest.

    Starts with every page in the nest's source PDF and removes pages that
    contain "MOVE TICKET" text.  Pages that contain "MIL-SPEC" or "HULL"
    are always kept, even if they also contain "MOVE TICKET".

    The first page is then stamped (via the sibling 911_remove_ticket
    helpers): "BATCH {batch} - NEST {nest}" under the Quality Requirements
    grid, and the blank Material Type cell filled with the MATERIAL read
    off the removed move tickets (falling back to material_hint, the Step-6
    value).

    Returns True if the output PDF was written successfully.
    """
    if not sdk.exists(nest_packages_folder):
        log("  WARNING: NEST PACKAGES folder not found -- skipping drawings.")
        return False

    matching_pdf = _find_nest_pdf(nest_packages_folder, nest_number)

    if matching_pdf is None:
        log(f"  WARNING: No PDF containing '{nest_number}' found in NEST PACKAGES.")
        return False

    log(f"  Found nest PDF: {matching_pdf.name}")

    doc = None
    try:
        sdk.ensure_local(matching_pdf)  # OneDrive placeholder -> download first (Hard Rule 13)
        doc = fitz.open(sdk.long_path(matching_pdf))
        total_pages = len(doc)

        stamps = _load_omit_stamp_helpers(log)
        orphans = 0
        if stamps:
            # v1.6.0 of the sibling also drops orphan operation-continuation
            # pages and returns the count; tolerate the 2-tuple so an older
            # installed Remove Ticket still works (Hard Rule 15: the plugin
            # tree can lag the repo on an exe install).
            scanned = stamps._scan_document(doc)
            remove_pages, materials = scanned[0], scanned[1]
            orphans = scanned[2] if len(scanned) > 2 else 0
        else:
            materials = set()
            remove_pages = set()
            for i in range(total_pages):
                text = (doc[i].get_text("text") or "").upper()
                if "MOVE TICKET" in text and "MIL-SPEC" not in text and "HULL" not in text:
                    remove_pages.add(i)

        if len(remove_pages) >= total_pages:
            log(f"  WARNING: All {total_pages} pages are MOVE TICKET pages - nothing to write for {nest_number}.")
            return False

        if remove_pages:
            doc.delete_pages(sorted(remove_pages))

        if stamps:
            material = " / ".join(sorted(materials)) or (material_hint or "")
            for w in stamps._stamp_first_page(doc[0], batch, nest_number, material,
                                              log, difficulty):
                log(f"  WARNING: {w}")
            # v2.2.0: the same designator into every sketch's empty MATL: cell
            # (single home: 911_remove_ticket v1.4.0).
            if hasattr(stamps, "fill_sketch_material"):
                matl = stamps.fill_sketch_material(doc, material, log)
                if matl.did_not_fit:
                    log(f"  WARNING: material {material!r} did not fit the MATL: cell "
                        f"on {matl.did_not_fit} sketch page(s)")

        # v2.2.0: PART SKETCH pages whose graphic did not render are filled from
        # THIS batch's WPDD SKETCHES folder (single home: 911_remove_ticket), and
        # the .jpgs used land in {batch}\{nest}\Sketches\. Always on.
        added = 0
        if stamps and batch_folder is not None and hasattr(stamps, "restore_missing_sketches"):
            sk = stamps.restore_missing_sketches(doc, batch_folder, nest_number, log)
            added = sk.pages_added
            if sk.unmatched:
                log("  WARNING: PART SKETCH graphic missing and no sketch on file for: "
                    + ", ".join(sk.unmatched))

        # Atomic temp+replace write (Hard Rule 5). close=False: doc was opened
        # from the source PDF, not dest_path, and the finally below closes it.
        sdk.save_pdf_atomic(doc, dest_path, close=False)

        kept = total_pages - len(remove_pages) + added
        tickets = len(remove_pages) - orphans
        extra = (f" and {orphans} extra operation page(s)" if orphans else "")
        log(f"  Drawings PDF: {dest_path.name} ({kept} page(s), removed "
            f"{tickets} MOVE TICKET page(s){extra})")
        return True

    except Exception as e:
        log(f"  WARNING: Could not write drawings PDF: {e}")
        return False
    finally:
        if doc is not None:
            try:
                doc.close()
            except ValueError:
                pass  # already closed (save_pdf_atomic closes when source == dest)


# ---------------------------------------------------------------------------
# Step 8: Inspection sheet naming helpers
# ---------------------------------------------------------------------------

def _basic_suffix(dypn: str) -> str:
    """Sheet name = part after the last '-' (e.g. 'H4533321-80' -> '-80')."""
    parts = dypn.rsplit('-', 1)
    return f"-{parts[-1]}" if len(parts) == 2 else dypn


def _disambiguated_name(dypn: str) -> str:
    """
    Used when two DYPNs share a suffix.
    H4533321-80 -> '21-80', H4533322-80 -> '22-80'
    (last 2 chars of the head + '-' + suffix tail)
    """
    segments = dypn.rsplit('-', 1)
    if len(segments) == 2:
        head, tail = segments
        return f"{head[-2:]}-{tail}"
    return dypn


def _plan_sheet_names(dypns: list, existing_sheet_names: set = None) -> list:
    """
    Build the list of (full_dypn, sheet_name) pairs for the inspection
    sheet copy step. If two DYPNs share a suffix, *both* get the
    disambiguated name. Falls back to '<name> (n)' for any remaining
    collision (e.g. identical DYPNs).
    """
    if existing_sheet_names is None:
        existing_sheet_names = set()

    suffix_counts = {}
    for dypn in dypns:
        s = _basic_suffix(dypn)
        suffix_counts[s] = suffix_counts.get(s, 0) + 1

    used = set()
    plan = []
    for full_dypn in dypns:
        suffix = _basic_suffix(full_dypn)
        name = _disambiguated_name(full_dypn) if suffix_counts.get(suffix, 0) > 1 else suffix
        name = name[:31]

        base = name
        counter = 2
        while name in used or name in existing_sheet_names:
            name = f"{base} ({counter})"[:31]
            counter += 1
        used.add(name)
        plan.append((full_dypn, name))
    return plan


def _get_dypn_rows(nest_ws) -> list:
    """
    Read NEST cols F/G/I (Work Order / DYPN / DYPN QTY) from row 4 downward.
    Return a list of (dypn, work_order, qty) triples for every row with a
    DYPN. qty falls back to 1 on blank/junk (the sheet still gets one slot).
    """
    result = []
    for row in range(4, nest_ws.max_row + 1):
        val = nest_ws.cell(row, 7).value  # Column G = DYPN
        if not (val and str(val).strip()):
            continue
        wo = str(nest_ws.cell(row, 6).value or "").strip()   # Column F
        try:
            qty = int(float(str(nest_ws.cell(row, 9).value).strip()))  # Column I
        except (TypeError, ValueError):
            qty = 1
        result.append((str(val).strip(), wo, max(qty, 1)))
    return result


SOURCE_MATERIAL_SHEET = "SOURCE MATERIAL INFO"


def _material_key(value) -> str:
    """A source-material code as text. A code typed as a number comes back as
    218100081 or 218100081.0 depending on who reads it; both mean '218100081'."""
    text = str(value if value is not None else "").strip()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return text.upper()


def _part_descriptions(wb, nest_ws, log, plate: bool = False) -> list:
    """(material code, size) per NEST part row - parallel to _get_dypn_rows.

    This is the BACKUP for the inspection sheet's Part Description. The
    template tab fills that cell itself with two formulas (D16 looks the
    material up by PO LINE, D17 looks its size up in SOURCE MATERIAL INFO), and
    while they are there the app leaves them alone. The templates saved
    2026-10-23 had lost both, so the cell came out blank on every sheet for four
    weeks and no run said so (F.T. 2026-11-19: "this hasn't been filling out
    ... I put it in there"). The formulas were put back the same day; this is
    what runs if they go missing again, together with a popup saying so.

    Each part gets its own row's material (NEST col H).
    The second line comes from the workbook's own SOURCE MATERIAL INFO table,
    columns found by header NAME - and it is the column each template's own
    formula shows: both read the table's third column, which is SIZE in the
    shape template and DESCRIPTION in the plate one (the two tables carry those
    columns in opposite order). A material that is not in the table gets its
    code alone and one log line - nothing is guessed.
    """
    shown = "DESCRIPTION" if plate else "SIZE"
    sizes = {}
    if SOURCE_MATERIAL_SHEET in wb.sheetnames:
        src = wb[SOURCE_MATERIAL_SHEET]
        hdr_row, hdr = sdk.find_header_row(src, ["SOURCE", shown])
        if hdr_row:
            for r in range(hdr_row + 1, src.max_row + 1):
                key = _material_key(src.cell(r, hdr["SOURCE"]).value)
                size = str(src.cell(r, hdr[shown]).value or "").strip()
                if key and size:
                    sizes.setdefault(key, size)
        else:
            log(f"  NOTE: '{SOURCE_MATERIAL_SHEET}' has no SOURCE / {shown} headers - "
                f"Part Description gets the material code only.")
    else:
        log(f"  NOTE: no '{SOURCE_MATERIAL_SHEET}' tab in this workbook - "
            f"Part Description gets the material code only.")

    result, unknown = [], []
    for row in range(4, nest_ws.max_row + 1):
        dypn = nest_ws.cell(row, 7).value                    # Column G = DYPN
        if not (dypn and str(dypn).strip()):
            continue
        raw = nest_ws.cell(row, 8).value                     # Column H = MATERIAL
        code = str(raw if raw is not None else "").strip()
        if code.endswith(".0") and code[:-2].isdigit():
            code = code[:-2]
        size = sizes.get(_material_key(code), "")
        if code and not size and code not in unknown:
            unknown.append(code)
        result.append((code, size))
    if unknown and sizes:
        log(f"  NOTE: material {', '.join(unknown)} is not in "
            f"'{SOURCE_MATERIAL_SHEET}' - its Part Description shows the code only. "
            f"Type the rest on the sheet, or add the material to the template's table.")
    return result


# ---------------------------------------------------------------------------
# Inspection sheet copy step uses Excel COM, not openpyxl.
#
# openpyxl's copy_worksheet does not propagate conditional formatting rules
# to the new sheet (verified empirically: 350 CF rules on the template ->
# 0 CF rules on every copy). The template's grey->white field-fill logic
# is driven entirely by those CF rules, so the copies look "completely
# white". Excel's native Sheet.Copy preserves the CF perfectly.
#
# openpyxl is still used for the NEST data writes -- those don't go through
# copy_worksheet, and the CF on the source INSPECTION SHEET tab survives
# the openpyxl load/save round-trip intact.
# ---------------------------------------------------------------------------

def _build_inspection_sheets_via_excel(workbook_path: Path, parts: list, log,
                                       descriptions=None):
    """
    Copy the INSPECTION SHEET tab once per NEST part row. parts is the
    list of (full_dypn, work_order, qty) triples from _get_dypn_rows;
    descriptions is the parallel (material code, size) list from
    _part_descriptions.

    v2.6.0 (F.T. 2026-11-19): slot 1's Part Description has a BACKUP. The
    template's own formulas fill it (D16 code, D17 size) and are left alone
    while they are there. When a copied tab has NO formula in that cell - the
    templates saved 2026-10-23 had made D16:G17 one merged, empty cell - the app
    writes the description itself from `descriptions`. Both shapes are handled:
    a single merged cell gets "code / size" on two lines, the two-cell layout
    gets the code in D16 and the size in D17, and duplicate slots mirror slot 1.

    Returns the names of the sheets the backup had to fill, so run() can tell
    the user ONCE that the template needs its formulas back.

    v1.6.0 (QA feedback, C.D. 2026-07): each copy now fills one
    Part Number slot PER PIECE — qty 3 writes the part into the first 3
    of the form's 10 two-row slots (A16, A18, ... A34) so the inspector
    records each piece; qty > 10 fills all 10 with a warning. Every slot
    shows the HULL CODE under the part number (= the work order's first
    two characters — verified identical to the part sketches' HULL field
    across V094). Each duplicate slot is un-greyed (its conditional-format
    helper cell BB{r} is stamped, since the form only whitens slot 1 off
    A16) and rebuilt to slot 1's TWO-row Part Description layout — source
    material CODE (=D$16) on top, DESCRIPTION (=D$17) below — replacing the
    template's broken single-cell #REF! stub so every piece shows the same
    code + description as the first. After the copies, the INSPECTION SHEET
    template tab is hidden (her April ask) so the workbook opens straight
    onto real sheets.

    Excel COM is used so conditional formatting on the copies is
    preserved (openpyxl's copy_worksheet drops it).

    Implementation note: Excel SaveAs writing back to a OneDrive-synced
    path fails with "Cannot access" because OneDrive is tracking the
    file. So we do all COM work on a local temp copy outside OneDrive,
    then atomically replace the original via os.replace.

    Sheet name = suffix after the last '-' (e.g. '-80'). When two DYPNs
    share a suffix, both names are disambiguated (e.g. H4533321-80 ->
    '21-80', H4533322-80 -> '22-80').
    """
    try:
        import win32com.client
        import pythoncom
    except ImportError:
        raise RuntimeError(
            "Excel COM bindings (pywin32) are required by 911 Setup."
        )

    import os
    import tempfile

    plan = _plan_sheet_names([p[0] for p in parts])

    xlCalculationManual = -4135
    xlCalculationAutomatic = -4105
    msoAutomationSecurityForceDisable = 3

    def _silence(app):
        """Disable every dialog category Excel can throw at us."""
        app.Visible = False
        app.DisplayAlerts = False
        app.ScreenUpdating = False
        app.EnableEvents = False
        app.AskToUpdateLinks = False
        for prop, val in (
            ("AlertBeforeOverwriting", False),
            ("FeatureInstall", 0),
            ("AutomationSecurity", msoAutomationSecurityForceDisable),
            ("Calculation", xlCalculationManual),
        ):
            try:
                setattr(app, prop, val)
            except Exception:
                pass

    pythoncom.CoInitialize()
    excel = None
    wb = None
    tmp_dir = None
    try:
        # Stage the file outside OneDrive so Excel never sees a synced path
        tmp_dir = tempfile.mkdtemp(prefix="techdeck_911_")
        local_copy = Path(tmp_dir) / workbook_path.name
        sdk.copy_resilient(workbook_path, local_copy, log)  # hydrate + locked-open message
        log(f"  Staging via local temp: {local_copy}")

        excel = sdk.start_office_app("Excel.Application")
        _silence(excel)

        wb = excel.Workbooks.Open(
            Filename=str(local_copy),
            UpdateLinks=0,
            ReadOnly=False,
            IgnoreReadOnlyRecommended=True,
            Notify=False,
            AddToMru=False,
        )
        try:
            wb.CheckCompatibility = False
        except Exception:
            pass

        template = wb.Sheets("INSPECTION SHEET")

        # The QF-QU-09 form has 10 two-row Part Number slots: A16:C17,
        # A18:C19, ... A34:C35.
        SLOT_ROWS = list(range(16, 36, 2))

        backup_sheets = []   # tabs whose template formulas were missing
        for part_no, ((full_dypn, sheet_name), (_, work_order, qty)) in enumerate(
                zip(plan, parts)):
            count_before = wb.Sheets.Count
            last_sheet = wb.Sheets(count_before)

            # Excel COM signature is Worksheet.Copy(Before, After).
            # Passing After= as a kwarg via pywin32 late binding has been
            # observed to silently fall through to Copy() with no args
            # (which spawns a new orphan workbook). Use positional args.
            template.Copy(None, last_sheet)

            try:
                excel.CutCopyMode = False
            except Exception:
                pass

            count_after = wb.Sheets.Count
            if count_after != count_before + 1:
                # Fallback: Copy()-with-no-args creates a new workbook;
                # move that sheet back into our workbook.
                log(f"  WARNING: in-place Copy did not grow sheet count "
                    f"({count_before} -> {count_after}); trying Copy()+Move fallback")
                try:
                    template.Copy()
                    new_wb = excel.ActiveWorkbook
                    if new_wb is not None and new_wb.Name != wb.Name:
                        new_wb.Sheets(1).Move(None, wb.Sheets(wb.Sheets.Count))
                        try:
                            new_wb.Close(SaveChanges=False)
                        except Exception:
                            pass
                except Exception as e:
                    raise RuntimeError(
                        f"Copy+Move fallback failed for {full_dypn}: {e}"
                    )
                if wb.Sheets.Count != count_before + 1:
                    raise RuntimeError(
                        f"Sheet.Copy did not create a new sheet for {full_dypn}. "
                        f"Workbook still has {wb.Sheets.Count} sheets."
                    )

            # After Copy/Move the new sheet is the active sheet. Don't
            # index by position -- the new copy isn't necessarily at the
            # end of the tab order, so wb.Sheets(wb.Sheets.Count) can
            # return the wrong sheet and we'd rename SOURCE MATERIAL INFO
            # 22 times instead of the actual copies.
            new_sheet = excel.ActiveSheet
            new_sheet.Name = sheet_name

            # Hull code shows on its own line under the part number in
            # every filled slot (merged 2-row cell, so wrap displays it).
            hull = work_order[:2].upper() if work_order else ""
            slot_text = f"{full_dypn}\n{hull}" if hull else full_dypn

            # -- Part Description, slot 1 (v2.6.0) ---------------------------
            # The template's formulas fill it: code in D16, size in D17. If
            # they are gone the template was edited, and the app fills the cell
            # itself so the sheet is still right - the BACKUP. `single_cell` is
            # the shape the 2026-10-23 edit left behind (D16:G17 merged).
            desc_cell = new_sheet.Range("D16")
            try:
                single_cell = desc_cell.MergeArea.Rows.Count >= 2
            except Exception:
                single_cell = False
            try:
                template_fills = bool(desc_cell.HasFormula) and (
                    single_cell or bool(new_sheet.Range("D17").HasFormula))
            except Exception:
                template_fills = False
            if not template_fills:
                backup_sheets.append(sheet_name)
                code, size = (descriptions[part_no]
                              if descriptions and part_no < len(descriptions)
                              else ("", ""))
                if code and single_cell:
                    desc_cell.Value = f"{code}\n{size}" if size else code
                    desc_cell.WrapText = True
                elif code:
                    desc_cell.Value = code
                    new_sheet.Range("D17").Value = size or None

            n_slots = min(qty, len(SLOT_ROWS))
            if qty > len(SLOT_ROWS):
                log(f"  WARNING: {full_dypn} qty {qty} exceeds the form's "
                    f"{len(SLOT_ROWS)} sample slots - filling {len(SLOT_ROWS)}.")

            for slot in range(n_slots):
                r = SLOT_ROWS[slot]
                cell = new_sheet.Range(f"A{r}")
                cell.Value = slot_text
                cell.WrapText = True
                if slot > 0:
                    # --- Un-grey the duplicate slot (QA feedback 2026-07) --
                    # The form's conditional formatting greys the whole
                    # A{r}:I{r+1} block while helper cell BB{r} is blank
                    # (slot 1 keys off A16 instead, so filling A16 already
                    # whitens it). The template leaves BB{r} empty for slots
                    # 2+, so every duplicate piece stayed grey. Stamp BB{r}
                    # with slot 1's part reference so the rule turns the row
                    # white, matching slot 1.
                    new_sheet.Range(f"BB{r}").Formula = "=BB$14"

                    # --- Two-row description like slot 1 ------------------
                    # Slot 1 shows the source-material CODE (D16) on the top
                    # row and its DESCRIPTION (D17) on the row below, as two
                    # separate merged cells. The template pre-merges slots 2+
                    # into ONE cell (D{r}:G{r+1}) carrying a broken #REF!
                    # formula, so duplicates showed only the code on one line.
                    # Rebuild slot 1's two-row layout and mirror it (every
                    # slot on the sheet is the same part).
                    #
                    # Rev C (2026-10-23) made slot 1 a single merged cell too,
                    # so there the duplicate already has the right shape: it
                    # only needs to point at slot 1. Running the rebuild below
                    # on it would aim "=D$17" at the inside of a merge, which
                    # COM drops without a word.
                    if single_cell:
                        mirror = new_sheet.Range(f"D{r}")
                        mirror.Formula = '=IF(D$16="","",D$16)'
                        mirror.WrapText = True
                        continue
                    try:
                        new_sheet.Range(f"D{r}:G{r+1}").UnMerge()
                    except Exception:
                        pass
                    # Copy slot 1 (borders + the two 1-row merges) straight
                    # onto this slot. v2.6.1: ONE call where Copy() +
                    # PasteSpecial(formats) + CutCopyMode took three, each a
                    # chance to catch Excel busy (P039 died on the Copy()).
                    # Same sheet, cell for cell, on P039's 33 parts. It still
                    # goes through the clipboard (Excel's own doing, tested);
                    # the formulas it brings along are replaced just below.
                    new_sheet.Range("D16:G17").Copy(new_sheet.Range(f"D{r}"))
                    # Guarantee the two 1-row merges regardless of paste behaviour
                    for rr in (r, r + 1):
                        try:
                            new_sheet.Range(f"D{rr}:G{rr}").Merge()
                        except Exception:
                            pass
                    new_sheet.Range(f"D{r}").Formula = "=D$16"     # code
                    new_sheet.Range(f"D{r + 1}").Formula = "=D$17"  # description

            log(f"  Creating inspection sheet '{sheet_name}' for {full_dypn} "
                f"(qty {qty}, hull {hull or '?'})")

        # Hide the template tab so the workbook opens onto the real
        # inspection sheets (April QA ask). Copies were already made,
        # and at least one other sheet is always visible.
        if plan:
            try:
                template.Visible = 0  # xlSheetHidden
            except Exception:
                pass

        try:
            excel.Calculation = xlCalculationAutomatic
        except Exception:
            pass

        wb.Save()
        wb.Close(SaveChanges=False)
        wb = None

        # Tear Excel down before moving the file back -- ensures all
        # handles are released so os.replace can overwrite cleanly.
        try:
            excel.Quit()
        except Exception:
            pass
        excel = None

        # Atomic replace back into OneDrive. os.replace is atomic on
        # Windows when source and target are on the same volume.
        os.replace(str(local_copy), str(workbook_path))
        log(f"  Wrote final workbook -> {workbook_path}")
        return backup_sheets
    finally:
        if wb is not None:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
        if excel is not None:
            try:
                excel.EnableEvents = True
                excel.DisplayAlerts = True
                excel.ScreenUpdating = True
            except Exception:
                pass
            try:
                excel.Quit()
            except Exception:
                pass
        excel = None
        if tmp_dir is not None:
            try:
                shutil.rmtree(sdk.long_path(tmp_dir), ignore_errors=True)
            except Exception:
                pass
        pythoncom.CoUninitialize()


# ---------------------------------------------------------------------------
# Template finder
# ---------------------------------------------------------------------------

def _find_template_911(template_dir: Path, plate: bool = False) -> Path:
    """
    Find the batch workbook template in the template directory.

    SHAPE runs match any .xlsx whose name starts with '911 BATCH'; PLATE runs
    match '911 PLATE BATCH' (case-insensitive). Both live in the same SACO
    dir, and the prefixes cannot cross-match: '911 BATCH' never prefixes
    '911 PLATE BATCH _.xlsx', so a shape run can't grab the plate template.
    """
    prefix = "911 PLATE BATCH" if plate else "911 BATCH"
    for f in template_dir.iterdir():
        if (sdk.is_file(f)
                and f.suffix.lower() == ".xlsx"
                and f.stem.upper().startswith(prefix)
                and not f.name.startswith("~")):
            return f

    raise FileNotFoundError(
        f"Could not find a '{prefix} _.xlsx' template in {template_dir}"
    )


# ===========================================================================
# Generate Teams Cards -- delegated to the sibling 911 Teams Cards plugin
# ===========================================================================
# This whole engine (card work list, payload, posted-card ledger, and the
# EB 922 Schedule STATUS write-back) MOVED to plugins/911_teams_cards on
# 2026-08-10 when Teams cards became their own app, so nobody has to generate
# cards just to set up a batch (C.D. 2026-08-06). 911 Setup still offers the
# stage as an optional first step -- now defaulting OFF -- and still needs the
# write-back to mark a nest NEED MODEL once its batch is set up, so it imports
# the sibling rather than keeping a second copy. Same pattern as the
# 911_remove_ticket cover-stamp helpers above: one home, imported.
# ---------------------------------------------------------------------------
_teams_cards = None


def _load_teams_cards(log):
    """The sibling 911_teams_cards module, or None with one logged warning."""
    global _teams_cards
    if _teams_cards is not None:
        return _teams_cards or None
    try:
        _teams_cards = sdk.load_sibling("911_teams_cards", __file__)
    except Exception as e:
        log(f"  WARNING: the 911 Teams Cards app is unavailable ({e}) - no "
            f"cards can be created and the schedule cannot be updated.")
        _teams_cards = False
    return _teams_cards or None




# ---------------------------------------------------------------------------
# Main run() function -- TechDeck plugin interface
# ---------------------------------------------------------------------------

def _dialog_groups() -> list:
    """The master window's plain-data spec (sdk.request_grouped_toggles).

    Grouped by ARTEFACT rather than by the numbered internal steps, because
    steps 5-7 all write into the same NEST sheet and are meaningless apart.
    "Difficulty label" is a child of PDF Stamping and defaults ON (C.D.,
    2026-07-31).

    "Generate Teams Cards" leads, and is the one stage that is NOT about the
    batch you are setting up: it cards every nest the EB 922 Schedule marks
    NEED TEAMS/SETUP, so it runs before the batch prompt (v1.8.0). Check it
    alone and the plugin never asks for a batch number.

    It now defaults **OFF** (v2.0.0): the cards are their own app, **911 Teams
    Cards**, precisely so nobody has to make cards just to set up a batch
    (C.D. 2026-08-06). It stays here as an opt-in for the one-pass case, and
    since this dialog is now STICKY (``remember_as`` in run()), ticking it once
    is all it takes for someone who does want both every time.

    Whatever the defaults here say, the FIRST thing run() does is overlay the
    user's last submission. These values are only what a brand-new user — or a
    toggle added by a later update — starts at.

    The ONE exception is "PLATE batch" (v2.1.0, coworker feedback
    2026-09-03): it
    declares ``remember: False``, so every run opens at SHAPE regardless of
    the last submission. Plate-vs-shape is a property of the batch in front
    of you, not a user preference — a remembered PLATE tick silently applied
    to next week's shape batch would fill real paperwork from the wrong
    template. Ticked, it switches the workbook template ('911 PLATE BATCH
    _.xlsx'), the scribe doc (PLATES form), writes MIL SPEC as N/A for
    ferrous (carbon) stock, and fills UNIQUE - TRACE from the forecast's
    TRACE/MIC column.
    """
    return [
        {"key": "teams_cards",
         "label": "Generate Teams Cards (also available as its own app)",
         "checked": False,
         "children": []},
        {"key": "plate_batch",
         "label": "PLATE batch (unticked = SHAPE; asks again every run)",
         "checked": False,
         "remember": False,
         "children": []},
        {"key": "folder_setup",
         "label": "Nest Folder Setup",
         "checked": True,
         "children": []},
        {"key": "nest_data",
         "label": "Nest Workbook Data (forecast, mil spec, batch list)",
         "checked": True,
         "children": []},
        {"key": "nc_dstv",
         "label": "Linear Inch Calcs (NC_DSTV) - copy EB's NC files per nest",
         "checked": True,
         "children": []},
        {"key": "inspection_sheets",
         "label": "Inspection Sheets",
         "checked": True,
         "children": []},
        {"key": "pdf_stamping",
         "label": "PDF Stamping (Move Ticket Omit)",
         "checked": True,
         "children": [
             {"key": "difficulty", "label": "Difficulty label", "checked": True},
         ]},
    ]


def run(params: dict, progress_callback, cancel_event: threading.Event):
    """
    TechDeck plugin entry point.

    params keys:
      - 'settings': dict of plugin settings from plugin.json (optional overrides)
      - 'console':  TechDeck console (used for batch number prompt)
      - 'log':      callable injected by executor
      - 'batch_number': str (used when running without a console, e.g. CLI test)
    """
    log = params.get("log", print)
    settings = params.get("settings", {}) or {}

    # ------------------------------------------------------------------ #
    # Master toggle window (v1.7.0) -- same GroupedToggleDialog pattern as
    # 922 Setup, so both setups are driven by a checklist of what to run.
    #
    # The steps are far more interdependent than 922's stages: nothing below
    # "Nest Folder Setup" can run on a batch that has never been set up. The
    # stages are here so a RE-RUN can redo one part (most often just the PDF
    # stamping) without repeating the whole batch, and each stage warns rather
    # than crashing when its inputs are missing.
    # ------------------------------------------------------------------ #
    #
    # STICKY since v2.0.0 (A.T. 2026-08-07): the window reopens with whatever
    # you last ran, so a site that never wants Teams cards or the difficulty
    # label unticks them ONCE instead of on every single run before it can even
    # get to the batch prompt. Saved in settings.json, which app updates leave
    # alone; a toggle added by a later update still arrives at its own declared
    # default rather than inheriting one you were never shown.
    # ------------------------------------------------------------------ #
    stages = sdk.request_grouped_toggles(
        params, _dialog_groups(),
        remember_as="911_setup",
        window_title="911 Setup",
        header="911 Setup - Select Actions",
        subtext=("Uncheck anything you do not want to run - your choices are "
                 "remembered for next time. Re-running a batch with only PDF "
                 "Stamping checked re-stamps the packets without touching the "
                 "nest workbooks."),
        run_button_text="Run 911 Setup")
    if stages is None:
        log("Cancelled - nothing was run.")
        return

    def _on(key):
        return bool((stages.get(key) or {}).get("enabled"))

    def _opt(key, child, default=True):
        g = stages.get(key) or {}
        return bool((g.get("options") or {}).get(child, default))

    do_cards = _on("teams_cards")
    plate = _on("plate_batch")
    do_folders = _on("folder_setup")
    do_nest_data = _on("nest_data")
    do_nc_dstv = _on("nc_dstv")
    do_inspection = _on("inspection_sheets")
    do_stamping = _on("pdf_stamping")
    stamp_difficulty = do_stamping and _opt("pdf_stamping", "difficulty", True)

    enabled = [n for n, f in (("Generate Teams Cards", do_cards),
                              ("Nest Folder Setup", do_folders),
                              ("Nest Workbook Data", do_nest_data),
                              ("Linear Inch Calcs (NC_DSTV)", do_nc_dstv),
                              ("Inspection Sheets", do_inspection),
                              ("PDF Stamping", do_stamping)) if f]
    if not enabled:
        log("No actions selected - nothing to do.")
        return
    log("Actions: " + " -> ".join(enabled))
    log(f"  Mode: {'PLATE' if plate else 'SHAPE'} batch"
        + (" (plate template, plate scribe doc, MIL SPEC N/A for ferrous, "
           "trace from forecast)" if plate else ""))
    if do_stamping:
        log(f"  Difficulty label: {'ON' if stamp_difficulty else 'OFF'}")

    # ------------------------------------------------------------------ #
    # Read configurable paths from settings.
    # Blank/missing values fall back to the original Path.home() defaults.
    # ------------------------------------------------------------------ #
    qtdr_override     = (settings.get("qtdr_base_path") or "").strip()
    forecast_override = (settings.get("forecast_dir") or "").strip()
    template_subdir   = (settings.get("template_subdir") or "").strip() or _DEFAULT_TEMPLATE_SUBDIR
    forecast_filename = (settings.get("forecast_filename") or "").strip() or _DEFAULT_FORECAST_FILENAME

    # ------------------------------------------------------------------ #
    # Stage 0 -- Generate Teams Cards (v1.8.0; delegated since v2.0.0)
    #
    # Runs FIRST and independently of the batch: its work list is the EB 922
    # Schedule's NEED TEAMS/SETUP rows, which span whatever batches happen to
    # be queued. Checking only this stage is a complete run -- no batch
    # number is asked for, nothing on disk is touched.
    #
    # Defaults OFF now that it is also its own app (911 Teams Cards), which
    # owns the code; this runs the sibling's stage in-process so a one-pass
    # "cards then set up" run is still one run and one batch prompt.
    # ------------------------------------------------------------------ #
    batch_stages = do_folders or do_nest_data or do_inspection or do_stamping
    if do_cards:
        cards_mod = _load_teams_cards(log)
        if cards_mod is None:
            log("  Skipping Teams cards - run the '911 Teams Cards' app "
                "directly, or reinstall TechDeck to restore it.")
        else:
            cards_mod._run_teams_cards(params, progress_callback, cancel_event,
                                       qtdr_override,
                                       lo=0, hi=8 if batch_stages else 100)
        if cancel_event.is_set():
            return
    if not batch_stages:
        log(f"\n{'='*50}")
        log("911 Setup complete (Teams cards only).")
        log(f"{'='*50}")
        return

    # ------------------------------------------------------------------ #
    # Step 1 -- Prompt user for batch number, then resolve batch folder
    # ------------------------------------------------------------------ #
    # The batch is PICKED, not typed. Typing built `qtdr_root / typed` and a
    # typo died on "Batch folder not found" with no hint which of the 305
    # folders under the root was meant. The pick cannot typo, starts in the
    # right place, and seeds the 911 family cache so a queued run of several
    # 911 apps asks once. A caller that supplies `batch_number` (headless/CLI,
    # and 911 Teams Cards handing off) still skips the prompt entirely.
    console = params.get("console")
    supplied = (params.get("batch_number") or "").strip()
    qtdr_root = _base_qtdr(qtdr_override)

    if supplied:
        batch_number = sdk.normalize_911_batch(supplied)
        batch_folder = (sdk.find_911_batch_folder(qtdr_root, batch_number)
                        or (qtdr_root / batch_number))
    elif console and hasattr(console, "request_input"):
        picked = sdk.request_911_batch_folder(params, qtdr_override)
        if picked is None or cancel_event.is_set():
            return  # user cancelled - the helper already flagged the run
        batch_number, batch_folder = picked
    else:
        raise ValueError("No batch number provided. Please enter a batch number.")

    log(f"Batch number : {batch_number}")
    log(f"QTDR root    : {qtdr_root}")
    log(f"Batch folder : {batch_folder}")

    if not sdk.exists(qtdr_root):
        raise FileNotFoundError(
            f"911 QTDR root not found: {qtdr_root}\n"
            f"Check the '911 QTDR Base Directory' setting for this plugin, or "
            f"verify your OneDrive sync."
        )

    if not sdk.exists(batch_folder):
        raise FileNotFoundError(
            f"Batch folder not found: {batch_folder}\n"
            f"Verify the batch number '{batch_number}' is correct and the folder exists."
        )

    progress_callback(5)
    if cancel_event.is_set():
        return

    # ------------------------------------------------------------------ #
    # Step 2 -- Find BATCH LIST and extract unique nest numbers
    # ------------------------------------------------------------------ #
    log("Locating BATCH LIST...")
    try:
        batch_list_path = _find_batch_list(batch_folder, batch_number)
    except FileNotFoundError as e:
        raise FileNotFoundError(str(e))

    log(f"BATCH LIST    : {batch_list_path.name}")

    try:
        all_nests = _get_unique_nests_from_batch_list(batch_list_path)
    except ValueError as e:
        raise ValueError(str(e))

    if not all_nests:
        raise ValueError(
            f"No nest numbers found in the 'Nest Pkg Nbr' column of {batch_list_path.name}. "
            "Check that the BATCH LIST has data starting from row 4."
        )

    log(f"Nests found   : {', '.join(all_nests)}")

    # ------------------------------------------------------------------ #
    # Step 2.5 -- Let the user choose which nests to run.
    #
    # Nests whose folder already exists in the batch are flagged as
    # "already set up" so the operator can tell a fresh run from a re-run.
    # Re-running a nest overwrites it. Selection happens up front: nothing
    # below this point runs until the user submits the dialog. Order is
    # preserved by filtering against all_nests (a set membership test).
    # ------------------------------------------------------------------ #
    existing_nests = {n for n in all_nests if sdk.is_dir(batch_folder / n)}
    if existing_nests:
        log(f"Already set up: {', '.join(n for n in all_nests if n in existing_nests)}")

    # While the nest-selection dialog is up, hydrate every nest packet PDF in
    # the background. Step 2.7 reads ALL the packets regardless of which nests
    # get ticked, so none of this is wasted work even for a partial run.
    sdk.prefetch_paths((batch_folder / "NEST PACKAGES").glob("*.pdf"),
                       cancel_event=cancel_event)

    if console is not None and hasattr(console, "request_nest_selection"):
        selection = console.request_nest_selection(batch_number, all_nests, existing_nests)
        if selection is None:
            log("Nest selection cancelled -- nothing was run.")
            cancel_event.set()  # user cancel: don't count as a successful (ticket-earning) run
            return
        chosen = set(selection)
        nest_numbers = [n for n in all_nests if n in chosen]
    else:
        # No console (CLI/test): honor an explicit 'nests' override, else all.
        override = params.get("nests")
        if override:
            chosen = {str(n).strip().upper() for n in override}
            nest_numbers = [n for n in all_nests if n.upper() in chosen]
        else:
            nest_numbers = list(all_nests)

    if not nest_numbers:
        log("No nests selected -- nothing to do.")
        cancel_event.set()  # nothing ran: don't count as a successful (ticket-earning) run
        return

    log(f"Running nests : {', '.join(nest_numbers)}")
    progress_callback(10)

    # ------------------------------------------------------------------ #
    # Step 2.7 -- Verify which BATCH LIST column truly holds DYPN QTY.
    #
    # The 'DYPN QTY' / 'Material Amount (Total)' headers arrive swapped on
    # some batches; the packet PDFs' SUMMARY OF NEST quantities are ground
    # truth. Score both columns against every available packet, use the
    # winner for the nest workbooks, and repair the headers in the file.
    # ------------------------------------------------------------------ #
    nest_packages_folder = batch_folder / "NEST PACKAGES"

    log("Verifying DYPN QTY column against the nest packet PDFs...")
    qty_col, swap_with, packet_qtys = _resolve_dypn_qty_col(
        batch_list_path, nest_packages_folder, all_nests, log, cancel_event)
    if swap_with is not None:
        _swap_batch_list_headers(batch_list_path, qty_col, swap_with, log)

    # ------------------------------------------------------------------ #
    # Step 3 -- Create nest subfolders
    # ------------------------------------------------------------------ #
    if do_folders:
        log("Creating nest folders...")
        for nest in nest_numbers:
            nest_dir = batch_folder / nest
            sdk.ensure_dir(nest_dir)
            log(f"  Folder: {nest_dir.name}")
    else:
        log("[skipped] Nest Folder Setup unchecked.")
        missing = [n for n in nest_numbers if not sdk.is_dir(batch_folder / n)]
        if missing:
            log(f"  WARNING: {len(missing)} nest folder(s) do not exist and were "
                f"NOT created: {', '.join(missing[:10])}"
                + (" ..." if len(missing) > 10 else ""))

    # ------------------------------------------------------------------ #
    # Step 3b -- Linear Inch Calcs\NC_DSTV: EB's NC files, one flat folder
    # per nest (v2.5.0, floor feedback 2026-10-19). Its own stage, so it can
    # be re-run on a batch that is already set up without touching anything
    # else, and unticked by a site that does not use the calcs.
    # ------------------------------------------------------------------ #
    if do_nc_dstv:
        log(f"Extracting NC files into '{_NC_DEST_LABEL}'...")
        dstv_root = _find_dstv_root(batch_folder)
        if dstv_root is None:
            log("  WARNING: this batch has no DSTV/DTSV files folder - the "
                "NC_DSTV folders will be created empty.")
        else:
            log(f"  Source: {dstv_root.name}")
        nc_total = 0
        for nest in nest_numbers:
            sdk.raise_if_cancelled(cancel_event)   # Hard Rule 14
            nc_total += _extract_nest_nc_files(
                batch_folder, nest, dstv_root, log, cancel_event)
        log(f"  {nc_total} NC file(s) copied across {len(nest_numbers)} nest(s).")
    else:
        log("[skipped] Linear Inch Calcs (NC_DSTV) unchecked.")

    progress_callback(15)
    if cancel_event.is_set():
        return

    # ------------------------------------------------------------------ #
    # Step 4 -- Copy & rename 911 BATCH template into each nest folder
    # ------------------------------------------------------------------ #
    # NOTE: copying the template OVERWRITES an existing nest workbook. That is
    # the intended behaviour for a first run, but it is why this is gated on
    # "Nest Folder Setup" — unchecking it is what makes a re-run (e.g. to
    # re-stamp the packets) safe, because the filled-in workbooks survive.
    nest_excel_paths = {}
    scribe_available = False
    if not do_folders:
        log("[skipped] 911 BATCH template copy (nest workbooks left untouched).")
        for nest in nest_numbers:
            dest_path = batch_folder / nest / f"911 BATCH {batch_number} {nest}.xlsx"
            nest_excel_paths[nest] = dest_path
        absent = [n for n, p in nest_excel_paths.items() if not sdk.exists(p)]
        if absent:
            log(f"  WARNING: no existing nest workbook for {len(absent)} nest(s): "
                f"{', '.join(absent[:10])}" + (" ..." if len(absent) > 10 else ""))
    else:
        log(f"Copying 911 {'PLATE ' if plate else ''}BATCH template...")
        template_dir = _template_dir(qtdr_override, template_subdir)

        if not sdk.exists(template_dir):
            raise FileNotFoundError(
                f"Template directory not found: {template_dir}\n"
                f"Check the 'Template Subfolder' setting for this plugin."
            )

        template_path = _find_template_911(template_dir, plate=plate)
        log(f"Template      : {template_path.name}")

        # Scribe-verification doc copied into each nest folder (one copy per
        # nest). Same SACO template dir; a missing source is non-fatal.
        # PLATE runs get the PLATES form (different field layout, carries the
        # trace fields); SHAPE runs keep the SHAPES form.
        scribe_name = _scribe_doc_filename(plate)
        scribe_src = template_dir / scribe_name
        scribe_available = sdk.exists(scribe_src)
        if not scribe_available:
            log(f"  WARNING: Scribe doc not found ({scribe_src.name}) -- skipping for all nests.")

        for nest in nest_numbers:
            # The workbook keeps the same name in both modes: sibling apps
            # (911 Inspection Dimensions, Batch Auditor) locate the nest
            # workbook as '911 BATCH {batch} {nest}.xlsx'.
            dest_name = f"911 BATCH {batch_number} {nest}.xlsx"
            dest_path = batch_folder / nest / dest_name
            shutil.copy2(sdk.long_path(template_path), sdk.long_path(dest_path))
            nest_excel_paths[nest] = dest_path
            log(f"  Copied -> {dest_name}")

            if scribe_available:
                scribe_dir = batch_folder / nest / _SCRIBE_SUBFOLDER
                scribe_dest = scribe_dir / scribe_name
                # Earlier versions dropped the doc loose in the nest root;
                # relocate such a copy instead of duplicating it.
                legacy_dest = batch_folder / nest / scribe_name
                if sdk.exists(scribe_dest):
                    log(f"  Scribe doc already in {nest} -- skipped")
                else:
                    try:
                        sdk.ensure_dir(scribe_dir)
                        if sdk.exists(legacy_dest):
                            legacy_dest.replace(scribe_dest)
                            log(f"  Scribe doc moved -> {nest}\\{_SCRIBE_SUBFOLDER}")
                        else:
                            shutil.copy2(sdk.long_path(scribe_src), sdk.long_path(scribe_dest))
                            log(f"  Scribe doc -> {nest}\\{_SCRIBE_SUBFOLDER}")
                    except Exception as e:
                        log(f"  WARNING: Could not copy scribe doc into {nest}: {e}")

    progress_callback(20)
    if cancel_event.is_set():
        return

    # ------------------------------------------------------------------ #
    # Step 5 -- Copy Working Forecast List into batch folder, load it
    # ------------------------------------------------------------------ #
    log("Copying Working Forecast List...")
    forecast_src = _forecast_dir(forecast_override) / forecast_filename
    if not sdk.exists(forecast_src):
        raise FileNotFoundError(
            f"Working Forecast List not found at:\n{forecast_src}\n"
            "Check the 'Forecast and Inventory Reports Directory' and "
            "'Working Forecast Filename' settings, and that the folder is synced."
        )

    forecast_copy = batch_folder / forecast_filename
    sdk.copy_resilient(forecast_src, forecast_copy, log)  # hydrate + locked-open message (Hard Rule 13)
    log(f"Forecast copy : {forecast_copy}")

    log("Loading 911 Forecast sheet...")
    forecast_wb = sdk.load_workbook_resilient(forecast_copy, log=log, data_only=True)
    # Locate the forecast columns once, by header name (Hard Rules 1 & 2).
    forecast_ws, forecast_hdr, forecast_nest_col, forecast_out_cols = \
        _locate_forecast(forecast_wb, log)

    progress_callback(25)
    if cancel_event.is_set():
        forecast_wb.close()
        return

    progress_callback(30)

    # ------------------------------------------------------------------ #
    # Per-nest processing loop
    # ------------------------------------------------------------------ #
    qty_mismatches = []   # (nest, dypn, wo, batch qty, packet qty)
    qty_unverified = []   # (nest, dypn, wo, batch qty) -- not in packet summary
    missing_forecast = []  # nests with no forecast row (cols A-C left blank)
    template_backup = []   # nests whose inspection tab had lost its formulas
    total_nests = len(nest_numbers)

    # -- Difficulty ratings: read the schedule ONCE for the whole batch -----
    # Owned by the sibling 911_remove_ticket (the single home of the stamp
    # helpers), so the lookup and the colour legend live in one place.
    diff_map, diff_problem, unrated_nests = {}, "", []
    _stamps = None
    if do_stamping and stamp_difficulty:
        _stamps = _load_omit_stamp_helpers(log)
        if _stamps is not None and hasattr(_stamps, "_load_difficulty_map"):
            diff_map, diff_problem = _stamps._load_difficulty_map(params, log)
        else:
            diff_problem = ("The 911 Remove Ticket helpers could not be loaded, "
                            "so no difficulty labels were stamped.")
        if diff_problem:
            log(f"  WARNING: {diff_problem.splitlines()[0]}")
    for nest_idx, nest in enumerate(nest_numbers):
        if cancel_event.is_set():
            break

        log(f"\n{'='*50}")
        log(f"Processing nest {nest_idx+1}/{total_nests}: {nest}")
        log(f"{'='*50}")

        nest_excel = nest_excel_paths[nest]
        wb = sdk.load_workbook_resilient(nest_excel, log=log)
        nest_ws = wb["NEST"]

        # Steps 5-7 all write into the same NEST sheet, so they are one
        # toggle. matl_type still feeds Step 9's material fill, so it is read
        # from the packet even when the workbook write is skipped.
        mil_spec, matl_type, batch_rows = None, None, []

        if not do_nest_data:
            log("  [skipped] Nest Workbook Data unchecked.")
            if do_stamping:
                _, matl_type, _ = _get_pdf_data_for_nest(nest_packages_folder, nest, log)
        else:
            # -- Step 5: Forecast data -> NEST cols A-C, starting row 4 ------
            log(f"  [Step 5] Extracting forecast rows for {nest}...")
            forecast_rows = _copy_forecast_rows(
                forecast_ws, forecast_hdr, forecast_nest_col, forecast_out_cols, nest)
            if not forecast_rows:
                missing_forecast.append(nest)
                log(f"  WARNING: No forecast rows found for nest {nest} in the "
                    f"'{forecast_ws.title}' sheet (column "
                    f"{get_column_letter(forecast_nest_col)}).")
                _flag_forecast_gap(nest_ws, nest, forecast_ws.title, log)
            else:
                log(f"  Found {len(forecast_rows)} forecast rows.")
                _paste_forecast_into_nest(nest_ws, forecast_rows)

            # -- Step 6: PDF -> MIL-S spec (D4) + MATL (E4) ------------------
            log(f"  [Step 6] Reading MIL SPEC / MATERIAL from nest packet...")
            mil_spec, matl_type, ferrous = _get_pdf_data_for_nest(
                nest_packages_folder, nest, log)

            # PLATE mode: the packet's own FERROUS flag decides -- 'F'
            # (carbon steel) plate takes the literal 'N/A' instead of the
            # packet's MIL spec; non-ferrous ('N'/'A') keeps the real one.
            effective_mil = _effective_mil_spec(mil_spec, ferrous, plate)
            if effective_mil == "N/A" and mil_spec != "N/A":
                log(f"  FERROUS: {ferrous} (carbon plate) -> MIL Spec D4 set "
                    f"to N/A (packet said {mil_spec or 'nothing'}).")
            elif plate and ferrous:
                log(f"  FERROUS: {ferrous} (non-ferrous plate) -> MIL Spec comes "
                    f"from each part's PART SKETCH page (move ticket said "
                    f"{mil_spec or 'nothing'}).")
            elif plate:
                log("  WARNING: No FERROUS flag in the nest packet -- cannot tell "
                    "carbon from non-ferrous, so MIL Spec is left BLANK to be "
                    f"filled in by hand (packet said {mil_spec or 'nothing'}).")

            mil_left_blank = plate and effective_mil is None
            if effective_mil:
                nest_ws.cell(4, 4).value = effective_mil   # D4
                log(f"  MIL Spec -> D4: {effective_mil}")
            elif mil_left_blank:
                nest_ws.cell(4, 4).value = None            # a re-run must not keep an old spec
            else:
                log(f"  WARNING: MIL spec not found in nest packet.")

            if matl_type:
                nest_ws.cell(4, 5).value = matl_type  # E4
                log(f"  Material -> E4: {matl_type}")
            else:
                log(f"  WARNING: MATERIAL not found in nest packet (left blank).")

            # -- Step 7: BATCH LIST -> NEST cols F-K, starting row 4 ---------
            log(f"  [Step 7] Extracting batch rows for {nest}...")
            try:
                batch_rows = _get_batch_rows_for_nest(batch_list_path, nest,
                                                      qty_col_override=qty_col)
            except ValueError as e:
                log(f"  WARNING: {e} -- skipping batch data for {nest}")
                batch_rows = []

            if not batch_rows:
                log(f"  WARNING: No batch rows found for nest {nest}.")
            else:
                log(f"  Found {len(batch_rows)} batch rows.")
                batch_rows, moved = _order_rows_like_packet(
                    batch_rows, packet_qtys.get(nest) or {})
                if moved:
                    log("  Parts ordered to match the nest packet's SUMMARY OF NEST.")
                _paste_batch_rows_into_nest(nest_ws, batch_rows)

                # Residual QTY check: even the verified column can disagree
                # with the packet on individual rows -- highlight those cells
                # and collect them for the end-of-run summary.
                _flag_qty_mismatches(nest_ws, batch_rows,
                                     packet_qtys.get(nest) or {}, nest,
                                     nest_excel.name, log,
                                     qty_mismatches, qty_unverified)

            # -- Fill A-E down for every part row (SCRIBE mirrors NEST) -------
            num_parts = len(batch_rows)
            if num_parts > 1:
                _fill_nest_part_rows(nest_ws, num_parts)
                log(f"  Filled MIL spec / material / forecast down {num_parts} part rows.")
            if mil_left_blank:
                # The fill-down only fills BLANK cells, so on a re-run over an
                # older workbook the part rows would keep the spec it wrote then.
                for r in range(4, 4 + max(num_parts, 1)):
                    nest_ws.cell(r, 4).value = None
            if mil_left_blank and ferrous and batch_rows:
                # Non-ferrous plate: each part's own spec, off its sketch page.
                nest_pdf = _find_nest_pdf(nest_packages_folder, nest)
                try:
                    sketch_specs = _parse_sketch_mil_specs(nest_pdf) if nest_pdf else {}
                except Exception as e:
                    log(f"  WARNING: Could not read the PART SKETCH pages of "
                        f"{nest} for MIL specs: {e}")
                    sketch_specs = {}
                _fill_part_mil_specs(nest_ws, batch_rows, sketch_specs, log)

            # -- SCRIBE VERIFICATION table: exactly one row per part ----------
            _fit_scribe_table(wb, num_parts, log)

            # -- PLATE only: forecast TRACE/MIC -> SCRIBE 'UNIQUE - TRACE' ----
            # The plate template ships the column empty (never the shape
            # template's hardcoded "N/A"); fill it from the forecast so it is
            # not overlooked, and leave it blank when the forecast is blank.
            if plate:
                _fill_scribe_trace(wb, forecast_rows, num_parts, log)

            # -- Center the whole NEST tab (the templates only center a patch) --
            _center_nest_sheet(nest_ws, num_parts)

        # -- Step 8a: Collect part rows (WO / DYPN / qty) from NEST ------
        log(f"  [Step 8] Reading DYPN values from NEST col G...")
        part_rows = _get_dypn_rows(nest_ws)
        # Worked out now (the workbook is open), used only if the template's
        # own formulas turn out to be missing - so its notes wait until then.
        backup_notes = []
        part_descs = (_part_descriptions(wb, nest_ws, backup_notes.append, plate)
                      if part_rows else [])
        if not part_rows:
            log(f"  WARNING: No DYPN values found in NEST col G.")
        else:
            log(f"  Found {len(part_rows)} DYPN rows.")

        # -- Save and close openpyxl workbook before Excel COM opens it --
        log(f"  Saving {nest_excel.name}...")
        sdk.save_workbook(wb, nest_excel)
        wb.close()

        # -- Step 8b: Copy inspection sheets via Excel COM ---------------
        # openpyxl's copy_worksheet drops conditional formatting rules
        # on copy (verified: 350 CF rules on template -> 0 on copy).
        # Excel's native Sheet.Copy preserves them.
        if part_rows and do_inspection:
            log(f"  Building {len(part_rows)} inspection sheet(s) via Excel...")
            try:
                if _build_inspection_sheets_via_excel(nest_excel, part_rows,
                                                      log, part_descs):
                    template_backup.append(nest)
                    log("  NOTE: this workbook's INSPECTION SHEET tab has no Part "
                        "Description formulas (the template was changed) - 911 "
                        "Setup filled Part Description in itself.")
                    for note in backup_notes:
                        log(note)
            except Exception as e:
                log(f"  ERROR: Excel COM inspection sheet build failed: {e}")
                raise
        elif part_rows:
            log("  [skipped] Inspection Sheets unchecked.")

        log(f"  Done: {nest_excel.name}")

        # -- Step 9: Build MOVE TICKET OMIT PDF (remove MOVE TICKET pages, keep MIL-SPEC/HULL) --
        if do_stamping:
            log(f"  [Step 9] Extracting drawings for {nest}...")
            drawings_dest = batch_folder / nest / f"{nest} MOVE TICKET OMIT.pdf"
            difficulty = None
            if stamp_difficulty and not diff_problem and _stamps is not None:
                difficulty = _stamps._lookup_difficulty(diff_map, nest)
                if difficulty:
                    log(f"  Difficulty: {difficulty}")
                else:
                    unrated_nests.append(str(nest))
            _extract_nest_drawings(nest_packages_folder, nest, drawings_dest, log,
                                   batch=batch_number, material_hint=matl_type or "",
                                   difficulty=difficulty, batch_folder=batch_folder)
        else:
            log("  [skipped] PDF Stamping unchecked.")

        pct = 30 + int(65 * (nest_idx + 1) / total_nests)
        progress_callback(pct)

    # ------------------------------------------------------------------ #
    # Cleanup
    # ------------------------------------------------------------------ #
    forecast_wb.close()

    # ------------------------------------------------------------------ #
    # Difficulty disclaimer -- nothing is printed on a packet whose nest has
    # no rating, so the omission is surfaced in a popup the user must dismiss
    # rather than a log line that scrolls past (C.D. 2026-07-31).
    # ------------------------------------------------------------------ #
    if do_stamping and stamp_difficulty and (diff_problem or unrated_nests):
        if diff_problem:
            body = diff_problem
        else:
            shown = "\n".join(f"  - {n}" for n in unrated_nests[:25])
            body = (f"{len(unrated_nests)} of {total_nests} nest(s) were stamped "
                    f"WITHOUT a difficulty label because the nest has no rating "
                    f"colour on the EB 922 Schedule (CURRENT PIPELINE, column E), "
                    f"is marked N/A, or is not listed:\n\n{shown}"
                    + ("\n  ..." if len(unrated_nests) > 25 else "")
                    + "\n\nEverything else on those packets stamped normally.")
        sdk.show_warning(params, "Difficulty label - not stamped", body)

    # ------------------------------------------------------------------ #
    # Forecast-coverage summary -- a missing forecast row leaves NEST cols
    # A-C blank, which previously looked like a clean run. Surface it loudly
    # and actionably so it can't be mistaken for success.
    # ------------------------------------------------------------------ #
    if missing_forecast:
        log(f"\n{'!'*50}")
        log(f"FORECAST DATA MISSING -- NEST columns A-C left BLANK for "
            f"{len(missing_forecast)} of {total_nests} nest(s):")
        log(f"  {', '.join(missing_forecast)}")
        log(f"These nests were not found in the Working Forecast List's "
            f"'{forecast_ws.title}' sheet. Most often the forecast is out of "
            "date or not fully synced on this machine.")
        log("FIX: in OneDrive, right-click the 'Forecast and Inventory Reports' "
            "folder -> 'Always keep on this device', let it finish syncing, then "
            "re-run 911 Setup. (If these nests have not been added to the "
            "forecast yet, add them there first.)")
        log("Each affected workbook has NEST A4:C4 highlighted yellow with a "
            "note saying the same thing. To fill them in later, re-run 911 "
            "Setup on the nest with ONLY 'Nest Workbook Data' ticked - that "
            "leaves the folders, inspection sheets and stamped PDFs alone.")
        log(f"{'!'*50}")
        # The run DID work; it just did not produce complete workbooks, and
        # until v2.5.0 it still ended on a plain green tick. That is how two
        # batches reached the floor with blank forecast columns.
        sdk.set_run_outcome(
            params, sdk.RUN_OUTCOME_WARNING,
            f"Forecast columns A-C left blank on {len(missing_forecast)} of "
            f"{total_nests} nest(s) ({', '.join(missing_forecast[:5])}"
            + (" ..." if len(missing_forecast) > 5 else "")
            + ") - those nests are not in the Working Forecast List yet.")

    # ------------------------------------------------------------------ #
    # The template lost its Part Description formulas (v2.6.0). The sheets
    # are right - the backup filled them - but every run stays on the backup
    # until someone puts the formulas back, so this one pops (the
    # maintainer's call, 2026-11-19). ONE item for the whole run.
    # ------------------------------------------------------------------ #
    if template_backup:
        template_name = "911 PLATE BATCH _.xlsx" if plate else "911 BATCH _.xlsx"
        sdk.flag_action(
            params,
            f"The template '{template_name}' has been modified and needs to be "
            f"fixed for 911 Setup to work properly - tell a TechDeck admin",
            "Its INSPECTION SHEET tab is missing the formulas that fill in Part "
            "Description.\n"
            "911 Setup filled Part Description in itself this time, so check it "
            "on the inspection sheets for: "
            + ", ".join(template_backup[:8])
            + (" ..." if len(template_backup) > 8 else "") + "\n"
            "(A nest workbook made before the template was fixed says this too.)")

    # ------------------------------------------------------------------ #
    # QTY verification summary -- repeated at the end so warnings that
    # scrolled by during the run cannot be missed.
    # ------------------------------------------------------------------ #
    if qty_mismatches or qty_unverified:
        log(f"\n{'!'*50}")
        log("QTY VERIFICATION -- MANUAL REVIEW NEEDED:")
        for nest, dypn, wo, qty, pdf_qty in qty_mismatches:
            log(f"  MISMATCH    {nest}  {dypn} / {wo}: BATCH LIST says {qty}, "
                f"nest packet says {pdf_qty} -- workbook has the packet's "
                f"{pdf_qty} (cell highlighted yellow)")
        for nest, dypn, wo, qty in qty_unverified:
            log(f"  UNVERIFIED  {nest}  {dypn} / {wo}: qty {qty} not found "
                f"in the packet summary")
        log("Cross-check these against page 2 of the nest packet PDF "
            "before releasing paperwork.")
        log(f"{'!'*50}")
    elif packet_qtys:
        log("\nAll part quantities verified against the nest packet PDFs.")

    # ------------------------------------------------------------------ #
    # Schedule status -- these nests are now SET UP (v1.9.0, C.D. 2026-08-10)
    #
    # Gated on folder setup AND nest workbook data, because those two are what
    # "this nest has been set up" actually means. A re-run with only PDF
    # Stamping (or only Inspection Sheets) ticked re-does one artefact and
    # must not advance anything.
    #
    # Only rows sitting at 'NEED SETUP' move -- which is exactly where the
    # cards stage leaves a nest it carded, including earlier in THIS run. A
    # nest still at 'NEED TEAMS/SETUP' has never been carded, so it stays put
    # rather than skipping the card stop entirely.
    # ------------------------------------------------------------------ #
    if do_folders and do_nest_data:
        cards_mod = _load_teams_cards(log)
        _sched_template = None
        if cards_mod is not None:
            try:
                _sched_template = cards_mod._load_card_template()
            except (OSError, json.JSONDecodeError) as exc:
                log(f"\n  ! EB 922 Schedule STATUS not updated - "
                    f"card_template.json could not be read ({exc}).")
        if cards_mod is not None and _sched_template is not None:
            cards_mod._advance_schedule_status(
                params, _sched_template, log,
                [(batch_number, n) for n in nest_numbers],
                [_sched_template.get("status_after_cards",
                                     cards_mod._STATUS_AFTER_CARDS_DEFAULT)],
                _sched_template.get("status_after_setup",
                                    cards_mod._STATUS_AFTER_SETUP_DEFAULT),
                cancel_event)
    elif do_folders or do_nest_data or do_inspection or do_stamping:
        log("\n  (EB 922 Schedule STATUS left alone - a partial re-run does "
            "not mark a nest set up.)")

    progress_callback(100)
    log(f"\n{'='*50}")
    log(f"911 Setup complete for batch {batch_number}.")
    log(f"Processed {total_nests} nest(s): {', '.join(nest_numbers)}")
    log(f"{'='*50}")


# ---------------------------------------------------------------------------
# CLI entry point for local testing
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys

    batch = input("Enter batch number: ").strip()
    if not batch:
        print("No batch number entered.")
        sys.exit(1)

    ev = threading.Event()

    def _prog(v):
        print(f"  [Progress] {v}%")

    run({"batch_number": batch, "log": print, "settings": {}}, _prog, ev)
