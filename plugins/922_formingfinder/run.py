"""
922 FormingFinder
=================
Discovers formed plate AND formed flat bar PDFs in a 922 QTDR batch using
three methods:
  1. Filename scan for "PLT F" / "BAR F" (DriveWorks appends " F" to a formed
     plate's filename, and - since flat bars are formed in-house - to a flat
     bar's when its Material State is "Formed")
  2. PO workbook NOTES column saying "bend" (a note with a "?" - "BEND?" -
     is a question and is not taken)
  3. PDF content / spatial analysis for unlabeled formed parts

Copies all discovered PDFs into Batch {n} - Documentation/Forming {n}/, merges
them into Forming {n}.pdf, and writes one row per part to the Bent Plates
sheet of the Pallet & Rod Organizer workbook (sorted by SOURCE MATERIAL),
keeping the sheet's QA note under the list. Then prints that sheet through
Excel to Forming {n} CS.pdf, the page the shop used to print by hand.

Everything here is keyed by (ORDER, DYPN), never DYPN alone: two orders in one
batch routinely carry the SAME formed part, and each order needs its own binder
copy and its own Bent Plates row (Batch 490: BL427447 and BM352088 both build
R7211262-H2-3; DYPN-only keying dropped the second one, and only 922 Kitting -
which walks per order - noticed).
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
from copy import copy
from pathlib import Path
from typing import Optional

import fitz
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

try:
    from techdeck.core import plugin_sdk as sdk
except ModuleNotFoundError:
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
    from techdeck.core import plugin_sdk as sdk


# Regex patterns ---------------------------------------------------------------

_UP_DEG_R_RE = re.compile(r'UP\s*\d+(?:\.\d+)?\s*°\s*R', re.IGNORECASE)
_DEG_WORD_RE = re.compile(r'\d+\s*°')
_NUMERIC_WORD_RE = re.compile(r'^\d+\.?\d*$')

PURPLE_HEX = "FF7030A0"
HEADER_FILL_HEX = "FFFFFF00"   # Bent Plates row 2: plain yellow

_THIN = Side(style="thin")
_ALL_BORDERS = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_CENTERED = Alignment(horizontal="center", vertical="center")

BENT_SHEET = "Bent Plates"

# The QA note under the Bent Plates table. The organizer template puts it in
# B38:D38, bold, wrapped, boxed, on a 36pt row. This text is the template's -
# it is only written when a sheet has lost its own (an older run wiped it);
# a sheet that still has one keeps its own words.
DISCLAIMER_TEXT = ('CHECK IN WITH QA BEFORE FORMING ANY SMALL PLATES '
                   '(bend length or cut length under 1")')
DISCLAIMER_ROW = 38
DISCLAIMER_HEIGHT = 36.0
_XL_TYPE_PDF = 0          # xlTypePDF


# DYPN helpers -----------------------------------------------------------------

def _dypn_from_filename(filename: str) -> str:
    """Extract DYPN from filename: the portion before ' PLT' or ' BAR'."""
    for token in (" PLT", " BAR"):
        idx = filename.find(token)
        if idx != -1:
            return filename[:idx].strip()
    return Path(filename).stem


def _has_formed_suffix(name: str) -> bool:
    """DriveWorks marks a formed part's filename with ' F' after the type
    token: '{DYPN} PLT F' (formed mounting plate project) and '{DYPN} BAR F'
    (FLAT BAR project with Material State = Formed). Case-sensitive on
    purpose, same as the original PLT-only scan."""
    return "PLT F" in name or "BAR F" in name


def _is_part_pdf(name: str) -> bool:
    """A plate or flat-bar part PDF. ' BAR' keeps its leading space so a DYPN
    that merely contains the letters can't misfire ('PLT' predates this and
    stays as-is for back-compat)."""
    return "PLT" in name or " BAR" in name


def _bent_suffix(dypn: str) -> str:
    """E.g. 'E6492162-H22-3' -> 'H22-3 BEND' (suffix is everything from first -H)."""
    idx = dypn.find("-H")
    if idx == -1:
        return f"{dypn} BEND"
    return f"{dypn[idx + 1:]} BEND"


def _is_skipped(pdf: Path, batch_path: Path, batch_no: str) -> bool:
    try:
        rel = pdf.relative_to(batch_path)
    except ValueError:
        return False
    parts_lower = [seg.casefold() for seg in rel.parts]
    if "repeat batches" in parts_lower:
        return True
    doc_name = f"batch {batch_no} - documentation".casefold()
    if doc_name in parts_lower:
        return True
    return False


# ORDER helpers ----------------------------------------------------------------

def _order_from_folder_name(folder: str) -> str:
    """Order number from a batch order folder name - the DYPN always follows
    the first hyphen ('BL427447-R7211262-H2' -> 'BL427447')."""
    return folder.split("-", 1)[0].strip()


def _order_for_pdf(pdf: Path, batch_path: Path, known_orders: set[str]) -> str:
    """The ORDER a discovered PDF belongs to = its top-level batch folder.
    Prefer a name the PO actually knows (whole folder, then the leading token);
    fall back to the leading token so a missing PO still separates orders.
    '' when the PDF isn't under an order folder at all."""
    try:
        rel = pdf.relative_to(batch_path)
    except ValueError:
        return ""
    if len(rel.parts) < 2:
        return ""
    folder = rel.parts[0]
    guess = _order_from_folder_name(folder)
    if known_orders:
        if folder.casefold() in known_orders:
            return folder
        if guess.casefold() in known_orders:
            return guess
    return guess


def _unique_dest(forming_dir: Path, name: str, used: set[str]) -> Path:
    """Destination for a binder copy, de-duplicated by name. Two orders can
    carry the same formed part, so their drawings share a filename - both
    belong in the binder, so the second becomes '<name> (2).pdf' (the Explorer
    convention) and both get merged into Forming {n}.pdf."""
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate, i = name, 1
    while candidate.casefold() in used:
        i += 1
        candidate = f"{stem} ({i}){suffix}"
    used.add(candidate.casefold())
    return forming_dir / candidate


# PO workbook ------------------------------------------------------------------

def _find_po_workbook(doc_folder: Path, batch_no: str) -> Optional[Path]:
    matches = [
        p for p in doc_folder.glob(f"PO H{batch_no} QF-QU-09 REV C*.xlsx")
        if not p.name.startswith("~")
    ]
    return sorted(matches)[0] if matches else None


def _find_organizer_workbook(doc_folder: Path, batch_no: str) -> Optional[Path]:
    matches = [
        p for p in doc_folder.glob(f"PO H{batch_no} Pallet & Rod Organizer*.xlsx")
        if not p.name.startswith("~")
    ]
    return sorted(matches)[0] if matches else None


# Source-material classification off the PO's SOURCE MATERIAL sheet
# descriptions. Real Batch 485 text: plates read 'OSS 0.625 THK', rods read
# 'OSS 0.625 OD ASTM A36'. \bOD\b (word-bounded) so 'ROD'/'BODY' can't misfire.
# Flat bars (formable in-house since 2026-08) are matched on 'FLAT BAR' only -
# a bare \bBAR\b would also hit 'BAR STOCK'-style rod text.
_THK_RE = re.compile(r"\bTHK\b|\bPLATE\b", re.IGNORECASE)
_OD_RE = re.compile(r"\bOD\b|\bROD\b", re.IGNORECASE)
_BAR_RE = re.compile(r"\bFLAT\s*BAR\b", re.IGNORECASE)

# The kinds that can be a FORMED part (a rod never is).
_FORMABLE_KINDS = ("plate", "bar")


def _material_kind(desc: str) -> str:
    """'plate' | 'bar' | 'rod' | 'unknown' from a source-material description.
    Conflicting formable-vs-rod evidence (one 485 row says THK in Scribe and
    OD in Part Description) is 'unknown' — never guess a formed part onto a
    rod. THK + FLAT BAR together is fine (both say formable) and reads as
    'plate'."""
    plate = bool(_THK_RE.search(desc))
    bar = bool(_BAR_RE.search(desc))
    rod = bool(_OD_RE.search(desc))
    if (plate or bar) and not rod:
        return "plate" if plate else "bar"
    if rod and not (plate or bar):
        return "rod"
    return "unknown"


def _load_material_descs(wb, log) -> dict[str, str]:
    """{serial_casefold: 'scribe desc / part desc'} from the SOURCE MATERIAL
    sheet. Empty (with a log line) when the sheet or headers are missing."""
    smap = {s.strip().casefold(): s for s in wb.sheetnames}
    name = smap.get('source material')
    if not name:
        log("PO workbook: no SOURCE MATERIAL sheet - source-material "
            "descriptions unavailable for plate/rod disambiguation.")
        return {}
    ws = wb[name]
    hdr, cols = None, {}
    for r in range(1, min(ws.max_row, 10) + 1):
        row_map = {}
        for c in range(1, ws.max_column + 1):
            v = ws.cell(row=r, column=c).value
            if isinstance(v, str) and v.strip():
                row_map[v.strip().upper()] = c
        if 'SOURCE MATERIAL' in row_map:
            hdr, cols = r, row_map
            break
    if hdr is None:
        log("PO workbook: SOURCE MATERIAL sheet has no header row.")
        return {}
    ser_col = cols['SOURCE MATERIAL']
    desc_cols = [cols[k] for k in ('SCRIBE DESCRIPTION', 'PART DESCRIPTION')
                 if k in cols]
    out: dict[str, str] = {}
    for r in range(hdr + 1, ws.max_row + 1):
        ser = ws.cell(row=r, column=ser_col).value
        if ser in (None, ''):
            continue
        text = " / ".join(str(ws.cell(row=r, column=c).value).strip()
                          for c in desc_cols
                          if ws.cell(row=r, column=c).value not in (None, ''))
        out.setdefault(str(ser).strip().casefold(), text)
    return out


def _read_po_sheet(po_path: Path, log) -> tuple[list[dict], dict]:
    """(rows, serial -> description) off a QF-QU-09-shaped 'PO' sheet.

    Shared by the BATCH master PO and an ORDER's own PO workbook, which carry the
    same sheet in the same shape - and which can DISAGREE: Batch 499's master PO
    numbered order FL332457's tubes -3/-4 while the order's own PO, the organizer,
    the CAD folders and the .lst files all said -4/-5. Reading both through one
    function is what lets the caller prefer the order's copy.

    Returns ([], {}) with a log line when the sheet or its header row is missing -
    never raises, because a readable-but-odd PO must not sink the run.
    """
    # Resilient load: on a fresh Files-On-Demand sync the PO workbook can be a
    # cloud-only placeholder - a plain load_workbook dies in zipfile with
    # OSError [Errno 22] even though the file exists (bit NRAPINI-LT, Batch 481).
    wb = sdk.load_workbook_resilient(po_path, log=log, data_only=True)
    try:
        if 'PO' not in wb.sheetnames:
            log(f"  {po_path.name}: no 'PO' sheet.")
            return [], {}
        ws = wb['PO']

        # Locate the header row by scanning for cells named ORDER + DYPN.
        header_row, headers = None, {}
        for r in range(1, min(ws.max_row, 30) + 1):
            row_map = {v.strip().upper(): c
                       for c in range(1, ws.max_column + 1)
                       for v in (ws.cell(row=r, column=c).value,)
                       if isinstance(v, str)}
            if 'DYPN' in row_map and 'ORDER' in row_map:
                header_row, headers = r, row_map
                break
        if header_row is None:
            log(f"  {po_path.name}: could not locate the header row.")
            return [], {}

        missing = [h for h in ('ORDER', 'PPN', 'DYPN', 'NOTES', 'SOURCE MATERIAL')
                   if h not in headers]
        if missing:
            log(f"  {po_path.name}: missing header columns: {missing}")

        def cell_val(r: int, name: str):
            col = headers.get(name)
            return None if col is None else ws.cell(row=r, column=col).value

        rows = []
        for r in range(header_row + 1, ws.max_row + 1):
            dypn = cell_val(r, 'DYPN')
            if not dypn:
                continue
            rows.append({
                'ORDER': cell_val(r, 'ORDER'),
                'PPN': cell_val(r, 'PPN'),
                'DYPN': str(dypn).strip(),
                'NOTES': cell_val(r, 'NOTES'),
                'SOURCE MATERIAL': cell_val(r, 'SOURCE MATERIAL'),
            })
        return rows, _load_material_descs(wb, log)
    finally:
        wb.close()


def _serial(value) -> str:
    """A SOURCE MATERIAL cell as the text the serial sets are keyed by. openpyxl
    hands back a numeric serial as int or float, and '218002191.0' matches
    nothing."""
    if value in (None, ''):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _row_kind(row: dict, descs: dict) -> str:
    """'plate' / 'bar' / 'rod' / 'tube' / 'unknown' for one PO row.

    The SERIAL decides a tube, not the description: a formed plate or flat bar is
    never cut from tube stock, and the serial sets are already the single source
    of truth (sdk.ALL_TUBE_MATERIALS, shared with 922 LST Organizer and Batch
    Auditor). That matters because a PO workbook need not carry a SOURCE MATERIAL
    sheet at all - Batch 499's has an empty BOM, so every description is '' and
    the description-based test can only answer 'unknown'.
    """
    serial = _serial(row.get('SOURCE MATERIAL'))
    if not serial:
        return "unknown"
    if serial in sdk.ALL_TUBE_MATERIALS:
        return "tube"
    return _material_kind(descs.get(serial.casefold(), ""))


def _order_dir(batch_path: Path, order: str) -> Optional[Path]:
    """The batch's top-level folder for `order`, or None. Folders are named
    '{ORDER}-{PPN}' (FK411600-H6512163-H17), so the order number is the part
    before the first hyphen - the same convention _order_for_pdf reads."""
    want = str(order).strip().casefold()
    if not want:
        return None
    for d in sorted(p for p in batch_path.iterdir() if sdk.is_dir(p)):
        if d.name.split('-', 1)[0].strip().casefold() == want:
            return d
    return None


def _find_order_po(order_dir: Path) -> Optional[Path]:
    """The order folder's own PO workbook, or None. Named after the part number
    ('H6512163-H17.xlsx'), so take the one .xlsx at the top of the folder."""
    matches = [p for p in order_dir.glob("*.xlsx") if not p.name.startswith("~")]
    return sorted(matches)[0] if matches else None


def _resolve_by_ppn(dypn: str, order: str, batch_path: Path, master_rows: list,
                    descs: dict, order_cache: dict, log) -> tuple:
    """(row, note) for a formed part whose exact (order, DYPN) is not on the PO.

    The drawing's item number and the PO's can disagree - Batch 499's CAD named
    the formed bar 'H6512163-H17-2 BAR.pdf' while every PO called the same piece
    '-1', because the master PO's tube items sat one number behind the CAD. The
    PPN is the part of the name both sides always agree on (DYPN minus its last
    segment, true on 173 of 173 rows of Batch 499's PO), so fall back to it:

      * the BATCH master PO first. It is the authority - it is the file the user
        maintains and the one every other app reads.
      * then the order folder's own workbook, only when the master has no row for
        that PPN at all. Those copies are NOT per-order POs: each one holds the
        whole batch PO as it stood when the order folder was built, so an older
        one carries rows the master has since had corrected out of it (Batch
        499's `H7931062-H13.xlsx` still lists an `H7931062-H3-3` that was deleted
        from the master on purpose). Useful as a last resort, never an override.

    Then drop every row that cannot BE a formed part - a tube or a rod - and
    accept the answer only if exactly ONE row is left. That filter is what makes
    the staleness harmless here: Batch 499's H6512163-H17 leaves just '-1'
    (262028652-A231) in BOTH copies once the two 218002191 tube rows go, because
    the numbering only ever shifts on the rows being discarded. Two rows left is
    a coin flip, and a coin flip here puts FORMED on the wrong kit row, so that
    returns no row and the caller raises it for the user instead.
    """
    ppn = sdk.split_dypn(dypn)[0]
    if not ppn:
        return None, ""

    rows = [r for r in master_rows if sdk.split_dypn(r['DYPN'])[0] == ppn]
    where = "the batch PO"
    if not rows and order:
        if order not in order_cache:
            od = _order_dir(batch_path, order)
            po = _find_order_po(od) if od else None
            order_cache[order] = _read_po_sheet(po, log) if po else ([], {})
            if po:
                log(f"  the batch PO has no {ppn} rows; read {po.name} from "
                    f"order {order}'s folder")
        own_rows, own_descs = order_cache[order]
        rows = [r for r in own_rows if sdk.split_dypn(r['DYPN'])[0] == ppn]
        if rows:
            where = f"the PO copy in order {order}'s folder"
            descs = {**descs, **own_descs}
    if not rows:
        return None, ""

    formable = [r for r in rows if _row_kind(r, descs) not in ("tube", "rod")]
    if len(formable) != 1:
        return None, ""
    chosen = dict(formable[0])
    dropped = ", ".join(f"{r['DYPN']} ({_serial(r['SOURCE MATERIAL'])})"
                        for r in rows if r is not formable[0])
    return chosen, (
        f"{dypn} is not on the PO under that number; {where} lists this piece as "
        f"{chosen['DYPN']}, the only one of PPN {ppn}'s rows that is not a tube "
        f"or a rod"
        + (f" (ignored {dropped})" if dropped else "")
        + f" - using SOURCE MATERIAL {_serial(chosen['SOURCE MATERIAL'])}")


def _load_po_lookup(po_path: Path, log, po_rows=None, descs=None) -> dict:
    """Return {(order_casefold, dypn_casefold): row metadata} for Bent Plates.

    Keyed by ORDER *and* DYPN because one batch can run the same part for two
    orders (Batch 490: BL427447 + BM352088 both build R7211262-H2-3) and each
    needs its own row. Within one order:

    A DYPN can appear on SEVERAL PO rows with DIFFERENT source materials — the
    dual-material parts carry a formed PLATE and a ROD under one part number
    (Batch 485: H7441366-H417-3 = 262028653-50 plate + -48 rod). Row choice,
    in order:
      1. a row whose NOTES say 'bend' (the PO told us outright - 'BEND?'
         is a question and does not count);
      2. the row whose source-material description reads as FORMABLE (a plate
         via THK, or a flat bar via FLAT BAR) and not a ROD (OD) - a formed
         part is never a rod, so when the PO is silent the material type
         decides. First-row-wins here is what put FORMED on the rods of
         Kitting 485 pages 30/35 (2026-08-05);
      3. anything not rod-like; else the first row, each with a warning.
    """
    if po_rows is None:
        po_rows, descs = _read_po_sheet(po_path, log)
    if not po_rows:
        return {}
    descs = descs or {}

    # Collect EVERY row per (ORDER, DYPN) - first-wins loses the plate/rod
    # distinction, and dropping ORDER loses the second order entirely.
    rows_by_key: dict[tuple[str, str], list[dict]] = {}
    for row in po_rows:
        order = row['ORDER']
        key = (str(order).strip().casefold() if order not in (None, '') else '',
               row['DYPN'].casefold())
        rows_by_key.setdefault(key, []).append(dict(row))

    def _kind(row: dict) -> str:
        return _row_kind(row, descs)

    lookup: dict[tuple[str, str], dict] = {}
    for key, rows in rows_by_key.items():
        bend = [r for r in rows if sdk.note_says_bend(r.get('NOTES'))]
        if bend:
            lookup[key] = bend[0]
            continue
        if len(rows) == 1:
            lookup[key] = rows[0]
            continue
        # Silent PO, several materials: the formed part is the formable one
        # (plate or flat bar), never the rod. The choice note is STASHED on
        # the row, not logged here - the lookup covers every PO DYPN, but only
        # the few actually discovered as formed matter, and the caller logs
        # the note when it uses the row.
        formable = [r for r in rows if _kind(r) in _FORMABLE_KINDS]
        if len(formable) == 1:
            chosen = formable[0]
            word = "plate" if _kind(chosen) == "plate" else "flat bar"
            others = ", ".join(str(r['SOURCE MATERIAL']) for r in rows
                               if r is not chosen)
            desc = descs.get(str(chosen['SOURCE MATERIAL']).strip().casefold(), '?')
            chosen['_PICK_NOTE'] = (
                f"{chosen['DYPN']}: {len(rows)} source materials on the PO; "
                f"using {word} {chosen['SOURCE MATERIAL']} ({desc}) over {others}")
        else:
            non_rod = [r for r in rows if _kind(r) != "rod"]
            chosen = (formable or non_rod or rows)[0]
            chosen['_PICK_WARN'] = (
                f"WARNING: {chosen['DYPN']} has {len(rows)} source materials "
                f"on the PO and none is unambiguously the plate or flat bar - "
                f"using {chosen['SOURCE MATERIAL']}; verify the FORMED tag on "
                f"this part's kit page.")
        lookup[key] = chosen

    # Alias every entry under the DYPN its drawing is actually NAMED with.
    # The drawing (and the organizer's kit pages) build the DYPN as PPN +
    # item, but the PO's own DYPN column can disagree with its PPN column
    # (Batch 496: PPN 'H7658162-H3DR', DYPN 'H7658162-H3-2', drawing
    # 'H7658162-H3DR-2 PLT F.pdf'). The exact key missed, the Bent Plates
    # row went out with no PPN / SOURCE MATERIAL, and 922 Kitting - with no
    # source to check - stamped FORMED on the part's rods too.
    for (order_key, _dypn_key), chosen in list(lookup.items()):
        alias = sdk.ppn_dypn(chosen.get('PPN'), chosen['DYPN'])
        if not alias:
            continue
        alias_key = (order_key, alias.casefold())
        if alias_key in lookup:
            continue
        aliased = dict(chosen)
        aliased['_ALIAS_NOTE'] = (
            f"{alias}: the PO lists this part as {chosen['DYPN']} (PPN "
            f"{chosen['PPN']}); matched it by PPN + item number")
        lookup[alias_key] = aliased

    return lookup


# Method 1 ---------------------------------------------------------------------

def _method1(batch_path: Path, batch_no: str, known_orders: set[str],
             log=lambda *_: None, cancel_event=None) -> dict[tuple[str, str], dict]:
    """Recursively scan for PDFs with 'PLT F' or 'BAR F' in the filename
    (case-sensitive). Keyed by (ORDER, DYPN) so the same part in two orders
    yields two entries."""
    found: dict[tuple[str, str], dict] = {}
    # Poll cancel_event during the rglob walk — over a OneDrive batch tree this
    # single call can run for a long time, and without the check a Cancel click
    # can't interrupt it (the worker thread is stuck in this loop). Emit a
    # heartbeat every ~500 files so the walk doesn't look frozen (a silent
    # full-tree rglob is what made LST Organizer look hung).
    for i, pdf in enumerate(batch_path.rglob("*.pdf")):
        if cancel_event is not None and i % 64 == 0 and cancel_event.is_set():
            break
        if i and i % 500 == 0:
            log(f"  Method 1: scanned {i} PDFs so far...")
        if not _has_formed_suffix(pdf.name):
            continue
        if _is_skipped(pdf, batch_path, batch_no):
            continue
        dypn = _dypn_from_filename(pdf.name)
        if not dypn:
            continue
        order = _order_for_pdf(pdf, batch_path, known_orders)
        key = (order.casefold(), dypn.casefold())
        if key not in found:
            found[key] = {'order': order, 'dypn': dypn,
                          'pdf_path': pdf, 'methods': {1}}
    return found


# Method 2 ---------------------------------------------------------------------

def _resolve_method2_pdf(batch_path: Path, order: str, dypn: str, cancel_event=None) -> Optional[Path]:
    """Find a PDF for DYPN under {batch_root}/{order folder}/CAD-AND-SHOP-PRINTS/.
    Plates and flat bars both qualify; prefer the ' F'-suffixed (formed) file
    over the flat one if both exist."""
    order_folder = None
    for child in batch_path.iterdir():
        if not sdk.is_dir(child):
            continue
        if child.name == order or child.name.startswith(f"{order}-"):
            order_folder = child
            break
    if not order_folder:
        return None

    # CAD-AND-SHOP-PRINTS case-insensitive
    cad_root = None
    for child in order_folder.iterdir():
        if sdk.is_dir(child) and child.name.lower() == "cad-and-shop-prints":
            cad_root = child
            break
    if not cad_root:
        return None

    formed_match: Optional[Path] = None
    flat_match: Optional[Path] = None
    needle = f"{dypn} "
    for i, pdf in enumerate(cad_root.rglob("*.pdf")):
        if cancel_event is not None and i % 64 == 0 and cancel_event.is_set():
            break
        name = pdf.name
        if needle not in name or not _is_part_pdf(name):
            continue
        if _has_formed_suffix(name):
            if formed_match is None:
                formed_match = pdf
        else:
            if flat_match is None:
                flat_match = pdf
    return formed_match or flat_match


def _method2(batch_path: Path, po_lookup: dict, log, cancel_event=None) -> dict[tuple[str, str], dict]:
    """Find DYPNs where PO NOTES say 'bend'; resolve each to a PDF on disk.
    po_lookup is already keyed by (ORDER, DYPN), so a part shared by two orders
    resolves once per order.

    A note with a '?' ('BEND?') is a question, not an instruction, and is NOT
    taken (Batch 518 - two flat plates went into the binder off it). It is
    logged, and Methods 1 and 3 still catch the part if it really is formed."""
    found: dict[tuple[str, str], dict] = {}
    seen_asks: set[tuple[str, str]] = set()
    for key, meta in po_lookup.items():
        if cancel_event is not None and cancel_event.is_set():
            break
        notes = meta.get('NOTES')
        if sdk.note_asks_bend(notes):
            # The alias pass files one row under two keys - say it once.
            ask = (str(meta.get('ORDER') or '').strip(), meta['DYPN'])
            if ask not in seen_asks:
                seen_asks.add(ask)
                log(f"  Method 2: skipped {ask[1]} (order {ask[0] or '?'}) - "
                    f"its note is a question ('{str(notes).strip()}'), not a "
                    f"bend. Change the note to BEND if it is formed.")
            continue
        if not sdk.note_says_bend(notes):
            continue
        order = meta.get('ORDER')
        dypn = meta['DYPN']
        if not order:
            log(f"  Method 2: row for {dypn} has no ORDER value; cannot resolve PDF")
            continue
        pdf = _resolve_method2_pdf(batch_path, str(order).strip(), dypn, cancel_event)
        if not pdf:
            log(f"  Method 2: PDF not found on disk for {dypn} (order {order})")
            continue
        found[key] = {'order': str(order).strip(), 'dypn': dypn,
                      'pdf_path': pdf, 'methods': {2}}
    return found


# Method 3 ---------------------------------------------------------------------

def _is_formed_pdf(pdf: Path) -> bool:
    """Open PDF; return True if Check A (UP X deg R) or Check B (spatial) passes."""
    try:
        sdk.ensure_local(pdf)  # OneDrive placeholder -> download first (Hard Rule 13)
        doc = fitz.open(sdk.long_path(pdf))
    except Exception:
        return False
    try:
        page = doc[0]
        text = page.get_text("text") or ""

        if _UP_DEG_R_RE.search(text):
            return True

        words = page.get_text("words") or []
        tb_top: Optional[float] = None
        for w in words:
            if 'WELDMENT' in w[4].upper() and 'FAB' in w[4].upper():
                tb_top = w[1]
                break
        if tb_top is None:
            for w in words:
                if 'WELDMENT' in w[4].upper():
                    tb_top = w[1]
                    break
        if tb_top is None:
            return False

        x_min = page.rect.width / 2.0
        x_max = page.rect.width
        y_min = tb_top - (tb_top * 0.45)
        y_max = tb_top
        x_span = x_max - x_min
        bevel_cutoff = x_min + x_span * 0.15
        gap_cutoff = page.rect.width * 0.15

        def _in_region(w):
            cx = (w[0] + w[2]) / 2.0
            cy = (w[1] + w[3]) / 2.0
            return x_min <= cx <= x_max and y_min <= cy <= y_max

        sv_words = [w for w in words if _in_region(w)]
        deg_words = [w for w in sv_words if _DEG_WORD_RE.search(w[4])]

        for dw in deg_words:
            if dw[0] < bevel_cutoff:
                continue
            dw_yc = (dw[1] + dw[3]) / 2.0
            for nw in sv_words:
                if not _NUMERIC_WORD_RE.fullmatch(nw[4]):
                    continue
                if nw[2] >= dw[0]:
                    continue
                if dw[0] - nw[2] >= gap_cutoff:
                    continue
                nw_yc = (nw[1] + nw[3]) / 2.0
                if abs(dw_yc - nw_yc) > 8:
                    continue
                return True
        return False
    finally:
        doc.close()


def _method3(
    batch_path: Path,
    batch_no: str,
    known_orders: set[str],
    already_found: set[tuple[str, str]],
    log,
    progress_callback,
    cancel_event: threading.Event,
    progress_start: int,
    progress_end: int,
) -> dict[tuple[str, str], dict]:
    found: dict[tuple[str, str], dict] = {}
    candidates: list[Path] = []
    for i, pdf in enumerate(batch_path.rglob("*.pdf")):
        if i % 64 == 0 and cancel_event.is_set():
            return found
        if not _is_part_pdf(pdf.name):
            continue
        if _has_formed_suffix(pdf.name):
            continue
        if _is_skipped(pdf, batch_path, batch_no):
            continue
        candidates.append(pdf)

    log(f"  Method 3 candidate PDFs: {len(candidates)}")
    total = max(1, len(candidates))
    for i, pdf in enumerate(candidates):
        if cancel_event.is_set():
            return found
        progress_callback(progress_start + int((i / total) * (progress_end - progress_start)))
        dypn = _dypn_from_filename(pdf.name)
        if not dypn:
            continue
        order = _order_for_pdf(pdf, batch_path, known_orders)
        key = (order.casefold(), dypn.casefold())
        if key in already_found:
            continue
        if _is_formed_pdf(pdf):
            found[key] = {'order': order, 'dypn': dypn,
                          'pdf_path': pdf, 'methods': {3}}
            log(f"  Method 3: formed part detected -- {dypn} (order {order or '?'})")
    return found


# Phase 2 ----------------------------------------------------------------------

def _update_bent_plates(
    organizer_path: Path,
    batch_no: str,
    rows_data: list[dict],
    log,
) -> None:
    wb = sdk.load_workbook_resilient(organizer_path, log=log)
    if BENT_SHEET not in wb.sheetnames:
        wb.close()
        raise RuntimeError(f"'{BENT_SHEET}' sheet not found in organizer workbook")
    ws = wb[BENT_SHEET]

    header_row = 2
    headers: dict[str, int] = {}
    scan_cols = max(ws.max_column, 8)
    for c in range(1, scan_cols + 1):
        v = ws.cell(row=header_row, column=c).value
        if isinstance(v, str):
            headers[v.strip().upper()] = c

    required = ['ORDER', 'PPN', 'DYPN', 'SOURCE MATERIAL', 'NOTES']
    missing = [h for h in required if h not in headers]
    if missing:
        wb.close()
        raise RuntimeError(f"Bent Plates header row missing columns: {missing}")

    # What is on the sheet already, keyed by (ORDER, DYPN). The rewrite below
    # clears every row, so anything the USER typed in by hand - the SOURCE
    # MATERIAL this app could not find - would be wiped by the next run and the
    # row would silently go back to blank. Read it first and keep it.
    def _txt(cell_value) -> str:
        return "" if cell_value is None else str(cell_value).strip()

    existing: dict[tuple[str, str], dict] = {}
    for r in range(3, max(ws.max_row, 3) + 1):
        dypn = _txt(ws.cell(row=r, column=headers['DYPN']).value)
        if not dypn:
            continue
        key = (_txt(ws.cell(row=r, column=headers['ORDER']).value).casefold(),
               dypn.casefold())
        existing.setdefault(key, {
            'PPN': ws.cell(row=r, column=headers['PPN']).value,
            'SOURCE MATERIAL': ws.cell(row=r,
                                       column=headers['SOURCE MATERIAL']).value,
        })

    # The QA note under the table goes the same way unless it is read first:
    # the clear below ran to the bottom of the sheet and took B38 with it.
    note = _read_disclaimer(ws, headers)
    if note['found_at'] is None:
        log("  Bent Plates had lost its QA note - writing it back under "
            "the list.")

    # Clear existing data rows from row 3 down across all known header columns
    # - values, borders, fonts and the note's merge - so a rerun with fewer
    # parts leaves no empty boxes and no stray bold cell where the note was.
    last_col = max(headers.values())
    clear_to = max(ws.max_row, 3)
    for merged in [m for m in ws.merged_cells.ranges if m.min_row >= 3]:
        ws.unmerge_cells(str(merged))
    for r in range(3, clear_to + 1):
        for c in range(1, last_col + 1):
            cell = ws.cell(row=r, column=c)
            cell.value = None
            cell.style = "Normal"
    if note['found_at'] is not None:
        ws.row_dimensions[note['found_at']].height = None

    purple_font = Font(color=PURPLE_HEX)
    for i, row in enumerate(rows_data):
        r = 3 + i
        was = existing.get((_txt(row.get('ORDER')).casefold(),
                            _txt(row.get('DYPN')).casefold()), {})
        kept = []
        for field in ('PPN', 'SOURCE MATERIAL'):
            if _txt(row.get(field)) or not _txt(was.get(field)):
                continue
            row = {**row, field: was[field]}      # a hand-typed value stands
            kept.append(f"{field} {_txt(was[field])}")
        if kept:
            log(f"  kept what was already on Bent Plates for "
                f"{row.get('DYPN')}: {', '.join(kept)}")
        ws.cell(row=r, column=headers['ORDER'], value=row.get('ORDER'))
        ws.cell(row=r, column=headers['PPN'], value=row.get('PPN'))
        ws.cell(row=r, column=headers['DYPN'], value=row.get('DYPN'))
        ws.cell(row=r, column=headers['SOURCE MATERIAL'], value=row.get('SOURCE MATERIAL'))
        notes_cell = ws.cell(row=r, column=headers['NOTES'], value=row.get('NOTES'))
        notes_cell.font = purple_font

    # Row 1 title (merged cell; write to top-left)
    ws.cell(row=1, column=1, value=f"BATCH {batch_no}: FORMED PARTS")

    last_row = 2 + len(rows_data)
    _format_bent_plates(ws, headers, last_row=last_row)
    _fit_columns(ws, min(headers.values()), last_col, last_row)

    # The note goes back where the template keeps it (row 38), or two rows
    # under the list when the list is long enough to reach it.
    note_row = max(DISCLAIMER_ROW, last_row + 2)
    _write_disclaimer(ws, note, note_row)
    _set_print_layout(ws, min(headers.values()), last_col, note_row)

    sdk.save_workbook(wb, organizer_path)
    wb.close()


def _read_disclaimer(ws, headers: dict[str, int]) -> dict:
    """The QA note under the Bent Plates table, read before the rewrite clears
    the sheet: the bottom-most filled row, when that row has no DYPN (a part
    row always has one). Keeps the sheet's own words, span, font and height.

    A sheet that has lost its note (every run before v1.7.0 wiped it) gets the
    template's back: B:D under the list, bold, 36pt. `found_at` is the row the
    note was read from, None when it was missing."""
    first_col = min(headers.values())
    last_col = max(headers.values())
    for r in range(ws.max_row, 2, -1):
        filled = [c for c in range(first_col, last_col + 1)
                  if str(ws.cell(row=r, column=c).value or "").strip()]
        if not filled:
            continue
        if str(ws.cell(row=r, column=headers['DYPN']).value or "").strip():
            break                       # the bottom row is a part: no note
        col = filled[0]
        cell = ws.cell(row=r, column=col)
        span = next((m for m in ws.merged_cells.ranges
                     if m.min_row <= r <= m.max_row
                     and m.min_col <= col <= m.max_col), None)
        return {
            'found_at': r,
            'text': str(cell.value).strip(),
            'min_col': span.min_col if span else col,
            'max_col': span.max_col if span else col,
            'font': copy(cell.font),
            'height': ws.row_dimensions[r].height or DISCLAIMER_HEIGHT,
        }
    lo = min(headers['PPN'], headers['SOURCE MATERIAL'])
    hi = max(headers['PPN'], headers['SOURCE MATERIAL'])
    return {
        'found_at': None,
        'text': DISCLAIMER_TEXT,
        'min_col': lo,
        'max_col': hi,
        'font': copy(ws.cell(row=2, column=first_col).font),   # bold header font
        'height': DISCLAIMER_HEIGHT,
    }


def _write_disclaimer(ws, note: dict, row: int) -> None:
    lo, hi = note['min_col'], note['max_col']
    cell = ws.cell(row=row, column=lo, value=note['text'])
    cell.font = note['font']
    cell.alignment = Alignment(horizontal="center", vertical="center",
                               wrap_text=True)
    if hi > lo:
        ws.merge_cells(start_row=row, start_column=lo,
                       end_row=row, end_column=hi)
    _box_span(ws, row, lo, hi)
    ws.row_dimensions[row].height = note['height']


def _box_span(ws, row: int, lo: int, hi: int) -> None:
    """A thin box around cells lo..hi of one row, drawn the way Excel stores
    All Borders on a merged range: the top-left cell fully boxed, the middle
    ones top + bottom, the last one right + top + bottom. Boxing the top-left
    cell alone draws a small box in it."""
    for c in range(lo, hi + 1):
        ws.cell(row=row, column=c).border = Border(
            top=_THIN, bottom=_THIN,
            left=_THIN if c == lo else None,
            right=_THIN if c in (lo, hi) else None)


def _set_print_layout(ws, first_col: int, last_col: int, last_row: int) -> None:
    """Print the list and its note on ONE page, centered both ways - the
    layout of the shop's hand-made 'Forming NNN CS.pdf'. A normal batch fits
    at full size; a list long enough to push the note past row 38 is shrunk
    to fit, because a second page held only the repeated header and the note
    (tried with 45 parts)."""
    ws.print_area = (f"{get_column_letter(first_col)}1:"
                     f"{get_column_letter(last_col)}{last_row}")
    ws.page_setup.orientation = "portrait"
    if ws.sheet_properties.pageSetUpPr is None:
        ws.sheet_properties.pageSetUpPr = PageSetupProperties()
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.print_options.horizontalCentered = True
    ws.print_options.verticalCentered = True


_EXCEL_DEFAULT_WIDTH = 8.43


def _fit_columns(ws, first_col: int, last_col: int, last_row: int) -> None:
    """Widen a column too narrow for its longest header/part text; never
    narrow one. Centered text that does not fit is cut off at BOTH ends
    ('8672862-H36G-'), seen on the Batch 900 sandbox's older organizer, whose
    DYPN column is 13 wide; today's template (18.7) fits every real part
    number, so a current sheet is left exactly as it is. A width set on a
    range of columns (the template's C:D) is widened as one, because a
    second <col> overlapping it makes Excel repair the file."""
    def covering(col):
        for dim in ws.column_dimensions.values():
            if dim.min and dim.max and dim.min <= col <= dim.max:
                return dim
        return None

    for col in range(first_col, last_col + 1):
        longest = max((len(str(ws.cell(row=r, column=col).value or "").strip())
                       for r in range(2, last_row + 1)), default=0)
        need = longest + 2
        dim = covering(col)
        have = (dim.width if dim is not None and dim.width
                else _EXCEL_DEFAULT_WIDTH)
        if need > have:
            if dim is None:
                dim = ws.column_dimensions[get_column_letter(col)]
            dim.width = need


def _format_bent_plates(ws, headers: dict[str, int], last_row: int) -> None:
    """The finish the user used to apply by hand after every run: All Borders
    on every filled cell (title row, header row, data rows), a yellow fill
    on the header row, and every cell centered.

    Row 1's title is a MERGED range, and openpyxl draws a merged range's
    border from its edge cells, not the top-left one alone - so each cell of
    the range gets only its outer sides (what Excel's All Borders produces on
    a merged cell). Setting the top-left cell alone draws one small box."""
    first_col = min(headers.values())
    last_col = max(headers.values())
    fill = PatternFill(fill_type="solid", start_color=HEADER_FILL_HEX,
                       end_color=HEADER_FILL_HEX)

    title = next((m for m in ws.merged_cells.ranges
                  if m.min_row == 1 and m.min_col == first_col), None)
    if title is not None:
        _box_span(ws, 1, title.min_col, title.max_col)
    else:
        ws.cell(row=1, column=first_col).border = _ALL_BORDERS
    ws.cell(row=1, column=first_col).alignment = _CENTERED

    for r in range(2, last_row + 1):
        for c in range(first_col, last_col + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = _ALL_BORDERS
            cell.alignment = _CENTERED
            if r == 2:
                cell.fill = fill


def _export_list_pdf(organizer_path: Path, dest: Path, log) -> bool:
    """Print the Bent Plates sheet to `dest` through Excel - the PDF the shop
    used to make by hand ('Forming NNN CS.pdf'). The sheet's own print layout
    (set by `_set_print_layout`) decides the page.

    Excel opens a staged copy at a short temp path: COM cannot open a path
    past ~218 characters, and the organizer sits deep in the Pilot Program
    tree. Opened read-only and closed unsaved, so nothing on disk changes.
    Returns False with a WARNING logged; the sheet and the binder are already
    written by then, so a missing PDF never fails the run."""
    stage = Path(tempfile.mkdtemp(prefix="formingfinder_"))
    try:
        import pythoncom
    except ImportError:
        log(f"WARNING: no {dest.name} - Excel automation (pywin32) is not "
            f"available.")
        shutil.rmtree(sdk.long_path(stage), ignore_errors=True)
        return False
    try:
        staged = stage / "organizer.xlsx"
        pdf = stage / "list.pdf"
        sdk.copy_resilient(organizer_path, staged, log)
        pythoncom.CoInitialize()
        excel = wb = None
        try:
            excel = sdk.start_office_app("Excel.Application")
            excel.Visible = False
            excel.DisplayAlerts = False
            # Plain path on purpose: Excel COM does not accept the \\?\ prefix.
            wb = excel.Workbooks.Open(str(staged), ReadOnly=True)
            wb.Worksheets(BENT_SHEET).ExportAsFixedFormat(_XL_TYPE_PDF, str(pdf))
        finally:
            if wb is not None:
                try:
                    wb.Close(SaveChanges=False)
                except Exception:
                    pass
            if excel is not None:
                try:
                    excel.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()
        if not sdk.exists(pdf):
            raise RuntimeError("Excel reported success but no PDF appeared")
        shutil.copyfile(sdk.long_path(pdf), sdk.long_path(dest))
        return True
    except PermissionError:
        log(f"WARNING: could not save {dest.name} - it is open somewhere. "
            f"Close it and run this again.")
        return False
    except Exception as exc:
        log(f"WARNING: could not print Bent Plates to {dest.name}: {exc}")
        return False
    finally:
        shutil.rmtree(sdk.long_path(stage), ignore_errors=True)


# Plugin entry -----------------------------------------------------------------

def run(params: dict, progress_callback, cancel_event: threading.Event) -> None:
    log = params.get('log', print)
    console = params.get('console')
    settings = params.get('settings', {}) or {}

    log("Starting 922 FormingFinder...")
    progress_callback(0)

    # Batch input = pick the 'Batch NNN' folder (Sentry Drone capable,
    # family-cache aware — a queued 922 run prompts at most once).
    picked = sdk.request_922_batch_folder(params, settings.get('base_path', ''))
    if picked is None or cancel_event.is_set():
        return  # user cancelled — the helper already flagged the run
    batch_no, batch_path = picked
    doc_folder = batch_path / f"Batch {batch_no} - Documentation"
    progress_callback(5)

    # The moment the batch is known, start hydrating everything this run will
    # read (the PO/organizer workbooks, then every PDF in the batch tree) in
    # the background — the downloads overlap the overwrite prompt below and
    # Methods 1-3's own serial walk, so Method 3's per-PDF content sniff hits
    # local files instead of stalling on OneDrive one file at a time.
    def _read_set():
        yield from doc_folder.glob("*.xlsx")
        yield from batch_path.rglob("*.pdf")
    prefetch = sdk.prefetch_paths(_read_set(), cancel_event=cancel_event)

    # Existing-forming check: prompt before doing any work.
    forming_dir = doc_folder / f"Forming {batch_no}"
    if sdk.exists(forming_dir) and any(forming_dir.iterdir()):
        prompt = "Looks like this batch already has forming. Overwrite existing? Y/N"
        if console and hasattr(console, 'request_input'):
            ans = console.request_input(prompt)
        else:
            ans = input(prompt + ": ")
        if (ans or "").strip().lower() not in {"y", "yes"}:
            prefetch.stop()
            log("Aborted -- existing forming preserved.")
            return
        log("Overwriting existing forming.")

    # PO workbook lookup (drives Method 2 and Bent Plates metadata)
    po_path = _find_po_workbook(doc_folder, batch_no)
    master_rows: list[dict] = []
    master_descs: dict = {}
    if po_path:
        log(f"PO workbook: {po_path.name}")
        master_rows, master_descs = _read_po_sheet(po_path, log)
        po_lookup = _load_po_lookup(po_path, log, master_rows, master_descs)
        log(f"  PO (order, DYPN) pairs indexed: {len(po_lookup)}")
    else:
        log("WARNING: PO workbook (QF-QU-09) not found. Skipping Method 2 and PO metadata lookup.")
        po_lookup = {}

    # Orders the PO knows about - used to read the ORDER off a discovered PDF's
    # folder, and as a DYPN-only metadata fallback when a PDF sits outside any
    # order folder.
    known_orders = {k[0] for k in po_lookup if k[0]}
    po_by_dypn: dict[str, dict] = {}
    for (_order, dypn_key), meta in po_lookup.items():
        po_by_dypn.setdefault(dypn_key, meta)
    progress_callback(10)
    if cancel_event.is_set():
        log("Cancelled.")
        return

    # Method 1
    log("Method 1: scanning filenames for 'PLT F' / 'BAR F'...")
    m1 = _method1(batch_path, batch_no, known_orders, log, cancel_event)
    log(f"  Method 1 found: {len(m1)} DYPN(s)")
    progress_callback(25)
    if cancel_event.is_set():
        log("Cancelled.")
        return

    # Method 2
    if po_lookup:
        log("Method 2: scanning PO NOTES for 'bend'...")
        m2 = _method2(batch_path, po_lookup, log, cancel_event)
        log(f"  Method 2 found: {len(m2)} DYPN(s)")
    else:
        m2 = {}
    progress_callback(40)
    if cancel_event.is_set():
        log("Cancelled.")
        return

    # Combine Methods 1 and 2 results before running Method 3 (which skips duplicates)
    combined: dict[tuple[str, str], dict] = {}
    for src in (m1, m2):
        for key, entry in src.items():
            if key in combined:
                combined[key]['methods'].update(entry['methods'])
            else:
                combined[key] = {
                    'order': entry.get('order', ''),
                    'dypn': entry['dypn'],
                    'pdf_path': entry['pdf_path'],
                    'methods': set(entry['methods']),
                }

    # Method 3
    log("Method 3: scanning PDFs for formed-part visual signature...")
    m3 = _method3(
        batch_path, batch_no, known_orders, set(combined.keys()),
        log, progress_callback, cancel_event,
        progress_start=40, progress_end=70,
    )
    log(f"  Method 3 found: {len(m3)} additional DYPN(s)")
    for key, entry in m3.items():
        combined[key] = entry
    progress_callback(70)
    if cancel_event.is_set():
        log("Cancelled.")
        return

    if not combined:
        log("No formed parts discovered by any method. Nothing to write.")
        progress_callback(100)
        return

    dupes = len(combined) - len({k[1] for k in combined})
    log(f"Total formed parts (order + DYPN): {len(combined)}")
    if dupes:
        log(f"  ({dupes} of them are the same part run for more than one order "
            f"- each gets its own binder copy and Bent Plates row)")

    # Phase 2: copy PDFs into Forming subfolder
    sdk.ensure_dir(forming_dir)
    log(f"Output folder: {forming_dir}")

    # Sort by DYPN then ORDER so the ' (2)' suffix lands on the same order
    # every run (the lower order number keeps the plain filename).
    sorted_for_copy = sorted(
        combined.values(),
        key=lambda e: (e['dypn'].casefold(), (e.get('order') or '').casefold()))
    copied_paths: list[Path] = []
    used_names: set[str] = set()
    for f in sorted_for_copy:
        if cancel_event.is_set():
            log("Cancelled.")
            return
        src = f['pdf_path']
        dest = _unique_dest(forming_dir, src.name, used_names)
        shutil.copy2(sdk.long_path(src), sdk.long_path(dest))
        methods_str = ",".join(str(m) for m in sorted(f['methods']))
        log(f"  copied {dest.name}  (order {f.get('order') or '?'}, "
            f"methods: {methods_str})")
        copied_paths.append(dest)
    progress_callback(85)

    # Merge
    merged_path = forming_dir / f"Forming {batch_no}.pdf"
    log(f"Merging {len(copied_paths)} PDF(s) into {merged_path.name}")
    sdk.merge_pdfs(copied_paths, merged_path)
    progress_callback(90)

    # Build Bent Plates row data (sorted by SOURCE MATERIAL)
    rows_data: list[dict] = []
    order_po_cache: dict = {}
    no_source: list[str] = []     # rows 922 Kitting cannot act on (action item)
    for f in sorted_for_copy:
        order = f.get('order') or ''
        meta = po_lookup.get((order.casefold(), f['dypn'].casefold()))
        if meta is None:
            # PDF outside any known order folder - fall back to DYPN-only
            # metadata so the row still carries PPN / SOURCE MATERIAL.
            meta = po_by_dypn.get(f['dypn'].casefold(), {})
        # Surface the plate-vs-rod choice only for parts actually discovered
        # as formed - it decides which kit row 922 Kitting stamps FORMED.
        if meta.get('_PICK_NOTE'):
            log(f"  {meta['_PICK_NOTE']}")
        if meta.get('_PICK_WARN'):
            log(f"  {meta['_PICK_WARN']}")
        if meta.get('_ALIAS_NOTE'):
            log(f"  {meta['_ALIAS_NOTE']}")

        # Still no source material: the drawing's item number and the PO's can
        # disagree, so try the PPN - the order's own PO first (see
        # _resolve_by_ppn). This is the Batch 499 case.
        if po_lookup and not meta.get('SOURCE MATERIAL'):
            found, note = _resolve_by_ppn(f['dypn'], order, batch_path,
                                          master_rows, master_descs,
                                          order_po_cache, log)
            if found:
                log(f"  {note}")
                meta = {**found, **{k: v for k, v in meta.items()
                                    if v not in (None, '')}}
                meta['SOURCE MATERIAL'] = found.get('SOURCE MATERIAL')

        # PPN is never blank when the DYPN is filled: it is the DYPN minus its
        # last segment, which both the drawing and the PO always agree on (true
        # on all 173 rows of Batch 499's PO). Only the SOURCE MATERIAL needs the
        # PO, so only it can be left for the user.
        ppn = meta.get('PPN') or sdk.split_dypn(f['dypn'])[0] or None

        if po_lookup and not meta.get('SOURCE MATERIAL'):
            # An ACTION ITEM, not just a log line: 922 Kitting reads this row as
            # a contract and stamps FORMED off its SOURCE MATERIAL, so a blank
            # one makes the NEXT app wrong. Batch 499 shipped a formed part with
            # no FORMED tag because this only ever reached the console.
            no_source.append(f"{f['dypn']} (order {order or '?'})")
            log(f"  no SOURCE MATERIAL found for {f['dypn']} (order "
                f"{order or '?'}); PPN {ppn} was filled in from the part number")
        rows_data.append({
            'ORDER': meta.get('ORDER') or (order or None),
            'PPN': ppn,
            'DYPN': f['dypn'],
            'SOURCE MATERIAL': meta.get('SOURCE MATERIAL'),
            'NOTES': _bent_suffix(f['dypn']),
        })

    def _sort_key(row):
        sm = row.get('SOURCE MATERIAL')
        dypn = str(row.get('DYPN') or '')
        order = str(row.get('ORDER') or '')
        if sm is None or sm == '':
            return (1, '', dypn, order)
        return (0, str(sm), dypn, order)
    rows_data.sort(key=_sort_key)

    # ONE item for every row Kitting cannot act on, not one per part.
    if no_source:
        sdk.flag_action(
            params,
            f"{len(no_source)} Bent Plates row(s) have no SOURCE MATERIAL - fill "
            f"it in before running 922 Kitting, which stamps FORMED off that "
            f"column and cannot tell the part's plate from its rod without it.",
            "\n".join(no_source))

    organizer_path = _find_organizer_workbook(doc_folder, batch_no)
    if not organizer_path:
        raise RuntimeError(
            f"Pallet & Rod Organizer workbook not found in {doc_folder}. "
            "Halted Phase 2 write."
        )
    log(f"Updating Bent Plates in: {organizer_path.name}")
    _update_bent_plates(organizer_path, batch_no, rows_data, log)
    progress_callback(95)

    # The list as a PDF, next to the binder - the shop used to print this
    # by hand as 'Forming NNN CS.pdf'.
    list_pdf = forming_dir / f"Forming {batch_no} CS.pdf"
    log(f"Printing the Bent Plates list to {list_pdf.name}")
    list_pdf_made = _export_list_pdf(organizer_path, list_pdf, log)
    if not list_pdf_made:
        sdk.set_run_outcome(params, sdk.RUN_OUTCOME_WARNING,
                            f"no {list_pdf.name} - see the console")
    progress_callback(100)

    log("=" * 50)
    log(f"922 FormingFinder -- Batch {batch_no}")
    log(f"  Total formed parts  : {len(rows_data)}")
    log(f"  List PDF            : {list_pdf.name}"
        f"{'' if list_pdf_made else ' (NOT made - see above)'}")
    log("=" * 50)


# Standalone test harness ------------------------------------------------------
if __name__ == "__main__":
    cancel = threading.Event()
    run(
        params={'log': print, 'settings': {}, 'console': None},
        progress_callback=lambda p: print(f"[{p}%]"),
        cancel_event=cancel,
    )
