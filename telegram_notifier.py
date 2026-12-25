#!/usr/bin/env python3
"""Deliver one Classic video to the configured Telegram destination, without automatic retries."""
import os
import unicodedata
from pathlib import Path
import requests

CAPTION_LIMIT, MESSAGE_LIMIT = 1024, 4096
TIMEOUT = (8, 90)
TOKEN_ENV, CHAT_ENV = "CLASSIC_TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"
SHORT_CAPTION = "🎬 New Russian Classics Video · descriptions follow."
FOLLOWUP_HEADER = "Publication copy (continued):\n"


def utf16_units(text):
    return len(text.encode("utf-16-le")) // 2


def split_text(text, limit):
    """Split at code points, preferring whitespace; retain every character of the input."""
    if limit < 2:
        raise ValueError("Invalid text limit")
    start = end = used = 0
    boundary = grapheme = None
    while end < len(text):
        c = text[end]
        n = 2 if ord(c) > 0xffff else 1
        if used + n > limit:
            cut = boundary or grapheme or end
            yield text[start:cut]
            start = end = cut
            used = 0
            boundary = grapheme = None
        else:
            end += 1
            used += n
            nxt = text[end] if end < len(text) else ""
            # Keep common emoji sequences and combining marks intact when they fit one message.
            if not nxt or (c != "\u200d" and nxt != "\u200d" and not unicodedata.category(nxt).startswith("M")
                           and not 0x1f3fb <= ord(nxt) <= 0x1f3ff):
                grapheme = end
                if c.isspace(): boundary = end
    if start < len(text):
        yield text[start:]


def plan(topic, tiktok, instagram, hashtags):
    copy = f"🎬 New Russian Classics Video\n\nTopic: {topic}\n\nTikTok:\n{tiktok}\n\nInstagram:\n{instagram}\n\nHashtags:\n{hashtags}"
    if utf16_units(copy) <= CAPTION_LIMIT:
        return copy, []
    # Prefix also keeps an all-whitespace fragment nonempty. The full copy is never truncated.
    return SHORT_CAPTION, [FOLLOWUP_HEADER + part for part in split_text(copy, MESSAGE_LIMIT - utf16_units(FOLLOWUP_HEADER))]


def _post(method, **kwargs):
    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token or not os.environ.get(CHAT_ENV, "").strip():
        print("Telegram: missing configuration; nothing sent.")
        return False
    if method not in ("sendVideo", "sendMessage"):
        raise ValueError("Unsupported Telegram operation")
    try:
        # requests.post does not retry by default. No redirect may replay the request elsewhere.
        r = requests.post(f"https://api.telegram.org/bot{token}/{method}",
                          timeout=TIMEOUT, allow_redirects=False, **kwargs)
    except requests.exceptions.Timeout:
        print("Telegram: timeout; delivery unknown. Check the original chat; do not retry.")
        return False
    except requests.exceptions.RequestException:
        print("Telegram: transport failure; delivery unknown. Do not retry.")
        return False
    try:
        payload = r.json()
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    status = r.status_code
    if status == 200 and payload.get("ok") is True:
        result = payload.get("result")
        if isinstance(result, dict) and type(result.get("message_id")) is int and result["message_id"] > 0:
            return True
        print("Telegram: no usable receipt; delivery unknown. Do not retry.")
        return False
    code = payload.get("error_code") if status == 200 and payload.get("ok") is False else status
    code = code if type(code) is int and 100 <= code <= 599 else 0
    # Use only fixed categories; never print exception, URL, destination, credentials or response body.
    if code == 403:
        desc=payload.get("description")
        desc=desc.casefold()[:500] if isinstance(desc,str) else ""
        if "blocked by the user" in desc: reason="recipient blocked the bot"
        elif "was kicked" in desc: reason="bot was removed"
        elif "not enough rights" in desc or "not enough permissions" in desc: reason="insufficient rights"
        else: reason="access denied; inspect the original bot/chat permissions"
    elif code == 401: reason="authorization rejected"
    elif code == 400: reason="invalid request or unavailable destination"
    elif code == 413: reason="upload too large"
    elif code == 429: reason="rate limited; no automatic retry"
    elif 300<=code<400: reason="redirect refused"
    else: reason="unexpected response; review the original chat before any manual action"
    print(f"Telegram: status {code}, {reason}.")
    return False


def send_telegram_message(text: str) -> bool:
    if not text or utf16_units(text)>MESSAGE_LIMIT:
        print("Telegram: text outside the safe limit; nothing sent.")
        return False
    return _post("sendMessage", json={"chat_id":os.environ.get(CHAT_ENV,""),"text":text,
                                      "link_preview_options":{"is_disabled":True}})


def send_telegram_video(video_path: str, caption: str) -> bool:
    if utf16_units(caption)>CAPTION_LIMIT:
        print("Telegram: caption outside the safe limit; nothing sent.")
        return False
    with open(video_path,"rb") as f:
        return _post("sendVideo",data={"chat_id":os.environ.get(CHAT_ENV,""),"caption":caption},
                     files={"video":f})


def deliver(video, caption, messages):
    if not send_telegram_video(str(video),caption):
        print("Video not confirmed; no accompanying texts sent. Do not rerun this episode.")
        return False
    for i,message in enumerate(messages):
        if not send_telegram_message(message):
            print(f"PARTIAL: video confirmed; {i}/{len(messages)} text parts confirmed. STOP; do not resend the video.")
            return False
    print(f"Telegram delivery confirmed: video and {len(messages)} separate text part(s).")
    return True


def main(output=Path("output")):
    if os.environ.get("GITHUB_RUN_ATTEMPT","1") != "1":
        print("Telegram: workflow rerun refused to prevent duplicate delivery. Check the original chat.")
        return 1
    video=output/"video.mp4"
    if not video.is_file():
        print("Video file unavailable; nothing sent.")
        return 1
    def read(name,default):
        p=output/name
        return p.read_text(encoding="utf-8") if p.is_file() else default
    try:
        caption,messages=plan(os.environ.get("TOPIC","random classic literature"),
                              read("tiktok.txt","No TikTok description available"),
                              read("instagram.txt","No Instagram description available"),read("hashtags.txt",""))
        return 0 if deliver(video,caption,messages) else 1
    except (OSError,ValueError):
        print("Telegram: local input error; check existing delivery before any manual action.")
        return 1


if __name__=="__main__":
    raise SystemExit(main())
