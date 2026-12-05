from __future__ import annotations

import logging
import shutil
import wave

import pytest
from PIL import Image, ImageDraw

from core.config import ProjectConfig
from core.engines.camera_engine import CameraEngine
from core.engines.video_engine import VideoEngine
from core.models.assets import SceneAssets
from core.utils.image import is_usable_illustration


def test_rejects_plain_frames():
    assert not is_usable_illustration(Image.new("RGB", (72, 128), (12, 14, 16)))
    assert not is_usable_illustration(Image.new("RGB", (72, 128), (245, 245, 245)))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is required")
def test_checks_every_segment_of_encoded_mp4(tmp_path):
    config = ProjectConfig(root=tmp_path)
    config.video.width, config.video.height = 144, 256
    config.video.fps = 12
    config.video.preset = "ultrafast"
    logger = logging.getLogger("test-render-slides")
    audio = tmp_path / "voice.wav"
    with wave.open(str(audio), "wb") as w:
        w.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
        w.writeframes(bytes(44100))
    assets = []
    for i, shade in enumerate(("#a93d28", "#184f80", "#3c921d")):
        path = tmp_path / f"scene_{i}.jpg"
        image = Image.new("RGB", config.video.size, shade)
        ImageDraw.Draw(image).ellipse((20, 40, 100, 160), fill="#e5dfc4")
        assert is_usable_illustration(image)
        image.save(path)
        assets.append(SceneAssets(index=i, text=f"slide {i}", image_path=path,
                                  subtitle_image_path=path, audio_path=audio, duration=1,
                                  whisper_path=None, accent_path=None,
                                  stinger_path=None, ambient_path=None))
    engine = VideoEngine(config, CameraEngine(), logger)
    path, starts, ends = engine.render(assets, tmp_path / "video.mp4")
    assert path.is_file()
    assert starts == [0, 1, 2]
    assert ends == [1, 2, 3]
    with pytest.raises(ValueError, match="Missing"):
        engine.render(assets[:1] + assets[2:], tmp_path / "broken.mp4")
    assert not (tmp_path / "broken.mp4").exists()
