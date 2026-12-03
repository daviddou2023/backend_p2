# 项目文档

本目录介绍 Long Running API Demo 的架构、任务状态、SSE、部署和运维取舍。说明以当前代码和 `docker-compose.yml` 为准；架构评审文档保留其历史时间背景。

## 阅读顺序

1. [系统架构](architecture.md)：请求如何经过 FastAPI、PostgreSQL、Redis 和 Celery Worker。
2. [SSE 进度流](streaming_guide.md)：后端怎样读取 Celery 状态并向浏览器推送。
3. [最佳实践与常见问题](best_practices.md)：当前实现的限制与改进方向。
4. [安全指南](security_guidelines.md)：认证、外部 URL 抓取、凭据和网络风险。
5. [Windows 本地环境](windows_setup.md)：Docker 与本地运行方式。
6. [AKS 资源规划](aks_sizing_guide.md)：示例容量估算，需以压测结果校准。
7. [后续工作](future_work.md)：尚未实现的能力。

[首次架构评审](architecture_review.md)和[第二次架构评审](architecture_review_v2.md)反映当时的实现，不能作为当前状态清单。[长任务架构文章译文](articles/architectural_considerations_long_running.md)讨论通用设计原则，也不代表项目已实现所有建议。
