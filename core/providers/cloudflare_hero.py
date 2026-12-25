"""Opt-in two-still experiment. No external files, no retries or account setup."""
from __future__ import annotations

import base64
import binascii
from datetime import date, datetime, timezone
from io import BytesIO
import hashlib
import json
import re
from typing import Mapping

from PIL import Image, UnidentifiedImageError
import requests

from core.providers.cf_daily_lane import DailyLane
from core.utils.image import cover_resize, is_usable_illustration

MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
SIZE = (720, 1280)
MAX_JSON = 9_000_000


def approved(env: Mapping[str, str], today: date) -> bool:
    # Scoped confirmation of existing Workers Free account. This is not a billing API.
    # Require re-check before use if account changes or the short confirmation expires.
    account = env.get("CLASSIC_CF_ACCOUNT_ID", "")
    if not (env.get("CLASSIC_CF_HERO") == "1"
            and re.fullmatch(r"[a-fA-F0-9]{32}", account)
            and env.get("CLASSIC_CF_CONFIRMED_FREE_ACCOUNT") == account
            and env.get("CLASSIC_CF_TOKEN", "").strip()
            and env.get("GITHUB_RUN_ATTEMPT", "1") == "1"):
        return False
    try:
        age = (today - date.fromisoformat(env.get("CLASSIC_CF_FREE_CHECKED_UTC", ""))).days
        return 0 <= age < 7
    except ValueError:
        return False


# Never forward raw plot, author, dialogue, arbitrary prompt, URL, photo or user identifiers.
# An eligible English scene contributes ONLY these controlled concept labels to the provider.
_OBJECTS = ("letter","envelope","notebook","book","inkwell","quill","paper","map","key","watch",
 "clock","mirror","window","door","coat","candle","lamp","coin","ring","ribbon","glove","scarf",
 "cup","teapot","glasses","ticket","boots","desk","chair","portrait frame","suitcase","train",
 "bridge","road","garden","street","sled","snow","river","forest","shore","boat","field","tree")
_SETTINGS = ("station","study","library","market","kitchen","courtyard","room","platform","hall",
 "village","square","park","street","valley","riverbank","theater","garden","forest","shore","road")
def private_safe_art_brief(source,slot):
    if not isinstance(source,str) or len(source)>1600:return ""
    normalized=" "+" ".join(re.findall(r"[a-z]+",source.lower()))+" "
    # Intersection with a fixed, non-personal vocabulary; never return source substrings.
    def matched(values):return [v for v in values if " "+v+" " in normalized or " "+v+"s " in normalized]
    objects=matched(_OBJECTS); places=matched(_SETTINGS)
    if not objects and not places:return ""
    focus=", ".join(objects[:2] or places[:1]); setting=", ".join(places[:1])
    details=matched(("torn","folded","unopened","locked","broken","empty","abandoned","frosted","falling","open","faded","crumpled","burnished","worn","shattered","glowing","windblown"))
    shot="Extreme detail framing, one foreground motif" if slot=="opening" else "Medium-wide reveal, clear cause and consequence"
    return (f"{shot}: {focus}. "+(f"Setting: {setting}. " if setting else "")+
        (f"Visible condition: {details[0]}. " if details else "")+
        "Anonymous, face-free literary illustration; one coherent muted ink-and-ochre palette, "
        "side light, negative space below the focal point, vertical composition. "
        "No depictions of identifiable people; no readable text, numbers, logos or signatures.")

class CloudflareHero:
    def __init__(self, account, token, local, size, logger, lane, transport=None, approved_reference_sha=""):
        self._url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}"
        self._token = token
        self.local, self.size, self.logger = local, size, logger
        self._transport = transport or requests.post
        self._seen = set()
        self._closed = False
        self._reference = None
        self._lane = lane
        self._approved_reference_sha = approved_reference_sha

    @classmethod
    def from_env(cls, env, local, size, logger):
        if not approved(env, datetime.now(timezone.utc).date()):
            return None
        lane=DailyLane(env,"classic")
        if not lane.eligible():return None
        return cls(env["CLASSIC_CF_ACCOUNT_ID"],env["CLASSIC_CF_TOKEN"],local,size,logger,lane,
                   approved_reference_sha=env.get("CLASSIC_APPROVED_NO_PII_FRAME_SHA256",""))

    def disable(self):
        self._closed=True
        self._reference=None

    def try_frame(self, slot, prompt):
        # The two fixed slots of this episode instance are the budget. Consume before network.
        if self._closed or slot not in ("opening", "turn") or slot in self._seen or len(self._seen) >= 2:
            return None
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 1600:
            return None
        prompt=private_safe_art_brief(prompt,slot)
        if not prompt or not self._lane.claim(slot):return None
        self._seen.add(slot)
        fields = {"prompt": (None, prompt),
                  "width": (None, str(SIZE[0])), "height": (None, str(SIZE[1]))}
        # Only a downscaled, metadata-stripped image generated and screened by this instance.
        # No arbitrary bytes, URLs, paths or environment-supplied reference can enter the request.
        if slot == "turn" and self._reference is not None:
            fields["input_image_0"] = ("first-shot.jpg", self._reference, "image/jpeg")
        try:
            with self._transport(self._url, files=fields,
                    headers={"Authorization":"Bearer " + self._token},
                    timeout=(5, 65), allow_redirects=False, stream=True) as resp:
                if resp.status_code != 200:
                    raise ValueError("provider refused")
                body = bytearray()
                for part in resp.iter_content(64 * 1024):
                    if len(body) + len(part) > MAX_JSON:
                        raise ValueError("oversized response")
                    body.extend(part)
            data = json.loads(body)
            if not isinstance(data,dict) or data.get("success") is not True:
                raise ValueError("missing success")
            encoded = (data.get("result") or {}).get("image")
            if not isinstance(encoded, str):
                raise ValueError("missing image")
            raw = base64.b64decode(encoded, validate=True)
            with Image.open(BytesIO(raw)) as im:
                if im.size != SIZE or im.format not in ("PNG","JPEG","WEBP") or getattr(im,"n_frames",1) != 1:
                    raise ValueError("unexpected image")
                source=im.convert("RGB")
                source.info.clear()
            image=cover_resize(source,self.size)
            if not is_usable_illustration(image) or not self.local.is_safe_image(image):
                raise ValueError("failed local checks")
            if slot == "opening":
                source.thumbnail((270,480),Image.Resampling.LANCZOS)
                b=BytesIO(); source.save(b,format="JPEG",quality=80,optimize=True)
                thumb=b.getvalue()
                if (re.fullmatch(r"[a-f0-9]{64}",self._approved_reference_sha or "")
                        and hashlib.sha256(thumb).hexdigest()==self._approved_reference_sha):
                    self._reference=thumb  # exact owner-reviewed, no-PII bytes of this generated opening only
            return image
        except (ValueError,TypeError,AttributeError,OSError,KeyError,RuntimeError,ImportError,
                requests.RequestException,binascii.Error,UnidentifiedImageError,Image.DecompressionBombError):
            # Neither errors, response bodies, prompts, headers nor keys are logged.
            self._closed=True
            self.logger.warning("Optional hero provider unavailable; using local illustrations for this episode.")
            return None

def for_episode(env,local,size,logger,*,external_story=False,explicit_topic=False):
    if external_story or explicit_topic:return None
    return CloudflareHero.from_env(env,local,size,logger)
