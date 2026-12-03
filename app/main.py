"""
主应用的入口.
初始化FastAPI -> 注册路由 -> 配置 OpenTelemrtry链路追踪
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles # 挂载静态资源目录
from fastapi.responses import FileResponse
from app.core.config import settings
from app.core.database import init_db
from app.api.router import api_router
# SQLAlchemy 的 Base.metadata 只有在模型类被导入（定义）时才会登记表结构。
import app.models.job


from app.core.telemetry import init_tracer, instrument_fastapi, instrument_celery

# 在创建 FastAPI 应用之前初始化追踪器，服务名设为 "api-service"
# 配置 OpenTelemetry 的 TracerProvider，让后续产生的span能够上报到 Jaeger
init_tracer("api-service")
instrument_celery(None)  # API 发布任务时创建 Span，并把追踪上下文写入消息

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        # 异步初始化数据库（建表/迁移/连接池预热）
        await init_db()
    except Exception as e:
        print(f"STARTUP ERROR: {e}")  # 在生产环节建议改用 logging
        # Keep running to allow diagnosis, or re-raise if fatal
        # raise e

    yield


app = FastAPI(title=settings.PROJECT_NAME, lifespan=lifespan)

# 调用 OpenTelemetry 的 FastAPI自动插桩，为每个进入的HTTP请求都会自动生成一个span，记录路径、方法、状态码、耗时等
instrument_fastapi(app)

# 把 app/static/ 目录挂到 URL /static，供前端页面引用 CSS/JS。
app.mount("/static", StaticFiles(directory="app/static"), name="static")

@app.get("/")
async def read_root():
    # 访问 / 时直接返回静态 HTML 文件，作为演示 UI 的入口页
    return FileResponse('app/static/index.html')

app.include_router(api_router)
