from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from core.config import ProjectConfig
from core.utils.image import cover_resize
from core.utils.text import srt_timestamp, wrap_subtitle


# A restrained SDR finish for illustration backgrounds, not subtitle glyphs.
# The toe protects shadow detail; the high end retains paper and sky tones.
_TONE_ANCHORS = ((0, 0), (12, 12), (48, 45), (112, 109), (186, 187), (235, 235), (255, 255))
_TONE_LUT = [
    round(y0 + (y1 - y0) * (level - x0) / (x1 - x0))
    for (x0, y0), (x1, y1) in zip(_TONE_ANCHORS, _TONE_ANCHORS[1:])
    for level in range(x0, x1)
] + [255]
_GRADE_VERSION = "lit-grade-v1"


def _grade_illustration(image: Image.Image) -> Image.Image:
    toned = image.convert("RGB").point(_TONE_LUT * 3)
    colored = ImageEnhance.Color(toned).enhance(1.08)
    return colored.filter(ImageFilter.UnsharpMask(radius=1, percent=18, threshold=4))


class SubtitleEngine:
    def __init__(self, config: ProjectConfig, logger: logging.Logger):
        self.config = config
        self.logger = logger
        self.subtitle_dir = config.paths.cache / "subtitles"
        self.subtitle_dir.mkdir(parents=True, exist_ok=True)

    def burn(self, image_path: Path, text: str, index: int, *, grade_background: bool = True) -> Path:
        # Key the cache on both the text and the source image so different
        # background images (e.g. per-topic final book slide) never collide.
        text_hash = hashlib.md5(text.encode("utf-8")).hexdigest()[:8]
        image_hash = hashlib.sha256(image_path.read_bytes()).hexdigest()[:12]
        style_hash = hashlib.sha256(self.config.subtitles.model_dump_json().encode()).hexdigest()[:8]
        grade_version = _GRADE_VERSION if grade_background else "keep-credits-v1"
        output = self.subtitle_dir / f"scene_{index:02}_{text_hash}_{image_hash}_{style_hash}_{grade_version}.jpg"
        
        # Return cached version if exists
        if output.exists():
            return output
            
        with Image.open(image_path) as source:
            image = source.convert("RGB")
        if image.size != self.config.video.size:
            image = cover_resize(image, self.config.video.size)
        if grade_background:
            image = _grade_illustration(image)
        image = image.convert("RGBA")
        width, height = image.size
        font = self._font()
        lines = wrap_subtitle(text, self.config.subtitles.max_chars_per_line)
        stroke = max(1, round(self.config.subtitles.stroke_width * width / 1080))
        max_line_width = width * 0.71
        for size in range(font.size, 7, -1):
            if max((font.getlength(line) for line in lines), default=0) + stroke * 2 <= max_line_width:
                break
            font = self._font(size - 1)
        line_height = round(font.size * 1.25)
        total_height = max(line_height * len(lines), line_height)
        y0 = height - max(round(height * 0.18), round(self.config.subtitles.bottom_margin * height / 1920)) - total_height
        center_x = round(width * 0.46)

        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        max_width = 0
        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=font, stroke_width=stroke)
            max_width = max(max_width, bbox[2] - bbox[0])
        box_padding_x = max(4, round(width * 0.027))
        box_padding_y = max(4, round(height * 0.010))
        box = (
            center_x - max_width // 2 - box_padding_x,
            y0 - box_padding_y,
            center_x + max_width // 2 + box_padding_x,
            y0 + total_height + box_padding_y,
        )
        draw.rounded_rectangle(box, radius=max(4, round(width * 0.023)), fill=(0, 0, 0, self.config.subtitles.box_opacity))
        image = Image.alpha_composite(image, overlay)

        draw = ImageDraw.Draw(image)
        for line_index, line in enumerate(lines):
            y = y0 + line_index * line_height + line_height // 2
            draw.text(
                (center_x, y),
                line,
                font=font,
                anchor="mm",
                fill=self.config.subtitles.text_color,
                stroke_fill=self.config.subtitles.stroke_color,
                stroke_width=stroke,
            )

        image.convert("RGB").save(output, quality=95, optimize=True)
        return output

    def write_srt(self, lines: list[str], durations: list[float], *, starts: list[float]) -> Path:
        output = self.config.paths.output / "subtitles.srt"
        blocks: list[str] = []
        for index, (line, duration, start) in enumerate(zip(lines, durations, starts, strict=True), start=1):
            end = start + duration
            blocks.append(f"{index}\n{srt_timestamp(start)} --> {srt_timestamp(end)}\n{line}\n")
        output.write_text("\n".join(blocks), encoding="utf-8")
        return output

    def _font(self, size: int | None = None) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        size = size or max(12, round(self.config.subtitles.font_size * self.config.video.width / 1080))
        candidates = [
            self.config.subtitles.font_file,
            str(self.config.paths.fonts / "BebasNeue.ttf"),
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        for candidate in candidates:
            if candidate and Path(candidate).exists():
                try:
                    return ImageFont.truetype(candidate, size)
                except Exception:
                    continue
        return ImageFont.load_default(size=size)
