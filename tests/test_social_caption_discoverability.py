from __future__ import annotations

import logging
from types import SimpleNamespace

from core.engines.publishing_engine import PublishingEngine
from core.models.story import SocialMetadata, Story


def _story(**changes):
    values = dict(
        title="Corazón de perro: el hombre nuevo de Bulgákov #shorts",
        topic="Corazón de perro de Mijaíl Bulgákov",
        book_title="Corazón de perro",
        author="Mijaíl Bulgákov",
        hook="Un clásico de la literatura rusa.",
        scenes=[],
        ending_question="¿Lo leerías?",
        social=SocialMetadata(
            youtube_title="Corazón de perro #shorts",
            youtube_description="Descripción original.",
            instagram_caption="Texto genérico original.",
            tiktok_caption="Más texto genérico.",
            hashtags=["#tolstoi", "#dostoyevski", "#bulgakov", "#fyp"],
        ),
    )
    return Story(**(values | changes))


def _write(tmp_path, story):
    config = SimpleNamespace(paths=SimpleNamespace(output=tmp_path))
    return PublishingEngine(config, logging.getLogger(__name__)).write_social_files(story)


def test_platforms_use_work_author_and_relevant_distinct_tags(tmp_path):
    files = _write(tmp_path, _story())
    instagram = files["instagram"].read_text(encoding="utf-8")
    tiktok = files["tiktok"].read_text(encoding="utf-8")
    for caption in (instagram, tiktok):
        assert caption.startswith("Corazón de perro, de Mijaíl Bulgákov\n")
        assert "El hombre nuevo de Bulgákov." in caption
        assert "#CorazonDePerro #Bulgakov #LiteraturaRusa" in caption
        tags = caption.splitlines()[-1].split()
        assert len(tags) == len({t.casefold() for t in tags}) == 5
        assert not {"#tolstoi", "#dostoyevski", "#fyp", "#shorts"} & set(tags)
    assert "#ClasicosLiterarios" in instagram
    assert "#BookTokEnEspanol" in tiktok


def test_youtube_uses_credits_then_episode_angle_and_ignores_old_tag_cloud(tmp_path):
    files = _write(tmp_path, _story())
    y = files["youtube"].read_text(encoding="utf-8")
    # Match the existing uploader workflow's head -1 / tail -n +2 split.
    title, description = y.split("\n", 1)
    assert title == "Corazón de perro, de Mijaíl Bulgákov | El hombre nuevo"
    assert description.strip().startswith("Corazón de perro, de Mijaíl Bulgákov: literatura rusa en español")
    assert description.endswith("#CorazonDePerro #Bulgakov #LiteraturaRusa\n")
    assert not any(tag in y for tag in ("#tolstoi", "#dostoyevski", "#fyp", "#shorts"))
    assert "Descripción original" not in y
    assert files["hashtags"].read_bytes() == b"#tolstoi #dostoyevski #bulgakov #fyp\n"


def test_youtube_strips_invalid_characters_and_respects_title_limit(tmp_path):
    work = "Novela en español " * 12 + " <sin símbolos>"
    y = _write(tmp_path, _story(book_title=work))["youtube"].read_text(encoding="utf-8")
    title, description = y.split("\n", 1)
    assert len(title) <= 100
    assert title.endswith(", de Mijaíl Bulgákov")
    assert "<" not in y and ">" not in y
    assert len(description) < 5000


def test_legacy_story_uses_topic_credits_without_generic_plot_claim(tmp_path):
    s = _story(
        title="El maestro y Margarita de Mijaíl Bulgákov",
        topic="El maestro y Margarita de Mijaíl Bulgákov",
        book_title="",
        author="",
        hook="El secreto que nadie te ha contado.",
    )
    files = _write(tmp_path, s)
    instagram = files["instagram"].read_text(encoding="utf-8")
    assert instagram.startswith("El maestro y Margarita, de Mijaíl Bulgákov\n")
    assert "El secreto" not in instagram
    assert "#ElMaestroYMargarita" in instagram
