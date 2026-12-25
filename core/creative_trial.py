"""Small, opt-in creative experiments. No network, publication or change to rotation."""
import hashlib
import os
import re
import unicodedata

_FLAGS = {"story", "visual", "pacing", "packaging", "art"}
def enabled(flag):
    return flag in _FLAGS and flag in {v.strip() for v in os.environ.get("CLASSIC_TRIAL","").split(",")}

def lens(topic):
    styles = (
        "Lead with one concrete object; bring it back with a changed meaning.",
        "Start at the price of a choice, then reveal which earlier choice caused it.",
        "Contrast what a character believes with one fact the reader can see.",
        "Show a tiny detail first, widen the frame, then give that detail its payoff.",
    )
    return styles[hashlib.sha256(topic.encode()).digest()[0] % len(styles)]

def compact_accent(index, scene_count):
    """Keep complete existing instrumental cues on three internal beats; final stinger is separate."""
    last = scene_count - 1
    return 0 < index < last and index in {round(last/3),round(2*last/3),last-1}

def fit_clip_prompt(tokenizer, subject, style):
    """Preserve subject/action first; discard style words before shortening the subject."""
    cap = getattr(tokenizer, "model_max_length", None)
    if not isinstance(cap,int) or not 4 <= cap <= 512: cap=77
    text=" ".join(subject.split())
    def n(value):
        return len(tokenizer.encode(value,add_special_tokens=True,truncation=False,verbose=False))
    combined = text + (", " + style if style else "")
    if n(combined) <= cap: return combined
    if n(text) <= cap: return text
    words=text.split()
    while words and n(" ".join(words)) > cap: words.pop()
    if not words: raise ValueError("Illustration prompt has no usable subject within the text encoder's limit")
    return " ".join(words)

def episode_question(story):
    """Only reuse present Spanish questions associated with a detail in the narration, no invented plot."""
    common={"antes","cual","cuando","como","crees","deberia","despues","esta","estas","este","hacer","historia","libro","mejor","opinas","parece","personaje","podria","porque","quien","quieres","quisieras","sentido","seria","sobre","todos","tiene","tienes","usted","verdad","habrias","habias","clasico","quieres","ruso","leerias","leido","medios","justifica"}
    def keys(s):
        s="".join(c for c in unicodedata.normalize("NFKD",s.casefold()) if not unicodedata.combining(c))
        return {x for x in re.findall("[a-z]{4,}",s) if x not in common}
    candidates=[story.ending_question] + ([story.scenes[-1].text] if story.scenes else [])
    for raw in candidates:
        q=" ".join(raw.split())
        if not (12 <= len(q) <= 120 and q.startswith("¿") and q.endswith("?") and q.count("?")==1):continue
        if re.search(r"https?://|www\.|[<>@#]|suscr[ií]b|comparte",q,re.I):continue
        context=" ".join([story.hook]+[s.text for s in story.scenes if s.text!=raw])
        if keys(q) & keys(context):return q
    return ""

class TrialReview(ValueError):
    pass

def prepare_trial(story):
    """Repair a duplicate cold open without new claims; reject extra questions without new model calls."""
    if not story.scenes: raise TrialReview("No scenes for editorial review")
    if "?" in story.hook or "¿" in story.hook:
        raise TrialReview("Use a statement for the cold open; reserve the question for the ending")
    if any("?" in s.text or "¿" in s.text for s in story.scenes):
        raise TrialReview("Numbered scenes must be statements; review before rendering")
    if not (story.ending_question.startswith("¿") and story.ending_question.endswith("?")
            and story.ending_question.count("?")==1):
        raise TrialReview("Use exactly one final question")
    if story.hook.casefold().startswith("una lectura de "):
        work,author=story.book_credits()
        first=story.scenes[0].text
        if not (4<=len(first.split())<=16) or not work or not author:
            raise TrialReview("Opening lacks a usable factual first beat")
        story.hook=first
        story.scenes[0].text=f"«{work}», de {author}."
    if story.hook.strip().casefold() == story.scenes[0].text.strip().casefold():
        raise TrialReview("Opening repeats scene one")
    return story

def episode_beat(story):
    """Reuse one existing short narrated line. Not a quote, unsourced synopsis or new generation."""
    generic=("una lectura","un clásico","hoy vamos","¿sabías","el secreto","la verdad","descubre","en este","el trágico","en resumen")
    for raw in [story.hook]+[s.text for s in story.scenes[:1]]:
        t=" ".join(raw.split())
        if not (4<=len(t.split())<=16 and len(t)<=110): continue
        if t.casefold().startswith(generic) or re.search(r'[?¿<>"«»@#]|https?://|www\.',t,re.I): continue
        if not t[0].isalpha(): continue
        return t
    return ""
