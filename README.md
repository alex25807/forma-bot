# FORMA — Telegram-бот нутрициолог

Благожелательный, ненавязчивый сервис по управлению формой тела. Без жёстких диет, без срывов, без чувства вины.

Воспользовавшись сервисом, вы получите:

- персональный ориентир КБЖУ под ваши параметры;
- меню на 3 дня с выбором кухни и точными граммовками;
- учёт ограничений по здоровью и предпочтений в еде;
- ежедневную поддержку: утром — настрой, вечером — разбор;
- трекер прогресса: вес, графики и короткая статистика;
- быстрые ответы «что поесть», чтобы держать ритм и не сбиваться.

Бот работает в режиме **long polling** (webhook не используется). Точка входа: `python -m app.main`.

## Возможности

### Бесплатно

- расчёт КБЖУ (калории, белки, жиры, углеводы) по формуле Миффлина–Сан Жеора;
- одно успешное персональное меню на 3 дня (ошибка LLM квоту не расходует);
- учёт ограничений по здоровью (гипертония, диабет, язва/гастрит, почки, лактоза, глютен и др.);
- учёт предпочтений по продуктам (мясо, рыба, крупы, молочка и др.);
- выбор кухни: русская, европейская, итальянская, греческая, французская, азиатская, кавказская или своя;
- ежедневная поддержка: утренний чек-ин и вечерний разбор с AI;
- трекер веса и график прогресса в чате;
- мини-челлендж на 3 дня и карусель историй;
- кнопка быстрого входа `↩️ Возврат в главное меню`.

### Стандарт (299 ₽/мес, 30 дней)

- всё из бесплатного;
- безлимитные меню на 3 дня (кнопка обновления — не раньше чем через 3 дня);
- пошаговые рецепты блюд из меню;
- мягкий фитнес-модуль (5–10 мин с учётом здоровья);
- режим «ускорить результат» для низкой активности;
- скачивание меню и рецептов: **PDF** (`.pdf`, кириллица через DejaVu/системные TTF); если PDF недоступен — UTF-8 текст (`.txt`);
- экспорт истории в Excel (`.xlsx`);
- сохранение графика веса файлом.

VIP (whitelist / промокод) даёт доступ на уровне **Стандарт**, не Премиум.

### Премиум (499 ₽/мес, 30 дней)

- всё из Стандарт;
- анализ фото еды через AI (GPT-4o vision) и персональные рекомендации по фото.

Администратор (`ADMIN_ID`) получает эффективный план **Премиум**.

## Технологии

- **Python 3.11** (`runtime.txt`) + **aiogram 3.x** — Telegram Bot API, polling
- **OpenAI API** — `gpt-4o-mini` (меню, рецепты, разбор дня), `gpt-4o` (анализ фото)
- **SQLite** (WAL, `busy_timeout=5000`) — профили, оплаты, FSM, прогресс
- **matplotlib** — графики веса (PNG) и шрифты для PDF
- **fpdf2** — PDF-экспорт меню и рецептов
- **openpyxl** — экспорт истории в Excel
- **aiohttp** — health-check HTTP-сервер
- **Telegram Payments** (ЮKassa) — приём оплаты
- **pydantic-settings** — переменные окружения из `.env`

## Архитектура

```
app/
├── main.py                 # Точка входа: проверка токена и Volume, health-check, polling
├── bot.py                  # Bot, Dispatcher, middleware, роутеры
├── config.py               # Настройки (env-переменные)
├── states.py               # FSM-состояния
├── keyboards.py            # Inline- и reply-клавиатуры
├── stories.py              # Тексты карусели историй
├── texts.py                # Короткие пользовательские тексты
├── prompts.py              # Системные промты для LLM
├── middleware.py           # Согласие на ПД + безопасность callback
├── handlers/
│   ├── start.py            # /start, информация, согласие, подписка
│   ├── stories.py          # Карусель историй → челлендж
│   ├── calc.py             # КБЖУ, меню, рецепты, скачивание PDF
│   ├── daily.py            # Утро/вечер, прогресс, фото-анализ, Excel
│   ├── fitness.py          # Мягкий фитнес
│   ├── payments.py         # Telegram Payments (тарифы, оплата)
│   ├── challenge.py        # Мини-челлендж 3 дня
│   └── admin.py            # Админ-команды, VIP, статистика
└── services/
    ├── database.py         # SQLite: таблицы, подписки, идемпотентные платежи
    ├── storage_path.py     # Путь к forma.db (Volume / env / локально)
    ├── fsm_storage.py      # FSM в SQLite (формы переживают рестарт)
    ├── llm.py              # OpenAI chat + vision, учёт расходов
    ├── nutrition.py        # Миффлин–Сан Жеор → КБЖУ
    ├── access.py           # Доступ по тарифам (free / standard / premium)
    ├── billing.py          # Правила счетов, продление и апгрейд
    ├── challenge_gates.py  # Гейты дней челленджа
    ├── charts.py           # Графики веса (matplotlib)
    ├── export.py           # PDF меню/рецептов, Excel-история
    └── telegram_text.py    # HTML-сообщения, безопасный edit/answer
Procfile                    # Команда старта на Railway: python -m app.main
runtime.txt                 # python-3.11
```

Каталог `deploy/` в репозитории — устаревшие systemd-файлы, **в продакшене на Railway не используются**.

### Как стартует процесс

1. Пустой `BOT_TOKEN` → выход с кодом 1.
2. Если процесс видит Railway (`RAILWAY_ENVIRONMENT` / `RAILWAY_PROJECT_ID` / `RAILWAY_SERVICE_ID`) и не задан ни `DATABASE_PATH`, ни `DATA_DIR`, ни `RAILWAY_VOLUME_MOUNT_PATH` → выход с кодом 1 (эфемерный диск сотрёт оплаты при редеплое).
3. Поднимается HTTP-сервер на `0.0.0.0:$PORT` (по умолчанию **8080**): `GET /` и `GET /health` отвечают `OK`.
4. `getMe`, затем `delete_webhook(drop_pending_updates=False)` — чтобы не потерять `successful_payment` при рестарте.
5. Long polling.

## Переменные окружения

Значения ниже — **только плейсхолдеры**, не боевые секреты.

### Обязательные в продакшене

| Переменная | Описание | Пример |
|---|---|---|
| `BOT_TOKEN` | Токен от [@BotFather](https://t.me/BotFather) | `123456789:AAE...example` |
| `OPENAI_API_KEY` | Ключ OpenAI API | `sk-proj-...example` |
| `PAYMENT_PROVIDER_TOKEN` | Токен платёжного провайдера Telegram (ЮKassa) | `381764678:TEST:XXXX` |
| `ADMIN_ID` | Telegram ID администратора (число). `0` — админ-команды выключены | `123456789` |
| `DATABASE_PATH` | Файл SQLite. В продакшене: `/data/forma.db` | `/data/forma.db` |

Без `PAYMENT_PROVIDER_TOKEN` бот стартует, но оплата недоступна (пользователь видит «Оплата временно недоступна»).

### Опциональные

| Переменная | По умолчанию | Описание |
|---|---|---|
| `VIP_CODE` | пусто | Секретный промокод VIP (уровень Стандарт). Пустая строка — инвайт выключен |
| `STANDARD_PRICE` | `29900` | Цена Стандарт в **копейках** (299 ₽) |
| `PREMIUM_PRICE` | `49900` | Цена Премиум в **копейках** (499 ₽) |
| `DATA_DIR` | пусто | Каталог для `forma.db`, если `DATABASE_PATH` не задан |
| `PORT` | `8080` | Порт health-check сервера. Railway задаёт сам |
| `WEBHOOK_SECRET` | пусто | Есть в `config.py`, **не используется** (режим polling) |
| `WEBHOOK_HOST` | пусто | Есть в `config.py`, **не используется** (режим polling) |

Railway сам выставляет `RAILWAY_ENVIRONMENT`, `RAILWAY_PROJECT_ID`, `RAILWAY_SERVICE_ID` и при Volume — `RAILWAY_VOLUME_MOUNT_PATH`. Их задавать вручную не нужно.

### Где лежит SQLite

Порядок в `app/services/storage_path.py`:

1. `DATABASE_PATH` — если путь без суффикса `.db`, к нему дописывается `forma.db`;
2. иначе `DATA_DIR/forma.db`;
3. иначе `$RAILWAY_VOLUME_MOUNT_PATH/forma.db`;
4. иначе `/data/forma.db`, если каталог `/data` существует и доступен на запись;
5. иначе `data/forma.db` в корне репозитория (локальная разработка; каталог `data/` в `.gitignore`).

## Продакшен: Railway

Бот работает на **Railway** как **один сервис** (`worker`). Dockerfile и `railway.json` в репозитории нет: сборка через Nixpacks (`runtime.txt` + `requirements.txt` + `Procfile`).

Timeweb Cloud VDS больше не используется.

### Сервис

| Параметр | Значение |
|---|---|
| Сервис | `worker` (один процесс polling) |
| Старт | `web: python -m app.main` (`Procfile`) |
| Python | 3.11 (`runtime.txt`) |
| Health check | порт **8080**, пути `/` и `/health`, ответ `OK` |
| Volume | монтирование в **`/data`** |
| База | **`/data/forma.db`** |

В настройках health check Railway укажите порт `8080` и путь `/health` (или `/` — оба живые).

### Volume и сохранность данных

Контейнерный диск Railway эфемерный: без Volume редеплой сотрёт профили, прогресс и оплаты. Поэтому:

1. К сервису `worker` подключён **Volume**, точка монтирования **`/data`**.
2. В Variables задано `DATABASE_PATH=/data/forma.db`.
3. При старте на Railway без `DATABASE_PATH` / `DATA_DIR` / `RAILWAY_VOLUME_MOUNT_PATH` процесс **не поднимается**.

В `/data/forma.db` хранятся клиенты, меню, вес, согласия, FSM, whitelist, платежи (`telegram_charge_id` уникален — повтор того же чека не продлевает подписку второй раз).

### Variables на сервисе

Задать в Railway Variables (значения — плейсхолдеры):

```
BOT_TOKEN=123456789:AAE...example
OPENAI_API_KEY=sk-proj-...example
PAYMENT_PROVIDER_TOKEN=381764678:TEST:XXXX
ADMIN_ID=123456789
VIP_CODE=
STANDARD_PRICE=29900
PREMIUM_PRICE=49900
DATABASE_PATH=/data/forma.db
```

`PORT` Railway выставляет сам; в коде по умолчанию 8080.

В [@BotFather](https://t.me/BotFather) должен быть подключён платёжный провайдер, токен — актуальный.

### Безопасность редеплоя

- Volume на `/data` переживает редеплой и рестарт контейнера.
- FSM пишется в ту же SQLite — незавершённые анкеты не теряются.
- Webhook сбрасывается **без** удаления pending-апдейтов, чтобы не потерять успешную оплату.
- Один `BOT_TOKEN` — один процесс. Второй инстанс (локальный запуск с тем же токеном) даст `TelegramConflictError`.

Проверка с хоста/логов: процесс слушает `0.0.0.0:8080`, в логе есть `Health-check server listening on port 8080` и `SQLite database: /data/forma.db`.

## Локальная разработка

Файл `.env.example` в репозитории нет — создайте `.env` сами.

```bash
python3.11 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Минимальный `.env`:

```
BOT_TOKEN=123456789:AAE...example
OPENAI_API_KEY=sk-proj-...example
ADMIN_ID=123456789
PAYMENT_PROVIDER_TOKEN=
VIP_CODE=
DATABASE_PATH=
```

Пустые `DATABASE_PATH` / `DATA_DIR` локально допустимы: база будет в `data/forma.db`. Не используйте боевой `BOT_TOKEN` одновременно с Railway.

```bash
python -m app.main
```

### Бот не отвечает локально

1. **Сеть до Telegram** — нужен `https://api.telegram.org`. Из РФ Bot API часто недоступен без VPN; в логе будет `TelegramNetworkError`.
2. **Два процесса с одним токеном** — остановите лишний (Railway или второй локальный запуск), иначе `TelegramConflictError`.
3. **Порт занят** — health-check по умолчанию на 8080: `PORT=8090 python -m app.main` (Windows: `set PORT=8090`).

## Тесты

Зависимости те же, что у приложения (`requirements.txt`). Отдельный pytest не нужен:

```bash
python -m unittest discover -s tests -v
```

Покрывается, в том числе: путь к SQLite и fail-fast на Railway без Volume, идемпотентность платежей, квоты меню, PDF/TXT-экспорт меню, гейты челленджа.

## Команды

### Пользователь

| Команда | Описание |
|---|---|
| `/start` | Главное меню (после согласия) |
| `/myid` | Свой Telegram ID |
| `/deletedata` | Удалить все персональные данные (152-ФЗ) |

Если задан `VIP_CODE`, пользователь может отправить этот текст сообщением и попасть в whitelist (доступ Стандарт).

### Администратор (`ADMIN_ID`)

| Команда | Описание |
|---|---|
| `/stats` | Пользователи, тарифы, расход OpenAI |
| `/reviews` | Последние отзывы |
| `/addvip 123456789` | Добавить в VIP (можно с заметкой или ответом на сообщение) |
| `/viplist` | Список VIP |
| `/removevip 123456789` | Убрать из VIP |
| `/growth` | Воронка за 7 дней (также доступна VIP) |
| `/reactivate_d1` | D1-напоминание неактивным (также доступна VIP) |

## Соответствие 152-ФЗ

- согласие на обработку ПД запрашивается при первом контакте; middleware блокирует остальное до «Принимаю»;
- политика конфиденциальности — по кнопке на экране согласия;
- `/deletedata` удаляет профиль, историю, меню, подписку, VIP, отзывы и согласие.
