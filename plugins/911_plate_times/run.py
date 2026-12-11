"""
911 Plate Times Plugin for TechDeck
===================================

Plate cut times from nest packages alone, for customers who send no EB batch
list. Pick a folder; every nest package under it is read and the times land in a
workbook with the same columns as 911 SSPO Award Review.

One row per line of a package's SUMMARY OF NEST page. What only a batch list
knows (due dates, scope of work, planner code, ...) is left empty.

The time rule, the packet reader and the sheet writers are 911 SSPO Award
Review's own, borrowed through sdk.load_sibling, so the two apps can never
disagree about a nest.
"""

from __future__ import annotations

import datetime
import os
import re
from pathlib import Path

# SDK bootstrap (works in-process and for standalone CLI testing).
try:
    from techdeck.core import plugin_sdk as sdk
except ModuleNotFoundError:
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
    from techdeck.core import plugin_sdk as sdk

import fitz  # PyMuPDF
from openpyxl import Workbook

VERSION = "1.0.0"

# The batch list's columns, in its own order and under the names Award Review
# shows. Planning's pivots go by column POSITION, so the empty ones stay.
BATCH_COLS = [
    "Work Order", "DYPN", "Assembly", "PPN Quantity", "Source Material",
    "Description", "Material Amount (Total)", "DYPN QTY", "Nest Pkg Nbr",
    "Nuclear", "Hull Integrity Y/N", "Level", "Subsafe Y/N", "Fly by Wire Y/N",
    "DSS-SOC Y/N", "NOFORN Y/N", "Planner Code", "WO Status", "WO Start Date",
    "WO Due Date", "WO Target Hours", "Activity Start", "Activity Close",
    "WAFF", "Document No", "Rem Used", "Rem Created", "Requirement Status",
    "Doc Location", "Trade Instruction", "SCOPE OF WORK",
]

# '5HABBX' over 'SUMMARY OF NEST N5HABBXS': the short form is the number
# everybody uses, and the one EB's batch lists carry.
_NEST_RE = re.compile(r"([A-Z0-9]+)\s*\n\s*SUMMARY OF NEST\s+[A-Z0-9]+", re.I)


# ── finding the packages ────────────────────────────────────────────────────

def _pdfs_under(root: Path, cancel_event=None, closed=None):
    """Every PDF under `root`. Each folder is opened through sdk.long_path: a
    plain walk quietly skips a folder past Windows' 260-character cap, and a
    skipped package is a total that comes out too low.

    A subfolder that will not open (no access, a broken cloud folder) goes on
    `closed` so the run can say so; the picked folder itself is an error."""
    def stop(error):
        raise error

    stack = [root]
    while stack:
        sdk.raise_if_cancelled(cancel_event)
        folder = stack.pop()
        try:
            _top, dirs, files = next(
                os.walk(sdk.long_path(folder), onerror=stop))
        except OSError as e:
            if folder == root:
                raise sdk.UserFacingError(
                    f"The folder '{root.name}' could not be opened ({e}).",
                    "Check that you can open it in File Explorer, then run "
                    "again.")
            if closed is not None:
                closed.append(folder)
            continue
        stack += [folder / d for d in dirs]
        yield from (folder / f for f in files if f.lower().endswith(".pdf"))


_WORDS = re.compile(r"[\s_]+")


def _named_like_a_package(pdf: Path) -> bool:
    """'nest' or 'package' in the file or folder name, or a nest number in
    the file name ('N5HABBXS rev.pdf')."""
    names = (pdf.stem.lower(), pdf.parent.name.lower())
    return (any(w in n for n in names for w in ("nest", "package"))
            or any(sdk.is_nest_id(t) for t in _WORDS.split(pdf.stem)))


def _is_retired(pdf: Path, root: Path) -> bool:
    """Marked OBSOLETE, or put away in an archive folder."""
    rel = [p.lower() for p in pdf.relative_to(root).parts]
    return "archive" in rel or any("obsolete" in p for p in rel)


# ── reading one package ─────────────────────────────────────────────────────

def _is_front_page(text: str) -> bool:
    lines = {ln.strip().upper() for ln in text.splitlines()}
    return {"PACKAGE NUMBER", "ORDERS", "PIECES"} <= lines


def nest_lines(pages, wo_re):
    """(nest, [(part, qty, work order), ...]) off the SUMMARY OF NEST page(s)."""
    nest, parts = None, []
    for text in pages:
        m = _NEST_RE.search(text)
        if not m:
            continue
        nest = nest or m.group(1).upper()
        lines = [ln.strip() for ln in text.splitlines()]
        for ref, part, qty, wo in zip(lines, lines[1:], lines[2:], lines[3:]):
            if ref.isdigit() and part and qty.isdigit() and wo_re.fullmatch(wo):
                parts.append((part, int(qty), wo.upper()))
    return nest, parts


def read_packages(pdf: Path, award, log=None) -> list[dict]:
    """The nest packages in one PDF. Usually one; people do combine them."""
    sdk.ensure_local(pdf, log=log)
    with fitz.open(sdk.long_path(pdf)) as doc:
        pages = [p.get_text() for p in doc]
        starts = [i for i, t in enumerate(pages) if _is_front_page(t)]
        words = {i: doc[i].get_text("words") for i in starts}
    found = []
    for n, (start, end) in enumerate(zip(starts, starts[1:] + [len(pages)])):
        chunk = pages[start:end]
        data = award.parse_nest_pages(chunk, words[start])
        nest, parts = nest_lines(chunk, award.WO_RE)
        # No nest number found: name it after the file. Two packages of one
        # file must not share that name, or one is dropped as a copy.
        stand_in = pdf.stem if len(starts) == 1 else (
            f"{pdf.stem} ({n + 1} of {len(starts)})")
        found.append({"nest": nest or stand_in, "parts": parts, "data": data,
                      "pdf": pdf})
    return found


def _is_shape(data: dict) -> bool:
    return bool(data["batch_lengths"] or data["mat_size"])


# ── the same nest, saved more than once ─────────────────────────────────────

def _cuts(pkg: dict):
    """What the time depends on."""
    return pkg["data"]["thickness"], pkg["data"]["pieces"], sorted(pkg["parts"])


def one_of_each(packages: list[dict], log) -> list[dict]:
    """One package per nest. Job folders keep extra copies (move tickets taken
    out, 'Rev 1', a production folder); counting each would double the time.
    The newest file wins, and a copy that disagrees with it is flagged."""
    by_nest = {}
    for pkg in packages:
        by_nest.setdefault(pkg["nest"], []).append(pkg)
    kept = []
    for nest, copies in by_nest.items():
        copies.sort(key=lambda p: os.stat(sdk.long_path(p["pdf"])).st_mtime,
                    reverse=True)
        best = copies[0]
        best["flags"] = []
        if len(copies) > 1:
            log(f"  {nest}: {len(copies)} copies, counted once "
                f"({best['pdf'].name})")
        if any(_cuts(c) != _cuts(best) for c in copies[1:]):
            best["flags"].append("copies of this package disagree - used the newest")
            log(f"  CHECK {nest}: its copies do not match. Used the newest.")
        kept.append(best)
    return kept


# ── the rows ────────────────────────────────────────────────────────────────

def job_name(pdf: Path, root: Path, nest: str) -> str:
    """The job folder a package belongs to: the one that holds the nest's own
    folder, or else the first folder under the one that was picked."""
    folders = pdf.relative_to(root).parts[:-1]
    for i, name in enumerate(folders):
        if nest in name.upper():
            return folders[i - 1] if i else root.name
    return folders[0] if folders else root.name


def build_rows(pkg: dict, job: str, award) -> list[dict]:
    """One workbook row per line of the package's SUMMARY OF NEST."""
    data, parts, flags = pkg["data"], pkg["parts"], list(pkg["flags"])
    shape = _is_shape(data)
    thickness = None if shape else data["thickness"]
    if shape:
        flags.append("not a plate - no plate time")
    elif thickness is None:
        flags.append("no thickness")
    if not parts and data["pieces"] is None:
        thickness = None                     # nothing to time
        parts = [(None, None, None)]
        flags.append("no parts list and no piece count - no time")
    elif not parts:
        parts = [(None, data["pieces"], None)]
        flags.append("no parts list - piece count is from the front page")
    elif data["pieces"] not in (None, sum(q for _p, q, _w in parts)):
        flags.append(f"front page says {data['pieces']} pieces")

    rows = []
    for part, qty, wo in parts:
        row = {
            "Order": job, "Work Order": wo, "DYPN": part, "PPN Quantity": qty,
            "Source Material": data["source_code"], "Nest Pkg Nbr": pkg["nest"],
            "Process": data["process"], "Thickness (in)": thickness,
            "Stock L": data["stock_l"], "Stock W": data["stock_w"],
            "Mil Spec": data["mil_spec"],
            "Material": data["mt_material"] or data["material"],
            "EB Machine": data["machine"], "EB Fuel": data["fuel"],
        }
        notes = list(flags)
        timed = award.plate_time_cells(thickness, qty)
        if timed:
            cells, note = timed
            row.update(cells)
            if note:
                notes.append(note)
        row["Flags"] = "; ".join(notes)
        rows.append(row)
    return rows


def forecast_line(pkg: dict, job: str, award) -> dict:
    data = pkg["data"]
    source = data["source_code"]
    lengths = data["batch_lengths"]
    return {"order": job, "nest": pkg["nest"],
            "source": int(source) if source and source.isdigit() else source,
            "pieces": data["pieces"], "orders": data["orders"],
            "ft": award.shape_feet_required(lengths) if lengths else None}


def write_workbook(out_path, headers, plates, rest, forecast, award, log):
    """Award Review's workbook without its Analysis sheet: that one reports on
    part drawings and bevels, and nothing here has looked at either."""
    wb = Workbook()
    wb.remove(wb.active)
    sheets = [(name, rows) for name, rows in
              (("Plates", plates), ("Non-Plates", rest)) if rows]
    for name, rows in sheets:
        award.write_data_table(wb.create_sheet(name), headers, rows)
    award.write_working_forecast_sheet(wb, forecast, log)
    sdk.save_workbook(wb, out_path)
    return [(name, len(rows)) for name, rows in sheets]


# ── run ─────────────────────────────────────────────────────────────────────

def run(params: dict, progress_callback, cancel_event):
    log = params.get("log", print)
    settings = params.get("settings", {}) or {}
    award = sdk.load_sibling("911_sspo_award_review", __file__)

    log(f"911 Plate Times v{VERSION}")
    start = next((str(r.parent) for r in sdk.pilot_program_roots()
                  if sdk.exists(r)), "")
    picked = sdk.request_directory(
        params, "Select the folder with the nest packages", start)
    if cancel_event.is_set():
        return
    if not picked:
        log("No folder picked. Nothing was run.")
        cancel_event.set()
        return
    root = Path(picked)
    log(f"Folder: {root}")

    pdfs, retired, closed = [], [], []
    for pdf in _pdfs_under(root, cancel_event, closed):
        (retired if _is_retired(pdf, root) else pdfs).append(pdf)
    for folder in closed:
        log(f"  Could not open folder {folder.name} - anything in it is not "
            f"counted")
    for pdf in retired:
        if _named_like_a_package(pdf):
            log(f"  Skipped (obsolete or archived): {pdf.name}")
    likely = sorted(p for p in pdfs if _named_like_a_package(p))
    others = sorted(set(pdfs) - set(likely))

    packages, unreadable = [], []
    # A job folder is mostly part drawings, often still in the cloud. Only go
    # through those when nothing that is named like a package is one.
    for batch in (likely, others):
        if packages:
            break
        prefetch = sdk.prefetch_paths(batch, cancel_event=cancel_event)
        try:
            for i, pdf in enumerate(batch):
                sdk.raise_if_cancelled(cancel_event)
                try:
                    packages += read_packages(pdf, award, log)
                except sdk.UserFacingError:
                    raise
                except Exception as e:
                    unreadable.append(pdf)
                    log(f"  Could not read {pdf.name}: {e}")
                progress_callback(5 + int(75 * (i + 1) / len(batch)))
        finally:
            prefetch.stop()     # a Cancel must not leave it downloading

    if not packages:
        raise sdk.UserFacingError(
            f"There are no nest packages in '{root.name}'.",
            "Pick the job folder that holds the nest package PDFs, then run "
            "again.")

    rows, forecast = [], []
    for pkg in one_of_each(packages, log):
        listed = sum(q for _p, q, _w in pkg["parts"])
        if pkg["parts"] and pkg["data"]["pieces"] not in (None, listed):
            log(f"  CHECK {pkg['nest']}: its parts list adds up to {listed} "
                f"pieces, the front page says {pkg['data']['pieces']}.")
        job = job_name(pkg["pdf"], root, pkg["nest"])
        rows += build_rows(pkg, job, award)
        forecast.append(forecast_line(pkg, job, award))
    rows.sort(key=lambda r: (r["Order"], r["Nest Pkg Nbr"]))
    forecast.sort(key=lambda f: (f["order"], f["nest"]))
    plates = [r for r in rows if r.get(award.EST_COL) is not None]
    rest = [r for r in rows if r.get(award.EST_COL) is None]

    headers = ["Order"] + BATCH_COLS
    headers += [c for c in award.GENERATED_COLS if c not in headers]
    folder = Path(settings.get("output_dir", "").strip() or root)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d")
    out_path = folder / f"911 PLATE TIMES - {root.name} - {stamp}.xlsx"
    sheets = write_workbook(out_path, headers, plates, rest, forecast, award, log)
    progress_callback(90)
    if not award.add_real_pivots(out_path, headers, sheets, log):
        award.add_static_pivots(out_path, plates, rest, log)
    progress_callback(100)

    hours = sum(r[award.EST_COL] for r in plates)
    log(f"\nPlate cut time: {hours:.2f} hours "
        f"({len({r['Nest Pkg Nbr'] for r in plates})} nests, "
        f"{sum(r['PPN Quantity'] for r in plates)} pieces)")
    if rest:
        log("No time for: " + ", ".join(sorted({r["Nest Pkg Nbr"] for r in rest}))
            + " (see the Non-Plates sheet)")
    if unreadable or closed:
        missed = [p.name for p in unreadable] + [
            f"folder {f.name}" for f in closed]
        sdk.set_run_outcome(
            params, sdk.RUN_OUTCOME_WARNING,
            f"{len(missed)} PDF(s) or folder(s) could not be read, so their "
            f"time may be missing: " + ", ".join(missed))
    sdk.link_output(params, "Open the plate times", out_path, prefix="[EXCEL]")


if __name__ == "__main__":
    import threading
    run({"log": print}, lambda p: None, threading.Event())
