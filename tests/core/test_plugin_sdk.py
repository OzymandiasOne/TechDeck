"""Tests for the pure plugin_sdk helpers (Hard Rules 1-3 header lookup, batch
parsing, tube classification, the batch cache, run-outcome params, and the
user-facing error mapping)."""

import builtins
import threading

import pytest

from techdeck.core import plugin_sdk
from techdeck.core.plugin_executor import PluginExecutor


# ── tiny openpyxl-like worksheet stub ────────────────────────────────────────
class _Cell:
    def __init__(self, value):
        self.value = value


class _WS:
    """rows is a 1-based-by-index list of lists (row-major)."""
    def __init__(self, rows):
        self._rows = rows
        self.max_row = len(rows)
        self.max_column = max((len(r) for r in rows), default=0)

    def cell(self, row=None, column=None):
        try:
            v = self._rows[row - 1][column - 1]
        except IndexError:
            v = None
        return _Cell(v)


def _sheet():
    return _WS([
        [None, None, None],
        ["ORDER", "DYPN", "Source Material"],   # header row 2, mixed case
        ["A1", "D1", "218002867"],
    ])


# ── header helpers ───────────────────────────────────────────────────────────
def test_find_header_col_case_insensitive():
    ws = _sheet()
    assert plugin_sdk.find_header_col(ws, "order", 2) == 1
    assert plugin_sdk.find_header_col(ws, "  source material ", 2) == 3
    assert plugin_sdk.find_header_col(ws, "missing", 2) is None


def test_header_map():
    assert plugin_sdk.header_map(_sheet(), 2) == {
        "ORDER": 1, "DYPN": 2, "SOURCE MATERIAL": 3}


def test_find_header_row_scans_for_required():
    ws = _sheet()
    row, mp = plugin_sdk.find_header_row(ws, ["order", "dypn"])
    assert row == 2 and mp["DYPN"] == 2
    assert plugin_sdk.find_header_row(ws, ["nonexistent"]) == (None, {})


# ── batch parsing ────────────────────────────────────────────────────────────
def test_parse_922_batch():
    f = plugin_sdk.parse_922_batch
    assert f("473") == "473"
    assert f("Batch 473") == "473"
    assert f("PO #473") == "473"
    assert f("#473") == "473"
    assert f("  batch  473 ") == "473"
    assert f("nope") is None
    assert f(None) is None


def test_normalize_911_batch():
    assert plugin_sdk.normalize_911_batch("  v060 ") == "V060"
    assert plugin_sdk.normalize_911_batch(None) == ""


# ── tube classification ──────────────────────────────────────────────────────
def test_tube_class():
    std = next(iter(plugin_sdk.STANDARD_TUBE_MATERIALS))
    ovr = next(iter(plugin_sdk.OVERSIZED_TUBE_MATERIALS))
    assert plugin_sdk.tube_class(std) == "standard"
    assert plugin_sdk.tube_class(f"  {ovr}  ") == "oversized"    # stripped
    assert plugin_sdk.tube_class("not-a-serial") is None
    assert plugin_sdk.tube_class(None) is None


# ── batch-number family cache ────────────────────────────────────────────────
def test_request_batch_number_caches_within_family(monkeypatch):
    calls = []
    monkeypatch.setattr(builtins, "input",
                        lambda prompt="": (calls.append(prompt) or "473"))
    shared = {"922": {}}
    params = {"shared_state": shared, "plugin_family": "922"}

    assert plugin_sdk.request_batch_number(params, "Batch?") == "473"
    assert shared["922"]["batch_number"] == "473"
    # Second same-family plugin reuses the cache — no second prompt.
    assert plugin_sdk.request_batch_number(params, "Batch?") == "473"
    assert len(calls) == 1


# ── run-outcome params round-trip with the executor ──────────────────────────
def test_ticket_units_and_run_outcome_roundtrip():
    p = {}
    plugin_sdk.set_ticket_units(p, 3)
    assert PluginExecutor._ticket_units_from(p) == 3
    plugin_sdk.set_ticket_units(p, 0)                 # clamps to 1
    assert PluginExecutor._ticket_units_from(p) == 1

    p2 = {}
    plugin_sdk.set_run_outcome(p2, plugin_sdk.RUN_OUTCOME_WARNING, "heads up")
    assert PluginExecutor._run_outcome_from(p2) == ("warning", "heads up")


# ── user-facing error mapping ────────────────────────────────────────────────
def test_user_facing_error_normalizes_whitespace():
    e = plugin_sdk.UserFacingError("problem   text", "the   fix")
    assert e.problem == "problem text"
    assert e.fix == "the fix"


def test_as_user_facing_recognizes_and_rejects():
    e = plugin_sdk.UserFacingError("problem", "fix")
    assert plugin_sdk.as_user_facing(e) is e

    perm = PermissionError(13, "denied")
    perm.filename = "C:/x/pricing.xlsm"
    mapped = plugin_sdk.as_user_facing(perm)
    assert mapped is not None
    assert "open in another program" in mapped.problem.lower()

    assert plugin_sdk.as_user_facing(ValueError("plain code bug")) is None


# ── cooperative cancellation ─────────────────────────────────────────────────
def test_cancellation_helpers():
    ev = threading.Event()
    # None + unset -> not cancelled; helpers are no-ops.
    assert plugin_sdk.cancelled(None) is False
    assert plugin_sdk.cancelled(ev) is False
    plugin_sdk.raise_if_cancelled(ev)
    plugin_sdk.raise_if_cancelled(None)
    # Set -> cancelled; raise_if_cancelled raises PluginCancelled (an Exception,
    # so the executor's generic handler can't miss it, but it's ordered first).
    ev.set()
    assert plugin_sdk.cancelled(ev) is True
    # BaseException (not Exception) so a plugin's `except Exception` around
    # per-file work can't swallow a cancel; the executor still catches it.
    assert issubclass(plugin_sdk.PluginCancelled, BaseException)
    assert not issubclass(plugin_sdk.PluginCancelled, Exception)
    with pytest.raises(plugin_sdk.PluginCancelled):
        plugin_sdk.raise_if_cancelled(ev)


def test_as_user_facing_walks_cause_chain():
    inner = plugin_sdk.UserFacingError("inner problem", "fix")
    try:
        try:
            raise inner
        except plugin_sdk.UserFacingError as e:
            raise RuntimeError("wrapped") from e
    except RuntimeError as outer:
        assert plugin_sdk.as_user_facing(outer) is inner


# ── visible_sheetnames (hidden staging sheets must not win sheet scans) ─────
def test_visible_sheetnames_filters_hidden():
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "FORMING"
    wb.active.sheet_state = "hidden"
    wb.create_sheet("PO- 4130")
    hidden2 = wb.create_sheet("PRICING")
    hidden2.sheet_state = "veryHidden"
    wb.create_sheet("Notes")
    assert plugin_sdk.visible_sheetnames(wb) == ["PO- 4130", "Notes"]


def test_nest_id_re_is_the_hard_rule_3_shape():
    """The canonical nest-id pattern (single home since 2026-08-17; six
    plugins alias it as their local _NEST_RE). Positive: legacy numeric,
    P/S-prefixed, alphanumeric-with-digit. Negative: the junk that used to
    leak in as nests."""
    from techdeck.core.plugin_sdk import NEST_ID_RE, is_nest_id
    for good in ("503633", "P08229", "S045123", "5CDAVW", "9FANDR", "GX030"):
        assert NEST_ID_RE.match(good), good
        assert is_nest_id(f"  {good}  "), good
    for junk in ("TOTALS", "NEST PACKAGES", "", "12", "ABCDEFGH", "WPDD"):
        assert not is_nest_id(junk), junk


def test_plugin_nest_regexes_are_aliases_not_copies():
    """The pattern was revised once (the alphanumeric branch) and the fix
    had to land in six files. Guard the dedup: no plugin may re-compile a
    pattern containing the nest shape's tell ([PS]?\d{3,})."""
    from pathlib import Path
    plugins = Path(__file__).resolve().parents[2] / "plugins"
    offenders = []
    for py in plugins.rglob("*.py"):
        for i, line in enumerate(
                py.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            # Only actual pattern strings count - a comment DESCRIBING the
            # shape is fine (batch_auditor documents it in prose).
            if "[PS]?" in line and ("re.compile" in line
                                    or 'r"' in line or "r'" in line):
                offenders.append(f"{py.relative_to(plugins.parent)}:{i}")
    assert offenders == [], (
        "re-typed Hard Rule 3 nest regex (alias sdk.NEST_ID_RE instead): "
        + ", ".join(offenders))


def test_load_sibling_resolves_beside_the_anchor(tmp_path):
    """Sibling plugins always sit in one flat dir beside the caller, in every
    layout - the anchor (the caller's __file__) is what makes the resolution
    layout-proof."""
    from techdeck.core.plugin_sdk import load_sibling
    plugins = tmp_path / "plugins"
    (plugins / "911_setup").mkdir(parents=True)
    sibling = plugins / "911_remove_ticket"
    sibling.mkdir()
    (sibling / "run.py").write_text("MAGIC = 'stamp helpers'\n",
                                    encoding="utf-8")

    mod = load_sibling("911_remove_ticket",
                       anchor=str(plugins / "911_setup" / "run.py"))
    assert mod.MAGIC == "stamp helpers"


def test_load_sibling_missing_is_user_facing(tmp_path):
    import pytest
    from techdeck.core.plugin_sdk import UserFacingError, load_sibling
    plugins = tmp_path / "plugins"
    (plugins / "911_setup").mkdir(parents=True)
    with pytest.raises(UserFacingError):
        load_sibling("not_installed_app",
                     anchor=str(plugins / "911_setup" / "run.py"))


# ── background prefetcher (prefetch_paths) ──────────────────────────────────
def _wait_done(handle, timeout=5.0):
    import time
    deadline = time.time() + timeout
    while not handle.done() and time.time() < deadline:
        time.sleep(0.01)
    assert handle.done(), "prefetch threads did not finish in time"


def test_prefetch_paths_hydrates_only_placeholders(monkeypatch):
    hydrated = []
    monkeypatch.setattr(plugin_sdk, "is_cloud_placeholder",
                        lambda p: str(p).endswith("cloud"))
    monkeypatch.setattr(plugin_sdk, "hydrate_cloud_file",
                        lambda p, **kw: hydrated.append(str(p)))
    h = plugin_sdk.prefetch_paths(["a.cloud", "b.local", "c.cloud"])
    _wait_done(h)
    assert sorted(hydrated) == ["a.cloud", "c.cloud"]
    assert h.checked == 3 and h.hydrated == 2


def test_prefetch_paths_stops_on_cancel(monkeypatch):
    monkeypatch.setattr(plugin_sdk, "is_cloud_placeholder", lambda p: False)
    cancel = threading.Event()
    cancel.set()
    h = plugin_sdk.prefetch_paths((f"f{i}" for i in range(10_000)),
                                  cancel_event=cancel)
    _wait_done(h)
    # Producer bails before feeding the queue when cancel is already set.
    assert h.checked < 100


def test_prefetch_paths_survives_bad_generator_and_hydrate_errors(monkeypatch):
    monkeypatch.setattr(plugin_sdk, "is_cloud_placeholder", lambda p: True)

    def _boom(p, **kw):
        raise OSError("cloud gone")
    monkeypatch.setattr(plugin_sdk, "hydrate_cloud_file", _boom)

    def gen():
        yield "one"
        raise RuntimeError("walk died")
    h = plugin_sdk.prefetch_paths(gen())
    _wait_done(h)  # neither the generator nor hydrate failures may leak
    assert h.checked == 1 and h.hydrated == 0


def test_hydrate_cloud_file_should_stop_returns_quietly(tmp_path):
    f = tmp_path / "big.bin"
    f.write_bytes(b"x" * (2 * 1024 * 1024))
    # should_stop=True after the first chunk: returns without error.
    plugin_sdk.hydrate_cloud_file(f, should_stop=lambda: True)
    plugin_sdk.hydrate_cloud_file(f, should_stop=lambda: False)


# ── work-packet vs drawing binder (922 order folders) ────────────────────────
# A 922 order folder holds the order's work packet AND, often, the drawing
# binder that was exported alongside it. Windows lists 'Binder1.pdf' BEFORE
# 'BK394153 NOFORN.pdf', so every app that took "the first PDF in the folder"
# was stamping the drawing (reported by a Pallet Stamper user, 2026-08-20).
# Name alone can't settle it - a binder isn't always named 'Binder' - so the
# page-1 title block is what decides.

def _make_pdf(path, lines):
    import fitz
    doc = fitz.open()
    page = doc.new_page(width=792, height=612)
    y = 72
    for line in lines:
        page.insert_text(fitz.Point(72, y), line, fontsize=10)
        y += 16
    doc.save(str(path))
    doc.close()


_DRAWING_TEXT = ["DO NOT SCALE DRAWING", "UNLESS OTHERWISE SPECIFIED",
                 "ENG APPR.", "MFG APPR.", "SHEET 1 OF 1"]
_PACKET_TEXT = ["QA FRM 922", "Work Instruction Description:",
                "Order#:  BK394153", "Lead Trade:  922"]


def test_is_drawing_pdf_tells_a_title_block_from_a_work_packet(tmp_path):
    drawing = tmp_path / "Binder1.pdf"
    packet = tmp_path / "BK394153.pdf"
    _make_pdf(drawing, _DRAWING_TEXT)
    _make_pdf(packet, _PACKET_TEXT)
    assert plugin_sdk.is_drawing_pdf(drawing) is True
    assert plugin_sdk.is_drawing_pdf(packet) is False


def test_an_unreadable_file_is_neither_a_drawing_nor_a_packet(tmp_path):
    """'I could not read it' is its own answer.

    It used to collapse into "not a drawing", which `find_work_packet` then
    read as "so it is the packet" - and a file we cannot read is the last one
    that should take a stamp.
    """
    broken = tmp_path / "BK394153.pdf"
    broken.write_bytes(b"not a pdf at all")
    assert plugin_sdk.classify_pdf(broken) == "unreadable"
    assert plugin_sdk.is_drawing_pdf(broken) is False
    assert plugin_sdk.is_work_packet_pdf(broken) is False


def test_find_work_packet_skips_the_drawing_binder(tmp_path):
    """The reported bug: 'Binder1.pdf' sorts first and used to win."""
    order = tmp_path / "BK394153-R7924463-H9"
    order.mkdir()
    _make_pdf(order / "Binder1.pdf", _DRAWING_TEXT)
    _make_pdf(order / "BK394153 NOFORN.pdf", _PACKET_TEXT)

    assert plugin_sdk.find_work_packet(order).name == "BK394153 NOFORN.pdf"


def test_find_work_packet_catches_a_binder_not_named_binder(tmp_path):
    """Name ranking is only a hint; the title-block read is the decision."""
    order = tmp_path / "BK394153-R7924463-H9"
    order.mkdir()
    _make_pdf(order / "AAA shop print.pdf", _DRAWING_TEXT)
    _make_pdf(order / "work packet.pdf", _PACKET_TEXT)

    assert plugin_sdk.find_work_packet(order).name == "work packet.pdf"


def test_find_work_packet_returns_none_when_only_drawings_are_there(tmp_path):
    """Callers must get 'nothing to do', never 'stamp the first PDF anyway'."""
    order = tmp_path / "BK394153-R7924463-H9"
    order.mkdir()
    _make_pdf(order / "Binder1.pdf", _DRAWING_TEXT)
    _make_pdf(order / "Binder2.pdf", _DRAWING_TEXT)

    assert plugin_sdk.find_work_packet(order) is None


def test_find_work_packet_ignores_lock_and_temp_files(tmp_path):
    order = tmp_path / "BK394153-R7924463-H9"
    order.mkdir()
    (order / "~$BK394153.pdf").write_bytes(b"%PDF-1.4\n")
    (order / "tmpzz99aa11.pdf").write_bytes(b"%PDF-1.4\n")
    _make_pdf(order / "BK394153.pdf", _PACKET_TEXT)

    assert plugin_sdk.find_work_packet(order).name == "BK394153.pdf"


def test_find_work_packet_prefers_the_order_numbered_pdf(tmp_path):
    order = tmp_path / "BK394153-R7924463-H9"
    order.mkdir()
    _make_pdf(order / "AAA other.pdf", _PACKET_TEXT)
    _make_pdf(order / "BK394153.pdf", _PACKET_TEXT)

    assert plugin_sdk.find_work_packet(order).name == "BK394153.pdf"


def test_find_work_packet_on_an_empty_folder(tmp_path):
    order = tmp_path / "BK394153-R7924463-H9"
    order.mkdir()
    assert plugin_sdk.find_work_packet(order) is None


# ── a sketch is not a drawing, and it is not a packet either ─────────────────
# Reported 2026-09-23 on Batch 494 / BN331786-R8653362-H11L. The order folder
# held `BN331786 Sketch.pdf` and `BN331786.pdf`; both are named for the order,
# so the tie broke on the filename - and a space (0x20) sorts before a dot
# (0x2E), putting the sketch first. It showed no title block, "not a drawing"
# meant "packet", and it took the red stamp while the real packet stayed blank.
# Measured that day: 6 of 252 live order folders were stamped on the wrong file.
#
# The rule since: a packet must PROVE it is one. Those markers appear on 252 of
# 252 live work packets and on 0 of 166 drawings and 0 of 9 sketches/prints.

_SKETCH_TEXT = ["FLAT PATTERN", "BEND ALLOWANCE", "SHEET 1 OF 9"]


def test_classify_pdf_names_all_four_kinds(tmp_path):
    _make_pdf(tmp_path / "d.pdf", _DRAWING_TEXT)
    _make_pdf(tmp_path / "p.pdf", _PACKET_TEXT)
    _make_pdf(tmp_path / "s.pdf", _SKETCH_TEXT)
    (tmp_path / "x.pdf").write_bytes(b"nope")

    assert plugin_sdk.classify_pdf(tmp_path / "d.pdf") == "drawing"
    assert plugin_sdk.classify_pdf(tmp_path / "p.pdf") == "packet"
    assert plugin_sdk.classify_pdf(tmp_path / "s.pdf") == "other"
    assert plugin_sdk.classify_pdf(tmp_path / "x.pdf") == "unreadable"


def test_find_work_packet_skips_the_sketch_that_sorts_first(tmp_path):
    """The reported bug, exactly as the live folder was laid out."""
    order = tmp_path / "BN331786-R8653362-H11L"
    order.mkdir()
    _make_pdf(order / "BN331786 Sketch.pdf", _SKETCH_TEXT)
    _make_pdf(order / "BN331786.pdf", _PACKET_TEXT)
    _make_pdf(order / "Binder8.pdf", _DRAWING_TEXT)
    # the ordering that caused it - the sketch really does come first
    assert sorted(p.name for p in order.iterdir())[0] == "BN331786 Sketch.pdf"

    assert plugin_sdk.find_work_packet(order).name == "BN331786.pdf"


def test_find_work_packet_returns_none_when_nothing_proves_it_is_a_packet(tmp_path):
    """A folder of sketches has no packet - and must not nominate one."""
    order = tmp_path / "BN331786-R8653362-H11L"
    order.mkdir()
    _make_pdf(order / "BN331786 Sketch.pdf", _SKETCH_TEXT)
    _make_pdf(order / "BN331786 Prints.pdf", _SKETCH_TEXT)

    assert plugin_sdk.find_work_packet(order) is None


def test_report_classifies_every_pdf_including_after_the_packet(tmp_path):
    """The packet sorts FIRST here, so a lazy scan would never look at the
    binder - and would never find the stray stamp sitting on it."""
    order = tmp_path / "BN331786-R8653362-H11L"
    order.mkdir()
    _make_pdf(order / "BN331786.pdf", _PACKET_TEXT)
    _make_pdf(order / "Binder8.pdf", _DRAWING_TEXT)
    _make_pdf(order / "zzz sketch.pdf", _SKETCH_TEXT)

    packet, others = plugin_sdk.find_work_packet_report(order)
    assert packet.name == "BN331786.pdf"
    assert dict((p.name, k) for p, k in others) == {
        "Binder8.pdf": "drawing", "zzz sketch.pdf": "other"}


def test_both_packet_layouts_are_recognised(tmp_path):
    """86 of the 252 live packets are the 'DESKTOP WORK PACKAGE' layout rather
    than the 'FRM 922' one."""
    _make_pdf(tmp_path / "a.pdf", ["GENERAL DYNAMICS - ELECTRIC BOAT",
                                   "DESKTOP WORK PACKAGE"])
    _make_pdf(tmp_path / "b.pdf", ["QA FRM 922", "MOVE TO LOCATION"])
    assert plugin_sdk.classify_pdf(tmp_path / "a.pdf") == "packet"
    assert plugin_sdk.classify_pdf(tmp_path / "b.pdf") == "packet"


# ───────────────────────────── a work packet with no text layer (2026-11-02)

class TestFlattenedWorkPacket:
    """Carrie, 2026-11-02: the pallet stamper has been skipping orders.

    The cause, found in her debug report and confirmed against the live files:
    some packets reach us re-printed through Windows' "Microsoft Print To PDF",
    which turns every character into vector outlines. The page LOOKS normal and
    says `Lead Trade: 922` in plain sight, but `get_text()` returns nothing, so
    `classify_pdf` called it 'other' and the order went unstamped.

    Thirteen orders across batches 510-514; 508 and 509 were clean. In batch
    514 the five that failed were EXACTLY the five whose producer is
    "Microsoft: Print To PDF" - the other 31 are iText, the real EB system.
    """

    def _page(self, text):
        """A one-page PDF carrying `text` as real text."""
        import fitz
        doc = fitz.open()
        page = doc.new_page()
        y = 72
        for line in text.split("\n"):
            page.insert_text((40, y), line, fontsize=10)
            y += 14
        return doc

    def test_a_rich_page_never_reaches_the_reader(self, tmp_path, monkeypatch):
        """The cost guard: OCR must not run on an ordinary packet."""
        from techdeck.core import plugin_sdk as sdk
        doc = self._page("LEAD TRADE: 922\n" + "SOME OTHER CONTENT " * 12)
        dest = tmp_path / "packet.pdf"
        doc.save(str(dest))
        doc.close()

        called = []
        monkeypatch.setattr(sdk, "_page_text_ocr",
                            lambda *a, **k: called.append(1) or "")
        assert sdk.classify_pdf(dest) == "packet"
        assert called == [], "a page with real text must not pay for OCR"

    def test_an_almost_empty_page_falls_back_to_the_reader(self, tmp_path,
                                                           monkeypatch):
        """Not simply "empty": a flattened packet TechDeck already stamped in
        an earlier batch carries the stamp and nothing else, about 20
        characters. Batch 510's XY686793 reads `BATCH: 385 PALLET: 3` and
        batch 511's BL361287 reads `PO 418 PALLET 2` - both were still missed
        when the trigger was "no text at all"."""
        from techdeck.core import plugin_sdk as sdk
        doc = self._page("BATCH: 385\nPALLET: 3")
        dest = tmp_path / "flat.pdf"
        doc.save(str(dest))
        doc.close()

        assert sdk.classify_pdf(dest) == "other", "nothing to go on yet"
        monkeypatch.setattr(
            sdk, "_page_text_ocr",
            lambda *a, **k: "ORDER#: BM351780 LEAD TRADE: 922 FRM 922")
        assert sdk.classify_pdf(dest) == "packet"

    def test_the_reader_failing_leaves_the_old_behaviour(self, tmp_path,
                                                         monkeypatch):
        """Best effort: no reader in the build must not make things worse."""
        from techdeck.core import plugin_sdk as sdk
        doc = self._page("BATCH: 385\nPALLET: 3")
        dest = tmp_path / "flat.pdf"
        doc.save(str(dest))
        doc.close()
        monkeypatch.setattr(sdk, "_page_text_ocr", lambda *a, **k: "")
        assert sdk.classify_pdf(dest) == "other"
        # and the little text there was is still what the caller gets
        assert "PALLET: 3" in (sdk.read_page1_text(dest) or "")

    def test_a_marker_survives_the_reader_dropping_spaces(self):
        """Real OCR output off one of these pages ran words together -
        `FOROFFICIALUSEONLY`, `GENERALDYNAMICS` - so a marker is matched
        against the squashed text too."""
        from techdeck.core import plugin_sdk as sdk
        assert sdk.text_is_work_packet("ORDER#: BM351780 LEADTRADE: 922")
        assert sdk.text_is_work_packet("QA FRM922 PAGE 1")
        assert sdk.text_is_work_packet("DESKTOPWORKPACKAGE")
        # the ordinary spelling still works
        assert sdk.text_is_work_packet("LEAD TRADE: 922")
        # and a drawing is still not a packet
        assert not sdk.text_is_work_packet(
            "DO NOT SCALE DRAWING UNLESS OTHERWISE SPECIFIED")

    def test_a_title_block_survives_it_too(self):
        from techdeck.core import plugin_sdk as sdk
        assert sdk.text_has_title_block("DONOTSCALEDRAWING ENGAPPR")
        assert sdk.text_has_title_block(
            "DO NOT SCALE DRAWING UNLESS OTHERWISE SPECIFIED")
        # one marker is still not enough
        assert not sdk.text_has_title_block("ENG APPR")

    def test_squash_is_only_about_whitespace(self):
        from techdeck.core import plugin_sdk as sdk
        assert sdk._squash("  lead\ttrade\n922 ") == "LEADTRADE922"
        assert sdk._squash(None) == ""


# ── sheet_by_headers (never the sheet somebody left open) ───────────────────
def _three_sheets():
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "Notes"
    staging = wb.create_sheet("FORMING")
    staging.append(["DYPN", "QTY"])
    staging.sheet_state = "hidden"
    wb.create_sheet("PO- 4130").append(["dypn ", "Qty"])
    return wb


def test_sheet_by_headers_prefers_the_name_then_the_headers():
    wb = _three_sheets()
    find = plugin_sdk.sheet_by_headers
    assert find(wb, ["DYPN", "QTY"]).title == "PO- 4130"      # hidden loses
    assert find(wb, ["DYPN", "QTY"], name="notes ").title == "Notes"
    assert find(wb, ["DYPN", "QTY"], name="BATCH").title == "PO- 4130"
    assert find(wb, ["DYPN", "NEST"]) is None
    assert find(wb, ["DYPN", "NEST"], name="BATCH") is None


def test_sheet_by_headers_ignores_the_open_sheet_and_charts():
    wb = _three_sheets()
    wb.create_chartsheet("Chart", 0)
    for i in range(len(wb.sheetnames)):
        wb.active = i
        assert plugin_sdk.sheet_by_headers(wb, ["DYPN", "QTY"]).title == "PO- 4130"
