"""
922 LST Organizer - v3.4.0
==========================
Gathers the tube-cutting `.lst` files for a 922 batch, files each one into its
source-material folder, and writes ONE color-coded Excel report that reconciles
the batch PO's tube count against what was actually pulled.

Why the rewrite (replaces the v15 lineage):
- The old join was `filename stem -> DYPN -> PO` and broke on real filename
  suffixes (mainly SigmaNest's `_P_TubeN` export tag, plus `-STEP` and the odd
  duplicated `-4A_4A`). A file that failed the join dropped to "Uncategorized"
  AND made its PO part show up as a "missing standard tube" - the exact bug of
  categorized-yet-missing files. Robust normalization + a conservative
  suffix match now resolve all but genuinely
  ambiguous files (a foreign part, or a real letter conflict), which are moved
  to a `Needs Review` folder and listed on the report.
- Output is now a single color-coded `.pdf` (reconciliation + attention + pull
  list), not the old `LST_Overview.txt` + `Tube_Parts_Batch.txt` + `.jsonl`.

v3.1.0 - a trailing REVISION LETTER is the same piece in either direction. The
PO can read `R6455461-H51-4` while the file on disk reads `R6455461-H51-4A-STEP`
(Batch 485), or the reverse; v3.0 only forgave the second case, so the first
reported one physical tube twice - "needs review" AND "missing". The match now
runs through `sdk.match_dypn_variant`, still single-candidate-only, with the
order number breaking a tie when the PO has more than one open variant.

v3.2.0 - batch input is now a FOLDER PICK (`sdk.request_directory` -> the
'Batch NNN' folder, Sentry Drone capable), not a typed batch number; a cache
hit from an earlier 922 plugin in a multi-run skips the pick, and a fresh pick
seeds that same family cache (Hard Rule 10). The report's missing-tubes table
shows each tube's SOURCE MATERIAL description instead of the where-to-look
path hint (the material is what you take to the floor).

v3.3.2 - the report layout moved into the SDK (sdk.ReportPdf) so the 911 LST
Organizer and 902 Batch Validator draw the same report; the run now ends with a
clickable console line that opens the report (sdk.link_output).

v3.3.3 - a PO row whose DYPN disagrees with its own PPN (Batch 496: PPN
H7658162-H3DR, DYPN H7658162-H3-4A) is also matched under PPN + item, the
spelling the drawings use (sdk.ppn_dypn).

v3.4.0 - the PO comes from the PALLET & ROD ORGANIZER first ('PO Info Drop'),
falling back to the QF-QU-09 REV C. The organizer is the living document the
batch is run from; the QF-QU-09 is a quote-time snapshot. On Batch 524 the
QF-QU-09 still filed order BK623307 as R6511264-H15 - the drawings and the
corrected organizer say H1 - so the old read counted the other order's saw-cut
H15 tube as a missing laser tube. Built 2026-08-27 on a side branch and never
shipped; re-done on this code 2026-12-14. With it:
  - a multi-material part's TUBE row wins (sdk.tube_row_wins), never the last
    row read - the two workbooks order those rows differently;
  - only THIS batch's workbooks are candidates: nothing under REPEAT BATCHES,
    no name carrying another batch's H{n};
  - the order-folder workbook step is gone (see _resolve), and with it the
    report's Extra section, which only that step could fill.

Oversized tubes (>0.375" NOM) never have `.lst` files - they're only counted on
the report so the target (standard tubes) reconciles cleanly.
"""
from __future__ import annotations

import re
import shutil
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    from techdeck.core import plugin_sdk as sdk
except ModuleNotFoundError:
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
    from techdeck.core import plugin_sdk as sdk

VERSION = "3.4.0"

NEEDS_REVIEW_FOLDER = "Needs Review"

# Filename/DYPN normalization and the revision-letter variant match live in the
# SDK (sdk.normalize_dypn / split_dypn / match_dypn_variant) so every plugin
# that joins a part number to a file inherits the same rules.
_normalize_part = sdk.normalize_dypn
_split_dypn = sdk.split_dypn


# ── LST discovery ───────────────────────────────────────────────────────────

def _order_dirs(batch_path: Path, batch_no: str) -> List[Path]:
    """Top-level order folders, excluding the batch's own system dirs."""
    doc = f"batch {batch_no} - documentation"
    out = []
    for d in sorted(p for p in batch_path.iterdir() if sdk.is_dir(p)):
        low = d.name.strip().lower()
        if low == doc or low == "repeat batches":
            continue
        out.append(d)
    return out


def _find_lsts_for_order(order_dir: Path, cancel_event=None) -> List[Path]:
    """`.lst` files under any `CAD-AND-SHOP-PRINTS/*/7000/` subtree. Non-repeat
    paths win; repeat paths are a fallback. The walk (and its Hard Rule 11
    cancel polling) lives in `sdk.scan_shop_print_lsts`, shared with the 922
    Batch Repeater's repeat audit."""
    return sdk.scan_shop_print_lsts(order_dir, cancel_event).lsts


# ── PO reading ──────────────────────────────────────────────────────────────

def _cell(row: tuple, idx: Optional[int]) -> Optional[str]:
    if idx is None or idx >= len(row):
        return None
    v = row[idx]
    if v in (None, ""):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _scan_headers(ws, required: List[str], max_rows: int = 25) -> Tuple[int, Dict[str, int]]:
    """Find the row (1-based) holding all `required` header names and return
    {UPPER HEADER: 0-based col}. Streaming, so it works on read-only sheets.
    Looks up by NAME, never a fixed index (Hard Rules 1-2)."""
    want = {h.strip().upper() for h in required}
    for r, row in enumerate(ws.iter_rows(min_row=1, max_row=max_rows, values_only=True), 1):
        found: Dict[str, int] = {}
        for c, val in enumerate(row):
            if val not in (None, ""):
                found[str(val).strip().upper()] = c
        if want.issubset(found):
            return r, found
    raise ValueError(f"headers {sorted(want)} not found in first {max_rows} rows")


class _PoMap(dict):
    """normalized PO DYPN -> (order, serial), plus `aliases`: the PPN + item
    spelling of any row whose DYPN disagrees with its PPN -> that row's key."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.aliases: Dict[str, str] = {}


def _po_spelling(part: str, mapping) -> str:
    """`part` as the PO spells it: itself when the PO has it, else the PO key
    it aliases (see _PoMap), else unchanged."""
    if part in mapping:
        return part
    return getattr(mapping, "aliases", {}).get(part, part)


# The batch's PO rows live in one of two workbooks with the same ORDER / DYPN /
# SOURCE MATERIAL columns under a different sheet name: the Pallet & Rod
# Organizer's 'PO Info Drop' (read first - see _po_candidates) and the
# QF-QU-09 REV C's 'PO'. Their material-description sheets differ the same
# way, and the organizer's serial column can read 'Material ID' / 'Material'.
_PO_SHEET_NAMES = ("po info drop", "po")
_MAT_SHEET_NAMES = ("source material info", "source material")
_MAT_SERIAL_HEADERS = ("SOURCE MATERIAL", "MATERIAL ID", "MATERIAL")
_MAT_DESC_HEADERS = ("PART DESCRIPTION", "SCRIBE DESCRIPTION")


def _read_po(xlsx: Path, log=None) -> Tuple[Dict[str, Tuple[Optional[str], Optional[str]]],
                                            Dict[str, str]]:
    """(dypn_map, serial_desc) from a batch PO workbook - the Pallet & Rod
    Organizer ('PO Info Drop') or the QF-QU-09 REV C ('PO').
       dypn_map:   normalized DYPN -> (order, source-material serial)
       serial_desc: serial -> material description."""
    wb = sdk.load_workbook_resilient(xlsx, read_only=True, data_only=True)
    try:
        smap = {s.strip().casefold(): s for s in wb.sheetnames}
        po_name = next((smap[n] for n in _PO_SHEET_NAMES if n in smap), None)
        if not po_name:
            raise ValueError("workbook has no 'PO Info Drop' or 'PO' sheet")
        po_ws = wb[po_name]
        hdr, cols = _scan_headers(po_ws, ["ORDER", "DYPN", "SOURCE MATERIAL"])
        dypn_map = _PoMap()
        respelled: List[Tuple[str, str]] = []
        aliases: List[Tuple[str, str]] = []
        for row in po_ws.iter_rows(min_row=hdr + 1, values_only=True):
            dypn = _cell(row, cols["DYPN"])
            if not dypn:
                continue
            key = _normalize_part(dypn)
            if key != dypn.upper():
                respelled.append((dypn, key))
            # One DYPN spans several rows when the part takes several
            # materials (a tube plus its mount plates); the TUBE row wins,
            # never whichever row came last (sdk.tube_row_wins).
            serial = _cell(row, cols["SOURCE MATERIAL"])
            prev = dypn_map.get(key)
            if prev is None or sdk.tube_row_wins(prev[1], serial):
                dypn_map[key] = (_cell(row, cols["ORDER"]), serial)
            # Also file it under PPN + item: the drawings are named that way
            # even when the PO's DYPN column disagrees with its PPN column
            # (Batch 496: PPN H7658162-H3DR, DYPN H7658162-H3-4A).
            if "PPN" in cols:
                alias = sdk.ppn_dypn(_cell(row, cols["PPN"]), dypn)
                if alias:
                    aliases.append((_normalize_part(alias), key))
        # Aliases never overwrite a real PO spelling and never go INTO the
        # map (the "expected" list walks it); _po_spelling() translates a
        # drawing's name back to the PO's own key at lookup time.
        for alias, key in aliases:
            if alias not in dypn_map:
                dypn_map.aliases.setdefault(alias, key)
        if dypn_map.aliases and log:
            log(f"  {len(dypn_map.aliases)} PO DYPN(s) disagree with their PPN "
                f"- also matching them by PPN + item number.")
        if respelled and log:
            raw, key = respelled[0]
            log(f"  {len(respelled)} PO DYPN(s) respelled to the standard form "
                f"before matching (e.g. {raw} -> {key}).")

        serial_desc: Dict[str, str] = {}
        mat_name = next((smap[n] for n in _MAT_SHEET_NAMES if n in smap), None)
        if mat_name:
            src = wb[mat_name]
            found = None
            for ser_h in _MAT_SERIAL_HEADERS:
                for desc_h in _MAT_DESC_HEADERS:
                    try:
                        shr, scols = _scan_headers(src, [ser_h, desc_h])
                    except ValueError:
                        continue
                    found = (shr, scols[ser_h], scols[desc_h])
                    break
                if found:
                    break
            if not found:
                if log:
                    log(f"  WARNING: '{mat_name}' has no recognizable serial/"
                        "description columns - material names will be blank.")
            else:
                shr, ser_col, desc_col = found
                for row in src.iter_rows(min_row=shr + 1, values_only=True):
                    s, d = _cell(row, ser_col), _cell(row, desc_col)
                    if s and d:
                        serial_desc.setdefault(s, d)
        return dypn_map, serial_desc
    finally:
        wb.close()


def _has_po_sheet(p: Path, log=None) -> bool:
    """Does this workbook carry PO rows? A locked or unreadable file answers
    False, so the caller moves on to the next candidate - and says so, since
    skipping the organizer means falling back to the older QF-QU-09."""
    try:
        wb = sdk.load_workbook_resilient(p, read_only=True)
        names = {s.strip().casefold() for s in wb.sheetnames}
        wb.close()
        return any(n in names for n in _PO_SHEET_NAMES)
    except Exception as e:
        if log:
            log(f"  WARNING: could not open {p.name} ({e}) - trying the next "
                "PO workbook.")
        return False


_BATCH_TOKEN_RE = re.compile(r"\bH(\d{2,4})\b", re.I)


def _belongs_to_batch(p: Path, batch_no: str) -> bool:
    """Is this PO workbook THIS batch's?

    The batch-wide search would otherwise reach REPEAT BATCHES, which holds
    earlier batches' own PO workbooks - Batch 489 carries fourteen (H481,
    H420, H417 ...). A batch whose own workbooks would not read then quietly
    reconciled against another batch's tube list. Anything under REPEAT
    BATCHES is out, and so is a name carrying another batch's `H{n}`.
    """
    if any(part.strip().casefold() == "repeat batches" for part in p.parts):
        return False
    tokens = {t.lstrip("0") for t in _BATCH_TOKEN_RE.findall(p.name)}
    return not tokens or batch_no.lstrip("0") in tokens


def _po_candidates(batch_path: Path, batch_no: str, cancel_event=None,
                   log=None):
    """This batch's PO workbooks, best first, found lazily.

    The Pallet & Rod Organizer leads: it is the living document the batch is
    run from, so it carries the alterations and added pieces the QF-QU-09 REV
    C - a quote-time snapshot - never gets (Batch 489: 59 tubes on the
    organizer, 57 on the QF-QU-09). The QF-QU-09 stays as the fallback, which
    also covers the organizer being unreadable. The batch-wide search only
    runs when the Documentation folder has nothing usable.
    """
    doc = batch_path / f"Batch {batch_no} - Documentation"

    def _searches():
        if sdk.exists(doc):
            yield doc.glob(f"PO H{batch_no}*Pallet*Rod*Organizer*.xlsx")
            yield doc.glob("*Pallet*Rod*Organizer*.xlsx")
            yield doc.glob(f"*H{batch_no}*QF*QU*.xlsx")
            yield doc.glob("*QF*QU*.xlsx")
            yield doc.glob(f"PO H{batch_no}*.xlsx")
            yield doc.glob("*.xlsx")
        yield batch_path.rglob("*Pallet*Rod*Organizer*.xlsx")
        yield batch_path.rglob("*QF*QU*.xlsx")

    def _listed(it):
        out = []
        for p in it:                    # the batch-wide walk can run a while
            if cancel_event is not None:
                sdk.raise_if_cancelled(cancel_event)
            out.append(p)
        return sorted(out)

    seen: set = set()
    for it in _searches():
        for p in _listed(it):
            if p in seen or p.name.lower().startswith("~$"):
                continue
            seen.add(p)
            if _belongs_to_batch(p, batch_no) and _has_po_sheet(p, log):
                yield p


def _is_organizer(p: Path) -> bool:
    low = p.name.casefold()
    return "pallet" in low and "organizer" in low


def _read_batch_po(batch_path: Path, batch_no: str, log, cancel_event=None):
    """(path, dypn_map, serial_desc) off the first of this batch's PO
    workbooks that reads - the organizer, else the QF-QU-09. A workbook that
    will not read is logged and the next one is tried."""
    tried = 0
    for cand in _po_candidates(batch_path, batch_no, cancel_event, log):
        tried += 1
        log(f"Reading PO: {cand.name}...")
        try:
            dypn_map, serial_desc = _read_po(cand, log)
        except Exception as e:
            log(f"  WARNING: could not read {cand.name} - {e}")
            continue
        # An organizer whose PO Info Drop has its headers but nothing pasted
        # yet reads fine and gives NO rows: used, it sends every .lst to Needs
        # Review and reports nothing missing. Same rule as FormingFinder's
        # _PoSources: a workbook with no rows is skipped (code review, 0.8.14).
        if not dypn_map:
            log(f"  {cand.name} has no PO rows yet - trying the next one")
            continue
        if not _is_organizer(cand):
            log("  NOTE: this is not the Pallet & Rod Organizer, so parts "
                "added after the quote may be missing from it.")
        return cand, dypn_map, serial_desc
    if not tried:
        raise sdk.UserFacingError(
            f"Batch {batch_no} has no PO workbook in its Documentation folder.",
            f"Put the 'PO H{batch_no} Pallet & Rod Organizer' (or the "
            f"'PO H{batch_no} QF-QU-09 REV C') in 'Batch {batch_no} - "
            "Documentation', then run this again.")
    raise sdk.UserFacingError(
        f"Found {tried} PO workbook(s) for batch {batch_no}, but none of them "
        "would read or had any PO rows.",
        "The console says why for each one. Check its PO Info Drop (or PO) "
        "sheet still has its ORDER / DYPN / SOURCE MATERIAL headers, and that "
        "the PO rows have been pasted in.")


# ── resolution ──────────────────────────────────────────────────────────────

class Pulled:
    """One gathered .lst file resolved to a material (or flagged for review)."""
    __slots__ = ("src", "order", "part", "serial", "desc", "tube", "how", "reason")

    def __init__(self, src, order, part, serial=None, desc=None, tube=None,
                 how=None, reason=None):
        self.src = src            # source Path
        self.order = order        # order folder name
        self.part = part          # normalized DYPN
        self.serial = serial      # source-material serial
        self.desc = desc          # material description
        self.tube = tube          # 'standard' | 'oversized' | None
        self.how = how            # 'exact' | 'suffix' | None(review)
        self.reason = reason      # why it needs review, when how is None

    @property
    def resolved(self) -> bool:
        return self.how is not None

    @property
    def folder(self) -> str:
        if not self.resolved:
            return NEEDS_REVIEW_FOLDER
        return _sanitize(f"{self.desc} ({self.serial})") if (self.desc and self.serial) \
            else NEEDS_REVIEW_FOLDER


def _sanitize(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "-", name).strip()


def _order_num(name: str) -> str:
    """Order number = the folder name before the first dash
    ('FK357980-H5222070-H3' -> 'FK357980'). Bare PO order values pass through."""
    return (name or "").split("-", 1)[0]


def _material_label(serial: Optional[str], serial_desc: Dict[str, str]) -> str:
    """'{description} ({serial})' when the SOURCE MATERIAL sheet knows the
    serial, else the bare serial - what a missing tube reads as on the floor."""
    if not serial:
        return ""
    desc = serial_desc.get(serial)
    return f"{desc} ({serial})" if desc else serial


def _resolve(files: List[Tuple[str, Path]], master_map, serial_desc,
             log) -> Tuple[List[Pulled], Dict[str, Tuple], Dict[str, str]]:
    """Resolve every gathered file to a material. Returns (pulled, expected_tubes,
    serial_desc) where expected_tubes maps PO DYPN -> (order, serial, class) for
    every tube in the batch PO (the target list).

    There is no order-folder step any more (v3.4.0). It read the `.xlsx` in a
    file's order folder when the batch PO had no row for it, but that workbook
    is a copy of the WHOLE batch PO from the day the folder was made, so it
    goes stale and can still list rows deleted on purpose (922 FormingFinder
    v1.6.0, Batch 499). With the Pallet & Rod Organizer read first it caught
    nothing on batches 520-530; its one catch under the old QF-QU-09-first
    read (Batch 522) is on the organizer. A file the batch PO does not know is
    left for review, which is the honest answer.
    """

    def _lookup(part, mapping):
        hit = mapping.get(part)
        if not hit:
            return None
        order, serial = hit
        serial = str(serial).strip() if serial else None
        return order, serial

    results: List[Pulled] = []
    deferred: List[Pulled] = []
    for order_name, src in files:
        part = _po_spelling(_normalize_part(src.stem), master_map)
        hit = _lookup(part, master_map)
        if hit:
            order, serial = hit
            serial = serial or None
            desc = serial_desc.get(serial) if serial else None
            results.append(Pulled(src, order_name, part, serial, desc,
                                  sdk.tube_class(serial), "exact"))
        else:
            deferred.append(Pulled(src, order_name, part))

    # Expected tubes = every tube DYPN in the batch PO (the target).
    expected: Dict[str, Tuple] = {}
    for dypn, (order, serial) in master_map.items():
        serial = str(serial).strip() if serial else None
        cls = sdk.tube_class(serial)
        if cls:
            expected[dypn] = (order, serial, cls)

    covered = {p.part for p in results}
    missing = {d: v for d, v in expected.items()
               if v[2] == "standard" and d not in covered}

    # Conservative revision-letter match: a still-unresolved file maps to a
    # MISSING standard tube when the PPN + piece number agree and the trailing
    # letter is the only difference, IN EITHER DIRECTION (PO '-4' vs file '-4A'
    # and the reverse - EB renames the piece between the PO and the SigmaNest
    # export). Still single-candidate-only; the order number breaks a tie when
    # the PO left more than one variant of that piece open.
    for pf in deferred:
        onum = _order_num(pf.order)
        d = sdk.match_dypn_variant(
            pf.part, list(missing),
            prefer=lambda cand: _order_num(missing[cand][0] or "") == onum)
        if d:
            order, serial, _cls = missing.pop(d)
            pf.part, pf.order = d, order or pf.order
            pf.serial, pf.desc = serial, serial_desc.get(serial)
            pf.tube, pf.how = sdk.tube_class(serial), "suffix"
            pf.reason = None
        else:
            ppn, num, _letter = _split_dypn(pf.part)
            variants = sorted(d for d in missing
                              if _split_dypn(d)[:2] == (ppn, num))
            same_ppn = sorted(d for d in expected if _split_dypn(d)[0] == ppn)
            if len(variants) > 1:
                pf.reason = ("ambiguous - could be any of "
                             f"{', '.join(variants)}")
            elif not same_ppn:
                pf.reason = "not on this batch's PO (foreign / repeat, or a missing line?)"
            else:
                pf.reason = ("no matching tube for this piece number (PO has "
                             f"{', '.join(same_ppn)})")
        results.append(pf)   # keep review items in the result set

    return results, expected, serial_desc


# ── report ──────────────────────────────────────────────────────────────────

# The color-coded report layout lives in the SDK (sdk.ReportPdf) since
# 2026-09-21 - 911 LST Organizer and 902 Batch Validator draw the same report.
_RC = sdk.REPORT_COLORS
_C_BAND, _C_WHITE, _C_GREY, _C_INK = _RC["band"], _RC["white"], _RC["grey"], _RC["ink"]
_C_MISS_BG, _C_MISS_TX = _RC["miss_bg"], _RC["miss_tx"]
_C_REV_BG, _C_REV_TX = _RC["rev_bg"], _RC["rev_tx"]
_C_OK_BG, _C_OK_TX = _RC["ok_bg"], _RC["ok_tx"]
_C_TGT_BG, _C_GRP_BG, _C_ZEBRA = _RC["target_bg"], _RC["group_bg"], _RC["zebra"]
_Pdf = sdk.ReportPdf


def _write_report(path: Path, batch_no: str, master_po: Optional[Path],
                  orders: List[str], pulled: List[Pulled], expected: Dict[str, Tuple],
                  files_found: int, serial_desc: Dict[str, str]) -> None:
    std_total = sum(1 for v in expected.values() if v[2] == "standard")
    over_total = sum(1 for v in expected.values() if v[2] == "oversized")
    resolved = [p for p in pulled if p.resolved]
    review = [p for p in pulled if not p.resolved]
    std_covered = len({p.part for p in resolved
                       if p.tube == "standard" and p.part in expected})
    covered = {p.part for p in resolved}
    missing = sorted((d, v) for d, v in expected.items()
                     if v[2] == "standard" and d not in covered)

    d = _Pdf()
    d.text(f"922 LST Organizer  -  Batch {batch_no}", size=17, bold=True, color=_C_BAND)
    d.text(f"Generated {time.strftime('%Y-%m-%d %H:%M')}   |   "
           f"PO: {master_po.name if master_po else '(not found)'}   |   "
           f"{len(orders)} order folders", size=8.5, color=_C_GREY)
    d.gap(8)

    # reconciliation
    d.text("TUBE RECONCILIATION", size=11, bold=True, color=_C_BAND)
    recon = [
        ("Total tubes in PO", std_total + over_total, None),
        ("Oversized (no .lst expected)", over_total, None),
        ("TARGET  -  standard tubes to pull", std_total, _C_TGT_BG),
        (".lst files found & filed", len(resolved), None),
        (f"Standard tubes accounted for", f"{std_covered} / {std_total}",
         _C_OK_BG if std_covered >= std_total else None),
        ("MISSING standard tubes", len(missing), _C_MISS_BG if missing else _C_OK_BG),
        ("Needs review", len(review), _C_REV_BG if review else _C_OK_BG),
    ]
    for i, (label, val, fill) in enumerate(recon):
        bold = label.startswith("TARGET") or label.startswith("MISSING")
        bg = fill if fill is not None else (_C_ZEBRA if i % 2 else _C_WHITE)
        d.row([label, str(val)], [300, 90], size=9.5, h=18, bold=bold, fill=bg)
    d.gap(4)
    flags = []
    if missing:
        flags.append(f"{len(missing)} missing")
    if review:
        flags.append(f"{len(review)} need review")
    if not flags:
        d.text("All target tubes accounted for.", size=10, bold=True, color=_C_OK_TX)
    else:
        d.text("  -  ".join(flags) + ".", size=10, bold=True, color=_C_MISS_TX)
    d.gap(10)

    # missing - the SOURCE MATERIAL description is what the floor pulls
    # against, so it replaced the old where-to-look path hint (2026-08-05).
    if missing:
        d.text("MISSING STANDARD TUBES", size=11, bold=True, color=_C_MISS_TX)
        d.row(["Order", "Part", "Serial", "Source Material"],
              [90, 130, 70, 240], size=8.5, h=16, bold=True, fill=_C_BAND, tcolor=_C_WHITE)
        for dd, (order, serial, _c) in missing:
            desc = (serial_desc.get(serial) or "") if serial else ""
            d.row([_order_num(order), dd, serial, desc], [90, 130, 70, 240],
                  h=14, fill=_C_MISS_BG, tcolor=_C_MISS_TX)
        d.gap(10)

    # needs review
    if review:
        d.text("NEEDS REVIEW  (moved to 'Needs Review' folder)", size=11, bold=True, color=_C_REV_TX)
        d.row(["File", "Order", "Part", "Reason"],
              [124, 80, 96, 228], size=8.5, h=16, bold=True, fill=_C_BAND, tcolor=_C_WHITE)
        for p in review:
            d.row([p.src.name, _order_num(p.order), p.part, p.reason], [124, 80, 96, 228],
                  size=8, h=14, fill=_C_REV_BG, tcolor=_C_REV_TX)
        d.gap(10)

    # pull list by material
    d.text("PULL LIST BY MATERIAL", size=11, bold=True, color=_C_BAND)
    d.text("via:  exact = the PO DYPN matched the filename   |   suffix = same piece, "
           "different revision letter", size=7.5, color=_C_GREY)
    groups: Dict[Tuple[str, str], List[Pulled]] = defaultdict(list)
    for p in resolved:
        groups[(p.desc or "(unknown)", p.serial or "")].append(p)
    if not groups:
        d.text("No files were filed.", size=9, color=_C_GREY)
    for (desc, serial) in sorted(groups, key=lambda k: str(k[0]).lower()):
        items = sorted(groups[(desc, serial)], key=lambda p: p.part)
        d.row([f"{desc}  ({serial})", f"{len(items)} pc"], [430, 90],
              size=9.5, h=17, bold=True, fill=_C_GRP_BG)
        d.row(["Order", "Part", "File", "via"], [90, 150, 230, 50],
              size=8, h=13, bold=True, tcolor=_C_GREY)
        for i, p in enumerate(items):
            d.row([_order_num(p.order), p.part, p.src.name, p.how], [90, 150, 230, 50],
                  h=13, fill=_C_ZEBRA if i % 2 else _C_WHITE)
        d.gap(6)

    d.save(path)


# ── file operations ─────────────────────────────────────────────────────────

def _retry(fn, *a, tries=5, delay=0.2, **kw):
    import errno
    for i in range(tries):
        try:
            return fn(*a, **kw)
        except OSError as e:
            if e.errno in (errno.EACCES, errno.EPERM, errno.EBUSY):
                time.sleep(delay * (i + 1))
                continue
            raise


def _unique(dest: Path) -> Path:
    if not sdk.exists(dest):
        return dest
    k = 2
    while True:
        cand = dest.with_name(f"{dest.stem}({k}){dest.suffix}")
        if not sdk.exists(cand):
            return cand
        k += 1


# ── entry point ─────────────────────────────────────────────────────────────

def run(params: dict, progress_callback, cancel_event) -> None:
    settings = params.get("settings", {})
    log = params.get("log", print)

    log(f"Starting 922 LST Organizer (v{VERSION})...")
    progress_callback(0)

    dry_run = bool(settings.get("dry_run", False))
    do_organize = bool(settings.get("organize_by_material", True))

    # Batch input = pick the 'Batch NNN' folder itself, via the shared SDK
    # helper this plugin's v3.2 flow was promoted into (Sentry Drone capable,
    # family-cache aware: a cache hit from an earlier 922 plugin skips the
    # pick; a fresh pick seeds that cache so later 922 stages never re-prompt
    # — Hard Rule 10 preserved without a typed prompt).
    picked = sdk.request_922_batch_folder(params, settings.get("base_path") or "")
    if picked is None or cancel_event.is_set():
        return  # user cancelled — the helper already flagged the run
    batch_no, batch_path = picked
    if dry_run:
        log("DRY RUN - no files will be copied or moved.")

    lst_dir = batch_path / f"Batch {batch_no} - Documentation" / "LST"
    sdk.ensure_dir(lst_dir)

    # Run ahead of the serial per-folder scan below: background workers walk
    # the batch tree and hydrate every .lst (plus the Documentation workbooks,
    # for the PO reconcile later) so cloud-only folders stop stalling the scan
    # loop one folder at a time.
    def _read_set():
        yield from (batch_path / f"Batch {batch_no} - Documentation").glob("*.xlsx")
        yield from batch_path.rglob("*.lst")
    sdk.prefetch_paths(_read_set(), cancel_event=cancel_event)

    # ── Phase 1: gather ──
    log("Scanning order folders for .lst files...")
    order_dirs = _order_dirs(batch_path, batch_no)
    gathered: List[Tuple[str, Path]] = []   # (order_name, dest_path) for the report
    seen: set = set()
    for idx, od in enumerate(order_dirs, 1):
        if cancel_event.is_set():
            log("Cancelled."); return
        log(f"  [{idx}/{len(order_dirs)}] {od.name}")
        for f in _find_lsts_for_order(od, cancel_event):
            key = f.name.lower()
            if key in seen:
                continue
            seen.add(key)
            if dry_run:
                gathered.append((od.name, f))
            else:
                sdk.ensure_local(f)
                dest = _unique(lst_dir / f.name)
                _retry(shutil.copy2, sdk.long_path(f), sdk.long_path(dest))
                gathered.append((od.name, dest))
    log(f"Gathered {len(gathered)} .lst file(s) from {len(order_dirs)} order folder(s).")
    progress_callback(35)

    if cancel_event.is_set():
        log("Cancelled."); return

    # ── Phase 2: PO ──
    master_po, master_map, serial_desc = _read_batch_po(
        batch_path, batch_no, log, cancel_event)
    log(f"  {len(master_map)} DYPN rows, {len(serial_desc)} material descriptions.")
    progress_callback(55)

    # ── Phase 3: resolve ──
    log("Matching files to materials...")
    pulled, expected, serial_desc = _resolve(
        gathered, master_map, serial_desc, log)
    resolved = [p for p in pulled if p.resolved]
    review = [p for p in pulled if not p.resolved]
    progress_callback(75)

    # ── Phase 4: organize ──
    if do_organize and not dry_run:
        log("Filing files into material folders...")
        for p in pulled:
            sdk.raise_if_cancelled(cancel_event)
            target_dir = lst_dir / p.folder
            sdk.ensure_dir(target_dir)
            try:
                _retry(shutil.move, sdk.long_path(p.src),
                       sdk.long_path(_unique(target_dir / p.src.name)))
            except Exception as e:
                log(f"  WARNING: could not file {p.src.name}: {e}")
    progress_callback(88)

    # ── Phase 5: report ──
    report = lst_dir / f"LST Report - Batch {batch_no}.pdf"
    report_ok = False
    try:
        _write_report(report, batch_no, master_po,
                      [d.name for d in order_dirs], pulled, expected, len(gathered),
                      serial_desc)
        report_ok = True
    except Exception as e:
        log(f"WARNING: could not write report: {e}")
    progress_callback(95)

    # ── console summary ──
    std_total = sum(1 for v in expected.values() if v[2] == "standard")
    over_total = sum(1 for v in expected.values() if v[2] == "oversized")
    covered = {p.part for p in resolved}
    missing = [d for d, v in expected.items()
               if v[2] == "standard" and d not in covered]
    by_letter = [p for p in resolved if p.how == "suffix"]
    log("=" * 60)
    log(f"922 LST Organizer - Batch {batch_no}")
    log(f"  Total tubes in PO:            {std_total + over_total}")
    log(f"  Oversized (no .lst):          {over_total}")
    log(f"  Target (standard tubes):      {std_total}")
    log(f"  Files found & filed:          {len(resolved)}")
    log(f"  Missing standard tubes:       {len(missing)}")
    log(f"  Needs review:                 {len(review)}")
    log("=" * 60)
    if by_letter:
        # Surfaced, not silent: the PO and the file spell the same piece
        # differently, so show the user exactly what was paired.
        log(f"Matched by revision letter ({len(by_letter)}) - same piece, "
            "PO and file spell the suffix differently:")
        for p in by_letter:
            log(f"  - PO {p.part}  <-  {p.src.name}")

    if missing or review:
        lines = []
        if missing:
            lines.append(f"{len(missing)} standard tube(s) missing:")
            lines += [f"  - {d}  -  {_material_label(expected[d][1], serial_desc)}"
                      for d in sorted(missing)[:12]]
            if len(missing) > 12:
                lines.append(f"  ...and {len(missing) - 12} more")
        if review:
            lines.append(f"\n{len(review)} file(s) need review (moved to '{NEEDS_REVIEW_FOLDER}'):")
            lines += [f"  - {p.src.name}: {p.reason}" for p in review[:12]]
        sdk.show_warning(params, f"922 LST - Batch {batch_no}", "\n".join(lines))

    # The run ends on a clickable line that opens the report (v3.3.2).
    if report_ok:
        if hasattr(sdk, "link_output"):
            sdk.link_output(params, f"Open the LST report for Batch {batch_no}",
                            report, prefix="[REPORT]")
        else:
            log(f"Report: {report}")
    progress_callback(100)


if __name__ == "__main__":
    import threading
    run(
        params={"log": print,
                "settings": {"base_path": "", "dry_run": True, "organize_by_material": True}},
        progress_callback=lambda p: print(f"[{p}%]"),
        cancel_event=threading.Event(),
    )
