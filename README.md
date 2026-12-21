# C-Insight

**C-Insight — инструмент для анализа зависимостей в коде на C.** Он помогает определить, какие присваивания, условия и вызовы функций влияют на значение переменной в заданной точке программы.

Сервис сочетает языковую модель с синтаксическим анализом на базе Tree-sitter. В ответ на вопрос инженера он возвращает номера строк исходного кода, по которым можно проверить логику расчёта, уточнить требования и подобрать граничные случаи для тестов.

[Запуск без ключа](#запуск-без-ключа) · [Результаты эксперимента](project_passport.md) · [Сборка и тесты](https://github.com/asprimak1/-C-Insight/actions/workflows/ci.yml) · [Проверка выпуска](https://github.com/asprimak1/-C-Insight/actions/workflows/airflow.yml)

## Четыре пути к одному `return`

В драйвере датчика Bosch BME280 функция `compensate_pressure()` заканчивается строкой [`return pressure`](data/bme280/bme280.c#L1200). Я попросил модель найти последние присваивания `pressure`. Получив код двух связанных функций, она указала на сам `return`. В этой строке функция уже читает готовое значение.

Если пройти назад по [веткам функции](data/bme280/bme280.c#L1177-L1200), у `pressure` окажется четыре возможных источника.

```mermaid
flowchart LR
    G{"var1 > 0"} -->|да| C["1184 · результат расчёта"]
    G -->|нет| F["1197 · резервный минимум"]
    C -->|ниже границы| L["1188 · минимум"]
    C -->|в диапазоне| R(["1200 · return pressure"])
    C -->|выше границы| H["1192 · максимум"]
    F --> R
    L --> R
    H --> R
    classDef write fill:#e4f5ef,stroke:#218363,color:#103e32
    class C,F,L,H write
```

После проверки по синтаксическому дереву C-Insight возвращает **`[1184, 1188, 1192, 1197]`**. Строки 1188 и 1197 присваивают один и тот же минимум. Для покрытия обеих веток нужны разные тесты. В первом расчёт даёт слишком низкое давление, во втором проверка `var1 > 0` не даёт выполнить деление.

## Что дал разбор кода

Сначала я сравнил два способа передать код в GPT-4.1 mini. Когда Tree-sitter отобрал только связанные функции, стоимость 12 запросов снизилась на 87 %, а лишних ссылок стало больше. Тогда я проверил, какие ошибки можно исправить по синтаксическому дереву, сохранив исходные ответы модели.

| Вариант | Что менялось | Точность | Полнота | Лишние ссылки |
|---|---|---:|---:|---:|
| Baseline | Весь активный код модуля | 76,67 % | 85,19 % | 7 |
| Candidate v1 | Только связанные функции | 70,00 % | 77,78 % | 9 |
| **Candidate v2** | Проверка ответов v1 по синтаксическому дереву | **100 %** | **92,59 %** | **0** |

У Baseline и v1 с эталоном полностью совпали по 4 ответа из 12. У v2 — **10 из 12**. Система нашла 25 из 27 ожидаемых ссылок и не добавила ни одной лишней. В обоих неполных ответах пропущен [вызов температурной компенсации](data/bme280/bme280.c#L772).

Правила подбирались на этих же [12 вопросах](eval/cases.jsonl) к одному драйверу. На других программах качество пока не измерялось.

## Запуск без ключа

Понадобятся Git и Python 3.14. Команды ниже рассчитаны на PowerShell. Для проверки достаточно CPU. Исходник драйвера, вопросы и ответы модели уже в репозитории. После установки зависимостей интернет для демонстрации не нужен.

```powershell
git clone https://github.com/asprimak1/-C-Insight.git C-Insight
Set-Location C-Insight
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-api.txt
$env:C_INSIGHT_MODE = "replay"
.\.venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8001 --no-access-log
```

Во втором терминале из каталога `C-Insight` запустите контрольный запрос D06.

```powershell
.\.venv\Scripts\python.exe smoke.py 8001
```

Скрипт проверяет `/health`, `/version`, строки ответа и совпадение `request_id` с заголовком `X-Request-ID`. Чтобы отправить запрос вручную, откройте [Swagger UI](http://127.0.0.1:8001/docs) → `POST /ask` → **Try it out**.

```json
{
  "line": 1200,
  "symbol": "pressure",
  "question": "Укажи все возможные последние записи возвращаемой переменной перед return, включая резервную и обе предельные ветки."
}
```

Пример ответа из [проверки отката](artifacts/rollback.json). У каждого запроса свой идентификатор.

```json
{
  "lines": [1184, 1188, 1192, 1197],
  "version": "candidate-v2",
  "mode": "replay",
  "request_id": "48bb8a0a91084366a9f4a3b51a8715a3"
}
```

В `replay` сервис повторяет обработку сохранённых ответов. Важна точная формулировка вопроса. Все примеры есть в [cases.jsonl](eval/cases.jsonl). Для запроса берите только `line`, `symbol` и `question`. Поле `expected_lines` используется при оценке.

## Как устроен поиск

1. [FastAPI](api.py) проверяет поля запроса. [Tree-sitter](context.py) находит функцию, её непосредственные вызовы, вызывающие функции и обращения к одноимённому полю структуры.
2. В режиме `live` [адаптер OpenRouter](provider.py) запрашивает у модели номера строк. В `replay` сервис находит исходный ответ по хешу сообщений и никогда не вызывает провайдера.
3. [`refine_lines()`](context.py) проверяет ссылки по типу операции. Для поддерживаемых случаев с `return` вычисляет последние присваивания по веткам. Для неизвестных формулировок может оставить ответ модели без изменений.

Прототип работает с [BME280 SensorAPI v3.5.1](https://github.com/boschsensortec/BME280_SensorAPI/tree/3ba9abb813660f900365b56e15cac5b7848bb6c4) в профиле `BME280_DOUBLE_ENABLE`. Нумерация строк начинается с единицы. Сервис не принимает произвольные исходники и не строит полный граф зависимостей через несколько функций. Код драйвера распространяется по [лицензии Bosch BSD-3-Clause](data/bme280/LICENSE).

## Как повторить проверку

Все команды ниже выполняются из корня проекта. Для тестов и оценки достаточно уже установленного `requirements-api.txt`.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -b
.\.venv\Scripts\python.exe replay.py
```

Ожидаются 29 тестов и `"passed": true`. [replay.py](replay.py) сверяет контрольные суммы запросов и заново записывает результаты в `artifacts/candidate-v2/`. Новый ответ LLM при этом не генерируется.

<details>
<summary><strong>Сравнить версии и проверить блокировку выпуска</strong></summary>

```powershell
$py = ".\.venv\Scripts\python.exe"
$src = ".\artifacts\20261220T144945Z-5aa52356"
& $py scoring.py "$src\baseline.jsonl"
& $py scoring.py "$src\candidate.jsonl"
& $py scoring.py .\artifacts\candidate-v2\candidate.jsonl
```

Для первых двух команд ожидается код `1` (порог не пройден), для третьей — `0`. Код `2` означает ошибку во входных данных. В [scoring.py](scoring.py) сравниваются пары «вопрос, строка». Порядок ссылок и повторы внутри одного ответа на оценку не влияют.

Для отдельного выпуска выполните четыре этапа. В PowerShell проверяем код выхода каждого процесса.

```powershell
$py = ".\.venv\Scripts\python.exe"
$id = & $py pipeline.py prepare candidate-v2
if ($LASTEXITCODE -ne 0) { throw "prepare" }
foreach ($step in "evaluate", "validate", "publish") {
    & $py pipeline.py $step $id
    if ($LASTEXITCODE -ne 0) { throw $step }
}
Get-Content ".\artifacts\pipeline\$id\release.json"
```

В команде `prepare` замените `candidate-v2` на `baseline` для проверки отказа. Выполнение остановится на `validate`, отчёт останется в папке запуска. [Публикация](pipeline.py) создаёт локальный `release.json` с версией и контрольными суммами. Развёртывание сервиса выполняется отдельно.

</details>

<details>
<summary><strong>MLflow и новый эксперимент через OpenRouter</strong></summary>

Для учебного проекта выбран **путь Б** с внешней LLM. [Инструкция по MLflow](MLFLOW.md) показывает, как поднять чистую локальную базу, импортировать оба запуска и зарегистрировать промпт. Для этого не нужен ключ.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe experiment.py --case D06
```

Эта команда показывает отобранные функции и размеры сообщений. Для новой генерации задайте `OPENROUTER_API_KEY` в окружении процесса и запустите локальный MLflow. [`.env.example`](.env.example) перечисляет настройки, автоматического чтения `.env` нет.

**Следующая команда расходует баланс.** Полный эксперимент делает 24 запроса. С флагом `--case D06` будет только два запроса без решения о выпуске.

```powershell
$env:OPENROUTER_MODEL = "openai/gpt-4.1-mini"
.\.venv\Scripts\python.exe experiment.py --live --trace
```

Новый каталог появится в `artifacts/`. Текущая версия уже применяет правила v2 и сохраняет исходные ссылки в `raw_lines`. Для проверки исторической v1 используйте сохранённый `candidate.jsonl` из раздела сравнения.

Для новых вопросов через HTTP задайте `$env:C_INSIGHT_MODE = "live"` перед запуском Uvicorn. Вопрос, имя переменной и фрагменты кода уйдут внешнему провайдеру. Используйте только открытые данные без секретов и персональной информации.

</details>

<details>
<summary><strong>Airflow и GitHub Actions</strong></summary>

[Граф c_insight_release](dags/c_insight.py) передаёт ID папки между задачами `prepare → evaluate → validate → publish`. Расписание ручное. В GitHub откройте **Actions → C-Insight Airflow → Run workflow**. [Проверка](check_airflow.py) запускает Candidate v2, Baseline и снова Candidate v2. Результаты сохраняются в `airflow-evidence`.

Для локальной проверки на Linux с Python 3.13 можно воспроизвести шаги [airflow.yml](.github/workflows/airflow.yml) в отдельном окружении.

```bash
export AIRFLOW_HOME="$(mktemp -d)"
python3.13 -m venv "$AIRFLOW_HOME/venv"
source "$AIRFLOW_HOME/venv/bin/activate"
export AIRFLOW__CORE__DAGS_FOLDER="$PWD/dags" AIRFLOW__CORE__LOAD_EXAMPLES=false
export PYTHONPATH="$PWD"
python -m pip install "apache-airflow==3.4.1" "tree-sitter==0.27.0" "tree-sitter-c==0.24.2" \
  --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-3.4.1/constraints-3.13.txt"
airflow db migrate
python check_airflow.py
```

При успехе появится `airflow-proof.json`. Для Baseline ожидаются состояния `failed` у `validate` и `upstream_failed` у `publish`. Проверка сравнивает отчёты двух успешных запусков и проверяет сохранность первого выпуска.

</details>

<details>
<summary><strong>Docker и непрерывная интеграция</strong></summary>

Нужен Docker с Linux-контейнерами. Освободите порт 8001 или остановите локальный Uvicorn. Команды для PowerShell задают тег по текущему коммиту.

```powershell
$tag = "c-insight:$(git rev-parse HEAD)"
docker build -t $tag .
docker run -d --name c-insight-demo -p 127.0.0.1:8001:8000 $tag
.\.venv\Scripts\python.exe smoke.py 8001
docker logs c-insight-demo
docker rm -f c-insight-demo
```

[CI](.github/workflows/ci.yml) запускается при push, pull request или вручную через **Actions → C-Insight CI → Run workflow**. При [сборке](Dockerfile) пересчёт метрик и тесты выполняются без сети. Если они прошли, в итоговый образ попадают API и проверенные ответы. GitHub запускает контейнер, проверяет D06 и удаляет его. Образ в реестр не отправляется.

</details>

## Если запрос не прошёл

В терминале Uvicorn или в выводе `docker logs c-insight-demo` каждый запрос занимает одну JSON-строку. Найдите её по `X-Request-ID`. Поля `mode`, `status`, `latency_ms` показывают режим, HTTP-код и время обработки внутри API.

| Симптом | Что проверить |
|---|---|
| 404 в `replay` | Сверьте три поля запроса с примером D06. Другой текст даёт другой хеш. |
| 422 | Нужны целый номер активной строки, имя до 128 символов и вопрос до 1000. Пустые и лишние поля отклоняются. |
| 503 в `live` | Проверьте, задан ли ключ в окружении сервера. Для демонстрации верните `replay` и перезапустите API. |
| 502 или 504 | Провайдер вернул ошибку или истёк таймаут. Проверьте доступность API и журнал по ID запроса. |
| Не совпадает контрольная сумма | Сверьте ревизию исходника и набор вопросов с [метаданными](artifacts/20261220T144945Z-5aa52356/metadata.json). Проверьте окончания строк. |

[Проверка возврата к рабочей конфигурации](check_rollback.py) поднимает временный сервер на свободном порту. Внутри каждого процесса ключ очищается. Ожидаем для D06 последовательность **200 → 503 → 200**.

```powershell
.\.venv\Scripts\python.exe check_rollback.py replay
.\.venv\Scripts\python.exe check_rollback.py live
.\.venv\Scripts\python.exe check_rollback.py replay
```
