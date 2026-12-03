from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy import create_engine
from app.core.config import settings

# Async for FastAPI
engine = create_async_engine(settings.DATABASE_URL, echo=False) # 异步驱动 URL
# 构建会话工厂
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

# Sync for Celery
sync_engine = create_engine(settings.SYNC_DATABASE_URL, echo=False) # 同步驱动 URL
SessionLocal = sessionmaker(
    bind=sync_engine, autocommit=False, autoflush=False
)

class Base(DeclarativeBase):
    """Base class for all ORM models."""

async def get_db():
    # 每个请求开一个会话，请求结束自动关闭
    async with AsyncSessionLocal() as session:
        yield session # 把会话交给路由函数使用

async def init_db():
    # 开启一个事务性连接，退出时自动 commit
    async with engine.begin() as conn:
        # 根据 metadata 里登记的所有表，创建尚不存在的表
        await conn.run_sync(Base.metadata.create_all)
