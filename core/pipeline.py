from __future__ import annotations

import logging
import os
from core.providers.cloudflare_hero import for_episode
from pathlib import Path

from core.config import ProjectConfig
from core.engines.audio_engine import AudioEngine
from core.engines.camera_engine import CameraEngine
from core.engines.image_engine import ImageEngine
from core.engines.publishing_engine import PublishingEngine
from core.engines.sound_engine import SoundEngine
from core.engines.story_engine import StoryEngine
from core.engines.subtitle_engine import SubtitleEngine
from core.engines.video_engine import VideoEngine
from core.models.assets import RenderResult, SceneAssets
from core.models.story import Story
from core.providers.edge_tts_provider import EdgeTTSProvider
from core.providers.gemini_provider import GeminiStoryProvider
from core.providers.local_image_provider import LocalImageProvider
from core.providers.piper_provider import PiperTTSProvider
from core.providers.gtts_provider import GTTSProvider


class ClassicsPipeline:
    def __init__(self, config: ProjectConfig, logger: logging.Logger):
        self.config = config
        self.logger = logger
        self.story_engine = StoryEngine(config, GeminiStoryProvider(config, logger), logger)
        if config.providers.image != "local_sd_turbo":
            raise ValueError(f"Unknown image provider: {config.providers.image}")
        self.image_engine = ImageEngine(config, LocalImageProvider(config, logger), logger)
        
        # Select TTS provider based on settings
        if config.providers.tts == "piper":
            tts_provider = PiperTTSProvider(config, logger)
        elif config.providers.tts == "gtts":
            tts_provider = GTTSProvider(config, logger)
        else:
            tts_provider = EdgeTTSProvider(config, logger)
        
        self.audio_engine = AudioEngine(config, tts_provider, logger)
        self.sound_engine = SoundEngine(config, logger)
        self.subtitle_engine = SubtitleEngine(config, logger)
        self.video_engine = VideoEngine(config, CameraEngine(), logger)
        self.publishing_engine = PublishingEngine(config, logger)

    async def run(self, topic: str | None = None, *, story: Story | None = None) -> RenderResult:
        self.config.ensure_directories()
        self.logger.info("Starting Russian Classics Engine")

        # Only an internally selected NEW scheduled story may use the optional transport.
        self.image_engine.hero_provider = for_episode(os.environ,self.image_engine.provider,
            self.config.video.size,self.logger,external_story=story is not None,explicit_topic=bool(topic))
        story = story or self.story_engine.generate(topic)
        if [scene.index for scene in story.scenes] != list(range(1, self.config.story.scene_count + 1)):
            raise ValueError(f"Expected {self.config.story.scene_count} consecutively numbered story scenes")
        story_path = self.publishing_engine.write_story(story)
        social_paths = self.publishing_engine.write_social_files(story)

        image_paths = self.image_engine.generate_scene_images(story)
        thumbnail_path = self.image_engine.generate_thumbnail(story, image_paths[0])

        lines = story.narration_lines()
        audio_paths = await self.audio_engine.generate_voiceovers(lines)

        assets, durations = self._build_scene_assets(story, image_paths, audio_paths)

        video_path, starts, ends = self.video_engine.render(assets, self.config.paths.output / "video.mp4")
        subtitle_path = self.subtitle_engine.write_srt(lines, durations, starts=starts)
        duration = ends[-1]

        result = RenderResult(
            video_path=video_path,
            thumbnail_path=thumbnail_path,
            story_path=story_path,
            metadata_path=self.config.paths.output / "metadata.json",
            youtube_path=social_paths["youtube"],
            instagram_path=social_paths["instagram"],
            tiktok_path=social_paths["tiktok"],
            hashtags_path=social_paths["hashtags"],
            subtitle_path=subtitle_path,
            duration=duration,
            scene_count=len(assets),
        )
        metadata_path = self.publishing_engine.write_metadata(story, result)
        return result.model_copy(update={"metadata_path": metadata_path})

    def _build_scene_assets(
        self,
        story,
        image_paths: list[Path],
        audio_paths: list[Path],
    ) -> tuple[list[SceneAssets], list[float]]:
        assets: list[SceneAssets] = []
        durations: list[float] = []
        
        expected_images = len(story.scenes) + 1
        expected_audio = len(story.scenes) + 2
        if len(image_paths) != expected_images or len(audio_paths) != expected_audio:
            raise ValueError(
                f"Incomplete reel: expected {expected_images} images and {expected_audio} audio clips, "
                f"got {len(image_paths)} images and {len(audio_paths)} audio clips"
            )

        # Hook scene (index 0)
        hook_audio = audio_paths[0]
        hook_image = image_paths[0]
        hook_duration = self.video_engine.audio_duration(hook_audio)
        durations.append(hook_duration)
        ambient_path, accent_path, whisper_path = self.sound_engine.prepare_scene_layers(
            0, story.hook, hook_duration, is_final_scene=False, salt=story.topic
        )
        subtitle_image = self.subtitle_engine.burn(hook_image, story.hook, 0)
        assets.append(
            SceneAssets(
                index=0,
                text=story.hook,
                image_path=hook_image,
                subtitle_image_path=subtitle_image,
                audio_path=hook_audio,
                ambient_path=ambient_path,
                accent_path=accent_path,
                whisper_path=whisper_path,
                stinger_path=None,
                duration=hook_duration,
            )
        )
        
        # Regular scenes (indices 1-8)
        for scene_index, (scene, image_path, audio_path) in enumerate(
            zip(story.scenes, image_paths[1:], audio_paths[1:-1], strict=True), start=1
        ):
            duration = self.video_engine.audio_duration(audio_path)
            durations.append(duration)
            ambient_path, accent_path, whisper_path = self.sound_engine.prepare_scene_layers(
                scene_index, scene.text, duration, is_final_scene=False, salt=story.topic
            )
            subtitle_image = self.subtitle_engine.burn(image_path, scene.text, scene_index)
            assets.append(
                SceneAssets(
                    index=scene_index,
                    text=scene.text,
                    image_path=image_path,
                    subtitle_image_path=subtitle_image,
                    audio_path=audio_path,
                    ambient_path=ambient_path,
                    accent_path=accent_path,
                    whisper_path=whisper_path,
                    stinger_path=None,
                    duration=duration,
                )
            )
        
        # Final question scene (index 9) — always a dedicated book slide, not a reused image
        final_index = len(story.scenes) + 1
        final_audio = audio_paths[-1]
        final_image = self.image_engine.generate_final_book_image(story)
        final_duration = self.video_engine.audio_duration(final_audio)
        durations.append(final_duration)
        ambient_path, accent_path, whisper_path = self.sound_engine.prepare_scene_layers(
            final_index, story.ending_question, final_duration, is_final_scene=True, salt=story.topic
        )
        stinger_path = self.sound_engine.prepare_final_stinger(
            final_index, story.ending_question, final_duration, salt=story.topic
        )
        # Book credits are already embossed on this finished artwork.
        subtitle_image = self.subtitle_engine.burn(
            final_image, story.ending_question, final_index, grade_background=False
        )
        assets.append(
            SceneAssets(
                index=final_index,
                text=story.ending_question,
                image_path=final_image,
                subtitle_image_path=subtitle_image,
                audio_path=final_audio,
                ambient_path=ambient_path,
                accent_path=accent_path,
                whisper_path=whisper_path,
                stinger_path=stinger_path,
                duration=final_duration,
            )
        )

        return assets, durations
