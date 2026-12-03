# 长时间任务：最佳实践与常见问题

本文结合当前项目说明长时间任务系统的设计取舍。标为“建议”的能力不代表项目已经实现。

## 1. 大请求体与 Claim Check 模式

Redis Broker 主要用于传递任务消息。将大块数据直接放进队列会增加内存、网络与序列化开销。**建议**将大数据存入对象存储，只把对象 ID 或地址传给 Worker。

```python
# 大数据直接进入队列
process_vector_data.delay(large_json_object)

# 传递外部存储中的引用；示意代码，项目中尚未实现 upload_to_blob
blob_url = upload_to_blob(large_json_object)
process_vector_data.delay(blob_url)
```

当前项目的向量任务直接传递 `vector_data`，适合小规模演示；`TaskCreate` 没有限制向量列表大小。

## 2. 重复投递与幂等

当前 Celery 配置 `task_acks_late=True` 和 `task_reject_on_worker_lost=True`。Worker 失联后任务可能重新投递。**建议**把重复提交与重复执行分开处理：提交时用请求幂等键定位同一业务请求；执行时用数据库约束、状态转移或原子操作保护副作用。当前代码未实现这些防护，仅有重试和重新投递配置。

## 3. 超时与进度

`POST /tasks` 应尽快返回 `202`，耗时逻辑由 Worker 执行。项目的 SSE 接口每秒读取一次 Redis Result Backend，并向客户端发送状态；它不是 Worker 直接推送。长连接需要考虑代理缓冲、读超时和客户端断线。当前代码有总时长 600 秒限制。

## 4. 持久化和审计

`Job` 保存任务 ID、状态、输入、结果与时间；`JobLog` 保存执行日志。PostgreSQL 提供持久记录，Redis Backend 提供临时进度。当前 `GET /tasks/{task_id}` 显式预加载日志，但 `GET /tasks` 没有预加载 `logs`，序列化列表时可能触发异步关系加载问题。分页参数也需要业务层的边界限制。

## 5. 当前代码的关键边界

- **数据库与 Broker 无法一次提交**：当前先提交 `Job` 再入队，失败时需要补偿或 outbox 方案。
- **取消任务存在竞争**：API 将记录设为 `CANCELLED` 后，Worker 回调仍可能将其改成 `SUCCESS` 或 `FAILED`。
- **抓取 URL 存在 SSRF 风险**：当前用户可提交 URL，Worker 直接调用 `requests.get`；上线前需限制目标。
- **异常处理需区分类型**：当前向量任务中的外部服务错误可能仅写入日志并继续处理，Celery 自动重试也会覆盖较广的异常类型。
- **不要在请求处理函数中等待任务结果**：例如同步调用 Celery 的 `get()`，会使 HTTP 请求重新承担耗时工作。
- **不同工作负载可分队列**：向量任务与抓取任务目前共用默认队列，规模变大后可根据资源需求拆分。
