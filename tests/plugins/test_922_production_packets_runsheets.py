"""Step 2: the production run binders.

Written against Carrie's own worked example for batch 508 (`TechDeck Packets\\
ANTHONY REF`, 2026-11-02), which carries the four stages side by side - the
1Ds her nesting software made, the same sheets after she marked them up, the
Word cover pages, and the bound binders. Step 2 reproduces all four binders
page for page, so the numbers below are hers, not invented.
"""
import importlib.util
import pathlib
import re
import zipfile

import fitz
import pytest

PDIR = (pathlib.Path(__file__).resolve().parents[2]
        / "plugins" / "922_production_packets")


@pytest.fixture(scope="module")
def rs():
    spec = importlib.util.spec_from_file_location("rs_test",
                                                  PDIR / "runsheets.py")
    assert spec is not None and spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ───────────────────────────────────── where an estimated drop came from

def _tracker(tmp_path, sheets):
    """A stand-in Material Use Tracker: {batch: [(pallet, item, len, after)]}."""
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for batch, rows in sheets.items():
        ws = wb.create_sheet(str(batch))
        ws.append([f"BATCH {batch}"])
        ws.append(["PALLET ", "ITEM", "QTY", "SIZE", "LENGTH", "PR", "TAG",
                   "ESTIMATED AFTER RUN ", "DROP ", "MEI"])
        for pallet, item, length, after in rows:
            ws.append([pallet, item, 1, "x", length, "", "", after])
        ws.append(["PLATE USAGE ", "", "", "", "", "", "", ""])
        ws.append(["Z1", "262028653-11"])
    folder = tmp_path / "2 - Planning"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / "EB 922 Material Use Tracker.xlsx"
    wb.save(dest)
    return tmp_path


def test_the_drop_comes_from_the_last_batch_that_left_one(rs, tmp_path):
    """Carrie's own answers on batch 508. `1.2` is the one that matters: 507
    used 218136140 and left NOTHING, so she looked past it to 505."""
    root = _tracker(tmp_path, {
        505: [("1", 218136140, 240, 75)],
        506: [("2", 218019939, 240, 150)],
        507: [("1", 218002867, 240, 140), ("1", 218136140, 18, 0),
              ("2", 218019939, 31.25, 0)],
        508: [("1", 218002867, "~140", 90), ("1", 218136140, "~70", 40),
              ("2", 218019939, "~145", 100), ("2", 218019941, 240, 145)],
    })
    bars = rs.read_tracker(root, 508, lambda *_a: None)

    assert bars[("1", "218002867")]["from_batch"] == "507"
    assert bars[("1", "218136140")]["from_batch"] == "505", \
        "507 used it and left nothing, so it is not the source"
    assert bars[("2", "218019939")]["from_batch"] == "506"
    # a plain length is a fresh stick - no note at all
    plain = bars[("2", "218019941")]
    assert plain["estimated"] is False and plain["from_batch"] is None


def test_an_estimated_bar_no_earlier_batch_left_is_reported(rs, tmp_path):
    root = _tracker(tmp_path, {
        507: [("1", 218002867, 240, 0)],
        508: [("1", 218002867, "~140", 90)],
    })
    said = []
    bars = rs.read_tracker(root, 508, said.append)
    entry = bars[("1", "218002867")]
    assert entry["estimated"] is True and entry["from_batch"] is None
    assert any("no earlier batch left a drop" in m for m in said), said


def test_a_blank_row_does_not_end_the_sheet(rs, tmp_path):
    """Batch 507's real sheet carries one, and stopping there hid every SAW
    row under it - which is what made the first read of this file wrong."""
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("508")
    ws.append(["BATCH 508"])
    ws.append(["PALLET ", "ITEM", "QTY", "SIZE", "LENGTH", "PR", "TAG",
               "ESTIMATED AFTER RUN "])
    ws.append(["1", 218002867, 1, "x", 240, "", "", 90])
    ws.append([None, None, None, None, None, None, None, None])
    ws.append(["SAW", 218012959, 1, "x", 240, "", "", 65])
    folder = tmp_path / "2 - Planning"
    folder.mkdir(parents=True)
    wb.save(folder / "EB 922 Material Use Tracker.xlsx")

    bars = rs.read_tracker(tmp_path, 508, lambda *_a: None)
    assert ("SAW", "218012959") in bars, "the row below the gap was dropped"


# ──────────────────────────────────────────────── marking up a 1D sheet

def _one_d(path, material):
    """A stand-in 1D carrying the nester's title and the three things
    `annotate` anchors on."""
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((20, 40), "Cutting Pattern Diagram", fontsize=12)
    page.insert_text((20, 60), material, fontsize=12)
    page.insert_text((20, 120), "Cut From Bars :  218002867 ~", fontsize=10)
    page.insert_text((176, 120), "Bar Length :  140", fontsize=10)
    page.insert_text((36, 315), "Total Bars  (218002867 ~   L=140) :",
                     fontsize=11)
    doc.save(str(path))
    doc.close()
    return path


def _added(path):
    doc = fitz.open(str(path))
    try:
        page = doc[0]
        return (page.get_text(),
                [a.type[1] for a in page.annots()])
    finally:
        doc.close()


def test_every_1d_gets_the_highlight_and_the_drop_blank(rs, tmp_path):
    src = _one_d(tmp_path / "in.pdf", "HSS 2.0 X 2.0 X 0.188 NOM")
    dest = tmp_path / "out.pdf"
    added = rs.annotate(src, dest, {"estimated": False, "from_batch": None},
                        False, lambda *_a: None)
    text, annots = _added(dest)
    assert "Highlight" in annots
    assert "drop:" in text
    assert "DROP FROM BATCH" not in text, "a fresh stick gets no drop note"
    assert "pre-cut" not in text, "only a saw sheet gets that blank"
    assert added == ["highlight", "drop blank"]


def test_an_estimated_bar_gets_the_arrow_and_the_batch_it_came_from(rs,
                                                                    tmp_path):
    src = _one_d(tmp_path / "in.pdf", "HSS 3.5 X 3.5 X 0.25 NOM")
    dest = tmp_path / "out.pdf"
    rs.annotate(src, dest, {"estimated": True, "from_batch": "507"}, False,
                lambda *_a: None)
    text, annots = _added(dest)
    assert "DROP FROM BATCH 507 (ESTIMATED)" in text
    assert "Line" in annots, "the arrow back to the bar length"


def test_a_saw_sheet_also_gets_the_pre_cut_blank(rs, tmp_path):
    src = _one_d(tmp_path / "in.pdf", "HSS 6.0 X 6.0 X 0.50 NOM (SAW CUT)")
    dest = tmp_path / "out.pdf"
    rs.annotate(src, dest, {"estimated": True, "from_batch": "507"}, True,
                lambda *_a: None)
    text, _annots = _added(dest)
    assert "pre-cut bar length:" in text
    assert "drop :" in text


def test_nothing_runs_off_the_right_edge(rs, tmp_path):
    """Her saw blanks end at x=546 of 612; ours must stay on the paper too."""
    src = _one_d(tmp_path / "in.pdf", "HSS 6.0 X 6.0 X 0.50 NOM (SAW CUT)")
    dest = tmp_path / "out.pdf"
    rs.annotate(src, dest, {"estimated": True, "from_batch": "507"}, True,
                lambda *_a: None)
    doc = fitz.open(str(dest))
    try:
        right = max(w[2] for w in doc[0].get_text("words"))
    finally:
        doc.close()
    assert right <= 612, f"something is off the page at x={right}"


# ────────────────────────────────────────────────────── the cover page

def _cover_rows(path):
    xml = zipfile.ZipFile(str(path)).read("word/document.xml").decode("utf-8")
    table = re.search(r"<w:tbl>.*?</w:tbl>", xml, re.S).group(0)
    out = []
    for row in re.findall(r"<w:tr[ >].*?</w:tr>", table, re.S):
        cells = []
        for cell in re.findall(r"<w:tc>.*?</w:tc>", row, re.S):
            fill = re.search(r'w:shd [^/]*?w:fill="([0-9A-F]{6})"', cell)
            cells.append((re.sub(r"<[^>]+>", "", cell).strip(),
                          fill.group(1) if fill else None))
        out.append(cells)
    return xml, out


def test_the_cover_table_is_built_from_the_organizer(rs, tmp_path):
    """Pallet 1 of batch 508, exactly as her `_1.pdf` reads - run as batch
    999, because 508 is the number baked into the template and a test that
    passes 508 cannot see it fail to change (which it did, batches 509-511)."""
    listing = [("BM338238", "6.0 X 6.0 X 0.50 NOM"),
               ("X7454801", "4.0 X 4.0 X 0.375 NOM"),
               ("X8355524", "3.5 X 3.5 X 0.25 NOM"),
               ("BL427270", "3.0 X 3.0 X 0.25 NOM")]
    materials = ["HSS 6.0 X 6.0 X 0.50 NOM (SAW CUT)",
                 "HSS 4.0 X 4.0 X 0.375 NOM (SAW CUT)",
                 "HSS 3.5 X 3.5 X 0.25 NOM",
                 "HSS 3.0 X 3.0 X 0.25 NOM"]
    dest = tmp_path / "cover.docx"
    rs.fill_docx(PDIR / "templates" / rs.TEMPLATE_LASER, dest, 999,
                 "PALLET 1", listing, materials, [], pallet="1")
    xml, rows = _cover_rows(dest)

    top, band = rs.PALLET_FILLS["1"]
    assert rows[0][0] == ("PALLET 1", top)
    body = rows[2:2 + len(listing)]
    assert [c[0][0] for c in body] == [o for o, _m in listing]

    # yellow marks an order whose material is saw cut - and only those
    yellow = [c[0][0] for c in body if c[0][1] == rs.FILL_SAW_ORDER]
    assert yellow == ["BM338238", "X7454801"]

    # the material column bands every other material GROUP
    assert body[1][1][1] == band, "material 2 is a banded group"
    assert body[0][1][1] is None, "material 1 is not"

    head = next(r for r in rows if r[0][0].startswith("MATERIAL REQUIRED"))
    assert head[0] == (f"MATERIAL REQUIRED: {len(materials)}", top)
    mats = rows[rows.index(head) + 1:]
    assert [c[1][0] for c in mats] == materials
    # the grey shades the NAME cell only - her covers leave the count alone
    assert [c[0][1] for c in mats] == [None, None, None, None]
    assert [c[1][1] for c in mats] == [rs.FILL_SAW_MAT, rs.FILL_SAW_MAT,
                                       None, None], "grey = saw cut"
    text = re.sub(r"<[^>]+>", "", xml)
    assert "BATCH 999" in text
    assert "508" not in text


def test_the_batch_number_lands_however_word_split_it(rs, tmp_path):
    """THE BATCHES 509-511 MISS (Carrie, 2026-11-04): the heading lives in
    both templates as FOUR runs (`BATCH`, ` `, `50`, `8`), the old regex over
    the raw XML never matched, and every batch's cover printed the template's
    own 508."""
    listing = [("BM338238", "6.0 X 6.0 X 0.50 NOM")]
    materials = ["HSS 6.0 X 6.0 X 0.50 NOM (SAW CUT)"]
    for name in (rs.TEMPLATE_LASER, rs.TEMPLATE_SAW):
        dest = tmp_path / f"c_{name}.docx"
        rs.fill_docx(PDIR / "templates" / name, dest, 511, "PALLET 1",
                     listing, materials, [])
        text = re.sub(r"<[^>]+>", "",
                      zipfile.ZipFile(str(dest)).read("word/document.xml")
                      .decode("utf-8"))
        assert "BATCH 511" in text, name
        assert "508" not in text, name


def test_each_pallet_cover_wears_its_own_colour(rs, tmp_path):
    """Her 508 reference set and her fixed 509 covers: pallet 1 is green,
    pallet 2 gold, pallet 3 blue - banner and band. The first build painted
    every pallet with pallet 1's green (Carrie, 2026-11-04)."""
    listing = [("FL348781", "2.5 X 2.5 X 0.25 NOM"),
               ("BK600708", "2.5 X 2.5 X 0.188 NOM")]
    materials = ["HSS 2.5 X 2.5 X 0.25 NOM", "HSS 2.5 X 2.5 X 0.188 NOM"]
    for pallet, (top, band) in rs.PALLET_FILLS.items():
        dest = tmp_path / f"p{pallet}.docx"
        rs.fill_docx(PDIR / "templates" / rs.TEMPLATE_LASER, dest, 509,
                     f"PALLET {pallet}", listing, materials, [],
                     pallet=pallet)
        _xml, rows = _cover_rows(dest)
        assert rows[0][0] == (f"PALLET {pallet}", top)
        head = next(r for r in rows
                    if r[0][0].startswith("MATERIAL REQUIRED"))
        assert head[0][1] == top
        assert rows[3][1][1] == band, "group 2 wears the pallet's band"


def test_the_note_heading_wears_the_pallet_colour_too(rs, tmp_path):
    """Batch 513 (2026-11-16): "BEFORE STARTING, PLEASE REVIEW NOTES:" printed
    in pallet 1's green on every cover. It now matches the banner - gold on
    pallet 2, blue on pallet 3 - and pallet 1 keeps the template's own green.
    The SAW template paints it with the lighter 40% tint, so its swap lands on
    the same lighter rung. Pallet 2's 7000-page gold is a few shades darker
    than the full-strength FFC000 since v1.20.1 (Carrie, 2026-12-08: the
    yellow font was hard to read)."""
    listing = [("BM338238", "6.0 X 6.0 X 0.50 NOM")]
    materials = ["HSS 6.0 X 6.0 X 0.50 NOM (SAW CUT)"]
    for pallet, colour in (("1", "70AD47"), ("2", "BF8F00"), ("3", "5B9BD5")):
        dest = tmp_path / f"n{pallet}.docx"
        rs.fill_docx(PDIR / "templates" / rs.TEMPLATE_LASER, dest, 513,
                     f"PALLET {pallet}", listing, materials, [], pallet=pallet)
        xml = (zipfile.ZipFile(str(dest)).read("word/document.xml")
               .decode("utf-8"))
        assert f'<w:color w:val="{colour}"' in xml, pallet
        if pallet != "1":
            assert "70AD47" not in xml, "the template's green must be gone"
    saw = tmp_path / "nsaw.docx"
    rs.fill_docx(PDIR / "templates" / rs.TEMPLATE_SAW, saw, 513, "SAW TUBES",
                 listing, materials, ["HSS 6.0 X 6.0 X 0.50 NOM"], pallet="2")
    xml = zipfile.ZipFile(str(saw)).read("word/document.xml").decode("utf-8")
    assert '<w:color w:val="FFD966"' in xml
    assert "A8D08D" not in xml


def test_a_two_material_order_is_yellow_when_either_is_saw_cut(rs, tmp_path):
    """509 pallet 1: FL358235 uses "4.0 X 4.0 X 0.50 NOM, 2.5 X 2.5 X 0.25
    NOM" and the 0.50 is saw cut. Matching on the JOINED string matched no
    material, the row stayed white, and Carrie yellowed it by hand. The bands
    follow the LISTING's groups too: hers band groups 2 and 4; keying off the
    MATERIAL REQUIRED index banded group 3 instead."""
    listing = [("FL358235", "4.0 X 4.0 X 0.50 NOM, 2.5 X 2.5 X 0.25 NOM"),
               ("FK346544", "4.0 X 4.0 X 0.50 NOM, 2.5 X 2.5 X 0.25 NOM"),
               ("X7439237", "4.0 X 4.0 X 0.375 NOM"),
               ("X7439430", "3.5 X 3.5 X 0.25 NOM"),
               ("FL358236", "3.0 X 3.0 X 0.25 NOM")]
    materials = ["HSS 4.0 X 4.0 X 0.50 NOM (SAW CUT)",
                 "HSS 2.5 X 2.5 X 0.25 NOM",
                 "HSS 4.0 X 4.0 X 0.375 NOM (SAW CUT)",
                 "HSS 3.5 X 3.5 X 0.25 NOM",
                 "HSS 3.0 X 3.0 X 0.25 NOM"]
    dest = tmp_path / "cover.docx"
    rs.fill_docx(PDIR / "templates" / rs.TEMPLATE_LASER, dest, 509,
                 "PALLET 1", listing, materials, [], pallet="1")
    _xml, rows = _cover_rows(dest)
    body = rows[2:2 + len(listing)]
    yellow = [c[0][0] for c in body if c[0][1] == rs.FILL_SAW_ORDER]
    assert yellow == ["FL358235", "FK346544", "X7439237"]
    band = rs.PALLET_FILLS["1"][1]
    banded = [c[0][0] for c in body if c[1][1] == band]
    assert banded == ["X7439237", "FL358236"], "listing groups 2 and 4"


def test_only_the_saw_cover_carries_the_sign_off_lines(rs, tmp_path):
    listing = [("BM338238", "6.0 X 6.0 X 0.50 NOM")]
    materials = ["HSS 6.0 X 6.0 X 0.50 NOM (SAW CUT)"]
    saw = tmp_path / "saw.docx"
    rs.fill_docx(PDIR / "templates" / rs.TEMPLATE_SAW, saw, 508, "PALLET 1",
                 listing, materials, ["HSS 6.0 X 6.0 X 0.50 NOM"])
    text = re.sub(r"<[^>]+>", "",
                  zipfile.ZipFile(str(saw)).read("word/document.xml")
                  .decode("utf-8"))
    assert "USED: HSS 6.0 X 6.0 X 0.50 NOM - TAG: _" in text
    assert "DROP LENGTH: _" in text

    plain = tmp_path / "laser.docx"
    rs.fill_docx(PDIR / "templates" / rs.TEMPLATE_LASER, plain, 508,
                 "PALLET 2", listing, materials, [])
    assert "USED:" not in re.sub(
        r"<[^>]+>", "",
        zipfile.ZipFile(str(plain)).read("word/document.xml").decode("utf-8"))


def test_the_shipped_templates_carry_no_batch_s_data(rs):
    """They are TEMPLATES. A stale `USED:` line in one would print on every
    batch's saw cover on top of the real ones."""
    for name in (rs.TEMPLATE_LASER, rs.TEMPLATE_SAW):
        path = PDIR / "templates" / name
        assert path.is_file(), f"{name} must ship with the plugin"
        text = re.sub(r"<[^>]+>", "",
                      zipfile.ZipFile(str(path)).read("word/document.xml")
                      .decode("utf-8"))
        assert "USED:" not in text


# ──────────────────────────────────────────────── matching and ordering

def test_a_1d_is_matched_by_its_name(rs, tmp_path):
    packets = {"1.1": {"material": "HSS 3.5 X 3.5 X 0.25 NOM"},
               "SAW.2": {"material": "HSS 4.0 X 4.0 X 0.375 NOM"}}
    for stem in ("1.1", "SAW.2"):
        _one_d(tmp_path / f"{stem}.pdf", packets[stem]["material"])
    found = rs.match_1ds(tmp_path, packets, lambda *_a: None)
    assert sorted(found) == ["1.1", "SAW.2"]


def test_a_renamed_1d_is_matched_on_its_material_line(rs, tmp_path):
    packets = {"1.1": {"material": "HSS 3.5 X 3.5 X 0.25 NOM"}}
    _one_d(tmp_path / "nest run final.pdf", "HSS 3.5 X 3.5 X 0.25 NOM")
    said = []
    found = rs.match_1ds(tmp_path, packets, said.append)
    assert found["1.1"].name == "nest run final.pdf"
    assert any("by its material line" in m for m in said), said


def test_a_packet_with_no_1d_is_named(rs, tmp_path):
    packets = {"1.1": {"material": "HSS 3.5 X 3.5 X 0.25 NOM"},
               "2.3": {"material": "HSS 2.0 X 2.0 X 0.188 NOM"}}
    _one_d(tmp_path / "1.1.pdf", packets["1.1"]["material"])
    said = []
    assert sorted(rs.match_1ds(tmp_path, packets, said.append)) == ["1.1"]
    assert any("no 1D for packet 2.3" in m for m in said), said


def _drawing_binder(path, material):
    """What step 1 writes beside the 1Ds: a drawing, with a material line."""
    doc = fitz.open()
    page = doc.new_page(width=792, height=612)
    page.insert_text((20, 60), material, fontsize=12)
    page.insert_text((20, 120), "APPROVED FOR MANUFACTURING", fontsize=10)
    doc.save(str(path))
    doc.close()


def test_a_drawing_binder_is_never_taken_for_a_1d(rs, tmp_path):
    """The 1Ds are saved in the folder step 1 keeps its drawing binders in,
    and a drawing prints the same `HSS ...` line. Before the 1Ds are nested,
    matching on that line alone would bind 20 pages of drawings as a 1D."""
    packets = {"1.1": {"material": "HSS 3.5 X 3.5 X 0.25 NOM"}}
    _drawing_binder(tmp_path / "1.1_3.5 SQ X 0.25.pdf",
                    "HSS 3.5 X 3.5 X 0.25 NOM")
    said = []
    assert rs.match_1ds(tmp_path, packets, said.append) == {}
    assert said == [], "not nested yet is the caller's one line, not a list"


def test_the_drawing_binders_are_not_complained_about(rs, tmp_path):
    packets = {"1.1": {"material": "HSS 3.5 X 3.5 X 0.25 NOM"}}
    _one_d(tmp_path / "1.1.pdf", packets["1.1"]["material"])
    _drawing_binder(tmp_path / "1.1_3.5 SQ X 0.25.pdf",
                    "HSS 3.5 X 3.5 X 0.25 NOM")
    said = []
    assert rs.match_1ds(tmp_path, packets, said.append)["1.1"].name == "1.1.pdf"
    assert said == []


def test_a_1d_that_belongs_to_no_packet_is_still_named(rs, tmp_path):
    packets = {"1.1": {"material": "HSS 3.5 X 3.5 X 0.25 NOM"}}
    _one_d(tmp_path / "1.1.pdf", packets["1.1"]["material"])
    _one_d(tmp_path / "SAW.pdf", "HSS 6.0 X 6.0 X 0.50 NOM (SAW CUT)")
    said = []
    rs.match_1ds(tmp_path, packets, said.append)
    assert any("SAW.pdf does not match" in m for m in said), said


def test_1ds_that_fit_no_packet_stop_the_run_instead_of_reading_as_none(
        rs, tmp_path):
    """Code review, 2026-12-10. 1Ds with the wrong names and a material line
    that fits nothing used to come back as {} - the same answer as "not
    nested yet" - so behind step 1 the run said step 2 was skipped and
    finished green, with the 1Ds sitting right there."""
    from techdeck.core import plugin_sdk as sdk
    packets = {"1.1": {"material": "HSS 3.5 X 3.5 X 0.25 NOM"}}
    _one_d(tmp_path / "1-1.pdf", "HSS 9.0 X 9.0 X 0.50 NOM")
    said = []
    with pytest.raises(sdk.UserFacingError, match="None of the 1 1D"):
        rs.match_1ds(tmp_path, packets, said.append)
    assert any("1-1.pdf does not match" in m for m in said), said


def test_a_batch_with_no_packets_folder_has_no_1ds(rs, tmp_path):
    assert rs.match_1ds(tmp_path / "nope", {"1.1": {"material": "HSS"}},
                        lambda *_a: None) == {}


def test_packets_sort_by_number_not_by_text(rs):
    import importlib.util
    spec = importlib.util.spec_from_file_location("run_sort", PDIR / "run.py")
    assert spec is not None and spec.loader is not None
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    order = sorted(["2.10", "2.9", "2.1", "SAW.2", "SAW.10"],
                   key=run._packet_sort)
    assert order == ["2.1", "2.9", "2.10", "SAW.2", "SAW.10"]
