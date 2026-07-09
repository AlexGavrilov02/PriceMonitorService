# Price Monitor Service

Сервис мониторинга цен товаров с системой уведомлений. Периодически опрашивает внешний API, проверяет цены и отправляет уведомления когда цена падает ниже заданного порога.

## Стек технологий

- **FastAPI** — основной веб-фреймворк
- **PostgreSQL** — хранение данных (пользователи, мониторы, история цен, уведомления)
- **Redis** — кэширование цен + брокер очередей для Celery
- **Celery** — фоновые задачи (периодическая проверка цен)
- **Mailhog** — локальный SMTP сервер для тестирования email уведомлений
- **Docker Compose** — оркестрация сервисов

## Архитектура

```
┌──────────────┐     ┌─────────────┐     ┌─────────────┐
│   FastAPI    │────▶│    Redis    │────▶│  PostgreSQL │
│   (Main App) │     │(Cache+Broker)│     │  (Database) │
└──────────────┘     └─────────────┘     └─────────────┘
        │                       │
        │                       ▼
        │              ┌──────────────┐
        └─────────────▶│    Celery    │
                       │   Workers    │
                       └──────────────┘
                                │
                  ┌─────────────┼─────────────┐
                  ▼             ▼             ▼
             Внешний API   Mailhog      Telegram Bot
```

## Быстрый старт

### Требования

- Docker >= 20.10
- Docker Compose >= 2.0

### Запуск

```bash
cd price-monitor

# Копируем файл конфигурации
cp .env.example .env

# Запускаем все сервисы
docker-compose up --build -d

# Проверяем статус
docker-compose ps
```

Сервисы станут доступны:
- **FastAPI API**: http://localhost:8000
- **Swagger Docs**: http://localhost:8000/docs
- **Mailhog UI**: http://localhost:8025
- **Mock External API**: http://localhost:8080

### Остановка

```bash
docker-compose down
docker-compose down -v  # с удалением volumes
```

## Docker Compose сервисы

| Сервис | Порт | Описание |
|--------|------|----------|
| api | 8000 | FastAPI приложение |
| celery_worker | - | Celery воркер для фоновых задач |
| postgres | 5432 | PostgreSQL база данных |
| redis | 6379 | Redis (кэш + брокер) |
| mailhog | 1025, 8025 | SMTP сервер (1025) + веб UI (8025) |
| mock_api | 8080 | Mock внешний API для цен товаров |

## API Документация

### Управление мониторингом товаров

#### Добавить товар на мониторинг

```bash
curl -X POST http://localhost:8000/api/products \
  -H "Content-Type: application/json" \
  -d '{
    "product_url": "https://example.com/laptop",
    "product_name": "Gaming Laptop",
    "target_price": 800.0,
    "currency": "USD",
    "email": "user@example.com"
  }'
```

Ответ:
```json
{
  "id": 1,
  "product_url": "https://example.com/laptop",
  "product_name": "Gaming Laptop",
  "target_price": 800.0,
  "currency": "USD",
  "active": true,
  "created_at": "2024-01-01T00:00:00"
}
```

#### Получить список товаров

```bash
# Все активные товары
curl http://localhost:8000/api/products

# Товары конкретного пользователя
curl "http://localhost:8000/api/products?user_email=user@example.com"
```

#### Удалить мониторинг

```bash
curl -X DELETE http://localhost:8000/api/products/1
```

Ответ:
```json
{"status": "deleted", "product_id": 1}
```

#### Получить историю цен

```bash
curl http://localhost:8000/api/products/1/history?limit=50
```

#### Получить текущую цену

```bash
curl http://localhost:8000/api/products/1/price
```

Если цена закэширована — вернётся кэш. Иначе запустится фоновая проверка.

#### Получить уведомления товара

```bash
curl http://localhost:8000/api/products/1/notifications
```

### Webhooks

#### Платёжное уведомление

Принимает уведомления от платёжных шлюзов для активации/деактивации подписки.

```bash
curl -X POST http://localhost:8000/api/webhooks/payment \
  -H "Content-Type: application/json" \
  -d '{
    "subscription_id": 1,
    "payment_status": "completed",
    "transaction_id": "txn_123",
    "amount": 699.99,
    "currency": "USD"
  }'
```

Статусы: `completed`, `refunded`, `cancelled`

#### Внешнее обновление цены

Принимает данные о цене от внешних источников.

```bash
curl -X POST http://localhost:8000/api/webhooks/external-price \
  -H "Content-Type: application/json" \
  -d '{
    "product_id": 1,
    "current_price": 750.0,
    "currency": "USD",
    "source": "partner_api"
  }'
```

#### Ручной запуск проверки цены

```bash
curl -X POST http://localhost:8000/api/webhooks/trigger-check/1
```

Ответ:
```json
{"status": "check_initiated", "product_id": 1}
```

### Системные эндпоинты

#### Health Check

```bash
curl http://localhost:8000/health
```

Ответ:
```json
{
  "status": "healthy",
  "database": "ok",
  "redis": "ok"
}
```

#### Root

```bash
curl http://localhost:8000/
```

Ответ:
```json
{
  "service": "Price Monitor Service",
  "version": "1.0.0",
  "docs": "/docs"
}
```

## Конфигурация

Скопируйте `.env.example` в `.env` и настройте под себя:

```bash
cp .env.example .env
```

| Переменная | По умолчанию | Описание |
|------------|-------------|----------|
| DATABASE_URL | postgresql+asyncpg://postgres:postgres@localhost:5432/price_monitor | Подключение к PostgreSQL |
| REDIS_URL | redis://localhost:6379/0 | Подключение к Redis (кэш) |
| CELERY_BROKER_URL | redis://localhost:6379/0 | Redis как брокер Celery |
| CELERY_RESULT_BACKEND | redis://localhost:6379/0 | Redis как backend для результатов |
| SMTP_HOST | localhost | SMTP сервер для email |
| SMTP_PORT | 1025 | Порт SMTP |
| SMTP_USER | noreply@example.com | Пользователь SMTP |
| SMTP_PASSWORD | (пусто) | Пароль SMTP |
| FROM_EMAIL | noreply@example.com | От кого письма |
| TELEGRAM_BOT_TOKEN | (пусто) | Токен Telegram бота |
| TELEGRAM_CHAT_ID | (пусто) | Chat ID для уведомлений |
| EXTERNAL_PRICE_API_URL | http://localhost:8080/api/prices | URL внешнего API цен |
| PRICE_CHECK_INTERVAL_MINUTES | 5 | Интервал проверки цен |
| SECRET_KEY | change-me-in-production | Секретный ключ |

## Как это работает

### Цикл жизни мониторинга товара

1. **Создание** — пользователь отправляет `POST /api/products` с URL товара и целевой ценой
2. **Первая проверка** — автоматически запускается Celery задача `check_single_price`
3. **Парсинг цены** — воркер обращается к внешнему API (mock_api в проде) за текущей ценой
4. **Кэширование** — полученная цена сохраняется в Redis с TTL 300 секунд
5. **Сохранение истории** — запись в таблицу `price_history`
6. **Проверка условия** — если цена < target_price, создаётся уведомление
7. **Отправка уведомления** — email через SMTP (Mailhog для тестов) или Telegram

### Периодическая проверка

Celery Beat запускает задачу `check_all_prices` каждые 300 секунд (5 минут). Она проходит все активные мониторы и обновляет цены.

### Кэширование

- Ключ: `price:{product_id}`
- TTL: 300 секунд
- При повторном запросе цена берётся из Redis без обращения к внешнему API

### Webhooks

Используются для интеграции с внешними системами:
- **Платёжные шлюзы** — активируют/деактивируют подписку на мониторинг
- **Партнёрские API** — передают актуальные цены напрямую

## Тесты

```bash
# Установка зависимостей
pip install -r requirements.txt

# Запуск тестов
pytest price-monitor/tests/ -v

# С покрытием
pytest price-monitor/tests/ -v --cov=app --cov-report=html
```

## Структура базы данных

### users
| Column | Type | Description |
|--------|------|-------------|
| id | Integer | Primary Key |
| email | String(255) | Email пользователя (unique) |
| telegram_id | String(100) | Telegram ID (nullable) |

### product_monitors
| Column | Type | Description |
|--------|------|-------------|
| id | Integer | Primary Key |
| user_id | Integer | FK -> users.id |
| product_url | String(2048) | URL товара |
| product_name | String(500) | Название товара |
| target_price | Float | Целевая цена |
| currency | String(10) | Валюта (USD по умолчанию) |
| active | Boolean | Активен ли мониторинг |
| created_at | DateTime | Дата создания |
| updated_at | DateTime | Последнее обновление |

### price_history
| Column | Type | Description |
|--------|------|-------------|
| id | Integer | Primary Key |
| product_monitor_id | Integer | FK -> product_monitors.id |
| price | Float | Зафиксированная цена |
| currency | String(10) | Валюта |
| timestamp | DateTime | Время фиксации |
| source | String(50) | Источник данных |

### notifications
| Column | Type | Description |
|--------|------|-------------|
| id | Integer | Primary Key |
| user_id | Integer | FK -> users.id |
| product_monitor_id | Integer | FK -> product_monitors.id (nullable) |
| notification_type | String(50) | Тип: price_drop, price_alert |
| status | String(20) | pending, sent, failed |
| channel | String(20) | email, telegram |
| created_at | DateTime | Время создания |

## Mock External API

Mock API имитирует внешний сервис цен. Доступны следующие товары:

| Product ID | Название | Базовая цена | Дисперсия |
|------------|----------|-------------|-----------|
| laptop | Gaming Laptop | $999.99 | ±$200 |
| phone | Smart Phone | $699.99 | ±$150 |
| headphones | Headphones | $149.99 | ±$50 |
| tablet | Tablet | $449.99 | ±$100 |
| camera | Camera | $799.99 | ±$180 |

### Эндпоинты Mock API

```bash
# Получить цену конкретного товара
curl http://localhost:8080/api/prices/laptop

# Получить все цены
curl http://localhost:8080/api/prices

# Health check
curl http://localhost:8080/health
```

Ответ:
```json
{
  "product": "Gaming Laptop",
  "price": 950.42,
  "currency": "USD",
  "timestamp": 1704067200.0
}
```

## Troubleshooting

### Не запускается celery_worker

Проверьте что Redis доступен:
```bash
docker-compose exec redis redis-cli ping
# Должно ответить: PONG
```

### Письма не приходят в Mailhog

Убедитесь что SMTP настроен правильно:
- SMTP_HOST=localhost (или mailhog для Docker)
- SMTP_PORT=1025
- Проверьте веб UI: http://localhost:8025

### База данных не подключена

Проверьте подключение к PostgreSQL:
```bash
docker-compose exec postgres psql -U postgres -d price_monitor -c "SELECT 1"
```

### Ошибки при создании миграций Alembic

```bash
docker-compose exec api alembic upgrade head
```

## Разработка

### Запуск с hot-reload

```bash
docker-compose up api mailhog redis postgres
```

FastAPI запущен с `--reload`, изменения в коде применятся автоматически.

### Локальный запуск без Docker

```bash
# Установка зависимостей
pip install -r requirements.txt

# Настройка .env
cp .env.example .env

# Запуск PostgreSQL и Redis локально (или через Docker)
docker run -d --name pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -p 5432:5432 postgres:16-alpine
docker run -d --name redis -p 6379:6379 redis:7-alpine

# Инициализация базы
python -c "from app.models.database import init_db; import asyncio; asyncio.run(init_db())"

# Запуск API
uvicorn app.main:app --reload --port 8000

# Запуск Celery Worker (отдельний терминал)
celery -A app.celery_config worker --loglevel=info --concurrency=4

# Mock API
cd mock_api && python server.py
```

## License

MIT