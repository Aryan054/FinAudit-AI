import ssl

from celery import Celery

from app.config import get_settings

settings = get_settings()

use_memory = settings.celery_task_always_eager or not (settings.celery_broker_url or "").strip()
broker_url = "memory://" if use_memory else settings.celery_broker_url.strip()
result_backend = (
    "cache+memory://"
    if use_memory or not (settings.celery_result_backend or "").strip()
    else settings.celery_result_backend.strip()
)

extra_conf: dict = {}
if broker_url.startswith("rediss://"):
    extra_conf["broker_use_ssl"] = {"ssl_cert_reqs": ssl.CERT_NONE}
if result_backend.startswith("rediss://"):
    extra_conf["redis_backend_use_ssl"] = {"ssl_cert_reqs": ssl.CERT_NONE}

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
    broker_transport_options={"socket_connect_timeout": 1, "socket_timeout": 1},
    **extra_conf,
)
