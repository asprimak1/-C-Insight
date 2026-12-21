"""Регистрация промпта Candidate v2 после проверки на сохранённых ответах."""

import json
from hashlib import sha256

import mlflow

from context import SYSTEM
from provider import RESPONSE_FORMAT
from replay import OUTPUT, SOURCE_RUN, replay
from tracking import load_results, register_run, setup_tracking


NAME = "c_insight"
TEMPLATE = [
    {"role": "system", "content": SYSTEM},
    {
        "role": "user",
        "content": "bme280.c, строка {{line}}, символ {{symbol}}. {{question}}\n\n{{source}}",
    },
]


def _find_run(client, experiment_id, condition):
    runs = client.search_runs(
        [experiment_id],
        filter_string=f"attributes.status = 'FINISHED' AND {condition}",
        max_results=1,
    )
    return runs[0] if runs else None


def _check_link(client, run_id, version):
    """Проверяет версию промпта и ссылки в обе стороны."""
    prompt = client.get_prompt_version(NAME, version)
    tags = client.get_run(run_id).data.tags
    linked = json.loads(tags.get("mlflow.linkedPrompts", "[]"))
    if (not prompt or prompt.template != TEMPLATE or prompt.tags.get("run_id") != run_id
            or {"name": NAME, "version": str(version)} not in linked):
        raise RuntimeError("Не удалось подтвердить связь промпта с Run")
    return prompt


def publish():
    """Регистрирует промпт один раз для неизменных входных данных и результатов."""
    report = replay(SOURCE_RUN, OUTPUT)
    if not report["passed"]:
        raise SystemExit("Допуск не получен. Регистрация отменена.")

    meta, rows = load_results(OUTPUT / "candidate.jsonl")
    experiment_id = setup_tracking().experiment_id
    client = mlflow.MlflowClient()
    source = _find_run(
        client, experiment_id,
        f"tags.source_run = '{SOURCE_RUN.name}' AND params.version = 'candidate' "
        f"AND tags.eval_sha256 = '{meta['eval_sha256']}' AND tags.run_type = 'full'",
    )
    # При первом запуске на другой машине импортируем сохранённую генерацию.
    source_id = source.info.run_id if source else register_run(SOURCE_RUN / "candidate.jsonl")
    config = {"model_name": rows[0]["model"], "temperature": meta["temperature"]}
    schema = RESPONSE_FORMAT["json_schema"]["schema"]
    payload = json.dumps([source_id, meta, rows, TEMPLATE, config, schema], sort_keys=True)
    key = sha256(payload.encode()).hexdigest()
    previous = _find_run(client, experiment_id, f"tags.release_sha256 = '{key}'")
    if previous:
        run_id = previous.info.run_id
        prompt = _check_link(client, run_id, previous.data.tags["prompt_version"])
    else:
        with mlflow.start_run(run_name="candidate-v2-replay") as run:
            run_id = run.info.run_id
            mlflow.log_params({
                "version": "candidate-v2", "model": rows[0]["model"],
                "temperature": meta["temperature"], "n_cases": len(rows),
            })
            # Стоимость и задержки из JSONL относятся к исходному запуску.
            metrics = {k: report[k] for k in ("precision", "recall", "tp", "fp", "fn")}
            mlflow.log_metrics({**metrics, "api_calls": 0, "cost_usd": 0.0})
            mlflow.set_tags({
                "source": "replay", "source_run": SOURCE_RUN.name, "source_run_id": source_id,
                "run_type": "full", "quality_gate": "passed", "release_sha256": key,
                "eval_sha256": meta["eval_sha256"], "system_sha256": meta["system_sha256"],
                "context_sha256": meta["code_sha256"]["context.py"],
            })
            for file in ("metadata.json", "candidate.jsonl", "report.json"):
                mlflow.log_artifact(str(OUTPUT / file))
            prompt = mlflow.genai.register_prompt(
                name=NAME, template=TEMPLATE, response_format=schema, model_config=config,
                commit_message="Candidate v2 — оценка сохранённых ответов с Tree-sitter",
                tags={"run_id": run_id, "source_run_id": source_id},
            )
            client.link_prompt_version_to_run(run_id, prompt)
            mlflow.set_tags({"prompt_version": str(prompt.version), "prompt_uri": prompt.uri})
            prompt = _check_link(client, run_id, prompt.version)

    print(f"Experiment ID = {experiment_id}\nSource Run ID = {source_id}")
    print(f"Run ID = {run_id}\nPrompt URI = {prompt.uri}\nQuality gate = passed")
    return run_id, prompt


if __name__ == "__main__":
    publish()
