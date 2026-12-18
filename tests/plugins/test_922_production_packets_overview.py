"""922 Production Packets v1.20.0 - the Overview sheet at the front of the cutting list.

Carrie mocked it up on 2026-12-11: one row per sheet, Pallet Designator / Source
Material / Description / Total Length Needed / Problem?. Her mock-up was an
Excel table, which flagged the Problem? formulas as inconsistent, so ours is
plain cells - no table object - wearing the same style. Step 2 reads every
sheet of this workbook as a packet, so it must pass over the Overview.
"""
import importlib.util
import pathlib

import pytest

PLUGIN = (pathlib.Path(__file__).resolve().parents[2]
          / "plugins" / "922_production_packets" / "run.py")


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("pp_overview_test", PLUGIN)
    assert spec is not None and spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _entries(packet, pallet, serial, text, *lengths):
    return [{"part": f"P{packet}-{i}", "order": "BL416619", "serial": serial,
             "desc": text, "qty": 1, "length": n, "review": False,
             "packet": packet, "org_pallet": "1" if pallet == "SAW" else pallet,
             "pallet": pallet, "mat_text": text}
            for i, n in enumerate(lengths)]


MATERIALS = [
    ("218012959", _entries("SAW.1", "SAW", "218012959",
                           "HSS 6.0 X 6.0 X 0.50 NOM (SAW CUT)", 36.8)),
    ("218002867", _entries("1.1", "1", "218002867",
                           "HSS 3.5 X 3.5 X 0.25 NOM", 34.1, None)),
    ("218019941", _entries("1.10", "1", "218019941",
                           "HSS 2.0 X 2.0 X 0.188 NOM", 12.4)),
]


@pytest.fixture(scope="module")
def path(mod, tmp_path_factory):
    dest = tmp_path_factory.mktemp("pp") / "900 Tubes (TechDeck).xlsx"
    mod._write_workbook(dest, "900", MATERIALS, lambda *_a: None)
    return dest


@pytest.fixture(scope="module")
def book(path):
    import openpyxl
    return openpyxl.load_workbook(path)


def test_the_overview_is_the_first_sheet_and_the_one_it_opens_on(book):
    assert book.sheetnames == ["Overview", "SAW.1", "1.1", "1.10"]
    assert book.active.title == "Overview"


def test_the_headers_are_hers(book):
    ws = book["Overview"]
    assert [ws.cell(1, c).value for c in range(1, 6)] == [
        "Pallet Designator", "Source Material", "Description",
        "Total Length Needed", "Problem?"]


def test_one_row_per_sheet_in_tab_order(book):
    ws = book["Overview"]
    rows = [[ws.cell(r, c).value for c in range(1, 6)] for r in (2, 3, 4)]
    assert rows == [
        ["SAW.1", 218012959, "HSS 6.0 X 6.0 X 0.50 NOM (SAW CUT)",
         "='SAW.1'!E1", "='SAW.1'!F1"],
        [1.1, 218002867, "HSS 3.5 X 3.5 X 0.25 NOM",
         "='1.1'!E1", "='1.1'!F1"],
        [1.1, 218019941, "HSS 2.0 X 2.0 X 0.188 NOM",
         "='1.10'!E1", "='1.10'!F1"],
    ]
    assert ws.max_row == 4


def test_a_numbered_designator_reads_as_named(book):
    """A number, so Excel puts no green triangle on it - and it keeps the
    decimals the sheet was named with, so 1.10 does not show as 1.1."""
    ws = book["Overview"]
    assert ws["A3"].number_format == "0.0"
    assert ws["A4"].number_format == "0.00"
    assert ws["A2"].number_format == "General"


def test_the_cover_matches_each_sheets_own_header(book):
    ws = book["Overview"]
    for r in (2, 3, 4):
        sheet = book[ws.cell(r, 4).value.split("'")[1]]
        assert ws.cell(r, 2).value == sheet["A1"].value
        assert ws.cell(r, 3).value == sheet["A2"].value


def test_no_table_object_so_no_inconsistent_formula_flags(book):
    assert not book["Overview"].tables


def test_it_wears_her_table_style(mod, book):
    ws = book["Overview"]
    assert ws["A1"].font.b and ws["A1"].border.bottom.style == "medium"
    assert ws["A2"].fill.fgColor.rgb.endswith(mod.OVERVIEW_BAND)
    assert ws["A3"].fill.fill_type is None
    assert ws["E4"].border.bottom.style == "thin"
    assert ws.column_dimensions["C"].width == pytest.approx(37.43)


def test_it_prints_one_page_wide(book):
    ws = book["Overview"]
    assert ws.sheet_properties.pageSetUpPr.fitToPage
    assert ws.page_setup.fitToWidth == 1
    assert ws.page_setup.fitToHeight == 0


def test_designator_shapes(mod):
    assert mod._designator("2.5") == (2.5, "0.0")
    assert mod._designator("3.12") == (3.12, "0.00")
    assert mod._designator("SAW.4") == ("SAW.4", "General")
    assert mod._designator("1.1 (2)") == ("1.1 (2)", "General")


def test_a_longer_material_line_widens_the_description(mod, tmp_path):
    import openpyxl
    text = "HSS 10.0 X 10.0 X 0.625 NOM (SAW CUT) EXTRA"     # 43 characters
    dest = tmp_path / "900 Tubes (TechDeck).xlsx"
    mod._write_workbook(dest, "900", [("218012959", _entries(
        "SAW.1", "SAW", "218012959", text, 1.0))], lambda *_a: None)
    ws = openpyxl.load_workbook(dest)["Overview"]
    assert ws.column_dimensions["C"].width == pytest.approx(len(text) + 2.5)


def test_a_sheet_name_with_an_apostrophe_is_quoted(mod, tmp_path):
    import openpyxl
    dest = tmp_path / "900 Tubes (TechDeck).xlsx"
    mod._write_workbook(dest, "900", [("218012959", _entries(
        "O'B.1", "SAW", "218012959", "HSS 6.0 X 6.0 X 0.50 NOM", 1.0))],
        lambda *_a: None)
    ws = openpyxl.load_workbook(dest)["Overview"]
    assert ws["D2"].value == "='O''B.1'!E1"


def test_step_two_does_not_read_the_overview_as_a_packet(mod, path):
    packets = mod.rs.read_cutting_list(path, lambda *_a: None)
    assert sorted(packets) == ["1.1", "1.10", "SAW.1"]
    assert packets["SAW.1"]["serial"] == "218012959"
