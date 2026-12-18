"""
TechDeck Plugin SDK
===================
Shared helpers for plugins. Plugins run inside the TechDeck process (or the
frozen exe, which bundles the techdeck package), so they can import this
module directly:

    from techdeck.core import plugin_sdk as sdk

For standalone CLI testing (`python plugins/foo/run.py`), the repo root may
not be on sys.path. Use this bootstrap at the top of a plugin so both modes
work:

    try:
        from techdeck.core import plugin_sdk as sdk
    except ModuleNotFoundError:
        import sys, pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
        from techdeck.core import plugin_sdk as sdk

This module is the single source of truth for things every plugin used to
reimplement: locating the OneDrive "Pilot Program" roots, parsing a batch
number, finding a batch folder, Excel header lookups, and PDF merge/save.
Fix a bug here once instead of in eight copies.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Iterable, NamedTuple, Optional


# ─────────────────────────────────────────────────────────────────────────────
# User-facing errors
#
# A failure the USER can fix (a file left open in Excel, a cloud file that
# won't download, an empty/wrong folder) — NOT a code bug. Raising this instead
# of a bare Exception lets the console print a clean "here's the problem, here's
# the fix" in plain English across every plugin, instead of a raw traceback or a
# cryptic errno. Raise via a factory (locked_file_error, ...) or directly:
#
#     raise UserFacingError("The folder has no DXF files in it.",
#                           "Pick the folder that holds the part files.")
# ─────────────────────────────────────────────────────────────────────────────

class UserFacingError(RuntimeError):
    """An error with a plain-language `problem` + `fix` for the user."""

    def __init__(self, problem: str, fix: str = "", *, detail: str = ""):
        self.problem = " ".join(str(problem).split())
        self.fix = " ".join(str(fix).split())
        self.detail = str(detail).strip()  # e.g. the full file path (for logs)
        msg = self.problem + (f"  Fix: {self.fix}" if self.fix else "")
        super().__init__(msg)


def as_user_facing(exc: BaseException) -> "UserFacingError | None":
    """Map an exception to a UserFacingError when it's a KNOWN user-caused
    failure, else None. This is the executor's safety net so every app shows a
    clean message, not a traceback.

    Walks the exception chain (`__cause__`/`__context__`): a plugin that catches
    a UserFacingError and re-raises `RuntimeError(f"...: {e}")` still surfaces
    cleanly, and a raw share-lock (Errno 13) from an un-converted read site is
    recognized too (open()/copy set exc.filename)."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, UserFacingError):
            return cur
        if _is_share_lock(cur):
            fn = getattr(cur, "filename", None)
            if fn:
                return locked_file_error(fn, cur)
            return UserFacingError(
                "A file TechDeck needs is open in another program (usually Excel).",
                "Close any open batch or pricing files, then run again.",
            )
        cur = cur.__cause__ or cur.__context__
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Cooperative cancellation
#
# The executor sets a threading.Event (run()'s 3rd arg) when the user hits
# Cancel; it CANNOT interrupt a running plugin, so plugins must poll it. Call
# raise_if_cancelled(cancel_event) inside any loop that can run for a while
# (over files, PDFs, DXFs, rows, nests, ...) and Cancel responds promptly
# instead of waiting for the whole batch to finish. The executor maps
# PluginCancelled to a clean CANCELLED status (not an error).
# ─────────────────────────────────────────────────────────────────────────────

class PluginCancelled(BaseException):
    """Raised by raise_if_cancelled() when the user cancels a run. Caught by the
    executor and reported as CANCELLED, never ERROR.

    Subclasses BaseException (like KeyboardInterrupt), NOT Exception, so a
    plugin's own `try/except Exception` around per-file work (used to skip a bad
    file and continue) can never accidentally swallow a cancel."""


def cancelled(cancel_event) -> bool:
    """True if the run has been cancelled. Tolerates cancel_event=None (a plugin
    run standalone / in tests), returning False."""
    return bool(cancel_event is not None and cancel_event.is_set())


def raise_if_cancelled(cancel_event) -> None:
    """Bail out of a long operation the instant the user cancels. Call once per
    iteration of any loop that can run a while (over files/PDFs/DXFs/rows/nests).
    Cheap — a plain flag read — so per-item calls are fine. Raises
    PluginCancelled, which the executor turns into a clean CANCELLED."""
    if cancelled(cancel_event):
        raise PluginCancelled()


# ─────────────────────────────────────────────────────────────────────────────
# OneDrive / Pilot Program root resolution
#
# Every machine syncs the same SharePoint library, but the local cache path
# differs by how OneDrive named the folder. We check every known base so a
# plugin never has to make the user type a directory.
# ─────────────────────────────────────────────────────────────────────────────

_PILOT_REL = (
    "Communication site - Electric Boat ASA Docs",
    "Pilot Program",
)


def pilot_program_roots() -> list[Path]:
    """Candidate 'Pilot Program' directories, in priority order, de-duplicated.

    The fixed, known layouts come first and are NOT existence-checked (callers
    like 911 Setup use [0] as the default for error messages). After those,
    DISCOVERED layouts are appended — globbed from disk, so they exist — to
    cover machines where OneDrive named things differently. Colleagues' fresh
    installs hit exactly this (v0.8.6.1): their sync base wasn't one of the
    two hardcoded names, so every batch app failed to locate the root until
    the directory was set manually per app. Discovery covers:

    * any tenant display-name variant: ``~\\<Tenant>\\<site>\\Pilot Program``
    * a personal-OneDrive folder with any tenant suffix: ``~\\OneDrive - *``
    * "Add shortcut to My files" layouts, where the site folder — or the
      'Pilot Program' folder itself — sits inside the personal OneDrive
    * a OneDrive relocated off the user profile (siblings of ``%OneDrive%``)
    * the parent of any manually-set per-app directory override saved in
      Settings > Apps (a user-confirmed location outranks globbed guesses)
    """
    home = Path.home()
    site, pilot = _PILOT_REL
    od = os.environ.get("ONEDRIVE") or os.environ.get("OneDrive")

    out: list[Path] = []
    seen: set[str] = set()

    def add(root: Path) -> None:
        key = str(root).casefold()
        if key not in seen:
            seen.add(key)
            out.append(root)

    # Known fixed layouts — keep these first so machines that work today keep
    # resolving to the exact same path.
    add(home / "American Steel & Alum" / site / pilot)
    add(home / "OneDrive - American Steel & Alum" / site / pilot)
    if od:
        add(Path(od) / site / pilot)

    # Roots derived from saved per-app directory overrides. On a machine
    # where auto-detect failed, the user manually set some app's 922/911
    # folder in Settings > Apps — that override is ground truth for where the
    # library lives, so every other consumer (all batch apps, the feedback
    # writer) should benefit from it too. Those overrides point at a package
    # root directly under Pilot Program, so the override's PARENT is the
    # Pilot Program root. Keys with other semantics (pdf_directory,
    # output_dir, ...) are deliberately not consulted.
    try:
        from techdeck.core.settings import SettingsManager
        _ROOT_OVERRIDE_KEYS = ("base_path", "base_directory", "qtdr_922_root",
                               "qtdr_911_root", "qtdr_base_path", "forecast_dir")
        per_plugin_settings = SettingsManager().data.get("plugin_settings", {})
        for plugin_conf in per_plugin_settings.values():
            if not isinstance(plugin_conf, dict):
                continue
            for key in _ROOT_OVERRIDE_KEYS:
                raw = str(plugin_conf.get(key) or "").strip()
                if not raw:
                    continue
                parent = Path(raw).expanduser().parent
                if parent.is_dir():
                    add(parent)
    except Exception:
        # Settings must never break root resolution (e.g. plugin_sdk used
        # standalone in CLI testing outside the app).
        pass

    # Discovered layouts. Globs are shallow with fixed tails (no ** walks —
    # cheap even on OneDrive). Discovery must never break resolution, so any
    # filesystem oddity just skips it.
    try:
        containers = [home]
        if od:
            od_parent = Path(od).parent
            if str(od_parent).casefold() != str(home).casefold():
                containers.append(od_parent)
        for container in containers:
            # Any tenant-named sync root (also catches the site folder synced
            # inside a personal 'OneDrive - <tenant>' folder).
            for hit in container.glob(f"*/{site}/{pilot}"):
                if hit.is_dir():
                    add(hit)
        # 'Pilot Program' shortcut sitting directly inside a personal OneDrive
        # ("Add shortcut to My files" on the Pilot Program folder itself).
        personals = list(home.glob("OneDrive - *"))
        if od:
            personals.append(Path(od))
        for base in personals:
            for hit in base.glob(pilot):
                if hit.is_dir():
                    add(hit)
    except OSError:
        pass

    return out


def resolve_under_pilot_program(*parts: str) -> Optional[Path]:
    """Return the first existing '<pilot program root>/<parts...>' across all
    candidate roots, or None if none exist."""
    for root in pilot_program_roots():
        candidate = root.joinpath(*parts)
        if candidate.exists():
            return candidate
    return None


def library_roots(library_tail: str) -> list[Path]:
    """All EXISTING on-disk roots of a SharePoint QTDR library, regardless of how
    OneDrive synced it, de-duplicated. ``library_tail`` is the canonical library
    folder name, e.g. ``"922 QTDR Production Packages"``.

    pilot_program_roots() only covers the WHOLE-SITE sync layout
    (``<site>/Pilot Program/<library>``). But a colleague can instead sync a
    single document library directly, which OneDrive names ``<site> - <library>``
    (e.g. ``Communication site - 922 QTDR Production Packages``) with NO
    'Pilot Program' parent — so the canonical-name lookup misses it, and any
    consumer without a manual override (notably the feedback writer) can't find
    files in it. This covers both layouts plus saved per-app overrides."""
    out: list[Path] = []
    seen: set[str] = set()
    tail_cf = library_tail.casefold()

    def add(p: Path) -> None:
        try:
            if not p.is_dir():
                return
        except OSError:
            return
        key = str(p).casefold()
        if key not in seen:
            seen.add(key)
            out.append(p)

    # 1) Saved per-app base_path overrides whose folder IS this library (the
    #    override value itself is the library root — covers the 'Communication
    #    site - <library>' direct-sync naming a user pointed an app at).
    try:
        from techdeck.core.settings import SettingsManager
        per_plugin = SettingsManager().data.get("plugin_settings", {})
        for conf in per_plugin.values():
            if not isinstance(conf, dict):
                continue
            for key in ("base_path", "base_directory"):
                raw = str(conf.get(key) or "").strip()
                if raw and Path(raw).name.casefold().endswith(tail_cf):
                    add(Path(raw).expanduser())
    except Exception:
        pass

    # 2) Whole-site sync: <pilot program root>/<library>.
    for root in pilot_program_roots():
        add(root / library_tail)

    # 3) Direct single-library sync: '<site> - <library>' under the home dir, a
    #    tenant sync folder, or a personal 'OneDrive - <tenant>'. Shallow globs
    #    with a fixed tail (no ** walks), so cheap even on OneDrive.
    home = Path.home()
    od = os.environ.get("ONEDRIVE") or os.environ.get("OneDrive")
    containers = [home, *home.glob("OneDrive - *")]
    if od:
        containers += [Path(od), Path(od).parent]
    try:
        for container in containers:
            for hit in container.glob(f"*{library_tail}"):      # <container>/<site> - <library>
                add(hit)
            for hit in container.glob(f"*/*{library_tail}"):    # <container>/<tenant>/<site> - <library>
                add(hit)
    except OSError:
        pass

    return out


def _resolve_root(override: str, *parts: str) -> Optional[Path]:
    """Shared override-or-autodiscover logic. A non-empty override always wins
    (returned even if it doesn't exist, so the caller can show a precise
    error). Otherwise auto-discover under the Pilot Program roots, and — for a
    single-segment library — fall back to library_roots() so a directly-synced
    'Communication site - <library>' is found even without a manual override."""
    if override and override.strip():
        return Path(override.strip()).expanduser()
    hit = resolve_under_pilot_program(*parts)
    if hit is not None:
        return hit
    if len(parts) == 1:                       # single library folder
        roots = library_roots(parts[0])
        if roots:
            return roots[0]
    return None


# The 922 test sandbox (tools/devkit/sandbox_922.py). When this env var names a
# folder, every 922 app treats it as the whole 922 root - batch lookups, the
# 922 MPL, the quote, "1 - Completed" - so a test batch can never reach a real
# file, and post_webhook refuses to send. Dev runs only: a frozen build ignores
# it. It beats a saved Settings override on purpose (a stale base_path pointing
# at the real root must not leak the sandbox out).
SANDBOX_922_ENV = "TECHDECK_SANDBOX_922_ROOT"


def sandbox_922_root() -> Optional[Path]:
    """The active 922 sandbox root, or None outside a sandbox dev run."""
    if getattr(sys, "frozen", False):
        return None
    raw = (os.environ.get(SANDBOX_922_ENV) or "").strip()
    return Path(raw) if raw else None


def resolve_922_root(override: str = "") -> Optional[Path]:
    """'922 QTDR Production Packages' root (the sandbox root when one is on)."""
    sandbox = sandbox_922_root()
    if sandbox is not None:
        return sandbox
    return _resolve_root(override, "922 QTDR Production Packages")


def resolve_911_qtdr_root(override: str = "") -> Optional[Path]:
    """'911 QTDR' root."""
    return _resolve_root(override, "911 QTDR")


def resolve_forecast_dir(override: str = "") -> Optional[Path]:
    """'Forecast and Inventory Reports' root."""
    return _resolve_root(override, "Forecast and Inventory Reports")


# The 922 planning schedule workbook. Renamed "EB 922 Schedule.xlsx" ->
# "GDEB Schedule.xlsx" on 2026-09-01; the legacy name is still tried so a
# machine whose OneDrive has not caught up (or an older archived copy) keeps
# working. Names are tried IN ORDER, first hit wins.
SCHEDULE_DIR_REL = ("922 QTDR Production Packages", "2 - Planning")
SCHEDULE_FILENAMES = ("GDEB Schedule.xlsx", "EB 922 Schedule.xlsx")


def resolve_922_schedule(override: str = "") -> Optional[Path]:
    """The 922 planning schedule workbook ('GDEB Schedule.xlsx').

    Resolution order:
      1) A settings override that EXISTS wins outright.
      2) An override that no longer exists (e.g. a path saved before the
         2026-09-01 rename) is retried with each known filename in the SAME
         folder, so a stale setting self-heals instead of the app reporting
         "not found" to every user who ever set it.
      3) Otherwise discover it under whichever Pilot Program root this machine
         has, trying the current name before the legacy one.

    Returns None if nothing exists. Never matches a "... copy.xlsx" sibling:
    the filenames are matched exactly, never globbed.
    """
    override = (override or "").strip()
    if override:
        p = Path(override).expanduser()
        if exists(p):
            return p
        for name in SCHEDULE_FILENAMES:                 # stale name, same folder
            alt = p.parent / name
            if exists(alt):
                return alt
    for root in pilot_program_roots():
        for name in SCHEDULE_FILENAMES:
            p = Path(root).joinpath(*SCHEDULE_DIR_REL, name)
            if exists(p):
                return p
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Batch number parsing / batch folder location
# ─────────────────────────────────────────────────────────────────────────────

# Accepts "473", "Batch 473", "PO 473", "PO #473", "#473" (case-insensitive).
_BATCH_INPUT_RE = re.compile(
    r'^(?:(?:batch|po)\s+#?\s*|#\s*)([0-9]+)$', re.IGNORECASE
)


def parse_922_batch(raw: str) -> Optional[str]:
    """Parse a 922 batch number (digits) from free-form input.

    Returns the digit string, or None if nothing usable was entered.
    """
    if raw is None:
        return None
    raw = raw.strip()
    m = _BATCH_INPUT_RE.match(raw)
    if m:
        return m.group(1)
    if re.match(r'^[0-9]+$', raw):
        return raw
    return None


def normalize_911_batch(raw: str) -> str:
    """911 batches are alphanumeric (e.g. 'V060', 'S045'). Just trim + upcase."""
    return (raw or "").strip().upper()


# Hard Rule 3: THE nest-id shape. Legacy numeric nests ([PS]?\d{3,}) plus
# alphanumeric IDs like 5CDAVW (4-8 chars, must contain a digit so footer
# text like "TOTALS" is rejected; first seen GX030, May 2026). This is the
# single home — plugins alias it (`_NEST_RE = sdk.NEST_ID_RE`), never
# re-type it: the pattern has been revised once already (the alphanumeric
# branch), and the next revision must not need six separate edits.
NEST_ID_RE = re.compile(
    r"^(?:[PS]?\d{3,}|(?=[A-Z0-9]*\d)[A-Z0-9]{4,8})$", re.IGNORECASE)


def is_nest_id(text) -> bool:
    """True when `text` is nest-id shaped per Hard Rule 3 (trimmed first)."""
    return bool(NEST_ID_RE.match(str(text or "").strip()))


# THE DYPN (EB part number) shape -- single home, same contract as NEST_ID_RE:
# plugins alias it (`_DYPN_RE = sdk.DYPN_ID_RE`) and never re-type it.
#
# Graded on the DYPN column of all 105 live 911 BATCH LISTs (5,415 values,
# 2026-10-19). The shapes in the wild:
#
#   H4139818-97        base: optional 1-3 letter prefix, 5+ digits, -digits
#   H4524555-12M       trailing letter suffix  <- the reported miss: Baked
#                      Beans read "DYPN cell not found - used file name" on
#                      every -NNM part (V103 504123 H4524555-12M, 10/19)
#   H7376008-P001E     letter inside the segment after the dash
#   H6761001-15-10A    more than one dash segment
#   H7212563H352-13    a letter+digits group inside the stem
#
# 4,115 of those values matched the old `^[A-Z]{0,3}\d{4,}-\d{1,4}$`; this
# matches 4,833. The rest are plate material codes that live in the same
# column on L/P/3X batches (EB218001124CP12) and are deliberately NOT DYPNs.
# The 5-digit minimum is load-bearing: `\d{4,}` also matches an ISO date
# ("2026-10-20"), and these patterns are used to pick a part number out of
# arbitrary spreadsheet cells.
DYPN_ID_RE = re.compile(
    r"^[A-Z]{0,3}\d{5,}(?:[A-Z]\d{2,4})?(?:-[A-Z]{0,2}\d{1,4})+[A-Z]?$",
    re.IGNORECASE)


def is_dypn(text) -> bool:
    """True when `text` is DYPN shaped (trimmed first)."""
    return bool(DYPN_ID_RE.match(str(text or "").strip()))


# DXF object coordinate systems (OCS) -- single home for every DXF reader.
#
# ARC, CIRCLE, LWPOLYLINE and 2D POLYLINE store their numbers in the entity's
# OWN coordinate system, set by its extrusion vector (group codes 210/220/230,
# default 0,0,1). A flat part exported "seen from below" carries (0,0,-1): its
# X is mirrored and its arcs run the other way. Readers that ignored this put
# arcs on the wrong side of the part -- EB's 902 flat patterns (2026-12-18):
# 157 of 286 arcs/circles in batch 5002 were mirrored, so 23 of 39 outlines
# never closed and every hole position on those parts was wrong. LINE and
# POINT are always world coordinates and never go through these helpers.
# Gate: tests/plugins/test_dxf_ocs.py (every DXF reader in plugins/).

def dxf_ocs_sign(nx=0.0, ny=0.0, nz=1.0) -> int:
    """Which way a 2D DXF entity faces, from its raw 210/220/230 values.

    +1 = (0,0,1): the numbers are world plan-view coordinates as written.
    -1 = (0,0,-1): mirrored -- run them through dxf_ocs_arc / dxf_ocs_vertex.
     0 = tilted (or unreadable): not a flat plan-view entity; skip it and
         report it, never draw it as if it were flat.
    Missing codes take the DXF defaults (0, 0, 1).
    """
    try:
        nx, ny, nz = float(nx), float(ny), float(nz)
    except (TypeError, ValueError):
        return 0
    length = (nx * nx + ny * ny + nz * nz) ** 0.5
    if length < 1e-12 or abs(nz) / length < 1.0 - 1e-9:
        return 0
    return 1 if nz > 0 else -1


def dxf_ocs_arc(cx, cy, start_deg, end_deg, sign):
    """An ARC/CIRCLE center + CCW start/end angles (degrees, as in the file),
    between its OCS and the world plan view. `sign` = dxf_ocs_sign(...).

    The mirror is its own inverse: pass world values back through with the
    same sign to get the numbers to write INTO the file (a patching writer
    must, or it writes world angles onto a mirrored arc). A CIRCLE has no
    angles -- pass 0, 360 and use the center.
    """
    if sign >= 0:
        return cx, cy, start_deg, end_deg
    return -cx, cy, (180.0 - end_deg) % 360.0, (180.0 - start_deg) % 360.0


def dxf_ocs_vertex(x, y, bulge, sign):
    """A 2D polyline vertex (x, y, bulge) between OCS and world; its own
    inverse, like dxf_ocs_arc. 3D polylines and meshes are world
    coordinates already -- don't pass their vertices here."""
    if sign >= 0:
        return x, y, bulge
    return -x, y, -bulge


# A DXF SPLINE is a NURBS curve: degree (71), knots (40), control points
# (10/20), optional weights (41). SolidWorks writes curved flat-pattern
# edges this way. A reader that skips SPLINE loses those edges, so the
# outline never closes and its area can't be measured. EB's 902 files had
# them in 8 of 39 parts in batch 5002. Unlike ARC/CIRCLE, a SPLINE's
# points are WORLD coordinates already (its 210/220/230 is only the plane
# it lies in), so it never needs the dxf_ocs_* flip. Checked against
# SigmaNEST's cleaned copies, which turn each spline into short lines: 10
# of 10 curved parts matched to 0.001 sq in. Gate: tests/plugins/test_dxf_spline.py.

def dxf_spline_points(groups, samples_per_span: int = 32):
    """World (x, y) points along a DXF SPLINE entity, start to end.

    `groups` is the entity's (group_code, value) pairs, codes as int or
    str. Returns None when the curve can't be evaluated exactly: no control
    points (a fit-points-only spline), knots that don't match the control
    points, a plane that isn't flat (normal not along Z), or bad numbers.
    The caller reports those as unreadable; it never guesses a shape.
    """
    degree, ctrl, knots, weights = 3, [], [], []
    normal = {210: 0.0, 220: 0.0, 230: 1.0}
    try:
        for code, val in groups:
            code = int(code)
            if code == 71:
                degree = int(val)
            elif code == 40:
                knots.append(float(val))
            elif code == 41:
                weights.append(float(val))
            elif code == 10:
                ctrl.append([float(val), None])
            elif code == 20 and ctrl:
                ctrl[-1][1] = float(val)
            elif code in normal:
                normal[code] = val
    except (TypeError, ValueError):
        return None
    if dxf_ocs_sign(normal[210], normal[220], normal[230]) == 0:
        return None
    if (degree < 1 or len(ctrl) < degree + 1
            or any(p[1] is None for p in ctrl)
            or len(knots) != len(ctrl) + degree + 1
            or any(b < a for a, b in zip(knots, knots[1:]))):
        return None
    if len(weights) != len(ctrl):
        weights = [1.0] * len(ctrl)
    if any(w <= 0 for w in weights):
        return None
    hom = [(x * w, y * w, w) for (x, y), w in zip(ctrl, weights)]
    last = len(ctrl) - 1
    u0, u1 = knots[degree], knots[last + 1]
    if not u1 > u0:
        return None

    def at(u, span):
        # de Boor on homogeneous points; `span` has knots[span] <= u <= knots[span+1].
        d = [list(hom[j + span - degree]) for j in range(degree + 1)]
        for r in range(1, degree + 1):
            for j in range(degree, r - 1, -1):
                lo = knots[j + span - degree]
                den = knots[j + 1 + span - r] - lo
                a = 0.0 if den == 0 else (u - lo) / den
                d[j] = [(1 - a) * d[j - 1][i] + a * d[j][i] for i in range(3)]
        x, y, w = d[degree]
        return (x / w, y / w)

    n = max(2, int(samples_per_span))
    pts = []
    for span in range(degree, last + 1):
        a, b = knots[span], knots[span + 1]
        if b <= a:
            continue
        for k in range(0 if not pts else 1, n + 1):
            pts.append(at(a + (b - a) * k / n, span))
    return pts or None


def load_sibling(plugin_id: str, anchor=None):
    """Import a sibling plugin's run.py as a module and return it.

    Plugins compose — 911 Setup runs the 911 Teams Cards engine in-process,
    both it and Teams Cards import 911 Remove Ticket's stamp helpers, and
    922 Setup runs its stamper/repeater stages — but there was no composition
    primitive: four hand-rolled spec_from_file_location dances, each of them
    a silent breakage point when a plugin folder is renamed. This is the one
    home.

    `anchor` should be the CALLING plugin's ``__file__``: every layout keeps
    all plugins in one flat dir (dev repo tree, %LOCALAPPDATA% installs, a
    TECHDECK_PLUGINS_DIR override), so the sibling always sits beside the
    caller. Without an anchor the dir is resolved the way the app's
    PluginLoader resolves it.

    Raises UserFacingError when the sibling isn't installed; the sibling's
    own import errors propagate untouched — callers keep their existing
    memoize-and-degrade wrappers and decide what a missing sibling means.
    """
    import importlib.util
    if anchor:
        plugins_dir = Path(anchor).resolve().parents[1]
    else:
        from techdeck.core.plugin_loader import PluginLoader
        plugins_dir = PluginLoader._default_plugins_dir()
    run_py = plugins_dir / plugin_id / "run.py"
    if not run_py.is_file():
        raise UserFacingError(
            problem=f"The '{plugin_id}' app isn't installed, and this app "
                    f"needs it.",
            fix="Update TechDeck so the full app set is installed, then run "
                "again.",
            detail=str(run_py),
        )
    spec = importlib.util.spec_from_file_location(
        f"techdeck_sibling_{plugin_id}", str(run_py))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def find_922_batch_path(root: Path, batch: str) -> Optional[Path]:
    """Locate 'Batch {n}' under the 922 root, checking the live root first and
    then the '1 - Completed' archive. Returns None if not found."""
    live = root / f"Batch {batch}"
    if live.exists():
        return live
    archived = root / "1 - Completed" / f"Batch {batch}"
    if archived.exists():
        return archived
    return None


def find_911_batch_folder(qtdr_root: Path, batch: str) -> Optional[Path]:
    """Locate a 911 batch folder (named exactly like the batch, e.g. 'V060')
    directly under the given root. Case-insensitive. Returns None if absent."""
    exact = qtdr_root / batch
    if exact.exists():
        return exact
    batch_upper = batch.upper()
    if qtdr_root.exists():
        for entry in qtdr_root.iterdir():
            if entry.is_dir() and entry.name.upper() == batch_upper:
                return entry
    return None


def request_922_batch_folder(
    params: dict, base_override: str = ""
) -> Optional[tuple]:
    """Resolve the 922 batch for this run by FOLDER PICK, not typed number.

    The one batch-entry flow for 922 plugins (promoted from 922 LST Organizer
    v3.2.0, which pioneered it; before this, six plugins hand-copied a typed
    request_batch_number + parse + find dance that had drifted three ways).

    Order:
      1. Family cache hit — an earlier 922 plugin in this queued run already
         picked/typed the batch (``shared_state["922"]["batch_number"]``);
         reuse it without prompting.
      2. Folder pick via request_directory, starting at the 922 root — Sentry
         Drone capable (no ``style=`` passed), native dialog otherwise. The
         batch number comes from the picked folder's NAME ("Batch 483").
      3. Seed the family cache so every later 922 plugin (including the
         still-typed Batch Repeater) reuses this answer.

    Returns ``(batch_no, batch_path)``, or ``None`` when the user cancelled
    the pick (the run's cancel flag is already set by then — just return).
    Raises UserFacingError for a missing root, an unrecognizable folder, or a
    cached batch whose folder has vanished.
    """
    log = params.get("log", print)

    root = resolve_922_root((base_override or "").strip())
    if root is None or not root.exists():
        raise UserFacingError(
            "Couldn't find the '922 QTDR Production Packages' folder.",
            "Make sure OneDrive is synced, or set the Base Directory in this "
            "plugin's Settings, then run again.")

    # 1. Family cache — never re-prompt inside one queued run. The bucket is
    # the literal "922" (matching run_session's fixed buckets), NOT
    # params['plugin_family'], so the answer is shared exactly like
    # request_batch_number's.
    shared_state = params.get("shared_state")
    cached = (shared_state or {}).get("922", {}).get("batch_number")
    if cached:
        batch_no = parse_922_batch(str(cached)) or str(cached)
        batch_path = find_922_batch_path(root, batch_no)
        if batch_path is None:
            raise UserFacingError(
                f"Couldn't find 'Batch {batch_no}' under the 922 folder.",
                "Check the batch folder exists (or run the batch's folder "
                "setup first), then run again.")
        log(f"Batch {batch_no} (shared from an earlier plugin)")
        return batch_no, batch_path

    # 2. Folder pick (drone-capable: style defaults to sentry_style(params)).
    raw = request_directory(params, "Select the 922 batch folder", str(root))
    if not raw:
        # request_directory already flagged the run cancelled.
        log("Folder selection cancelled - nothing was run.")
        return None

    batch_path = Path(raw)
    batch_no = parse_922_batch(batch_path.name)
    if not batch_path.is_dir() or not batch_no:
        raise UserFacingError(
            f"'{batch_path.name}' doesn't look like a 922 batch folder.",
            "Run it again and pick the batch's own folder (the one named "
            "like 'Batch 483').")

    # 3. Seed the family cache for the rest of the queued run.
    if shared_state is not None:
        shared_state.setdefault("922", {})["batch_number"] = batch_no
    log(f"Batch {batch_no}: {batch_path}")
    return batch_no, batch_path


# A 911 QTDR root holds the batch folders AND its own housekeeping folders:
# "01 - WIP Packages", "05 - RFQs", "_ASA PROGRAM DIRECTORY", ".Oracle DR's".
# None of those is a batch, and picking one would run the plugin across every
# package inside it.
_NOT_A_911_BATCH_RE = re.compile(r'^(\d{2}\s*-\s|_|\.)')

# What a 911 batch folder USUALLY looks like: V060, F071, GX030, WJ244. Used
# only to LOG a "that doesn't look like a batch" note - never to refuse a pick.
# Refusing on a name shape is the 2026-09-23 mistake in miniature: 222 folders
# match this today, and the next naming scheme is not obliged to.
_LOOKS_LIKE_911_BATCH_RE = re.compile(r'^[A-Z]{1,2}\d{3,4}$')


def request_911_batch_folder(
    params: dict, base_override: str = ""
) -> Optional[tuple]:
    """Resolve the 911 batch for this run by FOLDER PICK, not typed number.

    The 911 twin of :func:`request_922_batch_folder`, and it exists for the
    same reason: typing is a guess the app then has to go hunting for. 911
    Setup built ``qtdr_root / typed`` and died on a typo; the Batch Auditor
    typed the batch too. Picking cannot typo, and the user can SEE the 305
    folders under the root rather than remember which one they want.

    Order:
      1. Family cache hit — an earlier 911 plugin in this queued run already
         picked the batch (``shared_state["911"]["batch_number"]``); reuse it.
      2. Folder pick via request_directory, starting at the 911 QTDR root —
         Sentry Drone capable (no ``style=`` passed), native dialog otherwise.
         The batch is the picked folder's NAME.
      3. Seed the family cache so every later 911 plugin reuses this answer.

    Validation is STRUCTURAL, not by name. The pick must be a real directory
    under the root and must not BE the root (a user picked the 911 QTDR root
    once and 911 Inspection Dimensions started across every order) nor one of
    the root's housekeeping folders. A batch whose name looks unusual is
    accepted with a logged note — the user is looking right at the folder they
    chose, and a name-shape rule would refuse the first batch named differently.

    Returns ``(batch, batch_path)``, or ``None`` when the user cancelled the
    pick (the run's cancel flag is already set by then — just return).
    """
    log = params.get("log", print)

    root = resolve_911_qtdr_root((base_override or "").strip())
    if root is None or not root.exists():
        raise UserFacingError(
            "Couldn't find the '911 QTDR' folder.",
            "Make sure OneDrive is synced, or set the 911 QTDR Base Directory "
            "in this plugin's Settings, then run again.")

    # 1. Family cache — never re-prompt inside one queued run. The bucket is
    # the literal "911" (matching run_session's fixed buckets), so the answer
    # is shared with request_batch_number exactly as the 922 helper's is.
    shared_state = params.get("shared_state")
    cached = (shared_state or {}).get("911", {}).get("batch_number")
    if cached:
        batch = normalize_911_batch(str(cached))
        batch_path = find_911_batch_folder(root, batch)
        if batch_path is None:
            raise UserFacingError(
                f"Couldn't find batch '{batch}' under the 911 QTDR folder.",
                "Check the batch folder exists, then run again.")
        log(f"Batch {batch} (shared from an earlier plugin)")
        return batch, batch_path

    # 2. Folder pick (drone-capable: style defaults to sentry_style(params)).
    raw = request_directory(params, "Select the 911 batch folder", str(root))
    if not raw:
        # request_directory already flagged the run cancelled.
        log("Folder selection cancelled - nothing was run.")
        return None

    batch_path = Path(raw)
    if not is_dir(batch_path):
        raise UserFacingError(
            f"That isn't a folder: {batch_path}",
            "Run it again and pick the batch's own folder.")

    try:
        same_as_root = batch_path.resolve() == root.resolve()
    except OSError:
        same_as_root = False
    if same_as_root:
        raise UserFacingError(
            "That's the 911 QTDR folder itself, not a batch.",
            "Run it again and pick the batch's own folder inside it (the one "
            "named like 'V060').")

    if _NOT_A_911_BATCH_RE.match(batch_path.name):
        raise UserFacingError(
            f"'{batch_path.name}' is one of the 911 QTDR folder's own folders, "
            "not a batch.",
            "Run it again and pick the batch's own folder (the one named like "
            "'V060').")

    batch = normalize_911_batch(batch_path.name)
    if not batch:
        raise UserFacingError(
            "That folder has no name to read a batch from.",
            "Run it again and pick the batch's own folder.")
    if not _LOOKS_LIKE_911_BATCH_RE.match(batch):
        log(f"NOTE: '{batch}' doesn't look like the usual batch name (V060, "
            f"GX030) - carrying on with the folder you picked.")

    # 3. Seed the family cache for the rest of the queued run.
    if shared_state is not None:
        shared_state.setdefault("911", {})["batch_number"] = batch
    log(f"Batch {batch}: {batch_path}")
    return batch, batch_path


# ─────────────────────────────────────────────────────────────────────────────
# Console input
# ─────────────────────────────────────────────────────────────────────────────

def request_text(params: dict, prompt: str) -> str:
    """Prompt the user for a free-form text answer through the TechDeck
    console, falling back to stdin input() when run standalone. Returns the
    raw string.

    Unlike :func:`request_batch_number` this never reads or writes the
    family-shared cache — every call prompts fresh. Use it for prompts whose
    answers should NOT be reused across same-family plugins (e.g. asking the
    user to pick a line, a mode, a filename).
    """
    console = params.get("console")
    if console is not None and hasattr(console, "request_input"):
        return console.request_input(prompt)
    return input(prompt + " ")


def _user_cancelled(params: dict):
    """Record that the USER backed out of a prompt, then return None.

    The executor decides SUCCESS vs CANCELLED from ONE thing: whether
    ``cancel_event`` is set when ``run()`` returns (plugin_executor ~line 559).
    A plugin that closed a dialog and simply ``return``ed therefore reported a
    clean SUCCESS — success chime, tickets awarded, usage logged — for a run
    the user explicitly abandoned (reported 2026-08-10 against 911 Setup's
    master toggle window; six plugins had the identical hole).

    Setting the flag HERE closes the class instead of the instance: every
    cancellable prompt below funnels through this, so no plugin — present or
    future — can forget. Call sites keep their existing
    ``if not choice: return`` shape and now correctly report CANCELLED.

    Deliberately tolerant: a missing/unset ``cancel_event`` (headless, CLI
    test, an older executor) just means nothing to flag, never a crash.
    """
    event = params.get("cancel_event")
    if event is not None:
        try:
            event.set()
        except Exception:
            pass
    return None


def sentry_style(params: dict) -> Optional[str]:
    """The picker style this plugin should use: ``"chopper_gunner"`` when the
    user OWNS the Sentry Drone gadget (Woogy's Emporium) AND has switched it on
    for this app, else None (a normal Explorer dialog).

    Plugins never call this directly — :func:`request_directory` and
    :func:`request_file` apply it automatically, so a picker plugin gets the
    drone just by declaring the ``sentry_drone`` field in its plugin.json
    (see ``techdeck.core.sentry_mode``). It's exported for the GUI-plugin
    helpers below and for anything that needs to branch on it.
    """
    try:
        from techdeck.core import sentry_mode
        return sentry_mode.style_for(params.get("plugin_id") or "")
    except Exception:
        return None   # headless / standalone: no drone, just the plain dialog


def request_directory(params: dict, title: str = "Select Folder",
                      start_dir: str = "", style: Optional[str] = None) -> Optional[str]:
    """Ask the user to pick a folder via the directory dialog (opened on the
    GUI thread by the console), falling back to a pasted-path stdin prompt
    when run standalone. Returns the chosen path string, or None if the user
    cancelled / entered nothing.

    **Sentry Drone is automatic**: leave ``style`` alone and the MW2 kill-cam
    picker is used whenever the user owns the gadget and has enabled it for
    this app (:func:`sentry_style`) — plugins don't compute that themselves.
    Pass ``style=""`` to force the plain dialog for a prompt the drone should
    never touch. The console independently re-checks ownership, downgrades to
    the native dialog under the professional theme or on any effect failure,
    and an older console without the ``style`` parameter is handled here
    (TypeError → plain call), so a new plugin drop on an old TechDeck works.

    Prefer this over making users paste folder paths through request_text —
    per-run folders (a batch folder, a ROOT of orders) should be clicked,
    not typed.
    """
    if style is None:
        style = sentry_style(params)
    console = params.get("console")
    if console is not None and hasattr(console, "request_directory"):
        if style:
            try:
                picked = console.request_directory(title, start_dir, style)
            except TypeError:
                # Older console signature without style (version tolerance).
                picked = console.request_directory(title, start_dir)
        else:
            picked = console.request_directory(title, start_dir)
        return picked or _user_cancelled(params)
    raw = input(f"{title} (paste path): ").strip().strip('"')
    return raw or _user_cancelled(params)


def request_file(params: dict, title: str = "Select File", start_dir: str = "",
                 name_filter: str = "", style: Optional[str] = None) -> Optional[str]:
    """Ask the user to pick a FILE via the open-file dialog (opened on the GUI
    thread by the console; same blocking contract as request_directory),
    falling back to a pasted-path stdin prompt when run standalone or on an
    older TechDeck without the console method. Returns the chosen path string,
    or None if the user cancelled.

    ``name_filter`` is a QFileDialog filter, e.g. ``"DXF files (*.dxf)"``.
    Sentry Drone applies automatically, exactly as in request_directory —
    pass ``style=""`` to force the plain dialog.
    """
    if style is None:
        style = sentry_style(params)
    console = params.get("console")
    if console is not None and hasattr(console, "request_file"):
        if style:
            try:
                picked = console.request_file(title, start_dir, name_filter, style)
            except TypeError:
                # Older console signature without style (version tolerance).
                picked = console.request_file(title, start_dir, name_filter)
        else:
            picked = console.request_file(title, start_dir, name_filter)
        return picked or _user_cancelled(params)
    raw = input(f"{title} (paste path): ").strip().strip('"')
    return raw or _user_cancelled(params)


def pick_directory_gui(params: dict, title: str = "Select Folder",
                       start_dir: str = "", parent=None) -> Optional[str]:
    """Folder pick for a GUI plugin (``requires_main_thread: true``), where the
    console's blocking worker-thread helpers can't be used.

    Same Sentry Drone contract as :func:`request_directory` — the kill-cam
    picker when the gadget is owned + enabled for this app, otherwise (and on
    the professional theme, or any effect failure) the plain Explorer dialog.
    Call it on the GUI thread; returns the chosen path or None on cancel.
    """
    return _pick_gui(params, title, start_dir, parent, name_filter=None)


def pick_file_gui(params: dict, title: str = "Select File", start_dir: str = "",
                  name_filter: str = "", parent=None) -> Optional[str]:
    """File pick for a GUI plugin — :func:`pick_directory_gui` for files."""
    return _pick_gui(params, title, start_dir, parent,
                     name_filter=name_filter or "All Files (*.*)")


def _pick_gui(params: dict, title: str, start_dir: str, parent,
              name_filter: Optional[str]) -> Optional[str]:
    """Shared body of the two GUI-plugin pickers: try the drone, then fall back
    to the native dialog. ANY failure inside the effect falls back — the toy
    must never block a run."""
    from PySide6.QtWidgets import QFileDialog

    if sentry_style(params):
        try:
            from techdeck.core.settings import SettingsManager
            if not SettingsManager().is_professional():
                from techdeck.ui.widgets import chopper_picker
                if name_filter is None:
                    picked = chopper_picker.pick_folder_chopper(
                        parent, title, start_dir)
                else:
                    picked = chopper_picker.pick_file_chopper(
                        parent, title, start_dir, name_filter)
                return picked or _user_cancelled(params)
        except Exception:
            pass   # fall through to the native dialog
    # The native Windows picker is not a Qt window and cannot be given Qt window
    # flags, so lift its OWNER first - a picker opens in front of the window that
    # owns it. See techdeck/ui/dialog_front.py for why that is the best handle.
    try:
        from techdeck.ui.dialog_front import front_parent_for_native_dialog
        front_parent_for_native_dialog(parent)
    except Exception:
        pass    # headless, or an older TechDeck: the picker still opens
    if name_filter is None:
        return (QFileDialog.getExistingDirectory(parent, title, start_dir)
                or _user_cancelled(params))
    path, _selected = QFileDialog.getOpenFileName(parent, title, start_dir,
                                                  name_filter)
    return path or _user_cancelled(params)


def request_choice(params: dict, title: str, prompt: str,
                   options) -> Optional[str]:
    """Ask the user to pick ONE option via a modal popup with a button per
    option (GUI thread; same blocking contract as request_directory).
    Returns the chosen option string, or None on cancel. Headless, or on an
    older TechDeck without the console method, it falls back to a numbered
    stdin prompt. Use for a small pick-one decision that deserves a dialog
    instead of an in-console prompt (first used by DXF Offset Tool's
    single-file-vs-folder question).
    """
    options = [str(o) for o in options]
    console = params.get("console")
    if console is not None and hasattr(console, "request_choice"):
        return console.request_choice(title, prompt, options) or _user_cancelled(params)
    menu = "  ".join(f"[{i + 1}] {o}" for i, o in enumerate(options))
    raw = input(f"{prompt} {menu} > ").strip()
    if raw.isdigit() and 1 <= int(raw) <= len(options):
        return options[int(raw) - 1]
    for o in options:
        if raw.lower() == o.lower():
            return o
    return _user_cancelled(params)


def request_selection(params: dict, items, done_items=None,
                      **kwargs) -> Optional[list]:
    """Ask the user to tick which of ``items`` to run (SelectionDialog), and
    block until submit. Returns the chosen items, or None if they cancelled.

    ``items`` are display strings; ``done_items`` are flagged "already done".
    ``kwargs`` pass through to the dialog (window_title, header, root_label,
    noun, done_label, prompt_note, subhead_prefix, run_button_text,
    disabled_items, disabled_label, ...).

    Headless — or on an older TechDeck whose console lacks the method — every
    item is returned, so a scripted run selects everything instead of hanging.
    Note the difference from a CANCEL: no dialog means "run it all", an empty
    submit means "run nothing", and only a cancel flags the run.

    Prefer this over calling ``console.request_selection`` directly: three
    plugins did, each re-implementing the hasattr fallback, and each having to
    remember to set ``cancel_event`` by hand — one of them (Baked Beans)
    didn't, so cancelling its process picker scored a ticket-earning success.
    This routes through :func:`_user_cancelled` like every other prompt.
    """
    console = params.get("console")
    if console is not None and hasattr(console, "request_selection"):
        picked = console.request_selection(list(items), done_items, **kwargs)
        if picked is None:
            return _user_cancelled(params)
        return list(picked)
    return list(items)


def request_nest_targets(params: dict, title: str, start_dir: str = "",
                         target_pattern: Optional[str] = None):
    """Two-phase Sentry-Drone folder pick (911 Batch Repeater): the user
    TARGETs a batch folder, the drone optics zoom inside it, then multi-locks
    subfolder targets and EXECUTEs a strike across them. Returns a tuple
    ``(status, batch_path, names)``:

    * ``"ok"`` — picked; names are the locked subfolder names, in lock order.
    * ``"cancelled"`` — the user backed out; treat it as a run cancel.
    * ``"unavailable"`` — headless, an older TechDeck without the console
      method, the professional theme, the Sentry Drone gadget not owned /
      not enabled for this app, or any picker failure. Fall back to a classic
      folder dialog + your own selection window — never block on this.

    ``target_pattern`` (regex, case-insensitive) limits which subfolder names
    can be locked in phase 2 (e.g. the nest-number regex, Hard Rule 3).
    """
    if not sentry_style(params):
        return ("unavailable", "", [])
    console = params.get("console")
    if console is None or not hasattr(console, "request_target_folders"):
        return ("unavailable", "", [])
    try:
        status, path, names = console.request_target_folders(
            title, start_dir, target_pattern)
        return (status, path, list(names))
    except Exception:
        return ("unavailable", "", [])


def show_warning(params: dict, title: str, text: str) -> None:
    """Show a modal warning popup (console GUI thread) and block until the
    user acknowledges it. Use for problems the user must see before moving
    on — a console log line scrolls past unnoticed. Headless (or on an older
    TechDeck without console.show_warning) it just logs the text."""
    console = params.get("console")
    if console is not None and hasattr(console, "show_warning"):
        try:
            console.show_warning(title, text)
            return
        except Exception:
            pass
    log = params.get("log", print)
    log(f"WARNING [{title}]: {text}")


def link_output(params: dict, text: str, target_path, prefix: str = "") -> None:
    """End the run with a CLICKABLE console line that opens `target_path` (a
    report PDF, an output folder) in its default app - a Pilot Program path is
    a long walk to go and find. Printed LAST, after the shell's completed line.

    Never fails a run: headless, or on an older TechDeck whose console predates
    `append_link` (or its keywords), it degrades to a plain log line naming the
    path. The newest-first TypeError ladder used to be hand-copied per plugin."""
    log = params.get("log", print)
    console = params.get("console")
    target = str(target_path)
    if console is None or not hasattr(console, "append_link"):
        log(f"{prefix + ' ' if prefix else ''}{text}: {target}")
        return
    for kwargs in ({"prefix": prefix, "at_run_end": True}, {"prefix": prefix}, None):
        try:
            if kwargs is None:
                console.append_link(f"{prefix + ' ' if prefix else ''}{text}", target)
            else:
                console.append_link(text, target, **kwargs)
            return
        except TypeError:
            continue


def show_report(params: dict, title: str, subtitle: str, body: str,
                save_path: str = "") -> str:
    """Put a finished report on screen with a Save-as-.txt button. Returns a note
    for the log.

    For a run whose OUTPUT is something a person reads. Writing a .txt into a
    Pilot Program folder and printing the path means the reader has to go and dig
    for it; this puts it in front of them and makes saving their choice.

    Does not block -- the window stays up after the run ends (contrast
    show_warning, which blocks until acknowledged). ``save_path`` is the full file
    path the Save button writes, so pass one INSIDE the folder the run was pointed
    at. Headless, or on an older TechDeck with no console.show_report, it falls
    back to writing the file itself so nothing is ever lost.
    """
    console = params.get("console")
    if console is not None and hasattr(console, "show_report"):
        try:
            console.show_report(title, subtitle, body, save_path)
            return "Report is on screen - press Save as .txt to keep a copy."
        except Exception:
            pass
    if not save_path:
        params.get("log", print)(body)
        return "Report printed above."
    with open(long_path(save_path), "w", encoding="utf-8") as fh:
        fh.write(body)
    return "Saved: %s" % save_path


def load_toggle_memory(memory_key: str) -> dict:
    """The selections last submitted under ``memory_key`` ({} if none/unreadable)."""
    try:
        from techdeck.core.settings import SettingsManager
        return dict(SettingsManager().get_toggle_memory(memory_key) or {})
    except Exception:
        return {}


def save_toggle_memory(memory_key: str, result: dict) -> None:
    """Remember a GroupedToggleDialog result. Never raises — failing to
    remember a preference must not sink the run that just succeeded."""
    try:
        from techdeck.core.settings import SettingsManager
        SettingsManager().set_toggle_memory(memory_key, result)
    except Exception:
        pass


def apply_toggle_memory(groups: list, remembered: dict) -> list:
    """``groups`` with each toggle's ``checked`` replaced by what the user last
    submitted. Pure — returns a new list, mutating nothing.

    The merge is by KEY, in one direction only, and that is what makes the
    memory survive an app update:

      * key in groups AND remembered -> the remembered state wins
      * key in groups, NOT remembered -> its DECLARED default. A toggle added
        by an update ships at whatever default it declares; it never inherits
        a state the user was never shown.
      * key remembered, NOT in groups -> dropped. Removing or renaming a
        toggle retires its memory instead of resurrecting a dead key.

    A child marked ``disabled`` stays unchecked no matter what is remembered —
    disabled means unavailable, not merely off.

    A group declaring ``"remember": False`` is NON-STICKY: it always opens at
    its declared default, no matter what was submitted last time (and
    request_grouped_toggles never saves it). For mode switches that are a
    property of THIS run, not a preference — 911 Setup's PLATE batch toggle is
    the canonical case: a leftover PLATE tick silently applied to the next
    shape batch would fill real paperwork with the wrong template.
    """
    out = []
    for g in groups:
        saved = {} if g.get("remember") is False else \
            (remembered.get(g.get("key")) or {})
        merged = dict(g)
        if "enabled" in saved:
            merged["checked"] = bool(saved["enabled"])
        saved_opts = saved.get("options") or {}
        children = []
        for c in g.get("children") or []:
            child = dict(c)
            if not child.get("disabled") and child.get("key") in saved_opts:
                child["checked"] = bool(saved_opts[child["key"]])
            children.append(child)
        merged["children"] = children
        out.append(merged)
    return out


def exclusive_toggle_groups(groups: list) -> list:
    """``groups`` with at most ONE checked group per either/or set. Pure -
    returns a new list, mutating nothing.

    A group spec may carry ``"exclusive": "<set name>"``. Groups sharing that
    name are either/or: in the window, ticking one unticks the others
    (GroupedToggleDialog), and here the FIRST checked one in spec order keeps
    its tick while the rest lose theirs - so the window's opening state, a
    remembered state and a headless run all agree. Groups without the key are
    untouched.

    First used by 922 Production Packets (v1.21.0): its step 1 and step 2 are
    two runs of a batch on different days, never one run (Carrie, 2026-12-08:
    "STEP 1 AND STEP 2 WONT BE RUN AT THE SAME TIME CAN U MMAKE IT SO THEY
    CANT BE SELECTED AT THE SAME TIME").
    """
    taken: set = set()
    out = []
    for g in groups:
        g = dict(g)
        tag = g.get("exclusive")
        if tag and g.get("checked", True):
            if tag in taken:
                g["checked"] = False
            else:
                taken.add(tag)
        out.append(g)
    return out


def request_grouped_toggles(params: dict, groups: list, remember_as: str = "",
                            **kwargs) -> Optional[dict]:
    """Show the two-level master toggle dialog (stages as checkable parents,
    per-stage option toggles as children — GroupedToggleDialog) and block
    until submit. ``groups`` spec and the returned
    ``{group_key: {"enabled": bool, "options": {child_key: bool}}}`` shape are
    documented in techdeck/ui/dialogs/grouped_toggle_dialog.py; ``kwargs``
    pass through (window_title, header, subtext, run_button_text). Returns
    None if the user cancelled.

    ``remember_as`` (normally the plugin id) makes the dialog STICKY: it opens
    with whatever was last submitted under that key and saves the new answer on
    submit, so a user who always runs the same subset sets it up once. Stored
    in settings.json, which an app update leaves alone — see
    SettingsManager.get_toggle_memory and apply_toggle_memory for the merge
    rules that keep it sane across added/removed toggles. A cancel saves
    nothing. Omit it and the dialog is stateless, exactly as before.

    Headless — or on an older TechDeck whose console lacks the method — it
    returns every group/child at its declared default (an all-defaults
    submit), so scripted runs never hang on a dialog. Remembered state is
    applied there too, so a scripted run matches what the GUI would have
    offered.
    """
    if remember_as:
        remembered = load_toggle_memory(remember_as)
        if remembered:
            groups = apply_toggle_memory(groups, remembered)
    groups = exclusive_toggle_groups(groups)

    console = params.get("console")
    if console is not None and hasattr(console, "request_grouped_toggles"):
        try:
            result = console.request_grouped_toggles(groups, **kwargs)
        except TypeError:
            # Older console signature without these kwargs (version tolerance).
            result = console.request_grouped_toggles(groups)
    else:
        result = {g["key"]: {"enabled": bool(g.get("checked", True)),
                             "options": {c["key"]: (not c.get("disabled")
                                                    and bool(c.get("checked", True)))
                                         for c in g.get("children", [])}}
                  for g in groups}

    if result is None:
        # Closing the master window abandons the whole run -- flag it so the
        # executor reports CANCELLED instead of chiming success and paying out
        # tickets for work nobody asked for (2026-08-10).
        return _user_cancelled(params)

    # Only a real submit is remembered -- a cancel means "not this time",
    # never "make that my default". Groups declaring remember: False are
    # per-run mode switches and are stripped before saving, so their state
    # can never leak into a later run even through a stale settings.json.
    if remember_as:
        no_memory = {g.get("key") for g in groups
                     if g.get("remember") is False}
        save_toggle_memory(remember_as,
                           {k: v for k, v in result.items()
                            if k not in no_memory})
    return result


def plugin_settings(plugin_id: str) -> dict:
    """The saved Settings > Apps values for ANY plugin id (empty dict when
    none are stored or the store is unreadable). Lets an orchestrating plugin
    run a sibling stage with the sibling's own configuration — the same values
    the executor would inject if that plugin ran standalone."""
    try:
        from techdeck.core.settings import SettingsManager
        return dict(SettingsManager().get_plugin_settings(plugin_id) or {})
    except Exception:
        return {}


def set_ticket_units(params: dict, units: int) -> None:
    """Report how many ticket-earning systems this run performed (default 1).

    An orchestrating plugin that runs N sibling stages inside ONE plugin run
    (e.g. 922 Setup running Teams Cards + Batch Repeater + Pallet Stamper)
    calls this with N so the shell awards N x TICKETS_PER_RUN on success
    instead of a single run's worth. Values below 1 clamp to 1; on an older
    TechDeck (executor unaware of the key) the extra units are simply ignored
    and the run pays the normal single-run tickets."""
    try:
        params["ticket_units"] = max(1, int(units))
    except (TypeError, ValueError):
        pass


# ─────────────────────────────────────────────────────────────────────────────
# Action items — the ONE way a plugin stops the user and makes them look
#
# Narrow on purpose. An action item is for a run that FAILED, a stage that
# produced NOTHING usable, or output the NEXT app will act on wrongly. It is NOT
# for "ran fine, one thing was missing": 922 LST Organizer naming a tube it could
# not find is the app working correctly, and that is `log()`.
#
# The line matters because the first attempt at this got it wrong - 145 items
# across 21 plugins, most of them "ran fine, but". Popping everything teaches the
# user to dismiss the dialog without reading it, which costs more than it buys.
# ─────────────────────────────────────────────────────────────────────────────

ACTION_ITEMS_KEY = "action_items"

# How many lines one item may put in the DIALOG. A QMessageBox does not scroll,
# so a body taller than the screen is clipped - and the clipped part is silently
# lost, which is the very failure this exists to stop. The console keeps
# everything, so the dialog can afford to be a summary.
DIALOG_LINES_PER_ITEM = 6


def flag_action(params, item: str, detail: str = "") -> None:
    """Record ONE thing the user must go and do, and log it. TechDeck pops every
    item from the run in a single blocking dialog as the run ends, and reports the
    run as ⚠ instead of a clean ✅.

    Raising the dialog is the EXECUTOR's job, not a plugin's - which is the point.
    Before this, thirteen apps hand-rolled their own ending popup and eight popped
    nothing, so whether a problem reached the user depended on which app found it.

    Use it ONLY for:
      * the run failed, or a whole stage produced nothing usable (no PO workbook,
        so no quantities at all; 922 MPL.xlsx open in Excel, so nothing saved);
      * output the NEXT app reads as a contract and will act on wrongly - Batch
        499's Bent Plates row with no SOURCE MATERIAL, off which 922 Kitting
        stamps FORMED.

    NOT for a finding the run correctly reports: a tube with no .lst, a packet
    with no MIL-SPEC, a page-setup that would not restore. Those are `log()`.
    A run that is WAITING on the user already pops - that is the `request_*`
    prompt itself.

    `item` is the imperative in the user's words: what is wrong AND what to do.
    `detail` is optional context, shown indented beneath it. A plugin that finds
    several of one thing collects them and raises ONE item, so the dialog reads
    as a list of jobs.

    One dialog, at the END - never mid-run: a long unattended run must not stop
    and wait on a human. NOT for a GUI plugin's own window either, since the
    dialog goes up when run() RETURNS and a GUI plugin returns as soon as its
    window is on screen; those findings belong in the window's own log.

    Headless, or called outside a run, it still says its piece in the log.
    """
    text = str(item or "").strip()
    if not text:
        return
    extra = str(detail or "").strip()
    line = f"ACTION NEEDED: {text}" + (f" ({extra})" if extra else "")
    if not isinstance(params, dict):
        # A helper called from a unit test or a standalone harness. print() is a
        # silent no-op in the windowed build, so use the log.
        import logging
        logging.getLogger(__name__).warning("%s", line)
        return
    try:
        params.setdefault(ACTION_ITEMS_KEY, []).append(
            {"item": text, "detail": extra})
    except (AttributeError, TypeError):
        pass    # a params mapping that cannot hold the key must not sink the run
    params.get("log", print)(line)


def action_items(params) -> list:
    """The items recorded so far, as {'item', 'detail'} dicts. The executor reads
    this to build the ending dialog; a plugin may read it to branch on whether
    anything needs attention (`if sdk.action_items(params):`)."""
    raw = params.get(ACTION_ITEMS_KEY) if isinstance(params, dict) else None
    return list(raw) if isinstance(raw, list) else []


def format_action_items(items, plugin_name: str = "") -> tuple:
    """(title, body) for the ending dialog. Shared by the executor and the tests
    so the wording has one home."""
    items = list(items or [])
    n = len(items)
    head = f"{plugin_name} - " if plugin_name else ""
    title = (f"{head}1 thing needs your attention" if n == 1
             else f"{head}{n} things need your attention")
    lines = []
    for i, entry in enumerate(items, 1):
        if isinstance(entry, dict):
            text, detail = str(entry.get("item", "")), str(entry.get("detail", ""))
        else:
            text, detail = str(entry), ""
        lines.append(f"{i}. {text}")
        if detail:
            shown = detail.splitlines()[:DIALOG_LINES_PER_ITEM]
            for part in shown:
                lines.append(f"     {part}")
            if len(detail.splitlines()) > len(shown):
                lines.append("     ...(the console lists them all)")
    return title, "\n".join(lines)


# Run outcomes a plugin may report via set_run_outcome. Absence of a report
# (the default) is treated as a clean success — so existing plugins that simply
# return are unaffected.
RUN_OUTCOME_WARNING = "warning"   # ran to completion, but with issues to surface
RUN_OUTCOME_PARTIAL = "partial"   # some requested work was skipped or failed


def set_run_outcome(params: dict, status: str, message: str = "") -> None:
    """Report that this run finished WITHOUT raising but not cleanly, so
    TechDeck stops claiming a blank 'completed successfully'.

    Use for the middle ground the old all-or-nothing SUCCESS hid: a Teams
    webhook POST returned non-2xx, a nest had no forecast rows, one of several
    stages was skipped. Pass status = RUN_OUTCOME_WARNING or RUN_OUTCOME_PARTIAL
    and a short plain-English `message`; TechDeck shows it (⚠) instead of the ✅
    line, but the run still counts and still earns tickets — the work happened.

    A hard failure should still RAISE (that path stays ERROR). On an older
    TechDeck unaware of the key the run simply reports the normal success."""
    try:
        params["run_outcome"] = {
            "status": str(status),
            "message": str(message or ""),
        }
    except (TypeError, ValueError):
        pass


def request_batch_number(params: dict, prompt: str) -> str:
    """Prompt for a batch number through the TechDeck console, falling back to
    stdin input() when run standalone (no console). Returns the raw string.

    Family-shared caching: when this plugin runs as part of a same-family
    multi-plugin batch (Home page "Run Selected" with several 911s or several
    922s), the first plugin's answer is cached in
    ``params['shared_state'][family]['batch_number']`` and reused silently by
    subsequent same-family plugins in the same run. Cross-family runs and
    single-plugin runs prompt as before.
    """
    shared_state = params.get("shared_state")
    family = params.get("plugin_family")
    log = params.get("log") if callable(params.get("log")) else None

    if shared_state is not None and family:
        cached = shared_state.get(family, {}).get("batch_number")
        if cached:
            if log:
                log(f"[shared] Using batch number {cached} from prior {family} "
                    f"plugin in this run.")
            return cached

    console = params.get("console")
    if console is not None and hasattr(console, "request_input"):
        answer = console.request_input(prompt)
    else:
        answer = input(prompt + " ")

    if shared_state is not None and family and answer:
        shared_state.setdefault(family, {})["batch_number"] = answer
    return answer


# ─────────────────────────────────────────────────────────────────────────────
# Excel header helpers (openpyxl worksheets)
#
# Columns shift between batches/files, so always look up by header NAME. These
# replace the per-plugin header scanners.
# ─────────────────────────────────────────────────────────────────────────────

def find_header_col(ws, header_name: str, header_row: int) -> Optional[int]:
    """1-based column index in `header_row` whose value matches header_name
    (case-insensitive, stripped), or None."""
    target = header_name.strip().upper()
    for col in range(1, ws.max_column + 1):
        val = ws.cell(header_row, col).value
        if val is not None and str(val).strip().upper() == target:
            return col
    return None


def header_map(ws, header_row: int) -> dict[str, int]:
    """{UPPERCASE HEADER: 1-based col} for every string cell in `header_row`."""
    out: dict[str, int] = {}
    for col in range(1, ws.max_column + 1):
        val = ws.cell(header_row, col).value
        if isinstance(val, str) and val.strip():
            out[val.strip().upper()] = col
    return out


def header_col(hdr: dict, name: str) -> Optional[int]:
    """Column for `name` in a header_map, tolerating a header that has GROWN.

    Exact match first, then the leftmost header that STARTS WITH `name`. Use
    this instead of `hdr.get("NAME")` for any header a person maintains and
    might append to.

    Why it exists: the EB 922 Schedule's rating column was renamed `RATING` →
    `RATING/PC COUNT`, and both difficulty readers looked it up exactly. They
    silently found nothing — every Teams card posted with no difficulty label
    and every packet stamped none, for weeks, behind a dismissable warning
    (2026-08-11). Header names are lookup KEYS but they are also human text,
    and humans add words to them.
    """
    target = name.strip().upper()
    if target in hdr:
        return hdr[target]
    matches = [col for key, col in hdr.items() if key.startswith(target)]
    return min(matches) if matches else None


def find_header_row(ws, required: Iterable[str], max_scan: int = 30,
                    prefix_ok: bool = False):
    """Scan the first `max_scan` rows for the row containing all `required`
    header names. Returns (row_index, header_map) or (None, {}).

    Matching is EXACT by default. Pass ``prefix_ok=True`` when a required
    header is one a person maintains and may have appended to — then `RATING`
    also satisfies `RATING/PC COUNT`. It stays opt-in because loosening it
    everywhere would let a required `QTY` latch onto `QTY SHIPPED` on some
    other sheet and silently read the wrong column. Pair it with
    :func:`header_col` to pull those columns back out.
    """
    required_upper = [r.strip().upper() for r in required]
    limit = min(ws.max_row, max_scan)
    for r in range(1, limit + 1):
        row_map = {}
        for c in range(1, ws.max_column + 1):
            v = ws.cell(row=r, column=c).value
            if isinstance(v, str) and v.strip():
                row_map[v.strip().upper()] = c
        if prefix_ok:
            ok = all(header_col(row_map, name) is not None
                     for name in required_upper)
        else:
            ok = all(name in row_map for name in required_upper)
        if ok:
            return r, row_map
    return None, {}


def visible_sheetnames(wb) -> list:
    """Sheet names whose state is 'visible', in workbook order.

    Use this instead of wb.sheetnames whenever SCANNING a workbook for a
    data sheet — by name pattern or by headers. Pricing/PO workbooks often
    carry hidden staging sheets (FORMING, PRICING, template copies) whose
    headers also satisfy the scan, and iterating wb.sheetnames silently
    reads one of those instead of the real sheet (bit 902 DXF Prep: batch
    4130's tab was 'PO- 4130', the name regex missed it, and the fallback
    scan read the hidden 3-row FORMING sheet). Exact-name lookups don't
    need this — sheet names are unique whether hidden or not.
    """
    return [n for n in wb.sheetnames if wb[n].sheet_state == "visible"]


def sheet_by_headers(wb, required: Iterable[str], name: Optional[str] = None,
                     **scan):
    """The worksheet to use: the one called `name`, else the first VISIBLE
    sheet carrying every header in `required`, else None.

    Use this instead of `wb.active`, which is whatever sheet the last person
    was looking at when they saved. 911 Batch Repeater read the Master Parts
    List that way and stopped with a false "no header row" when another sheet
    was open, and 911 PO PDF Extractor APPENDED its rows to the open sheet
    (2026-12-15). Gate E19.

    `name` matches exactly first, then ignoring case and outer spaces; a sheet
    with the right name wins even when its headers are wrong, so the caller's
    own "no header row" message still names the right sheet. Chart sheets are
    never returned. Extra keywords go to :func:`find_header_row`.
    """
    sheets = list(wb.worksheets)
    if name:
        key = name.strip().upper()
        hit = (next((ws for ws in sheets if ws.title == name), None)
               or next((ws for ws in sheets
                        if ws.title.strip().upper() == key), None))
        if hit is not None:
            return hit
    required = list(required)
    for ws in sheets:
        if ws.sheet_state == "visible" and \
                find_header_row(ws, required, **scan)[0] is not None:
            return ws
    return None


# ─────────────────────────────────────────────────────────────────────────────
# 922 shop-print trees (CAD-AND-SHOP-PRINTS / 7000)
#
# One 922 order folder's shop prints live at
#   {order}\CAD-AND-SHOP-PRINTS\{DYPN}[\{assembly}\{DYPN}]\7000\*.lst
# The depth VARIES (an assembly adds a level), and only TUBE parts get a `7000`
# folder at all — so never assume a fixed depth, and never read "no 7000 folder"
# as an error on its own. Shared by 922_lst_organizer (which pulls the files)
# and 922_batch_repeater (which only audits a pulled repeat for them).
# ─────────────────────────────────────────────────────────────────────────────

CAD_PRINTS_DIR_NAME = "CAD-AND-SHOP-PRINTS"
_CAD_PRINTS_RE = re.compile(r"^cad[-_ ]*and[-_ ]*shop[-_ ]*prints$", re.IGNORECASE)


class ShopPrintScan(NamedTuple):
    """What one order folder's shop-print tree holds.

    Every field describes the SAME tree — either the folder's own, or (only
    when its own yields no .lst at all) its nested `REPEAT\\` fallback. They
    are consistent with each other by construction, so an audit can count
    `lsts` against `seven_k` without inventing a phantom gap.

    lsts        — the .lst files to pull
    cad_dirs    — the CAD-AND-SHOP-PRINTS folder(s) (empty = nothing to pull)
    seven_k     — every 7000 folder under them
    empty_7000  — the 7000 folders that hold NO .lst (a tube part missing its
                  cut file — actionable, unlike having no 7000 folder at all)
    from_nested — True when the answers came from a nested `REPEAT\\` copy
    """
    lsts: list
    cad_dirs: list
    seven_k: list
    empty_7000: list
    from_nested: bool = False

    @property
    def has_cad(self) -> bool:
        return bool(self.cad_dirs)


def scan_shop_print_lsts(order_dir, cancel_event=None) -> ShopPrintScan:
    """Walk ONE order folder's CAD-AND-SHOP-PRINTS tree for its tube `.lst`
    files, plus the structure around them (see ShopPrintScan).

    **A nested `REPEAT\\` subfolder is a FALLBACK, never an addition.** A
    pulled repeat often carries its own prior repeat inside it; those files
    are the batch-before-last's copy, so they are neither pulled nor counted
    while the folder's own tree has anything — and the whole scan switches to
    them only when it doesn't. Counting them alongside is what makes a folder
    read as "1 .lst in 2 7000 folders" and look like it's missing one (real:
    Batch 484's FK345540-H5223262-H48).

    The nested test runs on the path RELATIVE to `order_dir`, so pointing this
    AT a folder inside `REPEAT BATCHES` (the Batch Repeater's audit) scans it
    normally instead of writing off every file as a repeat.

    Cancel is polled inside the walk (Hard Rule 11).
    """
    order_dir = Path(order_dir)
    own: dict = {"cad": [], "seven_k": [], "empty": [], "lsts": []}
    nested: dict = {"cad": [], "seven_k": [], "empty": [], "lsts": []}
    for i, p in enumerate(order_dir.rglob("*")):
        if cancel_event is not None and i % 64 == 0 and cancel_event.is_set():
            break
        if not p.is_dir():
            continue
        is_cad = bool(_CAD_PRINTS_RE.match(p.name.strip()))
        if not is_cad and p.name.strip() != "7000":
            continue
        try:
            rel = [s.lower() for s in p.relative_to(order_dir).parts]
        except ValueError:                      # pragma: no cover - defensive
            rel = [s.lower() for s in p.parts]
        bucket = nested if any("repeat" in s for s in rel) else own
        if is_cad:
            bucket["cad"].append(p)
            continue
        if not any(_CAD_PRINTS_RE.match(s) for s in rel):
            continue                            # a stray '7000' outside the tree
        bucket["seven_k"].append(p)
        found = sorted(f for f in p.glob("*.lst") if f.is_file())
        if found:
            bucket["lsts"].extend(found)
        else:
            bucket["empty"].append(p)
    # One switch for the whole scan, so every field describes the same tree.
    # `cad_dirs` follows it too: a nested CAD folder counts only when the
    # nested copy is the one actually supplying the .lst files — otherwise a
    # folder whose only prints are buried in a stale REPEAT\ still reads as
    # having nothing to give this batch.
    src, from_nested = (nested, True) if not own["lsts"] and nested["lsts"] \
        else (own, False)
    return ShopPrintScan(src["lsts"], src["cad"], src["seven_k"],
                         src["empty"], from_nested)


# ─────────────────────────────────────────────────────────────────────────────
# DYPN part numbers (the shared join key between a PO row and a file on disk)
#
# A DYPN's last dashed segment is a piece number with an OPTIONAL trailing
# revision letter: 'R6455461-H51-4' and 'R6455461-H51-4A' are the SAME piece.
# EB renames it between the PO, the model and the SigmaNest export, so a batch's
# PO can read '-4' while the shop file on disk reads '-4A-STEP' (or the exact
# reverse). Joining on the exact string alone reports ONE physical piece TWICE —
# the file looks foreign ("needs review") and the PO line looks un-pulled
# ("missing") — which is what bit 922 LST Organizer on Batch 485.
#
# So: normalize both sides with normalize_dypn(), try the exact key first, and
# fall back to match_dypn_variant() BEFORE declaring anything missing.
# ─────────────────────────────────────────────────────────────────────────────

# Export tags that make a filename stem differ from its PO DYPN. Order matters
# (tube tag, then STEP, then a duplicated suffix).
_DYPN_TUBE_TAG_RE = re.compile(r"[-_]+P[-_]+Tube\d*$", re.IGNORECASE)  # SigmaNest per-tube export
_DYPN_STEP_RE = re.compile(r"[-_]STEP$", re.IGNORECASE)
_DYPN_DUP_SUFFIX_RE = re.compile(r"([-_])([A-Za-z0-9]+)[-_]\2$", re.IGNORECASE)  # -4A_4A -> -4A
_DYPN_SEG_RE = re.compile(r"^(\d+)([A-Za-z]*)$")
# The PO sometimes drops the hyphen between the drawing number and the sheet
# segment - 'R8652362H11G-4A' for the file's 'R8652362-H11G-4A' (Batch 491:
# 9 of 38 standard tubes reported missing AND needing review). Any run of
# '-', '_' or spaces between segments is the same hyphen spelled differently.
_DYPN_SHEET_HYPHEN_RE = re.compile(r"^([A-Z]{1,2}\d{4,})[-_ ]*(?=H\d)")
_DYPN_SEP_RE = re.compile(r"[-_ ]+")


def normalize_dypn(value) -> str:
    """A filename stem (or a raw PO DYPN) reduced to its canonical DYPN,
    upper-cased: the export tags ('-P-Tube2', '-STEP') and a duplicated suffix
    ('-4A_4A') are peeled off, separators become single hyphens, and a hyphen
    the PO dropped between the drawing number and the sheet segment is put
    back. 'R6455461-H51-4A-STEP' -> 'R6455461-H51-4A';
    'R8652362H11G-4A' -> 'R8652362-H11G-4A'."""
    s = str(value or "")
    s = _DYPN_TUBE_TAG_RE.sub("", s)
    s = _DYPN_STEP_RE.sub("", s)
    s = _DYPN_DUP_SUFFIX_RE.sub(r"\1\2", s)
    s = s.strip("-_ ").upper()
    s = _DYPN_SEP_RE.sub("-", s)
    return _DYPN_SHEET_HYPHEN_RE.sub(r"\1-", s)


def split_dypn(part) -> tuple:
    """(head, piece number, revision letter) off a DYPN's last dashed segment:
    'H5222069-H88-4A' -> ('H5222069-H88', '4', 'A'); '...-4' -> (..., '4', '').
    A non-numeric last segment comes back whole as (head, segment, '')."""
    p = str(part or "").strip().upper()
    if "-" not in p:
        return p, "", ""
    head, seg = p.rsplit("-", 1)
    m = _DYPN_SEG_RE.match(seg)
    if not m:
        return head, seg, ""
    return head, m.group(1), m.group(2)


def match_dypn_variant(part, candidates, prefer=None) -> Optional[str]:
    """The one candidate that is `part` under a different trailing revision
    letter ('...-4' vs '...-4A'), in either direction — or None.

    Deliberately conservative, because a wrong hit files a part against the
    wrong PO line: it answers only when the answer is unambiguous.
      * a candidate whose letter matches exactly wins outright;
      * otherwise `prefer` (a predicate, e.g. "same order number") narrows the
        field, and is ignored when it would eliminate everything;
      * more than one survivor -> None, so the caller flags it for a human.

    Candidates are compared after normalize_dypn() but returned verbatim, so
    the caller can use the result as a key back into its own mapping.
    """
    head, num, letter = split_dypn(normalize_dypn(part))
    if not num.isdigit():
        return None                      # no piece number -> nothing to vary
    hits = []
    for c in candidates:
        c_head, c_num, c_letter = split_dypn(normalize_dypn(c))
        if c_head == head and c_num == num:
            hits.append((c, c_letter))
    if not hits:
        return None
    exact = [c for c, c_letter in hits if c_letter == letter]
    if len(exact) == 1:
        return exact[0]
    names = [c for c, _ in hits]
    if len(names) > 1 and prefer is not None:
        narrowed = [c for c in names if prefer(c)]
        if narrowed:
            names = narrowed
    return names[0] if len(names) == 1 else None


def ppn_dypn(ppn, dypn) -> str:
    """The DYPN rebuilt from the PO row's own PPN - PPN + '-' + the DYPN's last
    segment - or '' when the PO's DYPN already agrees with its PPN (or there is
    no PPN). Drawings and the organizer's kit pages name a part PPN + item, but
    the PO's DYPN column can disagree with its PPN column: Batch 496 order
    X6514350 has PPN 'H7658162-H3DR' and DYPN 'H7658162-H3-2' for the drawing
    'H7658162-H3DR-2 PLT F.pdf'. A reader that joins PO rows to files should
    index each row under this spelling TOO (never instead of the PO's own)."""
    ppn = str(ppn or "").strip()
    dypn = str(dypn or "").strip()
    if not ppn or "-" not in dypn:
        return ""
    if dypn.casefold().startswith(ppn.casefold() + "-"):
        return ""
    return f"{ppn}-{dypn.rsplit('-', 1)[1]}"


def note_says_bend(note) -> bool:
    """True when a PO NOTES cell TELLS us the part is bent ('BEND',
    'H17-2 BEND'). A note with a '?' in it is somebody ASKING, not telling -
    Batch 518 carried 'BEND?' on two flat plates (H7212585-H452-2/-3) and a
    bare substring test filed both as formed: binder copies, Bent Plates rows,
    and a FORMED stamp waiting in Kitting. Every reader of the NOTES column
    uses this, so the apps cannot disagree about what counts."""
    text = str(note or "").casefold()
    return "bend" in text and "?" not in text


def note_asks_bend(note) -> bool:
    """True for the 'BEND?' kind of note - mentions a bend but as a question.
    For logging what `note_says_bend` turned down, so nothing is dropped
    silently."""
    text = str(note or "").casefold()
    return "bend" in text and "?" in text


# A formed part the shop will NOT form. The shop forms plate under 1" thick,
# but a PO still marks a thicker plate for bending now and then - sent to us in
# error (2026-12-18). 922 FormingFinder lists such a part on the organizer's
# Bent Plates sheet anyway, grouped at the bottom with NOTES starting 'ERROR',
# and 922 Kitting skips every ERROR row, so no kit page stamps it FORMED. This
# word and this test are the contract between the two apps; a person typing
# ERROR into a row's NOTES gets the same treatment.
BENT_PLATES_ERROR = "ERROR"
_BENT_PLATES_ERROR_RE = re.compile(r"\bERROR\b", re.IGNORECASE)


def bent_plates_error(note) -> bool:
    """True when a Bent Plates NOTES cell marks the row an ERROR: the part is
    listed, but nobody forms it and 922 Kitting gives it no FORMED tag."""
    return bool(_BENT_PLATES_ERROR_RE.search(str(note or "")))


# ─────────────────────────────────────────────────────────────────────────────
# 922 tube materials + PO (QF-QU-09) reading
#
# Source-material serials classify a part's stock. STANDARD tubes are
# laser-cuttable (we expect 7000 shop-print folders for orders that contain
# them). OVERSIZED tubes are too thick for the laser (>0.375" NOM) and are cut
# elsewhere, so they do NOT imply a 7000 folder. These sets are the single
# source of truth, shared by 922_lst_organizer and batch_auditor.
# ─────────────────────────────────────────────────────────────────────────────

STANDARD_TUBE_MATERIALS = {
    '218002867', '218003095', '218004492', '218012302', '218019939',
    '218019941', '218021954', '218026206', '218026875', '218026962',
    '218033112', '218136140', '40-00-2020', '40-07-1003',
}

OVERSIZED_TUBE_MATERIALS = {
    '181361440', '218000414', '218001209', '218001975', '218002101',
    '218002191', '218002642', '218002778', '218004273', '218012555',
    '218012959',   # 6.0 X 6.0 X 0.50 NOM - saw cut, never lasered (added
                   # 2026-10-26; it was the ONLY tube serial on batches
                   # 495-507 that no list claimed, so every caller read it
                   # as "not a tube material")
    '218017859', '218018574', '218019943', '218020020', '218020119',
    '218026338', '218026500', '218032982',
}

ALL_TUBE_MATERIALS = STANDARD_TUBE_MATERIALS | OVERSIZED_TUBE_MATERIALS

# A material re-stocked under a NEW serial: {retired: current}. Both stay on
# the lists above, because the retired number is still printed on paperwork.
#
# 218003095 -> 218136140 (3.0 X 3.0 X 0.25 NOM). Carrie, 2026-10-30: "ALL the
# 3.0 x 3.0 x 0.25 tubes will be 218136140 going forward... When we pull
# repeats up from the past, we should be changing the pdfs that say 218003095
# but we haven't made that a priority." So a batch can carry BOTH numbers for
# one physical size - which is why the Material Use Tracker lists batch 505's
# under 218136140 while that PO calls it 218003095.
TUBE_MATERIAL_ALIASES = {
    '218003095': '218136140',
}


def canonical_tube_material(serial) -> str:
    """The CURRENT serial for a material, following TUBE_MATERIAL_ALIASES.

    A retired number still on an old repeat's print resolves to the one the
    floor stocks today, so one physical size is one material however the
    paperwork spells it.
    """
    s = str(serial or '').strip()
    return TUBE_MATERIAL_ALIASES.get(s, s)


def tube_class(serial) -> Optional[str]:
    """Classify a source-material serial: 'standard' (laser tube), 'oversized'
    (too thick for the laser), or None (not a tracked tube material)."""
    if serial is None:
        return None
    s = str(serial).strip()
    if s in STANDARD_TUBE_MATERIALS:
        return "standard"
    if s in OVERSIZED_TUBE_MATERIALS:
        return "oversized"
    return None


def tube_row_wins(current, candidate) -> bool:
    """Should a PO row with serial `candidate` replace `current` as a DYPN's
    source material, when the DYPN is keyed alone?

    A part built from several materials spans several PO rows - a tube plus
    its mount plates - so "the last row read wins" picks whichever row
    happens to come last. The QF-QU-09 and the Pallet & Rod Organizer order
    those rows differently: reading the organizer last-row-wins dropped 15 of
    Batch 489's 59 tubes, each re-labelled a 262028653-* mount plate
    (2026-08-27). So a tube row always wins, and otherwise the first
    non-empty serial sticks.
    """
    if tube_class(candidate):
        return not tube_class(current)
    if tube_class(current):
        return False
    return current is None and candidate is not None


def read_qf_qu_09(po_path: Path):
    """Read a 922 'PO H{n} QF-QU-09 REV C' workbook's PO sheet.

    Returns (order_to_serials, dypn_to_order_serial):
      order_to_serials       -> {order: set(source_material_serial, ...)}
      dypn_to_order_serial   -> {dypn: (order, serial)}

    Serials are stripped strings, ready to pass to tube_class(). Header row is
    located by name (ORDER / DYPN / SOURCE MATERIAL), never by position.
    """
    order_to_serials: dict[str, set] = {}
    dypn_to_order_serial: dict[str, tuple] = {}

    wb = load_workbook_resilient(po_path, data_only=True)
    try:
        ws = sheet_by_headers(wb, ['ORDER', 'DYPN', 'SOURCE MATERIAL'], name='PO')
        if ws is None:
            return order_to_serials, dypn_to_order_serial
        header_row, cols = find_header_row(ws, ['ORDER', 'DYPN', 'SOURCE MATERIAL'])
        if header_row is None:
            return order_to_serials, dypn_to_order_serial

        c_order, c_dypn, c_src = cols['ORDER'], cols['DYPN'], cols['SOURCE MATERIAL']
        for r in range(header_row + 1, ws.max_row + 1):
            def _v(c):
                v = ws.cell(r, c).value
                return str(v).strip() if v not in (None, '') else None
            order, dypn, serial = _v(c_order), _v(c_dypn), _v(c_src)
            if order:
                bucket = order_to_serials.setdefault(order, set())
                if serial:
                    bucket.add(serial)
            if order and dypn:
                # not last-row-wins: a multi-material part's tube row wins
                prev = dypn_to_order_serial.get(dypn)
                if prev is None or tube_row_wins(prev[1], serial):
                    dypn_to_order_serial[dypn] = (order, serial)
        return order_to_serials, dypn_to_order_serial
    finally:
        wb.close()


# ─────────────────────────────────────────────────────────────────────────────
# PDF helpers (PyMuPDF / fitz)
# ─────────────────────────────────────────────────────────────────────────────

# A part DRAWING carries the standard title-block boilerplate (the tolerance
# block ASA's and Electric Boat's prints share); a 922 work packet never does.
# Measured over EVERY PDF in the live 922 batch folders 2026-08-27: all four
# markers appear on 224 of 224 drawing binders and on 0 of 257 work packets.
# The packets answer instead to their own "Lead Trade" / "Work Instruction"
# text, but the absence of a title block is the cleaner test - it needs no
# guess about which packet layout a batch happens to use.
_TITLE_BLOCK_MARKERS = (
    "DO NOT SCALE DRAWING",
    "UNLESS OTHERWISE SPECIFIED",
    "ENG APPR",
    "MFG APPR",
)
# Two of four. One marker alone could plausibly appear in a packet's notes; all
# four is stricter than a scanned or oddly-encoded print can be relied on to be.
_TITLE_BLOCK_MIN_HITS = 2

# A 922 work packet identifies itself POSITIVELY. The absence of a title block
# used to stand in for "this is the packet", and that is not the same claim: a
# part SKETCH or a customer PRINT filed beside the packet carries no title
# block either, so it answered "packet" and got the stamp.
#
# Reported 2026-09-23 on Batch 494 / BN331786-R8653362-H11L, which holds both
# `BN331786 Sketch.pdf` and `BN331786.pdf`. Windows sorts the sketch FIRST -
# after the shared "BN331786", a space (0x20) precedes a dot (0x2E) - so the
# sketch was read first, showed no title block, and won. Measured across every
# PDF in the live 922 batches that day: 6 order folders were stamped on the
# wrong file and their real packets were blank.
#
# These three markers were measured over all 427 live PDFs: they appear on
# 252 of 252 work packets and on 0 of 166 drawings and 0 of 9 sketch/print
# files. "LEAD TRADE" alone covers all 252; the other two are the headers of
# the two packet layouts in use (166 "FRM 922" + 86 "DESKTOP WORK PACKAGE"),
# kept as alternates so a layout that drops one is still recognised.
_WORK_PACKET_MARKERS = (
    "LEAD TRADE",
    "FRM 922",
    "DESKTOP WORK PACKAGE",
)

# Office lock files (~$...) and stray Python temp files (tmpab12cd34.pdf) are
# not real PDFs of ours. A leftover temp PDF in an order folder would otherwise
# be picked as that order's work packet by "the first PDF in the folder".
_NOT_A_REAL_PDF_RE = re.compile(r'^(~\$|tmp[a-z0-9_]{6,}$)', re.IGNORECASE)

# Drawing binders are exported as Binder1.pdf / Binder7.pdf / BinderH9.pdf.
# This is only a RANKING hint - the title-block read is what actually decides.
_BINDER_NAME_RE = re.compile(r'^binder', re.IGNORECASE)


def is_real_pdf(path) -> bool:
    """False for Office lock files and leftover temp PDFs, which are never ours."""
    return not _NOT_A_REAL_PDF_RE.match(Path(path).stem)


_OCR_ENGINE = "unbuilt"          # None once we know it cannot be built
_OCR_DPI = 150                   # enough for a packet heading, cheap enough
_OCR_SAID = False
# Below this many characters, page 1 has no readable content of its own and is
# worth a look with the OCR reader. Not simply "empty": a flattened packet that
# TechDeck already STAMPED in an earlier batch carries the stamp as real text
# and nothing else, so `get_text()` returns about 20 characters - `BATCH: 385
# PALLET: 3`. Batch 510's XY686793 and 511's BL361287 are both that case. A
# genuine page 1 of either a packet or a drawing runs to hundreds.
_OCR_MIN_CHARS = 80


def _page_text_ocr(page, name, log=None) -> str:
    """Read a page that carries no text layer, with the bundled OCR reader.

    Some work packets reach us re-printed through Windows' "Microsoft Print To
    PDF", which turns every character into vector outlines: the page LOOKS
    normal and `get_text()` returns nothing at all, so a packet that plainly
    says `Lead Trade: 922` classified as 'other' and its order went unstamped.
    Carrie reported it 2026-11-02; it starts at batch 510 and by 514 it was 5
    orders of 36. The 31 that worked were all produced by iText, the real EB
    system - a clean split, and the producer string names the culprit.

    Best effort by design: if the reader cannot start, the caller gets "" and
    behaves exactly as it did before. Never raises.
    """
    global _OCR_ENGINE, _OCR_SAID
    if _OCR_ENGINE is None:
        return ""
    try:
        import fitz
        import numpy as np
        if _OCR_ENGINE == "unbuilt":
            # BOTH the import and the construction need guarding: RapidOCR
            # loads its engine classes by NAME out of its own config.yaml, so
            # a frozen build that did not bundle them fails HERE, not at
            # import (see 911 Inspection Dimensions, FTOURIGNY-LT 2026-09-01).
            from rapidocr_onnxruntime import RapidOCR
            if log:
                log(f"  {name} has no text in it - starting the built-in "
                    f"reader to look at the page instead (first use is slow).")
            _OCR_ENGINE = RapidOCR()
        elif log and not _OCR_SAID:
            log(f"  {name} has no text in it - reading the page instead.")
        _OCR_SAID = True
        pix = page.get_pixmap(dpi=_OCR_DPI, colorspace=fitz.csRGB, alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
            pix.height, pix.width, 3)
        result, _elapsed = _OCR_ENGINE(img)
        return " ".join(line[1] for line in (result or [])).upper()
    except Exception as exc:
        _OCR_ENGINE = None          # do not pay the failure once per PDF
        if log:
            log(f"  NOTE: the built-in reader could not start ({exc}), so "
                f"{name} stays unreadable.")
        return ""


def read_page1_text(path, log=None) -> Optional[str]:
    """Upper-cased page-1 text of `path`, or None when it cannot be read.

    None is the honest answer for an unreadable file - callers decide what to
    do with "I don't know", which is never the same as a confident verdict.

    A page carrying almost no text falls back to the bundled OCR reader
    (`_page_text_ocr`). That path only runs below `_OCR_MIN_CHARS`, so an
    ordinary batch never pays for it.
    """
    import fitz
    path = Path(path)
    try:
        ensure_local(path)
        doc = fitz.open(long_path(path))
        try:
            text = doc[0].get_text().upper()
            if len(text.strip()) >= _OCR_MIN_CHARS:
                return text
            # keep whatever little there was if the reader adds nothing
            seen = _page_text_ocr(doc[0], path.name, log=log)
            return seen if len(seen) > len(text) else text
        finally:
            doc.close()
    except Exception as exc:
        if log:
            log(f"  NOTE: couldn't read page 1 of {path.name} ({exc}).")
        return None


def classify_pdf(path, log=None) -> str:
    """What page 1 of `path` IS: 'packet', 'drawing', 'other' or 'unreadable'.

    One open answers the whole question, so no caller pays a second OneDrive
    round-trip to ask the follow-up.

    * 'packet'     - carries a work-packet marker (LEAD TRADE / FRM 922 /
                     DESKTOP WORK PACKAGE).
    * 'drawing'    - carries the ASA/EB title block.
    * 'other'      - readable, but neither: a part sketch, a customer print,
                     a scanned page with no extractable text.
    * 'unreadable' - the file would not open, or page 1 would not render.

    'other' and 'unreadable' are deliberately NOT folded into 'packet'. That
    conflation is the 2026-09-23 bug: a sketch is not a packet just because it
    is not a drawing.
    """
    text = read_page1_text(path, log=log)
    if text is None:
        return "unreadable"
    if text_is_work_packet(text):
        return "packet"
    if text_has_title_block(text):
        return "drawing"
    return "other"


def is_work_packet_pdf(path, log=None) -> bool:
    """True when page 1 of `path` is a 922 work packet (a POSITIVE test)."""
    return classify_pdf(path, log=log) == "packet"


def is_drawing_pdf(path, log=None) -> bool:
    """True when page 1 of `path` is a part DRAWING (a title-block print).

    Note this is NOT the inverse of `is_work_packet_pdf` - a sketch, a customer
    print and an unreadable file are all neither. Use `classify_pdf` when you
    need to tell those apart.
    """
    return classify_pdf(path, log=log) == "drawing"


def _squash(text: str) -> str:
    """Upper-cased with every space taken out.

    The OCR fallback in `read_page1_text` runs words together where the
    original had thin spacing - a real page came back as `FOROFFICIALUSEONLY`
    - so a marker is matched against both forms. Widening this costs nothing:
    `LEADTRADE`, `FRM922` and `DESKTOPWORKPACKAGE` do not occur by accident in
    a document that is not a work packet.
    """
    return "".join((text or "").upper().split())


def text_is_work_packet(page_text: str) -> bool:
    """The work-packet test on text you have ALREADY read."""
    text = (page_text or "").upper()
    squashed = _squash(text)
    return any(marker in text or _squash(marker) in squashed
               for marker in _WORK_PACKET_MARKERS)


def text_has_title_block(page_text: str) -> bool:
    """The title-block test on text you have ALREADY read.

    `is_drawing_pdf` opens the file for you; use this one when you are inside
    an open document anyway and a second open would cost another OneDrive
    round-trip.
    """
    text = (page_text or "").upper()
    squashed = _squash(text)
    hits = sum(1 for marker in _TITLE_BLOCK_MARKERS
               if marker in text or _squash(marker) in squashed)
    return hits >= _TITLE_BLOCK_MIN_HITS


def _ranked_order_pdfs(order_dir: Path) -> list:
    """The real PDFs in a 922 order folder, best packet candidate first.

    A PDF named for the order comes first and a Binder*.pdf last. This is only
    a READING ORDER - the page-1 read is what decides - so a packet named
    nothing like its order is still found, and the common case costs one read.
    """
    pdfs = [p for p in sorted(order_dir.iterdir())
            if is_file(p) and p.suffix.lower() == ".pdf" and is_real_pdf(p)]
    order_no = order_dir.name.split('-', 1)[0].strip().upper()

    def rank(p: Path) -> tuple:
        named_for_order = p.stem.strip().upper().startswith(order_no)
        looks_like_binder = bool(_BINDER_NAME_RE.match(p.stem))
        return (0 if named_for_order else 1, 1 if looks_like_binder else 0, p.name)

    return sorted(pdfs, key=rank)


def _why_not_packet(kind: str) -> str:
    return {"drawing": "it's a drawing (title block)",
            "other": "it carries no work-packet heading",
            "unreadable": "it wouldn't open"}[kind]


def find_work_packet(order_dir, log=None) -> Optional[Path]:
    """The work-packet PDF inside a 922 order folder ('{ORDER}-{PPN}').

    Returns None when no PDF in the folder PROVES it is a work packet -
    including a folder of drawings, a folder of sketches, and a folder whose
    PDFs will not open. Callers must treat that as "nothing to do here", never
    as "stamp the first one anyway" (v1.4.0) and never as "stamp the first one
    that isn't obviously a drawing" (v1.5.0) - both of those stamped the wrong
    file on real batches.

    Stops reading at the packet. Use `find_work_packet_report` when you also
    need to know what the OTHER files are.
    """
    for pdf in _ranked_order_pdfs(Path(order_dir)):
        kind = classify_pdf(pdf, log=log)
        if kind == "packet":
            return pdf
        if log:
            log(f"  Skipping {pdf.name} - {_why_not_packet(kind)}, so it "
                f"isn't the work packet.")
    return None


def find_work_packet_report(order_dir, log=None) -> tuple:
    """`find_work_packet`, plus what every OTHER PDF in the folder turned out
    to be: `(packet_or_None, [(path, kind), ...])`.

    Unlike `find_work_packet` this classifies EVERY PDF, including the ones
    after the packet - a stray stamp does not stop existing just because it
    sits on a file that sorts late. That is one page-1 read per PDF, which is
    what a caller that wants to clean the folder was going to pay anyway.
    """
    order_dir = Path(order_dir)
    packet = None
    others: list = []
    for pdf in _ranked_order_pdfs(order_dir):
        kind = classify_pdf(pdf, log=log)
        if kind == "packet" and packet is None:
            packet = pdf
            continue
        others.append((pdf, kind))
        if log and packet is None:
            log(f"  Skipping {pdf.name} - {_why_not_packet(kind)}, so it "
                f"isn't the work packet.")
    return packet, others


def merge_pdfs(pdfs: list[Path], out_path: Path) -> None:
    """Merge `pdfs` (in order) into a single PDF at out_path."""
    import fitz
    out = fitz.open()
    try:
        for p in pdfs:
            ensure_local(p)
            src = fitz.open(long_path(p))
            try:
                out.insert_pdf(src)
            finally:
                src.close()
        ensure_dir(Path(out_path).parent)
        out.save(long_path(out_path))
    finally:
        out.close()


def save_pdf_atomic(doc, dest_path: Path, close: bool = True) -> None:
    """Save an open fitz document and atomically replace dest_path.

    fitz cannot save in place (especially after redactions), so write to a temp
    file beside the target and os.replace it over the destination.

    ORDER MATTERS ON WINDOWS. An open fitz document keeps a handle on the file
    it was opened from, so replacing that same path while the doc is still open
    fails with ``PermissionError [WinError 5] Access is denied`` — the classic
    in-place-edit case (open a PDF, stamp it, save it back) this helper exists
    to serve. The document is therefore CLOSED before the replace, and `close`
    defaults to True: on return, `doc` is closed and must not be used or closed
    again (fitz raises ``ValueError: document closed`` on a second close).

    Pass ``close=False`` only when `doc` was built from scratch or opened from a
    DIFFERENT file than `dest_path` and you still need it afterwards — if the
    doc's own source path IS `dest_path`, it is closed anyway, because leaving
    it open cannot work.

    A failed save or replace never leaves a stray ``tmp*.pdf`` behind: partial
    temp files are cleaned up on the way out. (They are genuinely dangerous
    here — a leftover temp PDF in a 922 order folder gets picked up as that
    order's work packet by anything that takes "the first PDF in the folder".)
    """
    import fitz
    dest_path = Path(dest_path)
    ensure_dir(dest_path.parent)

    with tempfile.NamedTemporaryFile(
        suffix=".pdf", delete=False, dir=long_path(dest_path.parent)
    ) as tmp:
        tmp_path = Path(tmp.name)

    try:
        doc.save(long_path(tmp_path), incremental=False,
                 encryption=fitz.PDF_ENCRYPT_NONE)

        # Release the source handle before swapping the file underneath it.
        if close or _doc_source_is(doc, dest_path):
            try:
                doc.close()
            except Exception:
                pass

        os.replace(long_path(tmp_path), long_path(dest_path))
    except Exception:
        try:
            os.remove(long_path(tmp_path))
        except OSError:
            pass
        raise


def _doc_source_is(doc, dest_path: Path) -> bool:
    """True when `doc` was opened from `dest_path` (so it holds that handle)."""
    try:
        src = getattr(doc, "name", None)
        if not src:
            return False
        # doc.name carries whatever string opened it - possibly the \?\ form,
        # which Path.resolve() leaves in place. Strip it so a long-path doc
        # still matches its own destination.
        return _strip_long_prefix(src) == _strip_long_prefix(dest_path)
    except Exception:
        return False


# ── Color-coded PDF report ──────────────────────────────────────────────────
# The report look 922 LST Organizer introduced (v3.0): a title, a summary
# table, then red/orange/blue/green sections. Promoted here 2026-09-21 when the
# 911 LST Organizer and 902 Batch Validator wanted the same report - one home,
# so every app's report reads the same and a layout fix lands everywhere.

REPORT_COLORS = {            # RGB 0-1
    "band": (0.12, 0.31, 0.37),      # dark teal - titles + table header band
    "white": (1, 1, 1),
    "grey": (0.46, 0.46, 0.46),
    "ink": (0.10, 0.10, 0.12),
    "miss_bg": (0.97, 0.85, 0.85), "miss_tx": (0.60, 0.00, 0.00),   # red
    "rev_bg": (0.99, 0.91, 0.82), "rev_tx": (0.70, 0.37, 0.02),     # orange
    "ok_bg": (0.85, 0.93, 0.82), "ok_tx": (0.15, 0.31, 0.07),       # green
    "extra_bg": (0.82, 0.90, 0.96), "extra_tx": (0.10, 0.32, 0.55),  # blue
    "target_bg": (1.0, 0.95, 0.74),
    "group_bg": (0.86, 0.89, 0.96),
    "zebra": (0.96, 0.96, 0.97),
}


class ReportPdf:
    """Tiny top-down PDF layout helper over PyMuPDF with auto page breaks.

    `text()` writes a line, `row()` a table row (cells clipped to their column
    width, optional fill), `gap()` adds space, `save()` writes + closes. Letter
    portrait, 42pt margins. Build the whole report, then save once."""

    PW, PH, M = 612, 792, 42

    def __init__(self):
        import fitz
        self._fitz = fitz
        self.doc = fitz.open()
        self._page()

    def _page(self):
        self.p = self.doc.new_page(width=self.PW, height=self.PH)
        self.y = self.M

    def _fits(self, h):
        if self.y + h > self.PH - self.M:
            self._page()

    @staticmethod
    def _font(bold):
        return "hebo" if bold else "helv"

    def _clip(self, s, w, size, bold=False):
        s = "" if s is None else str(s)
        fn = self._font(bold)
        measure = self._fitz.get_text_length
        if measure(s, fontname=fn, fontsize=size) <= w - 6:
            return s
        while s and measure(s + "..", fontname=fn, fontsize=size) > w - 6:
            s = s[:-1]
        return s + ".."

    def gap(self, h):
        self.y += h

    def new_page(self):
        """Start the next section on a fresh page (no-op on an untouched one)."""
        if self.y > self.M:
            self._page()

    def text(self, s, size: float = 9, bold=False, color=None, dx=0):
        self._fits(size + 4)
        self.y += size
        self.p.insert_text((self.M + dx, self.y), s, fontsize=size,
                           fontname=self._font(bold),
                           color=color or REPORT_COLORS["ink"])
        self.y += 4

    def _wrap(self, s, w, size, bold=False):
        """Greedy word wrap of one cell to its column width (a single word
        wider than the column is clipped, never split mid-word)."""
        s = "" if s is None else str(s)
        fn = self._font(bold)
        measure = self._fitz.get_text_length
        lines, cur = [], ""
        for word in s.split():
            trial = f"{cur} {word}" if cur else word
            if not cur or measure(trial, fontname=fn, fontsize=size) <= w - 6:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
        return [self._clip(ln, w, size, bold) for ln in lines]

    def row(self, cells, widths, size=8.5, h=15, bold=False,
            fill=None, tcolor=None, wrap=False):
        """One table row. `wrap=True` lets a long cell run onto more lines (the
        row grows to fit) instead of being clipped with '..' - use it where
        the cell is a sentence someone has to read in full."""
        cols = [self._wrap(c, w, size, bold) if wrap
                else [self._clip(c, w, size, bold)]
                for c, w in zip(cells, widths)]
        line_h = size + 3
        h = h + line_h * (max(len(c) for c in cols) - 1)
        self._fits(h)
        x0 = self.M
        if fill is not None:
            self.p.draw_rect(
                self._fitz.Rect(x0, self.y, x0 + sum(widths), self.y + h),
                fill=fill, width=0)
        x = x0
        first = self.y + (h - line_h * (max(len(c) for c in cols) - 1)) - 4.5
        for lines, w in zip(cols, widths):
            for k, ln in enumerate(lines):
                self.p.insert_text((x + 3, first + k * line_h), ln,
                                   fontsize=size, fontname=self._font(bold),
                                   color=tcolor or REPORT_COLORS["ink"])
            x += w
        self.y += h

    def header_row(self, cells, widths, size=8.5, h=16):
        """The white-on-teal column header every report table opens with."""
        self.row(cells, widths, size=size, h=h, bold=True,
                 fill=REPORT_COLORS["band"], tcolor=REPORT_COLORS["white"])

    def save(self, path):
        """Write the report (long-path safe, parent folder created) + close."""
        path = Path(path)
        ensure_dir(path.parent)
        try:
            self.doc.save(long_path(path), garbage=3, deflate=True)
        finally:
            self.doc.close()


# ─────────────────────────────────────────────────────────────────────────────
# Windows long paths (MAX_PATH)
#
# Win32 caps a path at 260 characters unless it is handed over in the
# extended-length form ``\\?\C:\...``. The Pilot Program tree eats most of
# that budget before a plugin adds anything:
#
#   C:\Users\<user>\American Steel & Alum\Communication site - Electric Boat
#   ASA Docs\Pilot Program\1. 1000129724 - Strategic Partnership, Steel
#   Processing Offload\VTDX Award Records\1000129724 SSPO Award 13\...
#
# ...is already ~190 chars, so a descriptive output filename tips it over and
# the write dies with ``FileNotFoundError [Errno 2] No such file or
# directory`` — pointing at a folder that plainly exists. Bit 911 SSPO Award
# Review at 277 chars (DESKTOP-DD35L5F, 2026-08-21); the user "fixed" it by
# renaming the award folder to something shorter, which is not a fix.
#
# Windows 10+ CAN lift the cap process-wide (registry LongPathsEnabled=1 AND a
# longPathAware manifest), but the registry half belongs to corporate IT and is
# off on some machines — so we never rely on it. `long_path()` is the fix that
# works everywhere: prefix the path, and Win32 skips the check entirely.
#
# Gotchas the prefix brings with it, all handled below:
#   * It disables ALL path normalization — the path must be absolute, use
#     backslashes, and contain no "." / ".." components.
#   * UNC shares take a different spelling: \\server\share -> \\?\UNC\server\share
#   * os.makedirs() walks up to the root and chokes on the "\\?" head, so
#     `ensure_dir()` prefixes only the final mkdir of each level.
# ─────────────────────────────────────────────────────────────────────────────

# Prefix well short of 260: the caller may append a suffix (".tmp", a temp
# name beside the target), and a directory at 250 still has to hold filenames.
_LONG_PATH_THRESHOLD = 240
B_SLASH = chr(92)
_UNC_PREFIX = "\\\\?\\UNC\\"
_DOS_PREFIX = "\\\\?\\"


def long_path(path) -> str:
    """Return `path` as a string Windows will accept past the 260-char cap.

    Short paths come back unchanged (the ``\\\\?\\`` form is stricter — no
    relative segments, no forward slashes — so we only reach for it when the
    length actually calls for it). Non-Windows returns the path untouched.

    Wrap the path at the moment of the call, not in the variable:

        wb.save(sdk.long_path(out_path))          # openpyxl / zipfile
        doc.save(sdk.long_path(tmp))              # fitz
        shutil.copy2(sdk.long_path(src), sdk.long_path(dest))

    The SDK helpers (`save_workbook`, `copy_resilient`, `save_pdf_atomic`,
    `merge_pdfs`, the resilient loaders, `ensure_dir`) already do this, so
    prefer them over raw calls — see Hard Rule 14.
    """
    text = str(path)
    if os.name != "nt" or text.startswith(_DOS_PREFIX):
        return text
    if len(text) < _LONG_PATH_THRESHOLD:
        return text
    # The prefix bypasses normalization, so normalize FIRST: absolute,
    # backslashes, no "." / ".." left in it.
    text = os.path.abspath(text)
    if text.startswith("\\\\"):          # UNC share: \\server\share\...
        return _UNC_PREFIX + text[2:]
    return _DOS_PREFIX + text


def _strip_long_prefix(path) -> str:
    """The inverse of `long_path` for comparisons: a resolved, normalized path
    with any extended-length prefix removed, so a string that went through
    `long_path` still compares equal to one that did not."""
    text = str(path)
    if text.startswith(_UNC_PREFIX):
        text = B_SLASH * 2 + text[len(_UNC_PREFIX):]
    elif text.startswith(_DOS_PREFIX):
        text = text[len(_DOS_PREFIX):]
    try:
        text = str(Path(text).resolve())
    except OSError:
        text = os.path.abspath(text)
    text = text.rstrip(B_SLASH + "/")
    return text.lower() if os.name == "nt" else text


def ensure_dir(path) -> Path:
    """makedirs(exist_ok=True) that survives paths past 260 characters.

    ``os.makedirs`` recurses toward the drive root, so handing it a prefixed
    path makes it try to create ``\\\\?`` and raise WinError 123. Instead we
    walk DOWN the missing levels and prefix each individual mkdir. Returns the
    directory as a Path (unprefixed, for normal use afterwards).
    """
    path = Path(path)
    missing = []
    probe = path
    while not os.path.isdir(long_path(probe)):
        missing.append(probe)
        parent = probe.parent
        if parent == probe:              # hit the drive root
            break
        probe = parent
    for level in reversed(missing):
        try:
            os.mkdir(long_path(level))
        except FileExistsError:
            pass
    return path
def exists(path) -> bool:
    """`Path.exists()` that still tells the truth past 260 characters.

    This one fails SILENTLY, which makes it the nastiest member of the
    MAX_PATH family: Win32 refuses the over-length path, Python swallows the
    OSError, and `exists()` answers False for a file that is sitting right
    there. Every `if not dest.exists(): <create it>` guard then fires on a
    file it should have skipped — so the deeper the folder, the more likely a
    plugin quietly overwrites work (922 Setup's "REV C is never overwritten"
    promise rides on exactly that guard).

    Use `sdk.exists` / `sdk.is_file` / `sdk.is_dir` for anything under the
    OneDrive tree (Hard Rule 14)."""
    return os.path.exists(long_path(path))


def is_file(path) -> bool:
    """`Path.is_file()`, long-path safe. See `exists`."""
    return os.path.isfile(long_path(path))


def is_dir(path) -> bool:
    """`Path.is_dir()`, long-path safe. See `exists`."""
    return os.path.isdir(long_path(path))


def files_in(folder, suffix: str = "") -> list:
    """The files directly inside `folder`, sorted, long-path safe.

    `Path(folder).glob("*.pdf")` lists through the plain path, so past the
    260-character cap it can come back empty for a folder full of files - and
    "no files" usually reads as "nothing to do yet", not as an error. This
    lists through `long_path` and hands back ordinary Paths under `folder`.

    `suffix` keeps names ending in it, any case (".pdf"). A folder that is
    not there gives []. Not recursive."""
    folder = Path(folder)
    try:
        with os.scandir(long_path(folder)) as entries:
            names = [e.name for e in entries if e.is_file()]
    except (FileNotFoundError, NotADirectoryError):
        return []
    want = suffix.lower()
    return sorted(folder / n for n in names if n.lower().endswith(want))





def save_workbook(wb, path, log=None) -> Path:
    """Save an openpyxl Workbook to `path`, long-path safe and lock-aware.

    Three things every plugin workbook write needs and kept forgetting:
      * the parent folder exists (`ensure_dir`),
      * the path survives MAX_PATH (`long_path`) — otherwise openpyxl's
        zipfile write dies with a baffling "No such file or directory" on a
        folder that is right there,
      * a destination the user has open in Excel raises the clear
        `locked_file_error` instruction instead of a raw Errno 13.

    Use this for EVERY `wb.save(...)` that lands under the OneDrive tree
    (Hard Rule 14). Returns the destination Path.
    """
    path = Path(path)
    ensure_dir(path.parent)
    try:
        wb.save(long_path(path))
    except Exception as exc:
        if _is_share_lock(exc):
            raise locked_file_error(path, exc) from exc
        raise
    if log:
        log(f"Saved: {path.name}")
    return path


# ─────────────────────────────────────────────────────────────────────────────
# OneDrive cloud-placeholder resilience
#
# On a Files-On-Demand tree, a file can EXIST (metadata is local — .exists(),
# globs, and size checks all pass) while its CONTENT is cloud-only. If the
# OneDrive client can't download it on demand, reads fail — openpyxl/zipfile
# raise OSError [Errno 22] "Invalid argument" on a workbook that is plainly
# sitting right there. Bit FormingFinder on a freshly-synced machine (the
# Batch 481 PO workbook, v0.8.6.1 debug report NRAPINI-LT).
# ─────────────────────────────────────────────────────────────────────────────

_CLOUD_ATTRS = (
    0x00001000  # FILE_ATTRIBUTE_OFFLINE
    | 0x00040000  # FILE_ATTRIBUTE_RECALL_ON_OPEN
    | 0x00400000  # FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)


def is_cloud_placeholder(path) -> bool:
    """True if `path` is a OneDrive cloud-only / recall-on-access placeholder."""
    try:
        attrs = os.stat(long_path(path)).st_file_attributes
    except (OSError, AttributeError):
        return False
    return bool(attrs & _CLOUD_ATTRS)


def hydrate_cloud_file(path, log=None, attempts: int = 3, delay: float = 1.5,
                       should_stop=None) -> None:
    """Force OneDrive to download a cloud-only file by reading it end to end.

    Raises RuntimeError with user-actionable instructions if the content
    still can't be pulled (OneDrive client stopped, signed out, or offline).

    `should_stop` (optional zero-arg callable) is polled between 1 MiB chunks;
    when it returns True the read stops and the function returns quietly —
    used by the background prefetcher so a cancelled run doesn't keep pulling
    a half-downloaded file. Foreground callers leave it unset.
    """
    path = Path(path)
    last_err = None
    for attempt in range(1, attempts + 1):
        try:
            with open(long_path(path), "rb") as fh:
                while fh.read(1024 * 1024):
                    if should_stop is not None and should_stop():
                        return
            return
        except OSError as exc:
            last_err = exc
            if log:
                log(f"OneDrive download attempt {attempt}/{attempts} failed: {exc}")
            time.sleep(delay)
    raise UserFacingError(
        problem=f"'{path.name}' is stored only in the cloud and Windows "
                f"couldn't download it.",
        fix="Make sure OneDrive is running and signed in, then try again. To "
            "avoid this, right-click the folder in File Explorer and choose "
            "'Always keep on this device'.",
        detail=str(path),
    ) from last_err


def ensure_local(path, log=None) -> None:
    """Make sure `path`'s CONTENT is on disk before a library reads it.

    No-op for normal files; for a OneDrive cloud-only placeholder it forces
    the download (with retries) or raises a user-actionable RuntimeError.
    Call immediately before fitz.open / PdfReader / pd.read_excel / text
    reads of anything under the OneDrive tree (Hard Rule 13)."""
    if is_cloud_placeholder(path):
        if log:
            log(f"'{Path(path).name}' is cloud-only - asking OneDrive to download it...")
        hydrate_cloud_file(path, log=log)


class PrefetchHandle:
    """Handle returned by prefetch_paths(). stop() ends the background work;
    the counters are informational (hydrated = files actually downloaded)."""

    def __init__(self):
        import threading
        self._stop = threading.Event()
        self._threads: list = []
        self.checked = 0
        self.hydrated = 0

    def stop(self) -> None:
        """Ask the background workers to finish up. Returns immediately."""
        self._stop.set()

    def done(self) -> bool:
        return all(not t.is_alive() for t in self._threads)


def prefetch_paths(paths, cancel_event=None, max_workers: int = 3) -> PrefetchHandle:
    """Hydrate OneDrive cloud-only files in the BACKGROUND, best-effort.

    The streaming trick: start this the moment a folder pick tells you which
    files the run will read, and the downloads overlap the prompts the user is
    still answering (and the run's own serial work). By the time the read
    loops arrive, content is local and ensure_local is a single stat call.

    - `paths` may be any iterable of paths; a lazy generator such as
      `folder.rglob('*.pdf')` is ideal — the directory walk itself then also
      happens off-thread.
    - Never raises and never blocks the caller. A file that fails to hydrate
      is simply left for the foreground read to handle exactly as today, with
      the resilient loaders' retries and user-facing messages (Hard Rule 13
      call sites keep their ensure_local either way).
    - Stops early when the plugin's `cancel_event` is set or handle.stop() is
      called — checked between files and between 1 MiB chunks of each file.
    - `max_workers` stays small on purpose: hydration is a full-content
      download through the OneDrive client, and flooding the sync engine just
      moves the queue around.
    """
    import queue
    import threading

    handle = PrefetchHandle()

    def _stopping() -> bool:
        return handle._stop.is_set() or (cancel_event is not None
                                         and cancel_event.is_set())

    q: "queue.Queue" = queue.Queue(maxsize=max_workers * 2)
    _SENTINEL = object()

    def _put(item) -> bool:
        # Bounded put that can't wedge the producer thread forever if the
        # workers have already bailed out after a stop/cancel.
        while True:
            try:
                q.put(item, timeout=0.5)
                return True
            except queue.Full:
                if _stopping():
                    return False

    def _producer():
        try:
            for p in paths:
                if _stopping() or not _put(p):
                    break
        except Exception:
            pass  # a dying generator must not kill the app
        finally:
            for _ in range(max_workers):
                if not _put(_SENTINEL):
                    break

    def _worker():
        while True:
            item = q.get()
            if item is _SENTINEL or _stopping():
                break
            handle.checked += 1
            try:
                if is_cloud_placeholder(item):
                    # Single attempt, no retries: this is opportunistic. The
                    # foreground read keeps the full retry + error messaging.
                    hydrate_cloud_file(item, attempts=1, should_stop=_stopping)
                    handle.hydrated += 1
            except Exception:
                pass

    threads = [threading.Thread(target=_producer, daemon=True,
                                name="techdeck-prefetch-scan")]
    threads += [threading.Thread(target=_worker, daemon=True,
                                 name=f"techdeck-prefetch-{i}")
                for i in range(max_workers)]
    handle._threads = threads
    for t in threads:
        t.start()
    return handle


def locked_file_error(path, cause: Exception | None = None) -> "UserFacingError":
    """A UserFacingError for a file Windows won't let us read because another
    program holds it open — PermissionError / [Errno 13].

    This is a DIFFERENT failure from the cloud-only placeholder (Errno 22 /
    BadZipFile, handled by ensure_local): here the file's content is on disk,
    but Excel/Acrobat has it open, or a OneDrive co-author locked it. No
    amount of retrying or copy-to-temp helps — the first opener chose the
    share mode — so the only fix is for the user to close the file. Bit
    902 DXF Prep when the pricing .xlsm was open in Excel (Errno 13,
    CPENG_TOWERPC, v0.8.6.8)."""
    path = Path(path)
    return UserFacingError(
        problem=f"'{path.name}' is open in another program (usually Excel), so "
                f"TechDeck can't read it.",
        fix=f"Close the file everywhere it's open, then run again. If it stays "
            f"stuck, delete the '~${path.stem}' file in that folder.",
        detail=str(path),
    )


def _is_share_lock(exc: Exception) -> bool:
    """True for a Windows sharing-violation / permission-denied read
    (PermissionError, or any OSError with errno 13). NOT a cloud placeholder
    (that's errno 22)."""
    return isinstance(exc, PermissionError) or getattr(exc, "errno", None) == 13


def _resilient_read(op, path, log=None):
    """The ONE body behind the resilient Excel loaders (they were three
    hand-copied 15-line twins that had already drifted into three spellings
    of the same guard).

    Flow: hydrate a cloud-only placeholder up front (sequential read — the
    recall path OneDrive actually honors; zipfile's backwards seek can stall
    the recall for 60s+ and then fail), then run `op`. On failure:
      * PermissionError / Errno 13 — the file is open in Excel; retrying
        can't help, so raise locked_file_error's clear instruction.
      * The placeholder signature — OSError [Errno 22], or BadZipFile
        (zipfile's end-of-central-directory reader CATCHES that OSError and
        re-raises it as "File is not a zip file", so the failure wears two
        disguises) — while the file still stats as a placeholder: hydrate
        and retry `op` once.
      * Anything else re-raises untouched.
    """
    import zipfile
    ensure_local(path, log=log)
    try:
        return op()
    except Exception as exc:
        if _is_share_lock(exc):
            raise locked_file_error(path, exc) from exc
        if not isinstance(exc, (OSError, zipfile.BadZipFile)) \
                or not is_cloud_placeholder(path):
            raise
        if log:
            log(f"'{Path(path).name}' is cloud-only - asking OneDrive to download it...")
        hydrate_cloud_file(path, log=log)
        return op()


def load_workbook_resilient(path, log=None, **kwargs):
    """openpyxl.load_workbook that survives OneDrive cloud-only placeholders
    AND turns a locked-open workbook into a clear instruction (not a crash).

    The placeholder failure wears two disguises — OSError [Errno 22], and
    zipfile.BadZipFile ("File is not a zip file"; bit 911 Setup that way,
    v0.8.6.5, LAPTOP-1AMLBK7B). A workbook the user still has open in Excel
    fails with PermissionError [Errno 13] instead — surfaced as
    `locked_file_error` so they know to close it (bit 902 DXF Prep,
    v0.8.6.8). Mechanics in `_resilient_read`. Use this for ANY workbook
    under the OneDrive tree (Hard Rule 13)."""
    import openpyxl
    return _resilient_read(
        lambda: openpyxl.load_workbook(long_path(path), **kwargs), path, log=log)


def read_excel_resilient(path, log=None, **kwargs):
    """pandas.read_excel that survives OneDrive placeholders and reports a
    locked-open workbook clearly — the pandas sibling of
    `load_workbook_resilient`. Pass the same args you'd give pd.read_excel
    (sheet_name, header, usecols, ...). Use for ANY user-editable workbook
    read via pandas (Hard Rule 13)."""
    import pandas as pd
    return _resilient_read(
        lambda: pd.read_excel(long_path(path), **kwargs), path, log=log)


def open_excel_resilient(path, log=None):
    """pandas.ExcelFile opened resiliently (placeholder hydrate + locked-open
    message). Returns a pd.ExcelFile whose sheets you then read with
    pd.read_excel(xls, sheet_name=...) — the file lock bites at open time, so
    the returned handle reads sheets without re-touching the lock."""
    import pandas as pd
    return _resilient_read(lambda: pd.ExcelFile(long_path(path)), path, log=log)


def copy_resilient(src, dest, log=None):
    """shutil.copy2 that hydrates a cloud-only source first and reports a
    locked-open file clearly instead of crashing with a raw Errno 13.

    The copy-to-temp pattern (stage a live workbook, then read/edit the copy so
    Excel never sees the synced path) still fails at the COPY if the user has
    the source open in Excel — same PermissionError class as a direct read.
    On a lock we name the actual culprit: usually the source, but on a
    write-back it's the destination. Returns the destination Path."""
    src, dest = Path(src), Path(dest)
    ensure_local(src, log=log)
    try:
        ensure_dir(dest.parent)
        shutil.copy2(long_path(src), long_path(dest))
        return dest
    except Exception as exc:
        if not _is_share_lock(exc):
            raise
        # Which side is locked? If we can't even read the source, it's the
        # source; otherwise the open handle is on the destination.
        culprit = dest
        try:
            with open(long_path(src), "rb") as fh:
                fh.read(1)
        except OSError:
            culprit = src
        raise locked_file_error(culprit, exc) from exc


# ─────────────────────────────────────────────────────────────────────────────
# Office over COM (Excel, Word)
#
# A busy Office app ("call rejected by callee") is not an error to give up on;
# it means "ask again in a moment". COM only asks again if the CALLING thread
# has an IMessageFilter registered, and pywin32 cannot register one, so we do
# it here with ctypes. Without it the failure can be SILENT: pywin32 wraps each
# object Excel hands back by asking it for its type info, and when that one
# call is rejected it quietly builds a wrapper with no type info. On such a
# wrapper `rng.Copy` RUNS Copy and returns True, so `rng.Copy()` dies as
# "'bool' object is not callable" (911 Setup, LAPTOP-1AMLBK7B, 2026-12-01,
# reproduced with a modal Excel). Every plugin starts Office through
# `start_office_app`; gate E18.
# ─────────────────────────────────────────────────────────────────────────────

OFFICE_BUSY_RETRY_MS = 30_000   # keep asking a busy Office app this long...
_OFFICE_RETRY_EVERY_MS = 200    # ...this far apart (>= 100 = wait, then retry)
_office_busy_retries = 0        # calls that were retried (tests + diagnostics)


def _office_retry_delay(elapsed_ms: int) -> int:
    """IMessageFilter::RetryRejectedCall's answer: milliseconds to wait before
    COM retries the rejected call, or 0xFFFFFFFF (-1) to give up and let the
    call fail. Retried whatever the reject type: Office answers "busy" with
    both SERVERCALL_RETRYLATER and SERVERCALL_REJECTED."""
    if elapsed_ms >= OFFICE_BUSY_RETRY_MS:
        return 0xFFFFFFFF
    return _OFFICE_RETRY_EVERY_MS


def _build_message_filter():
    """A static IMessageFilter COM object, built once and never freed: its
    AddRef/Release are no-ops, so COM can hold it on any number of threads."""
    import ctypes
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    def _iid(text):
        g = _GUID()
        ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
        return bytes(g)

    known = {_iid("{00000000-0000-0000-C000-000000000046}"),    # IUnknown
             _iid("{00000016-0000-0000-C000-000000000046}")}    # IMessageFilter
    e_nointerface = -2147467262                                 # 0x80004002

    qi_t = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                              ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
    ref_t = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)
    incoming_t = ctypes.WINFUNCTYPE(wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                    ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
    retry_t = ctypes.WINFUNCTYPE(wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                                 wintypes.DWORD, wintypes.DWORD)
    pending_t = ctypes.WINFUNCTYPE(wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD)

    def query_interface(this, riid, ppv):
        if bytes(riid.contents) in known:
            ppv[0] = this
            return 0
        ppv[0] = None
        return e_nointerface

    def retry_rejected_call(this, callee, elapsed_ms, reject_type):
        global _office_busy_retries
        delay = _office_retry_delay(elapsed_ms)
        if delay != 0xFFFFFFFF:
            _office_busy_retries += 1
        return delay

    class _VTable(ctypes.Structure):
        _fields_ = [("QueryInterface", qi_t), ("AddRef", ref_t), ("Release", ref_t),
                    ("HandleInComingCall", incoming_t),
                    ("RetryRejectedCall", retry_t), ("MessagePending", pending_t)]

    class _Filter(ctypes.Structure):
        _fields_ = [("lpVtbl", ctypes.POINTER(_VTable))]

    vtable = _VTable(qi_t(query_interface), ref_t(lambda this: 1),
                     ref_t(lambda this: 1),
                     incoming_t(lambda *a: 0),       # SERVERCALL_ISHANDLED
                     retry_t(retry_rejected_call),
                     pending_t(lambda *a: 2))        # PENDINGMSG_WAITDEFPROCESS
    # The vtable rides on the object so the callbacks live as long as it does.
    obj = _Filter(ctypes.pointer(vtable))
    obj._keep = vtable
    return obj


_message_filter = None


def retry_when_office_busy() -> bool:
    """Make COM calls from THIS thread wait out a busy Office app (up to
    OFFICE_BUSY_RETRY_MS) instead of failing. Call after
    pythoncom.CoInitialize(), on the thread that drives Office;
    `start_office_app` does it for you. Safe to call again (it just
    re-registers). False when it could not register (not an STA thread, COM
    not initialised, not Windows): Office still works, just without the retry."""
    global _message_filter
    try:
        import ctypes
        if _message_filter is None:
            _message_filter = _build_message_filter()
        ctypes.oledll.ole32.CoRegisterMessageFilter(ctypes.byref(_message_filter), None)
        return True
    except Exception:
        return False


def start_office_app(prog_id: str = "Excel.Application", *, early_bound: bool = False):
    """Start Excel or Word over COM, made safe for a busy app. THE way a plugin
    starts Office (gate E18).

    Call after pythoncom.CoInitialize() on the same thread, and Quit() the app
    when done, exactly as before. Default: `DispatchEx`, a fresh, isolated,
    late-bound instance that never touches a workbook the user has open.
    `early_bound=True` uses gencache.EnsureDispatch (Word's cover pages)."""
    import win32com.client
    retry_when_office_busy()
    if early_bound:
        return win32com.client.gencache.EnsureDispatch(prog_id)
    return win32com.client.DispatchEx(prog_id)


# ─────────────────────────────────────────────────────────────────────────────
# Power Automate webhook helpers
#
# One JSON POST + one preview-file writer, shared by every plugin that talks
# to a Power Automate flow (922 Setup card creation, 922 Batch Repeater
# REPEAT tagging). Centralized per the Fix Protocol so logging, timeouts and
# error wording stay identical across callers.
# ─────────────────────────────────────────────────────────────────────────────

def post_webhook(url: str, payload: dict, log) -> bool:
    """POST `payload` as JSON to a Power Automate webhook. Returns True on a
    2xx response; logs the failure (and the flow's response body, truncated)
    otherwise. `requests` is bundled (the updater uses it) and respects
    corporate proxies.

    In a 922 sandbox run nothing is sent: the payload is previewed to
    last_sandbox_webhook_payload.json and the call reports success, so the
    app's own flow carries on exactly as after a real post."""
    if sandbox_922_root() is not None:
        log("SANDBOX: webhook NOT sent - payload previewed instead.")
        write_payload_preview(payload, "last_sandbox_webhook_payload.json", log)
        return True

    import requests

    try:
        resp = requests.post(url, json=payload, timeout=60)
    except requests.exceptions.RequestException as exc:
        log(f"ERROR: could not reach the webhook: {exc}")
        log("Check the URL in Settings, your network/VPN, and that the flow is on.")
        return False

    if 200 <= resp.status_code < 300:
        log(f"Webhook accepted the request (HTTP {resp.status_code}).")
        body = (resp.text or "").strip()
        if body:
            log(f"Response: {body[:500]}")
        return True

    log(f"ERROR: webhook returned HTTP {resp.status_code}.")
    log(f"Response: {(resp.text or '')[:500]}")
    return False


def write_payload_preview(payload: dict, filename: str, log) -> None:
    """Save a webhook payload to %LOCALAPPDATA%/TechDeck/<filename> so a dry
    run leaves something inspectable (and replayable into the flow's test
    pane). Failures only log — a preview must never kill the run."""
    import json as _json
    import os
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    out = Path(base) / "TechDeck" / filename
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            _json.dump(payload, fh, indent=2)
        log(f"Preview written to: {out}")
    except OSError as exc:
        log(f"(Could not write preview file: {exc})")


# ─────────────────────────────────────────────────────────────────────────────
# Two-way flows (Power Automate Premium)
#
# `post_webhook` above is the one-way shout: it reports that the flow ACCEPTED
# the message, not that the work happened. On Batch 488 every card died inside
# the flow at 858 ms while TechDeck logged DONE. A two-way flow answers, so the
# app can report the truth.
#
# Re-exported from techdeck.core.flow_client so a plugin only ever imports the
# SDK. NEVER call a two-way flow URL with `requests` directly from a plugin:
# the timeout, the fallback, the command_id and the outbox all live in that one
# helper, and a direct call silently opts out of every one of them.
#
#     answer = sdk.ask_flow(url, "post_cards", {"batch": 493},
#                           fallback={"created": 0}, log=log)
#     if not answer.reached:
#         log("The flow is down - posting the old way.")   # the fallback path
#     elif answer.rejected:
#         log(f"The flow said no: {answer.message}")
#     else:
#         log(f"Created {answer.data.get('created')} cards.")
#
# Rules, the gotchas and the flow-side contract: docs/TWO_WAY_FLOW_CLIENT.md.
# ─────────────────────────────────────────────────────────────────────────────

from techdeck.core.flow_client import (  # noqa: E402  (deliberately late)
    FlowAnswer,
    REASON_BAD_ANSWER,
    REASON_DRY_RUN,
    REASON_FLOW_ERROR,
    REASON_NOT_CONFIGURED,
    REASON_SANDBOX,
    REASON_UNREACHABLE,
    ask_flow,
    build_envelope,
    flow_cache_clear,
    flow_cache_get,
    flow_cache_put,
    flush_outbox,
    new_command_id,
    outbox_depth,
    post_payload,
    queue_command,
)
from techdeck.core.flow_client import (  # noqa: E402
    CARD_POST_TIMEOUT_S,
    REASON_NO_ANSWER,
    REASON_TIMED_OUT,
)


# ─────────────────────────────────────────────────────────────────────────────
# Card posts that tell the truth
#
# The four card flows (922 Setup's cards, its pallet and material labels,
# 911 Teams Cards, the 922 Repeat Tagger) all did the same thing: POST, get a
# 2xx, log DONE. A 2xx means the flow ACCEPTED the message. On Batch 488 every
# run died inside the flow at 858 ms and TechDeck logged DONE for 35 cards that
# never existed.
#
# `post_cards` posts the plugin's own payload unchanged — these flows have a
# live contract and installed TechDecks pointed at them — and reads a counts
# answer if the flow has been taught to give one:
#
#     {"ok": true, "reason": "created",
#      "message": "<one sentence for the user>",
#      "data": {"created": 31, "skipped": 4, "failed": 1,
#               "failures": ["BATCH 493: 1234-5 - label slot missing"],
#               "job_id": "<for a post too big to finish in 120 s>"}}
#
# Until a flow has its Response action, a bare 2xx comes back and the plugin
# reports exactly what it reports today. No flow change is required for this
# code to ship, and no installed version breaks when one is upgraded.
# ─────────────────────────────────────────────────────────────────────────────

class CardPost(NamedTuple):
    """What really happened to a card post.

    `delivered` is the old `post_webhook` boolean: the flow took the request.
    `knows` is the new part — whether the flow told us what it DID with it.
    The counts are None while a flow still cannot answer, which is why no
    caller may print a count without checking.
    """
    delivered: bool
    knows: bool
    answer: "FlowAnswer"
    created: Optional[int] = None
    skipped: Optional[int] = None
    failed: Optional[int] = None

    @property
    def failures(self) -> list:
        """Per-card failure lines the flow sent back, if any."""
        raw = self.answer.data.get("failures")
        return [str(x) for x in raw] if isinstance(raw, list) else []

    @property
    def failed_titles(self) -> list:
        """The titles of the cards the flow could NOT create — the machine-
        readable twin of `failures`. This is what lets a plugin record only
        the cards that really exist, so a re-run offers the rest instead of
        treating a partial post as a complete one."""
        raw = self.answer.data.get("failed_titles")
        return [str(x) for x in raw] if isinstance(raw, list) else []

    @property
    def job_id(self) -> str:
        """Set when the flow took the work but could not finish inside the
        platform's 120 s answer window, so the app must ask again later."""
        return str(self.answer.data.get("job_id") or "")

    def headline(self, requested: Optional[int] = None,
                 subject: str = "card") -> str:
        """The one line a plugin prints to end the post. It carries its own
        verdict word, so every card plugin reports a post the same way and
        none of them can claim more than the flow actually said."""
        if self.answer.reason == REASON_FLOW_ERROR:
            # The flow broke partway. We do NOT know how far it got, so this
            # must not claim nothing was created.
            return (f"FAILED - the flow errored. Some {subject}s may have been "
                    f"created; check Teams before running it again.")
        if not self.delivered:
            return (f"FAILED - see the errors above. The {subject}s were "
                    f"not created.")
        n = "" if requested is None else f"{requested} "
        if self.answer.reason == REASON_SANDBOX:
            return (f"DONE (sandbox). {n}{subject}(s) were previewed, not "
                    f"posted.")
        if self.answer.reason == REASON_TIMED_OUT:
            # The flow has the request and is very likely still working. The
            # live card flow runs ~71 s against a 120 s answer window, so this
            # is the realistic case, not a corner one.
            return (f"The flow took the request for {n}{subject}(s) but had "
                    f"not finished in time. Check Teams - they may still be "
                    f"on their way.")
        if not self.knows:
            # The honest version of today's message: we asked, and that is all
            # we know. Never "created". The post itself already logged that the
            # flow cannot report back, and the caller adds its own "check the
            # board" line, so neither is repeated here.
            return f"DONE. Requested {n}{subject}(s)."
        if not self.answer.ok:
            said = self.answer.message or "the flow declined the request"
            return f"NOT DONE: {said}"
        parts = []
        if self.created is not None:
            parts.append(f"{self.created} {subject}(s) created")
        if self.skipped:
            parts.append(f"{self.skipped} already there")
        if self.failed:
            parts.append(f"{self.failed} FAILED")
        if not parts:
            return f"DONE. {self.answer.message or 'The flow did the work.'}"
        return "DONE. " + ", ".join(parts) + "."


def post_cards(url: str, payload: dict, log, *, what: str = "cards",
               params: Optional[dict] = None, subject: str = "card",
               timeout: float = CARD_POST_TIMEOUT_S) -> CardPost:
    """POST a card payload and report what the flow really did.

    A drop-in for `post_webhook` at a card call site: branch on
    `result.delivered` exactly as on the old boolean, and print
    `result.headline(requested)` instead of a hand-written DONE line.

    Anything the flow reports as failed, or any rejection, marks the run ⚠
    here — so no card plugin can forget to, and a partial post stops looking
    like a clean success.
    """
    answer = post_payload(url, payload, label=what, log=log, timeout=timeout,
                          expect_answer=False)
    # A sandbox run counts as delivered on purpose: nothing was sent, and the
    # plugin must carry on exactly as after a real post so the sandbox
    # exercises the whole path.
    #
    # A TIMED-OUT post counts too, and that one matters: the flow has the
    # request and is probably still creating the cards. Reporting it as a
    # failure would send the user off to re-run a job that is already running.
    delivered = answer.reached or answer.reason in (REASON_NO_ANSWER,
                                                    REASON_SANDBOX,
                                                    REASON_TIMED_OUT)
    result = CardPost(
        delivered=delivered,
        knows=answer.reached,
        answer=answer,
        created=_as_count(answer.data.get("created")),
        skipped=_as_count(answer.data.get("skipped")),
        failed=_as_count(answer.data.get("failed")),
    )

    if result.knows:
        for line in result.failures:
            log(f"  ! {line}")
        if result.job_id:
            log(f"The flow is still working (job {result.job_id}).")
        trouble = ""
        if not answer.ok:
            trouble = answer.message or f"the flow declined the {what} post"
        elif result.failed:
            trouble = (f"{result.failed} {subject}(s) were not created - "
                       f"see the lines above.")
        if trouble and params is not None:
            set_run_outcome(params, RUN_OUTCOME_WARNING, trouble)
    elif answer.reason == REASON_TIMED_OUT and params is not None:
        # Not a failure, but not a clean success either: nobody knows yet
        # whether the cards exist.
        set_run_outcome(
            params, RUN_OUTCOME_WARNING,
            f"The {what} flow did not finish in time - check Teams before "
            f"running it again.")
    return result


def _as_count(value) -> Optional[int]:
    """A count from a flow answer, or None when the flow did not send one.
    Power Automate will hand back a string for a number often enough that
    int(value) is worth the try."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
