#!/usr/bin/env bash
set -euo pipefail

export REDIS_PASSWORD="${REDIS_PASSWORD:-redis_dev_pwd}"

docker rm -f llm-redis 2>/dev/null || true

docker run -d \
  --name llm-redis \
  --restart unless-stopped \
  -p 127.0.0.1:6379:6379 \
  -e REDIS_PASSWORD \
  -v llm_redisdata:/data \
  --memory 512m \
  --cpus 1 \
  --health-cmd 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli ping | grep -q PONG' \
  --health-interval 10s \
  --health-timeout 3s \
  --health-retries 5 \
  --health-start-period 10s \
  redis:7.4-alpine \
  redis-server \
    --requirepass "$REDIS_PASSWORD" \
    --appendonly yes \
    --appendfsync everysec \
    --maxmemory 384mb \
    --maxmemory-policy volatile-lru \
    --save ""
