"""Повторная оценка сохранённых ответов Candidate без сети и API-ключа."""

import json
from hashlib import sha256

from context import Module, ROOT
from scoring import CASES, score


SOURCE_RUN = ROOT / "artifacts/20261220T144945Z-5aa52356"
OUTPUT = ROOT / "artifacts/candidate-v2"


def replay(src, dst):
    """Проверяет исходные запросы и сохраняет оценку новой обработки отдельно."""
    if src.resolve() == dst.resolve():
        raise ValueError("Для результатов нужен отдельный каталог")

    meta = json.loads((src / "metadata.json").read_bytes())
    data = CASES.read_bytes()
    if sha256(data).hexdigest() != meta["eval_sha256"]:
        raise ValueError("Проверочный набор изменился")

    cases = [json.loads(s) for s in data.splitlines()]
    by_id = {c["id"]: c for c in cases}
    module = Module()
    predictions = []
    for s in (src / "candidate.jsonl").read_bytes().splitlines():
        p = json.loads(s)
        if p["version"] != "candidate" or p["id"] not in by_id:
            raise ValueError(f"Неожиданный исходный ответ для {p['id']}")
        case = by_id[p["id"]]
        line, symbol, question = case["line"], case["symbol"], case["question"]
        messages = module.messages(line, symbol, question, "candidate")
        payload = json.dumps(messages, ensure_ascii=False).encode()
        if sha256(payload).hexdigest() != p["request_sha256"]:
            raise ValueError(f"Запрос изменился для {p['id']}")

        raw = p.get("raw_lines", p["lines"])
        p["source_trace_id"] = p.pop("trace_id", None)
        predictions.append({
            **p, "version": "candidate-v2", "mode": "replay",
            "symbol_found": module.has_symbol(line, symbol),
            "raw_lines": raw,
            "lines": module.refine_lines(line, symbol, question, raw),
        })

    report = score(cases, predictions)
    meta.update(mode="replay", source_run=src.name, api_calls=0)
    meta["source_started_utc"] = meta.pop("started_utc")
    meta["source_code_sha256"] = meta["code_sha256"]
    meta["code_sha256"] = {
        f: sha256((ROOT / f).read_bytes()).hexdigest()
        for f in ("context.py", "replay.py", "scoring.py")
    }
    dst.mkdir(exist_ok=True)
    (dst / "candidate.jsonl").write_text(
        "".join(json.dumps(p) + "\n" for p in predictions), encoding="utf-8", newline="\n"
    )
    for name, obj in [("metadata", meta), ("report", report)]:
        (dst / f"{name}.json").write_text(
            json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    return report


if __name__ == "__main__":
    result = replay(SOURCE_RUN, OUTPUT)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
