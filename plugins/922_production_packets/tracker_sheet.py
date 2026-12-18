"""Make a batch's sheet in the EB 922 Material Use Tracker (v1.19.0).

The first job of a batch's production packets, done by hand until now
(Carrie's "Production Packet Instructions", the half the app did not cover;
rules settled with Anthony 2026-12-11):

  * The new sheet is named after the batch and goes right after the batch
    before it - a copy of that sheet, so its totals row, SALES ORDER block
    and plate/rod usage come along, the way Carrie makes it by hand. Columns
    A-E of the material rows are written: PALLET, ITEM, QTY (always 1), SIZE,
    LENGTH. TAG and everything right of it stay empty for Carrie.
  * Rows come off the batch's Pallet Organizer: pallet 1, 2, 3, then SAW,
    one blank row between pallets, materials in the organizer's own order.
  * LENGTH lists the pieces of that material likely still in the shop - one
    entry per TAG (a tag is one physical piece). Each tag's MOST RECENT row
    decides it:
      - processed (DROP filled): the DROP as reported.
      - not processed yet (DROP blank): that row's ESTIMATED AFTER RUN, in
        stars - `*70*` - and when that row's LENGTH was itself an estimate
        ('~90') the tilde comes along: `*~70*`.
    Under 12" means the piece is used up (Carrie records those as 0), so it
    is left off. No arithmetic, no 240 fallback, no tags in the cell: lengths
    only. Carrie picks one and fills in TAG herself.
  * A material on more than one pallet gets its list on the FIRST pallet
    only; every later pallet's LENGTH says "goob" (Carrie's word for "may
    carry over").
  * Hidden sheets before batch 432 are over a year old and are skipped.

The newest sheets carry no tags yet (the shop reports them back after the
run). An untagged row counts as a piece of its own ("act as if it does have
a tag", Anthony 2026-12-11) - except when its NOTES say "DROP FROM BATCH n":
then it IS the piece it continues from batch n, which would otherwise be
listed twice (its old DROP and its new estimate).

The tracker is a shared live workbook: it is written through Excel (an
openpyxl round trip of 400+ sheets can drop things Excel keeps), only ever
ADDS a sheet, never touches one that exists, and is backed up first.
"""
import os
import re
import time
from pathlib import Path

try:
    from techdeck.core import plugin_sdk as sdk
except ModuleNotFoundError:                       # standalone / CLI testing
    import sys
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
    from techdeck.core import plugin_sdk as sdk

CUTOFF_BATCH = 432          # hidden sheets before it are over a year old
RETIRED_BELOW = 12          # a DROP under 12" is a used-up piece
CARRY_OVER = "goob"         # Carrie's word: this material may carry over
BACKUPS_KEPT = 10
_FROM_BATCH = re.compile(r"DROP\s+FROM\s+BATCH\s*(\d+)", re.IGNORECASE)
_EXCEL_PATH_MAX = 218       # Excel cannot open a longer path


# ───────────────────────────────────────────────────────── small helpers

def _txt(value) -> str:
    return "" if value is None else str(value).strip()


def _item(value) -> str:
    """The serial as text: Excel hands some back as 218012959.0. A retired
    serial for the same size (218003095 -> 218136140) is matched as the one
    stocked today."""
    serial = _txt(value).split(".")[0]
    if not serial.isdigit():
        return ""
    return str(sdk.canonical_tube_material(serial) or serial)


def _tag(value) -> str:
    """A tag as one spelling: 261820.0 and '261820' are one piece."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return _txt(value).upper().replace(" ", "")


def _num(value):
    try:
        return float(_txt(value))
    except ValueError:
        return None


def _show(value) -> str:
    """A length the way it is typed on the sheet: 131, not 131.0."""
    n = _num(value)
    if n is None:
        return _txt(value)
    return str(int(n)) if n == int(n) else f"{n:g}"


# ─────────────────────────────────────────────────────── reading the tracker

def parse_sheet(rows) -> list:
    """The material rows of one tracker sheet, from its rows of cell values.

    Columns are found by header NAME on the row holding PALLET and ITEM (the
    headers carry trailing spaces: 'PALLET ', 'DROP '). The block ends at the
    SALES ORDER line or the PLATE USAGE heading; rows without a serial in
    ITEM (blank separators, the totals row) are skipped.
    """
    header_at, cols = None, {}
    for i, row in enumerate(rows):
        names = {_txt(v).upper(): c for c, v in enumerate(row) if _txt(v)}
        if "PALLET" in names and "ITEM" in names:
            header_at, cols = i, names
            break
    if header_at is None:
        return []

    def get(row, name):
        c = cols.get(name)
        return row[c] if c is not None and c < len(row) else None

    # 'ESTIMATED AFTER RUN ' - matched by its first word, it is a long header
    est = next((c for n, c in cols.items() if n.startswith("ESTIMATED")), None)

    out = []
    for i in range(header_at + 1, len(rows)):
        row = rows[i]
        if any(_txt(v).upper() == "SALES ORDER" for v in row) or \
                _txt(get(row, "PALLET")).upper().startswith("PLATE"):
            break
        item = _item(get(row, "ITEM"))
        if not item:
            continue
        out.append({"row": i + 1, "pallet": _txt(get(row, "PALLET")),
                    "item": item, "size": _txt(get(row, "SIZE")),
                    "length": get(row, "LENGTH"), "tag": _tag(get(row, "TAG")),
                    "est": row[est] if est is not None and est < len(row) else None,
                    "drop": get(row, "DROP"), "notes": _txt(get(row, "NOTES"))})
    return out


def read_history(wb, before_batch, cutoff=CUTOFF_BATCH) -> dict:
    """{batch: material rows} for every batch sheet before `before_batch`.

    A hidden sheet before `cutoff` is over a year old and is skipped
    (Anthony, 2026-12-11). Every other sheet is read, hidden or not -
    batches 506-515 were hidden within weeks of being run, and their tags
    are still in the shop. (So this walks `wb.sheetnames`, not
    `sdk.visible_sheetnames`, on purpose.)
    """
    history = {}
    for name in wb.sheetnames:
        if not name.strip().isdigit():
            continue
        batch = int(name.strip())
        if batch >= int(before_batch):
            continue
        ws = wb[name]
        if ws.sheet_state != "visible" and batch < cutoff:
            continue
        rows = list(ws.iter_rows(min_row=1, max_row=90, max_col=16,
                                 values_only=True))
        history[batch] = parse_sheet(rows)
    return history


def piece_keys(history) -> dict:
    """{(batch, row): the piece that row is} - its TAG; for an untagged row
    whose NOTES say 'DROP FROM BATCH n', the piece it continues from batch n;
    otherwise a piece of its own (its tag is not reported yet).

    When batch n holds that material on several rows, the one whose DROP is
    this row's LENGTH is the piece; still unsure means a piece of its own,
    never a guess.
    """
    keys = {}
    for batch in sorted(history):
        for r in history[batch]:
            key = r["tag"] or None
            if key is None:
                m = _FROM_BATCH.search(r["notes"])
                if m:
                    src_batch = int(m.group(1))
                    src = [(x, keys.get((src_batch, x["row"])))
                           for x in history.get(src_batch, [])
                           if x["item"] == r["item"]]
                    known = {k for _x, k in src if k}
                    if len(known) == 1:
                        key = known.pop()
                    else:
                        same = {k for x, k in src
                                if k and _num(x["drop"]) is not None
                                and _num(x["drop"]) == _num(r["length"])}
                        if len(same) == 1:
                            key = same.pop()
            keys[(batch, r["row"])] = key or f"#{batch}.{r['row']}"
    return keys


def piece_text(r):
    """(length, cell text) for a piece whose latest row is `r`, or None when
    the piece is used up. Processed: the DROP. Not yet: the estimate, in
    stars, with the LENGTH's tilde when it had one."""
    if _txt(r["drop"]):
        value, starred = r["drop"], False
    elif _txt(r["est"]):
        value, starred = r["est"], True
    else:
        return None                              # nothing says what is left
    n = _num(value)
    if n is not None and n < RETIRED_BELOW:
        return None                              # used up - the tag is retired
    text = _show(value)
    if starred:
        tilde = "~" if _txt(r["length"]).startswith("~") else ""
        text = f"*{tilde}{text}*"
    return (n if n is not None else 0.0), text


def active_pieces(history, item, keys) -> list:
    """[(sort length, cell text, tag, batch)] for the pieces of `item` likely
    still in the shop, shortest first."""
    latest = {}
    for batch in sorted(history):
        for r in history[batch]:                 # rows top to bottom
            key = keys.get((batch, r["row"]))
            if r["item"] == item and key:
                latest[key] = (batch, r)
    shown = []
    for key, (batch, r) in latest.items():
        piece = piece_text(r)
        if piece:
            shown.append((piece[0], piece[1], key, batch))
    return sorted(shown, key=lambda s: s[0])


def latest_size(history, item):
    """The SIZE the tracker last wrote for `item` - its own spelling."""
    for batch in sorted(history, reverse=True):
        for r in reversed(history[batch]):
            if r["item"] == item and r["size"]:
                return r["size"]
    return None


# ─────────────────────────────────────────────────────────── the new rows

def plan_rows(groups, history) -> list:
    """The rows to write, top to bottom: (PALLET, ITEM, QTY, SIZE, LENGTH),
    or None for the blank row between two pallets.

    `groups` is [(pallet label, [(item, size from the organizer)])] in sheet
    order. A material already listed above gets "goob" instead of a list.
    """
    keys = piece_keys(history)
    rows, seen = [], set()
    for n, (pallet, materials) in enumerate(groups):
        if n:
            rows.append(None)
        for item, organizer_size in materials:
            item = _item(item)           # today's serial for a retired one
            size = (latest_size(history, item) if item else None) or organizer_size
            if not item:
                length = None
            elif item in seen:
                length = CARRY_OVER
            else:
                seen.add(item)
                length = ", ".join(text for _n, text, _k, _b in
                                   active_pieces(history, item, keys)) or None
            label = int(pallet) if str(pallet).isdigit() else pallet
            rows.append((label, int(item) if item else None, 1, size, length))
    return rows


def cell_value(text):
    """A single plain number goes in as a number (as Carrie types it);
    a list, a starred length or "goob" as text."""
    if isinstance(text, str) and re.fullmatch(r"\d+(\.\d+)?", text):
        n = float(text)
        return int(n) if n == int(n) else n
    return text


# ──────────────────────────────────────────────────────── writing it

def backup(tracker: Path, batch_no, log) -> Path:
    """A copy of the tracker before it is touched, kept on this computer
    (the last BACKUPS_KEPT of them)."""
    folder = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / \
        "TechDeck" / "backups" / "material use tracker"
    sdk.ensure_dir(folder)
    stamp = time.strftime("%Y-%m-%d %H%M%S")
    dest = folder / f"{tracker.stem} - before batch {batch_no} - {stamp}.xlsx"
    sdk.copy_resilient(tracker, dest, log)
    # Oldest first by WHEN they were made, never by name: the name starts with
    # the batch, so a lower batch made today sorted first and the copy just
    # taken was deleted before the write it protects (code review, 0.8.14).
    def _made(p):
        try:
            return os.path.getmtime(sdk.long_path(p))
        except OSError:
            return 0.0
    old = sorted((p for p in sdk.files_in(folder, ".xlsx")
                  if Path(p).name != dest.name), key=_made)
    for stale in old[:max(0, len(old) - (BACKUPS_KEPT - 1))]:
        try:
            os.remove(sdk.long_path(stale))
        except OSError:
            pass
    return dest


def _excel_path(path: Path) -> str:
    """A path Excel can open. Past ~218 characters Excel refuses the file,
    so the 8.3 short form is tried (it exists on most C: drives)."""
    text = str(path)
    if len(text) <= _EXCEL_PATH_MAX:
        return text
    try:
        import ctypes                    # no pywin32 module the exe lacks
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(text, buf, len(buf)):
            if len(buf.value) <= _EXCEL_PATH_MAX:
                return buf.value
    except Exception:
        pass
    raise sdk.UserFacingError(
        "The Material Use Tracker's folder path is too long for Excel on "
        "this computer.",
        "Make the tracker sheet by hand this time, or sync the Pilot Program "
        "folder to a shorter path.")


_ROW_NUMBER = re.compile(r"(:\$?[A-Z]{1,3}\$?)(\d+)")



def write_sheet(tracker: Path, batch_no, rows, log) -> str:
    """Add the batch's sheet to the tracker through Excel.

    Returns "written", or "exists" when the batch already has a sheet (it is
    never touched). Raises sdk.UserFacingError when the tracker is open
    somewhere, so it cannot be saved.
    """
    if not any(rows):
        raise ValueError("no material rows to write")   # never an empty sheet
    import pythoncom
    name = str(batch_no)
    pythoncom.CoInitialize()
    excel = wb = None
    try:
        excel = sdk.start_office_app("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        wb = excel.Workbooks.Open(_excel_path(tracker), UpdateLinks=0)
        if wb.ReadOnly:
            raise sdk.UserFacingError(
                f"{tracker.name} is open somewhere, so the tracker sheet "
                f"could not be added.",
                "Close the tracker (and ask anyone else who has it open), "
                "then run this again with only 'Make the tracker sheet' "
                "selected.")
        sheets = {ws.Name.strip(): ws.Name for ws in wb.Worksheets}
        if name in sheets:
            return "exists"
        # it goes right after the batch before it, and copies that sheet's
        # layout - the totals, SALES ORDER block and plate/rod usage come
        # along as they are, the way Carrie makes it by hand
        earlier = [int(n) for n in sheets if n.isdigit() and int(n) < int(name)]
        if not earlier:
            raise sdk.UserFacingError(
                f"{tracker.name} has no batch sheet before {name} to copy.",
                "Make this batch's sheet by hand.")
        src = wb.Worksheets(sheets[str(max(earlier))])
        src.Copy(None, src)                               # Before, After
        ws = wb.Worksheets(src.Index + 1)
        ws.Name = name
        ws.Visible = -1                                   # xlSheetVisible
        _fill(ws, name, rows)
        wb.Save()
        return "written"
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


def _fill(ws, batch_name, rows):
    """Resize the copied sheet's material block to `rows` and write A-E.

    The block runs from under the PALLET/ITEM header to the totals row (the
    row whose QTY cell is a =SUM). Rows are added or removed INSIDE the block
    so nothing below it moves out of place, then the totals' ranges are
    pointed at the new last row.
    """
    grid = ws.Range("A1:K90").Formula
    header = next(i for i, row in enumerate(grid, 1)
                  if {_txt(v).upper() for v in row} >= {"PALLET", "ITEM"})
    cols = {_txt(v).upper(): c for c, v in enumerate(grid[header - 1], 1)
            if _txt(v)}
    qty_col = cols["QTY"]
    totals = next(i for i in range(header + 1, len(grid) + 1)
                  if _txt(grid[i - 1][qty_col - 1]).upper().startswith("=SUM"))
    first = header + 1
    have, need = totals - first, len(rows)
    if need > have:
        ws.Rows(f"{first + 1}:{first + need - have}").Insert()
    elif need < have:
        ws.Rows(f"{first + 1}:{first + have - need}").Delete()
    totals = first + need
    last = totals - 1
    # every row takes the first row's look: the copied sheet's blank rows
    # sit where ITS pallets changed, not where this batch's do, and they are
    # not centred. Set property by property, column by column: Range.Copy
    # goes through the clipboard even with a destination (LESSONS_LEARNED,
    # Excel via COM), and this runs while Carrie is working. Borders are left
    # alone, so the line over the totals row stays where it is.
    span = lambda r0, r1: ws.Range(ws.Cells(r0, 1), ws.Cells(r1, 11))
    if last > first:
        for c in range(1, 12):
            top = ws.Cells(first, c)
            rest = ws.Range(ws.Cells(first + 1, c), ws.Cells(last, c))
            rest.HorizontalAlignment = top.HorizontalAlignment
            rest.VerticalAlignment = top.VerticalAlignment
            rest.NumberFormat = top.NumberFormat
            rest.Font.Bold = top.Font.Bold
            rest.Font.Italic = top.Font.Italic
            rest.Font.Color = top.Font.Color
    span(first, last).ClearContents()
    order = ("PALLET", "ITEM", "QTY", "SIZE", "LENGTH")
    for offset, row in enumerate(rows):
        if row is None:
            continue
        for name, value in zip(order, row):
            if value is None:
                continue
            ws.Cells(first + offset, cols[name]).Value = cell_value(value)
    # a long list of lengths wraps instead of running under its neighbours
    c_len = cols["LENGTH"]
    ws.Range(ws.Cells(first, c_len), ws.Cells(last, c_len)).WrapText = True
    span(first, last).EntireRow.AutoFit()
    for c in range(1, 12):
        formula = _txt(ws.Cells(totals, c).Formula)
        if formula.startswith("="):
            ws.Cells(totals, c).Formula = _ROW_NUMBER.sub(
                lambda m: f"{m.group(1)}{last}", formula)
    ws.Cells(1, 1).Value = f"BATCH {batch_name}"
