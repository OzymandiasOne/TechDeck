"""911 Plate Times: cut times from nest packages alone, no batch list."""

import importlib.util
import os
import threading
from pathlib import Path

import fitz
import pytest

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"


def _load(pid):
    spec = importlib.util.spec_from_file_location(f"t_{pid}", PLUGINS / pid / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def award():
    return _load("911_sspo_award_review")


@pytest.fixture
def mod(award, monkeypatch):
    m = _load("911_plate_times")
    monkeypatch.setattr(m.sdk, "load_sibling", lambda *a, **k: award)
    monkeypatch.setattr(award, "add_real_pivots", lambda *a, **k: False)
    return m


def _package(path, *nests):
    """A PDF laid out like a real package: nests = (nest, thickness, parts)."""
    doc = fitz.open()

    def page(lines):
        p = doc.new_page(width=612, height=1200)
        for i, line in enumerate(lines):
            p.insert_text((30, 30 + 14 * i), str(line))

    for nest, thickness, parts in nests:
        page(["Package Number", f"N{nest}S", "Source Code", "218120697",
              "Orders", "Pieces", "Thickness", "Length", "Width",
              len(parts), sum(q for _p, q, _w in parts), thickness, "64.00",
              "45.00"])
        lines = [nest, f"SUMMARY OF NEST N{nest}S", "REF", "PART NUMBER", "QTY",
                 "WORK ORDER", "SK"]
        for i, (part, qty, wo) in enumerate(parts, start=1):
            lines += [i, part, qty, wo]
        page(lines)
        page([parts[0][2], "PART SKETCH", "MATL: HY80"])
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()
    return path


A = ("5HABBX", "1.250", [("H4111601-44", 1, "X8347772"), ("H4111601-42", 2, "X8347817")])
B = ("5HABCS", "0.750", [("R4531111-48", 4, "BN330122")])


def _run(mod, monkeypatch, root):
    """(console text, the workbook the run wrote)."""
    monkeypatch.setattr(mod.sdk, "request_directory", lambda *a, **k: str(root))
    said = []
    mod.run({"log": said.append}, lambda p: None, threading.Event())
    out, = root.glob("911 PLATE TIMES - *.xlsx")
    return "\n".join(said), mod.sdk.load_workbook_resilient(out, data_only=True)


def _rows(ws):
    head, *body = ws.iter_rows(values_only=True)
    return [dict(zip(head, r)) for r in body if r[1] and r[9]]


def test_a_row_per_part_with_award_reviews_own_time(mod, award, monkeypatch, tmp_path):
    root = tmp_path / "488982"
    _package(root / "5HABBX" / "N5HABBXS_NestPackage.pdf", A)
    _package(root / "5HABCS" / "N5HABCSS_NestPackage.pdf", B)
    said, wb = _run(mod, monkeypatch, root)
    rows = _rows(wb["Plates"])
    assert [(r["Order"], r["Nest Pkg Nbr"], r["DYPN"], r["PPN Quantity"],
             r["Work Order"], r["Thickness (in)"]) for r in rows] == [
        ("488982", "5HABBX", "H4111601-44", 1, "X8347772", 1.25),
        ("488982", "5HABBX", "H4111601-42", 2, "X8347817", 1.25),
        ("488982", "5HABCS", "R4531111-48", 4, "BN330122", 0.75)]
    assert [r["Est Cut Hours"] for r in rows] == [
        award.plate_time_cells(t, q)[0]["Est Cut Hours"]
        for t, q in ((1.25, 1), (1.25, 2), (0.75, 4))]
    assert "2 nests, 7 pieces" in said


def test_planning_gets_the_columns_where_they_always_are(mod, monkeypatch, tmp_path):
    """Their pivots go by position: Order is A and SCOPE OF WORK is AF, with or
    without a batch list to fill the columns in between."""
    root = tmp_path / "job"
    _package(root / "N5HABBXS_NestPackage.pdf", A)
    _said, wb = _run(mod, monkeypatch, root)
    ws = wb["Plates"]
    assert (ws["A1"].value, ws["J1"].value, ws["AF1"].value, ws["AG1"].value) == (
        "Order", "Nest Pkg Nbr", "SCOPE OF WORK", "Division")
    assert ws["AF2"].value is None
    assert "Analysis" not in wb.sheetnames, "it reports on drawings nobody read"


def test_a_nest_saved_twice_is_counted_once(mod, monkeypatch, tmp_path):
    root = tmp_path / "job"
    _package(root / "5HABBX" / "N5HABBXS_NestPackage.pdf", A)
    _package(root / "5HABBX" / "N5HABBXS_NestPackage Move Ticket Omit.pdf", A)
    said, wb = _run(mod, monkeypatch, root)
    rows = _rows(wb["Plates"])
    assert len(rows) == 2 and not any(r["Flags"] for r in rows)
    assert "2 copies, counted once" in said


def test_when_copies_disagree_the_newest_wins_and_says_so(mod, monkeypatch, tmp_path):
    root = tmp_path / "job"
    rev = _package(root / "N5HABBXS_NestPackage Rev 1.pdf",
                   ("5HABBX", "1.250", [("H4111601-44", 9, "X8347772")]))
    old = _package(root / "N5HABBXS_NestPackage.pdf", A)
    os.utime(old, (1_000_000_000, 1_000_000_000))
    assert rev.stat().st_mtime > old.stat().st_mtime
    _said, wb = _run(mod, monkeypatch, root)
    row, = _rows(wb["Plates"])
    assert row["PPN Quantity"] == 9 and "disagree" in row["Flags"]


def test_two_packages_stuck_together_are_both_read(mod, monkeypatch, tmp_path):
    root = tmp_path / "job"
    _package(root / "COMBINED NESTS.pdf", A, B)
    _said, wb = _run(mod, monkeypatch, root)
    assert {r["Nest Pkg Nbr"] for r in _rows(wb["Plates"])} == {"5HABBX", "5HABCS"}


def test_obsolete_and_archived_packages_are_left_out(mod, monkeypatch, tmp_path):
    root = tmp_path / "job"
    _package(root / "N5HABBXS_NestPackage.pdf", A)
    _package(root / "N5HABCSS_NestPackage_OBSOLETE.pdf", B)
    _package(root / "archive" / "N5HABCSS_NestPackage.pdf", B)
    said, wb = _run(mod, monkeypatch, root)
    assert {r["Nest Pkg Nbr"] for r in _rows(wb["Plates"])} == {"5HABBX"}
    assert said.count("Skipped (obsolete or archived)") == 2


def test_packages_with_names_that_say_nothing_are_still_found(mod, monkeypatch, tmp_path):
    """Another customer's file names. Part drawings are only opened when
    nothing that looks like a package by name is one."""
    root = tmp_path / "job"
    _package(root / "customer paperwork (final).pdf", A)
    _said, wb = _run(mod, monkeypatch, root)
    assert len(_rows(wb["Plates"])) == 2


def test_a_folder_with_no_packages_says_so(mod, monkeypatch, tmp_path):
    with pytest.raises(mod.sdk.UserFacingError, match="no nest packages"):
        _run(mod, monkeypatch, tmp_path)


@pytest.mark.parametrize("where, job", [
    ("5HABBX/p.pdf", "Jobs"),
    ("488982/5HABBX/p.pdf", "488982"),
    ("02 - Complete Packages/PO 482947/N5HABBXS/Production Pkg/p.pdf", "PO 482947"),
    ("V111/NEST PACKAGES/p.pdf", "V111"),
    ("p.pdf", "Jobs"),
])
def test_the_order_column_names_the_job_folder(mod, where, job):
    root = Path("C:/x/Jobs")
    assert mod.job_name(root / where, root, "5HABBX") == job
