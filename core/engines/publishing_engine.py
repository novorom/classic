from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path

from core.creative_trial import enabled, episode_question, episode_beat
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
    trial=enabled("packaging")
    format_line = "Literatura clásica en español." if trial else "Literatura rusa en español."
    if angle and len(angle) <= 100:
        format_line = f"{angle[:1].upper() + angle[1:]}. {format_line}"

    surname = author.split()[-1] if author else ""
    discovery = "#BookTokEnEspanol" if tiktok else "#ClasicosLiterarios"
    tags = [_hashtag(work), _hashtag(surname), "#LiteraturaClasica" if trial else "#LiteraturaRusa", discovery, "#ClasicosEnCorto"]
    unique: dict[str, str] = {}
    for tag in tags:
        if tag:
            unique.setdefault(tag.casefold(), tag)
    cta = "¿Ya lo leíste?" if tiktok else "¿Qué clásico ruso leerías después?"
    if trial:
        cta = episode_question(story) or ("¿Qué elegirías tú?" if tiktok else "¿Qué detalle recordarás mañana?")
        beat = episode_beat(story)
        if beat and tiktok: header = beat + "\n\n" + header
        elif beat: format_line = beat + " " + format_line
    return f"{header}\n\n{format_line} {cta}\n\n{' '.join(unique.values())}\n"


def _youtube_metadata(story: Story) -> str:
    raw_work, raw_author = story.book_credits()
    def clean(text: str) -> str:
        return _caption_line(text.replace("<", "").replace(">", ""))

    work = clean(raw_work) or clean(story.title) or "Un clásico ruso"
    author = clean(raw_author)
    credit = f"{work}, de {author}" if author else work
    prefix, _, subtitle = clean(story.title).partition(":")
    angle = subtitle.strip() if prefix.casefold() == work.casefold() else ""
    if not angle or len(angle) > 85:
        angle = ""

    # Keep search terms (work and author) ahead of the optional episode angle.
    title_credit = credit
    if len(title_credit) > 100:
        suffix = f", de {author}" if len(author) <= 55 and author else ""
        limit = 100 - len(suffix)
        title_credit = work[:limit - 1].rstrip() + "…" + suffix
    title_angle = angle
    if angle and author:
        for ending in (author, author.split()[-1]):
            marker = f" de {ending}"
            if title_angle.casefold().endswith(marker.casefold()):
                title_angle = title_angle[:-len(marker)].rstrip()
                break
    full = f"{title_credit} | {title_angle[:1].upper() + title_angle[1:]}" if title_angle else title_credit
    title = full if len(full) <= 100 else title_credit

    lead = f"{credit[:300]}: literatura rusa en español, en un episodio breve."
    if angle:
        lead = f"{lead} En este episodio: {angle}."
    if enabled("packaging"):
        lead=lead.replace(": literatura rusa en español,", ": literatura clásica en español,")
        beat=episode_beat(story)
        if beat: lead += " " + beat
        question = episode_question(story)
        if question: lead += " " + question
    tags = [_hashtag(work), _hashtag(author.split()[-1]) if author else "", "#LiteraturaClasica" if enabled("packaging") else "#LiteraturaRusa"]
    seen: set[str] = set()
    relevant = []
    for tag in tags:
        if tag and tag.casefold() not in seen:
            relevant.append(tag)
            seen.add(tag.casefold())
    return f"{title}\n\n{lead}\n\n{' '.join(relevant)}\n"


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
        files["youtube"].write_text(_youtube_metadata(story), encoding="utf-8")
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
