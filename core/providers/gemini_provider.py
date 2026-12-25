from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from core.creative_trial import enabled, lens, prepare_trial, TrialReview
from core.prompts.story import creative_prompt, STORY_V2_SYSTEM
import random
import time
from typing import Any

from core.config import ProjectConfig
from core.models.story import SocialMetadata, Story, StoryScene
from core.prompts.story import STORY_SYSTEM_PROMPT, STORY_USER_PROMPT
from core.providers.base import StoryProvider


class GeminiStoryProvider(StoryProvider):
    def __init__(self, config: ProjectConfig, logger: logging.Logger):
        self.config = config
        self.logger = logger
        self.types = None
        self.genai = None
        try:
            from google import genai
            from google.genai import types

            self.genai = genai
            self.types = types
        except Exception as exc:
            self.logger.warning("google-genai is unavailable. Using fallback story: %s", exc)

    def generate_story(self, topic: str | None = None) -> Story:
        topic = topic or random.choice(self.config.story.topics)
        api_keys = self.config.gemini_api_keys
        if not self.genai or not api_keys:
            if enabled("story") or os.getenv("CLASSIC_STORY_MODEL","").strip():
                raise RuntimeError("Comparison needs configured SDK and credentials; no fallback scored")
            self.logger.warning("GEMINI_API_KEY is missing. Using local fallback story.")
            return self._fallback_story(topic)

        prompt = STORY_USER_PROMPT.format(
            topic=topic,
            scene_count=self.config.story.scene_count,
        )
        v2 = enabled("story")
        if v2:
            prompt = creative_prompt(topic,self.config.story.scene_count,lens(topic))
        requested_model = self.config.gemini.model
        override = os.getenv("CLASSIC_STORY_MODEL","").strip()
        if override:
            if override not in {"gemini-3.5-flash-lite","gemini-3.8-flash"}:
                raise ValueError("Unapproved experiment model; check configuration")
            requested_model = override
        # A model comparison must not silently multiply costs across keys or retries.
        keys = api_keys[:1] if (v2 or override) else api_keys
        retries = 1 if (v2 or override) else self.config.gemini.max_retries
        last_error: Exception | None = None
        for key_index, api_key in enumerate(keys, start=1):
            try:
                client = self.genai.Client(api_key=api_key)
            except Exception as exc:
                last_error = exc
                self.logger.warning("Gemini client init failed for key %s: %s", key_index, exc)
                continue

            for attempt in range(1, retries + 1):
                try:
                    response = client.models.generate_content(
                        model=requested_model,
                        contents=prompt if attempt == 1 else (
                            prompt + f"\nLa respuesta debe tener exactamente {self.config.story.scene_count} "
                            "objetos en scenes. El gancho y la pregunta final van aparte."
                        ),
                        config=self.types.GenerateContentConfig(
                            system_instruction=STORY_V2_SYSTEM if v2 else STORY_SYSTEM_PROMPT,
                            temperature=self.config.gemini.temperature,
                            response_mime_type="application/json",
                        ),
                    )
                    version = getattr(response, "model_version", None)
                    if not isinstance(version,str) or not re.fullmatch(r"[a-zA-Z0-9._:/-]{1,120}",version): version="unknown"
                    usage=getattr(response,"usage_metadata",None)
                    counts=[getattr(usage,k,None) for k in ("prompt_token_count","candidates_token_count","thoughts_token_count")]
                    self.logger.info("Gemini requested=%s served=%s input=%s output=%s thinking=%s",
                                     requested_model,version,*[v if type(v) is int else "unknown" for v in counts])
                    payload = self._json_from_text(response.text or "")
                    story = self._coerce_story(payload, topic)
                    return prepare_trial(story) if v2 else story
                except TrialReview:
                    raise  # Editorial trial failed: no extra charge, no automatic re-generation.
                except Exception as exc:
                    last_error = exc
                    self.logger.warning(
                        "Gemini key %s attempt %s failed: %s",
                        key_index,
                        attempt,
                        exc,
                    )
                    if attempt < retries:
                        # 503 is serving capacity, not a bad key or exhausted quota.
                        # Give the same model a bounded chance to recover before falling back.
                        code = getattr(exc, "code", None)
                        status = getattr(exc, "status", None)
                        if code == 503 or status == "UNAVAILABLE":
                            time.sleep(min(20.0, 5.0 * 2 ** (attempt - 1)) + random.uniform(0, 1))
                        else:
                            time.sleep(1.5 * attempt)

        if override or v2:
            raise RuntimeError("Trial did not produce an accepted script; no fallback scored or posted") from None
        self.logger.error("Gemini failed after retries: %s", last_error)
        return self._fallback_story(topic)

    def _json_from_text(self, text: str) -> dict[str, Any]:
        text = text.strip()
        if text.startswith("```json"):
            text = text[7:]
        if text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start == -1 or end == -1:
                raise
            return json.loads(text[start : end + 1])

    def _coerce_story(self, payload: dict[str, Any], topic: str) -> Story:
        payload.setdefault("topic", topic)
        payload.setdefault("title", topic)
        payload["hook"] = " ".join(str(payload.get("hook") or "").split()) or self._generate_alternative_hook(topic)
        work, author = self._split_topic(topic)
        payload["book_title"] = str(payload.get("book_title") or "").strip() or work
        payload["author"] = str(payload.get("author") or "").strip() or author
        payload["ending_question"] = self._normalize_ending_question(
            str(payload.get("ending_question") or ""),
            topic,
        )
        payload.setdefault("social", {})
        payload["social"] = self._social_defaults(payload["social"], payload["title"])

        scenes = payload.get("scenes") or []
        fixed_scenes = []
        for index, scene in enumerate(scenes[: self.config.story.scene_count], start=1):
            fixed_scenes.append(
                {
                    "index": index,
                    "text": str(scene.get("text") or scene.get("text_es") or "").strip(),
                    "image_prompt": str(scene.get("image_prompt") or "").strip(),
                }
            )
        payload["scenes"] = [scene for scene in fixed_scenes if scene["text"]]

        story = Story.model_validate(payload)
        expected = list(range(1, self.config.story.scene_count + 1))
        if [scene.index for scene in story.scenes] != expected:
            raise ValueError(f"Expected {len(expected)} complete story scenes, got {len(story.scenes)}")

        # Ensure hook is different from first scene text
        if story.scenes:
            hook_text = story.hook.strip().lower()
            first_scene_text = story.scenes[0].text.strip().lower()
            # Check if hook contains scene text or vice versa
            if hook_text == first_scene_text or hook_text in first_scene_text or first_scene_text in hook_text:
                self.logger.warning("Hook is too similar to first scene text, fixing...")
                # Generate a completely different hook
                story.hook = self._generate_alternative_hook(topic)

        # Ensure ending question is different from last scene text
        if story.scenes:
            ending_text = story.ending_question.strip().lower()
            last_scene_text = story.scenes[-1].text.strip().lower()
            # Check if ending contains scene text or vice versa
            if ending_text == last_scene_text or ending_text in last_scene_text or last_scene_text in ending_text:
                self.logger.warning("Ending question is too similar to last scene text, fixing...")
                story.ending_question = self._viral_question(topic)

        return story

    def _split_topic(self, topic: str) -> tuple[str, str]:
        work, _, author = topic.strip().rpartition(" de ")
        if work:
            return work.strip(), author.strip()
        return topic.strip(), ""

    def _normalize_ending_question(self, text: str, topic: str) -> str:
        candidate = text.strip()
        if candidate.endswith("?"):
            return candidate
        return self._viral_question(topic)

    def _viral_question(self, topic: str) -> str:
        templates = [
            "¿Ya lo habías leído? Cuéntamelo en los comentarios.",
            "¿Crees que el fin justifica los medios?",
            "¿Qué clásico ruso quieres que cuente después?",
            "¿Te atreverías a leerlo entero?",
        ]
        digest = hashlib.sha256(topic.encode("utf-8")).digest()
        return templates[digest[0] % len(templates)]

    def _generate_alternative_hook(self, topic: str) -> str:
        """Safe fallback: identify the work rather than invent a hook."""
        work, _ = self._split_topic(topic)
        return f"Una lectura de «{work}»."

    def _social_defaults(self, social: dict[str, Any], title: str) -> dict[str, Any]:
        # Enhanced YouTube description with structure and CTA
        youtube_description = social.get("youtube_description") or f"""
📚 {title}

En este video descubrirás los secretos de este clásico de la literatura rusa.

🎯 Lo que encontrarás:
✅ La trama principal
✅ Curiosidades sobre el autor
✅ Por qué este libro es un clásico

📖 Si te gusta la literatura rusa, suscríbete al canal:
@ClasicosEnCorto

🔔 Activa la campanita para no perderte ningún video

 Más videos de literatura rusa:
#literaturarusa #clasicos #libros #educacion #cultura

---
Este video es para fines educativos. Todos los derechos reservados a sus respectivos autores.
"""

        return {
            "youtube_title": social.get("youtube_title") or title[:58],
            "youtube_description": youtube_description.strip(),
            "instagram_caption": social.get("instagram_caption")
            or f"{title}. ¿Qué opinas tú? 📚",
            "tiktok_caption": social.get("tiktok_caption")
            or f"{title}. ¿Lo leerías? 📖",
            "hashtags": social.get("hashtags")
            or [
                "#literaturarusa",
                "#dostoyevski",
                "#tolstoi",
                "#bulgakov",
                "#clasicosliterarios",
                "#resumendelibros",
                "#analisisliterario",
                "#librosrusos",
                "#literaturaclasica",
                "#educacion",
                "#culturarusa",
                "#historiadelaliteratura",
                "#psicologiaenliteratura",
                "#filosofiarusa",
                "#booktok",
                "#lectura",
                "#shorts",
                "#reels",
                "#tiktok",
            ],
        }

    def _fallback_story(self, topic: str) -> Story:
        work, author = self._split_topic(topic)
        if work.casefold() == "eugenio oneguin" and author.casefold() == "aleksandr pushkin":
            return self._onegin_fallback(topic, work, author)
        if work.casefold() == "brezo" and author.casefold() == "gueorgui ivánov":
            return self._brezo_fallback(topic, work, author)
        if work.casefold() != "crimen y castigo" or author.casefold() != "fiódor dostoyevski":
            raise ValueError("No complete generated story or matching curated fallback for the selected work")
        scenes = [
            ("Petersburgo, calles frías y una idea prohibida.", "cold streets of 19th century Saint Petersburg at dusk, lonely student"),
            ("Un estudiante cree que hay hombres extraordinarios.", "pensive young man in a shabby room, candlelight, oil painting mood"),
            ("Decide cometer un crimen para probar su teoría.", "dark staircase in an old Russian building, tense atmosphere"),
            ("Pero la culpa lo persigue día y noche.", "haunted man walking through a snowy street, dramatic shadows"),
            ("El autor casi es fusilado años antes de escribirlo.", "firing squad scene in imperial Russia, dramatic historical painting"),
            ("Escribía a contrarreloj para pagar sus deudas.", "writer at a wooden desk with ink and papers, night, candle"),
            ("El verdadero castigo no fue la cárcel.", "prisoner looking through a small window, cold light, melancholy"),
            ("Fue su propia conciencia la que no lo dejó dormir.", "close-up of a tormented face, chiaroscuro lighting, classic portrait"),
        ]
        social = SocialMetadata(
            youtube_title=f"El oscuro secreto detrás de {topic}"[:58],
            youtube_description=f"""📚 {topic}

En este video descubrirás los secretos de este clásico de la literatura rusa.

🎯 Lo que encontrarás:
✅ La trama principal
✅ Curiosidades sobre el autor
✅ Por qué este libro es un clásico

📖 Si te gusta la literatura rusa, suscríbete al canal:
@ClasicosEnCorto

🔔 Activa la campanita para no perderte ningún video

 Más videos de literatura rusa:
#literaturarusa #clasicos #libros #educacion #cultura

---
Este video es para fines educativos. Todos los derechos reservados a sus respectivos autores.""",
            instagram_caption=f"{topic}. ¿El fin justifica los medios? 📚",
            tiktok_caption=f"{topic}. La historia detrás del clásico. ¿Lo leerías? 📖",
            hashtags=[
                "#literaturarusa",
                "#dostoyevski",
                "#tolstoi",
                "#bulgakov",
                "#clasicosliterarios",
                "#resumendelibros",
                "#analisisliterario",
                "#librosrusos",
                "#literaturaclasica",
                "#educacion",
                "#culturarusa",
                "#historiadelaliteratura",
                "#psicologiaenliteratura",
                "#filosofiarusa",
                "#booktok",
                "#lectura",
                "#shorts",
                "#reels",
            ],
        )
        work, author = self._split_topic(topic)
        return Story(
            title=topic,
            topic=topic,
            book_title=work,
            author=author,
            hook=(
                "Raskólnikov mata para probar su teoría. La culpa lo desarma."
                if work.casefold() == "crimen y castigo"
                else self._generate_alternative_hook(topic)
            ),
            scenes=[
                StoryScene(index=i, text=text, image_prompt=f"{prompt}, vertical 9:16, no text")
                for i, (text, prompt) in enumerate(scenes[: self.config.story.scene_count], start=1)
            ],
            ending_question="¿Crees que el fin justifica los medios?",
            social=social,
        )

    def _onegin_fallback(self, topic: str, work: str, author: str) -> Story:
        plan = [
            ("Harto de la vida social, Oneguin hereda una finca y se instala en el campo.", "young Russian nobleman arriving at a country estate"),
            ("Allí entabla amistad con Lenski, un poeta enamorado de Olga Lárina.", "two young noblemen conversing in a provincial garden"),
            ("Tatiana, hermana de Olga, se enamora de Oneguin y le confiesa lo que siente en una carta.", "young woman writing a letter by candlelight"),
            ("Oneguin la rechaza. Dice que no está hecho para el matrimonio.", "young man and young woman speaking in a shaded orchard"),
            ("En la fiesta de Tatiana, Oneguin se dedica a bailar con Olga para irritar a Lenski.", "provincial ballroom dance, jealous young poet in the background"),
            ("Lenski lo reta a un duelo. Oneguin acepta y su amigo muere.", "snowy clearing at dawn and two distant figures, somber atmosphere"),
            ("Años después, Oneguin se reencuentra con Tatiana en San Petersburgo. Ella ya está casada.", "elegant Saint Petersburg ballroom, adults meeting unexpectedly"),
            ("Ahora es él quien le declara su amor. Tatiana admite que aún lo ama, pero decide seguir fiel a su marido.", "a dignified woman walking away from a distraught nobleman"),
        ]
        count = self.config.story.scene_count
        if not 1 <= count <= len(plan):
            raise ValueError("Curated Onegin story does not cover the configured scene count")
        return Story(
            title="Eugenio Oneguin: la carta que llegó demasiado pronto",
            topic=topic, book_title=work, author=author,
            hook="Primero la rechazó. Cuando quiso recuperarla, ya era demasiado tarde.",
            scenes=[StoryScene(index=i, text=text, image_prompt=f"{image}, 1820s Russia, vertical 9:16, no text")
                    for i, (text, image) in enumerate(plan[:count], start=1)],
            ending_question="¿Qué habría cambiado si Oneguin hubiese respondido de otra manera?",
            social=SocialMetadata(
                youtube_title="Eugenio Oneguin: la carta que llegó demasiado pronto",
                youtube_description="Eugenio Oneguin, la novela en verso de Aleksandr Pushkin: la carta de Tatiana y un reencuentro que llega tarde.",
                instagram_caption="Eugenio Oneguin, de Aleksandr Pushkin: una carta, un duelo y un amor a destiempo.",
                tiktok_caption="Tatiana escribió primero. Oneguin entendió demasiado tarde. Eugenio Oneguin, de Aleksandr Pushkin.",
                hashtags=["#EugenioOneguin", "#Pushkin", "#LiteraturaRusa"],
            ),
        )

    def _brezo_fallback(self, topic: str, work: str, author: str) -> Story:
        # Original commentary, not a translation of the verse. Source: G. Ivanov,
        # Veresk. Vtoraya kniga stikhov, Altsiona (1916), "Актёрка", pp. 93–94.
        plan = [
            ("En 1916 Ivanov publicó Brezo, un libro de poemas.", "antique Russian poetry volume by a dark theatre window"),
            ("En uno de ellos, una actriz se despide sobre un escenario al aire libre.", "actress on an open air stage against a dusky sky"),
            ("El viento de primavera enfría la escena mientras ella se suelta la trenza.", "actress undoing her braid as a spring breeze lifts the curtain"),
            ("Finge morir. El público aplaude sin demasiado entusiasmo.", "distant seated audience offering subdued applause, actress out of frame"),
            ("Cae el telón. En la oscuridad, la actriz se levanta.", "fallen theatre curtain, actress rising in dim backstage light"),
            ("El ruido de una copa volcada devuelve la escena a la vida cotidiana.", "a tipped glass catching faint light on the stage floor"),
            ("Sube una escalera que cruje. En casa, su madre la espera con té.", "wooden stairs leading to a room with a teapot and a waiting mother"),
            ("Ese contraste desarma el drama: en el teatro muere, pero después toca cenar.", "ordinary supper table with a warm lamp, theatre cloak on a chair"),
        ]
        if self.config.story.scene_count != len(plan):
            raise ValueError("Curated Brezo story requires exactly eight scenes")
        return Story(
            title="Brezo: una muerte teatral y una taza de té",
            topic=topic, book_title=work, author=author,
            hook="¿Qué hace una actriz después de morir en escena? Vuelve a casa a cenar.",
            scenes=[
                StoryScene(index=i, text=text, image_prompt=f"{image}, Russia 1910s, vertical 9:16, no text")
                for i, (text, image) in enumerate(plan, start=1)
            ],
            ending_question="¿Qué detalle del poema te parece más irónico?",
            social=SocialMetadata(
                youtube_title="Brezo de Gueorgui Ivánov: la muerte en escena",
                youtube_description="Brezo (1916), de Gueorgui Ivánov: una lectura de «La actriz», el poema en que el drama del escenario termina en una escena doméstica.",
                instagram_caption="En Brezo, de Gueorgui Ivánov, una actriz muere en escena. Después, su madre la espera con té.",
                tiktok_caption="Muere en escena y vuelve a casa a cenar. Así cambia el tono en Brezo, de Gueorgui Ivánov.",
                hashtags=["#GueorguiIvanov", "#PoesiaRusa", "#LiteraturaRusa"],
            ),
        )
