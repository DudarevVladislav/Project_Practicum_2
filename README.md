# АктивУчёт

Кроссплатформенный веб-сервис для учёта инструмента и оборудования в малом бизнесе: QR-наклейки, выдача и возврат с телефона, журнал операций, контроль сроков ТО.

Стек: Python 3.12, FastAPI, SQLAlchemy, Jinja2, SQLite / PostgreSQL, Docker.

## Запуск локально

```
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Откройте http://localhost:8000. Демо-вход: demo@aktiv.ru / demo123 (или кнопки на главной).

## On-Premise

```
docker compose up -d
```

Данные хранятся в папке `./data`. Перед запуском поменяйте `SECRET_KEY` в `docker-compose.yml`.

## Переменные окружения

| Переменная | Назначение |
|---|---|
| DATABASE_URL | строка подключения к БД, по умолчанию SQLite |
| SECRET_KEY | ключ подписи сессий |
| ONPREM | `1` для локальной установки |
| PORT | порт, по умолчанию 8000 |

## Тесты

```
pip install pytest httpx
python -m pytest tests
```
