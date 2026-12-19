[UI-интерфейс](http://127.0.0.1:5000)

```powershell
mlflow server --backend-store-uri sqlite:///mlflow.db --artifacts-destination ./mlartifacts --host 127.0.0.1 --port 5000
```

Внутри веб-интерфейса:
- Оставляем GenAI, поскольку наш проект использует LLM.
- Один запуск experiment.py создает 2 Run в MLFlow, так как буду сравнивать 2 решения: через Baseline и Candidate