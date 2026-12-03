# 系统架构

## 整体设计

Long Running API Demo 使用**异步任务队列**处理超过普通 HTTP 请求时限的工作。FastAPI 接收请求，在 PostgreSQL 中保存任务记录，并通过 Redis Broker 把任务交给 Celery Worker；Worker 执行任务、写入数据库，同时把临时进度写入 Redis Result Backend。浏览器既可查询数据库状态，也可通过 SSE 接收进度。

```mermaid
graph TD
    Client[浏览器或 API 客户端] -->|POST /tasks| API[FastAPI]
    Client -->|GET /tasks 与 GET /tasks/:id| API
    Client -->|GET /tasks/:id/stream| API
    API -->|读写任务记录| DB[(PostgreSQL)]
    API -->|提交任务| Redis[Redis Broker]
    Worker[Celery Worker] -->|领取任务| Redis
    Worker -->|更新进度| Redis
    Worker -->|更新状态与日志| DB
    Worker -->|抓取网页| External[外部网站]
    API -.->|追踪| Jaeger[Jaeger]
    Worker -.->|追踪| Jaeger
```

## 组件与代码位置

| 组件 | 作用 | 当前代码 |
| :--- | :--- | :--- |
| FastAPI | 参数校验、创建任务、查询与取消、SSE 输出 | `app/main.py`、`app/api/endpoints/tasks.py` |
| Celery Worker | 执行向量模拟任务和网页抓取；维护状态及日志 | `app/worker.py` |
| Redis | Celery Broker 和 Result Backend | `app/core/celery_app.py`、`docker-compose.yml` |
| PostgreSQL | 持久化 `Job` 和 `JobLog` | `app/core/database.py`、`app/models/job.py` |
| OpenTelemetry / Jaeger | 收集和查看追踪信息 | `app/core/telemetry.py`、Compose 的 `jaeger` 服务 |
| Flower | 查看 Celery Worker 与任务 | Compose 的 `flower` 服务 |

FastAPI 使用异步 `AsyncSession`，Celery Worker 使用同步 `Session`；它们连接同一个 PostgreSQL 数据库。应用启动时调用 `Base.metadata.create_all` 创建尚不存在的表，这不能替代数据库迁移。

## 当前目录

```text
app/
├── api/
│   ├── endpoints/tasks.py  # 任务接口
│   └── router.py           # 汇总路由
├── core/
│   ├── config.py           # 环境配置
│   ├── database.py         # Engine 与 Session 工厂
│   ├── celery_app.py       # Celery 配置和任务模块注册
│   └── telemetry.py        # 追踪配置
├── models/job.py           # SQLAlchemy 模型
├── schemas/job.py          # 请求与响应模型
├── static/index.html       # 演示页面
├── worker.py               # Celery 任务
└── main.py                 # FastAPI 入口
```

## 关键请求流程

### 提交任务

1. 客户端发送 `POST /tasks`；Pydantic 使用 `TaskCreate` 校验请求。
2. API 创建 `PENDING` 的 `Job`，先提交到 PostgreSQL。
3. API 使用数据库主键作为 Celery `task_id`，向 Redis Broker 入队。
4. API 返回 `202 Accepted`、`task_id` 和响应字段 `status: "Processing"`。数据库状态仍是 `PENDING`。

当前实现中，数据库提交和入队不在同一个原子事务中。入队失败时可能留下未被执行的 `PENDING` 记录。

### 执行任务

1. Worker 从 Broker 领取任务，在数据库中将状态改为 `RUNNING`。
2. 向量任务逐步执行，调用 `self.update_state(state="PROGRESS", meta=...)` 将进度写入 Redis；`JobLog` 记录到 PostgreSQL。网页抓取任务还会请求外部 URL。
3. 成功、失败或重试时，`DatabaseTask` 钩子更新数据库状态、结果或日志。

数据库的 `FAILED` 与 Celery Backend 的 `FAILURE` 是不同状态命名，不应混为同一字段。

### 查询、进度与取消

- `GET /tasks` 查询数据库中的任务列表。
- `GET /tasks/{task_id}` 查询数据库中的单个任务，并通过 `selectinload(Job.logs)` 预加载日志。
- `GET /tasks/{task_id}/logs` 查询日志。
- `GET /tasks/{task_id}/stream` 每秒轮询 Celery Result Backend，以 `StreamingResponse` 向浏览器发送 SSE；详见 [SSE 指南](streaming_guide.md)。
- `DELETE /tasks/{task_id}` 向 Celery 发送撤销指令，并将数据库状态设为 `CANCELLED`。当前代码没有消除撤销与 Worker 成功回调之间的竞争。

## 可靠性：已配置与待实现

- Celery 配置了 `task_acks_late=True`、`task_reject_on_worker_lost=True` 和 Redis `visibility_timeout=3600`。这些设置有助于 Worker 异常退出后的重新投递，也意味着任务可能重复执行。
- 当前 Worker **没有**在执行前检查 `SUCCESS` 并跳过重复任务；请求侧也没有幂等键。
- 当前 Compose 的 Redis 服务**没有**启用 AOF；不要把数据库持久化误认为队列消息也已持久化。
- PostgreSQL 使用命名卷 `postgres_data` 保存数据库文件。正常停止和重新启动容器后，卷中的数据仍可用；删除该卷则会丢失数据。
- 任务执行状态以数据库为持久记录，Redis 保存临时进度。Flower 用于运维观察，业务逻辑不应依赖 Flower。

## 任务 ID 丢失后如何找回

客户端可通过 `GET /tasks` 查询任务列表，演示页面也使用 `localStorage` 保存已提交的 ID。但接口目前没有用户身份或所有权过滤；真实业务应在认证后仅返回当前用户的任务。

## 本地访问地址

按当前 `docker-compose.yml`，API 映射到主机 `8001`，Flower 为 `5555`，Jaeger 为 `16686`，PostgreSQL 为 `5433`。这些是主机端口；容器间使用服务名和容器端口通信。
