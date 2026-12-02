"""sdk.start_office_app / sdk.retry_when_office_busy: Office over COM that waits
out a busy Excel or Word instead of failing (gate E18).

Why it exists: when Excel rejects a call as busy, pywin32 can build the next
object it hands back with no type info, and `rng.Copy()` then dies as
"'bool' object is not callable" (911 Setup, P039, 2026-12-01). A COM message
filter makes COM retry the rejected call. Proven by hand against a real modal
Excel on 2026-12-02 (without it: type info silently lost; with it: the call
waited 2.6 s and kept its type info). That test pops an Excel box on screen,
so it is not in the suite; these pin the pieces it depends on."""

import sys
import threading
import types

import pytest

from techdeck.core import plugin_sdk as sdk

GIVE_UP = 0xFFFFFFFF


# ── the retry policy ─────────────────────────────────────────────────────────
def test_a_busy_app_is_asked_again_after_a_short_wait():
    delay = sdk._office_retry_delay(0)
    assert 100 <= delay < 1000          # >= 100 means "wait this long, then retry"
    assert sdk._office_retry_delay(sdk.OFFICE_BUSY_RETRY_MS - 1) == delay


def test_it_gives_up_once_the_app_has_been_busy_too_long():
    assert sdk._office_retry_delay(sdk.OFFICE_BUSY_RETRY_MS) == GIVE_UP
    assert sdk._office_retry_delay(sdk.OFFICE_BUSY_RETRY_MS * 10) == GIVE_UP


def test_the_wait_is_long_enough_for_a_real_busy_spell():
    """Excel's busy spells (clipboard, recalc, a save) run to seconds."""
    assert sdk.OFFICE_BUSY_RETRY_MS >= 10_000


# ── start_office_app routes through the filter, every time ───────────────────
@pytest.fixture
def fake_win32com(monkeypatch):
    calls = []
    client = types.SimpleNamespace(
        DispatchEx=lambda prog: calls.append(("DispatchEx", prog)) or "late",
        gencache=types.SimpleNamespace(
            EnsureDispatch=lambda prog: calls.append(("EnsureDispatch", prog)) or "early"))
    pkg = types.SimpleNamespace(client=client)
    monkeypatch.setitem(sys.modules, "win32com", pkg)
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    monkeypatch.setattr(sdk, "retry_when_office_busy",
                        lambda: calls.append(("filter",)) or True)
    return calls


def test_excel_starts_isolated_and_late_bound_behind_the_filter(fake_win32com):
    assert sdk.start_office_app() == "late"
    assert fake_win32com == [("filter",), ("DispatchEx", "Excel.Application")]


def test_word_can_start_early_bound_behind_the_filter(fake_win32com):
    assert sdk.start_office_app("Word.Application", early_bound=True) == "early"
    assert fake_win32com == [("filter",), ("EnsureDispatch", "Word.Application")]


# ── the real registration (Windows + pywin32 only) ───────────────────────────
def _on_thread(fn):
    out = {}
    t = threading.Thread(target=lambda: out.update(result=fn()))
    t.start()
    t.join(30)
    return out["result"]


def test_it_registers_on_a_plugin_worker_thread():
    pythoncom = pytest.importorskip("pythoncom")

    def body():
        pythoncom.CoInitialize()
        try:
            return sdk.retry_when_office_busy(), sdk.retry_when_office_busy()
        finally:
            pythoncom.CoUninitialize()

    assert _on_thread(body) == (True, True)      # and again is harmless


def test_it_declines_quietly_where_com_cannot_take_a_filter():
    """A multithreaded apartment has no message filter: False, no exception,
    and Office still starts (just without the retry)."""
    pythoncom = pytest.importorskip("pythoncom")

    def body():
        pythoncom.CoInitializeEx(pythoncom.COINIT_MULTITHREADED)
        try:
            return sdk.retry_when_office_busy()
        finally:
            pythoncom.CoUninitialize()

    assert _on_thread(body) is False
