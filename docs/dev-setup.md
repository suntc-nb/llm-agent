docker run -d \
  --name llm-postgres \
  -e POSTGRES_USER=llm \
  -e POSTGRES_PASSWORD='<local-dev-password>' \
  -e POSTGRES_DB=llm_agent \
  -p 5432:5432 \
  -v llm_pgdata:/var/lib/postgresql/data \
  --restart unless-stopped \
  postgres:16
