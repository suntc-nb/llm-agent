# 运行手册（发布、回滚与故障处理）

本文档对应 README 路线图中的 Phase 9，适用于单机 VM + Docker Compose 部署。默认工作目录为 VM 上的 `/opt/llm-agent`，生产环境使用 `.env.production`。

> 说明：Phase 8 的 VM 部署尚未实际执行，本文档先固化流程、命令和判断标准；VM 就绪后按此执行并回填实际路径与演练记录。

## 1. 约定与入口

- Compose 命令统一带生产文件（文件就绪后）：
  ```bash
  docker compose -f compose.yaml -f compose.prod.yaml --env-file .env.production <command>
  ```
- 健康检查：
  - `GET /api/health`：liveness，只表示进程存活，不检查依赖；
  - `GET /api/health/ready`：readiness，检查 PostgreSQL 与 Redis，任一不可用返回 503；Compose 的 `app` healthcheck 使用它；
- 对外入口：`https://<VM_IP>/`（自签证书需要 `-k` 或手动信任）；
- 可观测性入口都只绑定 VM 本机回环地址，通过 SSH 隧道访问：
  ```bash
  ssh -L 3000:127.0.0.1:3000 \
      -L 9090:127.0.0.1:9090 \
      -L 9093:127.0.0.1:9093 \
      -L 8025:127.0.0.1:8025 \
      -L 12345:127.0.0.1:12345 deploy@<VM_IP>
  ```
- Grafana：`http://127.0.0.1:3000`；Prometheus：`http://127.0.0.1:9090`；Alertmanager：`http://127.0.0.1:9093`；Mailpit（仅本地演练）：`http://127.0.0.1:8025`。

## 2. 日常巡检

### 每日

```bash
docker compose ps
docker compose ps -a
curl -k https://localhost/api/health
curl -k https://localhost/api/health/ready
df -h
free -h
```

确认：
- 所有业务与可观测性容器状态正常、无频繁重启；
- liveness/readiness 均为 200；
- 磁盘剩余空间充足（至少留出 20% 余量）；
- 最近一次数据库备份存在且校验通过；
- Grafana 无持续 firing 的业务告警。

### 每周

- 查看 `docker system df`，清理无用镜像和构建缓存（不要删除正在使用的数据卷）；
- 检查 Prometheus targets 是否全部 UP；
- 抽查 Loki 错误日志和 Tempo 慢 trace；
- 检查证书有效期（自签证书到期前重新生成）：
  ```bash
  openssl x509 -in nginx/certs/server.crt -noout -enddate
  ```
- 检查备份是否已复制到异地存储。

### 每月

- 执行一次恢复演练（见 [备份与恢复策略](backup-and-restore.md)）；
- 检查依赖与镜像是否有安全更新，评估升级计划；
- 复核告警阈值、静默规则和通知渠道是否仍有效。

## 3. 发布流程

### 3.1 发布前

1. 确认 `main` 分支 CI 全部通过；
2. 查看本次变更是否包含数据库迁移（`alembic/versions/`）；
3. 备份数据库并校验备份文件；
4. 记录当前运行镜像的 commit SHA/tag，作为回滚目标；
5. 确认磁盘空间、内存和告警状态正常；
6. 计划维护窗口，必要时在 Alertmanager 创建带过期时间的静默。

### 3.2 发布步骤（设计目标）

```text
push/merge main → CI 通过 → 构建并推送 GHCR 镜像（tag=commit SHA）
→ SSH 到 VM → 拉取镜像 → 执行 migrate → 重建 app/nginx
→ 等待 healthcheck → 验证 readiness 与关键接口
```

在 VM 上手工等价流程（具体文件在 Phase 8A–8C 落地后确定）：

```bash
IMAGE_TAG=<新 commit SHA> docker compose ... pull
docker compose ... up -d migrate
docker compose ... up -d --wait
curl -k https://localhost/api/health
curl -k https://localhost/api/health/ready
```

### 3.3 发布后验证

- `docker compose ps` 全部健康；
- liveness 与 readiness 返回 200；
- 登录 → 创建会话 → 查看消息 → 删除会话的冒烟流程正常；
- Grafana 仪表盘中 5xx、延迟、SSE 错误率没有异常上升；
- 观察 10~15 分钟日志和告警，无新异常后再结束发布窗口。

## 4. 回滚流程

### 4.1 应用回滚（优先）

如果发布后出现业务异常且判断与新版本代码有关：

1. 找到上一个正常的镜像 tag（通常记录在发布记录或 `current/previous` 版本文件中）；
2. 指定旧 tag 启动：
   ```bash
   IMAGE_TAG=<上一个 commit SHA> docker compose ... up -d --wait
   ```
3. 重新验证 readiness 和关键接口；
4. 若数据库迁移是向后兼容的（expand-contract），旧代码可以正常使用新 schema；
5. 记录事故并排查原因，不要在故障现场直接改生产代码。

### 4.2 数据库回滚的边界

数据库回滚与应用回滚不同：

- 回滚 schema 通常意味着**丢失回滚点之后写入的数据**，必须评估影响并告知使用者；
- 破坏性迁移（删列、改类型、删表）上线前必须有备份和回滚方案；
- 推荐采用 expand-contract：先加新字段并双写/兼容，再逐步迁移数据，最后才删除旧字段；
- 如果必须恢复数据库，按 [备份与恢复策略](backup-and-restore.md) 执行，并记得清空 Redis 会话缓存。

### 4.3 回滚后

- 确认告警恢复、日志无持续错误；
- 保留故障期间的日志、trace 和指标截图或查询条件；
- 写事故记录（见第 7 节），明确后续修复任务。

## 5. 故障处理

通用排查顺序：**确认现象 → 判断影响范围 → 查看最近变更 → 三信号定位（指标/日志/trace）→ 先止血（重启/回滚/限流）→ 根因分析**。

### 5.1 应用返回 5xx 或 readiness 失败

1. 查看容器状态与健康检查输出：
   ```bash
   docker compose ps
   curl -k https://localhost/api/health
   curl -k https://localhost/api/health/ready
   ```
2. 根据 readiness 的 `checks` 判断是 `database` 还是 `redis` 不可用；
3. 查看最近日志（优先按 `error_code` 搜索）：
   ```bash
   docker compose logs --tail 100 app
   ```
4. 在 Grafana/Loki 查看错误日志，点击 `trace_id` 跳转 Tempo 查看失败 span；
5. 回想最近是否发布、迁移或配置变更；若与新版本相关，按第 4 节回滚；
6. 如果依赖组件恢复后应用仍异常，再考虑 `docker compose restart app`。

### 5.2 PostgreSQL 不可用

```bash
docker compose ps postgres
docker compose logs --tail 100 postgres
docker compose exec postgres sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

常见原因：
- 磁盘写满：先清理无用文件，确保数据库目录有空间，再重启容器；
- 容器被停止或被 OOM kill：检查 `docker inspect` 的退出码和宿主机 `dmesg`/内存；
- 数据损坏或误删：停止写入，按备份恢复流程处理。

现象：应用的 liveness 仍返回 200，readiness 返回 503 且 `database=unavailable`；依赖 Redis 的接口可能同时受影响。恢复后确认 readiness 回到 200。

### 5.3 Redis 不可用

```bash
docker compose ps redis
docker compose logs --tail 100 redis
docker compose exec redis sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli ping'
```

- Redis 是会话缓存，重启后数据可通过 PostgreSQL 重建；
- 当前应用启动时会 `ping` Redis，运行期间 Redis 故障会导致依赖会话记忆的请求失败（尚未做运行时降级）；
- 恢复后确认 readiness 为 200，必要时重新触发一次聊天让缓存重建。

### 5.4 LLM 上游失败或超时

1. 查看仪表盘 `SSE 对话结果`、`LLM 流式耗时 p95`、`首 token 延迟 p95`；
2. Loki 搜索 `LLM_STREAM_FAILED`，确认 `upstream_status` / `upstream_body` 摘要；
3. Tempo 打开对应 trace，查看 httpx 调用上游的 span 耗时和状态；
4. 检查模型服务地址、API Key 配额与上游状态公告；
5. 上游恢复后验证一次流式对话；必要时通知用户重试，当前无自动降级模型。

### 5.5 Nginx 502 / 504 或 HTTPS 异常

```bash
docker compose ps nginx app
docker compose logs --tail 100 nginx
docker compose exec nginx nginx -t
openssl x509 -in nginx/certs/server.crt -noout -enddate
```

- 502 通常是 `app` 不健康、未启动或端口不可达：先看 app 的 readiness 和日志；
- 504 检查上游超时、SSE 长连接是否触发 `proxy_read_timeout`；
- TLS 警告/过期检查证书有效期，重新生成自签证书并 `docker compose restart nginx`；
- Nginx 配置变更后用 `nginx -t` 验证，再 reload 或重启。

### 5.6 磁盘写满

```bash
df -h
docker system df
du -sh /var/lib/docker/volumes/* 2>/dev/null | sort -h
```

处理顺序：
1. 清理悬空镜像、停止的容器、无用构建缓存：`docker image prune`、`docker builder prune`（先确认不影响回滚所需镜像）；
2. 检查 Prometheus/Loki/Tempo 数据量和保留策略是否生效；
3. 检查 Docker json-file 日志是否已按 `max-size`/`max-file` 轮转；
4. 确认备份目录没有无限增长，把旧备份转移到异地后清理；
5. 不要直接 `rm -rf` 数据卷目录；必须删除前先备份。

### 5.7 VM 重启后服务未恢复

```bash
systemctl status docker
docker compose ps -a
docker compose up -d --wait
```

所有服务配置了 `restart: unless-stopped`，正常情况下 Docker 启动后会自动拉起；如果某些服务未启动，检查是否被手动 `stop` 过、磁盘满或镜像缺失，再按服务日志处理。

### 5.8 告警过多或误报

- 打开 Alertmanager UI 查看当前告警和分组；
- 对计划维护创建带过期时间的 silence，不要长期静默全部告警；
- 检查 Prometheus 规则阈值是否需要调整（结合真实流量基线）；
- 确认 Mailpit 只是本地演练渠道；生产需配置真实邮箱/Webhook 并验证送达。

### 5.9 密钥泄露或安全事件

1. 立即轮换涉及的密钥：`SECRET_KEY`（旧 JWT 会失效）、`POSTGRES_PASSWORD`、`REDIS_PASSWORD`、`GRAFANA_ADMIN_PASSWORD`、`BIGMODEL_API_KEY`、GHCR token；
2. 同步更新 VM 的 `.env.production`（权限 600）并重启受影响服务；
3. 检查登录日志、Nginx 访问日志、Grafana 审计日志和 Git 历史，确认泄露范围；
4. 撤销旧凭证和 SSH key，必要时重建实例；
5. 记录事件和处理过程。

## 6. 常用命令速查

```bash
# 服务状态
docker compose ps -a

# 查看日志
docker compose logs --tail 100 app
docker compose logs -f nginx

# 重启单个服务
docker compose restart app

# 重建并等待健康检查
docker compose up -d --wait app nginx

# 配置校验
docker compose config -q
docker compose exec nginx nginx -t

# 数据库
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\dt"'

# Redis
docker compose exec -T redis sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli ping'

# 告警与可观测性（本地端口）
curl -s http://127.0.0.1:9090/api/v1/rules
curl -s http://127.0.0.1:9093/api/v2/alerts
curl -s http://127.0.0.1:3200/ready
curl -s http://127.0.0.1:3100/ready
```

## 7. 事故记录模板

```markdown
# 事故记录 YYYY-MM-DD 简短标题

- 级别：P1 / P2 / P3
- 影响范围：用户功能、持续时间
- 发现方式：告警 / 人工巡检 / 用户反馈
- 时间线（UTC）：
  - HH:MM 事件开始
  - HH:MM 发现
  - HH:MM 止血措施
  - HH:MM 服务恢复
- 根因：
- 处理过程：
- 关联证据：trace_id、日志查询、Grafana 面板链接/查询语句
- 后续行动（负责人、截止时间）：
```
