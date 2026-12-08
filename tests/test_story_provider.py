from core.config import ProjectConfig
from core.providers.gemini_provider import GeminiStoryProvider
from core.utils.logging import configure_logging


def test_fallback_story_is_valid(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    config = ProjectConfig.load("settings.yaml")
    logger = configure_logging(config)
    provider = GeminiStoryProvider(config, logger)

    story = provider.generate_story("Crimen y castigo de Fiódor Dostoyevski")

    assert story.topic == "Crimen y castigo de Fiódor Dostoyevski"
    assert len(story.scenes) >= 4
    assert story.social.youtube_title
    assert story.ending_question.endswith("?")
    assert story.narration_lines()[-1] == story.ending_question


def test_onegin_fallback_matches_work(monkeypatch):
    import pytest
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    config = ProjectConfig.load("settings.yaml")
    provider = GeminiStoryProvider(config, configure_logging(config))
    provider.genai = None
    story = provider.generate_story("Eugenio Oneguin de Aleksandr Pushkin")
    assert [scene.index for scene in story.scenes] == list(range(1, config.story.scene_count + 1))
    assert "Tatiana" in " ".join(story.narration_lines())
    assert "Raskólnikov" not in " ".join(story.narration_lines())
    with pytest.raises(ValueError, match="matching curated fallback"):
        provider.generate_story("Guerra y paz de Lev Tolstói")
