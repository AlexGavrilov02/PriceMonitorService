from celery import Celery

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "price_monitor",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    beat_schedule={
        "check-all-prices": {
            "task": "app.tasks.monitor_tasks.check_all_prices",
            "schedule": 300.0,
        },
    },
)