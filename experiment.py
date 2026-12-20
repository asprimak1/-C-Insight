"""
Основной управляющий модуль

# Получаем проверочные вопросы
cases = load_cases()

# Анализируем исходный код
module = Module()

# Готовим две версии контекста
batches = prepare(module, cases)

# Вызываем модель
predictions = execute(...)

# Рассчитываем качество и проверяем по установленным порогам
results = score(cases, predictions)
"""

import argparse
import hashlib
import json
import os
import sys
from contextlib import nullcontext
from datetime import datetime, timezone
from uuid import uuid4

from context import Module, ROOT, SOURCE_SHA, SYSTEM
from provider import openrouter, TEMPERATURE
from scoring import CASES, score

VERSIONS = ("baseline", "candidate")


def digest(blob):
    return hashlib.sha256(blob).hexdigest()

def trace_span(name, enabled, kind="CHAIN"):
    """Создаёт Span при включённой трассировке."""

    if not enabled:
        return nullcontext()

    import mlflow
    return mlflow.start_span(name, span_type=kind)

def run_one(module, row, version, *, model=None, key=None, trace=False):
    """Обрабатывает один вопрос для одной версии решения."""

    with trace_span("analyze_variable", trace) as root:
        if trace:
            root.set_inputs({
                "case_id": row["id"],
                "version": version,
                "mode": "prepare" if model is None else "live",
                "model": model,
            })

        # 1. Подготовка контекста
        with trace_span("prepare_context", trace) as ctx:

            messages = module.messages(
                row["line"],
                row["symbol"],
                row["question"],
                version
            )

            info = {
                "user_prompt_chars": len(messages[1]["content"])
            }

            if trace:
                ctx.set_outputs(info)

        # Офлайн-режим
        if model is None:
            if trace:
                root.set_outputs(info)

            return messages, None

        # 2. Запрос к языковой модели
        with trace_span("llm_request", trace, "LLM") as llm:

            if trace:
                llm.set_inputs({"model": model, **info})

            result = openrouter(model, messages, key)

            if trace:
                llm.set_outputs({"lines": result["lines"], "latency_ms": result.get("latency_ms")})

        # Формирование результата
        prediction = {
            "id": row["id"],
            "version": version,
            "request_sha256": digest(
                json.dumps(messages, ensure_ascii=False).encode()
            ),
            **result,
        }

        # 3. Оценка отдельного ответа
        if trace:
            with trace_span("evaluate", trace, "EVALUATOR") as ev:

                report = score([row], [prediction])
                ev.set_outputs({k: report[k] for k in ("tp", "fp", "fn")})

            root.set_outputs({"lines": result["lines"]})
            prediction["trace_id"] = root.trace_id # связывает сохраненный ответ с конкретной трассов MLflow

        return messages, prediction

def prepare(module, cases):
    batches = {version: [] for version in VERSIONS}
    for row in cases:
        for version in VERSIONS:
            messages = module.messages(row["line"], row["symbol"], row["question"], version)
            batches[version].append((row["id"], messages))
    return batches


def execute(cases, batches, model, key, out):
    out.mkdir(parents=True, exist_ok=False)
    metadata = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "requested_model": model, "temperature": TEMPERATURE,
        "eval_sha256": digest(CASES.read_bytes()), "source_sha256": SOURCE_SHA,
        "system_sha256": digest(SYSTEM.encode()),
        "code_sha256": {name: digest((ROOT / name).read_bytes())
                        for name in ("context.py", "experiment.py", "provider.py", "scoring.py")},
        "python": sys.version, "dependencies": (ROOT / "requirements.txt").read_text().splitlines(),
    }

    def save(name, value):
        (out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

    save("metadata.json", metadata)
    actual_models = set()
    reports = {}
    for version, batch in batches.items():
        predictions = []
        with (out / f"{version}.jsonl").open("x", encoding="utf-8") as log:
            for case_id, messages in batch:
                print(version, case_id, flush=True)
                result = openrouter(model, messages, key)
                actual_models.add(result["model"])
                prediction = {"id": case_id, "version": version,
                              "request_sha256": digest(json.dumps(messages, ensure_ascii=False).encode()),
                              **result}
                log.write(json.dumps(prediction, ensure_ascii=False) + "\n")
                log.flush()
                if len(actual_models) != 1:
                    raise RuntimeError("The provider changed the model. Comparison cancelled.")
                predictions.append(prediction)
        if len(cases) > 1:
            reports[version] = score(cases, predictions)
    if reports:
        save("comparison.json", reports)
        print(json.dumps(reports, indent=2))
        return 0 if reports["candidate"]["passed"] else 1
    print("Probe only. No release decision.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", help="Probe one ID with both prompt versions. No gate.")
    parser.add_argument("--live", action="store_true", help="Calls OpenRouter. May incur charges.")
    parser.add_argument("--trace", action="store_true", help="Trace context preparation in MLflow")
    args = parser.parse_args()
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines()]
    if args.case:
        cases = [row for row in cases if row["id"] == args.case]
        if not cases:
            parser.error("Unknown case ID")
    module = Module()
    # trace
    scope = nullcontext() # использование with при отключенной трассировке
    if args.trace:
        import mlflow
        from tracking import setup_tracking

        setup_tracking()
        scope = mlflow.start_span("prepare_context") # начал отслеживать операции для trace (для обеих версий)

    with scope as span:
        if span is not None:
            span.set_inputs({
                "case_ids": [row["id"] for row in cases] # сохраняет входы
            })

        batches = prepare(module, cases)
        sizes = {
            version: sum(
                len(msg[1]["content"]) for _, msg in batch
            )
            for version, batch in batches.items()
        }

        if span is not None:
            span.set_outputs({ # сохраняет выходы
                "user_prompt_chars": sizes
            })

    print(f"{len(cases)} cases, {len(module.functions)} active C functions")

    for version, size in sizes.items():
        print(version, size, "user prompt characters")
    if args.case:
        q = cases[0]
        print(q["symbol"], q["line"], q["question"])
        print("Candidate functions:", ", ".join(module.retrieve(q["line"], q["symbol"])))
    if not args.live:
        print("Offline preparation only. No inference, no release decision.")
        return 0
    model = os.environ.get("OPENROUTER_MODEL", "").strip()
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not model or not key:
        parser.error("Set OPENROUTER_MODEL and OPENROUTER_API_KEY in this process.")
    out = ROOT / "artifacts" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    print("Run directory:", out)
    return execute(cases, batches, model, key, out)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, OSError) as exc:
        sys.exit(f"Experiment incomplete: {exc}")
