"""Celery application configured for RabbitMQ exact-job dispatch."""

from celery import Celery

from ecusa_lead_engine.core.config import get_settings

settings = get_settings()
broker_url = (
    settings.celery_broker_url.get_secret_value()
    if settings.celery_broker_url is not None
    else "amqp://guest:guest@127.0.0.1:5672//"
)

celery_app = Celery("ecusa_lead_engine", broker=broker_url, include=["ecusa_lead_engine.tasks"])
celery_app.conf.update(
    task_default_queue=settings.celery_queue_name,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=False,
    worker_prefetch_multiplier=1,
    worker_concurrency=1,
    broker_connection_retry_on_startup=True,
    broker_connection_timeout=3.0,
    broker_transport_options={"confirm_publish": True},
    task_publish_retry=False,
)
