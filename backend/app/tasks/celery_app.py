from celery import Celery

from app.core.config import get_settings

settings = get_settings()
celery_app = Celery(
    "ast_auto", broker=settings.redis_url, backend=settings.redis_url, include=["app.tasks.search"]
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_time_limit=180,
    task_soft_time_limit=150,
    result_expires=3600,
    worker_concurrency=4,
    broker_transport_options={"socket_timeout": 3, "socket_connect_timeout": 3},
    task_publish_retry_policy={"max_retries": 2, "interval_start": 0, "interval_step": 1},
)
