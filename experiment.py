"""Сравнение двух способов подготовки контекста для анализа C-кода.

Baseline передаёт модели весь активный код модуля, а candidate — функции,
отобранные с помощью Tree-sitter. По умолчанию скрипт готовит сообщения
для обеих версий без обращения к OpenRouter.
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
            # Связываем сохранённый ответ с трассой MLflow.
            prediction["trace_id"] = root.trace_id

        return messages, prediction


def prepare(module, cases, *, trace=False):
    """Подготавливает сообщения для офлайн-режима."""

    batches = {version: [] for version in VERSIONS}

    for row in cases:
        for version in VERSIONS:
            messages, _ = run_one(module, row, version, trace=trace)
            batches[version].append((row["id"], messages))

    return batches


def execute(cases, module, model, key, out, *, trace=False):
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
    for version in VERSIONS:
        predictions = []
        total_chars = 0

        with (out / f"{version}.jsonl").open(
            "x", encoding="utf-8"
        ) as log:

            for row in cases:
                print(version, row["id"], flush=True)
                messages, prediction = run_one(
                    module,
                    row,
                    version,
                    model=model,
                    key=key,
                    trace=trace
                )

                total_chars += len(messages[1]["content"])
                actual_models.add(prediction["model"])

                log.write(json.dumps(prediction, ensure_ascii=False) + "\n")
                log.flush()

                if len(actual_models) != 1:
                    raise RuntimeError(
                        "The provider changed the model. "
                        "Comparison cancelled."
                    )

                predictions.append(prediction)

        print(version, total_chars, "user prompt characters")

        if len(cases) > 1:
            reports[version] = score(cases, predictions)
    if reports:
        save("comparison.json", reports)
        print(json.dumps(reports, indent=2))
        return 0 if reports["candidate"]["passed"] else 1
    print("Probe only. No release decision.")
    return 0


def main() -> int:
    """Выбирает режим эксперимента и запускает обе версии решения.

    Загружает вопросы из eval/cases.jsonl и анализирует исходный C-модуль.
    Флаг --case ограничивает проверку одним вопросом без решения о выпуске.

    В офлайн-режиме prepare() формирует сообщения и позволяет вывести их
    суммарный размер для каждой версии. С флагом --live функция execute()
    отправляет запросы через OpenRouter и сохраняет ответы в artifacts/.
    Для этого нужны переменные OPENROUTER_MODEL и OPENROUTER_API_KEY.
    При полном прогоне score() оценивает обе версии по всему набору.

    С флагом --trace MLflow записывает отдельную трассу для каждой пары
    вопроса и версии. В ней видна подготовка контекста, а при --live
    также вызов модели и оценка отдельного ответа.

    Возвращает 0 при успешной подготовке, завершении одиночной пробы
    или допуске кандидата и 1, если кандидат не прошёл проверку качества.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", help="Probe one ID with both prompt versions. No gate.")
    parser.add_argument("--live", action="store_true", help="Calls OpenRouter. May incur charges.")
    parser.add_argument("--trace", action="store_true", help="Trace each case and version in MLflow.")
    args = parser.parse_args()
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines()]
    if args.case:
        cases = [row for row in cases if row["id"] == args.case]
        if not cases:
            parser.error("Unknown case ID")

    module = Module()
    if args.trace:
        from tracking import setup_tracking
        setup_tracking()

    print(f"{len(cases)} cases, {len(module.functions)} active C functions")

    if args.case:
        q = cases[0]

        print(q["symbol"], q["line"], q["question"])
        print("Candidate functions:", ", ".join(module.retrieve(q["line"], q["symbol"])))

    # Офлайн-режим
    if not args.live:
        batches = prepare(module, cases, trace=args.trace)

        for version, batch in batches.items():
            size = sum(len(msg[1]["content"]) for _, msg in batch)
            print(version, size, "user prompt characters")

        print("Offline preparation only. No inference, no release decision.")
        return 0

    # Реальный эксперимент
    model = os.environ.get("OPENROUTER_MODEL", "").strip()
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()

    if not model or not key:
        parser.error("Set OPENROUTER_MODEL and OPENROUTER_API_KEY in this process.")

    out = ROOT / "artifacts" / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "-" + uuid4().hex[:8]
    )

    print("Run directory:", out)

    return execute(
        cases, module, model, key, out, trace=args.trace
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, OSError) as exc:
        sys.exit(f"Experiment incomplete: {exc}")
