"""922 Production Packets v1.19.0 - the batch's sheet in the Material Use Tracker.

Rules settled with Anthony 2026-12-11 (tracker_sheet.py has them in full):
- the sheet is named after the batch, columns A-E: PALLET, ITEM, QTY (1),
  SIZE, LENGTH - TAG and the rest are Carrie's;
- LENGTH lists every piece (tag) of that material likely still in the shop,
  lengths only, shortest first. A piece's MOST RECENT row decides it:
  processed -> its DROP; not processed -> its ESTIMATED AFTER RUN in stars,
  `*~70*` when that row's LENGTH was a '~' estimate. Under 12" is used up;
- an untagged row is a piece of its own, unless its NOTES say 'DROP FROM
  BATCH n' - then it IS the piece it continues;
- a material on a second pallet gets "goob" instead of a list;
- hidden sheets before batch 432 are over a year old and are not read;
- a batch that already has its sheet is never touched.
"""
import importlib.util
import pathlib

import openpyxl
import pytest

PLUGIN_DIR = (pathlib.Path(__file__).resolve().parents[2]
              / "plugins" / "922_production_packets")
HEAD = ("PALLET ", "ITEM", "QTY", "SIZE", "LENGTH", "PR", "TAG",
        "ESTIMATED AFTER RUN ", "DROP ", "MEI", "NOTES ")
ITEM = 218019941


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, PLUGIN_DIR / file)
    assert spec is not None and spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def ts():
    return _load("pp_tracker_sheet_test", "tracker_sheet.py")


@pytest.fixture(scope="module")
def run_mod():
    return _load("pp_tracker_run_test", "run.py")


def _rows(batch, *pieces, item=ITEM):
    """A tracker sheet as rows of values. A piece is
    (length, tag, est, drop) or (length, tag, est, drop, notes)."""
    out = [(f"BATCH {batch}",), HEAD]
    for p in pieces:
        length, tag, est, drop, notes = (tuple(p) + (None,))[:5]
        out.append((2, item, 1, "2.0 SQ X .188", length, None, tag, est,
                    drop, None, notes))
    out += [(None,), (None, None, "=SUM(C$3:C9)"), (None,),
            (None, None, None, "SALES ORDER"),
            ("PLATE USAGE ", None, None, None, None, None, "USED "),
            ("Z2554", "262028653-11")]
    return out


def _history(ts, sheets):
    return {b: ts.parse_sheet(rows) for b, rows in sheets.items()}


def _lengths(ts, sheets, item=ITEM):
    history = _history(ts, sheets)
    keys = ts.piece_keys(history)
    return [text for _n, text, _k, _b in
            ts.active_pieces(history, str(item), keys)]


# ── reading a sheet ─────────────────────────────────────────────────────────

def test_a_sheet_reads_its_tubes_and_stops_before_the_plate_usage(ts):
    got = ts.parse_sheet(_rows(500, (240, "46954R", 80, 84)))
    assert [(r["item"], r["tag"], r["drop"]) for r in got] == [
        (str(ITEM), "46954R", 84)]


def test_a_tag_typed_as_a_number_is_one_piece(ts):
    """Excel hands 261820 back as 261820.0 on some rows."""
    assert _lengths(ts, {500: _rows(500, (240, 261820, 100, 120)),
                         505: _rows(505, (120, 261820.0, 60, 70))}) == ["70"]


# ── what LENGTH lists ───────────────────────────────────────────────────────

def test_a_processed_piece_shows_its_drop(ts):
    assert _lengths(ts, {500: _rows(500, (240, "A", 80, 84))}) == ["84"]


def test_the_most_recent_row_of_a_piece_decides_it(ts):
    assert _lengths(ts, {500: _rows(500, (240, "A", 80, 84)),
                         505: _rows(505, (84, "A", 40, 43))}) == ["43"]


def test_a_piece_under_12_inches_is_used_up(ts):
    """'Every part that has gone below 12 should just show as 0 ... that's
    how you determine if the tag has been retired.'"""
    assert _lengths(ts, {500: _rows(500, (40, "A", 0, 11),
                                    (40, "B", 10, 12),
                                    (40, "C", 0, 0))}) == ["12"]


def test_a_piece_not_processed_yet_shows_its_estimate_in_stars(ts):
    assert _lengths(ts, {520: _rows(520, (120, "A", 70, None))}) == ["*70*"]


def test_a_tilde_length_carries_into_the_stars(ts):
    assert _lengths(ts, {521: _rows(521, ("~90", "A", 70, None))}) == [
        "*~70*"]


def test_an_estimate_under_12_is_used_up_too(ts):
    assert _lengths(ts, {521: _rows(521, (120, None, 0, None))}) == []


def test_an_untagged_row_is_a_piece_of_its_own(ts):
    """'Act as if it does have a tag.' A fresh stick on a batch not yet
    processed has no tag until the shop reports it."""
    assert _lengths(ts, {519: _rows(519, (240, "A", 50, 41)),
                         521: _rows(521, (240, None, 180, None))}) == [
        "41", "*180*"]


def test_a_drop_from_batch_note_is_the_same_piece_not_another(ts):
    """Batch 518 -> 520 -> 521, as on the real tracker for 2.5 SQ X .188:
    one piece, shown once, at its newest estimate."""
    assert _lengths(ts, {
        518: _rows(518, (165, "204143", 115, 131)),
        520: _rows(520, (131, None, 110, None,
                         "DROP FROM BATCH 518 (ESTIMATED) ")),
        521: _rows(521, ("~90", None, 70, None,
                         "DROP FROM BATCH 520 (ESTIMATED) ")),
    }) == ["*~70*"]


def test_the_note_picks_the_row_whose_drop_is_this_length(ts):
    """Batch 518 cut 2.0 SQ X .188 from two pieces; 520's 30 is the one
    that dropped 30, not the one that dropped 0."""
    assert _lengths(ts, {
        518: _rows(518, (120, "535614", 35, 0), (120, "535616", 30, 30)),
        520: _rows(520, (30, None, 20, None, "DROP FROM BATCH 518")),
    }) == ["*20*"]


def test_lengths_only_shortest_first(ts):
    assert _lengths(ts, {500: _rows(500, (240, "A", 80, 84),
                                    (240, "B", 10, 16)),
                         521: _rows(521, (120, None, 20, None))}) == [
        "16", "*20*", "84"]


def test_another_material_is_not_listed(ts):
    assert _lengths(ts, {500: _rows(500, (240, "A", 80, 84),
                                    item=218026962)}) == []


# ── which sheets are read ───────────────────────────────────────────────────

def _book(sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, state, rows in sheets:
        ws = wb.create_sheet(name)
        ws.sheet_state = state
        for row in rows:
            ws.append(list(row))
    return wb


def test_hidden_sheets_before_432_are_over_a_year_old(ts):
    wb = _book([("431", "hidden", _rows(431, (240, "OLD", 100, 100))),
                ("432", "hidden", _rows(432, (240, "KEPT", 100, 100))),
                ("515", "hidden", _rows(515, (240, "HID", 100, 90))),
                ("516", "visible", _rows(516, (240, "NEW", 100, 95))),
                ("NOTES", "visible", [("notes",)])])
    assert sorted(ts.read_history(wb, 600)) == [432, 515, 516]


def test_a_visible_sheet_is_read_whatever_its_number(ts):
    wb = _book([("300", "visible", _rows(300, (240, "A", 100, 100)))])
    assert sorted(ts.read_history(wb, 600)) == [300]


def test_this_batch_and_later_ones_are_not_history(ts):
    wb = _book([("521", "visible", _rows(521, (240, "A", 1, 1))),
                ("522", "visible", _rows(522, (240, "B", 1, 1))),
                ("523", "visible", _rows(523, (240, "C", 1, 1)))])
    assert sorted(ts.read_history(wb, 522)) == [521]


# ── the rows written ────────────────────────────────────────────────────────

def test_the_rows_are_a_e_with_a_blank_row_between_pallets(ts):
    history = _history(ts, {500: _rows(500, (240, "A", 80, 84))})
    rows = ts.plan_rows([("1", [(str(ITEM), "2.0 X 2.0 X 0.188")]),
                         ("SAW", [("218026962", "2.5 X 2.5 X 0.188")])],
                        history)
    assert rows == [(1, ITEM, 1, "2.0 SQ X .188", "84"),
                    None,
                    ("SAW", 218026962, 1, "2.5 X 2.5 X 0.188", None)]


def test_a_material_on_a_later_pallet_says_goob(ts):
    """'for the consecutive pallets for that source material, you write
    "goob". Dont question it.' - Carrie, 2026-12-11."""
    history = _history(ts, {500: _rows(500, (240, "A", 80, 84))})
    rows = ts.plan_rows([("2", [(str(ITEM), "x")]),
                         ("3", [(str(ITEM), "x")])], history)
    assert [r[4] for r in rows if r] == ["84", "goob"]
    assert ts.CARRY_OVER == "goob"


def test_a_retired_serial_is_written_as_the_one_stocked_today(ts):
    rows = ts.plan_rows([("1", [("218003095", "3.0 X 3.0 X 0.25")])], {})
    assert rows[0][1] == 218136140


def test_a_lone_number_goes_in_as_a_number_a_list_as_text(ts):
    assert ts.cell_value("84") == 84
    assert ts.cell_value("31.5") == 31.5
    for text in ("16, 84", "*70*", "*~70*", "goob"):
        assert ts.cell_value(text) == text


def test_an_empty_sheet_is_never_written(ts, tmp_path):
    with pytest.raises(ValueError):
        ts.write_sheet(tmp_path / "t.xlsx", "999", [None, None], print)


# ── the step in the app ─────────────────────────────────────────────────────

def _tracker(root, *names):
    folder = root / "2 - Planning"
    folder.mkdir(parents=True)
    wb = _book([(n, "visible", _rows(int(n), (240, "A", 80, 84)))
                for n in names])
    wb.save(folder / "EB 922 Material Use Tracker.xlsx")


TUBES = [{"part": "H1-H2-3A", "serial": str(ITEM),
          "desc": "HSS 2.0 X 2.0 X 0.188"}]


def _pallets(run_mod):
    return {run_mod._norm_material("HSS 2.0 X 2.0 X 0.188"): [
        {"pallet": "2", "idx": "1", "order": 0, "text": "2.0 X 2.0 X 0.188",
         "saw": False},
        {"pallet": "3", "idx": "1", "order": 1, "text": "2.0 X 2.0 X 0.188",
         "saw": False}]}


@pytest.fixture
def writes(run_mod, monkeypatch):
    seen = []
    monkeypatch.setattr(run_mod.ts, "backup",
                        lambda tracker, batch, log: seen.append("backup") or tracker)
    monkeypatch.setattr(run_mod.ts, "write_sheet",
                        lambda tracker, batch, rows, log:
                        seen.append(("write", batch, rows)) or "written")
    return seen


def test_a_batch_with_its_sheet_already_is_left_alone(run_mod, tmp_path, writes):
    _tracker(tmp_path, "521", "522")
    said = []
    run_mod._make_tracker_sheet({}, said.append, tmp_path, "522", TUBES,
                                _pallets(run_mod))
    assert writes == []                       # not even a backup
    assert any("left exactly as it is" in s for s in said)


def test_a_new_batch_is_backed_up_then_written(run_mod, tmp_path, writes):
    _tracker(tmp_path, "520", "521")
    run_mod._make_tracker_sheet({}, lambda *_a: None, tmp_path, "522", TUBES,
                                _pallets(run_mod))
    assert writes[0] == "backup"
    _w, batch, rows = writes[1]
    assert batch == "522"
    assert rows == [(2, ITEM, 1, "2.0 SQ X .188", "84"),
                    None,
                    (3, ITEM, 1, "2.0 SQ X .188", "goob")]


def test_a_tracker_that_cannot_be_saved_is_a_warning_not_a_failed_run(
        run_mod, tmp_path, monkeypatch, writes):
    """The cutting list and the packets still get built."""
    _tracker(tmp_path, "521")

    def locked(*_a):
        raise run_mod.sdk.UserFacingError("The tracker is open somewhere.")
    monkeypatch.setattr(run_mod.ts, "write_sheet", locked)
    params = {}
    run_mod._make_tracker_sheet(params, lambda *_a: None, tmp_path, "522",
                                TUBES, _pallets(run_mod))
    assert params["run_outcome"]["status"] == run_mod.sdk.RUN_OUTCOME_WARNING


def test_no_tracker_is_a_warning(run_mod, tmp_path, writes):
    params = {}
    run_mod._make_tracker_sheet(params, lambda *_a: None, tmp_path, "522",
                                TUBES, _pallets(run_mod))
    assert writes == []
    assert params["run_outcome"]["status"] == run_mod.sdk.RUN_OUTCOME_WARNING


# Code review, 0.8.14: this WRITES a shared workbook, so a copy beside the
# real tracker must never be picked, and the backup just taken must survive.

def test_a_copy_beside_the_tracker_is_never_written(run_mod, tmp_path, writes,
                                                     monkeypatch):
    _tracker(tmp_path, "520", "521")
    folder = tmp_path / "2 - Planning"
    real = folder / "EB 922 Material Use Tracker.xlsx"
    (folder / "EB 922 Material Use Tracker - Copy.xlsx").write_bytes(
        real.read_bytes())
    seen = []
    monkeypatch.setattr(run_mod.ts, "backup",
                        lambda tracker, batch, log: seen.append(tracker) or tracker)
    run_mod._make_tracker_sheet({}, lambda *_a: None, tmp_path, "522", TUBES,
                                _pallets(run_mod))
    assert seen == [real]


def test_two_trackers_and_neither_usual_is_a_warning(run_mod, tmp_path, writes):
    _tracker(tmp_path, "521")
    folder = tmp_path / "2 - Planning"
    real = folder / "EB 922 Material Use Tracker.xlsx"
    real.rename(folder / "EB 922 Material Use Tracker-LAPTOP.xlsx")
    (folder / "EB 922 Material Use Tracker - Copy.xlsx").write_bytes(
        (folder / "EB 922 Material Use Tracker-LAPTOP.xlsx").read_bytes())
    params = {}
    run_mod._make_tracker_sheet(params, lambda *_a: None, tmp_path, "522",
                                TUBES, _pallets(run_mod))
    assert writes == []
    assert params["run_outcome"]["status"] == run_mod.sdk.RUN_OUTCOME_WARNING


def test_the_backup_just_taken_is_never_pruned(ts, tmp_path, monkeypatch):
    import os, time
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    folder = tmp_path / "TechDeck" / "backups" / "material use tracker"
    folder.mkdir(parents=True)
    then = time.time() - 3600
    for n in range(525, 525 + ts.BACKUPS_KEPT):     # ten later batches, older files
        p = folder / f"EB 922 Material Use Tracker - before batch {n} - x.xlsx"
        p.write_bytes(b"x")
        os.utime(p, (then + n, then + n))
    tracker = tmp_path / "EB 922 Material Use Tracker.xlsx"
    tracker.write_bytes(b"tracker")
    dest = ts.backup(tracker, "524", lambda *_a: None)
    left = sorted(p.name for p in folder.iterdir())
    assert dest.exists()
    assert len(left) == ts.BACKUPS_KEPT
    assert "EB 922 Material Use Tracker - before batch 525 - x.xlsx" not in left


def test_the_pallets_go_1_2_3_then_saw(run_mod):
    pallets = {
        "A": [{"pallet": "4", "idx": "", "order": 0, "text": "a", "saw": True}],
        "B": [{"pallet": "3", "idx": "", "order": 1, "text": "b", "saw": False}],
        "C": [{"pallet": "1", "idx": "", "order": 2, "text": "c", "saw": False}],
    }
    groups = run_mod._tracker_groups([], pallets, lambda *_a: None)
    assert [g for g, _m in groups] == ["1", "3", run_mod.SAW_PALLET]
