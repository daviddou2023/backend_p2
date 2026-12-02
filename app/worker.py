"""
Celery Worker Module.
Contains the actual business logic for long-running tasks.
Implements:
1. Database Persistence (via DatabaseTask base class)
2. Resiliency Patterns (Circuit Breaker, Retries)
3. Observability (OpenTelemetry instrumentation)
"""
import os
import time
import datetime
from celery import Task # Celery任务基类，用于自定义 DatabaseTask
import tenacity # 重试库（指数退避重试）
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
import pybreaker # 熔断器库（连续失败后「跳闸」阻断调用）
from app.core.database import SessionLocal # 同步 SQLAlchemy 会话工厂（worker 是同步进程，不用异步 session）
from app.models.job import Job, JobLog, JobStatus
from app.services.mock_external import MockExternalService # 模拟外部服务
import requests
from bs4 import BeautifulSoup # 爬虫任务的 HTTP 请求与 HTML 解析

from app.core.celery_app import celery_app

# --- 弹性配置：熔断器 + 模拟外部服务 ---

# 连续失败5次后跳闸，跳闸后60s才允许试探恢复
service_breaker = pybreaker.CircuitBreaker(state_storage=pybreaker.CircuitMemoryStorage(pybreaker.STATE_CLOSED), fail_max=5, reset_timeout=60)

mock_service = MockExternalService(failure_rate=0.3) # 模拟30%概率失败的外部服务，用来真实触发重试和熔断机制


@service_breaker # 外层熔断
@retry(          # 内层重试
    stop=stop_after_attempt(5), 
    wait=wait_exponential(multiplier=1, min=2, max=10), # 指数退避
    retry=retry_if_exception_type(ConnectionError), # 只对 ConnectionError 重试，其他异常直接抛出
    reraise=True # 重试耗尽后抛出原始异常
)


def call_external_service_safely(data: list, metadata: dict):
    """
    Calls the external service with Retry (Tenacity) and Circuit Breaker (PyBreaker) protection.
    """
    return mock_service.perform_risky_operation(data, metadata)

# 自定义任务基类
# 利用celery的任务生命周期钩子，在任务成功/失败/重试时自动把状态写回 postgresql，确保DB是任务状态的唯一真相源
class DatabaseTask(Task):
    """
    Custom Celery Task base class.
    Automatically updates the Job status in PostgreSQL upon success, failure, or retry.
    This ensures the Database is always the "Source of Truth" for job status.
    """
    def on_success(self, retval, task_id, args, kwargs):
        job_id = kwargs.get('job_id') or (args[0] if args else None)
        if job_id:
            with SessionLocal() as db:
                job = db.query(Job).filter(Job.id == job_id).first()
                if job:
                    job.status = JobStatus.SUCCESS.value # 更新状态
                    job.result_payload = retval # 写入任务返回值
                    job.completed_at = datetime.datetime.now(datetime.UTC)
                    db.commit()

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        job_id = kwargs.get('job_id') or (args[0] if args else None)
        if job_id:
            with SessionLocal() as db:
                job = db.query(Job).filter(Job.id == job_id).first()
                if job:
                    job.status = JobStatus.FAILED.value
                    # 将错误写入日志
                    log = JobLog(job_id=job_id, level="ERROR", message=str(exc))
                    db.add(log)
                    job.completed_at = datetime.datetime.now(datetime.UTC)
                    db.commit()

    def on_retry(self, exc, task_id, args, kwargs, einfo):
        job_id = kwargs.get('job_id') or (args[0] if args else None)
        if job_id:
            with SessionLocal() as db:
                job = db.query(Job).filter(Job.id == job_id).first()
                if job:
                    job.retry_count += 1
                    # 将警告写入日志
                    log = JobLog(job_id=job_id, level="WARNING", message=f"Retrying task: {str(exc)}")
                    db.add(log)
                    db.commit()

# 将写一条日志到DB的行为封装成函数
def log_to_db(job_id: str, message: str, level: str = "INFO"):
    with SessionLocal() as db:
        log = JobLog(job_id=job_id, level=level, message=message)
        db.add(log)
        db.commit()


# 任务一：模拟向量处理
@celery_app.task(
        name="process_vector_data",  # 显式任务名，和API层 apply_async 对应
        base=DatabaseTask, # 使用自定义基类，获得成功/失败/重试自动落库能力
        bind=True, # 注入self
        autoretry_for=(Exception,),  # celery层自动重试：捕获所有异常
        retry_backoff=True, # 重试间隔指数退避
        retry_kwargs={'max_retries': 3}
    )
def process_vector_data(self, job_id: str, vector_data: list[float], metadata: dict, duration: int = 10):
    """
    Simulates a long-running vector DB operation with progress updates and persistence.
    """
    # 1. 标记 RUNNING + 记录开始时间
    with SessionLocal() as db:
        job = db.query(Job).filter(Job.id == job_id).first()
        if job:
            job.status = JobStatus.RUNNING.value
            job.started_at = datetime.datetime.now(datetime.UTC)
            db.commit()

    log_to_db(job_id, "Task started processing.")

    # 2. 分步循环，模拟长时间处理
    total_steps = duration
    for i in range(total_steps):
        time.sleep(1)
        
        message = f'Processing chunk {i + 1}/{total_steps}...'
        # 3. 上报进度到 celery backend
        self.update_state(state='PROGRESS', meta={
            'current': i + 1,
            'total': total_steps,
            'message': message,
            'job_id': job_id
        })

        # 4. 每隔约 1/5 的步数，调用一次外部服务并写日志
        if i % max(1, total_steps // 5) == 0:
            log_to_db(job_id, message)
            try:
                result = call_external_service_safely(vector_data, metadata)
                log_to_db(job_id, f"External Service Success: {result['external_id']}")
            except pybreaker.CircuitBreakerError: # 熔断器跳闸，直接拒绝
                log_to_db(job_id, "External Service Skipped (Circuit Breaker OPEN)", level="WARNING")
            except Exception as e:
                log_to_db(job_id, f"External Service Failed after retries: {str(e)}", level="ERROR")
    
    log_to_db(job_id, "Task processing complete.")

    # 返回后会被 DatabaseTask.on_success 写入 result_payload
    return {
        "processed_vectors": len(vector_data),
        "status": "indexed",
        "metadata_processed": metadata
    }

# 任务二：真实爬虫
@celery_app.task(
        name="scrape_website", 
        base=DatabaseTask, 
        bind=True, 
        autoretry_for=(Exception,), 
        retry_backoff=True, 
        retry_kwargs={'max_retries': 3}
    )
def scrape_website(self, job_id: str, url: str):
    """
    Scrapes a website and extracts metadata.
    """
    with SessionLocal() as db:
        job = db.query(Job).filter(Job.id == job_id).first()
        if job:
            job.status = JobStatus.RUNNING.value
            job.started_at = datetime.datetime.now(datetime.UTC)

    log_to_db(job_id, f"Starting scrape for {url}")

    try:
        # Simulate some setup time
        time.sleep(1)
        self.update_state(state='PROGRESS', meta={'message': 'Connecting to site...', 'job_id': job_id})
        
        # 1. 发HTTP请求，带UA 和超时
        log_to_db(job_id, "Sending HTTP GET Request...")
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        # 2. 解析HTML
        self.update_state(state='PROGRESS', meta={'message': 'Parsing HTML...', 'job_id': job_id})
        log_to_db(job_id, "Parsing HTML content...")
        soup = BeautifulSoup(response.content, 'html.parser')
        
        # 模拟处理时间
        time.sleep(2)
        
        # 3. 提取 title / description / 统计 h1/links/images
        title = soup.title.string if soup.title else "No Title"
        description = "No description"
        meta_desc = soup.find("meta", attrs={"name": "description"})
        if meta_desc:
            description = meta_desc.get("content")
            
        h1_count = len(soup.find_all('h1'))
        links = len(soup.find_all('a'))
        images = len(soup.find_all('img'))
        
        result = {
            "url": url,
            "title": title,
            "description": description,
            "stats": {
                "h1_tags": h1_count,
                "links": links,
                "images": images
            }
        }
        
        log_to_db(job_id, "Scrape complete successfully.")
        return result

    except Exception as e:
        error_msg = f"Scrape failed: {str(e)}"
        log_to_db(job_id, error_msg, level="ERROR")
        # Explicitly fail the task state so the listener catches it
        self.update_state(state='FAILURE', meta={
            'exc_type': type(e).__name__,
            'exc_message': str(e),
            'job_id': job_id
        })
        raise e