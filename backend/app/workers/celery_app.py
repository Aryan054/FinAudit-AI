from celery import Celery

from app.config import get_settings

settings = get_settings()

broker_url = "memory://" if settings.celery_task_always_eager else settings.celery_broker_url
result_backend = "cache+memory://" if settings.celery_task_always_eager else settings.celery_result_backend

celery_app = Celery(
    "finaudit_worker",
    broker=broker_url,
    backend=result_backend,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_always_eager=settings.celery_task_always_eager,
    task_eager_propagates=False,
    task_store_eager_result=not settings.celery_task_always_eager,
)
