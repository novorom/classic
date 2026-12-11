import logging

import numpy as np
from PIL import Image, ImageDraw

from core.config import ProjectConfig
from core.engines import subtitle_engine


def test_grade_preserves_extreme_tones_and_gently_enriches_color():
    ramp = Image.new("RGB", (256, 1))
    ramp.putdata([(x, x, x) for x in range(256)])
    graded = subtitle_engine._grade_illustration(ramp)
    values = np.asarray(graded)[0, :, 0].astype(int)
    assert graded.size == ramp.size
    assert np.all(np.diff(values) >= 0)
    assert values[8] == 8 and values[242] == 242
    sample = Image.new("RGB", (64, 64), (130, 90, 60))
    result = np.asarray(subtitle_engine._grade_illustration(sample))
    assert 70 < int(np.ptp(result[32, 32])) < 90


def test_grade_precedes_legend_and_does_not_reuse_old_cache(tmp_path, monkeypatch):
    cfg = ProjectConfig(root=tmp_path)
    cfg.video.width, cfg.video.height = 432, 768
    engine = subtitle_engine.SubtitleEngine(cfg, logging.getLogger("test-lit-grade"))
    art = Image.new("RGB", cfg.video.size, (85, 50, 25))
    ImageDraw.Draw(art).ellipse((20, 40, 260, 440), fill=(184, 142, 80))
    source = tmp_path / "source.png"
    art.save(source)
    raw_save = Image.Image.save
    rendered = []

    def inspect_save(im, out, **kw):
        rendered.append(np.asarray(im.copy()).astype(int))
        raw_save(im, out, **kw)

    monkeypatch.setattr(Image.Image, "save", inspect_save)
    with monkeypatch.context() as legacy:
        legacy.setattr(subtitle_engine, "_GRADE_VERSION", "v2")
        legacy.setattr(subtitle_engine, "_grade_illustration", lambda image: image)
        previous = engine.burn(source, "Un secreto que nadie recuerda", 2)
    current = engine.burn(source, "Un secreto que nadie recuerda", 2)
    assert previous != current and current == engine.burn(source, "Un secreto que nadie recuerda", 2)
    assert current.is_file() and len(rendered) == 2
    before, after = rendered
    assert 0.1 < np.abs(before - after).mean() < 10
    glyph_color = Image.new("RGB", (1, 1), cfg.subtitles.text_color).getpixel((0, 0))
    caption = (slice(480, 690), slice(30, 380))
    glyph_mask = (before[caption] == glyph_color).all(axis=-1)
    assert glyph_mask.sum() > 100
    assert np.array_equal(before[caption][glyph_mask], after[caption][glyph_mask])
