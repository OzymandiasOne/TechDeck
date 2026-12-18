"""No app may read (or write) whichever sheet somebody left open.

`wb.active` is the sheet the last person was looking at when they saved. 911
Batch Repeater read the Master Parts List through it, so clicking another sheet
and saving stopped the app with a false "no header row"; 911 PO PDF Extractor
APPENDED to it, so rows landed on a notes sheet without a word (2026-12-15).
Every app goes through `sdk.sheet_by_headers` now. Here each workbook is saved
with the WRONG sheet open. The code-level gate is E19 (check_ship_readiness).
"""

from __future__ import annotations

import datetime
import importlib.util
import sys
from pathlib import Path

import openpyxl
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from techdeck.core import plugin_sdk as sdk  # noqa: E402


def _plugin(pid):
    spec = importlib.util.spec_from_file_location(
        f"open_sheet_{pid}", ROOT / "plugins" / pid / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _book(path, title, rows, junk_first=False):
    """A workbook holding `rows` on sheet `title`, saved with the junk sheet
    'Notes' open."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    for row in rows:
        ws.append(row)
    notes = wb.create_sheet("Notes", 0 if junk_first else None)
    notes.append(["call EB about the nests"])
    wb.active = wb.worksheets.index(notes)
    wb.save(path)
    assert openpyxl.load_workbook(path).active.title == "Notes"
    return path


def _quiet(*_):
    pass


MPL = [["DYPN", "BATCH", "NEST", "STATUS", "SOURCE FOLDER", "FILES"],
       ["H7652061-H12-4A", "V092", "504100", "SHIPPED", "V092\\504100\\X", ""]]


@pytest.mark.parametrize("title", ["MASTER PARTS", "Master Parts ", "renamed"])
@pytest.mark.parametrize("junk_first", [False, True])
def test_batch_repeater_finds_the_parts_list(tmp_path, title, junk_first):
    p = _book(tmp_path / "mpl.xlsx", title, MPL, junk_first)
    index = _plugin("911_batch_repeater")._load_mpl_index(p, _quiet)
    assert index["H7652061-H12-4A"][0]["nest"] == "504100"


def test_batch_repeater_still_stops_on_a_broken_list(tmp_path):
    p = _book(tmp_path / "mpl.xlsx", "Sheet1", [["something", "else"]])
    with pytest.raises(sdk.UserFacingError, match="DYPN / SOURCE FOLDER"):
        _plugin("911_batch_repeater")._load_mpl_index(p, _quiet)


def _column_a(path):
    wb = openpyxl.load_workbook(path)
    return {n: [r[0] for r in wb[n].iter_rows(values_only=True)]
            for n in wb.sheetnames}


def test_po_pdf_extractor_appends_to_its_own_sheet(tmp_path):
    mod = _plugin("911_po_pdf_extractor")
    p = tmp_path / "po.xlsx"
    mod.write_to_excel(p, [{"PO NO": "4500-A"}], _quiet)
    wb = openpyxl.load_workbook(p)
    wb.create_sheet("Notes").append(["mine"])
    wb.active = 1
    wb.save(p)
    mod.write_to_excel(p, [{"PO NO": "4500-B"}], _quiet)
    assert _column_a(p) == {"PO Data": ["PO NO", "4500-A", "4500-B"],
                            "Notes": ["mine"]}


def test_po_pdf_extractor_leaves_a_strangers_workbook_alone(tmp_path):
    p = tmp_path / "po.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "Notes"
    wb.active.append(["mine"])
    wb.save(p)
    _plugin("911_po_pdf_extractor").write_to_excel(
        p, [{"PO NO": "4500-A"}], _quiet)
    assert _column_a(p) == {"Notes": ["mine"], "PO Data": ["PO NO", "4500-A"]}


BATCH_LIST = [["V092 BATCH LIST"], [],
              ["Work Order", "DYPN", "Material", "DYPN QTY", "Nest Pkg Nbr",
               "SCOPE OF WORK"],
              ["FK409785", "H7652061-12", "PLATE", 2, "504100", "CUT"]]


def test_911_setup_reads_a_renamed_batch_sheet(tmp_path):
    p = _book(tmp_path / "V092 BATCH LIST.xlsx", "BATCH (2)", BATCH_LIST)
    mod = _plugin("911_setup")
    assert mod._get_unique_nests_from_batch_list(p) == ["504100"]
    assert mod._get_batch_rows_for_nest(p, "504100")[0][:2] == (
        "FK409785", "H7652061-12")


def test_911_setup_says_so_when_there_is_no_batch_sheet(tmp_path):
    p = _book(tmp_path / "V092 BATCH LIST.xlsx", "Sheet1", [["nothing"]])
    with pytest.raises(sdk.UserFacingError, match="no 'BATCH' sheet"):
        _plugin("911_setup")._get_unique_nests_from_batch_list(p)


PO = [["ORDER", "PPN", "DYPN", "SOURCE MATERIAL", "NOTES"],
      ["BK566923", "PPN1", "R7423162-H25-2", "218012959", "BEND"]]


def test_922_setup_reads_a_renamed_po_sheet(tmp_path):
    p = _book(tmp_path / "qf.xlsx", "PO H522", PO)
    assert _plugin("922_setup")._read_po_order_ppns(p, _quiet) == [
        ("BK566923", "PPN1")]


def test_922_setup_still_stops_without_a_po_sheet(tmp_path):
    p = _book(tmp_path / "qf.xlsx", "Sheet1", [["nothing"]])
    with pytest.raises(sdk.UserFacingError, match="ORDER / PPN"):
        _plugin("922_setup")._read_po_order_ppns(p, _quiet)


def test_shared_qf_qu_09_reader(tmp_path):
    p = _book(tmp_path / "qf.xlsx", "PO H522", PO)
    assert sdk.read_qf_qu_09(p)[0] == {"BK566923": {"218012959"}}
    empty = _book(tmp_path / "none.xlsx", "Sheet1", [["nothing"]])
    assert sdk.read_qf_qu_09(empty) == ({}, {})


def test_batch_auditor_counts_bends_on_the_po_sheet(tmp_path):
    mod = _plugin("batch_auditor")
    assert mod._count_bend_notes(_book(tmp_path / "a.xlsx", "PO H522", PO)) == 1
    assert mod._count_bend_notes(
        _book(tmp_path / "b.xlsx", "Sheet1", [["nothing"]])) == 0


def test_gemba_log_reads_and_writes_its_own_sheet(tmp_path):
    mod = _plugin("qa_gemba_analyzer")
    old = ["V092", datetime.datetime(2026, 12, 1), "H1-2", "PLATE", "N", "NO",
           "CUT - SHORT", ""]
    p = _book(tmp_path / "log.xlsx", "renamed log", [mod.HEADERS, old])
    mod.append_record(p, {
        "batch": "V093", "date": datetime.datetime(2026, 12, 2), "item": "H3-4",
        "material": "PLATE", "recut": "N", "missing": "NO",
        "mode": "CUT - LONG", "comments": ""}, _quiet)
    assert [r["item"] for r in mod.load_records(p, _quiet)] == ["H1-2", "H3-4"]
    assert _column_a(p)["Notes"] == ["call EB about the nests"]
