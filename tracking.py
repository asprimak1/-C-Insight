"""
Модуль регистрации экспериментов в MLflow.

- параметры эксперимента
- метрики качества
- стоимость и время выполнения
- теги версий 
- артефакты
"""

import os
import mlflow


TRACKING_URI = os.getenv(
    "MLFLOW_TRACKING_URI",
    "http://127.0.0.1:5000"
)

EXPERIMENT_NAME = "C-Insight"


def setup_tracking():
    """Настраивает подключение к MLflow и выбирает эксперимент."""
    mlflow.set_tracking_uri(TRACKING_URI)
    return mlflow.set_experiment(EXPERIMENT_NAME)

def load_results():
    pass

def register_run():
    pass
