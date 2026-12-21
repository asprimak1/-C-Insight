# MLflow для C-Insight

В первом терминале PowerShell запусти сервер из корня проекта. Оставь терминал открытым.

```powershell
.\.venv\Scripts\mlflow.exe server --backend-store-uri sqlite:///mlflow.db --artifacts-destination ./mlartifacts --host 127.0.0.1 --port 5000
```

## Проверка без API-ключа

Во втором терминале из того же каталога зарегистрируй результаты. Первую команду выполни только для новой базы, если полного запуска Baseline ещё нет.

```powershell
.\.venv\Scripts\python.exe tracking.py .\artifacts\20261220T144945Z-5aa52356\baseline.jsonl
.\.venv\Scripts\python.exe registry.py
```

`registry.py` найдёт полный запуск Candidate v1 или импортирует его из сохранённых результатов. Промпт регистрируется после успешной проверки Candidate v2. Для повторной оценки новые расходы на API равны нулю.

В [MLflow](http://127.0.0.1:5000) открой эксперимент `C-Insight`.

| Где смотреть | Что проверить |
|---|---|
| Model training → Runs → candidate-v2-replay | Тег `quality_gate` равен `passed`, `source_run_id` указывает на Candidate v1 |
| Artifacts | `candidate.jsonl`, `metadata.json`, `report.json` |
| GenAI → Prompts → c_insight | Тег `run_id` версии промпта совпадает с ID запуска `candidate-v2-replay` |
