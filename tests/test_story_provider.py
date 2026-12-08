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


def test_brezo_uses_verified_reserve_after_bounded_overload(monkeypatch):
    from types import SimpleNamespace
    import core.providers.gemini_provider as module

    config = ProjectConfig.load("settings.yaml", load_env=False)
    for name in config.gemini.api_key_envs:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    provider = GeminiStoryProvider(config, configure_logging(config))
    calls = []
    sleeps = []

    class ServiceUnavailable(Exception):
        code = 503
        status = "UNAVAILABLE"

    def overload(**kwargs):
        calls.append(kwargs["model"])
        raise ServiceUnavailable

    provider.genai = SimpleNamespace(
        Client=lambda **_: SimpleNamespace(models=SimpleNamespace(generate_content=overload))
    )
    provider.types = SimpleNamespace(GenerateContentConfig=lambda **kwargs: kwargs)
    monkeypatch.setattr(module.random, "uniform", lambda *_: 0.0)
    monkeypatch.setattr(module.time, "sleep", sleeps.append)

    topic = "Brezo de Gueorgui Ivánov"
    story = provider.generate_story(topic)

    assert calls == [config.gemini.model] * config.gemini.max_retries
    assert sleeps == [5.0, 10.0]
    assert story.topic == topic
    assert (story.book_title, story.author) == ("Brezo", "Gueorgui Ivánov")
    assert [s.index for s in story.scenes] == list(range(1, 9))
    assert "telón" in " ".join(story.narration_lines())
    assert "Tatiana" not in " ".join(story.narration_lines())
