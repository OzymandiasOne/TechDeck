"""
902 Estimator - v1.0.0
======================
Builds the first draft of a 902 batch's price quote, in Chris's own pricing
workbook, from the files EB sends - before anybody has cleaned a part file.

What a person did by hand, and what this app does instead
---------------------------------------------------------
Pricing a 902 batch today (Chris's sheet, `902 QTDR ASA PRICING_REV-x`):

  1. paste EB's part list (`B#### 902 OFFLOAD TO ASA`, tab BATCH) into the
     PO sheet                                            -> done here
  2. group the lines by hull with his HULL_SORT macro    -> done here (the
     macro is one Excel Subtotal call; this app makes the same call)
  3. mark the donuts                                     -> done here, from the
     part's real shape (the Notes-tab rule, confirmed by Chris 2026-12-18)
  4. read each print for press brake, bends, bevels, material removal, CAD
     work and extra operations                           -> STILL BY HAND, in
     the workbook, exactly where it is typed today; the formulas update as
     they are typed

The cut price stays BY WEIGHT, the same formula as Chris's sheet (Scott's call,
2026-12-18): the workbook's own formulas compute it. This app also computes
the same numbers itself and checks the workbook agrees - a template change
that moved a price would show up as a mismatch instead of a silent wrong quote.

Nothing EB sent is changed. The only file written is the new estimate
workbook, saved next to EB's part list (never over an existing file).

The raw part files
------------------
EB's raw DXFs (`IGES FILES`) are read as they arrive - nobody has cleaned them
yet - with Customer DXF Analysis's reader (sibling import), so mirrored arcs
and curved (SPLINE) edges measure right. The part is on layer 111; layer 215
is EB's 'unused' layer, where stray lines live. Proven 2026-12-18: 376 of 390
raw files across six batches measured the same area as the team's cleaned
copy; the rest have the part on another layer or needed a real CAD fix, and
are flagged here, never guessed.

Donuts (the rule, word for word from the pricing workbook's Notes tab)
----------------------------------------------------------------------
"Donut parts need to be less than or equal to a 6 inch diameter with or
without a single hole. Also need to have a quantity of 6 or greater." A donut
piece is $22 instead of its weight price. Chris, 2026-12-18: the rule is the
rule - parts priced as donuts outside it were one-offs or mistakes.
"""
# No `from __future__ import annotations`: the dataclasses below must also
# work when the module is loaded without a sys.modules entry (load_sibling).
import datetime as _dt
import math
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from techdeck.core import plugin_sdk as sdk
except ModuleNotFoundError:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from techdeck.core import plugin_sdk as sdk

VERSION = "1.0.0"
PLUGIN_ID = "902_estimator"

# ── prices that live INSIDE the workbook's formulas, not in a cell ──────────
# Mirrored so the app can check the workbook's own total. If Chris changes one
# of these in a new revision, the check fails loudly (see _check_total).
DONUT_PRICE = 22.0      # PO   DONUTS CALC ... PRICE = PRICING!AH + (AH * 22)
ADDER_THK = 0.375       # PRICING  =IF(thk=0.375,"y")
ADDER = 13.0            # PRICING  =IF(..="y",13)
BEND_PRICE = 25.0       # PO   (TOTAL BENDS & BEVELS * 25)
REMOVAL_PRICE = 25.0    # PO   (*A TOTAL MATERIAL REMOVAL * 25)
FORMED_PRICE = 35.0     # PO   (# FORMED * 35)

# ── the donut rule (Notes tab, 2024-09-24) ───────────────────────────────────
DONUT_MAX_DIA = 6.0
DONUT_MAX_HOLES = 1
DONUT_MIN_QTY = 6
_DIA_TOL = 0.001        # a 6.000" circle drawn as arcs samples a hair under

PART_LAYER = "111"      # EB draws the part on 111 ...
UNUSED_LAYER = "215"    # ... and parks stray lines on 215 ('unused')

# Where Chris keeps the current revision of the pricing workbook.
TEMPLATE_DIR = ("Notes", "D902 PRICING_S BENOIT", "CP CURRENT REV")
PACKAGES_DIR = "902 QTDR Production Packages"

CHECK_SHEET = "TECHDECK CHECK"
FLAG_FILL = 0x99FFFF    # Excel BGR: light yellow

XL_SUM = -4157
XL_CALC_MANUAL = -4135
XL_CALC_AUTOMATIC = -4105

# Template PO-sheet headers, whitespace-normalized + upper case.
H_HULL = "HULL"
H_ORDER = "ORDER#"
H_DYPN = "DYPN"
H_MATERIAL = "SOURCE MATERIAL"
H_QTY = "QTY ORDERED"
H_SF = "TOTAL SF PER DYPN"
H_GEOMETRY = "GEOMETRY"
H_OPS = "ASA OPERATIONS"
H_DONUTS = "DONUTS"
H_TOTAL = "TOTAL PRICE"
H_NOTES = "NOTES"
# The columns the HULL_SORT macro subtotals (its TotalList), by name.
SUBTOTAL_HEADERS = ("QTY ORDERED", "TOTAL SF PER DYPN", "# FORMED",
                    "TOTAL BENDS & BEVELS", "*A TOTAL MATERIAL REMOVAL",
                    "DONUTS CALC", "TOTAL PRICE")

# EB part-list headers (tab BATCH). The SF column has two spellings in the
# wild: 'Material amount (SF) TOTAL' and 'Material Amount (Total)'.
E_ORDER = "ORDER"
E_DYPN = "DYPN"
E_MATERIAL = "MATERIAL"
E_QTY = "DYPN QTY"
E_SF_PREFIX = "MATERIAL AMOUNT"
E_GEOMETRY = "GEOMETRY"
E_PLNR = "PLNR CODE"
E_PPN = "PPN QUANTITY"


def _norm(v) -> str:
    """A header cell as a lookup key: whitespace runs -> one space, upper."""
    return " ".join(str(v).split()).upper() if v is not None else ""


# ═════════════════════════════════════════════════════════════════════════════
# Price rules (read from the template; the math mirrors its formulas)
# ═════════════════════════════════════════════════════════════════════════════

def _xl_key(v):
    """VLOOKUP exact-match key: numbers match numbers, text matches text
    (case-insensitive), and a number never matches the same digits as text."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        return ("b", v)
    if isinstance(v, (int, float)):
        return ("n", float(v))
    return ("s", str(v).upper())


@dataclass
class PriceRules:
    """The cut-price rules of one pricing workbook.

    tiers: (upper lb, price) in formula order. The workbook's formula is
        =IF(W<=Q4,P5, IF(W<=S4,R5, IF(W<=U4,T5, IF(W<=W4,V5, FALSE))))
    so a blank limit counts as 0 and a weight past the last tier is FALSE,
    which Excel adds as $0 (no price at all - flagged, never hidden).
    materials: VLOOKUP key -> (thickness, density, grade)."""
    tiers: List[Tuple[float, float]]
    materials: Dict[Any, Tuple[float, float, str]]

    def material(self, code):
        return self.materials.get(_xl_key(code))

    def tier_price(self, lb: float) -> Optional[float]:
        for upper, price in self.tiers:
            if lb <= upper:
                return price
        return None                     # FALSE in the sheet = $0

    @property
    def top_lb(self) -> float:
        return max((u for u, _ in self.tiers), default=0.0)


def _num(v) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def piece_weight(rules: PriceRules, material, sf, qty) -> Optional[float]:
    """lb per piece the way the sheet figures it: EB's total sq ft for the line
    x thickness x density x 144 / qty. None when the sheet would error."""
    m = rules.material(material)
    q = _num(qty)
    if m is None or not q:
        return None
    thk, density, _grade = m
    return (_num(sf) or 0.0) * thk * density * 144.0 / q


def cut_price(rules: PriceRules, material, sf, qty, donut_qty: float = 0.0
              ) -> Optional[float]:
    """The line's PRICE (Cutting, deburring, etching): (qty - donuts) x the
    weight-tier price (+$13 at exactly 3/8") + donuts x $22. None = the sheet
    shows an error for this line (material not in its table, or no qty)."""
    lb = piece_weight(rules, material, sf, qty)
    if lb is None:
        return None
    thk = rules.material(material)[0]
    each = (rules.tier_price(lb) or 0.0) + (ADDER if thk == ADDER_THK else 0.0)
    q = _num(qty) or 0.0
    return (q - donut_qty) * each + donut_qty * DONUT_PRICE


def line_total(rules: PriceRules, material, sf, qty, donut_qty: float = 0.0,
               ops: str = "", bends=0, removal=0, additional=0
               ) -> Optional[float]:
    """TOTAL PRICE for a PO line, every input included (the bench uses it to
    prove the math matches the workbook)."""
    cut = cut_price(rules, material, sf, qty, donut_qty)
    if cut is None:
        return None
    q = _num(qty) or 0.0
    formed = q if "PRESS-BRAKE" in str(ops or "").upper() else 0.0
    return (cut + BEND_PRICE * (_num(bends) or 0.0) * q
            + REMOVAL_PRICE * (_num(removal) or 0.0) * q
            + FORMED_PRICE * formed + (_num(additional) or 0.0))


# ═════════════════════════════════════════════════════════════════════════════
# The template workbook
# ═════════════════════════════════════════════════════════════════════════════

@dataclass
class Template:
    path: Path
    po_sheet: str
    header_row: int
    cols: Dict[str, int]            # normalized header -> 1-based column
    capacity: int                   # PO rows that already carry the formulas
    po_formula_cols: List[int]
    pricing_sheet: Optional[str]
    pricing_last_row: int
    pricing_formula_cols: List[int]
    rules: PriceRules

    @property
    def paste_first(self) -> int:
        return self.cols[H_ORDER]

    @property
    def paste_last(self) -> int:
        return self.cols[H_GEOMETRY]

    @property
    def paste_width(self) -> int:
        return self.paste_last - self.paste_first + 1

    @property
    def revision(self) -> str:
        m = re.search(r"REV[-_ ]*([A-Z])\b", self.path.name.upper())
        return m.group(1) if m else "?"


def _walk_files(folder: Path, suffixes: Tuple[str, ...], cancel_event=None):
    """Every file under `folder` with one of `suffixes`, long-path safe."""
    root = sdk.long_path(folder)
    for i, (dirpath, _dirs, files) in enumerate(os.walk(root)):
        if cancel_event is not None and i % 16 == 0:
            sdk.raise_if_cancelled(cancel_event)
        for name in files:
            if name.lower().endswith(suffixes) and not name.startswith("~$"):
                yield Path(_display(Path(dirpath) / name))


def _display(p: Path) -> str:
    s = str(p)
    return s[4:] if s.startswith("\\\\?\\") else s


def find_template(setting: str, log) -> Path:
    """The pricing workbook to fill: the Settings file when one is set, else
    the highest revision (then newest) .xlsm in Chris's CP CURRENT REV folder,
    ARCHIVE subfolders left out."""
    if setting and setting.strip():
        p = Path(setting.strip().strip('"'))
        if not sdk.is_file(p):
            raise sdk.UserFacingError(
                f"The pricing template in Settings was not found: {p}",
                "Fix or clear it in Settings > Apps > 902 Estimator.")
        return p
    base = sdk.resolve_under_pilot_program(*TEMPLATE_DIR)
    if base is None:
        raise sdk.UserFacingError(
            "Chris's pricing template folder (Notes \\ D902 PRICING_S BENOIT \\ "
            "CP CURRENT REV) was not found under your Pilot Program folder.",
            "Set the template file in Settings > Apps > 902 Estimator.")
    cands = []
    for p in _walk_files(base, (".xlsm",)):
        rel = str(p)[len(str(base)):].upper()
        if "ARCHIVE" in rel:
            continue
        m = re.search(r"REV[-_ ]*([A-Z])\b", p.name.upper())
        cands.append(((m.group(1) if m else ""),
                      os.stat(sdk.long_path(p)).st_mtime, p))
    if not cands:
        raise sdk.UserFacingError(
            f"No pricing workbook (.xlsm) was found in {base}.",
            "Set the template file in Settings > Apps > 902 Estimator.")
    cands.sort(key=lambda c: (c[0], c[1]), reverse=True)
    return cands[0][2]


def _header_row(rows, required) -> Tuple[Optional[int], Dict[str, int]]:
    """(1-based header row, {normalized header: 1-based col}) - the first of
    the scanned rows holding every `required` name. Never a fixed row."""
    for r, row in enumerate(rows, 1):
        cols = {}
        for c, v in enumerate(row or (), 1):
            k = _norm(v)
            if k and k not in cols:
                cols[k] = c
        if all(name in cols for name in required):
            return r, cols
    return None, {}


def _is_formula(v) -> bool:
    return isinstance(v, str) and v.startswith("=")


def read_template(path: Path, log) -> Template:
    """Layout + price rules of the pricing workbook, read from a local copy.
    Raises UserFacingError when it is not a blank pricing template."""
    wb = sdk.load_workbook_resilient(path, log=log, read_only=True,
                                     data_only=False, keep_vba=False)
    try:
        visible = sdk.visible_sheetnames(wb)
        po_names = [n for n in visible
                    if re.match(r"^PO[-_ ]*\d*$", n.strip(), re.IGNORECASE)]
        if not po_names:
            raise sdk.UserFacingError(
                f"{path.name} has no PO sheet - it is not Chris's pricing "
                "workbook.", "Pick the blank pricing template in Settings.")
        ws = wb[po_names[0]]
        head = list(ws.iter_rows(min_row=1, max_row=12, values_only=True))
        hr, cols = _header_row(head, (H_ORDER, H_DYPN, H_GEOMETRY, H_TOTAL))
        if hr is None:
            raise sdk.UserFacingError(
                f"The PO sheet of {path.name} has no ORDER# / DYPN / GEOMETRY / "
                "TOTAL PRICE header row.", "Pick the blank pricing template.")
        need = [H_HULL, H_MATERIAL, H_QTY, H_SF, H_DONUTS] + list(SUBTOTAL_HEADERS)
        missing = [n for n in need if n not in cols]
        if missing:
            raise sdk.UserFacingError(
                f"The PO sheet of {path.name} is missing: {', '.join(missing)}.",
                "Pick a pricing template of the current layout (Rev D or later).")

        cap, po_formula_cols, first_dypn = 0, [], None
        last_seen = None
        for i, row in enumerate(ws.iter_rows(min_row=hr + 1, max_row=hr + 2000,
                                             values_only=True)):
            if i == 0:
                first_dypn = row[cols[H_DYPN] - 1] if len(row) >= cols[H_DYPN] else None
            v = row[cols[H_TOTAL] - 1] if len(row) >= cols[H_TOTAL] else None
            if not _is_formula(v):
                break
            cap += 1
            last_seen = row
        if first_dypn not in (None, ""):
            raise sdk.UserFacingError(
                f"{path.name} already has parts on its PO sheet - it is a filled "
                "workbook, not the blank template.",
                "Point Settings at the blank pricing template.")
        if cap == 0:
            raise sdk.UserFacingError(
                f"The PO sheet of {path.name} has no price formulas under its "
                "header.", "Pick the blank pricing template.")
        po_formula_cols = [c for c, v in enumerate(last_seen, 1) if _is_formula(v)]

        pricing = next((n for n in wb.sheetnames if n.strip().upper() == "PRICING"), None)
        tiers: List[Tuple[float, float]] = []
        p_last, p_cols = 0, []
        if pricing is not None:
            pws = wb[pricing]
            grid = list(pws.iter_rows(min_row=1, max_row=12, values_only=True))
            base_at = None
            for r, row in enumerate(grid):
                for c, v in enumerate(row or ()):
                    if _norm(v) == "BASE":
                        base_at = (r, c)
                        break
                if base_at:
                    break
            if base_at is not None:
                r, c = base_at
                lim_row, price_row = grid[r + 1], grid[r + 2]
                for k in range(4):
                    cu, cp = c + 2 * k + 1, c + 2 * k
                    upper = lim_row[cu] if cu < len(lim_row) else None
                    price = price_row[cp] if cp < len(price_row) else None
                    tiers.append((_num(upper) or 0.0, _num(price) or 0.0))
            # PRICING row k prices PO row k-7: its formulas point at the PO
            # sheet. The last such row is where the template's capacity ends.
            ref = f"{po_names[0]}'!"
            last_row = None
            for r, row in enumerate(pws.iter_rows(min_row=1, max_row=3000,
                                                  values_only=True), 1):
                if any(_is_formula(v) and ref in v for v in row or ()):
                    last_row = (r, row)
            if last_row is not None:
                p_last = last_row[0]
                p_cols = [c for c, v in enumerate(last_row[1], 1) if _is_formula(v)]
        if not tiers:
            raise sdk.UserFacingError(
                f"The weight-price table (PRICING sheet, 'base' / 'scale a' / "
                f"'scale b') was not found in {path.name}.",
                "Pick Chris's pricing template.")

        materials: Dict[Any, Tuple[float, float, str]] = {}
        at = next((n for n in wb.sheetnames if n.strip().upper() == "ACTIVE TABLE"), None)
        if at is None:
            raise sdk.UserFacingError(
                f"{path.name} has no 'active table' sheet (the material list).",
                "Pick Chris's pricing template.")
        # The sheet's VLOOKUP range is 'active table'!$A$3:$E$100.
        for row in wb[at].iter_rows(min_row=3, max_row=100, max_col=5,
                                    values_only=True):
            key = _xl_key(row[0] if row else None)
            if key is None or key in materials:
                continue
            thk, density = _num(row[1]), _num(row[3])
            if thk is None or density is None:
                continue
            materials[key] = (thk, density, str(row[4] or row[2] or "").strip())
        return Template(path=path, po_sheet=po_names[0], header_row=hr, cols=cols,
                        capacity=cap, po_formula_cols=po_formula_cols,
                        pricing_sheet=pricing, pricing_last_row=p_last,
                        pricing_formula_cols=p_cols,
                        rules=PriceRules(tiers=tiers, materials=materials))
    finally:
        wb.close()


# ═════════════════════════════════════════════════════════════════════════════
# EB's part list
# ═════════════════════════════════════════════════════════════════════════════

@dataclass
class EbList:
    path: Path
    batch: str
    headers: List[str]              # normalized, Order .. GEOMETRY
    rows: List[List[Any]]           # raw values, same span

    def col(self, name: str) -> Optional[int]:
        """0-based index in `headers` (exact, then prefix)."""
        if name in self.headers:
            return self.headers.index(name)
        for i, h in enumerate(self.headers):
            if h.startswith(name):
                return i
        return None


def find_eb_list(folder: Path) -> Optional[Path]:
    """EB's own 'B#### 902 OFFLOAD TO ASA ....xlsx' in the folder."""
    hits = [p for p in sdk.files_in(folder)
            if re.match(r"^B\d{3,5}\b", p.name, re.IGNORECASE)
            and p.suffix.lower() in (".xlsx", ".xlsm") and not p.name.startswith("~$")]
    return sorted(hits)[0] if hits else None


def read_eb_list(path: Path, log, part_re) -> EbList:
    m = re.match(r"^B(\d{3,5})\b", path.name, re.IGNORECASE)
    batch = m.group(1) if m else ""
    wb = sdk.load_workbook_resilient(path, log=log, read_only=True, data_only=True)
    try:
        ws = sdk.sheet_by_headers(wb, ["DYPN"], name="BATCH")
        if ws is None:
            raise sdk.UserFacingError(
                f"{path.name} has no BATCH tab with a DYPN column.",
                "Check it is EB's part list for this batch.")
        rows = list(ws.iter_rows(min_row=1, max_row=5000, values_only=True))
        hr, cols = _header_row(rows[:30], (E_ORDER, E_DYPN, E_GEOMETRY))
        if hr is None:
            raise sdk.UserFacingError(
                f"{path.name}: no header row with Order / DYPN / GEOMETRY.",
                "Check it is EB's part list for this batch.")
        c0, c1 = cols[E_ORDER] - 1, cols[E_GEOMETRY] - 1
        headers = [_norm(v) for v in rows[hr - 1][c0:c1 + 1]]
        di = cols[E_DYPN] - 1
        out = []
        for row in rows[hr:]:
            row = list(row or ())
            dypn = str(row[di]).strip() if di < len(row) and row[di] is not None else ""
            if not dypn or not part_re.match(dypn):
                continue
            vals = row[c0:c1 + 1] + [None] * (c1 + 1 - len(row))
            out.append(vals[:c1 - c0 + 1])
        return EbList(path=path, batch=batch, headers=headers, rows=out)
    finally:
        wb.close()


def paste_plan(tpl: Template, eb: EbList) -> List[int]:
    """Which EB columns go into the template's paste block, in order.

    EB's list is pasted as one block from ORDER# to GEOMETRY. Rev E has one
    more slot than Rev D (PPN Quantity, added when EB's list grew it); with a
    Rev D template and a new list, that one column is left out. Any other
    difference stops the run - a shifted paste would price every line wrong."""
    idx = list(range(len(eb.headers)))
    if tpl.paste_width == len(idx) - 1 and E_PPN in eb.headers:
        idx.remove(eb.headers.index(E_PPN))
    if tpl.paste_width != len(idx):
        raise sdk.UserFacingError(
            f"EB's part list has {len(eb.headers)} columns from Order to "
            f"GEOMETRY, but the pricing template has {tpl.paste_width} slots - "
            "the paste would land in the wrong columns.",
            "Use the pricing template revision that matches EB's current list.")
    anchors = [(H_DYPN, E_DYPN), (H_MATERIAL, E_MATERIAL), (H_QTY, E_QTY),
               (H_SF, E_SF_PREFIX), (H_GEOMETRY, E_GEOMETRY)]
    for t_name, e_name in anchors:
        slot = tpl.cols[t_name] - tpl.paste_first
        e_col = eb.col(e_name)
        if e_col is None or slot >= len(idx) or idx[slot] != e_col:
            raise sdk.UserFacingError(
                f"EB's '{e_name.title()}' column would not land under the "
                f"template's '{t_name}' column.",
                "Check the pricing template matches EB's part list layout.")
    return idx


# ═════════════════════════════════════════════════════════════════════════════
# Part shapes (EB's raw DXF files)
# ═════════════════════════════════════════════════════════════════════════════

_cda_module = None
_prep_module = None


def _cda():
    """Customer DXF Analysis's run.py - the one DXF reader (mirrored arcs,
    SPLINE edges, loop chaining, hole/cutout classification)."""
    global _cda_module
    if _cda_module is None:
        _cda_module = sdk.load_sibling("customer_dxf_analysis", anchor=__file__)
    return _cda_module


def _prep():
    """902 DXF Prep's run.py - the one home of the DYPN shape and the
    file-name -> DYPN rule (shared with 902 Batch Validator)."""
    global _prep_module
    if _prep_module is None:
        _prep_module = sdk.load_sibling("902_dxf_prep", anchor=__file__)
    return _prep_module


@dataclass
class Shape:
    status: str                     # ok | open | empty | unreadable
    detail: str = ""
    outline_sqin: float = 0.0       # the part's outside outline
    net_sqin: float = 0.0           # outline minus holes and cutouts
    width: float = 0.0
    height: float = 0.0
    round: bool = False
    holes: int = 0                  # holes + cutouts inside the outline
    loose: int = 0                  # open lines left over (not part of a loop)
    extra: int = 0                  # closed shapes OUTSIDE the outline

    @property
    def size(self) -> float:
        return max(self.width, self.height)


def measure_part(path: Path) -> Shape:
    """The part's real shape from a raw EB DXF. Read-only."""
    cda = _cda()
    try:
        sdk.ensure_local(path)
        parsed = cda._parse(sdk.long_path(path))
    except Exception as e:
        return Shape("unreadable", f"the part file could not be read ({e})")
    ents = parsed["entities"]
    on_part = [e for e in ents if str(e.get("layer", "")) == PART_LAYER]
    ents = on_part or [e for e in ents if str(e.get("layer", "")) != UNUSED_LAYER]
    if not ents:
        return Shape("empty", "the part file has no part drawn in it")
    circles, loops, warnings = cda._classify(dict(parsed, entities=ents))
    loose = 0
    for w in warnings:
        m = re.match(r"(\d+) (?:line/arc entities|polyline\(s\)) don", w)
        if m:
            loose += int(m.group(1))
    regions = ([(abs(li["area"]), "loop", li) for li in loops]
               + [(math.pi * c["r"] ** 2, "circle", c) for c in circles])
    if not regions:
        return Shape("open", "the part's outline is not closed", loose=loose)
    area, kind, big = max(regions, key=lambda r: r[0])
    if kind == "circle":
        w = h = 2.0 * big["r"]
        rnd = True
    else:
        b = big["bbox"]
        w, h = b[2] - b[0], b[3] - b[1]
        rnd = (abs(w - h) <= 0.01 * max(w, h)
               and abs(area - math.pi * w * h / 4.0) <= 0.02 * area)
    inside = ([li for li in loops if li is not big and li.get("is_cutout")]
              + [c for c in circles if c is not big and c.get("is_hole")])
    hole_area = (sum(abs(li["area"]) for li in loops
                     if li is not big and li.get("is_cutout"))
                 + sum(math.pi * c["r"] ** 2 for c in circles
                       if c is not big and c.get("is_hole")))
    extra = (sum(1 for li in loops if li is not big and not li.get("is_cutout"))
             + sum(1 for c in circles if c is not big and not c.get("is_hole")))
    scale = 1.0 / 25.4 if parsed.get("insunits") == 4 else 1.0   # mm files
    return Shape("ok", "", outline_sqin=area * scale ** 2,
                 net_sqin=(area - hole_area) * scale ** 2,
                 width=w * scale, height=h * scale, round=rnd,
                 holes=len(inside), loose=loose, extra=extra)


def donut_check(shape: Optional[Shape], qty) -> Tuple[bool, str]:
    """(is a donut, why not) - the Notes-tab rule, all four parts."""
    if shape is None or shape.status != "ok":
        return False, "shape not measured"
    if not shape.round:
        return False, "not round"
    if shape.size > DONUT_MAX_DIA + _DIA_TOL:
        return False, f"{shape.size:.2f} in across (over {DONUT_MAX_DIA:g})"
    if shape.holes > DONUT_MAX_HOLES:
        return False, f"{shape.holes} holes (over {DONUT_MAX_HOLES})"
    q = _num(qty) or 0.0
    if q < DONUT_MIN_QTY:
        return False, f"qty {q:g} (under {DONUT_MIN_QTY})"
    return True, ""


def sf_check(shape: Optional[Shape], sf, qty) -> str:
    """A note when EB's listed sq ft cannot be right for the part as drawn,
    else "". The weight - and so the price band - comes from EB's number
    (Scott: same formula as today), so a wrong one prices the line wrong.

    EB lists each piece's outline box rounded UP to whole sq ft (35 of 39 in
    batch 5002). Flagged: more than double the rounded-up box - batch 4033
    listed 874 sq ft for a 16 x 9 inch part (square inches, it seems), and
    those are the lines Chris re-types by hand. NOT flagged: EB listing LESS
    than the box (26.5 x 7.3 in listed as 1 sq ft). That is EB's own way of
    measuring on ~4% of lines, Chris prices it as listed, and flagging it
    buried the real mistakes (2026-12-18 bench, 76 batches). The person
    decides; nothing is changed."""
    if shape is None or shape.status != "ok":
        return ""
    q, listed = _num(qty), _num(sf)
    if not q or listed is None:
        return ""
    box = shape.width * shape.height / 144.0
    if box <= 0:
        return ""
    each = listed / q
    up = math.ceil(box - 1e-9)
    if each > max(2 * up, up + 1):
        return (f"EB lists {listed:g} sq ft, but the part's outline box is "
                f"{box * q:.2f} sq ft ({shape.width:.1f} x {shape.height:.1f} in"
                f"{f' x {q:g}' if q != 1 else ''}) - check the SF before pricing")
    return ""


def index_part_files(batch_root: Path, cancel_event=None
                     ) -> Tuple[Dict[str, List[Path]], List[Path]]:
    """({file DYPN: [raw DXFs]}, the IGES FILES folders) - EB's RAW files only.
    The cleaned '<batch> - DXF' copies are never read: they may have been
    edited, and their punch marks look like holes."""
    # 'IGES FILES', 'IGES FILES-complete', '-COMPLETED', ' COMPLETE' - EB's
    # drop. NOT '<batch> - IGES CONVERT' / 'IGES - convert' (the team's).
    folders = []
    for entry in os.scandir(sdk.long_path(batch_root)):
        if entry.name.upper().startswith("IGES FILES") and sdk.is_dir(entry.path):
            folders.append(Path(_display(entry.path)))
    prep = _prep()
    found: Dict[str, List[Path]] = {}
    for folder in folders:
        for p in _walk_files(folder, (".dxf",), cancel_event):
            found.setdefault(prep.clean_stem(p.stem).upper(), []).append(p)
    for files in found.values():
        files.sort(key=lambda p: (len(p.name), p.name.upper()))
    return found, folders


# ═════════════════════════════════════════════════════════════════════════════
# One PO line
# ═════════════════════════════════════════════════════════════════════════════

@dataclass
class Line:
    eb: List[Any]                   # EB's row, Order .. GEOMETRY
    order: str
    dypn: str
    qty: Any
    sf: Any
    material: Any
    geometry: str
    plnr: str
    part_file: Optional[Path] = None
    files: List[Path] = field(default_factory=list)   # every copy found
    shape: Optional[Shape] = None
    donut: bool = False
    donut_why: str = ""
    weight: Optional[float] = None
    cut: Optional[float] = None
    flags: List[str] = field(default_factory=list)

    @property
    def hull(self) -> str:
        return self.order[:2]

    @property
    def donut_qty(self) -> float:
        return (_num(self.qty) or 0.0) if self.donut else 0.0


def build_lines(eb: EbList) -> List[Line]:
    """EB's rows as Lines, grouped by hull (the first two characters of the
    order number - what the sheet's HULL column computes) in hull order, EB's
    own order kept inside each hull. HULL_SORT subtotals consecutive rows, so
    the rows must arrive grouped."""
    ci = {k: eb.col(k) for k in (E_ORDER, E_DYPN, E_QTY, E_MATERIAL,
                                 E_GEOMETRY, E_PLNR)}
    sfi = eb.col(E_SF_PREFIX)

    def get(row, k):
        i = ci.get(k)
        return row[i] if i is not None and i < len(row) else None

    lines = []
    for row in eb.rows:
        lines.append(Line(
            eb=row, order=str(get(row, E_ORDER) or "").strip(),
            dypn=str(get(row, E_DYPN) or "").strip().upper(),
            qty=get(row, E_QTY), sf=row[sfi] if sfi is not None else None,
            material=get(row, E_MATERIAL),
            geometry=str(get(row, E_GEOMETRY) or "").strip(),
            plnr=str(get(row, E_PLNR) or "").strip()))
    order = sorted(range(len(lines)), key=lambda i: (lines[i].hull.upper(), i))
    return [lines[i] for i in order]


def attach_files(lines: List[Line], files: Dict[str, List[Path]]) -> None:
    """Give each line its raw part file: by the GEOMETRY name first (it names
    the exact file EB drew), then the DYPN, then a one-letter revision variant
    (the list says '-145M', the file '-145') when that is unambiguous."""
    prep = _prep()
    keys = list(files)
    for ln in lines:
        tries = []
        if ln.geometry:
            tries.append(prep.clean_stem(Path(ln.geometry).stem).upper())
        tries.append(ln.dypn)
        hit = next((k for k in tries if k in files), None)
        if hit is None:
            hit = sdk.match_dypn_variant(ln.dypn, keys)
        if hit is not None:
            ln.files = files[hit]
            ln.part_file = ln.files[0]           # the best copy is picked in assess()


def assess(lines: List[Line], rules: PriceRules, cancel_event=None,
           progress=None) -> None:
    """Measure every line's part, apply the donut rule, price the cut, and
    write down anything a person must look at."""
    cache: Dict[str, Shape] = {}
    for i, ln in enumerate(lines):
        if cancel_event is not None:
            sdk.raise_if_cancelled(cancel_event)
        if ln.part_file is None:
            ln.flags.append("no raw part file in IGES FILES")
        else:
            best = None
            for p in ln.files or [ln.part_file]:
                key = str(p).upper()
                if key not in cache:
                    cache[key] = measure_part(p)
                s = cache[key]
                if best is None or (s.status == "ok" and best.status != "ok"):
                    best, ln.part_file = s, p
                if s.status == "ok":
                    break
            ln.shape = best
            if best.status != "ok":
                ln.flags.append(best.detail)
            else:
                if best.loose:
                    ln.flags.append(f"{best.loose} loose line(s) in the part file "
                                    "- check the outline")
                if best.extra:
                    ln.flags.append(f"{best.extra} extra shape(s) outside the part "
                                    "outline")
        ln.donut, ln.donut_why = donut_check(ln.shape, ln.qty)
        sf_note = sf_check(ln.shape, ln.sf, ln.qty)
        if rules.material(ln.material) is None:
            ln.flags.append(f"material {ln.material} is not in the price table "
                            "('active table') - the sheet shows #N/A")
        elif not _num(ln.qty):
            ln.flags.append("no quantity - the sheet cannot price this line")
        else:
            ln.weight = piece_weight(rules, ln.material, ln.sf, ln.qty)
            if ln.weight is not None and rules.tier_price(ln.weight) is None:
                ln.flags.append(f"{ln.weight:,.0f} lb a piece is over the "
                                f"{rules.top_lb:g} lb top weight band - the sheet "
                                "prices its cut at $0")
            ln.cut = cut_price(rules, ln.material, ln.sf, ln.qty, ln.donut_qty)
        # EB's sq ft looks wrong: say so when it MOVES THE PRICE (a too-big
        # number that lands in the same weight band changes nothing), or when
        # there is no price to compare (material not in the table) - a part
        # listed at 1,126 sq ft that measures 3.9 is wrong either way.
        if sf_note:
            if ln.cut is None:
                ln.flags.append(sf_note)
            else:
                q = _num(ln.qty) or 0.0
                box_sf = math.ceil(ln.shape.width * ln.shape.height / 144.0 - 1e-9) * q
                alt = cut_price(rules, ln.material, box_sf, ln.qty, ln.donut_qty)
                if alt is not None and abs(alt - ln.cut) >= 0.01:
                    ln.flags.append(f"{sf_note}; at {box_sf:g} sq ft the cut would be "
                                    f"${alt:,.0f}, not ${ln.cut:,.0f}")
        if progress is not None:
            progress((i + 1) / max(1, len(lines)))


# ═════════════════════════════════════════════════════════════════════════════
# Writing the workbook (Excel, so Chris's formulas and Subtotal run for real)
# ═════════════════════════════════════════════════════════════════════════════

_COERCED = re.compile(r"^[\s\d.,:/+\-=@%$()eE]*$")


def _xl(v):
    """A value as Excel should store it - the way a copy-paste from EB's list
    would. A date goes in as its serial number; text that Excel would turn into
    a number or date when written ('218114006', '3-5') keeps a leading
    apostrophe so it stays TEXT, which is what the VLOOKUP keys on."""
    if v is None:
        return None
    if isinstance(v, _dt.datetime):
        return (v - _dt.datetime(1899, 12, 30)).total_seconds() / 86400.0
    if isinstance(v, _dt.date):
        return float((v - _dt.date(1899, 12, 30)).days)
    if isinstance(v, str):
        s = v
        if s and (_COERCED.match(s) or s[0] in "=+-@"
                  or s.strip().upper() in ("TRUE", "FALSE")):
            return "'" + s
        return s
    return v


def _is_xl_error(v) -> bool:
    return isinstance(v, int) and v <= -2146826000


def _extend_rows(wb, po, tpl: Template, n: int, log) -> None:
    """More lines than the template has formula rows: copy its last formula row
    down on the PO sheet and on PRICING (whose rows point at PO rows one for
    one), so every line is priced by the same formulas."""
    extra = n - tpl.capacity
    last = tpl.header_row + tpl.capacity
    log(f"  {n} lines but the template has formulas for {tpl.capacity} - "
        f"extending by {extra} rows.")
    for c in tpl.po_formula_cols:
        po.Range(po.Cells(last, c), po.Cells(last + extra, c)).FillDown()
    if tpl.pricing_sheet and tpl.pricing_last_row:
        pr = wb.Worksheets(tpl.pricing_sheet)
        p_last = tpl.pricing_last_row
        pr.Range(pr.Cells(p_last + 1, 1), pr.Cells(p_last + extra, 1)).EntireRow.Insert()
        for c in tpl.pricing_formula_cols:
            pr.Range(pr.Cells(p_last, c), pr.Cells(p_last + extra, c)).FillDown()


CHECK_HEADERS = ["HULL", "ORDER#", "DYPN", "QTY", "MATERIAL", "THK (in)",
                 "EB SQ FT", "MEASURED SQ FT", "OUTLINE (in)", "LB / PIECE",
                 "CUT PRICE", "ROUND", "HOLES", "DONUT", "EB PLNR CODE",
                 "PART FILE", "CHECK"]


def check_rows(lines: List[Line], rules: PriceRules) -> List[List[Any]]:
    out = []
    for ln in lines:
        s = ln.shape if ln.shape is not None and ln.shape.status == "ok" else None
        m = rules.material(ln.material)
        donut = "Y" if ln.donut else ("" if s is None else f"N - {ln.donut_why}")
        out.append([
            ln.hull, ln.order, ln.dypn, ln.qty, ln.material,
            m[0] if m else None, ln.sf,
            round(s.net_sqin / 144.0, 3) if s else None,
            f"{s.width:.2f} x {s.height:.2f}" if s else None,
            round(ln.weight, 2) if ln.weight is not None else None,
            round(ln.cut, 2) if ln.cut is not None else None,
            ("Y" if s.round else "N") if s else None,
            s.holes if s else None, donut, ln.plnr,
            ln.part_file.name if ln.part_file else None,
            "; ".join(ln.flags) or None])
    return out


def write_workbook(tpl: Template, work: Path, batch: str, plan: List[int],
                   lines: List[Line], log) -> Any:
    """Fill the copy of the template at `work` in Excel and save it. Returns
    the PO sheet's Grand Total (a number, or an Excel error code)."""
    import pythoncom

    pythoncom.CoInitialize()
    excel = wb = None
    try:
        try:
            excel = sdk.start_office_app("Excel.Application")
        except Exception as exc:
            raise sdk.UserFacingError(
                f"Excel could not be started ({exc}).",
                "Check Excel opens on this PC, then run again.")
        excel.Visible = False
        excel.DisplayAlerts = False
        excel.ScreenUpdating = False
        try:
            excel.EnableEvents = False      # the PO sheet's dropdown macro
        except Exception:
            pass
        wb = excel.Workbooks.Open(str(work), 0)
        try:
            excel.Calculation = XL_CALC_MANUAL
        except Exception:
            pass
        po = wb.Worksheets(tpl.po_sheet)
        new_name = f"PO-{batch}" if batch else tpl.po_sheet
        if po.Name != new_name:
            po.Name = new_name[:31]

        n = len(lines)
        first = tpl.header_row + 1
        if n > tpl.capacity:
            _extend_rows(wb, po, tpl, n, log)

        block = tuple(tuple(_xl(ln.eb[i] if i < len(ln.eb) else None) for i in plan)
                      for ln in lines)
        po.Range(po.Cells(first, tpl.paste_first),
                 po.Cells(first + n - 1, tpl.paste_last)).Value = block

        c_don, c_dypn = tpl.cols[H_DONUTS], tpl.cols[H_DYPN]
        c_notes = tpl.cols.get(H_NOTES)
        for i, ln in enumerate(lines):
            r = first + i
            if ln.donut:
                po.Cells(r, c_don).Value = "Y"
            if ln.flags:
                po.Cells(r, c_dypn).Interior.Color = FLAG_FILL
                if c_notes:
                    po.Cells(r, c_notes).Value = _xl("TECHDECK: " + "; ".join(ln.flags))

        c_ops = tpl.cols.get(H_OPS)
        if c_ops and tpl.header_row > 1:
            try:        # Chris's batch label sits above ASA OPERATIONS
                po.Cells(1, c_ops).Value = _xl(
                    f"[B{batch}] - [{_dt.date.today():%m/%d/%Y}] - 902 OFFLOAD - "
                    f"TECHDECK ESTIMATE v{VERSION}")
            except Exception:
                pass

        # HULL_SORT: one Subtotal over the header + lines, grouped by HULL,
        # summing the macro's columns. The HULL formulas must be current first.
        excel.Calculate()
        last_col = max([tpl.cols[h] for h in SUBTOTAL_HEADERS]
                       + [c_notes or 0, tpl.cols[H_TOTAL]])
        totals = [tpl.cols[h] for h in SUBTOTAL_HEADERS]
        po.Range(po.Cells(tpl.header_row, 1),
                 po.Cells(first + n - 1, last_col)).Subtotal(
            tpl.cols[H_HULL], XL_SUM, totals, True, False, True)

        # The checks, on their own tab at the end.
        rows = [CHECK_HEADERS] + check_rows(lines, tpl.rules)
        ck = wb.Worksheets.Add(After=wb.Worksheets(wb.Worksheets.Count))
        ck.Name = CHECK_SHEET
        ck.Range(ck.Cells(1, 1), ck.Cells(len(rows), len(CHECK_HEADERS))).Value = \
            tuple(tuple(_xl(v) for v in r) for r in rows)
        ck.Rows(1).Font.Bold = True
        for i, ln in enumerate(lines, 2):
            if ln.flags:
                ck.Range(ck.Cells(i, 1), ck.Cells(i, len(CHECK_HEADERS))).Interior.Color = FLAG_FILL
        ck.Columns.AutoFit()

        try:
            excel.Calculation = XL_CALC_AUTOMATIC
        except Exception:
            pass
        excel.CalculateFull()

        grand = None
        c_total = tpl.cols[H_TOTAL]
        used = po.UsedRange.Rows.Count + po.UsedRange.Row
        for r in range(first, used + 1):
            if _norm(po.Cells(r, tpl.cols[H_HULL]).Value2) == "GRAND TOTAL":
                # Value2: a currency-formatted cell's .Value comes back as a
                # Decimal; Value2 is the plain number (or an error code).
                grand = po.Cells(r, c_total).Value2
                break
        try:
            po.Activate()
            po.Cells(first, 1).Select()
        except Exception:
            pass
        wb.Save()
        return grand
    finally:
        if wb is not None:
            try:
                wb.Close(False)
            except Exception:
                pass
        if excel is not None:
            try:
                excel.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()


def free_name(folder: Path, name: str) -> Path:
    """`name` in `folder`, or 'name (2)', '(3)'... - never over a real file."""
    stem, suffix = Path(name).stem, Path(name).suffix
    p = folder / name
    k = 2
    while sdk.exists(p):
        p = folder / f"{stem} ({k}){suffix}"
        k += 1
    return p


# ═════════════════════════════════════════════════════════════════════════════
# run()
# ═════════════════════════════════════════════════════════════════════════════

def _money(v) -> str:
    return f"${v:,.2f}"


def run(params: dict, progress_callback, cancel_event) -> None:
    log = params.get("log", print)
    settings = params.get("settings", {}) or {}
    log(f"Starting 902 Estimator (v{VERSION})...")
    progress_callback(0)

    start = sdk.resolve_under_pilot_program(PACKAGES_DIR)
    if start is None:
        roots = sdk.pilot_program_roots()
        start = roots[0] if roots else ""
    raw = sdk.request_directory(params, "Select the 902 batch folder (the one "
                                "with EB's part list and IGES FILES)", str(start))
    if cancel_event.is_set():
        return
    if not raw:
        log("Folder selection cancelled - nothing was run.")
        cancel_event.set()
        return
    picked = Path(raw.strip().strip('"'))
    eb_path = find_eb_list(picked) or (find_eb_list(picked.parent)
                                       if picked.parent != picked else None)
    if eb_path is None:
        raise sdk.UserFacingError(
            "EB's part list ('B#### 902 OFFLOAD TO ASA ....xlsx') is not in that "
            "folder or the one above it.",
            "Pick the batch folder that holds EB's part list.")
    batch_root = eb_path.parent
    log(f"Batch folder: {batch_root}")

    prep = _prep()
    eb = read_eb_list(eb_path, log, prep._PART_RE)
    if not eb.rows:
        raise sdk.UserFacingError(f"No part lines could be read from {eb_path.name}.",
                                  "Check it is EB's part list for this batch.")
    batch = eb.batch
    log(f"EB part list: {eb_path.name} - {len(eb.rows)} lines")
    progress_callback(5)

    # The template is read and filled from a LOCAL copy: Excel cannot open a
    # path over 218 characters, and the Pilot Program tree is ~190 already.
    template = find_template(settings.get("pricing_template", ""), log)
    log(f"Pricing template: {template.name}")
    tmp = Path(tempfile.mkdtemp(prefix="td902est_"))
    try:
        work = tmp / f"{batch or 'batch'} - 902 ESTIMATE.xlsm"
        sdk.copy_resilient(template, work, log=log)
        tpl = read_template(work, log)
        tpl.path = template
        plan = paste_plan(tpl, eb)
        if len(plan) < len(eb.headers):
            log(f"  Template is Rev {tpl.revision} (no PPN Quantity column) - "
                "EB's PPN Quantity is left out of the paste.")
        progress_callback(10)

        lines = build_lines(eb)
        files, folders = index_part_files(batch_root, cancel_event)
        if not folders:
            log("  WARNING: no 'IGES FILES' folder - no part can be measured, so "
                "no donut can be found.")
        else:
            n_files = sum(len(v) for v in files.values())
            log(f"Raw part files: {n_files} DXF in {', '.join(f.name for f in folders)}")
            sdk.prefetch_paths([p for v in files.values() for p in v],
                               cancel_event=cancel_event)
        attach_files(lines, files)
        log("Measuring each part...")
        assess(lines, tpl.rules, cancel_event,
               progress=lambda f: progress_callback(10 + int(60 * f)))

        log("Filling the pricing workbook in Excel...")
        grand = write_workbook(tpl, work, batch, plan, lines, log)
        progress_callback(90)
        dest = free_name(batch_root, work.name)
        sdk.copy_resilient(work, dest, log=log)
    finally:
        shutil.rmtree(sdk.long_path(tmp), ignore_errors=True)

    # ── tell the person what they got ──
    donuts = [ln for ln in lines if ln.donut]
    flagged = [ln for ln in lines if ln.flags]
    priced = [ln.cut for ln in lines if ln.cut is not None]
    expected = sum(priced)
    hulls = sorted({ln.hull for ln in lines})
    total_ok = (isinstance(grand, (int, float)) and not _is_xl_error(grand)
                and abs(float(grand) - expected) < 0.5 and len(priced) == len(lines))

    body = [f"Batch {batch} - {len(lines)} lines in {len(hulls)} hull group(s)",
            f"Pricing template: {template.name}", ""]
    if isinstance(grand, (int, float)) and not _is_xl_error(grand):
        body.append(f"Starting total: {_money(float(grand))}  (cutting only - "
                    "no forming, bends or extra operations yet; no coefficient)")
    else:
        body.append("Starting total: the sheet shows an ERROR - a line below has "
                    "a material the price table does not know.")
    body.append(f"Donuts: {len(donuts)} line(s), "
                f"{sum(_num(ln.qty) or 0 for ln in donuts):g} piece(s) at "
                f"{_money(DONUT_PRICE)}")
    body.append(f"Needs a look: {len(flagged)} line(s) (yellow in the workbook)")
    for ln in flagged[:40]:
        body.append(f"  {ln.dypn}: {'; '.join(ln.flags)}")
    if len(flagged) > 40:
        body.append(f"  ... and {len(flagged) - 40} more on the '{CHECK_SHEET}' tab")
    body += ["", "Next: open the workbook and, line by line from the prints, fill in "
             "ASA OPERATIONS (PRESS-BRAKE adds forming), NO OF BENDS & BEVELS, "
             "*A MATERIAL REMOVAL, *CAD MODIFICATION and ADDITIONAL OPERATIONS. "
             "The totals update as you type.",
             f"The '{CHECK_SHEET}' tab lists each part's measured size, weight and "
             "why it is or is not a donut.", "", f"Saved: {dest}"]

    for line in body:
        log(line)
    if not total_ok and isinstance(grand, (int, float)) and not _is_xl_error(grand):
        sdk.set_run_outcome(params, sdk.RUN_OUTCOME_WARNING,
                            f"the workbook's total ({_money(float(grand))}) does not "
                            f"match TechDeck's own math ({_money(expected)}) - check "
                            "the template's prices")
        log(f"WARNING: workbook total {_money(float(grand))} vs TechDeck's math "
            f"{_money(expected)} - the template's prices may have changed.")
    try:
        sdk.show_report(params, f"902 Estimate - Batch {batch}",
                        f"{len(lines)} lines, {len(flagged)} to check",
                        "\n".join(body),
                        str(batch_root / f"{batch} - 902 ESTIMATE NOTES.txt"))
    except Exception:
        pass
    progress_callback(100)
    sdk.link_output(params, "Open the estimate", dest)
