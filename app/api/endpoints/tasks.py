"""
Task Endpoints.
Handles the submission, monitoring, and cancellation of background tasks.
Follows the Async Task Queue pattern:
1. Submit Task -> Return 202 Accepted + Task ID
2. Poll/Stream Status -> Return JSON/SSE
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
# 查询 Celery 任务状态（SSE 里用到）
from celery.result import AsyncResult
# Worker 里定义的任务 + Celery 实例
from app.worker import process_vector_data, celery_app
from app.schemas.job import TaskCreate, TaskResponse, TaskStatusResponse, LogEntry
from app.core.database import get_db
# ORM 模型 + 状态枚举
from app.models.job import Job, JobLog, JobStatus
# 构建 SSE 流式响应
from fastapi.responses import StreamingResponse
import asyncio
import json
import datetime
import time

router = APIRouter()

@router.post("/tasks", response_model=TaskResponse, status_code=202)
async def create_task(payload: TaskCreate, db: AsyncSession = Depends(get_db)):
    """
    Submit a long-running task and persist it to the database.
    """
    # Create Job record
    new_job = Job(
        input_payload=payload.model_dump(mode="json"), # Pydantic v2 废弃 .dict()
        status=JobStatus.PENDING.value
    )
    db.add(new_job)
    # 持久化到数据库，状态为 PENDING
    await db.commit()
    # 提交后刷新，拿到数据库生成的 new_job.id(主键)
    await db.refresh(new_job)

    # 用数据库主键作为 Celery task_id
    if payload.task_type == "web_scrape":
        # 任务分配方式一：按照任务名字符串发送
        task = celery_app.send_task(
            "scrape_website",
            args=[new_job.id, payload.url],
            task_id=new_job.id # #  把 DB 主键直接作为 Celery 任务 ID
        )
    else:
        # 任务分配方式二：用任务对象发送
        task = process_vector_data.apply_async(
            args=[new_job.id, payload.vector_data, payload.metadata, payload.duration],
            task_id=new_job.id
        )

    return TaskResponse(task_id=new_job.id, status="Processing") # 这里Processing是通过SSE返回给客户端的，而DB中真正存的是 PENDING

# 由 Pydantic 做输出序列化与字段裁剪。相比 Celery backend，从数据库查列表更可靠
@router.get("/tasks", response_model=list[TaskStatusResponse])
async def list_tasks(skip: int = 0, limit: int = 10, db: AsyncSession = Depends(get_db)):
    """
    任务列表（分页）
    """
    result = await db.execute(select(Job).offset(skip).limit(limit).order_by(Job.created_at.desc()))
    jobs = result.scalars().all()
    return jobs

# 查询单个任务（含日志预加载）
@router.get("/tasks/{task_id}", response_model=TaskStatusResponse)
async def get_task_status(task_id: str, db: AsyncSession = Depends(get_db)):
    """
    Get the status and details of a specific job from the database.
    """
    # 预加载关联的日志集合，避免N+1查询
    result = await db.execute(select(Job).options(selectinload(Job.logs)).where(Job.id == task_id))
    job = result.scalars().first()

    if not job:
        raise HTTPException(status_code=404, detail="Task not found")

    return job

# 任务日志
@router.get("/tasks/{task_id}/logs", response_model=list[LogEntry])
async def get_task_logs(task_id: str, db: AsyncSession = Depends(get_db)):
    """
    Retrieve logs for a specific job.
    """
    # 查JobLog表，按时间正序返回
    result = await db.execute(select(JobLog).where(JobLog.job_id == task_id).order_by(JobLog.timestamp))
    logs = result.scalars().all()
    return logs

# 取消任务
@router.delete("/tasks/{task_id}", status_code=204)
async def cancel_task(task_id: str, db: AsyncSession = Depends(get_db)):
    """
    Cancel a running task.
    """
    result = await db.execute(select(Job).where(Job.id == task_id))
    job = result.scalars().first()

    if not job:
        raise HTTPException(status_code=404, detail="Task not found")

    # revoke 把任务标记为撤销；terminate=True 会向正在执行的 worker 进程发信号强制终止（SIGTERM）
    celery_app.control.revoke(task_id, terminate=True)

    # Update DB status
    job.status = JobStatus.CANCELLED.value
    job.completed_at = datetime.datetime.now(datetime.UTC)
    await db.commit()

    return

# SSE流式推送
@router.get("/tasks/{task_id}/stream")
# SSE 的状态不用DB，直接读 celery backend，避免长时间占用依赖注入的db
async def stream_task_status(task_id: str, request: Request):
    """
    Stream task status updates using Server-Sent Events (SSE).
    """
    async def event_generator():
        MAX_DURATION = 600      # 总超时：10 分钟，兜底防永久挂起
        POLL_INTERVAL = 1       # 轮询间隔
        KEEPALIVE_INTERVAL = 15 # 空闲时发心跳，防止代理断开
        start = time.monotonic()
        last_sent = time.monotonic()

        while True:
            # 客户端断开检测
            if await request.is_disconnected():
                break

            # 总超时兜底
            if time.monotonic() - start > MAX_DURATION:
                yield f"data: {json.dumps({'task_id': task_id, 'status': 'TIMEOUT', 'result': None})}\n\n"
                break


            task_result = celery_app.AsyncResult(task_id) # 显式绑定 celery_app
            
            data = {
                "task_id": task_id,
                "status": task_result.status,
                "result": None
            }

            if task_result.status == 'PROGRESS':
                data["result"] = task_result.result
            elif task_result.ready():
                data["result"] = task_result.result
            
            yield f"data: {json.dumps(data)}\n\n" # 序列化并符合SSE格式
            last_sent = time.monotonic()

            # 任务终结则结束
            if task_result.ready():
                break

            # 空闲心跳：长时间无状态变化时发送注释行保活
            try:
                await asyncio.wait_for(asyncio.sleep(POLL_INTERVAL), timeout=POLL_INTERVAL + 5)
            except asyncio.CancelledError:
                # 客户端断开时 Starlette 可能取消该任务，干净退出
                break

            # 若距上次推送超过 KEEPALIVE_INTERVAL，发一条 SSE 注释保活
            if time.monotonic() - last_sent >= KEEPALIVE_INTERVAL:
                yield ": keepalive\n\n"
                last_sent = time.monotonic()

    return StreamingResponse(
        event_generator(), 
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # 关闭 Nginx 缓冲，保证实时
            "Connection": "keep-alive",
        },
    )
