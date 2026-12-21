# Коммиты в C-Insight

Используем [Conventional Commits](https://www.conventionalcommits.org/ru/v1.0.0/). Один коммит — одно логически завершённое изменение.

## Формат

```text
<type>(<scope>): <description>
```

Для C-Insight пишем заголовок по-английски. Описание начинаем с глагола в повелительном наклонении (`add`, `fix`, `remove`, `update`). Пишем со строчной буквы, без точки в конце. Ориентир — до 72 символов.

Область изменения `scope` необязательна. Если изменение затрагивает весь проект, опускаем её вместе со скобками.

## Как выбрать тип

| Тип | Когда использовать | Пример |
|---|---|---|
| `feat` | Новая возможность | `feat(context): extract C function calls` |
| `fix` | Исправление ошибки | `fix(eval): ignore duplicate line numbers` |
| `refactor` | Изменение кода с сохранением поведения | `refactor(llm): extract response validation` |
| `test` | Тесты | `test(eval): cover empty predictions` |
| `eval` | Результаты эксперимента | `eval: record full baseline and candidate evaluation results` |
| `docs` | Документация | `docs: update setup instructions` |
| `perf` | Оптимизация | `perf(parser): reuse the syntax tree` |
| `build` | Сборка и зависимости | `build: pin tree-sitter versions` |
| `ci` | Автоматические проверки | `ci: run tests on pull requests` |
| `chore` | Обслуживание проекта | `chore: update gitignore` |

## Когда нужен подробный коммит

Если из заголовка неясно, зачем внесено изменение, объясняем причину после пустой строки.

```text
fix(llm): reject incomplete model responses

A truncated response could be mistaken for a valid empty answer
and distort the evaluation results.
```

Несовместимое изменение отмечаем знаком `!` перед двоеточием, например `feat(api)!: rename lines to source_lines`.


## Как описать модуль

В начале файла достаточно объяснить, что делает модуль, откуда он берёт данные и что оставляет после запуска. Пример для [replay.py](replay.py) показывает, почему скрипт можно запускать без ключа.

```python
"""Повторно оценивает сохранённые ответы Candidate без обращения к OpenRouter.

Сверяет хеши запросов, применяет правила Tree-sitter и записывает
ответы и отчёт в отдельный каталог. Исходный прогон остаётся без изменений.
"""
```
