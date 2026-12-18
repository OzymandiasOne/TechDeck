"""Bind a batch's shop drawings into the production packet PDFs.

Three sets:

  1. `SAW.<n>_<size>.pdf`   - one per SAW CUT source material. Per contributing
                              order: the assembly sheet (when its tubes belong
                              to one) then each tube's own sheet, every page
                              stamped with its order number and the saw cut
                              dimension highlighted. Matches the hand-built
                              packets in "THIS IS WHAT I WANT DRIVEWORKS TO
                              MAKE" page for page.
  2. `<n.n>_<size>.pdf`     - one per LASER source material. Built exactly like
                              the SAW set since v1.10.0 (Carrie, 2026-10-30):
                              the assembly sheet then its tubes' own sheets,
                              order-stamped.
  3. `_Problem Drawings.pdf`- every drawing behind a flagged or blank length,
                              assembly sheets included, each page stamped
                              with the cutting-list sheet(s) its problem
                              tube is on (`SHEET: 2.5`) since v1.18.0.

A fourth, `_Everything Else.pdf`, held every sheet that was not an individual
tube page - plate, rod, and the tube assembly sheets. It was dropped in v1.7.0
(Anthony, 2026-10-30): on batch 506 it was 206 pages and 28MB that nobody
opened. It was also the only page-level accounting, so `build` now LOGS how
many tube sheets it bound against how many the batch holds, and `no_sheet`
still names every tube that reached no binder.

Nothing here ever writes outside the folder it is handed, and it only ever
creates files - no drawing in the batch is modified in place.
"""
import re
from pathlib import Path

import fitz

try:
    from techdeck.core import plugin_sdk as sdk
except ModuleNotFoundError:                       # standalone / CLI testing
    import sys
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
    from techdeck.core import plugin_sdk as sdk

PART_RE = re.compile(r'^[A-Z]{1,2}\d{6,7}-[A-Z0-9]+-\d+[A-Z]?$')
SIZE_RE = re.compile(r'(\d+(?:\.\d+)?)\s*X\s*(\d+(?:\.\d+)?)\s*X\s*(\d+(?:\.\d+)?)')
STAMP_COLOR = (0.0, 0.42, 0.80)      # the blue the hand-stamped drawings use
HIGHLIGHT = (1.0, 0.93, 0.30)        # the yellow over the saw cut dimension


def _size_name(desc):
    """A source material as Carrie names a packet file: `4.0 SQ X 0.25`.

    Her packets spell a square tube `4.0 SQ X 0.25` and a rectangular one
    `6.0 X 4.0 X 0.50`, and drop the `NOM`. The number tokens are reused exactly
    as the organizer prints them (`0.50`, never `0.5`), which is what lands the
    name on hers character for character.
    """
    m = SIZE_RE.search(str(desc or "").upper())
    if m is None:
        # a round tube (`1.66 OD X 0.166 NOM`, batch 486) has no third number,
        # so it keeps its own wording - minus the noise words, which do not
        # belong in a file name
        return re.sub(r"\s+", " ",
                      re.sub(r"\bHSS\b|\bNOM\b|\bTHK\b", " ",
                             str(desc or "").upper())).strip()
    a, b, wall = m.groups()
    return f"{a} SQ X {wall}" if a == b else f"{a} X {b} X {wall}"


def _open(path):
    """fitz.open with the OneDrive + long-path guardrails (Hard Rules 6, 7)."""
    sdk.ensure_local(path)
    return fitz.open(sdk.long_path(path))


# ────────────────────────────────────────────────── what a drawing sheet IS

def classify(path, tube_parts):
    """-> [(page_index, kind, parts)] for EVERY sheet in one drawing PDF.

    kind is 'assembly' (the sheet names two or more parts), 'tube' (names
    exactly one, and it is on the batch's tube roster) or 'other' (a plate, a
    rod, anything else).

    Page-level on purpose: an assembly PDF carries its own assembly sheet on
    page 1 and each member tube's sheet after it, so a first-page-only pass
    found 47 of the batch's 60 tubes and left the rest out of their binder.
    """
    try:
        doc = _open(path)
    except Exception:
        return []
    out = []
    try:
        for i in range(doc.page_count):
            names = []
            for w in doc[i].get_text("words"):
                t = w[4].strip().rstrip(",").upper()
                if PART_RE.match(t) and t not in names:
                    names.append(t)
            if len(names) >= 2:
                out.append((i, "assembly", names))
            elif len(names) == 1 and names[0] in tube_parts:
                out.append((i, "tube", names))
            else:
                out.append((i, "other", names))
    finally:
        doc.close()
    return out


def _copy_rank(path: Path):
    """Which COPY of a drawing to read first.

    The same drawing name appears several times in a batch - 46% of them do,
    measured over 60 batches on 2026-10-30 - and only one copy is kept. Two
    kinds of shadow had the app throwing the good one away:

      * a NUMERIC subfolder beside the drawing (`...\\<part>\\7000\\<part>.pdf`).
        That copy carries no readable part number, so `classify` calls it
        'other' and the tube ends up with "no individual drawing" although its
        real sheet is sitting right next to it. `7` sorts before a letter, so
        plain path order picked it every time. On batch 506 this is what put 14
        tubes outside every binder.
      * the REPEAT BATCHES copy of a part the order also carries itself. It is
        a previous job's print, so the order's own is the one to bind.

    Lower sorts first: the order's own folder before a repeat, a plain folder
    before a numeric one, then the shallower path.
    """
    s = str(path).upper()
    return (1 if "REPEAT" in s else 0,
            1 if path.parent.name.isdigit() else 0,
            len(path.parts),
            s)


def _readable(pages):
    """True when a copy actually names parts - a tube or an assembly sheet."""
    return any(kind in ("tube", "assembly") for _i, kind, _n in pages)


def survey(batch_path, tube_parts, log=None, cancel_event=None):
    """Classify every SHEET of every shop drawing in the batch, once.

    Returns [(path, page_index, kind, parts)]. One copy of each drawing NAME is
    used, chosen by `_copy_rank` and then checked: if the best-ranked copy
    names no parts at all but another copy of the same drawing does, the
    readable one is used instead. In the ordinary case that is still one
    `classify` per drawing.
    """
    by_stem = {}
    for p in sorted(Path(batch_path).rglob("*.pdf")):
        if "CAD-AND-SHOP-PRINTS" not in str(p).upper():
            continue
        by_stem.setdefault(p.stem.upper(), []).append(p)

    out, rescued, unreadable = [], [], []
    for n, stem in enumerate(sorted(by_stem)):
        if n % 32 == 0 and cancel_event is not None:
            sdk.raise_if_cancelled(cancel_event)
        copies = sorted(by_stem[stem], key=_copy_rank)
        chosen, pages = copies[0], classify(copies[0], tube_parts)
        if not _readable(pages):
            for alt in copies[1:]:
                alt_pages = classify(alt, tube_parts)
                if _readable(alt_pages):
                    rescued.append(stem)
                    chosen, pages = alt, alt_pages
                    break
            else:
                # only a TUBE going unread is worth saying out loud. Every
                # batch carries ~60 plate and rod sheets (`... PLT`, `... ROD`)
                # that name no tube and belong in no binder by design, and a
                # warning that fires on all of them teaches the reader to skip
                # warnings (506 printed 62 of them).
                if stem in tube_parts:
                    unreadable.append(stem)
        for page_i, kind, parts in pages:
            out.append((chosen, page_i, kind, parts))

    if log:
        kinds = {}
        for _p, _i, kind, _n in out:
            kinds[kind] = kinds.get(kind, 0) + 1
        log(f"Sheets surveyed: {kinds} from {len(by_stem)} drawing(s)")
        if rescued:
            log(f"{len(rescued)} drawing(s) read from a second copy because "
                f"the first names no parts: {', '.join(sorted(rescued)[:6])}"
                + (" ..." if len(rescued) > 6 else ""))
        if unreadable:
            log(f"WARNING: {len(unreadable)} drawing(s) have several copies "
                f"and NONE names a part - they go in no binder: "
                f"{', '.join(sorted(unreadable)[:6])}"
                + (" ..." if len(unreadable) > 6 else ""))
    return out


# ───────────────────────────────────────────────────────────── the stamping

STAMP_SIZE = 13
# where the order number is written by hand, as a fraction of the page: the
# clear band above the title block. Fallbacks run left then down, staying in
# the drawing's own white space rather than the notes band or the title block.
STAMP_SPOTS = ((0.58, 0.17), (0.58, 0.11), (0.40, 0.11), (0.40, 0.17),
               (0.58, 0.24), (0.40, 0.24), (0.14, 0.11))


def _stamp_spot(page, words, order, text=None):
    """The first of `STAMP_SPOTS` whose patch of page is still blank.

    Until v1.10.0 only SAW sheets were stamped, and on those the hand-stamp
    position is empty. Laser sheets put their detail view further left, so the
    fixed spot printed the order number across the Detail A geometry (batch
    508, `1.1` page 1).

    Blankness is read off the RENDERED pixels, not off `get_text` +
    `get_drawings`: every one of these sheets is drawn inside a border
    rectangle whose bounding box covers the whole page, so a bbox test calls
    all seven spots occupied and the stamp never moves.
    """
    rect = page.rect
    width = fitz.get_text_length(text or f"ORDER: {order}", fontname="hebo",
                                 fontsize=STAMP_SIZE)
    for fx, fy in STAMP_SPOTS:
        x, y = rect.width * fx, rect.height * fy
        # insert_text draws from the BASELINE, so the box sits above y
        box = fitz.Rect(x - 2, y - STAMP_SIZE - 2, x + width + 2, y + 4)
        if box.x1 > rect.width or box.y0 < 0:
            continue
        try:
            pix = page.get_pixmap(clip=box, dpi=36, colorspace=fitz.csGRAY)
        except Exception:
            return (x, y)
        if pix.samples and min(pix.samples) >= 250:      # nothing but paper
            return (x, y)
    return (rect.width * STAMP_SPOTS[0][0], rect.height * STAMP_SPOTS[0][1])


def _stamp_page(page, order):
    """Put `ORDER: <n>` on the sheet and highlight its saw cut dimension.

    The order number goes in the clear space above the title block - the same
    place it is written by hand. The saw cut dimension is found by its own
    "(SAW CUT)" label, so a sheet without one is simply left unhighlighted.
    """
    words = page.get_text("words")
    rect = page.rect
    if order:
        page.insert_text(_stamp_spot(page, words, order), f"ORDER: {order}",
                         fontsize=13, fontname="hebo", color=STAMP_COLOR)
    for i, w in enumerate(words):
        if w[4].strip().upper().lstrip("(") != "SAW":
            continue
        # "MUST GRIND BEVELS ON TUBE AFTER SAW OP." is note 2 on every sheet -
        # the notes band is the bottom of the page and is never a dimension
        if w[1] > rect.height * 0.86:
            continue
        box = fitz.Rect(w[:4])
        for nxt in words[i:i + 2]:                 # "(SAW" + "CUT)"
            if nxt[4].strip().upper().rstrip(")") in ("SAW", "CUT"):
                box |= fitz.Rect(nxt[:4])
        # the number this label belongs to sits just above or beside it
        best = None
        for v in words:
            if not re.match(r'^\(?\d+\.\d{2}\)?$', v[4].strip()):
                continue
            d = abs((v[0] + v[2]) / 2 - (w[0] + w[2]) / 2) + \
                abs((v[1] + v[3]) / 2 - (w[1] + w[3]) / 2)
            if d <= 70 and (best is None or d < best[0]):
                best = (d, fitz.Rect(v[:4]))
        if best is None:
            continue        # a "SAW" with no dimension beside it is prose
        box |= best[1]
        page.draw_rect(box + (-2, -2, 2, 2), color=None, fill=HIGHLIGHT,
                       overlay=False)


def _sheet_label(sheets):
    """`SHEET: 2.5`, or `SHEETS: 1.3, 2.3` when a drawing's problem tubes sit
    on more than one sheet of the cutting list."""
    sheets = [str(s) for s in sheets if s]
    if not sheets:
        return ""
    return f"SHEET{'S' if len(sheets) > 1 else ''}: {', '.join(sheets)}"


def _stamp_label(page, text):
    """Write `text` in the stamp's blue on the first blank spot of the sheet -
    the same spots, size and font as the ORDER stamp."""
    page.insert_text(_stamp_spot(page, None, None, text=text), text,
                     fontsize=STAMP_SIZE, fontname="hebo", color=STAMP_COLOR)


# ───────────────────────────────────────────────────────────── the binders

def _append(out_doc, sheet, order=None, stamp=False, label=None):
    """Append ONE sheet - (path, page_index) - optionally stamped with its
    order (and saw cut highlight), or with a plain `label`."""
    path, page_i = sheet
    src = _open(path)
    try:
        start = out_doc.page_count
        out_doc.insert_pdf(src, from_page=page_i, to_page=page_i)
    finally:
        src.close()
    if stamp:
        _stamp_page(out_doc[start], order)
    if label:
        _stamp_label(out_doc[start], label)
    return 1


def build(out_dir: Path, batch_no, materials, drawings, log):
    """Write the packet sets.

    Returns (written, no_sheet) - [(path, pages)] and the tubes that have no
    individual drawing anywhere in the batch, so a short binder is reported
    rather than silently short.
    """
    out_dir = Path(out_dir)
    sdk.ensure_dir(out_dir)
    written, no_sheet = [], []
    # every tube PART whose drawing made it into a binder, so the count at the
    # end can be checked against the batch's tube roster
    all_parts_bound = set()

    by_part = {}
    for _serial, entries in materials:
        for e in entries:
            by_part[e["part"]] = e
    tube_sheet, assembly_of = {}, {}
    for path, page_i, kind, parts in drawings:
        if kind == "tube" and parts:
            tube_sheet.setdefault(parts[0], (path, page_i))
        elif kind == "assembly":
            for name in parts:
                assembly_of.setdefault(name, (path, page_i))

    # 1 + 2 - one binder per source material. SAW and laser are built the SAME
    # way: Carrie, 2026-10-30 - "it's currently not pulling the assembly
    # drawings into the material binders for pallets 1-3 (it is working
    # correctly for saw tubes). can you please have it bind the tube laser
    # tubes the same as it does the saw tubes?". Until v1.10.0 the assembly
    # sheet and the order stamp were gated on `pallet == "SAW"`, because the
    # hand-built set we matched page for page only had saw packets in it.
    for serial, entries in materials:
        doc = fitz.open()
        used_assemblies = set()
        pages = 0
        try:
            # grouped by order, the way the hand-built packets read.
            # ONE PRINT PER PART MADE (Carrie, 2026-11-09, batch 511): the
            # same tube on two orders is two physical parts, so each order's
            # block carries its own stamped copy - assembly sheet included -
            # and a quantity above one binds that many copies of the tube
            # sheet. "WE NEED ONE FOR EVERY PART THAT WILL BE MADE."
            for e in sorted(entries, key=lambda e: (e["order"], e["part"])):
                asm = assembly_of.get(e["part"])
                if asm is not None and (asm, e["order"]) not in used_assemblies:
                    used_assemblies.add((asm, e["order"]))
                    pages += _append(doc, asm, e["order"], stamp=True)
                sheet = tube_sheet.get(e["part"])
                if sheet is None:
                    no_sheet.append(e)
                    continue
                for _copy in range(max(int(e.get("qty") or 1), 1)):
                    pages += _append(doc, sheet, e["order"], stamp=True)
                all_parts_bound.add(e["part"])
            if not pages:
                continue
            # every packet is named the way Carrie's hand-built set is,
            # saw and laser alike: `SAW.4_4.0 SQ X 0.375.pdf`, `2.1_4.0 SQ X
            # 0.25.pdf` (Anthony, 2026-10-27)
            name = (f"{entries[0]['packet']}_"
                    f"{_size_name(entries[0]['desc'])}.pdf")
            dest = out_dir / _safe(name)
            doc.save(sdk.long_path(dest), garbage=3, deflate=True)
            written.append((dest, pages))
            log(f"  {dest.name}  ({pages} pages)")
        finally:
            doc.close()

    # 3 - the drawings behind a flagged or blank length. Each page is stamped
    # with the cutting-list sheet its problem tube is on (Anthony, 2026-12-11:
    # "stamp the problem drawings with the name of the excel sheet they are
    # found on"), so the reader knows which sheet to fix without hunting. A
    # sheet is named after its packet (`_write_workbook`). One part can sit on
    # two sheets - a material split across pallets files each order on its
    # own pallet - and one assembly sheet can carry problem tubes from two
    # materials, so a page collects every sheet of every problem tube it was
    # bound for. Only the PROBLEM tubes count: a fine tube on the same
    # assembly sheet is not where the reader has to look.
    sheets_of = {}
    for _serial, entries in materials:
        for e in entries:
            names = sheets_of.setdefault(e["part"], [])
            if e.get("packet") and e["packet"] not in names:
                names.append(e["packet"])
    problems = [e for e in by_part.values()
                if e["review"] or e["length"] is None]
    if problems:
        doc = fitz.open()
        pages = 0
        bound_for = {}              # sheet -> the cutting-list sheets it needs
        try:
            for e in sorted(problems, key=lambda e: e["part"]):
                for src in (assembly_of.get(e["part"]),
                            tube_sheet.get(e["part"])):
                    if src is None:
                        continue
                    names = bound_for.setdefault(src, [])
                    for name in sheets_of.get(e["part"], []):
                        if name not in names:
                            names.append(name)
            for src, names in bound_for.items():
                pages += _append(doc, src, label=_sheet_label(names))
            if pages:
                dest = out_dir / "_Problem Drawings.pdf"
                doc.save(sdk.long_path(dest), garbage=3, deflate=True)
                written.append((dest, pages))
                log(f"  {dest.name}  ({pages} pages)")
        finally:
            doc.close()

    # `_Everything Else.pdf` lived here until v1.7.0 - a binder of every sheet
    # that was not an individual tube page, which on batch 506 was 206 pages
    # and 28MB nobody opened (Anthony, 2026-10-30). It was also the only
    # page-level net, so the accounting it did is now done by numbers instead:
    # `build` reports how many tube sheets it bound against how many the batch
    # has, and `no_sheet` names every tube that reached no binder.
    # Counted in PARTS, not in sheets. The batch holds more 'tube' sheets than
    # it has tubes - a repeat order carries the same drawing again - and only
    # the first copy of each part is bound, so a sheet count reads as a gap
    # that is not there (506: 49 bound of 71 sheets, but of 63 tubes).
    bound = len(all_parts_bound)
    total = len({e["part"] for _s, entries in materials for e in entries})
    short = total - bound - len({e["part"] for e in no_sheet})
    log(f"Tube drawings bound: {bound} of the batch's {total} tubes"
        + (f", {len({e['part'] for e in no_sheet})} with no sheet of their own"
           if no_sheet else ""))
    if short:
        log(f"WARNING: {short} tube(s) reached no binder and are not on the "
            f"no-drawing list either - that should not be possible, so treat "
            f"the binders as incomplete and say so")

    if no_sheet:
        # a bare list here would repeat what `_diagnose_no_sheet` prints next,
        # with less in it - it names each one AND says whether the part number
        # looks wrong or the print is simply absent
        log(f"{len(no_sheet)} tube(s) have no individual drawing, so they are "
            f"not in a binder")
    return written, no_sheet


def _safe(name):
    """A file name Windows will accept."""
    return re.sub(r'[<>:"/\\|?*]', "-", name).strip()
