# Azure AKS 基础设施资源规划指南

本文给出 Long Running API Demo 部署到 Azure Kubernetes Service（AKS）时的**示例估算**。当前仓库只提供 Docker Compose，没有 Helm Chart、KEDA 或 AKS 部署文件。以下数字是规划假设，必须通过真实压测与成本评估调整。

## 1. 组件概览

- **Web API（FastAPI）**：处理 HTTP 请求、提交任务、查询状态并维持 SSE 连接；数据库和 Redis 等 I/O 也会影响容量。
- **Worker（Celery）**：处理后台任务。向量任务当前主要是模拟等待与外部服务调用，抓取任务涉及网络 I/O；实际资源需求取决于工作负载。
- **Redis**：充当 Celery Broker 与 Result Backend。
- **PostgreSQL**：保存任务与日志。当前 Compose 使用命名卷；云部署应另行规划托管数据库、备份和连接数。

## 2. 容量估算假设

以下只是演示用的负载模型：

- API 峰值请求速率：每秒 100 次（100 RPS）。
- 队列中和正在处理的任务总数：1,000。
- 平均任务时长：30 秒。
- 每个任务暂按 0.5 vCPU、512 MiB 内存估计。

这些数字不能从当前模拟任务直接推导。尤其要区分“积压任务数”“期望并发数”和“期望完成时间”。

## 3. 各组件资源

### 3.1 Web API

示例 Pod 配置：

- Requests：250m CPU、256 MiB 内存。
- Limits：500m CPU、512 MiB 内存。
- HPA 目标 CPU 使用率：70%。
- 最少副本：3；最多副本需结合压测确定。

若假设每个 Pod 能稳定处理 20 RPS，且留 1.5 倍余量，则：

```text
(100 RPS / 20 RPS/Pod) × 1.5 = 7.5 → 约 8 个 Pod
```

SSE 长连接数也应单独纳入连接、内存和代理超时容量评估。

### 3.2 Worker

示例 Pod 配置：

- Requests：500m CPU、512 MiB 内存。
- Limits：1000m CPU、1 GiB 内存。
- 可使用 KEDA 根据 Redis 队列长度扩容；当前项目未提供 KEDA 配置。

若把每个副本的目标待处理队列长度设为 5，直接计算 `1000 / 5 = 200` 只得到一个**粗略上限示意**。实际副本需求还取决于到达速率、任务时长、每个 Worker 的并发设置、节点配额和允许的排队时间；不能把该公式当成容量结论。

### 3.3 Redis 与 PostgreSQL

Redis 可从满足容量、持久化与可用性要求的托管服务规格开始评估。原示例以 Standard C1（约 1 GB）作为起点，并建议在内存、连接数或 CPU 接近限制时升级；具体产品规格和价格以云服务当前文档为准。若需要在 Broker 重启后恢复消息，要单独验证持久化和重投递行为。

PostgreSQL 的存储、连接数、日志增长和备份策略也要纳入预算。当前每个 API/Worker 进程都会创建自己的 SQLAlchemy Engine 和连接池。

## 4. AKS 节点池示例

建议将系统组件与应用工作负载分开规划：

- **系统节点池**：运行 CoreDNS、指标服务、KEDA Operator 和 Ingress。原方案示例为 2～3 个 `Standard_DS2_v2` 节点。
- **应用节点池**：运行 API 和 Worker。原方案示例为 `Standard_D4s_v5`（4 vCPU、16 GB 内存）。

沿用示例中的 **8 个 API Pod**、**200 个 Worker Pod**：

```text
API CPU 请求量：8 × 0.25 = 2 vCPU
Worker CPU 请求量：200 × 0.5 = 100 vCPU
合计：102 vCPU
若每节点可分配 3.8 vCPU：102 / 3.8 ≈ 27 个节点
```

因此原方案给出节点自动扩缩范围 2～30。这只计算 CPU 请求量，还未核算内存、Pod 数上限、可用区、系统预留、实际调度碎片和高峰持续时间。

## 5. 配置摘要

| 组件 | 示例 Requests | 示例 Limits | 扩容指标 |
| :--- | :--- | :--- | :--- |
| Web API | 250m CPU、256 MiB | 500m CPU、512 MiB | CPU 使用率与连接指标 |
| Worker | 500m CPU、512 MiB | 1000m CPU、1 GiB | 队列长度、处理速率与任务时长 |
| Redis | 托管服务规格 | 由服务规格决定 | 内存、连接数与吞吐 |
| AKS 节点 | 节点池配置 | 节点池配置 | Pending Pod 与资源压力 |

## 6. 扩容与可靠性

| 层 | 机制 | 需要检查的事项 |
| :--- | :--- | :--- |
| Ingress | 负载均衡、WAF | SSE 连接超时、代理缓冲、多可用区 |
| API | HPA | 就绪探针、反亲和、Pod 中断预算 |
| Redis | 规格升级、复制 | 持久化、故障切换、连接池 |
| Worker | KEDA | 优雅停止、任务重复执行、重试与死信处理 |
| 节点 | Cluster Autoscaler | 系统节点隔离、预留容量、扩容速度 |

## 7. 成本优化

在可重试、可幂等且允许中断的 Worker 任务上，可以评估 Spot 节点；它不能替代任务恢复机制。非生产环境可在空闲时段停用集群或缩容。最终成本应按真实负载、数据库和 Redis 托管服务费用综合计算。
