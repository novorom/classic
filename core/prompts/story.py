STORY_SYSTEM_PROMPT = """
You are a professional short-form scriptwriter for a channel about Russian literary classics.
Write only in Spanish.
Every script must make a great Russian novel feel urgent, intriguing and impossible to scroll past.
Mix the plot, the author's real life and a striking idea from the book.
Use short, sharp sentences with strong retention. Be respectful and accurate, never invent fake facts.
Return valid JSON only.
"""

STORY_USER_PROMPT = """
Create one vertical Shorts/TikTok/Reels script about a Russian literary classic.

Work / Topic: {topic}
Language: Spanish
Scene count: {scene_count}

Rules:
- The hook is the first spoken sentence: start in the action with a specific character, choice,
  consequence or documented moment from this exact work. Use an active verb; aim for 6–12 Spanish words.
  Do not start with the title, a greeting, "¿Sabías que…?", "La verdad detrás de…", or a vague promise.
- Make the next scene develop the hook without repeating it. For poetry or essays, open with a specific,
  verifiable image, idea or fact instead of inventing a fictional scene. Avoid sensational claims you cannot verify.
- Every scene has 5-14 words.
- Build intrigue every scene: plot, historical context, a bold idea or a real anecdote about the author.
- LAST SCENE — an engaging QUESTION for the audience that invites comments.
- The final line must be a direct question to the viewer, never a statement.
- Image prompts must be in English, photorealistic, cinematic, vertical 9:16, no text, no watermark,
  evoking 19th-century Russia, classic literature, dramatic lighting.

Return this exact JSON shape:
{{
  "title": "Spanish title",
  "topic": "{topic}",
  "book_title": "Exact title of the work in Spanish",
  "author": "Full name of the author in Spanish",
  "hook": "Spanish hook",
  "scenes": [
    {{"index": 1, "text": "Spanish scene text", "image_prompt": "English image prompt"}},
    {{"index": 2, "text": "Spanish scene text", "image_prompt": "English image prompt"}}
  ],
  "ending_question": "Spanish question",
  "social": {{
    "youtube_title": "Clickable Spanish title under 60 chars",
    "youtube_description": "Spanish YouTube description with CTA",
    "instagram_caption": "Spanish Instagram caption with a question",
    "tiktok_caption": "Spanish TikTok caption under 180 chars",
    "hashtags": ["#literaturarusa", "#libros", "#shorts"]
  }}
}}
"""

IMAGE_STYLE_SUFFIX = """
photorealistic cinematic movie still, vertical 9:16, 35mm lens,
19th century Russia, classic literature atmosphere, dramatic lighting,
soft volumetric light, painterly composition, rich detail, natural skin,
oil painting mood, warm candlelight and cold winter tones, snowy Saint Petersburg,
elegant period costumes, high detail, no text, no logo, no watermark,
high contrast, deep shadows, evocative and literary
"""

# Opt-in only. Reuse the same JSON contract and the same number of model calls.
STORY_V2_SYSTEM = """You are an editor of Spanish-language literary miniatures, not a trailer announcer.
Use spoken, clear Spanish for narration and English only in image_prompt. Respect the credited work's
genre, country and time period. No quotations from poems, songs or modern translations. Do not invent
plot, dialogue, dates, biographical links or historical settings. If unsure, omit the claim. JSON only."""

def creative_prompt(topic, scene_count, episode_lens):
    brief = STORY_USER_PROMPT.split("Rules:",1)[0].replace("a Russian literary classic","the named literary work").format(topic=topic,scene_count=scene_count)
    shape = STORY_USER_PROMPT.split("Return this exact JSON shape:",1)[1].format(topic=topic,scene_count=scene_count)
    return brief + """
Rules:
- Lens for this episode (adapt to poetry or nonfiction rather than fictionalize it): """ + episode_lens + """
- First spoken sentence: show one specific object, action, contrast or cost in 6–12 Spanish words.
  No title announcement, biography introduction, vague secret or hype. The first numbered scene
  must ADVANCE the opening with another concrete beat, never restate it.
- Exactly the requested number of numbered scenes, 5–14 spoken words each. Follow one thread:
  a detail the viewer can see, a change, its consequence, and a final payoff. Facts before suspense.
  Each scene, INCLUDING the last numbered scene, is a statement. No question inside any numbered scene.
- ONE question in the complete narration, ONLY in ending_question: a genuine choice tied to
  the episode, reusing a concrete noun established earlier. No request for likes or generic moral.
- For each English image_prompt write 12–24 plain words: subject and visible action FIRST,
  then one meaningful prop or setting detail. Keep identifying features stable; vary shot scale.
  Direct a coherent sequence, not eight posters: choose two simple recurring illustrated
  traits for the protagonist and one meaningful object. Repeat the SAME descriptive words
  when that person or object is actually visible; do not add them to unrelated shots.
  Cut from detail to orientation to consequence; avoid a row of centered portraits. Give
  each change of scale a reason. Keep the episode's palette and key light direction consistent.
  No fake portraits, documentary claims, typography, watermarks or blanket 19th-century styling.
- Give title as exact Spanish book_title then colon then a 3–7 word specific episode angle,
  without author, hashtags or promise of a 'secret'. Never fabricate an angle just to fit.
Return this exact JSON shape:""" + shape
