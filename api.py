"""
HTTP-сервис C-Insight. По умолчанию работет без сети и API ключа
"""

import json
import os
from hashlib import sha256
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from context import Module, ROOT
from provider import openrouter


VERSION = "candidate-v2"
MODE = os.getenv("C_INSIGHT_MODE", "replay")
if MODE not in {"replay", "live"}:
    raise ValueError("C_INSIGHT_MODE must be replay or live")

app = FastAPI(title="C-Insight", version=VERSION)
module = Module()
saved = {}
if MODE == "replay":
    path = ROOT / "artifacts" / VERSION / "candidate.jsonl"
    for row in map(json.loads, path.read_bytes().splitlines()):
        saved[row["request_sha256"]] = row["raw_lines"]


class Ask(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid", strict=True)
    line: int = Field(gt=0)
    symbol: str = Field(min_length=1, max_length=128)
    question: str = Field(min_length=1, max_length=1000)


class Answer(BaseModel):
    lines: list[int]
    version: str
    mode: str
    request_id: str


@app.middleware("http")
async def log_request(request: Request, call_next):
    start = perf_counter()
    request.state.request_id = uuid4().hex
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request.state.request_id
        return response
    finally:
        print(json.dumps({
            "request_id": request.state.request_id,
            "route": getattr(request.scope.get("route"), "path", "unknown"),
            "version": VERSION, "mode": MODE, "status": status,
            "latency_ms": round((perf_counter() - start) * 1000, 2),
            "question_chars": getattr(request.state, "chars", None),
            "line_count": getattr(request.state, "count", None),
        }), flush=True)


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={
        "detail": "Проверьте line, symbol и question",
        "request_id": request.state.request_id,
    })


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/version")
def version():
    return {"version": VERSION, "mode": MODE}


def predict(messages):
    if MODE == "replay":
        payload = json.dumps(messages, ensure_ascii=False).encode()
        key = sha256(payload).hexdigest()
        if key not in saved:
            raise HTTPException(404, "Нет сохранённого ответа на этот запрос")
        return saved[key]

    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise HTTPException(503, "Не задан ключ провайдера")
    model = os.getenv("OPENROUTER_MODEL", "openai/gpt-4.1-mini")
    try:
        return openrouter(model, messages, key)["lines"]
    except RuntimeError as exc:
        if str(exc) == "OpenRouter request timed out":
            raise HTTPException(504, "Истекло время ожидания провайдера") from None
        raise HTTPException(502, "Ошибка провайдера") from None


@app.post("/ask")
def ask(data: Ask, request: Request) -> Answer:
    request.state.chars = len(data.question)
    if data.line not in module.lines:
        raise HTTPException(422, "Строка отсутствует в активном коде")
    args = data.line, data.symbol, data.question
    try:
        messages = module.messages(*args, "candidate")
    except ValueError:
        raise HTTPException(422, "Строка вне активной функции") from None
    raw = predict(messages)
    lines = module.refine_lines(*args, raw)
    request.state.count = len(lines)
    return Answer(lines=lines, version=VERSION, mode=MODE, request_id=request.state.request_id)