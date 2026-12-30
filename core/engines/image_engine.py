from __future__ import annotations

import hashlib
from core.creative_trial import enabled
import logging
from tempfile import NamedTemporaryFile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from core.config import ProjectConfig
from core.models.story import Story
from core.providers.base import ImageProvider
from core.utils.image import is_usable_illustration


FINAL_ARTIFACTS = [
    ("a burning candle in a brass holder with dripping wax", "on a dark wooden desk in a dim old study"),
    ("an antique kerosene oil lamp with a warm glowing flame", "in a shadowy 19th century Russian library"),
    ("a quill pen resting in a glass inkwell beside a folded letter", "on an aged writing desk near a frosted window"),
    ("a golden pocket watch on a chain", "on a velvet cloth in a candlelit room"),
    ("a small bouquet of dried roses", "on a worn wooden table by a curtained window"),
    ("a stack of yellowed handwritten letters tied with a ribbon", "on a scratched antique desk in warm lamplight"),
    ("a pair of round vintage spectacles", "on an open ledger in a dusty study"),
    ("a tarnished brass hand bell", "on a dark oak shelf among old tomes"),
    ("an hourglass with running sand", "on a stone windowsill at dusk"),
    ("a porcelain teacup with rising steam", "on a lace cloth in a snowy Petersburg parlor"),
]


class ImageEngine:
    def __init__(self, config: ProjectConfig, provider: ImageProvider, logger: logging.Logger):
        self.config = config
        self.provider = provider
        self.logger = logger
        self.image_dir = config.paths.cache / "images"
        self.image_dir.mkdir(parents=True, exist_ok=True)

    def _checked_hero_or_local(self,slot,remote_hint,local_prompt,output,prior):
        hero=getattr(self,"hero_provider",None)
        image=hero.try_frame(slot,remote_hint) if hero is not None and slot else None
        if image is not None:
            candidate=None
            try:
                with NamedTemporaryFile(dir=output.parent,suffix=".jpg",delete=False) as tmp:
                    candidate=Path(tmp.name)
                image.save(candidate,format="JPEG",quality=95,optimize=True)
                self._require_usable(candidate)
                self._require_distinct([*prior,candidate])
                candidate.replace(output)
                return output
            except (OSError,ValueError,RuntimeError):
                hero.disable()   # Never repeat a paid-or-free request to repair one image.
                self.logger.warning("Optional hero still not accepted; falling back locally.")
            finally:
                if candidate is not None:candidate.unlink(missing_ok=True)
        return self.provider.generate_image(local_prompt,output)

    def generate_scene_images(self, story: Story) -> list[Path]:
        paths: list[Path] = []
        
        # Generate hook image first
        hook_output = self.image_dir / "scene_hook.jpg"
        hook_prompt = (
            f"Dramatic opening scene evoking {story.topic}, "
            "mysterious atmosphere, 19th century Russia, "
            "cinematic lighting, vertical 9:16, photorealistic, "
            "no text, no watermark, high contrast"
        )
        if enabled("visual") and story.scenes and story.scenes[0].image_prompt.strip():
            # Opening and first scene share the actual subject, with distinct framing.
            hook_prompt = "Close detail, foreground subject: " + story.scenes[0].image_prompt.strip() + ", tight crop"
        self.logger.info("Generating hook image")
        hint = story.scenes[0].image_prompt if story.scenes else ""
        hook_path = self._checked_hero_or_local("opening",hint,hook_prompt,hook_output,[])
        self._require_usable(hook_path)
        paths.append(hook_path)
        
        # Generate scene images
        for scene in story.scenes:
            output = self.image_dir / f"scene_{scene.index:02}.jpg"
            self.logger.info("Generating image %s/%s", scene.index, len(story.scenes))
            # Classic's closing book/credits remain entirely local. Second hero is the dramatic turn.
            turn = len(story.scenes)//2 + 1
            slot = "turn" if scene.index==turn else None
            path = self._checked_hero_or_local(slot,scene.image_prompt,scene.image_prompt,output,paths)
            self._require_usable(path)
            paths.append(path)
        self._require_distinct(paths)
        return paths

    def generate_final_book_image(self, story: Story) -> Path:
        work, author = story.book_credits()
        artifact, background = self._final_artifact(story.topic)
        digest = hashlib.md5(story.topic.encode("utf-8")).hexdigest()[:8]
        raw = self.image_dir / f"final_book_{digest}.jpg"
        output = self.image_dir / f"final_book_{digest}_titled.jpg"
        self.logger.info("Generating final book slide for %s", story.topic)
        prompt = (
            "a single large antique book with its ornate embossed leather cover facing the camera, "
            "the closed cover fills most of the vertical frame, only slightly tilted, "
            "empty blank central panel framed by an ornate gold filigree border, "
            "aged worn leather, 19th century Russian book design, "
            f"{artifact} resting in a lower corner, {background}, warm candlelight, "
            "centered symmetrical composition, no readable letters on the cover"
        )
        self._require_usable(self.provider.generate_image(prompt, raw))
        return self._overlay_book_credits(raw, output, work, author)

    def _final_artifact(self, topic: str) -> tuple[str, str]:
        digest = hashlib.md5(topic.encode("utf-8")).digest()
        return FINAL_ARTIFACTS[digest[0] % len(FINAL_ARTIFACTS)]

    def _overlay_book_credits(self, src: Path, dst: Path, work: str, author: str) -> Path:
        # Stamp the title/author directly onto the book cover as embossed gold
        # lettering, centred where the cover fills the frame.
        image = Image.open(src).convert("RGBA")
        width, height = image.size
        max_text_width = int(width * 0.66)
        title_font = self._serif_font(int(width * 0.082))
        author_font = self._serif_font(int(width * 0.05), italic=True)

        title_lines = self._wrap_by_width(work.upper(), title_font, max_text_width)
        title_line_height = int(title_font.size * 1.14)
        author_line_height = int(author_font.size * 1.2)
        gap = int(height * 0.02)

        block_height = title_line_height * len(title_lines)
        if author:
            block_height += gap * 2 + author_line_height
        center_y = int(height * 0.40)
        top = center_y - block_height // 2

        # Soft dark halo so gold text stays legible on any leather tone.
        halo = Image.new("RGBA", image.size, (0, 0, 0, 0))
        halo_draw = ImageDraw.Draw(halo)
        pad = int(width * 0.07)
        halo_draw.ellipse(
            [
                width // 2 - max_text_width // 2 - pad,
                top - pad,
                width // 2 + max_text_width // 2 + pad,
                top + block_height + pad,
            ],
            fill=(0, 0, 0, 120),
        )
        halo = halo.filter(ImageFilter.GaussianBlur(46))
        image = Image.alpha_composite(image, halo)

        draw = ImageDraw.Draw(image)
        y = top
        for line in title_lines:
            self._emboss_text(draw, width // 2, y + title_line_height // 2, line, title_font)
            y += title_line_height
        if author:
            y += gap
            rule_half = int(max_text_width * 0.26)
            draw.line(
                [(width // 2 - rule_half, y), (width // 2 + rule_half, y)],
                fill=(214, 180, 112, 230),
                width=3,
            )
            y += gap
            self._emboss_text(draw, width // 2, y + author_line_height // 2, author, author_font)

        image.convert("RGB").save(dst, quality=95, optimize=True)
        return dst

    def _emboss_text(self, draw: ImageDraw.ImageDraw, cx: int, cy: int, text: str, font) -> None:
        draw.text((cx + 3, cy + 4), text, font=font, anchor="mm", fill=(0, 0, 0, 190))
        draw.text(
            (cx, cy),
            text,
            font=font,
            anchor="mm",
            fill="#E9CB77",
            stroke_fill="#3A2A12",
            stroke_width=2,
        )

    def _wrap_by_width(self, text: str, font, max_width: int) -> list[str]:
        words = text.split()
        lines: list[str] = []
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if font.getlength(candidate) <= max_width or not current:
                current = candidate
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines or [text]

    def _serif_font(self, size: int, italic: bool = False):
        regular = [
            "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
            "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
        ]
        italics = [
            "/usr/share/fonts/truetype/freefont/FreeSerifBoldItalic.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-BoldItalic.ttf",
            "/System/Library/Fonts/Supplemental/Georgia Bold Italic.ttf",
        ]
        for candidate in (italics if italic else []) + regular:
            if candidate and Path(candidate).exists():
                try:
                    return ImageFont.truetype(candidate, size)
                except Exception:
                    continue
        return ImageFont.load_default()

    def _require_usable(self, path: Path) -> None:
        with Image.open(path) as image:
            if image.size != self.config.video.size or not is_usable_illustration(image):
                raise ValueError(f"Invalid or blank illustration: {path.name}")

    def _require_distinct(self, paths: list[Path]) -> None:
        seen: set[bytes] = set()
        for path in paths:
            with Image.open(path) as image:
                signature = image.convert("RGB").resize((40, 40)).tobytes()
            if signature in seen:
                raise ValueError(f"Repeated illustration: {path.name}")
            seen.add(signature)

    def generate_thumbnail(self, story: Story, hook_image: Path) -> Path:
        output = self.config.paths.output / "thumbnail.jpg"
        return self._overlay_book_credits(hook_image, output, *story.book_credits())
