"""Celery 异步 Worker 与 Beat 周期调度实例（Redis Broker / Backend）。"""

from celery import Celery

from app.shared.config.app_config import get_cfg


def create_celery_app() -> Celery:
    cfg = get_cfg()
    redis_url = cfg.redis_url.get_secret_value()
    app = Celery(
        "etl_agent",
        broker=redis_url,
        backend=redis_url,
        include=["app.execution.tasks"],
    )
    app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        beat_schedule={
            "poll-harness-outbox-every-10s": {
                "task": "app.execution.tasks.poll_outbox_task",
                "schedule": 10.0,
            }
        },
    )
    return app


celery_app = create_celery_app()
