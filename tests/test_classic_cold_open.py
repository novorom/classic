import json
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from core.providers.gemini_provider import GeminiStoryProvider


class ClassicColdOpenTests(unittest.TestCase):
    def generate(self, topic, hook):
        config = SimpleNamespace(
            story=SimpleNamespace(scene_count=8), gemini_api_keys=["unit-test"],
            gemini=SimpleNamespace(model="unit-test", max_retries=1, temperature=0.1),
        )
        provider = GeminiStoryProvider(config, logging.getLogger(__name__))
        provider.genai = Mock()
        provider.types = Mock()
        client = provider.genai.Client.return_value
        payload = {
            "hook": hook,
            "scenes": [
                {"text": "El estudiante esconde el arma.", "image_prompt": "dark room"},
                {"text": "La ciudad sigue con su vida.", "image_prompt": "city"},
                {"text": "Una visita vuelve más urgente la decisión.", "image_prompt": "door"},
                {"text": "El estudiante escucha antes de responder.", "image_prompt": "window"},
                {"text": "Las consecuencias lo obligan a mirar atrás.", "image_prompt": "road"},
                {"text": "La culpa empieza a perseguirlo.", "image_prompt": "street"},
                {"text": "Sonia lo anima a confesar.", "image_prompt": "candle"},
                {"text": "La condena lo lleva a Siberia.", "image_prompt": "snow"},
            ],
        }
        client.models.generate_content.return_value.text = json.dumps(payload)
        story = provider.generate_story(topic)
        return story, client.models.generate_content.call_args.kwargs["contents"]

    def test_story_opens_with_specific_action_from_model(self):
        story, prompt = self.generate("Crimen y castigo de Fiódor Dostoyevski",
                                      "Raskólnikov levanta el hacha para poner a prueba su teoría.")
        self.assertIn("first spoken sentence", prompt)
        self.assertIn("6–12 Spanish words", prompt)
        self.assertIn("verifiable image, idea or fact", prompt)
        self.assertEqual(story.narration_lines()[0], story.hook)
        self.assertTrue(story.hook.startswith("Raskólnikov levanta"))
        self.assertLessEqual(len(story.hook.split()), 12)

    def test_blank_or_duplicate_hook_falls_back_to_title_without_fake_claim(self):
        for hook in ("  ", None, "El estudiante esconde el arma."):
            with self.subTest(hook=hook):
                story, _ = self.generate("Crimen y castigo de Fiódor Dostoyevski", hook)
                self.assertEqual(story.hook, "Una lectura de «Crimen y castigo».")
