"""Publish the original Classic run artifact as one Instagram Reel, or inspect only."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

REPO = "novorom/classic"
SOURCE = ".github/workflows/daily-classic.yml"
MAX_VIDEO_BYTES = 300_000_000
API = "https://zernio.com/api/v1"
REEL = re.compile(r"https://(?:www\.)?instagram\.com/(?:reel|p)/[\w-]+/?\Z")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_run(run, run_id):
    require(
        str(run.get("id")) == run_id
        and run.get("path") == SOURCE
        and run.get("head_branch") == "main"
        and (run.get("head_repository") or {}).get("full_name") == REPO
        and (run.get("repository") or {}).get("full_name") == REPO
        and (run.get("event") == "schedule" or (
            run.get("event") == "workflow_dispatch"
            and run.get("display_title") == "Classic extra episode (YouTube, TikTok, Instagram)"
        ))
        and run.get("status") == "completed"
        and run.get("conclusion") == "success"
        and run.get("run_attempt") == 1,
        "Expected a first successful scheduled or explicitly opted-in Classic run from the original main branch.",
    )


def inspect(root, probe=None):
    if probe is None:
        probe = ffprobe
    video = root / "video.mp4"
    caption_file = root / "instagram.txt"
    require(all(p.is_file() and not p.is_symlink() for p in (video, caption_file)),
            "Original video.mp4 and instagram.txt must be in the same artifact.")
    require(0 < video.stat().st_size <= MAX_VIDEO_BYTES, "Original MP4 exceeds Reel size limit or is empty.")
    require(caption_file.stat().st_size <= 12_000, "Caption file is too large.")
    caption = caption_file.read_text(encoding="utf-8").strip()
    require(0 < len(caption) <= 2200, "Caption empty or exceeds 2,200 characters.")
    hashtag = re.compile(r"(?<!\w)#\w+")
    require(1 <= len(hashtag.findall(caption)) <= 5, "Caption must contain one to five hashtags.")
    require(any(char.isalpha() for char in hashtag.sub("", caption)),
            "Caption must include a description separate from its hashtags.")
    probe(video)
    return video, caption


def ffprobe(video):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration,format_name:stream=codec_type,codec_name,width,height",
         "-of", "json", str(video)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=15,
    )
    meta = json.loads(result.stdout)
    fmt = meta.get("format", {})
    streams = meta.get("streams", [])
    videos = [s for s in streams if s.get("codec_type") == "video"]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    require(
        "mp4" in fmt.get("format_name", "").split(",")
        and 3 <= float(fmt.get("duration", 0)) <= 900
        and len(videos) == 1 and videos[0].get("codec_name") == "h264"
        and videos[0].get("width", 0) > 0
        and videos[0].get("width", 0) * 16 == videos[0].get("height", 0) * 9
        and bool(audio) and all(s.get("codec_name") == "aac" for s in audio),
        "Expected the original portrait H.264/AAC MP4 with sound, 3 seconds to 15 minutes long.",
    )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Zernio:
    def __init__(self, token):
        self.token = token
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, method, path, body=None, headers=None):
        opts = {"Accept": "application/json", "Authorization": f"Bearer {self.token}"}
        if body is not None:
            opts["Content-Type"] = "application/json"
        opts.update(headers or {})
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(API + path, data=data, headers=opts, method=method)
        try:
            with self.opener.open(req, timeout=90) as response:
                return json.loads(response.read(4_000_000))
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"Zernio {method} {path.split('?')[0]} returned HTTP {error.code}; no retry.") from None
        except (urllib.error.URLError, TimeoutError, ValueError):
            raise RuntimeError(f"Unverified Zernio {method} {path.split('?')[0]} response; do not retry automatically.") from None

    def put(self, url, video):
        parsed = urllib.parse.urlsplit(url)
        require(
            parsed.scheme == "https"
            and parsed.hostname is not None
            and parsed.hostname.endswith(".r2.cloudflarestorage.com")
            and parsed.username is None and parsed.password is None and parsed.port in (None, 443),
            "Unexpected media storage destination.",
        )
        with video.open("rb") as stream:
            req = urllib.request.Request(
                url, data=stream, method="PUT",
                headers={"Content-Type": "video/mp4", "Content-Length": str(video.stat().st_size)},
            )
            try:
                with self.opener.open(req, timeout=90) as response:
                    require(response.status == 200, "Media upload did not return HTTP 200.")
            except (urllib.error.URLError, TimeoutError):
                raise RuntimeError("Storage did not confirm the MP4 upload; no post was created.") from None


def account_settings(account_id, expected_handle):
    require(bool(re.fullmatch(r"[a-fA-F0-9]{24}", account_id)), "Configure the exact Zernio account ID.")
    handle = expected_handle.removeprefix("@")
    require(bool(re.fullmatch(r"[A-Za-z0-9._]{1,30}", handle)), "Configure the exact Instagram handle.")
    return handle


def verify_account(api, account_id, expected_handle, billing_api=None):
    if billing_api is not None:
        # Anchor the separate read-only credential to the same Instagram account
        # before accepting an organization-wide billing snapshot.
        verify_identity(billing_api, account_id, expected_handle)
    usage = (billing_api if billing_api is not None else api).request("GET", "/usage")
    count = (usage.get("usage") or {}).get("connectedAccounts")
    require(usage.get("billingSystem") == "metronome" and usage.get("hasAccess") is True
            and type(count) is int and 1 <= count <= 2,
            "Could not verify the current two-account free allowance; no upload attempted.")
    verify_identity(api, account_id, expected_handle)


def verify_identity(api, account_id, expected_handle):
    handle = account_settings(account_id, expected_handle)
    accounts = api.request("GET", "/accounts?" + urllib.parse.urlencode({"search": account_id})).get("accounts")
    require(isinstance(accounts, list) and len(accounts) == 1, "Exact account was not uniquely verified.")
    account = accounts[0]
    if not isinstance(account, dict):
        raise ValueError("Invalid account response.")
    require(account.get("_id") == account_id and account.get("platform") == "instagram"
            and account.get("isActive") is True
            and str(account.get("username", "")).removeprefix("@").casefold() == handle.casefold(),
            "Instagram account ID, active status, or expected handle did not match.")


def publish(api, video, caption, run_id, account_id, expected_handle, billing_api=None):
    verify_account(api, account_id, expected_handle, billing_api)
    reference = f"{REPO}:instagram:{run_id}:{account_id}"
    existing = api.request("GET", "/posts?" + urllib.parse.urlencode(
        {"externalId": reference, "limit": 1}
    )).get("posts")
    require(isinstance(existing, list), "Could not verify post deduplication; no upload attempted.")
    if existing:
        return "Run already has a post record. No retry; inspect the existing post in Zernio."

    presign = api.request("POST", "/media/presign", {
        "filename": "video.mp4", "contentType": "video/mp4", "size": video.stat().st_size,
    })
    public = urllib.parse.urlsplit(presign.get("publicUrl", ""))
    require(public.scheme == "https" and public.netloc == "media.zernio.com"
            and public.path.endswith(".mp4") and not public.query and not public.fragment,
            "Unexpected public media URL from Zernio.")
    api.put(presign.get("uploadUrl", ""), video)
    result = api.request("POST", "/posts", {
        "externalId": reference,
        "content": caption,
        "mediaItems": [{"url": presign["publicUrl"], "type": "video"}],
        "platforms": [{"platform": "instagram", "accountId": account_id, "platformSpecificData": {"isAiGenerated": True}}],
        "publishNow": True,
    }, {"Idempotency-Key": str(uuid.uuid5(uuid.NAMESPACE_URL, reference))})
    platforms = (result.get("post") or {}).get("platforms")
    require(isinstance(platforms, list) and len(platforms) == 1
            and platforms[0].get("platform") == "instagram"
            and platforms[0].get("status") == "published"
            and isinstance(platforms[0].get("platformPostUrl"), str)
            and bool(REEL.fullmatch(platforms[0]["platformPostUrl"])),
            "Instagram publication was not confirmed. Inspect this run in Zernio; do not repost.")
    returned = platforms[0].get("accountId")
    if isinstance(returned, dict):
        returned = returned.get("_id")
    require(returned == account_id, "Confirmation did not match the requested account; do not retry.")
    return "Published Reel: " + platforms[0]["platformPostUrl"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-json", type=Path)
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--publish", action="store_true", help="Scheduled workflow only; default is offline validation.")
    parser.add_argument("--check-billing", action="store_true", help="GET-only verification; never uploads or publishes.")
    args = parser.parse_args()
    require(bool(re.fullmatch(r"[0-9]+", args.run_id)), "Invalid run ID.")
    if args.check_billing:
        require(args.artifact is None and args.run_json is None and not args.publish
                and os.getenv("GITHUB_REPOSITORY") == REPO
                and os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
                and os.getenv("GITHUB_REF") == "refs/heads/main",
                "Billing verification is a read-only manual action from the trusted branch.")
        billing_key = os.getenv("ZERNIO_BILLING_READ_KEY", "").strip()
        require(bool(billing_key), "The separate read-only billing key is not configured.")
        reader = Zernio(billing_key)
        verify_account(reader, os.getenv("CLASSIC_ZERNIO_INSTAGRAM_ACCOUNT_ID", ""),
                       os.getenv("CLASSIC_INSTAGRAM_EXPECTED_HANDLE", ""))
        print("Read-only verification passed: exact Instagram account and current free allowance. Nothing uploaded.")
        return
    if args.run_json is not None:
        require(args.artifact is None and not args.publish, "Run JSON mode is only for input validation.")
        validate_run(json.loads(args.run_json.read_text()), args.run_id)
        print("Trusted Classic run validated.")
        return
    require(args.artifact is not None, "A downloaded artifact path is required.")
    video, caption = inspect(args.artifact)
    if not args.publish:
        print("Dry run: original MP4 and Instagram caption validated. Nothing uploaded or posted.")
        return
    require(
        os.getenv("CLASSIC_INSTAGRAM_PUBLISH_ENABLED") == "true"
        and os.getenv("GITHUB_REPOSITORY") == REPO
        and os.getenv("GITHUB_EVENT_NAME") == "workflow_run"
        and os.getenv("GITHUB_RUN_ATTEMPT") == "1",
        "Publishing requires the first automatic run and explicit activation.",
    )
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    validate_run(event.get("workflow_run") or {}, args.run_id)
    key = os.getenv("CLASSIC_ZERNIO_API_KEY", "")
    require(bool(key.strip()), "Zernio API key is not configured.")
    billing_key = os.getenv("ZERNIO_BILLING_READ_KEY", "").strip()
    print(publish(Zernio(key), video, caption, args.run_id,
                  os.getenv("CLASSIC_ZERNIO_INSTAGRAM_ACCOUNT_ID", ""),
                  os.getenv("CLASSIC_INSTAGRAM_EXPECTED_HANDLE", ""),
                  Zernio(billing_key) if billing_key else None))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        # Never echo HTTP bodies, tokens, signed URLs or service traceback.
        print(f"Stopped: {error}", file=sys.stderr)
        raise SystemExit(1) from None
