"""
Модуль регистрации экспериментов в MLflow.

- параметры эксперимента
- метрики качества
- стоимость и время выполнения
- теги версий 
- артефакты
"""

import os
import json
import argparse
import sys
from hashlib import sha256
from pathlib import Path

import mlflow
from mlflow.exceptions import MlflowException

from scoring import CASES, score



TRACKING_URI = os.getenv(
    "MLFLOW_TRACKING_URI",
    "http://127.0.0.1:5000"
)

EXPERIMENT_NAME = "C-Insight"


def setup_tracking():
    """Настраивает подключение к MLflow и выбирает эксперимент."""
    mlflow.set_tracking_uri(TRACKING_URI)
    return mlflow.set_experiment(EXPERIMENT_NAME)

def load_results(path: Path):
    """Загружает метаданные и ответы модели."""

    metadata_path = path.parent / "metadata.json"

    metadata = json.loads(
        metadata_path.read_text(encoding="utf-8")
    )

    predictions = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]

    if not predictions:
        raise ValueError("Predictions file is empty")

    return metadata, predictions

def register_run(path: Path) -> str:
    """
    Регистрирует результаты одной версии в MLflow.
    
    Загружает ответы модели, проверяет версию эталонного
    набора, рассчитывает метрики качества и сохраняет
    параметры, теги и артефакты эксперимента.

    Args:
        path: Путь к JSONL-файлу с ответами модели.
        В том же каталоге должен находиться metadata.json.

    Returns:
        Уникальный идентификатор зарегистрированного запуска MLflow (Run ID).
        
    """
    # загрузка результатов
    metadata, predictions = load_results(path)

    first = predictions[0]
    version = first["version"]
    model = first["model"]

    if any(p["version"] != version or p["model"] != model
           for p in predictions):
        raise ValueError("Mixed versions or models")

        # Проверяем версию эталонного набора
    data = CASES.read_bytes()

    # проверка еонтрольной суммы
    if sha256(data).hexdigest() != metadata["eval_sha256"]:
        raise ValueError("Eval dataset has changed")

    cases = [json.loads(line) for line in data.splitlines()]

    n = len(predictions)
    probe = n == 1

    if probe:
        cases = [c for c in cases if c["id"] == first["id"]]

    report = score(cases, predictions)

    # подготовка метрик
    metrics = {
        "precision": report["precision"],
        "recall": report["recall"],
        "tp": report["tp"],
        "fp": report["fp"],
        "fn": report["fn"],
    }

    metrics["latency_ms_mean"] = (
        sum(p["latency_ms"] for p in predictions) / n
    )

    for key in ("prompt_tokens", "completion_tokens", "cost"):
        values = [p["usage"].get(key) for p in predictions]

        if None not in values: # если provider не вернул какой-то показатель
            name = "cost_usd" if key == "cost" else key
            metrics[name] = sum(values)

    # регистрация Run - непосредственное взаимодействие с MLflow
    setup_tracking()

    # так формируются имена для запусков:
    # baseline-F01
    # candidate-F01
    # baseline-full
    # candidate-full

    suffix = first["id"] if probe else "full"
    with mlflow.start_run(run_name=f"{version}-{suffix}") as run:
        mlflow.log_params({
            "version": version,
            "model": model,
            "temperature": metadata["temperature"],
            "n_cases": n
        })
        mlflow.log_metrics(metrics=metrics)
    
        # теги - обеспечивают связь запуска с исходными данными и системным промптом
        mlflow.set_tags({
            "source": "imported",
            "source_run": path.parent.name,
            "run_type": "probe" if probe else "full",
            "eval_sha256": metadata["eval_sha256"],
            "context_sha256": metadata["code_sha256"]["context.py"],
            "system_sha256": metadata["system_sha256"],
        })

        if not probe:
            mlflow.set_tag(
                "quality_gate",
                "passed" if report["passed"] else "blocked"
            )
        # сохранение артефактов
        mlflow.log_artifact(str(path)) 

        mlflow.log_artifact(str(path.parent / "metadata.json"))

        mlflow.log_dict( # log_dict сохраняет непосредственно в хранилище артефактов
            {"errors": report["errors"]},
            "errors.json"
        )

    return run.info.run_id

def main() -> int:
    """
    Импорт в MLflow результаты одной версии
    """
    parser = argparse.ArgumentParser(
        description="Импорт результатов в MLflow"
    ) # парсер соберет объект Path

    parser.add_argument(
        "path",
        type=Path,
        help="Путь к baseline.jsonl или candidate.jsonl"
    )

    args = parser.parse_args()

    try:
        run_id = register_run(args.path)

    except (OSError, ValueError, KeyError, MlflowException) as exc:
        print(f"Ошибка регистрации: {exc}", file=sys.stderr)
        return 1

    print(f"Run ID: {run_id}")

    return 0

if __name__ == "__main__":
    raise SystemExit(main())