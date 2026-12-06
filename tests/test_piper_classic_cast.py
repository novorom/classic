from pathlib import Path

from core.providers.piper_provider import _scene_voice


def test_three_voice_cast_in_full_episode():
    voices = [_scene_voice(Path(f"scene_{index:02}.mp3"))[2:] for index in range(1, 11)]
    assert [name for _, name in voices] == [
        "sharvard-female", "davefx", "davefx", "davefx", "sharvard-male",
        "sharvard-male", "sharvard-male", "davefx", "davefx", "sharvard-female",
    ]
    assert [speaker for speaker, _ in voices].count(1) == 2
    assert [speaker for speaker, _ in voices].count(0) == 3


def test_standalone_reading_keeps_original_narrator():
    assert _scene_voice(Path("sample.wav"))[2:] == (None, "davefx")
