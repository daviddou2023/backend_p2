from celery import Celery
from app.core.config import settings
# opentelemetry初始化与celery自动埋点
from app.core.telemetry import init_tracer, instrument_celery
import os

# Initialize Tracer for Worker if this file is loaded by the worker process
# A simple heuristic: check if we are in a worker context or if env var is set
if os.getenv("OTEL_SERVICE_NAME") == "worker-service":
    init_tracer("worker-service")
    instrument_celery(None) #  OpenTelemetry 的 Celery 自动插桩，自动为任务创建span

celery_app = Celery(
    "worker", # 应用名
    broker=settings.CELERY_BROKER_URL,  # 任务队列地址
    backend=settings.CELERY_RESULT_BACKEND, # 结果存储地址
    include=["app.worker"] # 告诉 Celery 启动时自动导入 app.worker 模块，从而注册里面用 @celery_app.task 定义的所有任务
)

celery_app.conf.update(
    task_serializer="json", # 任务消息用 JSON 序列化
    accept_content=["json"], # 只接受 JSON 内容
    result_serializer="json", # 结果也用JSON 序列化
    timezone="UTC",
    enable_utc=True,
    # Reliability Settings:
    task_acks_late=True, # worker 执行完任务才 ACK。若执行中崩溃，消息仍在队列（或超时后重回队列），任务会被重新执行，不丢失。
    task_reject_on_worker_lost=True, # 把任务重新放回队列（re-queue），让其他/重启后的 worker 再执行。配合 task_acks_late，共同保证「worker 意外死亡不丢任务」
    broker_transport_options={"visibility_timeout": 3600}, # 1 hour visibility timeout. If worker doesn't ACK in 1h, task is re-queued.
)
