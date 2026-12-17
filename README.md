# Бонусный счёт покупателя

Локальный HTTP-сервис и три настольных клиента на стандартной библиотеке Python (`sqlite3`, `http.server`, `urllib`, `tkinter`, `unittest`, `csv`, `json`, `pdb`).

## Структура проекта

- `server.py` - локальный HTTP API и работа с базой SQLite (режимы V1 и V2, миграция).
- `rules.py` - расчёт баллов по чекам, FIFO-списание, возвраты и пересчёт на дату.
- `client_api.py` - HTTP-клиент и локальные черновики заявок.
- `ui_kit.py` - общие таблицы с пагинацией, строка состояния и модальные формы Tkinter.
- `buyer_app.py` - клиент покупателя (Проект A: баланс, история чеков, заявки, возвраты).
- `cashier_app.py` - клиент кассы и администратора (Проект B/S: журнал, операции, CSV-импорт, диагностика).
- `control_app.py` - клиент контроля сроков (Проект C: сгорание, споры, возвраты и снимки отчётов).
- `db/` - схемы таблиц `schema_v1.sql`, `schema_v2.sql`, миграция `migrate_v1_to_v2.sql` и снимок `V1.db`.
- `data/` - тестовые файлы `input.csv`, `invalid.csv` и генератор событий `seed.py`.
- `debug/` - копия с дефектом (`buggy_calc.py`, `fixed_calc.py`) и проверка изменения K4 (`k4_filter.py`, `test_k4.py`).
- `tests/` - автотесты `test_all.py` и проверка режима `-O` (`review.py`).

## Запуск

Запуск сервера (V2, порт `8150`):

```bash
python server.py v2_demo.db --mode v2 --port 8150
```

Для запуска в режиме V1:

```bash
python server.py v1_demo.db --mode v1 --port 8150
```

Клиенты запускаются отдельно:

```bash
python buyer_app.py
python cashier_app.py --profile S
python control_app.py
```

## Проверки

```bash
python tests/test_all.py
python debug/test_k4.py
python tests/review.py
python -O tests/review.py
```
