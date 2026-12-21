"""Ручная проверка выпуска C-Insight на сохранённых ответах."""

from datetime import datetime, timezone

from airflow.sdk import DAG, Param, get_current_context, task

import pipeline


@task
def prepare():
    version = get_current_context()["params"]["version"]
    return pipeline.prepare(version)


@task
def evaluate(pipeline_id):
    return pipeline.evaluate(pipeline_id)


@task
def validate(pipeline_id):
    return pipeline.validate(pipeline_id)


@task
def publish(pipeline_id):
    return pipeline.publish(pipeline_id)


with DAG(
    dag_id="c_insight_release",
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    schedule=None,
    catchup=False,
    default_args={"retries": 0},
    params={"version": Param("candidate-v2", type="string", enum=list(pipeline.INPUTS))},
) as dag:
    prepared = prepare()
    evaluated = evaluate(prepared)
    approved = validate(evaluated)
    publish(approved)
