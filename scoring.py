"""
Модуль оценки качества модели

Сравнивает ответы модели с eval/cases.jsonl
"""

import json
import sys
from pathlib import Path

CASES = Path(__file__).parent / "eval" / "cases.jsonl"
# здесь выражается критичность выдуманного ответа модели и критичность, что модель что-то не найдет
MIN_PRECISION = 0.95
MIN_RECALL = 0.80

# Приоритет отдаётся точности, поскольку ложная зависимость
# критичнее пропущенной при инженерном анализе кода.


def _index(rows, field):
    if not isinstance(rows, list):
        raise ValueError(f"Expected a list of records with {field}")
    result = {}
    for pos, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"{field} record {pos} must be an object")
        key, lines = row.get("id"), row.get(field)
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"{field} record {pos} requires a nonempty string id")
        if key in result:
            raise ValueError(f"Duplicate id in {field}: {key}")
        if not isinstance(lines, list) or any(type(n) is not int or n < 1 for n in lines):
            raise ValueError(f"{key}: {field} must be a list of positive integers")
        result[key] = set(lines)
    return result


def score(cases, predictions):
    """Micro-average over distinct (case ID, line) pairs, including false claims."""
    truth = _index(cases, "expected_lines")
    answers = _index(predictions, "lines")
    if truth.keys() != answers.keys():
        missing = sorted(truth.keys() - answers.keys())
        extra = sorted(answers.keys() - truth.keys())
        raise ValueError(f"Prediction IDs differ: missing={missing}, extra={extra}")

    tp = fp = fn = 0
    errors = []
    refusals_ok = True
    for key, expected in truth.items():
        actual = answers[key]
        extra = sorted(actual - expected)
        missing = sorted(expected - actual)
        tp += len(expected & actual)
        fp += len(extra)
        fn += len(missing)
        if not expected and actual:
            refusals_ok = False
        if extra or missing:
            errors.append({"id": key, "extra_lines": extra, "missing_lines": missing})

    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": precision, "recall": recall,
        "refusals_ok": refusals_ok,
        "passed": precision >= MIN_PRECISION and recall >= MIN_RECALL and refusals_ok,
        "errors": errors,
    }


def _read(path):
    rows = []
    with path.open(encoding="utf-8-sig") as file:
        for number, line in enumerate(file, 1):
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path.name}:{number}: {exc.msg}") from exc
    return rows


def main(args):
    try:
        if len(args) != 1:
            raise ValueError("Usage: python scoring.py predictions.jsonl")
        result = score(_read(CASES), _read(Path(args[0])))
        status = 0 if result["passed"] else 1
    except (OSError, ValueError) as exc:
        result, status = {"error": str(exc)}, 2
    print(json.dumps(result, ensure_ascii=False))
    return status


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
