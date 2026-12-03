# Windows 11 本地环境搭建指南

在 Windows 上运行 Celery、Redis 等分布式系统组件需要特别配置，因为这些工具主要面向 Linux 环境。

## 方案一：Docker Desktop（推荐）

在 Windows 11 上，可以使用 **Docker Desktop + WSL 2 后端**进行开发。这样能够运行 Linux 容器，使本地环境更接近生产环境。

1. **安装 Docker Desktop**：从 [docker.com](https://www.docker.com/products/docker-desktop/) 下载。
2. **启用 WSL 2**：安装过程中，Docker Desktop 会提示启用 WSL 2。
3. **运行项目**：
   ```powershell
   docker compose up --build
   ```
   此命令会构建并启动 Compose 中定义的服务；当前镜像的 Python 版本问题见下文。

---

## 方案二：直接在 Windows 上运行（不使用 Docker）

如果无法使用 Docker，需要采取一些兼容措施。

### 1. 在 Windows 上运行 Redis

Redis 官方不直接支持 Windows。

- **方案 A（WSL）**：在 WSL 的 Ubuntu 终端中安装 Redis：`sudo apt-get install redis-server`。
- **方案 B（Memurai）**：使用与 Redis 兼容的 Windows 缓存服务 [Memurai](https://www.memurai.com/)。

### 2. 在 Windows 上运行 Celery

Celery 默认的执行池（`prefork`）不支持直接在 Windows 上运行，可能出现与 `spawn` 有关的错误，或导致 Worker 卡住。

**解决方法**：使用 `solo` 或 `threads` 执行池启动 Worker。

#### 手动启动步骤

1. **启动 Redis**：通过 WSL 或 Memurai，在端口 `6379` 上运行。
2. **安装依赖**：
   ```powershell
   pip install -r requirements.txt
   ```
3. **启动 FastAPI**（终端 1）：
   ```powershell
   uvicorn app.main:app --reload
   ```
4. **启动 Celery Worker**（终端 2）：
   > [!IMPORTANT]
   > 注意 `--pool=solo` 参数；在 Windows 上直接运行时需要指定兼容的执行池。

   ```powershell
   celery -A app.core.celery_app.celery_app worker --loglevel=info --pool=solo
   ```

当前 `Dockerfile` 使用 Python 3.9，但模型代码使用了 `StrEnum`、`datetime.UTC` 等较新接口。直接构建或按上述步骤本地运行前，需要选用兼容的 Python 版本；本文只说明启动方式，不能保证现有镜像可直接运行。
