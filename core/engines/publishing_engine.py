from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path

from core.config import ProjectConfig
from core.models.assets import RenderResult
from core.models.story import Story


def _caption_line(value: str) -> str:
    """Keep author/work text readable and keep tags in their own block."""
    return " ".join(re.sub(r"(?<!\w)#[\w]+", "", value).split()).strip(" .")


def _hashtag(value: str) -> str:
    unaccented = "".join(
        char for char in unicodedata.normalize("NFKD", value) if not unicodedata.combining(char)
    )
    words = re.findall(r"[^\W_]+", unaccented)
    compact = "".join(word[:1].upper() + word[1:] for word in words)
    return f"#{compact}" if 2 <= len(compact) <= 48 and not compact.isdecimal() else ""


def _discovery_caption(story: Story, *, tiktok: bool) -> str:
    raw_work, raw_author = story.book_credits()
    work = _caption_line(raw_work) or _caption_line(story.title) or "Un clásico ruso"
    author = _caption_line(raw_author)
    header = f"{work}, de {author}" if author else work

    # Only use a subtitle attached to the same explicit work; generic model/fallback
    # captions, scene teasers and unverified plot claims aren't copied across.
    prefix, _, subtitle = _caption_line(story.title).partition(":")
    angle = subtitle.strip() if prefix.casefold() == work.casefold() else ""
    format_line = "Literatura rusa en español."
    if angle and len(angle) <= 100:
        format_line = f"{angle[:1].upper() + angle[1:]}. {format_line}"

    surname = author.split()[-1] if author else ""
    discovery = "#BookTokEnEspanol" if tiktok else "#ClasicosLiterarios"
    tags = [_hashtag(work), _hashtag(surname), "#LiteraturaRusa", discovery, "#ClasicosEnCorto"]
    unique: dict[str, str] = {}
    for tag in tags:
        if tag:
            unique.setdefault(tag.casefold(), tag)
    cta = "¿Ya lo leíste?" if tiktok else "¿Qué clásico ruso leerías después?"
    return f"{header}\n\n{format_line} {cta}\n\n{' '.join(unique.values())}\n"


class PublishingEngine:
    def __init__(self, config: ProjectConfig, logger: logging.Logger):
        self.config = config
        self.logger = logger

    def write_story(self, story: Story) -> Path:
        path = self.config.paths.output / "story.json"
        path.write_text(
            json.dumps(story.as_json_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path

    def write_social_files(self, story: Story) -> dict[str, Path]:
        social = story.social
        files = {
            "youtube": self.config.paths.output / "youtube.txt",
            "instagram": self.config.paths.output / "instagram.txt",
            "tiktok": self.config.paths.output / "tiktok.txt",
            "hashtags": self.config.paths.output / "hashtags.txt",
        }
        files["youtube"].write_text(
            f"{social.youtube_title}\n\n{social.youtube_description}\n\n{' '.join(social.hashtags)}\n",
            encoding="utf-8",
        )
        files["instagram"].write_text(_discovery_caption(story, tiktok=False), encoding="utf-8")
        files["tiktok"].write_text(_discovery_caption(story, tiktok=True), encoding="utf-8")
        files["hashtags"].write_text(" ".join(social.hashtags) + "\n", encoding="utf-8")
        return files

    def write_metadata(self, story: Story, result: RenderResult) -> Path:
        path = self.config.paths.output / "metadata.json"
        payload = {
            "project": self.config.project.name,
            "title": story.title,
            "topic": story.topic,
            "language": self.config.project.language,
            "video": str(result.video_path),
            "thumbnail": str(result.thumbnail_path),
            "subtitle": str(result.subtitle_path),
            "duration": round(result.duration, 2),
            "scene_count": result.scene_count,
            "size": {"width": self.config.video.width, "height": self.config.video.height},
            "providers": self.config.providers.model_dump(),
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path
