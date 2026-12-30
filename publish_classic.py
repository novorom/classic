"""New Classic group publisher. Never releases its claim after an attempted delivery."""
import hashlib
import http.client
import json
import os
import pathlib
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from youtube_release_proof import PublicationUnconfirmed, verify_publication

REPO = "novorom/classic"
WORKFLOW = ".github/workflows/daily-classic.yml"
CHAT = -1005680487660
CHAT_NAME = "klassika_roman"
BOT = "novokan_bot"
YOUTUBE_CHANNEL = "https://www.youtube.com/@Cl%C3%A1sicos_en_Corto"
MAX_BYTES = 49_000_000


class Stopped(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Stopped(reason)


def parse_date(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def source(event, default_branch, cutoff, now):
    run = event["workflow_run"]
    created = parse_date(run["created_at"])
    require(event["action"] == "completed" and run["conclusion"] == "success"
            and run["event"] == "schedule" and run["run_attempt"] == 1
            and run["head_repository"]["full_name"].lower() == REPO
            and run["head_branch"] == default_branch
            and run["path"] == WORKFLOW
            and re.fullmatch(r"[a-f0-9]{40}", run["head_sha"])
            and isinstance(run["id"], int) and run["id"] > 0, "source not eligible")
    require(cutoff <= created <= now and now - created <= timedelta(hours=12),
            "source no longer fresh or before activation")
    return run


def request(host, path, body=None, headers=None, method=None):
    connection = http.client.HTTPSConnection(host, timeout=100)
    try:
        connection.request(method or ("POST" if body is not None else "GET"), path, body,
                           headers or {})
        response = connection.getresponse()
        return response.status, json.loads(response.read(4_000_000))
    except (OSError, ValueError, http.client.HTTPException):
        raise Stopped("remote request failed; do not retry an uncertain delivery") from None
    finally:
        connection.close()


def telegram(token, method, params=None, *, body=None, content_type=None):
    if params is not None:
        body = urlencode(params).encode()
        content_type = "application/x-www-form-urlencoded"
    status, data = request("api.telegram.org", "/bot" + token + "/" + method, body,
                           {"Content-Type": content_type} if content_type else {})
    require(status == 200 and data.get("ok") is True, "Telegram rejected " + method)
    return data["result"]


def preflight(token):
    me = telegram(token, "getMe")
    require(me.get("is_bot") is True and me.get("username", "").lower() == BOT,
            "protected credential is not @" + BOT)
    chat = telegram(token, "getChat", {"chat_id":CHAT})
    require(chat.get("id") == CHAT and chat.get("username", "").lower() == CHAT_NAME
            and chat.get("type") == "supergroup", "destination does not match the pinned group")
    member = telegram(token, "getChatMember", {"chat_id":CHAT, "user_id":me["id"]})
    require(member.get("user", {}).get("id") == me["id"], "membership identity mismatch")
    state = member.get("status")
    allowed = (state in ("administrator", "creator")
               or (state == "member" and chat.get("permissions", {}).get("can_send_videos") is True)
               or (state == "restricted" and member.get("is_member") is True
                   and member.get("can_send_videos") is True))
    require(allowed, "bot lacks video posting permission")


def claim(gh, key, sha):
    ref = "refs/tags/classic-telegram-ledger/" + key
    headers = {"Authorization": "Bearer " + gh, "User-Agent": "classic-publisher",
               "Content-Type":"application/json", "Accept":"application/vnd.github+json"}
    status, data = request("api.github.com", "/repos/" + REPO + "/git/refs",
                           json.dumps({"ref": ref, "sha": sha}).encode(), headers)
    if status != 201:
        status, _ = request("api.github.com", "/repos/" + REPO + "/git/ref/" + ref[5:],
                            headers=headers)
        if status == 200:
            return False
        raise Stopped("persistent ledger unavailable; no send")
    require(data.get("ref") == ref and data.get("object", {}).get("sha") == sha,
            "persistent ledger response did not match; no send")
    return True


def send(token, contents, caption):
    boundary = uuid.uuid4().hex
    parts = []
    for key, value in {"chat_id": str(CHAT), "caption": caption, "supports_streaming": "true"}.items():
        parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'
                      f'{value}\r\n').encode())
    parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="video"; '
                  'filename="classic.mp4"\r\nContent-Type: video/mp4\r\n\r\n').encode())
    parts.extend((contents, f'\r\n--{boundary}--\r\n'.encode()))
    result = telegram(token, "sendVideo", body=b"".join(parts),
                      content_type="multipart/form-data; boundary=" + boundary)
    require(result.get("chat", {}).get("id") == CHAT and result.get("video") and
            isinstance(result.get("message_id"), int) and result["message_id"] > 0,
            "unconfirmed Telegram receipt; claim retained")
    return "https://t.me/" + CHAT_NAME + "/" + str(result["message_id"])


def deliver(run, token, gh, video, youtube_id, title=""):
    require(re.fullmatch(r"[A-Za-z0-9_-]{11}", youtube_id or ""), "YouTube publication is not confirmed")
    require(re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token), "protected token unavailable")
    require(video.is_file() and not video.is_symlink() and 16 < video.stat().st_size <= MAX_BYTES,
            "missing or oversized MP4; no send")
    contents = video.read_bytes()
    require(contents[4:8] == b"ftyp" and len(contents) <= MAX_BYTES, "invalid MP4; no send")
    preflight(token)
    digest = hashlib.sha256(contents).hexdigest()
    if not claim(gh, "run-" + str(run["id"]), run["head_sha"]):
        return "Run already claimed; no send"
    if not claim(gh, "youtube-" + youtube_id, run["head_sha"]):
        return "YouTube video already claimed; no send"
    if not claim(gh, "video-" + digest, run["head_sha"]):
        return "Video already claimed; no send"
    title = " ".join(title.split())[:180]
    caption = "📚 Clásica en corto" + ("\n\n" + title if title else "")
    link = send(token, contents, caption)
    message_id = link.rsplit("/", 1)[-1]
    require(claim(gh, f"confirmed/{run['id']}/{message_id}", run["head_sha"]),
            "Telegram confirmed post but audit receipt could not be saved; do not retry")
    return link


def main():
    try:
        require(os.environ["GITHUB_REPOSITORY"].lower() == REPO, "wrong repository")
        require(os.environ.get("CLASSIC_TELEGRAM_ENABLED") == "true"
                and os.environ.get("CLASSIC_TELEGRAM_LEGACY_ISOLATED") == "true"
                and os.environ.get("GITHUB_EVENT_NAME") == "workflow_run"
                and os.environ.get("GITHUB_RUN_ATTEMPT") == "1", "live gate is closed")
        event = json.loads(pathlib.Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        run = source(event, event["repository"]["default_branch"],
                     parse_date(os.environ["CLASSIC_TELEGRAM_ENABLE_AFTER"]),
                     datetime.now(timezone.utc))
        youtube_id = verify_publication(REPO, run["id"], YOUTUBE_CHANNEL, os.environ["GH_TOKEN"])
        root = pathlib.Path(os.environ.get("CLASSIC_ARTIFACT_PATH", "artifact"))
        # Always attach only the one rendered MP4. Captions are not shell/code.
        paths = [p for p in (root / "video.mp4", root / "output" / "video.mp4") if p.exists()]
        require(len(paths) == 1, "unique Classic video not found")
        meta = paths[0].with_name("metadata.json")
        title = ""
        if meta.is_file() and meta.stat().st_size <= 100_000:
            title = json.loads(meta.read_text()).get("title", "")
            if not isinstance(title, str):
                title = ""
        print(deliver(run, os.environ.get("CLASSIC_DEDICATED_TELEGRAM_BOT_TOKEN", ""),
                      os.environ["GH_TOKEN"], paths[0], youtube_id, title))
    except (Stopped, PublicationUnconfirmed) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (KeyError, ValueError, TypeError, OSError):
        print("Invalid configuration, source or artifact; no retry", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
