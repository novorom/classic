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
