"""Проверяет конфигурацию API в отдельном процессе без ключа OpenRouter."""

import json
import os
import socket
import sys
from threading import Thread
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import uvicorn

from scoring import CASES
from smoke import main as smoke


def check_unavailable(port):
    """Провайдер не настроен. API должен вернуть 503, хотя /health доступен."""
    base = f"http://127.0.0.1:{port}"
    with urlopen(base + "/health", timeout=5) as response:
        assert json.load(response)["status"] == "ok"
    with urlopen(base + "/version", timeout=5) as response:
        version = json.load(response)
        assert version == {"version": "candidate-v2", "mode": "live"}

    cases = map(json.loads, CASES.read_bytes().splitlines())
    case = next(c for c in cases if c["id"] == "D06")
    body = {k: case[k] for k in ("line", "symbol", "question")}
    request = Request(base + "/ask", data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=5):
            raise AssertionError("Ожидался HTTP 503")
    except HTTPError as exc:
        if exc.code != 503 or not exc.headers.get("X-Request-ID"):
            raise
        assert json.load(exc)["detail"] == "Не задан ключ провайдера"
        print("EXPECTED /ask D06 503", exc.headers["X-Request-ID"])


def check(mode):
    if mode not in {"replay", "live"}:
        raise ValueError("Выбери replay или live")
    os.environ["C_INSIGHT_MODE"] = mode
    os.environ["OPENROUTER_API_KEY"] = ""
    os.environ["NO_PROXY"] = "127.0.0.1"

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config("api:app", log_level="error", access_log=False)
        server = uvicorn.Server(config)
        worker = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = monotonic() + 15
            while not server.started:
                if not worker.is_alive() or monotonic() > deadline:
                    raise RuntimeError("API не запустился")
                sleep(0.05)
            if mode == "replay":
                smoke(port)
            else:
                check_unavailable(port)
        finally:
            server.should_exit = True
            worker.join(timeout=5)


if __name__ == "__main__":
    check(sys.argv[1])
