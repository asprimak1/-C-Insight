"""Офлайн-проверка выпуска C-Insight на сохранённых ответах."""

import argparse
import json
import re
from hashlib import sha256
from uuid import uuid4

from context import ROOT, SOURCE
from replay import SOURCE_RUN, replay
from scoring import CASES, score

RUNS = ROOT / "artifacts" / "pipeline"
INPUTS = {"candidate-v2": "candidate.jsonl", "baseline": "baseline.jsonl"}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def inputs(version):
    if version not in INPUTS:
        raise ValueError(f"Неизвестная версия: {version}")
    meta = json.loads((SOURCE_RUN / "metadata.json").read_bytes())
    if digest(CASES) != meta["eval_sha256"] or digest(SOURCE) != meta["source_sha256"]:
        raise ValueError("Набор вопросов или исходный код изменился")
    return {
        "version": version,
        "source_run": SOURCE_RUN.name,
        "eval_sha256": meta["eval_sha256"],
        "source_sha256": meta["source_sha256"],
        "input_file": INPUTS[version],
        "input_sha256": digest(SOURCE_RUN / INPUTS[version]),
    }


def prepare(version):
    """Проверяет входы и создаёт отдельный каталог запуска."""
    manifest = inputs(version)
    run_id = uuid4().hex
    folder = RUNS / run_id
    folder.mkdir(parents=True)
    save(folder / "manifest.json", manifest)
    return run_id

def load_run(run_id):
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("Неверный ID запуска")
    folder = RUNS / run_id
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if inputs(manifest["version"]) != manifest:
        raise ValueError("Входные данные изменились после prepare")
    return folder, manifest


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def evaluate(run_id):
    """Сохраняет результат оценки, в том числе при низких метриках."""
    folder, manifest = load_run(run_id)
    if (folder / "release.json").exists():
        raise ValueError("Запуск уже опубликован. Начни новый с prepare")
    if manifest["version"] == "candidate-v2":
        replay(SOURCE_RUN, folder)
    else:
        predictions = folder / manifest["input_file"]
        predictions.write_bytes((SOURCE_RUN / manifest["input_file"]).read_bytes())
        report = score(rows(CASES), rows(predictions))
        save(folder / "report.json", report)
    return run_id

def fingerprint(folder, manifest):
    return {
        "run_id": folder.name,
        "version": manifest["version"],
        "source_run": manifest["source_run"],
        "report_sha256": digest(folder / "report.json"),
        "predictions_sha256": digest(folder / manifest["input_file"]),
    }


def validate(run_id):
    """Проверяет отчёт и фиксирует допуск для конкретных ответов."""
    folder, manifest = load_run(run_id)
    report = json.loads((folder / "report.json").read_bytes())
    predictions = folder / manifest["input_file"]
    if score(rows(CASES), rows(predictions)) != report:
        raise ValueError("Отчёт не соответствует ответам")
    if report["passed"] is not True:
        raise ValueError("Выпуск заблокирован по результатам оценки")
    save(folder / "validated.json", fingerprint(folder, manifest))
    return run_id


def publish(run_id):
    """Сохраняет сведения о выпуске после проверки допуска."""
    folder, manifest = load_run(run_id)
    receipt = folder / "validated.json"
    if not receipt.is_file():
        raise ValueError("Нет допуска от validate")
    approved = json.loads(receipt.read_bytes())
    if approved != fingerprint(folder, manifest):
        raise ValueError("Результаты изменились после validate")
    save(folder / "release.json", {**approved, "mode": "replay"})
    return run_id


if __name__ == "__main__":
    steps = {
        "prepare": prepare,
        "evaluate": evaluate,
        "validate": validate,
        "publish": publish,
    }
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=steps)
    parser.add_argument("value", help="Версия для prepare или ID запуска для остальных этапов")
    args = parser.parse_args()
    print(steps[args.step](args.value))
