"""Read-only public-group readiness check for Classic PR #20. Default is offline."""
import argparse
import os
import re
import publish_classic as target  # pinned, non-secret destination; no publisher entry point runs on import

METHODS = frozenset(("getMe","getChat","getChatMember"))
def read(token,method,params=None):
    if method not in METHODS:raise ValueError("unsupported operation")
    return target.telegram(token,method,params)

def check(token,reader):
    if (target.CHAT_NAME,target.BOT)!=("klassika_roman","novokan_bot"):
        return "unexpected_pinned_target"
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+",token or ""):return "dedicated_credential_missing"
    # Never substitute the legacy private chat or credential. No user-controlled destination.
    try:
        me=reader(token,"getMe")
    except Exception:return "bot_unverified"
    if not isinstance(me,dict) or me.get("is_bot") is not True or str(me.get("username","")).casefold()!=target.BOT or type(me.get("id")) is not int:
        return "bot_mismatch"
    try:
        chat=reader(token,"getChat",{"chat_id":target.CHAT})
    except Exception:return "group_unverified"
    if (not isinstance(chat,dict) or chat.get("id")!=target.CHAT or chat.get("type")!="supergroup"
            or str(chat.get("username","")).casefold()!=target.CHAT_NAME):
        return "group_mismatch"
    try:
        member=reader(token,"getChatMember",{"chat_id":target.CHAT,"user_id":me["id"]})
    except Exception:return "membership_unverified"
    if not isinstance(member,dict) or not isinstance(member.get("user"),dict) or member["user"].get("id")!=me["id"]:
        return "membership_unverified"
    role=member.get("status")
    if role=="kicked" or role=="left" or (role=="restricted" and member.get("is_member") is False):
        return "bot_not_member"
    if role in ("administrator","creator"):return "rights_observed_no_post"
    if role=="restricted":
        if member.get("is_member") is not True:return "rights_unverified"
        perm=member.get("can_send_videos")
    elif role=="member":
        p=chat.get("permissions")
        perm=p.get("can_send_videos") if isinstance(p,dict) else None
    else:return "rights_unverified"
    return "rights_observed_no_post" if perm is True else "video_rights_denied" if perm is False else "rights_unverified"

def run(live,env=None,reader=read,emit=print):
    if not live:
        emit("Offline: no credentials read, no requests and no messages.");return 0
    env=os.environ if env is None else env
    flag=check(env.get("CLASSIC_DEDICATED_TELEGRAM_BOT_TOKEN",""),reader)
    emit(f"Readiness for @klassika_roman: {flag}. No post was sent or verified.")
    if flag=="rights_observed_no_post":return 0
    if flag in {"bot_not_member","video_rights_denied","bot_mismatch","group_mismatch","unexpected_pinned_target"}:return 1
    return 2
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-read-only",action="store_true",help="Allow three reads only, never send or claim")
    raise SystemExit(run(parser.parse_args().live_read_only))
