import logging
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from core.creative_trial import enabled,lens,compact_accent,fit_clip_prompt,prepare_trial,TrialReview,episode_question
from core.prompts.story import creative_prompt
from core.engines.publishing_engine import _discovery_caption,_youtube_metadata
from core.providers.gemini_provider import GeminiStoryProvider

def sample():
    return SimpleNamespace(
        title="El cuaderno: una carta sin abrir",hook="Clara guarda la carta en el cuaderno.",
        scenes=[SimpleNamespace(text="Clara encuentra una carta debajo de su puerta."),
                SimpleNamespace(text="No queda sitio en el cuaderno.")],
        book_credits=lambda:("El cuaderno","Autora de prueba"),
        ending_question="¿Abrirías la carta o la guardarías?")
def test_flags_opt_in(monkeypatch):
    monkeypatch.delenv("CLASSIC_TRIAL",raising=False);assert not enabled("pacing")
    monkeypatch.setenv("CLASSIC_TRIAL","pacing,visual");assert enabled("pacing") and not enabled("story")
def test_prompt_unambiguous():
    p=creative_prompt("El cuaderno de Autora de prueba",8,lens("El cuaderno"))
    assert "ONE question" in p and "INCLUDING the last numbered scene" in p
    assert "LAST SCENE — an engaging QUESTION" not in p
    assert '"ending_question"' in p and "12–24 plain words" in p
def test_duplicate_credit_fallback():
    story=sample();story.hook="Una lectura de «El cuaderno»."
    first=story.scenes[0].text
    prepare_trial(story);assert story.hook==first and story.scenes[0].text=="«El cuaderno», de Autora de prueba."
def test_no_repeat_review():
    story=sample();story.scenes[-1].text="¿Y ahora?"
    with pytest.raises(TrialReview):prepare_trial(story)
def test_preserve_credit_and_discovery(monkeypatch):
    monkeypatch.setenv("CLASSIC_TRIAL","packaging")
    s=sample()
    for text in (_discovery_caption(s,tiktok=True),_discovery_caption(s,tiktok=False),_youtube_metadata(s)):
        assert "El cuaderno, de Autora de prueba" in text and s.ending_question in text
    assert "#BookTokEnEspanol" in _discovery_caption(s,tiktok=True)
    s.ending_question="¿Cuál es tu opinión?"
    assert "¿Qué elegirías tú?" in _discovery_caption(s,tiktok=True)
    s.ending_question="¿Abrirías la carta en https://example.invalid?"
    assert not episode_question(s)
    s.ending_question="¿Por qué ganó el dragón?"
    assert not episode_question(s)
def test_clip_preserves_subject_and_respects_budget():
    t=SimpleNamespace(model_max_length=8,encode=lambda s,**kwargs:[0]+s.split()+[1])
    assert fit_clip_prompt(t,"an unopened letter","warm light")=="an unopened letter, warm light"
    assert fit_clip_prompt(t,"an unopened letter on a desk","warm light")=="an unopened letter on a desk"
    assert fit_clip_prompt(t,"an unopened letter on a desk with a lamp","warm light")=="an unopened letter on a desk"
def test_pacing_existing_cues_only():
    assert [i for i in range(10) if compact_accent(i,10)]==[3,6,8]
    assert not compact_accent(0,3) and not compact_accent(2,3)
def test_model_override_fails_closed(monkeypatch):
    config=SimpleNamespace(gemini_api_keys=["unit","unit2"],story=SimpleNamespace(scene_count=8),
        gemini=SimpleNamespace(max_retries=3,temperature=.9,model="gemini-2.5-flash"))
    p=GeminiStoryProvider(config,logging.getLogger("test"));p.genai=Mock();p.types=Mock()
    monkeypatch.setenv("CLASSIC_STORY_MODEL","gemini-3.8-flash")
    client=p.genai.Client.return_value
    client.models.generate_content.side_effect=RuntimeError("test")
    with pytest.raises(RuntimeError,match="no fallback"):p.generate_story("Example")
    assert client.models.generate_content.call_count==1
    assert client.models.generate_content.call_args.kwargs["model"]=="gemini-3.8-flash"
    monkeypatch.setenv("CLASSIC_STORY_MODEL","arbitrary")
    with pytest.raises(ValueError):p.generate_story("Example")
    assert client.models.generate_content.call_count==1
def test_no_credentials_no_scored_model_response(monkeypatch):
    config=SimpleNamespace(gemini_api_keys=[],story=SimpleNamespace(scene_count=8),
        gemini=SimpleNamespace(max_retries=3,temperature=.9,model="gemini-2.5-flash"))
    p=GeminiStoryProvider(config,logging.getLogger("test"));p.genai=Mock()
    monkeypatch.setenv("CLASSIC_STORY_MODEL","gemini-3.5-flash-lite")
    with pytest.raises(RuntimeError,match="no fallback"):p.generate_story("Example")
    p.genai.Client.assert_not_called()

def test_tiktok_opens_with_existing_beat_and_keeps_credit(monkeypatch):
    monkeypatch.setenv("CLASSIC_TRIAL","packaging");s=sample();s.hook="Una lectura de «El cuaderno»."
    out=_discovery_caption(s,tiktok=True)
    assert out.startswith(s.scenes[0].text) and "El cuaderno, de Autora de prueba" in out
    assert "#LiteraturaClasica" in out and "#LiteraturaRusa" not in out

def test_actual_render_timing_entrypoint_with_no_media_or_network(tmp_path,monkeypatch):
    # The renderer sees the real sample's cue durations and selects the entire original cues.
    # No real image/audio/video codecs, external services or publication are involved.
    import sys
    from pathlib import Path
    from core.engines.video_engine import VideoEngine
    voice=[2.05,3.07,3.78,3.04,3.48,3.27,3.27,3.70,3.16,2.22]
    class Clip:
        def __init__(self,length=0): self.duration=length
        def close(self): pass
        def with_start(self,t): return self
        def with_audio(self,a): return self
        def write_videofile(self,path,**kwargs): Path(path).touch()
    def concat(clips,method):
        out=Clip();out.timings=[0]
        for c in clips:out.timings.append(out.timings[-1]+c.duration)
        return out
    def audio(path):
        kind,i=path.split("-");i=int(i)
        return Clip(voice[i] if kind=="voice" else 1.6 if kind=="sting" else 4.4 if i==9 else 2.8)
    monkeypatch.setitem(sys.modules,"moviepy",SimpleNamespace(AudioFileClip=audio,CompositeAudioClip=lambda layers:Clip(),concatenate_videoclips=concat))
    engine=VideoEngine(SimpleNamespace(audio=SimpleNamespace(accent_tail_seconds=2.8,final_stinger_gap_seconds=0,final_stinger_tail_seconds=1.6),
        video=SimpleNamespace(fps=30,codec="libx264",audio_codec="aac",preset="medium",crf=20)),Mock(),Mock())
    monkeypatch.setattr(engine,"_animated_image_clip",lambda path,i,duration:Clip(duration))
    monkeypatch.setattr(engine,"_verify_rendered_slides",lambda *a:None)
    assets=[SimpleNamespace(index=i,audio_path=f"voice-{i}",duration=voice[i],accent_path=f"accent-{i}",stinger_path="sting-9" if i==9 else None,ambient_path=None,whisper_path=None,subtitle_image_path=None) for i in range(10)]
    monkeypatch.delenv("CLASSIC_TRIAL",raising=False);_,s0,e0=engine.render(assets,tmp_path/"baseline.mock")
    monkeypatch.setenv("CLASSIC_TRIAL","pacing");_,s1,e1=engine.render(assets,tmp_path/"candidate.mock")
    assert s0[1]==pytest.approx(4.85) and s1[1]==pytest.approx(2.05)
    assert e0[-1]-e1[-1]==pytest.approx(21.2)
    assert all(end-start>=v-.000001 for start,end,v in zip(s1,e1,voice))
