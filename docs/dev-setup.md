# 本地开发环境

## 前置要求

- Python 3.11 + uv
- Docker Desktop 已启动

## 方式一：Docker Compose（推荐）

```bash
cp .env.example .env
# 至少填写 POSTGRES_PASSWORD、REDIS_PASSWORD、SECRET_KEY、BIGMODEL_*

docker compose up -d --build
docker compose ps -a

## 方式二:本地进程调试
- 需要占用宿主机的 5432/6379，不能与方式一的 Compose 栈同时运行。

### 启动 PostgreSQL
docker run -d \
  --name llm-postgres \
  -e POSTGRES_USER=llm \
  -e POSTGRES_PASSWORD='<local-dev-password>' \
  -e POSTGRES_DB=llm_agent \
  -p 5432:5432 \
  -v llm_pgdata:/var/lib/postgresql/data \
  --restart unless-stopped \
  postgres:16

### 启动Redis
bash scripts/start-redis.sh

### 初始化并启动uvricorn
cp .env.example .env
# DATABASE_URL=postgresql+asyncpg://llm:<local-dev-password>@localhost:5432/llm_agent
# REDIS_URL=redis://:<redis-password>@localhost:6379/0
# 填写 SECRET_KEY、BIGMODEL_*

uv sync
uv run alembic upgrade head
uv run uvicorn llm_app.server.app:app --reload
