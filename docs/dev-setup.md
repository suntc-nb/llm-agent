# 本地开发环境

## 前置要求

- Python 3.11 + uv
- Docker Desktop 已启动

## 启动 PostgreSQL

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
