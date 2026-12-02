"""
Observability Configuration.
Initializes OpenTelemetry tracing and exports traces to Jaeger (via OTLP).
"""
# api 层：全局API，用于设置TraceProvider
from opentelemetry import trace
# 把 span 通过 OTLP/gRPC 协议发给后端（Jaeger）
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
# 描述这个服务是谁
from opentelemetry.sdk.resources import Resource
# 追踪器提供者，负责创建 Tracer
from opentelemetry.sdk.trace import TracerProvider
# 批量处理 span 并异步导出
from opentelemetry.sdk.trace.export import BatchSpanProcessor

# 插桩库：自动为 Fastapi请求创建 span
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
# 自动为 DB 查询创建 span
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
# 自动为 Celery 任务创建 span
from opentelemetry.instrumentation.celery import CeleryInstrumentor
import os

# 初始化追踪器
def init_tracer(service_name: str):
    """
    Sets up the OpenTelemetry TracerProvider and adds an OTLP/gRPC exporter.
    This enables sending traces to the Jaeger collector defined in OTEL_EXPORTER_OTLP_ENDPOINT.
    """
    # check if OTEL_EXPORTER_OTLP_ENDPOINT is set
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        print("OTEL_EXPORTER_OTLP_ENDPOINT not set, skipping telemetry.")
        return

    resource = Resource.create(attributes={"service.name": service_name}) # service.name 是最重要的资源属性：Jaeger 里按服务名筛选、区分链路
    tracer_provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(tracer_provider)
    
    # 把 span 通过 OTLP 协议 over gRPC 发出去
    otlp_exporter = OTLPSpanExporter()

    # 把 span 攒批（默认每 5 秒或满 512 条）后异步导出
    span_processor = BatchSpanProcessor(otlp_exporter)
    tracer_provider.add_span_processor(span_processor)

def instrument_fastapi(app):
    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        FastAPIInstrumentor.instrument_app(app)
        # SQLAlchemyInstrumentor().instrument(enable_commenter=True, comment_check_query=True)

from opentelemetry.instrumentation.requests import RequestsInstrumentor

def instrument_celery(app):
     if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        CeleryInstrumentor().instrument()
        RequestsInstrumentor().instrument()
        # SQLAlchemyInstrumentor().instrument(enable_commenter=True, comment_check_query=True)
