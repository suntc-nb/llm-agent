# 本地开发环境

## 前置要求

- Python 3.11 + uv
- Docker Desktop 已启动

## 方式一：Docker Compose（推荐）

```bash
cp .env.example .env
# 至少填写 POSTGRES_PASSWORD、REDIS_PASSWORD、SECRET_KEY、BIGMODEL_*、GRAFANA_ADMIN_PASSWORD

# 生成本地自签证书（nginx/certs 已加入 .gitignore）
bash scripts/gen_self_signed_cert.sh

docker compose up -d --build
docker compose ps -a
```

服务说明：

- `postgres`：PostgreSQL 16，仅绑定 `127.0.0.1:5432`
- `redis`：Redis 7，仅绑定 `127.0.0.1:6379`
- `migrate`：一次性执行 `alembic upgrade head` 后退出
- `app`：FastAPI，只在 Compose 网络内暴露 8000
- `nginx`：监听 80/443，80 跳转 HTTPS，代理到 `app:8000`，SSE 路径关闭缓冲
- `prometheus`：指标抓取与存储，`http://127.0.0.1:9090`
- `tempo`：trace 存储与查询，`http://127.0.0.1:3200`
- `loki`：日志存储与查询，`http://127.0.0.1:3100`
- `grafana`：统一可视化，`http://127.0.0.1:3000`（账号来自 `.env`）
- `node-exporter` / `cadvisor`：只在内网暴露指标，不映射宿主机端口
- `alloy`：接收 OTLP、采集容器日志，调试 UI `http://127.0.0.1:12345`
- `alertmanager`：告警去重、分组与路由，`http://127.0.0.1:9093`
- `mailpit`：本地邮件测试收件箱，`http://127.0.0.1:8025`（SMTP 1025 仅内网）

访问 `https://localhost/static/index.html`。自签证书需要手动信任，或在浏览器中选择继续访问。命令行测试需要加 `-k`：

```bash
curl -k https://localhost/api/health
```

常用命令：

```bash
docker compose logs -f app
docker compose logs nginx
docker compose logs migrate
docker compose restart app
docker compose down          # 停止，保留数据卷
docker compose down -v       # 停止并清空数据（谨慎）
```

> Compose 栈占用 `80/443/5432/6379/3000/3100/3200/9090/9093/8025/12345`，不能与方式二同时运行。

## 方式二：本地进程调试

### 启动 PostgreSQL

```bash
docker run -d \
  --name llm-postgres \
  -e POSTGRES_USER=llm \
  -e POSTGRES_PASSWORD='<local-dev-password>' \
  -e POSTGRES_DB=llm_agent \
  -p 5432:5432 \
  -v llm_pgdata:/var/lib/postgresql/data \
  --restart unless-stopped \
  postgres:16
```

### 启动 Redis

```bash
bash scripts/start-redis.sh
```

脚本默认本地口令为 `redis_dev_pwd`，可通过环境变量 `REDIS_PASSWORD` 覆盖。

### 初始化并启动

```bash
cp .env.example .env
# DATABASE_URL=postgresql+asyncpg://llm:<local-dev-password>@localhost:5432/llm_agent
# REDIS_URL=redis://:<redis-password>@localhost:6379/0
# 填写 SECRET_KEY、BIGMODEL_*

uv sync
uv run alembic upgrade head
uv run uvicorn llm_app.server.app:app --reload
```

本地进程模式直接访问 `http://127.0.0.1:8000`。
