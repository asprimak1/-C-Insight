"""Проверяет граф, состояния задач и файлы трёх запусков Airflow."""

import json
from pathlib import Path

from dags.c_insight import dag
from pipeline import RUNS, digest


def check(version, allowed):
    before = set(RUNS.glob("*/manifest.json"))
    run = dag.test(run_conf={"version": version})
    states = {ti.task_id: ti.state for ti in run.get_task_instances()}
    print(version, run.run_id, run.state, states, flush=True)

    expected = dict.fromkeys(["prepare", "evaluate", "validate", "publish"], "success")
    if not allowed:
        expected.update(validate="failed", publish="upstream_failed")
    assert states == expected, states
    assert run.state == ("success" if allowed else "failed"), run.state

    # В этом задании три запуска идут последовательно в одной рабочей папке.
    manifest, = set(RUNS.glob("*/manifest.json")) - before
    folder = manifest.parent
    report = folder / "report.json"
    release = folder / "release.json"
    assert json.loads(manifest.read_bytes())["version"] == version
    assert json.loads(report.read_bytes())["passed"] is allowed
    assert (folder / "validated.json").is_file() == allowed
    assert release.is_file() == allowed
    if allowed:
        info = json.loads(release.read_bytes())
        assert info["run_id"] == folder.name and info["version"] == version
        assert info["report_sha256"] == digest(report)
        assert info["predictions_sha256"] == digest(folder / "candidate.jsonl")

    return {
        "version": version, "dag_run_id": run.run_id, "pipeline_id": folder.name,
        "state": run.state, "tasks": states, "report_sha256": digest(report),
        "release_sha256": digest(release) if allowed else None,
    }


if __name__ == "__main__":
    graph = {t.task_id: sorted(t.upstream_task_ids) for t in dag.tasks}
    print("Upstream tasks", graph, flush=True)
    assert graph == {
        "prepare": [], "evaluate": ["prepare"],
        "validate": ["evaluate"], "publish": ["validate"],
    }

    first = check("candidate-v2", True)
    blocked = check("baseline", False)
    repeat = check("candidate-v2", True)
    assert first["pipeline_id"] != repeat["pipeline_id"]
    assert first["report_sha256"] == repeat["report_sha256"]
    original = RUNS / first["pipeline_id"]
    assert digest(original / "release.json") == first["release_sha256"]
    assert digest(original / "report.json") == first["report_sha256"]

    proof = {"dag": dag.dag_id, "upstream": graph, "runs": [first, blocked, repeat]}
    Path("airflow-proof.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print("OK: candidate-v2 passed, baseline blocked, repeat verified")
