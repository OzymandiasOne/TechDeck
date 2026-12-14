"""922 Production Packets opens the standard steps window (v1.15.0).

Asked for 2026-11-23: the app was the one multi-step 922 app with no tick-box
window. Its second half was a switch in Settings > Apps, so going from the
first run to the second meant leaving the app to flip it, and remembering to
flip it back before the next batch.

What is pinned here:
- the window has two parent steps, one per run of a batch (v1.17.0): step 1
  holds the tracker sheet (v1.19.0), the cutting list and the packet
  drawings, step 2 the folders and binders;
- step 1 and step 2 are EITHER/OR (v1.21.0): step 1 opens ticked, step 2 does
  not, and every option under both starts on;
- the ticks decide what runs, and nothing else does (the old setting is gone);
- closing the window, or ticking nothing, runs nothing and asks for no batch;
- a run that skipped the packet drawings never reports "0 tubes without a
  print" - nobody looked, and the report has to say so.
"""
import importlib.util
import json
import pathlib
import threading

import pytest

PLUGIN_DIR = (pathlib.Path(__file__).resolve().parents[2]
              / "plugins" / "922_production_packets")


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location(
        "pp_steps_test", PLUGIN_DIR / "run.py")
    assert spec is not None and spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class _Console:
    """A console that answers the steps window with fixed ticks (or a cancel)."""

    def __init__(self, ticks, sub=None):
        self.ticks = ticks
        self.sub = sub              # {child key: bool} override, else defaults
        self.groups = None
        self.kwargs = None

    def request_grouped_toggles(self, groups, **kwargs):
        self.groups, self.kwargs = groups, kwargs
        if self.ticks is None:
            return None
        return {g["key"]: {
            "enabled": g["key"] in self.ticks,
            "options": {c["key"]: (self.sub or {}).get(c["key"], c["checked"])
                        for c in g.get("children", [])}}
                for g in groups}


@pytest.fixture
def rig(mod, monkeypatch, tmp_path):
    """run() with the batch pick and both halves replaced by recorders."""
    calls = []
    seen_options = []
    tracker = []
    batch = tmp_path / "Batch 999"
    batch.mkdir()

    def pick(params, override=""):
        calls.append(("pick",))
        return "999", str(batch)

    def step_one(params, log, batch_no, batch_path, root, progress, cancel,
                 do_list, do_packets, do_tracker=False):
        calls.append(("one", do_list, do_packets))
        tracker.append(do_tracker)

    def step_two(params, settings, log, batch_no, batch_path, root, progress,
                 cancel, options=None):
        calls.append(("two",))
        seen_options.append(options)
        return True

    monkeypatch.setattr(mod.sdk, "resolve_922_root", lambda override="": tmp_path)
    monkeypatch.setattr(mod.sdk, "request_922_batch_folder", pick)
    monkeypatch.setattr(mod, "_step_one", step_one)
    monkeypatch.setattr(mod, "_run_step_two", step_two)

    def go(ticks, settings=None, sub=None):
        console = _Console(ticks, sub)
        cancel = threading.Event()
        mod.run({"console": console, "log": lambda *_a: None,
                 "settings": settings or {}}, lambda _p: None, cancel)
        return console, cancel

    go.options = seen_options
    go.tracker = tracker
    return go, calls


# ── the window itself ───────────────────────────────────────────────────────

def test_the_window_has_two_parent_steps_in_run_order(mod):
    """2026-12-11: 'the first two options nested under one option. So we end
    up with two parent options total, and everything else is nested under
    those two.'"""
    groups = mod._dialog_groups()
    assert [g["key"] for g in groups] == [mod.STEP_ONE, mod.STEP_BINDERS]
    assert [c["key"] for c in groups[0]["children"]] == [
        mod.STEP_TRACKER, mod.STEP_LIST, mod.STEP_PACKETS]
    assert [c["label"] for c in groups[0]["children"]] == [
        "Make the tracker sheet", "Build the cutting list",
        "Bind the packet drawings"]


def test_step_one_and_step_two_are_either_or(mod):
    """Carrie, 2026-12-08: 'STEP 1 AND STEP 2 WONT BE RUN AT THE SAME TIME CAN
    U MMAKE IT SO THEY CANT BE SELECTED AT THE SAME TIME'. Both parents share
    one either/or set; the window opens on step 1, the first run of a batch."""
    one, two = mod._dialog_groups()
    assert one["exclusive"] == two["exclusive"] == mod.STEPS_SET
    assert one["checked"] is True and two["checked"] is False
    groups = mod.sdk.exclusive_toggle_groups(mod._dialog_groups())
    assert [g["checked"] for g in groups] == [True, False]


def test_every_option_still_starts_ticked(mod):
    """'Have all of them on by default' (2026-11-23) still holds for the
    options under each step."""
    groups = mod._dialog_groups()
    assert all(c["checked"] for g in groups for c in g["children"])


def test_a_parent_label_fits_the_window(mod):
    """The window clips a label past ~45 characters."""
    assert all(len(g["label"]) <= 45 for g in mod._dialog_groups())


def test_the_window_says_where_step_two_looks_for_the_1ds(rig, mod):
    """Nothing asks for the folder any more, so the window is where a person
    learns which one it is."""
    go, _calls = rig
    console, _cancel = go({mod.STEP_ONE})
    assert mod.PACKETS_SUBFOLDER in console.kwargs["subtext"]


def test_the_window_is_not_sticky(mod):
    """The two runs of a batch want different ticks, so last run's are the
    wrong default for the next one whichever run that is."""
    source = (PLUGIN_DIR / "run.py").read_text(encoding="utf-8")
    assert "remember_as=" not in source


def test_an_untouched_window_runs_step_one_only(rig, mod):
    go, calls = rig
    defaults = {g["key"] for g in mod._dialog_groups() if g["checked"]}
    go(defaults)
    assert calls == [("pick",), ("one", True, True)]


def test_run_opens_the_window_with_the_standard_wording(rig, mod):
    go, _calls = rig
    console, _cancel = go({mod.STEP_ONE})
    assert [g["key"] for g in console.groups] == [
        mod.STEP_ONE, mod.STEP_BINDERS]
    assert console.kwargs["run_button_text"] == "Run Selected"
    assert console.kwargs["window_title"] == "922 Production Packets"


# ── the ticks decide what runs ──────────────────────────────────────────────

def test_the_first_half_alone_is_the_first_run_of_a_batch(rig, mod):
    go, calls = rig
    go({mod.STEP_ONE})
    assert calls == [("pick",), ("one", True, True)]


def test_only_step_two_ticked_runs_only_step_two(rig, mod):
    go, calls = rig
    go({mod.STEP_BINDERS})
    assert calls == [("pick",), ("two",)]


def test_the_cutting_list_can_be_left_alone(rig, mod):
    """The reason to untick it: lengths typed into the workbook by hand."""
    go, calls = rig
    go({mod.STEP_ONE}, sub={mod.STEP_LIST: False})
    assert calls == [("pick",), ("one", False, True)]


def test_the_tracker_sheet_is_made_by_default(rig, mod):
    """It is the first thing done for a batch, and a batch that has its
    sheet already is left alone - so it is safe to leave on."""
    go, calls = rig
    go({mod.STEP_ONE})
    assert go.tracker == [True]


def test_the_tracker_sheet_can_be_left_alone(rig, mod):
    go, calls = rig
    go({mod.STEP_ONE}, sub={mod.STEP_TRACKER: False})
    assert calls == [("pick",), ("one", True, True)]
    assert go.tracker == [False]


def test_the_tracker_sheet_alone_still_runs_step_one(rig, mod):
    go, calls = rig
    go({mod.STEP_ONE}, sub={mod.STEP_LIST: False, mod.STEP_PACKETS: False})
    assert calls == [("pick",), ("one", False, False)]
    assert go.tracker == [True]


def test_the_tracker_sheet_alone_reads_no_drawings(mod, monkeypatch, tmp_path):
    """Making the sheet needs the organizer only; the lengths off every
    drawing are the slow part and belong to the other two."""
    made = []
    monkeypatch.setattr(mod, "_organizer", lambda *a: tmp_path / "org.xlsx")
    monkeypatch.setattr(mod, "_read_tubes", lambda path, log: (
        [{"part": "H1-H2-3A", "serial": "218019941", "desc": "2 X 2"}], [], []))
    monkeypatch.setattr(mod, "_read_pallets", lambda path, log: ({}, {}))
    monkeypatch.setattr(mod, "_make_tracker_sheet",
                        lambda *a: made.append(a[3]))

    def no_drawings(*_a, **_k):
        raise AssertionError("the drawings were read")
    monkeypatch.setattr(mod.cl, "index_drawings", no_drawings)
    monkeypatch.setattr(mod.sdk, "prefetch_paths", no_drawings)
    mod._step_one({}, lambda *_a: None, "999", tmp_path, tmp_path,
                  lambda _p: None, threading.Event(), False, False,
                  do_tracker=True)
    assert made == ["999"]


def test_the_packet_drawings_can_be_left_alone(rig, mod):
    go, calls = rig
    go({mod.STEP_ONE}, sub={mod.STEP_PACKETS: False})
    assert calls == [("pick",), ("one", True, False)]


def test_a_tick_under_step_one_does_nothing_while_step_one_is_clear(rig, mod):
    """Its two ticks stay on underneath; clearing the parent still skips
    the whole step."""
    go, calls = rig
    go({mod.STEP_BINDERS})
    assert calls == [("pick",), ("two",)]


def test_step_one_with_nothing_under_it_selected_is_not_run(rig, mod):
    go, calls = rig
    nothing = {mod.STEP_TRACKER: False, mod.STEP_LIST: False,
               mod.STEP_PACKETS: False}
    _console, cancel = go({mod.STEP_ONE}, sub=nothing)
    assert calls == [] and cancel.is_set()

    go({mod.STEP_ONE, mod.STEP_BINDERS}, sub=nothing)
    assert calls == [("pick",), ("two",)]


def test_both_steps_from_an_older_window_runs_step_one_only(rig, mod):
    """Only a window without either/or support can send both. Step 1 is the
    run that comes first, so that is the one that runs, and the console says
    to run the app again for step 2."""
    go, calls = rig
    go({mod.STEP_ONE, mod.STEP_BINDERS})
    assert calls == [("pick",), ("one", True, True)]


def test_the_old_settings_switch_no_longer_decides_anything(rig, mod):
    """A profile that still carries the retired switch as ON must not be
    thrown into step 2: the window is the only thing that picks the steps."""
    go, calls = rig
    go({mod.STEP_ONE},
       settings={"production_run_binders": True})
    assert calls == [("pick",), ("one", True, True)]


def test_the_retired_switch_is_out_of_the_manifest():
    manifest = json.loads(
        (PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))
    keys = [f["key"] for f in manifest["settings"]["fields"]]
    assert "production_run_binders" not in keys
    source = (PLUGIN_DIR / "run.py").read_text(encoding="utf-8")
    assert "production_run_binders" not in source


# ── backing out runs nothing ────────────────────────────────────────────────

def test_closing_the_window_runs_nothing_and_asks_for_no_batch(rig):
    go, calls = rig
    _console, cancel = go(None)
    assert calls == []
    assert cancel.is_set()


def test_ticking_nothing_runs_nothing_and_asks_for_no_batch(rig):
    go, calls = rig
    _console, cancel = go(set())
    assert calls == []
    assert cancel.is_set()


# ── step 2's own ticks: the two folders, then one per binder ────────────────

def test_step_two_lists_the_folders_then_a_tick_per_binder(mod):
    groups = {g["key"]: g for g in mod._dialog_groups()}
    children = groups[mod.STEP_BINDERS]["children"]
    assert [c["key"] for c in children] == [
        mod.STEP2_PREP, "binder_1", "binder_2", "binder_3", "binder_SAW"]
    assert [c["label"] for c in children] == [
        "1Ds (marked up) and Cover Sheets", "PALLET 1 binder",
        "PALLET 2 binder", "PALLET 3 binder", "SAW TUBES binder"]


def test_everything_under_step_two_starts_selected(mod):
    """Asked for in so many words, 2026-11-23: 'Have all of them on by
    default.'"""
    groups = {g["key"]: g for g in mod._dialog_groups()}
    assert all(c["checked"] for c in groups[mod.STEP_BINDERS]["children"])


def test_a_binder_tick_is_named_after_the_file_it_writes(mod):
    """The label and the file name come from one function, so a row can never
    say PALLET 2 and write something else."""
    groups = {g["key"]: g for g in mod._dialog_groups()}
    for pallet, child in zip(mod.BINDER_PALLETS,
                             groups[mod.STEP_BINDERS]["children"][1:]):
        assert child["key"] == mod._binder_key(pallet)
        assert child["label"] == mod._binder_name(pallet)[:-4] + " binder"


def test_the_ticks_under_step_two_reach_step_two(rig, mod):
    go, calls = rig
    go({mod.STEP_BINDERS}, sub={"binder_2": False})
    assert calls == [("pick",), ("two",)]
    assert go.options[-1] == {mod.STEP2_PREP: True, "binder_1": True,
                              "binder_2": False, "binder_3": True,
                              "binder_SAW": True}


def test_step_two_with_nothing_under_it_selected_is_not_run(rig, mod):
    go, calls = rig
    nothing = dict.fromkeys(
        [mod.STEP2_PREP] + [mod._binder_key(p) for p in mod.BINDER_PALLETS],
        False)
    _console, cancel = go({mod.STEP_BINDERS}, sub=nothing)
    assert calls == [] and cancel.is_set()

    go({mod.STEP_ONE, mod.STEP_BINDERS},
       sub={**nothing, mod.STEP_PACKETS: False})
    # the first half runs alone, and ends with its own "what next" note
    assert calls == [("pick",), ("one", True, False)]


@pytest.fixture
def two(mod, monkeypatch, tmp_path):
    """_step_two with every reader and writer replaced by a recorder.

    Three packets: 1.1 on pallet 1, 2.1 on pallet 2 and SAW.1. Returns
    (call, seen, dirs) where
    `seen` counts what was asked for and written. Step 2 must never ask for
    a folder, so the picker is an error here.
    """
    batch = tmp_path / "Batch 999"
    packets_dir = (batch / "Batch 999 - Documentation" / mod.PACKETS_FOLDER
                   / mod.PACKETS_SUBFOLDER)
    run_dir = packets_dir / mod.rs.RUN_FOLDER
    packets = {
        "1.1": {"serial": "218019941", "pallet": "1",
                "material": "HSS 2.0 X 2.0 X 0.188 NOM"},
        "2.1": {"serial": "218019939", "pallet": "2",
                "material": "HSS 4.0 X 4.0 X 0.25 NOM"},
        "SAW.1": {"serial": "218002101", "pallet": mod.SAW_PALLET,
                  "material": "HSS 5.0 X 5.0 X 0.50 NOM (SAW CUT)"},
    }
    seen = {"looked_in": [], "annotated": [], "covers": [], "bound": {},
            "one_ds": {"1.1": pathlib.Path("1.1.pdf"),
                       "2.1": pathlib.Path("2.1.pdf"),
                       "SAW.1": pathlib.Path("SAW.1.pdf")}}

    def ask(*_a, **_k):
        raise AssertionError("step 2 asked for a folder")

    def match_1ds(folder, pk, log, cancel_event=None):
        seen["looked_in"].append(folder)
        return seen["one_ds"]

    def annotate(src, dest, info, saw, log):
        seen["annotated"].append(dest.name)
        return ["drop blank"]

    def cover_pdf(template, dest, *args, **kwargs):
        seen["covers"].append(dest.name)
        return dest

    def bind(dest, pages, log):
        seen["bound"][dest.name] = [p.name for p in pages]
        return (dest, len(pages)) if pages else None

    monkeypatch.setattr(mod.rs, "read_cutting_list", lambda path, log: packets)
    monkeypatch.setattr(mod.sdk, "request_directory", ask)
    monkeypatch.setattr(mod.rs, "read_tracker", lambda *a: {})
    monkeypatch.setattr(mod.rs, "match_1ds", match_1ds)
    monkeypatch.setattr(mod.rs, "annotate", annotate)
    monkeypatch.setattr(mod, "_organizer", lambda *a: tmp_path / "org.xlsx")
    monkeypatch.setattr(mod, "read_cover_blocks", lambda path, log: {
        "1": {"listing": [], "materials": [
            "HSS 2.0 X 2.0 X 0.188 NOM",
            "HSS 5.0 X 5.0 X 0.50 NOM (SAW CUT)"]},
        "2": {"listing": [], "materials": ["HSS 4.0 X 4.0 X 0.25 NOM"]}})
    monkeypatch.setattr(mod.rs, "cover_pdf", cover_pdf)
    monkeypatch.setattr(mod.rs, "packet_drawings", lambda folder: {})
    monkeypatch.setattr(mod.rs, "bind", bind)

    def call(options):
        return mod._step_two({}, {}, lambda *_a: None, "999", batch, tmp_path,
                             lambda _p: None, threading.Event(), options)

    return call, seen, (run_dir / mod.MARKED_FOLDER,
                        run_dir / mod.COVERS_FOLDER)


def _only(mod, *on):
    """Step 2's options with just the named keys selected."""
    keys = [mod.STEP2_PREP] + [mod._binder_key(p) for p in mod.BINDER_PALLETS]
    return {key: key in on for key in keys}


def test_step_two_with_everything_selected_builds_all_of_it(two):
    call, seen, (marked_dir, _covers) = two
    _run_dir, written, have, total = call(None)
    # Carrie, 2026-12-03: "they'll always be in the 'TechDeck Packets' folder"
    assert seen["looked_in"] == [marked_dir.parent.parent]
    assert seen["looked_in"][0].name == "TechDeck Packets"
    assert sorted(seen["annotated"]) == ["1.1.pdf", "2.1.pdf", "SAW.1.pdf"]
    assert sorted(seen["covers"]) == ["_1.pdf", "_2.pdf", "_SAW.pdf"]
    assert seen["bound"] == {"PALLET 1.pdf": ["_1.pdf", "1.1.pdf"],
                             "PALLET 2.pdf": ["_2.pdf", "2.1.pdf"],
                             "SAW TUBES.pdf": ["_SAW.pdf", "SAW.1.pdf"]}
    assert (have, total, len(written)) == (3, 3, 3)


def test_the_folders_alone_mark_up_and_build_covers_but_bind_nothing(two, mod):
    call, seen, _dirs = two
    _run_dir, written, have, total = call(_only(mod, mod.STEP2_PREP))
    assert len(seen["looked_in"]) == 1
    assert sorted(seen["annotated"]) == ["1.1.pdf", "2.1.pdf", "SAW.1.pdf"]
    assert sorted(seen["covers"]) == ["_1.pdf", "_2.pdf", "_SAW.pdf"]
    assert seen["bound"] == {} and written == []
    assert (have, total) == (3, 3)


def test_a_binder_left_clear_is_not_built(two, mod):
    call, seen, _dirs = two
    options = _only(mod, mod.STEP2_PREP, "binder_1", "binder_SAW")
    _run_dir, written, _have, _total = call(options)
    assert sorted(seen["bound"]) == ["PALLET 1.pdf", "SAW TUBES.pdf"]
    assert len(written) == 2


def test_one_binder_alone_uses_what_is_already_in_the_two_folders(two, mod):
    """Re-binding one pallet after fixing its cover by hand must not rebuild
    that cover, or the hand fix is gone - and must not touch the others."""
    call, seen, (marked_dir, covers_dir) = two
    marked_dir.mkdir(parents=True)
    covers_dir.mkdir(parents=True)
    (marked_dir / "1.1.pdf").write_bytes(b"x")
    (covers_dir / "_1.pdf").write_bytes(b"x")

    _run_dir, written, have, total = call(_only(mod, "binder_1"))
    assert seen["looked_in"] == []
    assert seen["annotated"] == [] and seen["covers"] == []
    assert seen["bound"] == {"PALLET 1.pdf": ["_1.pdf", "1.1.pdf"]}
    # counted over pallet 1 only: pallet 2 and SAW were not asked for, so
    # their missing 1Ds are not this run's business
    assert (have, total, len(written)) == (1, 1, 1)


def test_a_binder_with_no_marked_up_1d_on_disk_is_counted_short(two, mod):
    """...so the run can raise its 'no 1D' action item instead of quietly
    writing nothing."""
    call, seen, _dirs = two
    _run_dir, written, have, total = call(_only(mod, "binder_2"))
    assert seen["looked_in"] == []
    assert (have, total) == (0, 1)
    assert written == []


def test_a_pallet_the_window_has_no_row_for_is_still_bound(two, mod,
                                                         monkeypatch):
    """A pallet 4 has never happened. If it does, it has no tick to clear,
    and leaving its binder out would be a silent gap."""
    packets = {"4.1": {"serial": "218019941", "pallet": "4",
                       "material": "HSS 2.0 X 2.0 X 0.188 NOM"}}
    monkeypatch.setattr(mod.rs, "read_cutting_list", lambda path, log: packets)
    call, seen, _dirs = two
    seen["one_ds"] = {"4.1": pathlib.Path("4.1.pdf")}
    call(_only(mod, mod.STEP2_PREP))
    assert "PALLET 4.pdf" in seen["bound"]


# ── a batch whose 1Ds are not nested yet ────────────────────────────────────

def test_no_1ds_yet_writes_nothing(two):
    """A binder of nothing but its cover page looks finished on the printer."""
    call, seen, _dirs = two
    seen["one_ds"] = {}
    assert call(None) is None
    assert seen["covers"] == [] and seen["bound"] == {}


def _wrap_up(mod, monkeypatch):
    monkeypatch.setattr(mod, "_step_two", lambda *a, **k: None)
    said, cancel = [], threading.Event()
    ok = mod._run_step_two({}, {}, said.append, "999", pathlib.Path("."), None,
                           lambda _p: None, cancel)
    return ok, "\n".join(said), cancel


def test_step_two_with_no_1ds_says_what_is_missing(mod, monkeypatch):
    """Step 2 is always its own run (v1.21.0), so no 1Ds is never a quiet
    skip - it says what is missing."""
    with pytest.raises(mod.sdk.UserFacingError, match="no 1Ds"):
        _wrap_up(mod, monkeypatch)


# ── the report on a run that skipped the packet drawings ────────────────────

def _entry(part):
    return {"part": part, "order": "FL100001", "serial": "218019941",
            "desc": "2.0 X 2.0 X 0.188 NOM", "packet": "1.1", "pallet": "1",
            "length": 12.5, "qty": 1, "review": False, "source": "assembly"}


def _report_text(mod, tmp_path, no_sheet):
    import fitz
    dest = tmp_path / "Production Packets Report (TechDeck) - Batch 999.pdf"
    mod._write_report(dest, "999", [("218019941", [_entry("H1-H2-3A")])],
                      no_sheet, [], lambda *_a: None)
    with fitz.open(str(dest)) as doc:
        return " ".join(page.get_text() for page in doc)


def test_a_run_without_packet_drawings_does_not_report_zero_missing_prints(
        mod, tmp_path):
    text = _report_text(mod, tmp_path, None)
    assert mod.NOT_BOUND in text


def test_a_run_with_packet_drawings_still_reports_the_count(mod, tmp_path):
    text = _report_text(mod, tmp_path, [])
    assert mod.NOT_BOUND not in text
