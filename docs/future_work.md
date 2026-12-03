# 后续工作与改进方向

以下是基于当前代码与 Compose 配置梳理的待办事项；它们尚未由项目完整实现。

## 1. 保证任务记录与入队一致

`POST /tasks` 先提交 PostgreSQL，再调用 Celery 入队。若入队失败，会留下 `PENDING` 记录。可以设计事务发件箱（outbox）或失败补偿，并提供排查与重投机制。

## 2. 增加幂等控制

`task_acks_late=True` 与 `task_reject_on_worker_lost=True` 允许 Worker 失联后重新投递，但现有 Worker 没有检查任务是否已经完成，也没有请求幂等键。需要分别处理重复提交和重复执行；简单的“先查状态再执行”也要考虑并发竞争。

## 3. 明确失败任务处理

当前任务使用 Celery 自动重试和 Tenacity 重试，但没有独立的死信队列或人工重放流程。应定义可重试错误、最大次数、失败告警和人工处理入口。

## 4. 统一进度与状态

数据库存储持久状态，Redis Result Backend 存储临时进度。SSE 应验证任务 ID，并说明 `FAILED` 与 `FAILURE` 等状态映射；取消任务与成功回调之间的竞争也需处理。

## 5. 安全与输入约束

为任务接口增加认证、授权和限流。抓取任务接收用户提供的 URL，需防范 SSRF，并限制可访问的目标。详见 [安全指南](security_guidelines.md)。

## 6. 部署与运维

当前 Redis 服务没有启用 AOF，Flower 没有认证；Compose 使用开发模式的 `uvicorn --reload`。生产部署应重新设计凭据、持久化、健康检查、日志与监控。AKS 容量估算见 [资源规划指南](aks_sizing_guide.md)，其数字需要真实压测验证。

## 7. 运行环境一致性

当前 `Dockerfile` 基于 Python 3.9，而模型代码使用 `StrEnum`、`datetime.UTC` 和 `dict | None` 等较新语法或标准库接口。构建容器前需统一 Python 版本与依赖。
