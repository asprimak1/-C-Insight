"""Проверка сервиса снаружи контейнера через HTTP без ключа."""

import json
import sys
from pathlib import Path
from time import monotonic, sleep
from urllib.request import Request, urlopen


def main(port):
    base = f"http://127.0.0.1:{port}"
    deadline = monotonic() + 30
    while True:
        try:
            with urlopen(base + "/health", timeout=2) as response:
                if json.load(response).get("status") == "ok":
                    break
        except OSError:
            pass
        if monotonic() >= deadline:
            raise SystemExit("FAIL /health")
        sleep(1)
    print("OK /health")

    with urlopen(base + "/version", timeout=5) as response:
        version = json.load(response)
    if version.get("version") != "candidate-v2" or version.get("mode") != "replay":
        raise SystemExit("FAIL /version")
    print("OK /version", version)

    path = Path(__file__).parent / "eval" / "cases.jsonl"
    case = next(c for c in map(json.loads, path.read_bytes().splitlines()) if c["id"] == "D06")
    body = {k: case[k] for k in ("line", "symbol", "question")}
    request = Request(base + "/ask", data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        answer = json.load(response)
        request_id = response.headers.get("X-Request-ID")
    if (not request_id or request_id != answer.get("request_id")
            or answer.get("version") != version["version"]
            or answer.get("mode") != version["mode"]
            or sorted(answer.get("lines", [])) != sorted(case["expected_lines"])):
        raise SystemExit("FAIL /ask D06")
    print("OK /ask D06", answer["lines"], "request_id", request_id)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 8001)
