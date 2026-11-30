import numpy as np
import pytest

from pancakebot.design import font, shapes
from pancakebot.design.compose import compose
from pancakebot.design.spec import DesignSpec, IconSpec, classify
from pancakebot.learning.training import ensure_sample_logos


def inside(design, R_extra=0.0):
    c = np.asarray(design.center_mm)
    pts = np.vstack([s.pts for s in design.all_strokes()])
    return np.linalg.norm(pts - c, axis=1).max() <= design.diameter_mm / 2 + R_extra


def test_every_glyph_renders():
    for ch in font.GLYPHS:
        polys = font.render_line(ch, 1.5)
        assert polys and all(np.isfinite(p).all() for p in polys), ch
    assert font.normalize_text("Hi <3 bob!") == "HI ♥ BOB!"


def test_professor_example_layout(cfg):
    d, warnings = compose(DesignSpec(text_lines=["HAPPY", "BIRTHDAY", "BOB"],
                                     icons=[IconSpec(name="cake", position="top", size="small")]), cfg)
    assert not warnings
    assert [l.shade for l in d.layers] == ["dark", "medium", "light"]
    assert {s.cls for s in d.layers[0].strokes} == {"text", "shape"}
    assert inside(d)


def test_long_text_warns(cfg):
    _, warnings = compose(DesignSpec(text_lines=["SUPERCALIFRAGILISTIC"], diameter_mm=100), cfg)
    assert warnings


@pytest.mark.parametrize("name", shapes.NAMES)
def test_shapes_compose_and_fit(cfg, name):
    d, _ = compose(DesignSpec(icons=[IconSpec(name=name, size="large")]), cfg)
    assert d.layers[0].strokes and inside(d)


@pytest.mark.parametrize("pshape", ["heart", "star", "none"])
def test_pancake_shapes(cfg, pshape):
    d, _ = compose(DesignSpec(text_lines=["HI"], pancake_shape=pshape), cfg)
    assert (pshape == "none") == (not any(l.shade == "light" for l in d.layers))


def test_logo_tracing(cfg):
    ids = ensure_sample_logos()
    for i in ids:
        d, _ = compose(DesignSpec(image_id=i), cfg)
        assert d.category == "logo" and any(s.cls == "logo" for s in d.all_strokes()) and inside(d)


def test_validation_drops_unknown_things():
    s = DesignSpec(icons=[IconSpec(name="dragon")], pancake_shape="trapezoid",
                   text_lines=["A", "B", "C", "D", "E"]).validated()
    assert s.icons == [] and s.pancake_shape == "circle" and len(s.text_lines) == 4
    assert classify(DesignSpec(text_lines=["X"], icons=[IconSpec(name="star")])) == "mixed"


def test_size_clamped(cfg):
    d, w = compose(DesignSpec(text_lines=["HI"], diameter_mm=400), cfg)
    assert d.diameter_mm == cfg.max_diameter_mm and w
