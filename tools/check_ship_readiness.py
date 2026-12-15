"""TechDeck ship-readiness checker.

Verifies that every plugin in the repo will work "out of the box" in the
FROZEN (PyInstaller) build, not just in dev. Run from the repo root:

    python tools\\check_ship_readiness.py          # static checks only
    python tools\\check_ship_readiness.py --load   # + actually load every plugin
                                                   #   through PluginLoader like the app does

build.ps1 runs this (with --load) before PyInstaller and aborts the build on
any error, so a plugin that would fail on a colleague's machine can never ship.

Why this exists: dev mode (python -m techdeck) sees the full source tree, so a
plugin import like `techdeck.core.plugin_window` always works on the dev box.
The frozen exe only contains modules PyInstaller's static analysis reached from
techdeck/__main__.py plus the spec's `hiddenimports`. Anything a plugin imports
that isn't in that set raises at validation time on every user's machine
("missing dependency: No module named ..."). This bit plugin_sdk first, then
plugin_window (Customer DXF Quoting, v0.8.6). This tool closes that gap for
good (CLAUDE.md Hard Rule 8).

Checks (E = error, fails the build; W = warning):
  E1  plugin.json parses, is an object, id matches the folder name
  E2  family, if present, is one of 902/911/922/General/Games/QA; timeout is a
      non-negative int
  E3  any plugin importing PySide6/PyQt must set requires_main_thread: true
  E4  every .py in the plugin compiles (syntax gate)
  E5  no relative imports in plugins (they are loaded as standalone modules)
  E6  every import a plugin makes must exist in the frozen bundle:
        - stdlib: always OK
        - techdeck.*: the exact module must be statically reachable from
          techdeck/__main__.py or listed in spec hiddenimports
        - PySide6.QtX: the exact Qt submodule must be reachable or listed
          (Qt submodules are independent binaries - QtCharts lesson)
        - other third-party: the top-level package must be reachable or listed
  E7  TechDeck.spec datas must include ('plugins','plugins') and ('assets','assets')
  E8  a batch-number prompt must go through sdk.request_batch_number (the
      family-shared cache), never raw input()/console.request_input/
      get_console_input - otherwise the next same-family plugin in a multi-run
      re-prompts instead of reusing the answer (bit FormingFinder->Kitting,
      v0.8.6.3). Escape hatch for a deliberately non-shared prompt: request_text.
  E9  naming convention (2026-07): the folder/id must be the snake_case slug of
      the Library display name, family-prefixed - 902/911/922/QA names start
      with their family ("911 Setup" -> 911_setup, "QA Gemba Analyzer" ->
      qa_gemba_analyzer), Games ids get a "game_" prefix, and family-less
      ("General") plugins are just the slug of their name.
  E10 no writing with codec "utf-8-sig" - on write it always emits a BOM, and
      BOM-intolerant machine-read formats (DXF must start with a bare group
      code) reject the output as corrupt/"incomplete". Flags both the literal
      write and the decode-candidate-loop idiom that returns the raw codec
      name for later reuse as the write encoding (bit DXF Offset Tool +
      Customer DXF Quoting export, 2026-07-29).
  E11 a plugin that opens a file/folder picker (sdk.request_directory /
      request_file / pick_directory_gui / pick_file_gui / request_nest_targets)
      must declare the "sentry_drone" settings field in plugin.json. The
      Sentry Drone loadout menu (My Stuff -> SET UP) is discovered from these
      manifests (sentry_mode.compatible_plugins) - there is no second list -
      so a picker plugin without the field silently never appears there
      (added 2026-08-05 when 922 LST Organizer gained a folder pick). Escape
      hatch: a pick the drone must never touch passes style=""; a plugin
      whose every picker call does so is exempt.
  E12 no raw .save() on a PyMuPDF doc opened FROM A FILE (Hard Rule 5): fitz
      cannot save in place on Windows (the open doc holds a handle on its own
      source file), and the hand-rolled tmp+os.replace idiom has shipped the
      save-before-close bug once already (922 Pallet Stamper carried the
      pre-fix ordering long after the SDK fixed it). Use
      sdk.save_pdf_atomic(doc, dest) - it saves to a temp, CLOSES the doc,
      then replaces. A no-arg fitz.open() (a brand-new in-memory doc) is
      exempt: saving a new doc to a new path is fine.
  E13 no raw workbook/PDF content reads (Hard Rule 13): on a OneDrive
      Files-On-Demand tree a file can exist while its CONTENT is cloud-only,
      and a file open in Excel raises PermissionError - both crash raw reads
      with tracebacks users can't act on. load_workbook -> use
      sdk.load_workbook_resilient; pd.read_excel -> sdk.read_excel_resilient;
      pd.ExcelFile -> sdk.open_excel_resilient. fitz.open(path) / PdfReader
      must have sdk.ensure_local in the SAME function (hydrate at the read
      site - the resilient calls are cheap no-ops on local files, so there is
      no legitimate raw-read case).
  E14 no file operation on a raw path that Windows fails past MAX_PATH
      (Hard Rule 14): the Pilot Program tree burns ~190 of the 260 characters
      Win32 allows, so a descriptive output name tips a write over and it
      dies with "FileNotFoundError [Errno 2] No such file or directory" -
      pointing at a folder that plainly exists (911 SSPO Award Review at 277
      chars, DESKTOP-DD35L5F, 2026-08-21; the user "fixed" it by renaming the
      award folder). .mkdir()/os.makedirs -> sdk.ensure_dir; Workbook.save ->
      sdk.save_workbook; shutil copy/move/rmtree -> wrap each path in
      sdk.long_path (or sdk.copy_resilient for a copy). Paths built from
      __file__ are exempt (plugin-bundled files sit under a short path).
      .exists()/.is_file()/.is_dir() are the same class but FAIL SILENTLY -
      they answer False for a file that is right there, so a "create it if
      missing" guard fires and overwrites real work; use sdk.exists /
      sdk.is_file / sdk.is_dir.
  W1  hardcoded user-specific path (C:\\Users\\<name>) in plugin source
  W2  installed copy in %LOCALAPPDATA% differs from the repo copy (the repo is
      what ships - if you tested the installed copy, the fix may not be here)
  E15 a third-party package that resolves its own submodules by RUNTIME STRING
      must have every one of those names in TechDeck.spec hiddenimports, and
      its package dir on pathex. PyInstaller's static analysis only follows
      import STATEMENTS, so a name that only ever appears as data - RapidOCR
      reads ch_ppocr_v3_det / _rec / _cls out of its own config.yaml and calls
      importlib.import_module on them - is silently left out. The build still
      succeeds: collect_data_files copies each subpackage's config.yaml, so the
      FOLDER ships without its __init__.py and Python imports it as an empty
      NAMESPACE package. The failure lands on the user as an AttributeError
      ("module 'ch_ppocr_v3_det' has no attribute 'TextDetector'"), which is
      Hard Rule 8 with the import hidden in a config file (911 Inspection
      Dimensions read 0 parts on FTOURIGNY-LT, 2026-09-01). This gate re-reads
      the package's own config at build time, so a version bump that renames an
      engine module fails here instead of on a colleague's machine.
  E16 a run.py that carries its own VERSION constant must match plugin.json's
      "version". The manifest is what the loader, the Library and the updater
      report; the constant is what the plugin STAMPS on the output it hands the
      user. When they drift, a user's report names a build that never existed
      and a bug lands against the wrong version (911 Inspection Dimensions
      shipped plugin.json 0.5.0 with VERSION = "0.4.0", 2026-09-01).
  E17 a package that imports a COMPANION module from C on first use needs
      that companion in hiddenimports whenever the package itself is there.
      PyInstaller only follows Python import statements, so the companion is
      left out, the build succeeds, and the frozen exe fails only when the
      code path runs. pywintypes imports win32timezone the first time a COM
      call hands back a DATE - so every Excel cell read that touched a date
      died "No module named 'win32timezone'" (911 SSPO Invoicing Prep's
      print-time ###### check, on every nest of A.T.'s 11/25/2026 run) while
      the same code was fine in dev.
  E18 a plugin starts Excel/Word only through sdk.start_office_app, never a raw
      win32com Dispatch / DispatchEx / EnsureDispatch. The SDK registers a COM
      message filter first, so a call Office rejects as busy is retried
      instead of failing. Without it the failure is silent: pywin32 builds the
      next object it hands back with no type info, and `rng.Copy()` then dies
      as "'bool' object is not callable" (911 Setup, P039, 2026-12-01).
  E19 no `wb.active` on a workbook that was LOADED (Hard Rule 2): it is
      whatever sheet the last person was looking at when they saved. 911 Batch
      Repeater stopped with a false "no header row" when another sheet was
      open, and 911 PO PDF Extractor appended its rows to somebody's notes
      without a word (2026-12-15). Use sdk.sheet_by_headers(wb, headers,
      name=...). A brand-new Workbook()'s .active is fine - it has one sheet.

Output is ASCII only (this runs from build.ps1).
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PLUGINS_DIR = REPO / "plugins"
APP_PKG_DIR = REPO / "techdeck"
SPEC_FILE = REPO / "TechDeck.spec"

# E16: a plugin's own VERSION constant, which must match plugin.json's "version"
VERSION_CONST_RE = r"""^VERSION\s*=\s*['"]([^'"]+)['"]"""
ENTRY_MODULE = "techdeck.__main__"

# "General" is the current family-less bucket; "other" stays accepted as its
# legacy alias so an un-migrated plugin.json doesn't fail the gate.
VALID_FAMILIES = {"902", "911", "922", "General", "other", "Games", "QA"}
# Packages whose submodules are independent compiled extensions: a plugin
# importing PySide6.QtX needs THAT submodule bundled, not just "PySide6"
# (this is how QtCharts went missing once).
SUBMODULE_STRICT = {"PySide6", "PyQt5", "PyQt6"}
GUI_TOPLEVELS = {"PySide6", "PyQt5", "PyQt6"}

USER_PATH_RE = re.compile(r"[A-Za-z]:\\+Users\\+(?!Public)[A-Za-z0-9_.\- ]+", re.IGNORECASE)

# A prompt asking for a batch number must use sdk.request_batch_number so the
# answer populates the family-shared cache (E8). These are the bypass call
# targets; request_batch_number / request_text are intentionally NOT here.
BATCH_BYPASS_CALLS = {"input", "request_input", "get_console_input"}
BATCH_PROMPT_RE = re.compile(r"batch\s*number", re.IGNORECASE)

# E10: "utf-8-sig" is read-safe (strips a BOM if present) but write-hostile
# (always EMITS one). A decode loop like
#     for enc in ("utf-8-sig", ...): return data.decode(enc), enc
# hands the sig codec to a later write, silently BOM-prefixing the output.
UTF8SIG_ROUNDTRIP_RE = re.compile(r"\.decode\((\w+)\)\s*,\s*\1\b")
UTF8SIG_WRITE_LINE_RE = re.compile(
    r"""(?:\bopen\([^)\n]*["'][wax][tb+]*["']|\bwrite_text\()[^\n]*utf[-_]8[-_]sig""",
    re.IGNORECASE)


def _is_main_guard(node: ast.AST) -> bool:
    """True for an `if __name__ == "__main__":` statement."""
    if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
        return False
    left = node.test.left
    return isinstance(left, ast.Name) and left.id == "__name__"


def _iter_calls_skipping_main(tree: ast.AST):
    """Yield Call nodes, but prune `if __name__ == '__main__'` subtrees.

    Those blocks are standalone-test harnesses that legitimately use raw
    input(); only the real plugin flow (run() and its helpers) must use the SDK.
    """
    stack = [tree]
    while stack:
        node = stack.pop()
        if _is_main_guard(node):
            continue  # skip the whole test-harness block
        if isinstance(node, ast.Call):
            yield node
        stack.extend(ast.iter_child_nodes(node))


# E11: the Sentry Drone loadout roster is discovered from plugin manifests
# (sentry_mode.compatible_plugins) - a plugin gaining one of these picker
# calls must also gain the "sentry_drone" settings field or the app silently
# never shows up in the drone menu. style="" opts a single prompt out on
# purpose (a pick the drone must never touch).
PICKER_CALLS = {"request_directory", "request_file",
                "pick_directory_gui", "pick_file_gui", "request_nest_targets"}


def find_drone_picker_calls(tree: ast.AST) -> list[str]:
    """Names of picker calls that would use the Sentry Drone - every
    PICKER_CALLS call except those forcing the plain dialog with style=""."""
    hits: list[str] = []
    for node in _iter_calls_skipping_main(tree):
        func = node.func
        if isinstance(func, ast.Attribute):
            name = func.attr
        elif isinstance(func, ast.Name):
            name = func.id
        else:
            continue
        if name not in PICKER_CALLS:
            continue
        style = next((kw.value for kw in node.keywords if kw.arg == "style"), None)
        if isinstance(style, ast.Constant) and style.value == "":
            continue  # deliberately drone-free prompt
        hits.append(name)
    return hits


def _call_name(node: ast.Call) -> str:
    """The called name for both foo(...) and obj.foo(...) shapes ('' if
    neither)."""
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _is_fitz_open_from_file(node: ast.Call) -> bool:
    """True for fitz.open(<positional args>) — a doc opened FROM A FILE.
    fitz.open() (new empty doc) and fitz.open(stream=...) (in-memory) are
    exempt: neither holds a handle on a source file."""
    func = node.func
    if not (isinstance(func, ast.Attribute) and func.attr == "open"
            and isinstance(func.value, ast.Name) and func.value.id == "fitz"):
        return False
    return len(node.args) > 0


# E12: raw .save() on a fitz doc that was opened from a file (Hard Rule 5).
def find_raw_fitz_saves(tree: ast.AST) -> list[int]:
    """Line numbers of X.save(...) calls where X was assigned from
    fitz.open(<args>) anywhere in the file. Saving such a doc raw is the
    cannot-save-in-place class; sdk.save_pdf_atomic is the required path."""
    opened_from_file: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) \
                and _is_fitz_open_from_file(node.value):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    opened_from_file.add(target.id)

    hits: list[int] = []
    for node in _iter_calls_skipping_main(tree):
        func = node.func
        if (isinstance(func, ast.Attribute) and func.attr == "save"
                and isinstance(func.value, ast.Name)
                and func.value.id in opened_from_file):
            hits.append(node.lineno)
    return sorted(hits)


# E13: raw content reads that die on OneDrive placeholders / locked files
# (Hard Rule 13). Each maps to its resilient SDK counterpart.
RAW_READ_CALLS = {
    "load_workbook": "sdk.load_workbook_resilient",
    "read_excel": "sdk.read_excel_resilient",
    "ExcelFile": "sdk.open_excel_resilient",
}


def find_raw_content_reads(tree: ast.AST) -> list[tuple[int, str, str]]:
    """(lineno, called_name, replacement) for raw Excel-read calls.

    pd.read_excel(xls, ...) is EXEMPT when its first argument is a name bound
    from sdk.open_excel_resilient(...) anywhere in the file — the file was
    already opened resiliently and the ExcelFile handle is in memory, so the
    placeholder/locked classes can't bite that read (922 Batch Repeater's
    MPL pattern)."""
    resilient_handles: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) \
                and _call_name(node.value) == "open_excel_resilient":
            for target in node.targets:
                if isinstance(target, ast.Name):
                    resilient_handles.add(target.id)

    hits: list[tuple[int, str, str]] = []
    for node in _iter_calls_skipping_main(tree):
        name = _call_name(node)
        if name not in RAW_READ_CALLS:
            continue
        if name == "read_excel" and node.args \
                and isinstance(node.args[0], ast.Name) \
                and node.args[0].id in resilient_handles:
            continue  # reading from an already-resilient ExcelFile handle
        hits.append((node.lineno, name, RAW_READ_CALLS[name]))
    return sorted(hits)


def find_unhydrated_pdf_opens(tree: ast.AST) -> list[tuple[int, str]]:
    """(lineno, called_name) for fitz.open(path)/PdfReader(path) calls in a
    scope with NO sdk.ensure_local call. The guard must sit at the read site:
    ensure_local is a cheap no-op on an already-local file, so hydrating next
    to the open is always safe and makes the pattern locally verifiable."""
    hits: list[tuple[int, str]] = []

    def scan_scope(body: list) -> None:
        """One function body (or the module top level). Nested defs are their
        own scopes and are NOT descended into here."""
        calls: list[ast.Call] = []
        stack: list[ast.AST] = list(body)
        while stack:
            node = stack.pop()
            if _is_main_guard(node):
                continue
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scan_scope(node.body)
                continue
            if isinstance(node, ast.Call):
                calls.append(node)
            stack.extend(ast.iter_child_nodes(node))

        has_guard = any(_call_name(c) == "ensure_local" for c in calls)
        if has_guard:
            return
        for call in calls:
            if _is_fitz_open_from_file(call):
                hits.append((call.lineno, "fitz.open"))
            elif _call_name(call) == "PdfReader" and call.args:
                hits.append((call.lineno, "PdfReader"))

    scan_scope(tree.body if isinstance(tree, ast.Module) else [tree])
    return sorted(hits)


# E14: file operations that break past Windows' 260-char MAX_PATH cap
# (Hard Rule 14). The Pilot Program tree burns ~190 characters before a plugin
# adds anything, so a descriptive output name tips the write over and Win32
# fails it with "FileNotFoundError [Errno 2] No such file or directory" -
# naming a folder that plainly exists (911 SSPO Award Review at 277 chars,
# DESKTOP-DD35L5F, 2026-08-21). Every operation below must route through an
# SDK helper or wrap its path in sdk.long_path().
# These answer False instead of raising, so an over-length path silently
# reads as "not there" - the guard fires and the plugin overwrites real work.
SILENT_PATH_PREDICATES = {"exists", "is_file", "is_dir"}

SHUTIL_PATH_OPS = {
    "copy", "copy2", "copyfile", "copytree", "move", "rmtree", "make_archive",
}


def _is_long_path_wrapped(node: ast.AST) -> bool:
    """True for sdk.long_path(...) / long_path(...) — the escape hatch that
    makes a path survive MAX_PATH."""
    return isinstance(node, ast.Call) and _call_name(node) == "long_path"


def _is_short_by_construction(node: ast.AST) -> bool:
    """True for a path that cannot be long: one built from __file__ (a
    plugin-bundled template, which lives under a short install path)."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id == "__file__":
            return True
    return False


def find_max_path_risks(tree: ast.AST) -> list[tuple[int, str, str]]:
    """(lineno, what, fix) for plugin file operations that die past 260 chars.

    Three mechanically-checkable classes:
      * .mkdir() / os.makedirs()   -> sdk.ensure_dir (makedirs walks up to the
        drive root and chokes on the extended-length prefix, so the prefix
        cannot simply be applied at the call site)
      * openpyxl Workbook .save()  -> sdk.save_workbook
      * shutil path ops            -> wrap each path in sdk.long_path

    Anything already routed through an SDK helper, or already wrapped, passes.
    """
    workbooks: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) \
                and _call_name(node.value) in ("Workbook", "load_workbook",
                                               "load_workbook_resilient"):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    workbooks.add(target.id)

    hits: list[tuple[int, str, str]] = []
    for node in _iter_calls_skipping_main(tree):
        name = _call_name(node)

        if name in SILENT_PATH_PREDICATES and isinstance(node.func, ast.Attribute)                 and not node.args:
            hits.append((node.lineno, f".{name}()",
                         f"sdk.{name}(path) - the raw "
                         f"call answers False for a file that exists, so "
                         f"every 'create it if missing' guard misfires"))
            continue

        if name in ("mkdir", "makedirs"):
            hits.append((node.lineno, f"{name}()",
                         "sdk.ensure_dir(path) - it creates each level with "
                         "the long-path prefix (os.makedirs cannot)"))
            continue

        if name == "save" and isinstance(node.func, ast.Attribute) \
                and isinstance(node.func.value, ast.Name) \
                and node.func.value.id in workbooks:
            if not (node.args and _is_long_path_wrapped(node.args[0])):
                hits.append((node.lineno, "Workbook.save()",
                             "sdk.save_workbook(wb, path) - long-path safe, "
                             "creates the parent folder, and reports a "
                             "locked destination in plain English"))
            continue

        if isinstance(node.func, ast.Attribute) and name in SHUTIL_PATH_OPS \
                and isinstance(node.func.value, ast.Name) \
                and node.func.value.id == "shutil":
            for arg in node.args:
                if _is_long_path_wrapped(arg) or _is_short_by_construction(arg):
                    continue
                hits.append((node.lineno, f"shutil.{name}()",
                             "wrap each path in sdk.long_path(...), or use "
                             "sdk.copy_resilient(src, dest, log) for a copy"))
                break

    return sorted(hits)


def find_bypassed_batch_prompts(tree: ast.AST) -> list[str]:
    """Return prompt strings for batch-number prompts that bypass the SDK.

    Flags a call to input()/console.request_input()/get_console_input() whose
    string arguments mention a "batch number" - those should route through
    sdk.request_batch_number for family-shared caching.
    """
    hits: list[str] = []
    for node in _iter_calls_skipping_main(tree):
        func = node.func
        if isinstance(func, ast.Attribute):
            name = func.attr
        elif isinstance(func, ast.Name):
            name = func.id
        else:
            continue
        if name not in BATCH_BYPASS_CALLS:
            continue
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) \
                    and BATCH_PROMPT_RE.search(arg.value):
                hits.append(arg.value)
    return hits


def stdlib_names() -> set[str]:
    if not hasattr(sys, "stdlib_module_names"):
        raise SystemExit("ERROR: Python 3.10+ required (sys.stdlib_module_names)")
    return set(sys.stdlib_module_names) | {"__future__"}


STDLIB = stdlib_names()


# E15: packages that import their own submodules by runtime string (Hard Rule 8)
#
# One entry per package that names modules in DATA rather than in an import
# statement. `config` is read relative to the installed package; every
# `module_name` found under `key` must be in the spec's hiddenimports.
_RUNTIME_STRING_IMPORTS = (
    {
        "package": "rapidocr_onnxruntime",
        "config": "config.yaml",
        "key": "module_name",
        "why": "RapidOCR calls importlib.import_module on these (rapid_ocr_api.py)",
    },
)


def check_runtime_string_imports(hidden: list[str], errors: list[str],
                                 warnings: list[str]) -> None:
    """E15 - submodules named only in a package's own config must be forced in."""
    import importlib

    for entry in _RUNTIME_STRING_IMPORTS:
        pkg = entry["package"]
        try:
            mod = importlib.import_module(pkg)
        except Exception as exc:
            warnings.append(f"E15 skipped for {pkg}: not importable here ({exc}) - "
                            f"install it (pip install -r requirements.txt) so the "
                            f"gate can read its config")
            continue

        pkg_dir = Path(mod.__file__).resolve().parent
        cfg_path = pkg_dir / entry["config"]
        try:
            import yaml
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"E15 could not read {cfg_path} ({exc}) - TechDeck.spec "
                          f"cannot be checked against it")
            continue

        key = entry["key"]
        names = sorted({sec[key] for sec in (cfg or {}).values()
                        if isinstance(sec, dict) and sec.get(key)})
        if not names:
            errors.append(f"E15 found no '{key}' entries in {cfg_path} - the shape "
                          f"of {pkg}'s config changed; re-check TechDeck.spec by hand")
            continue

        missing = [n for n in names if n not in hidden]
        if missing:
            errors.append(
                f"E15 TechDeck.spec hiddenimports is missing {', '.join(missing)} - "
                f"{entry['why']}, so PyInstaller never sees them and the frozen exe "
                f"ships each one as an empty namespace package (Hard Rule 8). Add "
                f"them to hiddenimports and keep {pkg_dir} on pathex."
            )

        # The subpackage must be a REAL package on disk - a namespace dir here would
        # freeze as nothing at all, which is the exact failure this gate exists for.
        for name in names:
            if not (pkg_dir / name / "__init__.py").is_file():
                errors.append(
                    f"E15 {pkg}/{name}/__init__.py is missing - '{name}' is not an "
                    f"importable package in the installed {pkg}, so hiddenimports "
                    f"cannot freeze it. Check the pinned version in requirements.txt."
                )


# E17: companions a package imports from C on first use (Hard Rule 8)
#
# One entry per package whose compiled code imports another module by name at
# runtime. If ANY trigger is in hiddenimports, `needs` must be too.
_LAZY_COMPANIONS = (
    {
        "triggers": ("win32com", "win32com.client", "pythoncom", "pywintypes"),
        "needs": "win32timezone",
        "why": "pywintypes imports it from C the first time a COM call returns a "
               "DATE - any Excel cell read that touches a date",
    },
)


def check_lazy_companions(hidden: list[str], errors: list[str]) -> None:
    """E17 - a C-imported companion must ride along with its package."""
    for entry in _LAZY_COMPANIONS:
        present = [t for t in entry["triggers"] if t in hidden]
        if present and entry["needs"] not in hidden:
            errors.append(
                f"E17 TechDeck.spec hiddenimports has {', '.join(present)} but not "
                f"'{entry['needs']}' - {entry['why']}, so PyInstaller never sees "
                f"the import and the frozen exe dies \"No module named "
                f"'{entry['needs']}'\" only when that code runs. Add it to "
                f"hiddenimports (Hard Rule 8)."
            )


# E18: Office started without the SDK's busy-retry message filter.
_RAW_OFFICE_DISPATCH = {"Dispatch", "DispatchEx", "EnsureDispatch",
                        "DispatchWithEvents"}


def find_raw_office_dispatch(tree: ast.AST) -> list[tuple[int, str]]:
    """(line, name) of every win32com Dispatch-family call. A plugin starts
    Office through sdk.start_office_app, which retries a busy Office app."""
    hits: list[tuple[int, str]] = []
    for node in _iter_calls_skipping_main(tree):
        func = node.func
        name = (func.attr if isinstance(func, ast.Attribute)
                else func.id if isinstance(func, ast.Name) else None)
        if name in _RAW_OFFICE_DISPATCH:
            hits.append((node.lineno, name))
    return sorted(hits)


# E19: reading whichever sheet was left open in somebody's workbook.
_WORKBOOK_LOADERS = {"load_workbook", "load_workbook_resilient"}


def _mentions_loader(expr: ast.AST) -> bool:
    """True when `expr` loads a workbook, even through a retry wrapper that is
    handed the loader as an argument."""
    return any((isinstance(n, ast.Name) and n.id in _WORKBOOK_LOADERS)
               or (isinstance(n, ast.Attribute) and n.attr in _WORKBOOK_LOADERS)
               for n in ast.walk(expr))


def find_open_sheet_reads(tree: ast.AST) -> list[tuple[int, str]]:
    """(line, name) of every `.active` READ on a loaded workbook. Setting
    `wb.active = 0` is fine, and so is a brand-new Workbook()'s .active.

    Judged by the assignment nearest above the read. When that one sits in a
    branch the read is outside of (`if exists: wb = load(...)  else: wb =
    Workbook()`, then `wb.active`), any load above it counts. A workbook that
    arrives as a function argument counts as loaded."""
    hits: set[tuple[int, str]] = set()

    def scan_scope(body: list, params: set[str]) -> None:
        binds: list[tuple[int, str, bool, tuple]] = []
        reads: list[tuple[int, str, tuple]] = []
        nested: list = []

        def walk(node: ast.AST, blocks: tuple) -> None:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                nested.append(node)
                return
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        binds.append((node.lineno, target.id,
                                      _mentions_loader(node.value), blocks))
            if isinstance(node, ast.Attribute) and node.attr == "active" \
                    and isinstance(node.ctx, ast.Load):
                if isinstance(node.value, ast.Name):
                    reads.append((node.lineno, node.value.id, blocks))
                elif isinstance(node.value, ast.Call) \
                        and _mentions_loader(node.value):
                    hits.add((node.lineno, "load_workbook()"))
            for _field, value in ast.iter_fields(node):
                if isinstance(value, list):
                    inner = (blocks + (id(value),)
                             if value and isinstance(value[0], ast.stmt)
                             else blocks)
                    for child in value:
                        if isinstance(child, ast.AST):
                            walk(child, inner)
                elif isinstance(value, ast.AST):
                    walk(value, blocks)

        for stmt in body:
            if not _is_main_guard(stmt):
                walk(stmt, ())
        for line, name, blocks in reads:
            above = sorted(b for b in binds if b[1] == name and b[0] <= line)
            if not above:
                if name in params and name in ("wb", "workbook", "book"):
                    hits.add((line, name))
                continue
            _l, _n, loaded, where = above[-1]
            same_branch = blocks[:len(where)] == where
            if loaded or (not same_branch and any(b[2] for b in above)):
                hits.add((line, name))
        for fn in nested:
            args = fn.args
            scan_scope(fn.body, {a.arg for a in
                                 args.posonlyargs + args.args + args.kwonlyargs})

    scan_scope(tree.body if isinstance(tree, ast.Module) else [tree], set())
    return sorted(hits)


# ---------------------------------------------------------------- spec parsing

def parse_spec() -> tuple[list[str], list[tuple[str, str]]]:
    """Extract hiddenimports and datas string literals from TechDeck.spec."""
    tree = ast.parse(SPEC_FILE.read_text(encoding="utf-8"), filename=str(SPEC_FILE))
    hidden: list[str] = []
    datas: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for kw in node.keywords:
            if kw.arg == "hiddenimports" and isinstance(kw.value, (ast.List, ast.Tuple)):
                for elt in kw.value.elts:
                    if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                        hidden.append(elt.value)
            elif kw.arg == "datas" and isinstance(kw.value, (ast.List, ast.Tuple)):
                for elt in kw.value.elts:
                    if isinstance(elt, (ast.List, ast.Tuple)) and len(elt.elts) == 2:
                        a, b = elt.elts
                        if (isinstance(a, ast.Constant) and isinstance(a.value, str)
                                and isinstance(b, ast.Constant) and isinstance(b.value, str)):
                            datas.append((a.value, b.value))
    return hidden, datas


# ------------------------------------------------- first-party reachability

def build_module_map() -> dict[str, Path]:
    """Map every techdeck.* module name to its source file."""
    module_map: dict[str, Path] = {}
    for path in APP_PKG_DIR.rglob("*.py"):
        rel = path.relative_to(REPO)
        parts = list(rel.with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        module_map[".".join(parts)] = path
    return module_map


def extract_imports(path: Path, modname: str, module_map: dict[str, Path]):
    """Collect import targets from one source file.

    Returns (first_party, third_party, relative_count) where first_party is a
    set of techdeck.* module names, third_party is a set of top-level package
    names plus exact two-level names for SUBMODULE_STRICT packages, and
    relative_count counts relative imports (only legal inside the app package).
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    first_party: set[str] = set()
    third_party: set[str] = set()
    relative_count = 0

    is_pkg = path.name == "__init__.py"
    pkg_parts = modname.split(".") if is_pkg else modname.split(".")[:-1]

    def record(name: str, from_alias: bool) -> None:
        top = name.split(".")[0]
        if top == "techdeck":
            if name in module_map:
                first_party.add(name)
            elif not from_alias:
                # Non-existent first-party module: keep it so it gets reported
                # as unresolvable instead of silently dropped.
                first_party.add(name)
        elif top in STDLIB:
            return
        else:
            if from_alias:
                # `from pkg.sub import attr` - attr is usually a function or
                # class; only meaningful as a module for strict packages.
                if top in SUBMODULE_STRICT and name.count(".") == 1:
                    third_party.add(name)
                return
            third_party.add(top)
            if top in SUBMODULE_STRICT:
                parts = name.split(".")
                if len(parts) >= 2:
                    third_party.add(parts[0] + "." + parts[1])

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                record(alias.name, from_alias=False)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                relative_count += 1
                if not modname:
                    continue  # relative import outside a package - reported by caller
                up = node.level - 1
                base = pkg_parts[: len(pkg_parts) - up] if up else list(pkg_parts)
                mod = ".".join(base + (node.module.split(".") if node.module else []))
            else:
                mod = node.module or ""
            if not mod:
                continue
            record(mod, from_alias=False)
            for alias in node.names:
                record(mod + "." + alias.name, from_alias=True)

    return first_party, third_party, relative_count


def compute_frozen_surface(module_map: dict[str, Path], hidden: list[str]):
    """BFS the app's static import graph the way PyInstaller's analysis does.

    Returns (reachable_first_party, available_third_party) where the third-
    party set contains top-level names plus exact PySide6.QtX names that the
    bundle will include.
    """
    per_module = {
        name: extract_imports(path, name, module_map)[:2]
        for name, path in module_map.items()
    }

    roots = {ENTRY_MODULE, "techdeck"}
    for h in hidden:
        if h.split(".")[0] == "techdeck":
            roots.add(h)

    reachable: set[str] = set()
    third_party: set[str] = set()
    stack = [r for r in roots if r in module_map]
    while stack:
        mod = stack.pop()
        if mod in reachable:
            continue
        reachable.add(mod)
        # Importing a module imports (executes) all its parent packages too.
        parts = mod.split(".")
        for i in range(1, len(parts)):
            parent = ".".join(parts[:i])
            if parent in module_map and parent not in reachable:
                stack.append(parent)
        fp, tp = per_module[mod]
        third_party |= tp
        for target in fp:
            if target in module_map and target not in reachable:
                stack.append(target)

    for h in hidden:
        if h.split(".")[0] != "techdeck":
            third_party.add(h.split(".")[0])
            third_party.add(h)

    return reachable, third_party


# ------------------------------------------------------------- plugin checks

def installed_copy_of(plugin_dir: Path) -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    candidate = Path(base) / "TechDeck" / "plugins" / plugin_dir.name
    return candidate if candidate.is_dir() else None


def check_plugin(plugin_dir: Path, available_fp: set[str], available_tp: set[str],
                 hidden: list[str], module_map: dict[str, Path],
                 errors: list[str], warnings: list[str]) -> None:
    pid = plugin_dir.name

    # --- manifest (E1, E2)
    manifest_file = plugin_dir / "plugin.json"
    manifest = None
    if not manifest_file.is_file():
        errors.append(f"{pid}: missing plugin.json")
    else:
        try:
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            errors.append(f"{pid}: plugin.json does not parse: {exc}")
        else:
            if not isinstance(manifest, dict):
                errors.append(f"{pid}: plugin.json root must be an object")
                manifest = None
    if isinstance(manifest, dict):
        mid = manifest.get("id")
        if mid != pid:
            errors.append(f"{pid}: plugin.json id '{mid}' does not match folder name")
        family = manifest.get("family")
        if family is not None and family not in VALID_FAMILIES:
            errors.append(f"{pid}: invalid family '{family}' (must be 902/911/922/General/Games/QA)")
        timeout = manifest.get("timeout")
        if timeout is not None and (not isinstance(timeout, int) or timeout < 0):
            errors.append(f"{pid}: timeout must be a non-negative integer, got {timeout!r}")

        # --- naming convention (E9): id = family-prefixed slug of the name
        name = manifest.get("name")
        if isinstance(name, str) and name.strip() and family in VALID_FAMILIES:
            if family in ("902", "911", "922", "QA") and not name.startswith(family + " "):
                errors.append(
                    f"{pid}: Library name '{name}' must start with '{family} ' "
                    f"(the Home tile strips the family prefix and shows the badge)")
            slug = re.sub(r"_+", "_",
                          re.sub(r"[^a-z0-9]+", "_", name.lower())).strip("_")
            expected = f"game_{slug}" if family == "Games" else slug
            if pid != expected:
                errors.append(
                    f"{pid}: folder/id must match the Library name per the naming "
                    f"convention - expected '{expected}' for name '{name}'")

        # --- version drift (E16): the manifest version is what the app reports;
        # a VERSION constant is what the plugin stamps on ITS OWN output. If they
        # disagree, the user's report names a build that never existed.
        declared = manifest.get("version")
        run_src = plugin_dir / "run.py"
        if isinstance(declared, str) and run_src.is_file():
            try:
                text = run_src.read_text(encoding="utf-8")
            except OSError:
                text = ""
            found = re.search(VERSION_CONST_RE, text, re.MULTILINE)
            if found and found.group(1) != declared:
                errors.append(
                    f"{pid}: run.py VERSION = '{found.group(1)}' but plugin.json "
                    f"version is '{declared}' - the plugin stamps one version on "
                    f"its output while the app reports another")

    run_file = plugin_dir / "run.py"
    if not run_file.is_file():
        errors.append(f"{pid}: missing run.py")
        return

    imports_gui = False
    picker_calls: list[str] = []
    for py_file in sorted(plugin_dir.rglob("*.py")):
        rel = py_file.relative_to(plugin_dir.parent)

        # --- syntax (E4)
        try:
            src = py_file.read_text(encoding="utf-8")
            tree = compile(src, str(py_file), "exec", ast.PyCF_ONLY_AST)
        except SyntaxError as exc:
            errors.append(f"{pid}: {rel} does not compile: {exc}")
            continue

        # --- batch prompt must use the SDK (E8)
        for prompt in find_bypassed_batch_prompts(tree):
            errors.append(
                f"{pid}: {rel} prompts for a batch number ({prompt!r}) via raw "
                f"input/request_input - use sdk.request_batch_number so the "
                f"answer is reused by same-family plugins in a multi-run "
                f"(use sdk.request_text if a non-shared prompt is intended)"
            )

        # --- picker calls feed the Sentry Drone opt-in check (E11, below)
        picker_calls += find_drone_picker_calls(tree)

        # --- BOM-writing "utf-8-sig" round-trip (E10)
        if "utf-8-sig" in src or "utf_8_sig" in src:
            if UTF8SIG_ROUNDTRIP_RE.search(src):
                errors.append(
                    f"{pid}: {rel} decodes with a candidate list including "
                    f"'utf-8-sig' and returns that codec name for reuse - a "
                    f"later write with it prepends a BOM, corrupting "
                    f"BOM-intolerant formats like DXF. Map it to 'utf-8' "
                    f"before returning (bit DXF Offset Tool, 2026-07)"
                )
            for line_no, line in enumerate(src.splitlines(), 1):
                if UTF8SIG_WRITE_LINE_RE.search(line):
                    errors.append(
                        f"{pid}: {rel}:{line_no} writes a file with encoding "
                        f"'utf-8-sig' - that always emits a BOM; write "
                        f"'utf-8' instead"
                    )

        # --- raw fitz in-place save (E12, Hard Rule 5)
        for line_no in find_raw_fitz_saves(tree):
            errors.append(
                f"{pid}: {rel}:{line_no} calls .save() on a fitz doc opened "
                f"from a file - fitz cannot save in place on Windows (Hard "
                f"Rule 5); use sdk.save_pdf_atomic(doc, dest), which saves "
                f"to a temp, CLOSES the doc, then replaces"
            )

        # --- raw Excel content reads (E13, Hard Rule 13)
        for line_no, name, replacement in find_raw_content_reads(tree):
            errors.append(
                f"{pid}: {rel}:{line_no} calls raw {name}() - that dies on "
                f"OneDrive cloud placeholders and files open in Excel (Hard "
                f"Rule 13); use {replacement}"
            )

        # --- PDF opens without hydration (E13, Hard Rule 13)
        for line_no, name in find_unhydrated_pdf_opens(tree):
            errors.append(
                f"{pid}: {rel}:{line_no} calls {name}() with no "
                f"sdk.ensure_local in the same function - a cloud-only file "
                f"crashes the read (Hard Rule 13); hydrate at the read site "
                f"(ensure_local is a cheap no-op on a local file)"
            )

        # --- file ops that break past MAX_PATH (E14, Hard Rule 14)
        for line_no, what, fix in find_max_path_risks(tree):
            errors.append(
                f"{pid}: {rel}:{line_no} calls {what} on a raw path - "
                f"Windows fails it past 260 characters with a baffling "
                f"'No such file or directory' on a folder that exists "
                f"(Hard Rule 14); use {fix}"
            )

        # --- Office started without the busy-retry filter (E18)
        for line_no, name in find_raw_office_dispatch(tree):
            errors.append(
                f"E18 {pid}: {rel}:{line_no} starts Office with a raw {name}() - "
                f"a busy Excel/Word then fails the run, sometimes silently as "
                f"\"'bool' object is not callable\"; use "
                f"sdk.start_office_app(prog_id) (early_bound=True for "
                f"EnsureDispatch), which retries while Office is busy"
            )

        # --- reading whichever sheet was left open (E19, Hard Rule 2)
        for line_no, name in find_open_sheet_reads(tree):
            errors.append(
                f"E19 {pid}: {rel}:{line_no} reads {name}.active on a loaded "
                f"workbook - that is whatever sheet the last person left open "
                f"(Hard Rule 2); use sdk.sheet_by_headers(wb, [headers], "
                f"name='...')"
            )

        fp, tp, rel_count = extract_imports(py_file, "", module_map)

        # --- relative imports (E5)
        if rel_count:
            errors.append(
                f"{pid}: {rel} uses relative imports - plugins are loaded as "
                f"standalone modules, relative imports always fail"
            )

        # --- frozen-bundle coverage (E6)
        for name in sorted(fp):
            if name in available_fp or name in hidden:
                continue
            if name in module_map:
                errors.append(
                    f"{pid}: imports '{name}' which exists in the repo but is NOT "
                    f"bundled in the frozen exe - the main app never imports it. "
                    f"Add '{name}' to hiddenimports in TechDeck.spec (Hard Rule 8)"
                )
            else:
                errors.append(f"{pid}: imports '{name}' which does not exist")
        for name in sorted(tp):
            top = name.split(".")[0]
            if top in GUI_TOPLEVELS:
                imports_gui = True
            if name in available_tp:
                continue
            if "." in name:
                errors.append(
                    f"{pid}: imports '{name}' - that Qt submodule is not bundled. "
                    f"Add '{name}' to hiddenimports in TechDeck.spec"
                )
            else:
                errors.append(
                    f"{pid}: imports third-party package '{name}' which is not "
                    f"bundled - the main app never imports it. Add '{name}' to "
                    f"hiddenimports in TechDeck.spec (Hard Rule 8)"
                )

        # --- hardcoded user paths (W1)
        text = py_file.read_text(encoding="utf-8", errors="replace")
        for match in set(USER_PATH_RE.findall(text)):
            warnings.append(
                f"{pid}: {rel} contains a hardcoded user path '{match}' - this "
                f"will not exist on a colleague's machine; resolve via plugin_sdk"
            )

    # --- picker plugins must declare the Sentry Drone opt-in (E11)
    if picker_calls and isinstance(manifest, dict):
        fields = (manifest.get("settings") or {}).get("fields") or []
        has_drone = any(isinstance(f, dict) and f.get("key") == "sentry_drone"
                        for f in fields)
        if not has_drone:
            calls = ", ".join(sorted(set(picker_calls)))
            errors.append(
                f"{pid}: calls a file/folder picker ({calls}) but plugin.json "
                f"has no 'sentry_drone' settings field - the Sentry Drone "
                f"loadout menu is discovered from these manifests, so this app "
                f"would silently never appear there. Paste the boilerplate "
                f"field (reference copy in techdeck/core/sentry_mode.py; "
                f"default MUST be false), or pass style=\"\" to a pick the "
                f"drone must never touch"
            )

    # --- GUI thread rule (E3)
    if imports_gui and isinstance(manifest, dict) and manifest.get("requires_main_thread") is not True:
        errors.append(
            f"{pid}: imports a Qt binding but plugin.json does not set "
            f"\"requires_main_thread\": true - creating widgets off the main "
            f"thread crashes (Hard Rule 4)"
        )

    # --- repo vs installed drift (W2)
    installed = installed_copy_of(plugin_dir)
    if installed is not None:
        for fname in ("run.py", "plugin.json"):
            repo_f = plugin_dir / fname
            inst_f = installed / fname
            if repo_f.is_file() and inst_f.is_file():
                # Normalize line endings: git checks out CRLF while Copy-Item /
                # installer copies may be LF - that's not real drift.
                repo_b = repo_f.read_bytes().replace(b"\r\n", b"\n")
                inst_b = inst_f.read_bytes().replace(b"\r\n", b"\n")
                if repo_b != inst_b:
                    warnings.append(
                        f"{pid}: installed copy of {fname} in LOCALAPPDATA differs "
                        f"from the repo - the repo version is what ships AND what "
                        f"dev runs load (dev reads the repo tree directly since "
                        f"the Hard Rule 12 retirement). If you hand-edited the "
                        f"installed copy, port the change back to the repo"
                    )
                    break


# ---------------------------------------------------------------- --load mode

def _manifest_gate(plugin_id: str) -> str:
    """The `gate` a plugin's manifest names, or "" if it names none."""
    try:
        data = json.loads((PLUGINS_DIR / plugin_id / "plugin.json")
                          .read_text(encoding="utf-8"))
    except Exception:
        return ""
    return str(data.get("gate", "") or "")


def load_all_plugins(errors: list[str], warnings: list[str]) -> int:
    """Load every plugin through PluginLoader exactly like the app does.

    A plugin whose `gate` is SHUT is meant to be invisible - that is the whole
    point of a gate - so its absence is reported as a note, never an error.
    This matters because a gate's answer can depend on MACHINE STATE: the
    Puppet Master follows the halloween theme (2026-11-03), so he is absent on
    a CI runner, which has no theme at all, and present on a machine wearing
    it. Treating that as an error turned the public main red immediately after
    the v0.8.9 tag while every dev machine wearing the theme stayed green -
    the exact "passes locally, fails only on CI" class this file exists to
    catch, and it was this file doing it.
    """
    sys.path.insert(0, str(REPO))
    from techdeck.core.plugin_loader import PluginLoader  # noqa: deferred import
    from techdeck.core.constants import gate_enabled      # noqa: deferred import

    loader = PluginLoader(PLUGINS_DIR)
    discovered = {p.id for p in loader.discover_plugins()}

    on_disk = {d.name for d in PLUGINS_DIR.iterdir()
               if d.is_dir() and (d / "plugin.json").exists()}
    for missing in sorted(on_disk - discovered):
        gate = _manifest_gate(missing)
        if gate and not gate_enabled(gate):
            warnings.append(
                f"{missing}: not discovered because its '{gate}' gate is shut "
                f"on this machine - expected, that is what a gate is for")
            continue
        errors.append(f"{missing}: present on disk but NOT discovered by PluginLoader "
                      f"- check plugin.json")

    loaded = 0
    for pid in sorted(discovered):
        ok, msg = loader.validate_plugin(pid)
        if ok:
            loaded += 1
        else:
            errors.append(f"{pid}: validate_plugin failed: {msg}")
    return loaded


# ----------------------------------------------------------------------- main

def main() -> int:
    parser = argparse.ArgumentParser(description="TechDeck ship-readiness checker")
    parser.add_argument("--load", action="store_true",
                        help="also load every plugin via PluginLoader (dev-mode "
                             "equivalent of app startup validation)")
    args = parser.parse_args()

    errors: list[str] = []
    warnings: list[str] = []

    print("TechDeck Ship-Readiness Check")
    print("=" * 60)

    hidden, datas = parse_spec()
    print(f"Spec: {len(hidden)} hiddenimports, {len(datas)} datas entries")

    # E7 - datas
    for required in (("plugins", "plugins"), ("assets", "assets")):
        if required not in datas:
            errors.append(f"TechDeck.spec datas is missing {required!r} - that "
                          f"directory will be absent from the build (Hard Rule 7)")

    # E15 - submodules a package imports by runtime string
    check_runtime_string_imports(hidden, errors, warnings)

    # E17 - companions a package imports from C on first use
    check_lazy_companions(hidden, errors)

    module_map = build_module_map()
    reachable_fp, available_tp = compute_frozen_surface(module_map, hidden)
    print(f"App graph: {len(reachable_fp)} first-party modules reachable from "
          f"{ENTRY_MODULE} (of {len(module_map)} in the package)")

    plugin_dirs = sorted(d for d in PLUGINS_DIR.iterdir() if d.is_dir())
    print(f"Checking {len(plugin_dirs)} plugins...")
    print()

    for plugin_dir in plugin_dirs:
        errs_before, warns_before = len(errors), len(warnings)
        check_plugin(plugin_dir, reachable_fp, available_tp, hidden,
                     module_map, errors, warnings)
        if len(errors) > errs_before:
            status = "FAIL"
        elif len(warnings) > warns_before:
            status = "warn"
        else:
            status = "ok"
        print(f"  [{status:>4}] {plugin_dir.name}")

    if args.load:
        print()
        print("Loading every plugin via PluginLoader (--load)...")
        loaded = load_all_plugins(errors, warnings)
        print(f"  {loaded} plugin(s) loaded and validated")

    print()
    if warnings:
        print(f"WARNINGS ({len(warnings)}):")
        for w in warnings:
            print(f"  W  {w}")
        print()
    if errors:
        print(f"ERRORS ({len(errors)}):")
        for e in errors:
            print(f"  E  {e}")
        print()
        print(f"RESULT: FAIL ({len(errors)} error(s), {len(warnings)} warning(s))")
        return 1

    print(f"RESULT: PASS (0 errors, {len(warnings)} warning(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
