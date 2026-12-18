"""902 Estimator: the parts that decide money, tested without Excel.

  - the cut price is Chris's weight-tier formula, to the cent (the bench on the
    old batches checks the same math against his cached totals)
  - the donut rule is the Notes-tab rule, all four parts (Chris, 2026-12-18)
  - a part's shape comes from EB's RAW file: layer 111 is the part, layer 215
    stray lines are ignored, an open outline is flagged, never guessed
  - EB's list lands in the right template columns (Rev D and Rev E), or the run
    stops - a shifted paste would price every line wrong
  - text that Excel would turn into a number keeps its apostrophe, because the
    material VLOOKUP keys on text vs number
"""

import datetime as dt
import importlib.util
import math
import os
import time
from pathlib import Path

import openpyxl
import pytest

from techdeck.core import plugin_sdk as sdk

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def est():
    spec = importlib.util.spec_from_file_location(
        "est902_run", ROOT / "plugins" / "902_estimator" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def rules(est):
    return est.PriceRules(
        tiers=[(14.0, 89.0), (20.0, 94.0), (500.0, 102.0), (0.0, 0.0)],
        materials={est._xl_key(218001123): (0.25, 0.2836, "HSS"),
                   est._xl_key("EB218001123"): (0.25, 0.2836, "HSS"),
                   est._xl_key("EB3/8"): (0.375, 0.2836, "HSS")})


# ── price math ───────────────────────────────────────────────────────────────

def test_weight_tiers_match_the_sheet_formula(est, rules):
    # IF(W<=14,89, IF(W<=20,94, IF(W<=500,102, IF(W<=blank, ., FALSE))))
    assert rules.tier_price(0) == 89
    assert rules.tier_price(14) == 89
    assert rules.tier_price(14.0001) == 94
    assert rules.tier_price(20) == 94
    assert rules.tier_price(500) == 102
    assert rules.tier_price(500.01) is None       # FALSE = $0 in the sheet
    assert rules.top_lb == 500


def test_a_real_5002_line_prices_like_the_workbook(est, rules):
    # 1/4" HSS, EB lists 1 sq ft, qty 1: 10.21 lb -> $89 (workbook: 89).
    assert est.piece_weight(rules, "EB218001123", 1, 1) == pytest.approx(10.2096)
    assert est.cut_price(rules, "EB218001123", 1, 1) == 89
    # 2 sq ft over 2 pieces is the same weight each.
    assert est.cut_price(rules, "EB218001123", 2, 2) == 178
    # 2 sq ft for ONE piece is 20.4 lb -> the $102 band.
    assert est.cut_price(rules, "EB218001123", 2, 1) == 102


def test_three_eighths_adder_and_donuts(est, rules):
    # 1/2 sq ft of 3/8" is 7.66 lb -> $89, +$13; 1 sq ft is 15.3 lb -> $94 +$13.
    assert est.cut_price(rules, "EB3/8", 0.5, 1) == 89 + 13
    assert est.cut_price(rules, "EB3/8", 1, 1) == 94 + 13
    # 8 pieces, 6 of them donuts: 2 x 89 + 6 x 22.
    assert est.cut_price(rules, 218001123, 1, 8, donut_qty=6) == 2 * 89 + 6 * 22


def test_vlookup_number_never_matches_text(est, rules):
    assert rules.material(218001123) is not None
    assert rules.material("218001123") is None    # text, like an EB text cell
    assert rules.material("eb218001123") is not None   # text is case-blind
    assert est.cut_price(rules, "NOPE", 1, 1) is None
    assert est.cut_price(rules, 218001123, 1, 0) is None   # #DIV/0! in the sheet


def test_line_total_adds_the_hand_typed_work(est, rules):
    base = est.cut_price(rules, 218001123, 1, 2)
    got = est.line_total(rules, 218001123, 1, 2, ops="LASER/PUNCH * PRESS-BRAKE",
                         bends=3, removal=1, additional=40)
    assert got == base + 25 * 3 * 2 + 25 * 1 * 2 + 35 * 2 + 40
    assert est.line_total(rules, 218001123, 1, 2, ops="WATER-JET") == base


# ── donuts ───────────────────────────────────────────────────────────────────

def _shape(est, **kw):
    base = dict(status="ok", width=6.0, height=6.0, round=True, holes=1)
    base.update(kw)
    return est.Shape(**base)


def test_the_donut_rule_needs_all_four(est):
    assert est.donut_check(_shape(est), 6) == (True, "")
    assert est.donut_check(_shape(est, holes=0), 12)[0]
    assert not est.donut_check(_shape(est, width=6.01, height=6.01), 6)[0]
    assert not est.donut_check(_shape(est, holes=2), 6)[0]
    assert not est.donut_check(_shape(est), 5)[0]
    assert not est.donut_check(_shape(est, round=False), 6)[0]
    assert not est.donut_check(_shape(est, status="open"), 6)[0]
    assert not est.donut_check(None, 6)[0]
    assert "qty 5" in est.donut_check(_shape(est), 5)[1]


# ── raw part files ───────────────────────────────────────────────────────────

def _dxf(*entities):
    out = "  0\nSECTION\n  2\nHEADER\n  9\n$INSUNITS\n 70\n1\n  0\nENDSEC\n"
    out += "  0\nSECTION\n  2\nENTITIES\n" + "".join(entities) + "  0\nENDSEC\n  0\nEOF\n"
    return out


def _circle(x, y, r, layer="111"):
    return f"  0\nCIRCLE\n  8\n{layer}\n 10\n{x}\n 20\n{y}\n 30\n0.0\n 40\n{r}\n"


def _line(x1, y1, x2, y2, layer="111"):
    return (f"  0\nLINE\n  8\n{layer}\n 10\n{x1}\n 20\n{y1}\n 30\n0.0\n"
            f" 11\n{x2}\n 21\n{y2}\n 31\n0.0\n")


def _square(s, layer="111"):
    return (_line(0, 0, s, 0, layer) + _line(s, 0, s, s, layer)
            + _line(s, s, 0, s, layer) + _line(0, s, 0, 0, layer))


def _put(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="latin-1")
    return p


def test_a_ring_measures_round_with_one_hole(est, tmp_path):
    p = _put(tmp_path, "R1-1.dxf", _dxf(_circle(0, 0, 3), _circle(0, 0, 1)))
    s = est.measure_part(p)
    assert s.status == "ok" and s.round and s.holes == 1
    assert s.size == pytest.approx(6.0)
    assert s.net_sqin == pytest.approx(math.pi * (9 - 1), rel=1e-6)
    assert est.donut_check(s, 6)[0]


def test_layer_215_stray_lines_are_ignored(est, tmp_path):
    p = _put(tmp_path, "R1-2.dxf", _dxf(_circle(0, 0, 3), _circle(0, 0, 1),
                                        _line(10, 10, 20, 10, layer="215")))
    s = est.measure_part(p)
    assert s.status == "ok" and s.loose == 0 and s.extra == 0


def test_a_square_with_two_holes(est, tmp_path):
    p = _put(tmp_path, "R1-3.dxf", _dxf(_square(4), _circle(1, 2, 0.25),
                                        _circle(3, 2, 0.25)))
    s = est.measure_part(p)
    assert s.status == "ok" and not s.round and s.holes == 2
    assert s.width == pytest.approx(4) and s.height == pytest.approx(4)
    assert s.net_sqin == pytest.approx(16 - 2 * math.pi * 0.0625, rel=1e-6)


def test_open_and_empty_files_are_flagged_not_guessed(est, tmp_path):
    open_ = _put(tmp_path, "R1-4.dxf", _dxf(_line(0, 0, 4, 0), _line(4, 0, 4, 4)))
    assert est.measure_part(open_).status == "open"
    text = "  0\nTEXT\n  8\n111\n 10\n0\n 20\n0\n 40\n1\n  1\nNOTE\n"
    empty = _put(tmp_path, "R1-5.dxf", _dxf(text))
    assert est.measure_part(empty).status == "empty"
    assert est.measure_part(tmp_path / "missing.dxf").status == "unreadable"


def test_only_eb_iges_files_folders_are_read(est, tmp_path):
    (tmp_path / "IGES FILES-complete").mkdir()
    (tmp_path / "4081 - IGES CONVERT").mkdir()
    (tmp_path / "4081 - DXF").mkdir()
    _put(tmp_path / "IGES FILES-complete", "R5-1_A_FLAT-PATTERN#1.dxf", _dxf(_square(1)))
    _put(tmp_path / "4081 - IGES CONVERT", "R5-2.dxf", _dxf(_square(1)))
    _put(tmp_path / "4081 - DXF", "2 - R5-3.DXF", _dxf(_square(1)))
    files, folders = est.index_part_files(tmp_path)
    assert [f.name for f in folders] == ["IGES FILES-complete"]
    assert list(files) == ["R5-1"]


# ── EB list -> template paste ────────────────────────────────────────────────

EB_HEADERS = ["Order", "DYPN", "Assembly", "Routing Code", "PPN Quantity", "Material",
              "DYPN QTY", "Material amount (SF) TOTAL", "UM", "Nuclear",
              "Hull Integrity Y/N", "Levl1", "Sub Safe Y/N", "Fly by Wire Y/N",
              "DSS-SOC Y/N", "NOFORN Y/N", "PLNR CODE", "STATUS",
              "WORK ORDER DUE DATE", "GEOMETRY"]


def _eb_row(order, dypn, qty=1, sf=1, mat="EB218001123"):
    return [order, dypn, dypn, "NSMMAG1", 1, mat, qty, sf, "SF", "A", "N", "N",
            "NS", "N", "N", "N", "HK", "CUT", dt.datetime(2026, 11, 2), f"{dypn}.IGS"]


def _eb_book(tmp_path, rows, name="B5002 902 OFFLOAD TO ASA EB218001123.xlsx"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BATCH"
    ws.append(["ELECTRIC BOAT"])
    ws.append([])
    ws.append(EB_HEADERS)
    for r in rows:
        ws.append(r)
    ws.append([None, "NAME OF VENDOR REPRESENTATIVE"])
    wb.create_sheet("SCRAP")
    p = tmp_path / name
    wb.save(p)
    return p


def test_eb_list_reads_lines_and_skips_footers(est, tmp_path):
    p = _eb_book(tmp_path, [_eb_row("BJB45330", "R5371404-82"),
                            _eb_row("BMB390815", "R4533617-305", qty=2, sf=2)])
    assert est.find_eb_list(tmp_path) == p
    eb = est.read_eb_list(p, print, est._prep()._PART_RE)
    assert eb.batch == "5002"
    assert len(eb.rows) == 2 and len(eb.headers) == 20
    assert eb.col(est.E_SF_PREFIX) == 7


def _template(tmp_path, rev="E", rows=5, filled=False, name=None):
    """A stand-in for Chris's blank workbook: PO-, PRICING, active table."""
    wb = openpyxl.Workbook()
    po = wb.active
    po.title = "PO-"
    eb_slots = ["ORDER#", "DYPN", None, None] + ([None] if rev == "E" else []) + [
        "SOURCE MATERIAL", "QTY \nORDERED", "TOTAL SF \nPER DYPN"] + [None] * 11 + ["GEOMETRY"]
    tail = ["SORT", "ASA OPERATIONS", "ALERTS", "EB OPERATIONS", "# FORMED",
            "NO OF BENDS &\nBEVELS", "TOTAL BENDS & BEVELS", "*A   MATERIAL REMOVAL",
            "*A   TOTAL MATERIAL REMOVAL", "*CAD MODIFICATION REQUIRED",
            "ADDITIONAL OPERATIONS", "DONUTS", "DONUTS CALC",
            "PRICE (Cutting, deburring, etching)", "PRICE (*Forming)",
            "TOTAL PRICE                 ", "OPERATION", "ALERTS", "NOTES"]
    header = ["HULL"] + eb_slots + tail
    po.append(["ELECTRIC BOAT CORPORATION"])
    po.append(header)
    total_col = header.index("TOTAL PRICE                 ") + 1
    for r in range(3, 3 + rows):
        po.cell(r, 1, f"=LEFT(B{r},2)")
        po.cell(r, total_col, f"=+AF{r}+AI{r}+AJ{r}")
    if filled:
        po.cell(3, 3, "R1-1")
    pr = wb.create_sheet("PRICING")
    pr["P3"], pr["R3"], pr["T3"], pr["V3"] = "base", "scale a", "scale b", "scale c"
    pr["P4"], pr["Q4"], pr["R4"], pr["S4"], pr["T4"], pr["U4"] = 0, 14, 14, 20, 20, 500
    pr["P5"], pr["R5"], pr["T5"] = 89, 94, 102
    for k in range(rows):
        pr.cell(10 + k, 8, f"=VLOOKUP('PO-'!G{3 + k},'active table'!$A$3:$E$100,2,FALSE)")
        pr.cell(10 + k, 34, f"=+('PO-'!H{3 + k}-'PO-'!AH{3 + k})*Y{10 + k}")
    pr["A20"] = "INSPECTION: footer note"
    at = wb.create_sheet("active table")
    at.append(["SOURCE MATERIAL", "THICKNESS"])
    at.append([])
    at.append(["EB218001123", 0.25, "HSS STEEL", 0.2836, "HSS"])
    at.append([218114006, 0.25, "VIRGIN PLASTIC ", 0.286, None])
    p = tmp_path / (name or f"902 QTDR ASA PRICING_REV-{rev} - CP.xlsm")
    wb.save(p)
    return p


def test_template_layout_and_rules_are_read_by_name(est, tmp_path):
    tpl = est.read_template(_template(tmp_path, rev="E", rows=5), print)
    assert tpl.capacity == 5 and tpl.header_row == 2
    assert tpl.paste_width == 20 and tpl.revision == "E"
    assert tpl.rules.tier_price(10) == 89 and tpl.rules.tier_price(600) is None
    assert tpl.rules.material("eb218001123")[0] == 0.25
    assert tpl.rules.material(218114006)[1] == 0.286
    assert tpl.pricing_last_row == 14 and 34 in tpl.pricing_formula_cols
    for name in est.SUBTOTAL_HEADERS:
        assert name in tpl.cols


def test_a_filled_workbook_is_refused_as_template(est, tmp_path):
    with pytest.raises(sdk.UserFacingError):
        est.read_template(_template(tmp_path, filled=True), print)


def test_paste_plan_rev_e_and_rev_d(est, tmp_path):
    eb = est.read_eb_list(_eb_book(tmp_path, [_eb_row("BJB1", "R1-1")]), print,
                          est._prep()._PART_RE)
    tpl_e = est.read_template(_template(tmp_path, rev="E"), print)
    assert est.paste_plan(tpl_e, eb) == list(range(20))
    tpl_d = est.read_template(_template(tmp_path, rev="D"), print)
    plan = est.paste_plan(tpl_d, eb)
    assert len(plan) == 19 and eb.headers.index("PPN QUANTITY") not in plan


def test_a_shifted_paste_stops_the_run(est, tmp_path):
    eb = est.read_eb_list(_eb_book(tmp_path, [_eb_row("BJB1", "R1-1")]), print,
                          est._prep()._PART_RE)
    eb.headers[5], eb.headers[6] = eb.headers[6], eb.headers[5]   # Material <-> QTY
    tpl = est.read_template(_template(tmp_path, rev="E"), print)
    with pytest.raises(sdk.UserFacingError):
        est.paste_plan(tpl, eb)


def test_lines_are_grouped_by_hull_in_eb_order(est, tmp_path):
    rows = [_eb_row("BKB1", "R1-1"), _eb_row("BJB2", "R1-2"), _eb_row("X2B3", "R1-3"),
            _eb_row("BJB4", "R1-4")]
    eb = est.read_eb_list(_eb_book(tmp_path, rows), print, est._prep()._PART_RE)
    assert [ln.dypn for ln in est.build_lines(eb)] == ["R1-2", "R1-4", "R1-1", "R1-3"]


def test_part_files_attach_by_geometry_dypn_and_letter(est, tmp_path):
    rows = [_eb_row("BJB1", "R1-1"), _eb_row("BJB2", "R1-145M"), _eb_row("BJB3", "R1-9")]
    eb = est.read_eb_list(_eb_book(tmp_path, rows), print, est._prep()._PART_RE)
    lines = est.build_lines(eb)
    lines[0].geometry = "R1-1_A.IGS"
    files = {"R1-1": [Path("R1-1_A.dxf")], "R1-145": [Path("R1-145.dxf")]}
    est.attach_files(lines, files)
    assert lines[0].part_file.name == "R1-1_A.dxf"
    assert lines[1].part_file.name == "R1-145.dxf"     # list says -145M
    assert lines[2].part_file is None


def test_assess_flags_what_a_person_must_check(est, rules, tmp_path):
    ring = _put(tmp_path, "R1-1.dxf", _dxf(_circle(0, 0, 2), _circle(0, 0, 0.5)))
    rows = [_eb_row("BJB1", "R1-1", qty=6), _eb_row("BJB2", "R1-2"),
            _eb_row("BJB3", "R1-3", mat="UNKNOWN"),
            _eb_row("BJB4", "R1-4", sf=400, qty=1)]
    eb = est.read_eb_list(_eb_book(tmp_path, rows), print, est._prep()._PART_RE)
    lines = est.build_lines(eb)
    est.attach_files(lines, {"R1-1": [ring]})
    est.assess(lines, rules)
    ring_line, no_file, bad_mat, heavy = lines
    assert ring_line.donut and ring_line.cut == 6 * 22 and not ring_line.flags
    assert "no raw part file" in no_file.flags[0]
    assert any("not in the price table" in f for f in bad_mat.flags)
    assert bad_mat.cut is None
    assert any("top weight band" in f for f in heavy.flags)


# ── writing to Excel ─────────────────────────────────────────────────────────

def test_text_excel_would_convert_keeps_its_apostrophe(est):
    assert est._xl("218114006") == "'218114006"
    assert est._xl("3-5") == "'3-5"
    assert est._xl("TRUE") == "'TRUE"
    assert est._xl("BJB45330") == "BJB45330"
    assert est._xl(218114006) == 218114006
    assert est._xl(dt.datetime(2026, 11, 2)) == 46328.0     # Excel's serial
    assert est._xl(None) is None


def test_free_name_never_overwrites(est, tmp_path):
    (tmp_path / "5002 - 902 ESTIMATE.xlsm").write_text("x")
    assert est.free_name(tmp_path, "5002 - 902 ESTIMATE.xlsm").name == \
        "5002 - 902 ESTIMATE (2).xlsm"


def test_template_auto_pick_highest_rev_and_skips_archive(est, tmp_path, monkeypatch):
    base = tmp_path / "CP CURRENT REV"
    (base / "ARCHIVE").mkdir(parents=True)
    (base / "MAY 2025 - Latest Version").mkdir()
    d = base / "MAY 2025 - Latest Version" / "- 902 QTDR ASA PRICING_REV-D - CP.xlsm"
    e = base / "- 902 QTDR ASA PRICING_REV-E - CP.xlsm"
    z = base / "ARCHIVE" / "- 902 QTDR ASA PRICING_REV-F - OLD.xlsm"
    for p in (d, e, z):
        p.write_text("x")
    old = time.time() - 3600
    os.utime(e, (old, old))                  # older file, higher revision
    monkeypatch.setattr(est.sdk, "resolve_under_pilot_program", lambda *a: base)
    assert est.find_template("", print) == e


# ── EB's sq ft vs the part as drawn ──────────────────────────────────────────

def test_eb_sq_ft_that_cannot_be_right_is_flagged(est):
    part = est.Shape(status="ok", width=16.1, height=8.6)       # 0.96 sq ft box
    assert est.sf_check(part, 1, 1) == ""                       # box rounded up
    assert est.sf_check(part, 4, 2) == ""                       # 2 each: allowed
    assert "874" in est.sf_check(part, 874, 2)                  # batch 4033: sq in?
    big = est.Shape(status="ok", width=20.0, height=12.0)        # 1.67 sq ft box
    assert est.sf_check(big, 1, 1) == ""      # listed LOW: EB's own measure, silent
    assert est.sf_check(big, 2, 1) == ""
    assert est.sf_check(est.Shape(status="open"), 874, 1) == ""  # unmeasured: silent
    assert est.sf_check(part, None, 1) == ""


def test_a_wrong_sq_ft_is_flagged_only_when_it_moves_the_price(est, rules, tmp_path):
    plate = _put(tmp_path, "R1-1.dxf", _dxf(_square(12)))           # exactly 1 sq ft
    rows = [_eb_row("BJB1", "R1-1", sf=15), _eb_row("BJB2", "R1-1", sf=1.5)]
    eb = est.read_eb_list(_eb_book(tmp_path, rows), print, est._prep()._PART_RE)
    lines = est.build_lines(eb)
    est.attach_files(lines, {"R1-1": [plate]})
    est.assess(lines, rules)
    wrong, harmless = lines
    # 15 sq ft = 153 lb -> $102; the real 1 sq ft -> $89: flagged, with the money.
    assert any("EB lists 15 sq ft" in f and "$89, not $102" in f for f in wrong.flags)
    # 1.5 sq ft is over the 1 sq ft box but inside 2x, and $89 either way: silent.
    assert not harmless.flags


def test_a_wrong_sq_ft_is_flagged_even_with_no_price(est, rules, tmp_path):
    # Batch 4108: 1,126 sq ft listed for a 3.9 sq ft part, in a material the
    # template's table did not know - no price to compare, still flagged.
    plate = _put(tmp_path, "R1-1.dxf", _dxf(_square(12)))
    eb = est.read_eb_list(_eb_book(tmp_path, [_eb_row("BJB1", "R1-1", sf=1126,
                                                      mat="NEWMAT")]),
                          print, est._prep()._PART_RE)
    lines = est.build_lines(eb)
    est.attach_files(lines, {"R1-1": [plate]})
    est.assess(lines, rules)
    assert any("EB lists 1126 sq ft" in f for f in lines[0].flags)
    assert any("not in the price table" in f for f in lines[0].flags)


# ── ASA OPERATIONS, bends, removal, alerts (v1.1.0) ──────────────────────────

def _point(x, y, layer="17"):
    return f"  0\nPOINT\n  8\n{layer}\n 10\n{x}\n 20\n{y}\n 30\n0.0\n"


def test_bend_marks_are_the_layer_17_points(est, tmp_path):
    bent = _put(tmp_path, "R1-1.dxf", _dxf(_square(10), _point(0.25, 5), _point(9.75, 5),
                                           _point(0.25, 7), _point(9.75, 7),
                                           _point(5, 5, layer="12")))
    flat = _put(tmp_path, "R1-2.dxf", _dxf(_square(10)))
    assert est.count_bend_marks(bent) == 4
    s = est.measure_part(bent)
    assert s.status == "ok" and s.marks == 4 and s.width == pytest.approx(10)
    assert est.measure_part(flat).marks == 0
    assert est.measure_part(tmp_path / "missing.dxf").marks is None


def test_cut_method_and_the_steps_that_ride_along(est):
    assert est.cut_method("LASER/PUNCH * PRESS-BRAKE") == "LASER/PUNCH"
    assert est.cut_method("LASER/PUNCHPRESS-BRAKE") == "LASER/PUNCH"   # no delimiter
    assert est.cut_method("PLASMA/SACO") == "PLASMA/SACO"
    assert est.cut_method("PRESS-BRAKE") == ""
    assert est.extra_ops("WATER-JET * MARKING/ETCHING * PRESS-BRAKE") == ["MARKING/ETCHING"]
    assert est._mat_key(218001123) == est._mat_key("218001123") == "218001123"
    assert est._mat_key(" eb218001123") == "EB218001123"


PAST_HEADER = ["HULL", "ORDER#", "DYPN", "SOURCE MATERIAL", "QTY \nORDERED",
               "ASA OPERATIONS", "ALERTS", "NO OF BENDS &\nBEVELS",
               "*A   MATERIAL REMOVAL", "TOTAL PRICE"]


def _past_sheet(folder, name, rows):
    """One of Chris's filled pricing workbooks: (dypn, mat, ops, alerts, bends, removal)."""
    folder.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PO-" + folder.name[:4]
    ws.append(["[B4001] - label"])
    ws.append(PAST_HEADER)
    for d, mat, ops, alerts, bends, removal in rows:
        ws.append(["BJ", "BJB1", d, mat, 1, ops, alerts, bends, removal, 100])
    ws.append(["BJ Total", None, None, None, 1, None, None, None, None, 100])
    p = folder / name
    wb.save(p)
    return p


def test_past_sheets_newest_record_wins_and_is_cached(est, tmp_path, monkeypatch):
    root = tmp_path / "902 QTDR Production Packages"
    _past_sheet(root / "4001 902 OFFLOAD", "4001 - 902 QTDR ASA PRICING_REV-E - CP.xlsm",
                [("R1-1", "EB218001123", "LASER/PUNCH * PRESS-BRAKE", "", 2, 0),
                 ("R1-2", 218114006, "WATER-JET", "MISSING PRINTS * FLAT PART", None, None)])
    _past_sheet(root / "4002 902 OFFLOAD", "4002 - 902 QTDR ASA PRICING_REV-E - CP.xlsm",
                [("R1-1", "EB218001123", "LASER/PUNCH * PRESS-BRAKE", "BEVEL", 4, 1)])
    # A REPRICE is the after-production correction: never learned from.
    _past_sheet(root / "4002 902 OFFLOAD", "4002 PRICING_REV-E CP REPRICE.xlsm",
                [("R1-1", "EB218001123", "LASER/PUNCH", "", 0, 0)])
    # The batch being priced is left out, even when it already has a sheet.
    _past_sheet(root / "4003 902 OFFLOAD", "4003 - PRICING_REV-E.xlsm",
                [("R1-9", "EB218001123", "LASER/PUNCH * PRESS-BRAKE", "", 9, 0)])
    cache = tmp_path / "cache.json"
    h = est.read_history(root, "4003", print, cache_path=cache)
    assert h.sheets == 2 and "R1-9" not in h.parts
    r = h.parts["R1-1"]
    assert (r.batch, r.formed, r.bends, r.removal, r.alerts) == ("4002", True, 4, 1, "BEVEL")
    assert h.cut_by_material == {"EB218001123": "LASER/PUNCH", "218114006": "WATER-JET"}
    # Second run: nothing re-opened, same answer from the cache.
    monkeypatch.setattr(est, "read_past_sheet", lambda p: 1 / 0)
    again = est.read_history(root, "4003", print, cache_path=cache)
    assert again.parts["R1-1"].bends == 4 and again.sheets == 2


def test_the_cut_method_follows_the_material_s_recent_batches(est, tmp_path):
    root = tmp_path / "pkgs"
    for b in range(4001, 4001 + est.CUT_RECENT_BATCHES + 3):
        ops = "LASER/PUNCH" if b < 4004 else "WATER-JET"      # the shop switched
        _past_sheet(root / f"{b} x", f"{b} PRICING.xlsm", [(f"R{b}-1", "M1", ops, "", 0, 0)])
    assert est.read_history(root, "", print).cut_by_material["M1"] == "WATER-JET"


def _ops_line(est, dypn="R1-1", mat="EB218001123", marks=None, qty=2):
    ln = est.Line(eb=[], order="BJB1", dypn=dypn, qty=qty, sf=1, material=mat,
                  geometry="", plnr="")
    if marks is not None:
        ln.shape = est.Shape(status="ok", width=10, height=10, marks=marks)
    return ln


def test_operations_come_from_the_past_then_the_part_file(est):
    h = est.History(parts={"R1-1": est.PastPart("4002", "LASER/PUNCHPRESS-BRAKE * KIT",
                                                3, 1, "MISSING PRINTS * BEVEL")},
                    cut_by_material={"EB218001123": "WATER-JET"}, sheets=2)
    known = _ops_line(est, marks=0)            # Chris's record beats the file
    est.plan_operations(known, h)
    assert known.ops == "WATER-JET * KIT * PRESS-BRAKE"
    assert (known.bends, known.removal, known.alerts) == (3, 1, "BEVEL")
    assert known.ops_from == "batch 4002" and not known.flags

    new_bent = _ops_line(est, dypn="R9-9", marks=6)
    est.plan_operations(new_bent, h)
    assert new_bent.ops == "WATER-JET * PRESS-BRAKE" and new_bent.bends == 3
    assert "guessed from 6 bend mark" in new_bent.flags[0]

    new_flat = _ops_line(est, dypn="R9-8", marks=0)
    est.plan_operations(new_flat, h)
    assert new_flat.ops == "WATER-JET" and new_flat.bends == 0 and not new_flat.flags

    no_file = _ops_line(est, dypn="R9-7")
    est.plan_operations(no_file, h)
    assert no_file.ops == "WATER-JET" and "unknown" in no_file.flags[0]

    odd = _ops_line(est, dypn="R9-6", mat="NEWMAT", marks=0)
    est.plan_operations(odd, h)
    assert odd.ops == "" and "no cut method on record" in odd.flags[0]


def test_assess_prices_the_forming_it_filled_in(est, rules, tmp_path):
    bent = _put(tmp_path, "R1-1.dxf", _dxf(_square(12), _point(1, 6), _point(11, 6)))
    eb = est.read_eb_list(_eb_book(tmp_path, [_eb_row("BJB1", "R1-1", qty=2, sf=2)]),
                          print, est._prep()._PART_RE)
    lines = est.build_lines(eb)
    est.attach_files(lines, {"R1-1": [bent]})
    est.assess(lines, rules, history=est.History(
        cut_by_material={"EB218001123": "LASER/PUNCH"}, sheets=1))
    ln = lines[0]
    assert ln.ops == "LASER/PUNCH * PRESS-BRAKE" and ln.bends == 1
    # cut 2 x $89, + 1 bend x $25 x 2 pieces, + $35 x 2 formed
    assert ln.total == 2 * 89 + 25 * 1 * 2 + 35 * 2
