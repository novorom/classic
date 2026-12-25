from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

from core.creative_trial import enabled, compact_accent
from core.config import ProjectConfig
from core.engines.camera_engine import CameraEngine
from core.models.assets import SceneAssets
from core.utils.image import cover_resize


class VideoEngine:
    def __init__(self, config: ProjectConfig, camera: CameraEngine, logger: logging.Logger):
        self.config = config
        self.camera = camera
        self.logger = logger

    def audio_duration(self, audio_path: Path) -> float:
        import moviepy as mp

        clip = mp.AudioFileClip(str(audio_path))
        try:
            return float(clip.duration or self.config.video.fallback_duration_seconds)
        finally:
            clip.close()

    def render(self, assets: list[SceneAssets], output_path: Path) -> tuple[Path, list[float], list[float]]:
        import moviepy as mp

        output_path.parent.mkdir(parents=True, exist_ok=True)
        if not assets or [asset.index for asset in assets] != list(range(len(assets))):
            raise ValueError("Missing or out-of-order slides")
        pending = output_path.with_name(f"{output_path.stem}.pending.mp4")
        pending.unlink(missing_ok=True)
        clips = []
        audio_clips = []
        mixed_audio_clips = []
        for asset in assets:
            audio = mp.AudioFileClip(str(asset.audio_path))
            audio_clips.append(audio)
            duration = max(float(audio.duration or asset.duration), 1.0)
            voice_end = duration
            audio_layers = [audio]
            if asset.ambient_path:
                ambient = mp.AudioFileClip(str(asset.ambient_path))
                audio_layers.append(ambient)
                audio_clips.append(ambient)
            else:
                ambient = None
            if asset.whisper_path:
                whisper = mp.AudioFileClip(str(asset.whisper_path)).with_start(max(voice_end - self.config.audio.whisper_tail_seconds, 0.0))
                audio_layers.append(whisper)
                audio_clips.append(whisper)
            else:
                whisper = None
            clip_duration = duration
            accent_end = voice_end
            if asset.accent_path and (not enabled("pacing") or compact_accent(asset.index,len(assets))):
                # Chords begin the instant the narration ends, with no pause.
                accent = mp.AudioFileClip(str(asset.accent_path)).with_start(voice_end)
                accent_end = voice_end + float(accent.duration or self.config.audio.accent_tail_seconds)
                audio_layers.append(accent)
                audio_clips.append(accent)
                clip_duration = max(clip_duration, accent_end)
            else:
                accent = None
            if asset.stinger_path:
                # Final resolving chord immediately after the closing progression.
                stinger = mp.AudioFileClip(str(asset.stinger_path))
                stinger_start = accent_end + self.config.audio.final_stinger_gap_seconds
                audio_layers.append(stinger.with_start(stinger_start))
                audio_clips.append(stinger)
                clip_duration = max(clip_duration, stinger_start + float(stinger.duration or self.config.audio.final_stinger_tail_seconds))
            else:
                stinger = None
            if enabled("art"):
                video = self._directed_clip(asset, len(assets)-1, voice_end, clip_duration)
            else:
                video = self._animated_image_clip(asset.subtitle_image_path, asset.index, clip_duration)
            mixed_audio = mp.CompositeAudioClip(audio_layers)
            mixed_audio_clips.append(mixed_audio)
            clips.append(video.with_audio(mixed_audio))

        final = mp.concatenate_videoclips(clips, method="compose")
        starts = [float(t) for t in final.timings[:-1]]
        ends = [float(t) for t in final.timings[1:]]
        self.logger.info("Writing video to %s", pending)
        try:
            final.write_videofile(
                str(pending),
                fps=self.config.video.fps,
                codec=self.config.video.codec,
                audio_codec=self.config.video.audio_codec,
                temp_audiofile=str(output_path.with_suffix(".temp-audio.m4a")),
                remove_temp=True,
                preset=self.config.video.preset,
                ffmpeg_params=[
                    "-movflags", "+faststart", "-pix_fmt", "yuv420p",
                    "-crf", str(self.config.video.crf),
                ],
                logger=None,
            )
            self._verify_rendered_slides(pending, clips, starts, ends)
            pending.replace(output_path)
        finally:
            pending.unlink(missing_ok=True)
            final.close()
            for clip in [*audio_clips, *mixed_audio_clips, *clips]:
                try:
                    clip.close()
                except Exception:
                    pass
        return output_path, starts, ends

    def _verify_rendered_slides(self, path: Path, clips, starts, ends) -> None:
        """Decode one midpoint per slide and compare it with its expected image."""
        width, height = 48, 86
        for index, (clip, start, end) in enumerate(zip(clips, starts, ends, strict=True)):
            # Use an actual frame timestamp, comfortably away from transitions.
            fps = self.config.video.fps
            frame_time = round((start + end) / 2 * fps) / fps
            if not start < frame_time < end:
                raise RuntimeError(f"No rendered midpoint for slide {index + 1}")
            data = subprocess.run(
                ["ffmpeg", "-v", "error", "-ss", f"{frame_time - 0.0001:.6f}", "-i", str(path),
                 "-frames:v", "1", "-vf", f"scale={width}:{height}:flags=area",
                 "-pix_fmt", "rgb24", "-threads", "1", "-f", "rawvideo", "pipe:1"],
                check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20,
            ).stdout
            if len(data) != width * height * 3:
                raise RuntimeError(f"Cannot decode final video slide {index + 1}")
            actual = np.frombuffer(data, np.uint8).reshape((height, width, 3)).astype(np.int16)
            expected = Image.fromarray(clip.get_frame(frame_time - start)).resize(
                (width, height), Image.Resampling.BOX
            )
            error = float(np.abs(actual - np.asarray(expected, dtype=np.int16)).mean())
            if error > 11:
                raise RuntimeError(f"Rendered slide {index + 1} differs from source ({error:.1f})")
        self.logger.info("Verified %d slide midpoints in encoded MP4", len(clips))

    def _directed_clip(self, asset, last, voice_end, duration):
        import moviepy as mp
        from core.art_direction import art_frame, caption_pages
        from core.engines.subtitle_engine import SubtitleEngine, _grade_illustration
        with Image.open(asset.image_path) as source:
            clean = source.convert("RGB")
        if clean.size != self.config.video.size:
            clean=cover_resize(clean,self.config.video.size)
        if asset.index != last: clean=_grade_illustration(clean)
        pages=caption_pages(asset.text,clean.size,SubtitleEngine(self.config,self.logger)._font)
        def frame(t):
            im=art_frame(clean,pages,asset.index,last,t,duration,voice_end)
            if getattr(getattr(self.config,"watermark",None),"enabled",False):
                im=self._add_watermark(im)
            return np.array(im)
        return mp.VideoClip(frame_function=frame,duration=duration).with_fps(self.config.video.fps)

    def _animated_image_clip(self, image_path: Path, scene_index: int, duration: float):
        import moviepy as mp

        target_width, target_height = self.config.video.size
        image = Image.open(image_path).convert("RGB")
        if image.size != self.config.video.size:
            image = cover_resize(image, self.config.video.size)
        move = self.camera.move_for_scene(scene_index)

        def frame_function(t: float):
            zoom, cx, cy = self.camera.interpolate(move, t, duration)
            stretch = self.config.video.horizontal_stretch
            new_width = max(int(target_width * zoom * stretch), target_width)
            new_height = max(int(target_height * zoom), target_height)
            frame = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
            left = int((new_width - target_width) * cx)
            top = int((new_height - target_height) * cy)
            left = min(max(left, 0), new_width - target_width)
            top = min(max(top, 0), new_height - target_height)
            frame = frame.crop((left, top, left + target_width, top + target_height))
            
            # Add watermark if enabled
            if hasattr(self.config, 'watermark') and self.config.watermark.enabled:
                frame = self._add_watermark(frame)
                
            return np.array(frame)

        clip = mp.VideoClip(frame_function=frame_function, duration=duration)
        return clip.with_fps(self.config.video.fps)

    def _add_watermark(self, frame: Image.Image) -> Image.Image:
        """Add watermark to frame."""
        from PIL import ImageDraw, ImageFont
        
        try:
            draw = ImageDraw.Draw(frame)
            
            # Watermark settings
            position = getattr(self.config.watermark, 'position', 'bottom_right')
            opacity = getattr(self.config.watermark, 'opacity', 0.7)
            size_ratio = getattr(self.config.watermark, 'size', 0.08)
            
            # Calculate watermark size
            frame_width, frame_height = frame.size
            watermark_size = int(min(frame_width, frame_height) * size_ratio)
            
            # Simple text watermark
            text = "Clásicos de la Literatura Rusa"
            
            # Try to use a font
            try:
                font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", int(watermark_size / 4))
            except:
                font = ImageFont.load_default()
            
            # Calculate position
            bbox = draw.textbbox((0, 0), text, font=font)
            text_width = bbox[2] - bbox[0]
            text_height = bbox[3] - bbox[1]
            
            margin = 20
            if position == 'bottom_right':
                x = frame_width - text_width - margin
                y = frame_height - text_height - margin
            elif position == 'bottom_left':
                x = margin
                y = frame_height - text_height - margin
            elif position == 'top_right':
                x = frame_width - text_width - margin
                y = margin
            else:  # top_left
                x = margin
                y = margin
            
            # Create semi-transparent text
            watermark_color = (255, 255, 255, int(255 * opacity))
            
            # Draw shadow
            draw.text((x + 2, y + 2), text, font=font, fill=(0, 0, 0, int(255 * opacity)))
            # Draw text
            draw.text((x, y), text, font=font, fill=watermark_color)
            
        except Exception as e:
            self.logger.warning(f"Error adding watermark: {e}")
        
        return frame
