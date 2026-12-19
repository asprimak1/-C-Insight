"""
Скрипт взаимодействия с OpenRouter
"""

import json
from http.client import HTTPException, HTTPSConnection
from time import perf_counter

TEMPERATURE = 0
TIMEOUT_SECONDS = 60
RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "source_lines",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"lines": {"type": "array", "items": {"type": "integer"}}},
            "required": ["lines"],
            "additionalProperties": False,
        },
    },
}


def openrouter(model: str, messages: list[dict], api_key: str) -> dict:
    """
    Функция отправляет запрос в OpenRouter

    Входные данные:
    model: id модели
    messages: список подготовленных сообщений
    api_key: API ключ
    """
    if not model or not model.strip() or not messages or not api_key or not api_key.strip():
        raise RuntimeError("OpenRouter requires a model, messages and API key")
    body = json.dumps({
        "model": model, "messages": messages, "temperature": TEMPERATURE,
        "provider": {"require_parameters": True}, "response_format": RESPONSE_FORMAT,
    }, ensure_ascii=False).encode("utf-8")
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    start = perf_counter()
    try:
        conn = HTTPSConnection("openrouter.ai", timeout=TIMEOUT_SECONDS)
        try:
            conn.request("POST", "/api/v1/chat/completions", body=body, headers=headers)
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"OpenRouter HTTP {response.status}")
            raw = response.read()
        finally:
            conn.close()
    except TimeoutError:
        raise RuntimeError("OpenRouter request timed out") from None
    except (OSError, HTTPException, ValueError):
        raise RuntimeError("OpenRouter connection failed") from None
    latency = round((perf_counter() - start) * 1000)

    try:
        data = json.loads(raw)
        choice = data["choices"][0]
        if "error" in data or choice.get("finish_reason") != "stop":
            raise ValueError
        answer = json.loads(choice["message"]["content"])
        lines = answer["lines"]
        if (set(answer) != {"lines"} or not isinstance(lines, list)
                or any(type(n) is not int or n < 1 for n in lines)):
            raise ValueError
        if not all(isinstance(data[k], str) and data[k].strip() for k in ("id", "model", "provider")):
            raise ValueError
        if type(data["created"]) is not int or not isinstance(data["usage"], dict):
            raise ValueError
        return {
            "lines": lines, "provider": data["provider"], "model": data["model"],
            "request_id": data["id"], "usage": data["usage"],
            "latency_ms": latency, "created": data["created"],
        }
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, RecursionError):
        raise RuntimeError("Invalid or incomplete OpenRouter response") from None
