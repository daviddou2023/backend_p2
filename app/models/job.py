"""
SQLAlchemy Data Models.
Defines the database schema for Jobs and Logs.
"""
from datetime import UTC, datetime

from sqlalchemy import String, Integer, DateTime, Text, JSON, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.orm import relationship
from app.core.database import Base
import uuid
from enum import StrEnum

class JobStatus(StrEnum):
    """
    Enum representing the lifecycle states of a background job.
    """
    PENDING = "PENDING"     # 已建库，等待worker
    RUNNING = "RUNNING"     # Worker已经取走
    SUCCESS = "SUCCESS"     # Task 成功完成
    FAILED = "FAILED"       # Task 抛异常
    CANCELLED = "CANCELLED" # 用户取消task

# 主表
class Job(Base):
    """
    Database model for a Background Job.
    Acts as the single source of truth for task status, inputs, and results.
    """
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    status: Mapped[str] = mapped_column(String, default=JobStatus.PENDING.value)
    input_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    logs: Mapped[list["JobLog"]] = relationship(back_populates="job", cascade="all, delete-orphan")

# 日志表
class JobLog(Base):
    """
    Detailed log entry for a specific job.
    Used to provide granular progress updates and error details to the user.
    """
    __tablename__ = "job_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)  # ← 加索引
    level: Mapped[str] = mapped_column(String, default="INFO")
    message: Mapped[str] = mapped_column(Text)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))

    job: Mapped["Job"] = relationship(back_populates="logs")
