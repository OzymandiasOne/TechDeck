"""DXF readers honour the entity's own coordinate system (OCS).

ARC, CIRCLE, LWPOLYLINE and 2D POLYLINE store their numbers in the entity's
OCS, set by the extrusion vector (group codes 210/220/230). A flat part
exported "seen from below" carries (0,0,-1): its X is mirrored and its arcs
run the other way. Every reader in plugins/ ignored that until 2026-12-18,
when EB's 902 flat patterns (157 of 286 arcs/circles in batch 5002 written
this way) left 23 of 39 outlines open and every mirrored hole in the wrong
place. The rule now lives in sdk.dxf_ocs_sign / dxf_ocs_arc / dxf_ocs_vertex.

The fixture part, in WORLD coordinates (inches):
  10 x 4 slot-ended plate - LINE (0,0)-(8,0), right semicircle ARC centred
  (8,2) r2, LINE (8,4)-(0,4), LINE (0,4)-(0,0);
  a 1.0" dia CIRCLE hole at (3,2);
  a cutout LWPOLYLINE (5,1.5)-(6,1.5)~bulge~(6,2.5)-(5,2.5), its right edge
  a semicircle out to x = 6.5.
Every arc, circle and polyline is written MIRRORED (extrusion 0,0,-1); the
LINEs are world coordinates, as DXF requires.
"""

import importlib.util
import re
from pathlib import Path

import pytest

from techdeck.core import plugin_sdk as sdk

ROOT = Path(__file__).resolve().parents[2]
PLUGINS = ROOT / "plugins"


def _load(plugin_id):
    spec = importlib.util.spec_from_file_location(
        f"{plugin_id}_ocs_run", PLUGINS / plugin_id / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def dxa():
    return _load("customer_dxf_analysis")


@pytest.fixture(scope="module")
def award():
    return _load("911_sspo_award_review")


# --- fixture DXFs ---------------------------------------------------------------

MIRROR = ["210", "0.0", "220", "0.0", "230", "-1.0"]


def _dxf(entity_lines):
    head = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "1",
            "0", "ENDSEC",
            "0", "SECTION", "2", "TABLES",
            "0", "TABLE", "2", "LAYER",
            "0", "LAYER", "2", "0", "70", "0", "62", "7", "6", "CONTINUOUS",
            "0", "ENDTAB", "0", "ENDSEC",
            "0", "SECTION", "2", "ENTITIES"]
    return "\n".join(head + entity_lines + ["0", "ENDSEC", "0", "EOF"]) + "\n"


def _line(x1, y1, x2, y2):
    return ["0", "LINE", "8", "0", "10", str(x1), "20", str(y1),
            "11", str(x2), "21", str(y2)]


def _outline(mirrored):
    # World arc: centre (8,2), CCW 270 -> 90. Mirrored OCS: centre (-8,2),
    # CCW (180-90) -> (180-270) = 90 -> 270.
    arc = (["0", "ARC", "8", "0", "10", "-8.0", "20", "2.0", "40", "2.0",
            "50", "90.0", "51", "270.0"] + MIRROR) if mirrored else \
        ["0", "ARC", "8", "0", "10", "8.0", "20", "2.0", "40", "2.0",
         "50", "270.0", "51", "90.0"]
    return _line(0, 0, 8, 0) + arc + _line(8, 4, 0, 4) + _line(0, 4, 0, 0)


def _hole(mirrored):
    x = -3.0 if mirrored else 3.0
    return (["0", "CIRCLE", "8", "0", "10", str(x), "20", "2.0", "40", "0.5"]
            + (MIRROR if mirrored else []))


def _cutout_lw(mirrored):
    s = -1 if mirrored else 1
    verts = [(5, 1.5, 0.0), (6, 1.5, 1.0), (6, 2.5, 0.0), (5, 2.5, 0.0)]
    out = ["0", "LWPOLYLINE", "8", "0", "90", "4", "70", "1"]
    for x, y, b in verts:
        out += ["10", str(s * x), "20", str(y)]
        if b:
            out += ["42", str(s * b)]
    return out + (MIRROR if mirrored else [])


def _cutout_heavy(mirrored):
    s = -1 if mirrored else 1
    out = ["0", "POLYLINE", "8", "0", "66", "1", "70", "1"] + \
        (MIRROR if mirrored else [])
    for x, y, b in [(5, 1.5, 0.0), (6, 1.5, 1.0), (6, 2.5, 0.0), (5, 2.5, 0.0)]:
        out += ["0", "VERTEX", "8", "0", "10", str(s * x), "20", str(y)]
        if b:
            out += ["42", str(s * b)]
    return out + ["0", "SEQEND"]


def _part(tmp_path, name, mirrored=True, heavy=False):
    cut = _cutout_heavy(mirrored) if heavy else _cutout_lw(mirrored)
    p = tmp_path / name
    p.write_text(_dxf(_outline(mirrored) + _hole(mirrored) + cut),
                 encoding="utf-8")
    return p


# --- the SDK helpers ------------------------------------------------------------

@pytest.mark.parametrize("ext,expected", [
    ((0, 0, 1), 1), ((), 1), ((0, 0, -1), -1), (("0", "0", "-1.0"), -1),
    ((0, 1, 0), 0), ((0.7, 0, 0.7), 0), ((0, 0, 0), 0), (("x", 0, 1), 0),
])
def test_ocs_sign(ext, expected):
    assert sdk.dxf_ocs_sign(*ext) == expected


def test_ocs_mirror_is_its_own_inverse():
    world = sdk.dxf_ocs_arc(-8.0, 2.0, 90.0, 270.0, -1)
    assert world == pytest.approx((8.0, 2.0, 270.0, 90.0))
    assert sdk.dxf_ocs_arc(*world, -1) == pytest.approx((-8.0, 2.0, 90.0, 270.0))
    assert sdk.dxf_ocs_arc(1.0, 2.0, 10.0, 20.0, 1) == (1.0, 2.0, 10.0, 20.0)
    assert sdk.dxf_ocs_vertex(-6.0, 1.5, -1.0, -1) == (6.0, 1.5, 1.0)
    assert sdk.dxf_ocs_vertex(6.0, 1.5, 1.0, -1) == (-6.0, 1.5, -1.0)


# --- customer_dxf_analysis: viewer parser ---------------------------------------

@pytest.mark.parametrize("heavy", [False, True])
def test_viewer_places_mirrored_geometry_in_world(dxa, tmp_path, heavy):
    ents, _colors, skipped, _u = dxa.parse_dxf(
        str(_part(tmp_path, "m.dxf", heavy=heavy)))
    by = {e["type"]: e for e in ents}
    # Display points are arc SAMPLES, so extremes sit within ~0.01" of the
    # true edge. Unfixed, they land at x = -10..-8 / -3.5..-2.5 / -6.5..-5.
    arc_x = [p[0] for p in by["ARC"]["points"]]
    assert min(arc_x) == pytest.approx(8.0, abs=1e-6)
    assert max(arc_x) == pytest.approx(10.0, abs=0.01)
    hole_x = [p[0] for p in by["CIRCLE"]["points"]]
    assert (min(hole_x), max(hole_x)) == pytest.approx((2.5, 3.5), abs=0.01)
    cut = by["POLYLINE" if heavy else "LWPOLYLINE"]
    cut_x = [p[0] for p in cut["points"]]
    assert (min(cut_x), max(cut_x)) == pytest.approx((5.0, 6.5), abs=0.01)
    assert not skipped


def test_viewer_lengths_do_not_change(dxa, tmp_path):
    def total(p):
        return sum(e["length"] for e in dxa.parse_dxf(str(p))[0])
    assert total(_part(tmp_path, "m.dxf")) == pytest.approx(
        total(_part(tmp_path, "w.dxf", mirrored=False)), abs=1e-9)


# --- customer_dxf_analysis: offset engine (read + write back) -------------------

@pytest.mark.parametrize("heavy", [False, True])
def test_measure_closes_the_mirrored_outline(dxa, tmp_path, heavy):
    m = dxa.measure_dxf(str(_part(tmp_path, "m.dxf", heavy=heavy)))
    assert m["profiles"] == 1 and m["cutouts"] == 1
    assert m["holes"] == pytest.approx([1.0])
    assert m["profile_size"] == pytest.approx((10.0, 4.0), abs=1e-6)
    assert not [w for w in m["warnings"] if "closed" in w]


@pytest.mark.parametrize("heavy", [False, True])
def test_offset_writes_back_into_the_mirrored_ocs(dxa, tmp_path, heavy):
    """Profile pulled in 0.1/side, holes/cutouts grown 0.2 dia. The rewritten
    ARC angles and polyline vertices must land back in the file in the
    entity's OWN (mirrored) system, or the output no longer closes."""
    src = _part(tmp_path, "m.dxf", heavy=heavy)
    dest = tmp_path / "m OFFSET.dxf"
    dxa.process_dxf(str(src), str(dest), 0.2, 0.1, "HOLES", lambda *_: None)
    text = dest.read_text(encoding="utf-8")
    assert re.search(r"\n230\n-1", text), "mirrored extrusion must survive"
    m = dxa.measure_dxf(str(dest))
    assert m["profiles"] == 1 and m["cutouts"] == 1
    assert not [w for w in m["warnings"] if "closed" in w]
    assert m["profile_size"] == pytest.approx((9.8, 3.8), abs=1e-6)
    assert m["holes"] == pytest.approx([1.2])
    parsed = dxa._parse(str(dest))
    circles, loops, _w = dxa._classify(parsed)
    cut = [lp for lp in loops if lp["is_cutout"]][0]
    assert cut["bbox"] == pytest.approx((4.9, 1.4, 6.6, 2.6), abs=1e-3)
    assert circles[0]["c"] == pytest.approx((3.0, 2.0))


def test_tilted_entities_are_reported_not_drawn(dxa, tmp_path):
    tilted = ["0", "ARC", "8", "0", "10", "1", "20", "1", "40", "1",
              "50", "0", "51", "90", "210", "0", "220", "1", "230", "0"]
    p = tmp_path / "t.dxf"
    p.write_text(_dxf(_line(0, 0, 1, 0) + tilted), encoding="utf-8")
    ents, _c, skipped, _u = dxa.parse_dxf(str(p))
    assert [e["type"] for e in ents] == ["LINE"]
    assert skipped == {"ARC (tilted)": 1}
    assert dxa._parse(str(p))["skipped"] == {"ARC (tilted)": 1}


# --- 911_sspo_award_review: length-only reader -----------------------------------

def test_award_review_cut_length_is_unchanged(award, tmp_path):
    m = award.dxf_metrics(str(_part(tmp_path, "m.dxf")))
    w = award.dxf_metrics(str(_part(tmp_path, "w.dxf", mirrored=False)))
    assert m["linear_inches"] == pytest.approx(w["linear_inches"], abs=1e-9)
    ents, _s, _u = award.parse_dxf(str(_part(tmp_path, "m2.dxf")))
    arc = [e for e in ents if len(e["points"]) > 2 and
           max(p[0] for p in e["points"]) > 9][0]
    assert max(p[0] for p in arc["points"]) == pytest.approx(10.0, abs=0.01)


# --- the class gate: a NEW DXF reader must use the SDK helpers ---------------------

def test_every_dxf_arc_reader_uses_the_ocs_helpers():
    """Any plugin file that reads ARC start/end angles (group codes 50/51)
    is a DXF geometry reader and must route through sdk.dxf_ocs_*."""
    offenders = []
    for py in sorted(PLUGINS.rglob("*.py")):
        text = py.read_text(encoding="utf-8", errors="replace")
        reads_arcs = '"ARC"' in text and re.search(r"\(\s*[^)]*\b50\b[^)]*\b51\b", text)
        if reads_arcs and "dxf_ocs_" not in text:
            offenders.append(str(py.relative_to(ROOT)))
    assert not offenders, (
        "These read DXF ARC angles without sdk.dxf_ocs_sign/arc/vertex - a "
        "mirrored (extrusion 0,0,-1) arc will land on the wrong side of the "
        f"part: {offenders}")
