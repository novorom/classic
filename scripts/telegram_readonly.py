#!/usr/bin/env python3
"""Read-only Telegram delivery preflight. Default: offline; no third-party packages."""
import argparse
import http.client
import json
import os
import re
import sys

METHODS = frozenset(("getMe", "getChat", "getChatMember"))
MAX_BODY = 128 * 1024

# All messages are ours. Never include API descriptions, secrets, IDs, response data or exception strings.
MESSAGES = {
    "missing_config": "Нет настроенной пары CLASSIC_TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID. Не присылайте их в чат.",
    "invalid_config": "Формат существующего токена или адресата не распознан. Проверьте конфигурацию у владельца.",
    "bad_token": "API не принял авторизацию бота. Сверьте нужного бота и существующий секрет.",
    "kicked": "Telegram сообщает об исключении бота. Администратору следует проверить членство именно в согласованном чате.",
    "blocked": "Telegram сообщает о блокировке бота пользователем. Владелец личного чата может разблокировать бота.",
    "unstarted": "Бот не может начать личный диалог. Предполагаемый получатель должен сам открыть диалог с нужным ботом.",
    "not_member": "Бот не состоит в согласованном чате. Проверьте членство, не подменяйте адресата.",
    "chat_unavailable": "Указанный чат не найден либо недоступен этому боту. Сверьте исходного адресата.",
    "migrated": "Telegram сообщил о миграции группы. Проверьте идентификатор нового чата вручную; ничего не изменено.",
    "insufficient_rights": "Доступ на публикацию/отправку видео ограничен. Проверьте членство и права бота у администратора.",
    "access_denied": "API отказал в доступе, точная причина не установлена. Проверьте исходный чат и роль бота.",
    "rate_limited": "Telegram ограничил частоту запросов. Проверка остановлена без повторов.",
    "http_error": "Ошибка Telegram API. Диагноз о правах не установлен; не перезапускайте публикацию.",
    "bad_response": "Ответ Telegram неполон или не соответствует ожидаемому формату. Вывод о доступе не сделан.",
    "network_error": "Чтение не удалось из-за сети или TLS. Вывод о доступе не сделан.",
    "redirect_refused": "Перенаправление отвергнуто; секреты не передавались по новому адресу.",
    "target_mismatch": "Полученный адресат или участник не соответствует запросу. Проверка остановлена.",
    "unsupported_chat": "Тип чата не распознан. Не считайте доставку подтверждённой.",
    "rights_unknown": "Чат читается, но данных недостаточно, чтобы определить право отправки видео.",
    "private_readable": "Личный чат доступен для чтения. Это не доказывает возможность доставки сообщения.",
    "looks_allowed": "По доступным признакам чат и роль допускают отправку видео. Фактическая доставка не проверялась.",
    "unsafe_method": "Запрошенная операция не входит в список разрешённых чтений.",
    "unexpected": "Проверка остановлена без вывода технических подробностей.",
}


class Problem(Exception):
    def __init__(self, code, http_status=None):
        self.code = code if code in MESSAGES else "unexpected"
        self.http_status = http_status if type(http_status) is int and 100 <= http_status <= 599 else None
        super().__init__(self.code)


def classify(status, payload, method):
    d = payload if isinstance(payload, dict) else {}
    code = d.get("error_code", status)
    if type(code) is not int or not 100 <= code <= 599:
        code = status
    info = d.get("description", "")
    info = info[:500].casefold() if isinstance(info, str) else ""
    if code == 429: return Problem("rate_limited", code)
    if code == 401 or (method == "getMe" and code == 404): return Problem("bad_token", code)
    if code not in (400, 403): return Problem("http_error", code)
    if isinstance(d.get("parameters"),dict) and d["parameters"].get("migrate_to_chat_id"):
        return Problem("migrated", code)
    if "was blocked by the user" in info: return Problem("blocked", code)
    if "was kicked" in info: return Problem("kicked", code)
    if "can't initiate conversation" in info or "cannot initiate conversation" in info: return Problem("unstarted", code)
    if "not a member" in info: return Problem("not_member", code)
    if "not enough rights" in info or "not enough permissions" in info or "chat_write_forbidden" in info:
        return Problem("insufficient_rights", code)
    if "chat not found" in info: return Problem("chat_unavailable", code)
    return Problem("access_denied" if code == 403 else "http_error", code)


class Reader:
    def __init__(self, token, connection=http.client.HTTPSConnection):
        self._token, self._connection = token, connection

    def read(self, method, params):
        if method not in METHODS: raise Problem("unsafe_method")
        conn = self._connection("api.telegram.org", timeout=12)
        try:
            # GET-like Bot API methods over HTTPS POST; parameters stay outside the URL.
            conn.set_debuglevel(0)
            conn.request("POST", "/bot" + self._token + "/" + method, json.dumps(params),
                         {"Content-Type":"application/json","Accept":"application/json"})
            res = conn.getresponse(); status = res.status
            if 300 <= status < 400: raise Problem("redirect_refused", status)
            raw = res.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY: raise Problem("bad_response")
            try: d = json.loads(raw)
            except (ValueError, UnicodeDecodeError): d = None
            if not (200 <= status < 300): raise classify(status,d,method)
            if isinstance(d,dict) and d.get("ok") is False: raise classify(status,d,method)
            if not isinstance(d,dict) or d.get("ok") is not True or not isinstance(d.get("result"),dict):
                raise Problem("bad_response")
            return d["result"]
        except (OSError, http.client.HTTPException, UnicodeError):
            raise Problem("network_error") from None
        finally:
            conn.close()


def diagnose(config, reader_factory=Reader):
    token, destination = (config.get(k, "").strip() for k in ("CLASSIC_TELEGRAM_BOT_TOKEN","TELEGRAM_CHAT_ID"))
    if not token or not destination: raise Problem("missing_config")
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+",token) or not re.fullmatch(r"(?:-?[0-9]+|@[A-Za-z0-9_]+)",destination):
        raise Problem("invalid_config")
    reader = reader_factory(token)
    me = reader.read("getMe",{})
    bot_id = me.get("id")
    if type(bot_id) is not int or me.get("is_bot") is not True: raise Problem("bad_response")
    chat = reader.read("getChat",{"chat_id":destination}); chat_id=chat.get("id")
    if type(chat_id) is not int: raise Problem("bad_response")
    if destination.startswith("@"):
        aliases = chat.get("active_usernames",[])
        names = [chat.get("username")] + (aliases if isinstance(aliases,list) else [])
        if destination[1:].casefold() not in {n.casefold() for n in names if isinstance(n,str)}:
            raise Problem("target_mismatch")
    elif int(destination) != chat_id: raise Problem("target_mismatch")
    kind = chat.get("type")
    if kind == "private": return "private_readable"  # Membership API is not proof of private-message delivery.
    if kind not in ("group","supergroup","channel"): return "unsupported_chat"
    member=reader.read("getChatMember",{"chat_id":chat_id,"user_id":bot_id})
    user=member.get("user",{})
    if not isinstance(user,dict) or user.get("id")!=bot_id: raise Problem("target_mismatch")
    role=member.get("status")
    if role=="kicked": return "kicked"
    if role=="left" or (role=="restricted" and member.get("is_member") is False): return "not_member"
    if role=="creator": return "looks_allowed"
    if kind=="channel":
        if role=="administrator":
            can=member.get("can_post_messages")
            return "looks_allowed" if can is True else "insufficient_rights" if can is False else "rights_unknown"
        return "insufficient_rights" if role in ("member","restricted") else "rights_unknown"
    if role=="administrator": return "looks_allowed"
    if role=="restricted":
        if member.get("is_member") is not True: return "rights_unknown"
        can=member.get("can_send_videos")
    elif role=="member":
        p=chat.get("permissions")
        can=p.get("can_send_videos") if isinstance(p,dict) else None
    else: return "rights_unknown"
    return "looks_allowed" if can is True else "insufficient_rights" if can is False else "rights_unknown"


def run(live=False, config=None, reader_factory=Reader, emit=print):
    if not live:
        emit("Офлайн: запросов нет. Для отдельной проверки чтения используйте --live-read-only."); return 0
    http_status=None
    try: result=diagnose(os.environ if config is None else config,reader_factory)
    except Problem as e: result,http_status=e.code,e.http_status
    except Exception: result="unexpected"  # Never print an exception, request or raw response.
    emit("Результат: "+result+(" (HTTP "+str(http_status)+")" if http_status is not None else ""))
    emit(MESSAGES[result]); emit("Видео и сообщения не отправлялись. Права и адресат не менялись.")
    return 0 if result=="looks_allowed" else 2 if result in ("private_readable","rights_unknown","unsupported_chat") else 1


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-read-only",action="store_true",help="Allow only the three documented read-only Bot API methods")
    raise SystemExit(run(parser.parse_args().live_read_only))
