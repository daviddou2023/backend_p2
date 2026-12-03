# 使用 SSE 查看任务进度

本项目用 **Server-Sent Events（SSE）**把任务进度从 API 发往浏览器。Worker 先将临时状态写入 Redis 中的 Celery Result Backend；API 每秒读取一次，再将结果封装为 SSE。**Worker 到 API 之间是轮询，API 到浏览器之间才是 SSE。**

## SSE 基础

SSE 使用一条持续打开的 HTTP 连接，由服务器单向发送文本事件。适合任务进度、通知与日志。浏览器可以使用 `EventSource` 订阅；WebSocket 则支持双向通信。

| 方式 | 数据方向 | 连接方式 | 本项目的用途 |
| :--- | :--- | :--- | :--- |
| 短轮询 | 客户端反复请求 | 每次新建请求 | 可通过 `GET /tasks/{task_id}` 查询数据库状态 |
| SSE | 服务器向客户端发送 | 一条持续的 HTTP 连接 | `GET /tasks/{task_id}/stream` 推送 Celery 状态 |
| WebSocket | 双向 | 长连接 | 当前未实现 |

## 当前代码的执行链

1. `app/static/index.html` 使用 `new EventSource(...)` 请求 `/tasks/{task_id}/stream`。
2. `app/api/endpoints/tasks.py` 创建 `StreamingResponse`，响应类型为 `text/event-stream`。
3. 生成器每秒调用 `celery_app.AsyncResult(task_id)`，读取 Redis Result Backend 中的状态和进度。
4. 每次输出 `data: <JSON>\n\n`。浏览器在 `onmessage` 中解析 `event.data`，更新状态与进度条。
5. Celery 结果进入就绪状态后，服务端结束流；前端在 `SUCCESS` 或 `FAILURE` 时主动调用 `close()`。

```javascript
function streamStatus(taskId) {
    const eventSource = new EventSource(`/tasks/${taskId}/stream`);

    eventSource.onmessage = (event) => {
        const data = JSON.parse(event.data);
        updateProgressBar(data);

        if (data.status === "SUCCESS" || data.status === "FAILURE") {
            eventSource.close();
        }
    };

    eventSource.onerror = (error) => {
        console.error("Stream failed:", error);
        eventSource.close();
    };
}
```

`updateProgressBar` 在上例中仅表示页面更新逻辑；实际界面代码见 `app/static/index.html`。

**状态来源要区分**：`GET /tasks/{task_id}` 读取 PostgreSQL 中的 `PENDING/RUNNING/SUCCESS/FAILED/CANCELLED`；SSE 读取 Celery Backend，可能出现 `PENDING/STARTED/PROGRESS/SUCCESS/FAILURE`。两处状态名称与更新时间不完全一致。

**当前限制**：SSE 接口没有先查数据库验证任务 ID。对不存在的 ID，Celery 通常仍返回 `PENDING`，连接可能持续到 600 秒超时；当前每次轮询都会发送事件，因此代码中的 15 秒空闲心跳分支通常不会触发。代理层如启用缓冲，还需要另行配置。

## 参考资料

- [MDN：Server-sent events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events)
- [FastAPI：StreamingResponse](https://fastapi.tiangolo.com/advanced/custom-response/#streamingresponse)
- [Celery：任务状态](https://docs.celeryq.dev/en/stable/userguide/tasks.html#states)
