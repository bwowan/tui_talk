"""
llm.py — запрос к локальной LLM. Общий модуль, сам не запускается.

Работает с llama-server (llama.cpp) и с любым сервером, у которого есть совместимый
с OpenAI адрес /v1/chat/completions. Нужна только стандартная библиотека Python.

Используют: translate.py, translate_voice.py, voice_chat.py.
"""
import http.client
import json
from urllib.parse import urlsplit

from . import config
from .i18n import tr

TIMEOUT = 120  # секунд ожидания очередного куска ответа: длинный промпт на процессоре разбирается долго


def add_url_arg(ap):
    """Параметр командной строки с адресом сервера."""
    ap.add_argument("-u", "--url", default=config.get("LLM_URL"),
                    help=tr("адрес LLM: llama-server или совместимый с OpenAI (по умолчанию %(default)s)"))


def stream_chat(url, body, on_socket=lambda sock: None):
    """Выдаёт ответ модели кусками, по мере генерации.

    body        поля запроса: messages, temperature, max_tokens и т. д.
    on_socket   получает сокет соединения. Закрыв его из другого потока, запрос можно
                прервать; llama-server заметит обрыв и перестанет генерировать.

    При ошибке сервера бросает ValueError, при обрыве связи — OSError.
    """
    u = urlsplit(url if "://" in url else "http://" + url)
    root = u.path.rstrip("/").removesuffix("/v1")  # адрес можно писать и с /v1 на конце
    connection = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    conn = connection(u.netloc, timeout=TIMEOUT)
    # cache_prompt: сервер не разбирает заново уже известное ему начало разговора
    data = json.dumps({**body, "stream": True, "cache_prompt": True})
    try:
        conn.connect()
        on_socket(conn.sock)
        conn.request("POST", root + "/v1/chat/completions", data, {"Content-Type": "application/json"})
        r = conn.getresponse()
        if r.status != 200:
            raise ValueError(f"HTTP {r.status}: {r.read(300).decode(errors='replace')}")
        # Ответ приходит как server-sent events: строки «data: {json}», в конце «data: [DONE]»
        for line in r:
            if not line.startswith(b"data:"):
                continue
            payload = line[5:].strip()
            if payload == b"[DONE]":
                break
            msg = json.loads(payload)
            if "error" in msg:
                raise ValueError(str(msg["error"]))
            for choice in msg.get("choices", []):
                if text := (choice.get("delta") or {}).get("content"):
                    yield text
    finally:
        conn.close()
