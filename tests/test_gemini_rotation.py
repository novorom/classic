from core.config import ProjectConfig
from core.providers.gemini_provider import GeminiStoryProvider


class _FakeResponse:
    def __init__(self, text: str):
        self.text = text


class _FailingClient:
    def __init__(self, failures: int, payload: str):
        self.failures = failures
        self.payload = payload
        self.calls = 0

    class models:
        pass


def test_gemini_key_rotation(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY_1", "one")
    monkeypatch.setenv("GEMINI_API_KEY_2", "two")
    monkeypatch.setenv("GEMINI_API_KEY_3", "three")

    config = ProjectConfig.load("settings.yaml")
    provider = GeminiStoryProvider(config, __import__("logging").getLogger("test"))

    attempts = []

    class FakeModels:
        def __init__(self, client):
            self.client = client

        def generate_content(self, **kwargs):
            attempts.append(self.client.api_key)
            if self.client.api_key == "one":
                raise RuntimeError("quota")
            from json import dumps
            count = config.story.scene_count
            if len(attempts) == config.gemini.max_retries + 1:
                count -= 2  # Reproduce production: a plausible but incomplete response.
            return _FakeResponse(dumps({
                "title": "Guerra y paz", "topic": "Guerra y paz", "hook": "Una familia",
                "scenes": [{"index": n, "text": f"Escena {n}", "image_prompt": "Book illustration"}
                           for n in range(1, count + 1)],
                "ending_question": "¿Qué opinas?",
            }))


    class FakeClient:
        def __init__(self, api_key):
            self.api_key = api_key
            self.models = FakeModels(self)

    monkeypatch.setattr(provider.genai, "Client", FakeClient)

    story = provider.generate_story("Guerra y paz")

    assert story.topic == "Guerra y paz"
    assert attempts == ["one"] * config.gemini.max_retries + ["two", "two"]
    assert len(story.scenes) == config.story.scene_count
