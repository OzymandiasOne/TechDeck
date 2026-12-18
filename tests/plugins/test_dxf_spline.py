"""DXF SPLINE curves are read, measured and never mangled.

SolidWorks writes curved flat-pattern edges as SPLINE (a NURBS curve). Until
2026-12-18 Customer DXF Analysis skipped them, so an outline with a curved
edge never closed and its area could not be measured (EB's 902 batch 5002:
8 of 39 parts). sdk.dxf_spline_points evaluates the curve exactly. The offset
engine READS splines (for closing loops, holes, areas) but never rewrites one:
an outline with a spline edge fails its offset per feature and stays as is.

Fixture part, world inches: a 10 x 4 slot-ended plate - three LINEs plus the
right-hand semicircle (centre (8,2), r 2) drawn as an exact rational SPLINE;
a CLOSED spline circle cutout (centre (3,2), r 0.5); and a 0.5" CIRCLE hole
at (6,2) so an offset pass always has something it can apply.
"""

import importlib.util
import math
from pathlib import Path

import pytest

from techdeck.core import plugin_sdk as sdk

ROOT = Path(__file__).resolve().parents[2]
W = math.sqrt(0.5)   # weight of a 90-degree rational quadratic arc's middle point


@pytest.fixture(scope="module")
def dxa():
    spec = importlib.util.spec_from_file_location(
        "customer_dxf_analysis_spline_run",
        ROOT / "plugins" / "customer_dxf_analysis" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _spline_groups(ctrl, knots, weights=None, degree=2, layer="0", flags=8):
    g = [("8", layer), ("70", str(flags)), ("71", str(degree)),
         ("72", str(len(knots))), ("73", str(len(ctrl)))]
    g += [("40", repr(k)) for k in knots]
    g += [("41", repr(w)) for w in (weights or [])]
    for x, y in ctrl:
        g += [("10", repr(x)), ("20", repr(y)), ("30", "0.0")]
    return g


# Right end of the slot: (8,0) round to (8,4) through (10,2), CCW.
SEMI = dict(ctrl=[(8, 0), (10, 0), (10, 2), (10, 4), (8, 4)],
            knots=[0, 0, 0, 0.5, 0.5, 1, 1, 1], weights=[1, W, 1, W, 1])
# Full circle, centre (3,2), r 0.5, as one CLOSED spline (start == end).
_CX, _CY, _R = 3.0, 2.0, 0.5
CIRCLE = dict(
    ctrl=[(_CX + _R, _CY), (_CX + _R, _CY + _R), (_CX, _CY + _R),
          (_CX - _R, _CY + _R), (_CX - _R, _CY), (_CX - _R, _CY - _R),
          (_CX, _CY - _R), (_CX + _R, _CY - _R), (_CX + _R, _CY)],
    knots=[0, 0, 0, .25, .25, .5, .5, .75, .75, 1, 1, 1],
    weights=[1, W, 1, W, 1, W, 1, W, 1])


def _entity(etype, groups):
    out = ["0", etype]
    for c, v in groups:
        out += [c, v]
    return out


def _line(x1, y1, x2, y2):
    return _entity("LINE", [("8", "0"), ("10", str(x1)), ("20", str(y1)),
                            ("11", str(x2)), ("21", str(y2))])


def _dxf(entity_lines):
    head = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "1",
            "0", "ENDSEC", "0", "SECTION", "2", "TABLES",
            "0", "TABLE", "2", "LAYER",
            "0", "LAYER", "2", "0", "70", "0", "62", "7", "6", "CONTINUOUS",
            "0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    return "\n".join(head + entity_lines + ["0", "ENDSEC", "0", "EOF"]) + "\n"


def _part(tmp_path, extra=()):
    ents = (_line(0, 0, 8, 0) + _entity("SPLINE", _spline_groups(**SEMI))
            + _line(8, 4, 0, 4) + _line(0, 4, 0, 0)
            + _entity("SPLINE", _spline_groups(**CIRCLE))
            + _entity("CIRCLE", [("8", "0"), ("10", "6.0"), ("20", "2.0"),
                                 ("40", "0.25")]))
    p = tmp_path / "curvy.dxf"
    p.write_text(_dxf(ents + list(extra)), encoding="utf-8")
    return p


PLATE_AREA = 8 * 4 + math.pi * 2 ** 2 / 2          # rectangle + half disc
NET_AREA = PLATE_AREA - math.pi * _R ** 2 - math.pi * 0.25 ** 2


def _spline_block(text):
    """Every line of the file from the first SPLINE to the CIRCLE after it."""
    lines = text.splitlines()
    a = lines.index("SPLINE") - 1
    b = max(i for i, v in enumerate(lines) if v == "CIRCLE") - 1
    return lines[a:b]


# --- the SDK helper ---------------------------------------------------------------

def test_rational_spline_is_an_exact_circle():
    pts = sdk.dxf_spline_points(_spline_groups(**CIRCLE))
    assert pts[0] == pytest.approx(pts[-1])
    assert max(abs(math.dist(p, (_CX, _CY)) - _R) for p in pts) < 1e-12


def test_ends_are_exact_and_codes_may_be_ints():
    g = [(int(c), v) for c, v in _spline_groups(**SEMI)]
    pts = sdk.dxf_spline_points(g)
    assert pts[0] == pytest.approx((8, 0)) and pts[-1] == pytest.approx((8, 4))
    assert max(p[0] for p in pts) == pytest.approx(10.0, abs=1e-9)


@pytest.mark.parametrize("bad", [
    [("71", "3"), ("11", "0"), ("21", "0"), ("11", "1"), ("21", "1")],  # fit points only
    _spline_groups([(0, 0), (1, 0), (2, 0)], [0, 0, 0, 1, 1]),           # knot count wrong
    _spline_groups(**SEMI) + [("210", "0"), ("220", "1"), ("230", "0")],  # not flat
    _spline_groups(SEMI["ctrl"], SEMI["knots"], [1, 0, 1, W, 1]),         # zero weight
    _spline_groups(SEMI["ctrl"], [0, 0, 0, 0.5, 0.4, 1, 1, 1], SEMI["weights"]),  # knots go back
])
def test_unreadable_splines_return_none(bad):
    assert sdk.dxf_spline_points(bad) is None


# --- viewer parser ------------------------------------------------------------------

def test_viewer_draws_and_counts_the_curve(dxa, tmp_path):
    ents, _c, skipped, _u = dxa.parse_dxf(str(_part(tmp_path)))
    splines = [e for e in ents if e["type"] == "SPLINE"]
    assert len(splines) == 2 and not skipped
    semi = max(splines, key=lambda e: e["length"])
    assert semi["length"] == pytest.approx(2 * math.pi, abs=1e-3)   # half of 2*pi*2
    assert max(p[0] for p in semi["points"]) == pytest.approx(10.0, abs=1e-9)


def test_an_unreadable_spline_is_reported_not_guessed(dxa, tmp_path):
    fit_only = _entity("SPLINE", [("8", "0"), ("71", "3"), ("11", "0"),
                                  ("21", "0"), ("11", "5"), ("21", "5")])
    p = _part(tmp_path, extra=fit_only)
    assert dxa.parse_dxf(str(p))[2] == {"SPLINE (unreadable)": 1}
    m = dxa.measure_dxf(str(p))
    assert any("SPLINE (unreadable)" in w for w in m["warnings"])


def test_relayering_a_spline_keeps_its_geometry(dxa, tmp_path):
    src = _part(tmp_path)
    ents, *_ = dxa.parse_dxf(str(src))
    for e in ents:
        if e["type"] == "SPLINE":
            e["layer"] = "WELD"
    text, _enc = dxa.export_with_layers(str(src), ents)
    out = tmp_path / "relayered.dxf"
    out.write_text(text, encoding="utf-8", newline="")   # as the app saves it
    again, *_ = dxa.parse_dxf(str(out))
    assert {e["layer"] for e in again if e["type"] == "SPLINE"} == {"WELD"}
    assert sum(e["length"] for e in again) == pytest.approx(
        sum(e["length"] for e in ents), abs=1e-9)


# --- offset engine: reads splines, never rewrites them ---------------------------

def test_curved_outline_closes_and_measures(dxa, tmp_path):
    p = _part(tmp_path)
    m = dxa.measure_dxf(str(p))
    assert m["profiles"] == 1 and m["cutouts"] == 1
    assert m["holes"] == pytest.approx([0.5])
    assert m["profile_size"] == pytest.approx((10.0, 4.0), abs=1e-9)
    assert not [w for w in m["warnings"] if "closed" in w or "supported" in w]
    circles, loops, _w = dxa._classify(dxa._parse(str(p)))
    plate = max(loops, key=lambda lp: abs(lp["area"]))
    cut = [lp for lp in loops if lp["is_cutout"]][0]
    assert abs(plate["area"]) == pytest.approx(PLATE_AREA, abs=0.005)
    assert abs(cut["area"]) == pytest.approx(math.pi * _R ** 2, abs=0.001)
    net = (abs(plate["area"]) - abs(cut["area"])
           - sum(math.pi * c["r"] ** 2 for c in circles if c["is_hole"]))
    assert net == pytest.approx(NET_AREA, abs=0.005)


def test_manual_offset_leaves_spline_features_alone(dxa, tmp_path):
    """Profile pull-in and the spline cutout both FAIL per feature (named,
    file still written); the plain CIRCLE hole still grows; the spline text
    is byte-for-byte what it was."""
    src = _part(tmp_path)
    dest = tmp_path / "curvy OFFSET.dxf"
    stats = dxa.process_dxf(str(src), str(dest), 0.1, 0.05, "HOLES",
                            lambda *_: None)
    assert stats["holes"] == 1
    assert len(stats["failed"]) == 2
    assert all("SPLINE" in f for f in stats["failed"])
    src_block = _spline_block(src.read_text(encoding="utf-8"))
    out_block = _spline_block(dest.read_text(encoding="utf-8"))
    # Same records, same numbers. Only a layer (code 8) may change: the
    # cutout spline moves to HOLES like every interior feature.
    assert len(out_block) == len(src_block)
    for k in range(0, len(src_block), 2):
        assert out_block[k] == src_block[k]
        if src_block[k].strip() != "8":
            assert out_block[k + 1] == src_block[k + 1]
    m = dxa.measure_dxf(str(dest))
    assert m["holes"] == pytest.approx([0.6])
    assert m["profile_size"] == pytest.approx((10.0, 4.0), abs=1e-9)


def test_guideline_offset_with_splines_has_no_failures(dxa, tmp_path):
    src = _part(tmp_path)
    dest = tmp_path / "curvy GUIDE.dxf"
    stats = dxa.process_dxf(str(src), str(dest), 0, 0, "HOLES",
                            lambda *_: None, thickness=0.375)
    # 3/8" plate: the 1.0" spline cutout is >= 2x thickness (0.75), so the
    # guidelines leave it; the 0.5" hole is under the cap and grows (Grande).
    assert stats["failed"] == [] and stats["holes"] == 1
    assert dxa.measure_dxf(str(dest))["profile_size"] == pytest.approx(
        (10.0, 4.0), abs=1e-9)
