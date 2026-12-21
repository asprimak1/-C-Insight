# syntax=docker/dockerfile:1
FROM python:3.14-slim AS base

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 C_INSIGHT_MODE=replay

COPY requirements-api.txt ./

RUN python -m pip install --no-cache-dir -r requirements-api.txt

COPY api.py context.py provider.py ./
COPY data/bme280/bme280.c data/bme280/LICENSE ./data/bme280/

FROM base AS checks

COPY requirements.txt experiment.py scoring.py replay.py ./
COPY eval/cases.jsonl ./eval/
COPY artifacts/20261220T144945Z-5aa52356/ ./artifacts/20261220T144945Z-5aa52356/

RUN --network=none python replay.py

COPY tests/ ./tests/


RUN --network=none python -m unittest discover -s tests -v -b

FROM base AS runtime

COPY --from=checks /app/artifacts/candidate-v2/candidate.jsonl ./artifacts/candidate-v2/

USER 10001:10001

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]