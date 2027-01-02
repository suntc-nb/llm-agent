# 备份与恢复策略

本文档对应 README 路线图中的 Phase 9，适用于单机 Docker Compose 部署（VM 路径示例为 `/opt/llm-agent`）。目标是在没有高可用架构的前提下，保证核心数据可恢复、恢复过程可演练。

## 1. 目标与原则

### RPO 与 RTO

| 指标 | 含义 | 本项目初始目标 |
|---|---|---|
| RPO（Recovery Point Objective） | 最多能接受丢失多长时间的数据 | 24 小时（每日逻辑备份）；每次发布前额外备份 |
| RTO（Recovery Time Objective） | 从故障到恢复服务的时间 | 30~60 分钟（单机手工恢复） |

如果以后需要更小的 RPO，可以引入 PostgreSQL WAL 归档 + 物理基础备份实现按时间点恢复（PITR），复杂度会明显提高；当前学习阶段先用逻辑备份。

### 3-2-1 原则

- **3 份数据**：生产数据 + 本地备份 + 异地备份；
- **2 种介质**：例如 VM 本地磁盘 + 对象存储/NAS；
- **1 份异地**：至少一份不在这台 VM 上，防止 VM 整机损坏或磁盘丢失。

### 其他原则

- 备份文件要**加密**，传输使用 SSH/HTTPS，备份目录权限 `700`，文件权限 `600`；
- 备份完要**校验**（列出归档内容、校验和），不能只看命令退出码；
- 定期做**恢复演练**，未恢复验证过的备份不能算有效备份；
- 备份日志和脚本不得输出密码、Token 等敏感信息；
- 保留期内定期清理旧备份，避免磁盘被备份额度打满。

## 2. 备份对象清单

| 对象 | 是否核心 | 备份方式 | 说明 |
|---|---|---|---|
| PostgreSQL 数据 | **是** | `pg_dump -Fc` 逻辑备份 | 用户、会话、聊天消息都在这里，是最重要的数据 |
| `.env.production` | **是** | 加密后异地保存 | 包含数据库/Redis 密码、JWT 密钥、模型 API Key、Grafana 密码等，不能进 Git |
| Nginx/TLS 证书与私钥 | 否（可再生成） | 可选加密备份 | 自签证书丢失后可用脚本重新生成，但会导致客户端重新信任；生产证书应纳入密钥管理 |
| Redis 数据 | 否 | AOF 保留或定期 `BGSAVE` 快照 | 会话记忆是可重建缓存，PostgreSQL 是事实来源；Redis 挂了会从 DB 重建 |
| Prometheus / Loki / Tempo 数据 | 否 | 不备份 | 监控指标、日志、trace 属于可观测性数据，按保留策略滚动过期；不参与业务恢复 |
| Grafana 数据 | 否 | 不备份 | 数据源与仪表盘通过 provisioning 管理，真实来源在 Git 仓库；`allowUiUpdates: false` |
| Alertmanager 静默记录 | 否 | 可选 | 静默记录丢失后手工重建即可 |
| Docker 镜像 | 否 | 不备份 | 镜像在 GHCR，按 commit SHA tag 可以重新拉取 |
| 代码与配置 | 否 | Git 仓库 | `compose.yaml`、`nginx/conf.d`、`observability/` 配置都在仓库中 |

## 3. PostgreSQL 备份

### 3.1 单次备份命令

在 VM 上执行（使用生产 Compose 文件）：

```bash
BACKUP_DIR=/opt/llm-agent/backups
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

TS=$(date -u +%Y%m%dT%H%M%SZ)
docker compose -f /opt/llm-agent/compose.yaml -f /opt/llm-agent/compose.prod.yaml \
  exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner' \
  > "$BACKUP_DIR/postgres_${TS}.dump"

sha256sum "$BACKUP_DIR/postgres_${TS}.dump" > "$BACKUP_DIR/postgres_${TS}.dump.sha256"
```

说明：

- `-Fc` 使用 PostgreSQL 自定义归档格式，支持 `pg_restore` 选择性恢复；
- `--no-owner` 避免恢复时因为角色差异报 owner 错误；
- 输出重定向写在 VM 宿主机，不占容器磁盘；
- 立即生成 `sha256sum` 并在恢复前校验。

### 3.2 校验备份

```bash
pg_restore --list /opt/llm-agent/backups/postgres_<TS>.dump | head -20
sha256sum -c /opt/llm-agent/backups/postgres_<TS>.dump.sha256
```

如果 `pg_restore` 不在宿主机，可以用容器里的版本：

```bash
docker compose -f /opt/llm-agent/compose.yaml -f /opt/llm-agent/compose.prod.yaml \
  exec -T postgres pg_restore --list < /opt/llm-agent/backups/postgres_<TS>.dump | head -20
```

### 3.3 备份频率与保留

建议初始策略：

- **每日一次**全量逻辑备份（低峰期，例如 UTC 02:00）；
- **每次发布或数据库迁移前**额外备份一次；
- 本地保留：最近 7 天日备份 + 4 份周备份 + 12 份月备份（按磁盘空间调整）；
- 至少一份复制到异地存储（对象存储/NAS），并加密。

清理示例（先确认保留策略再执行）：

```bash
find /opt/llm-agent/backups -name 'postgres_*.dump' -mtime +30 -print
# 确认列表无误后再加 -delete
```

### 3.4 定时执行

VM 就绪后可以用 cron 或 systemd timer 每日执行备份脚本，并把成功/失败写入日志；失败时通过现有告警渠道通知。阶段实施时再补 `scripts/backup_postgres.sh`，此处只约定策略。

如需更严格的 RPO，可考虑：

- 开启 PostgreSQL WAL 归档到对象存储；
- 定期（如每周）做物理基础备份 + WAL 回放，实现任意时间点恢复；
- 成本是需要额外的存储、恢复流程和演练。

## 4. PostgreSQL 恢复

恢复前先确认：

1. 已选择正确的备份文件并校验 checksum；
2. 尽量停止写入（停止 `app` 和 `nginx` 或进入维护窗口）；
3. 先保留当前数据的一份“恢复前备份”，避免误操作；
4. 明确备份之后产生的数据会丢失，是否需要通知相关方。

### 4.1 原地恢复

```bash
docker compose -f /opt/llm-agent/compose.yaml -f /opt/llm-agent/compose.prod.yaml \
  stop app nginx

docker compose -f /opt/llm-agent/compose.yaml -f /opt/llm-agent/compose.prod.yaml \
  exec -T postgres sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' \
  < /opt/llm-agent/backups/postgres_<TS>.dump

docker compose -f /opt/llm-agent/compose.yaml -f /opt/llm-agent/compose.prod.yaml \
  up -d app nginx
```

如果备份文件来自更旧的 schema，需要再执行一次迁移（Compose 中的 `migrate` 服务会做）：

```bash
docker compose -f /opt/llm-agent/compose.yaml -f /opt/llm-agent/compose.prod.yaml \
  up -d migrate
```

也可以先把备份恢复到临时数据库做验证，再切换到生产库，风险更低；学习环境先掌握原地恢复流程。

### 4.2 清理并验证

恢复后 Redis 中可能还残留与数据库不一致的旧会话缓存，需要清理（会话记忆会从 PostgreSQL 重建）：

```bash
docker compose -f /opt/llm-agent/compose.yaml -f /opt/llm-agent/compose.prod.yaml \
  exec -T redis sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli FLUSHDB'
```

验证步骤：

```bash
curl -k https://localhost/api/health/ready   # 期望 200，database/redis 均为 ok
docker compose -f /opt/llm-agent/compose.yaml -f /opt/llm-agent/compose.prod.yaml \
  exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT count(*) FROM users;"'
```

然后做一次登录、会话列表、消息列表的简单验证，并检查 Grafana/Loki/Tempo 是否有新的异常日志。

## 5. Redis 备份与恢复

Redis 在本项目中存储的是会话热缓存，数据可以从 PostgreSQL 重建，因此：

- Redis 不是备份的最高优先级；
- 当前 Compose 已开启 AOF（`--appendonly yes`），容器重启后可以从 AOF 恢复最近数据；
- 即使丢失 Redis 数据，用户重新发起聊天时 `_load_memory` 会从 PostgreSQL 加载历史消息并写回 Redis；
- 如果误删 Redis 数据，优先考虑直接清理缓存让应用重建，而不是花时间恢复 AOF。

仅在需要排查或保留现场时备份 Redis 数据卷/AOF 文件，恢复时注意与 PostgreSQL 数据的时间一致性；恢复 DB 后建议按 4.2 清空 Redis。

## 6. `.env.production` 与证书备份

- `.env.production` 是恢复生产所必需的，但包含所有密钥，**不要和数据库备份放在同一个未加密目录，更不能进入 Git**；
- 推荐：使用 `age`/GPG 加密后，保存在密码管理器或独立的加密存储中；
- 如果 `.env.production` 丢失，需要重新生成数据库/Redis/Grafana 密码、JWT 密钥、模型 API Key 等，并同步修改相关服务，恢复成本很高；
- 自签证书 `nginx/certs/server.crt/server.key` 丢失可以重新生成，客户端重新信任即可；如果未来有正式证书，应纳入证书生命周期管理；
- 备份文件传输到异地存储时使用加密通道，备份存储账号使用最小权限，最好开启版本控制/防删除保护。

## 7. 恢复演练

建议每次重要变更后或每季度做一次恢复演练，记录：

| 项目 | 记录内容 |
|---|---|
| 演练时间 | UTC 时间 |
| 备份文件 | 文件名、大小、sha256 |
| 演练环境 | 独立测试目录或临时数据库，避免覆盖生产 |
| 操作步骤 | 恢复命令、遇到的问题 |
| 实际 RTO | 从开始恢复到服务验证通过的时间 |
| 数据校验 | 表数量、关键表行数、登录/会话验证结果 |
| 结论与改进 | 失败原因、脚本/流程改进项 |

演练完成后把结果附在本文档或团队记录中；没有经过恢复演练的备份不能默认可靠。

## 8. 常见误区

- 只执行 `pg_dump` 不看校验和、不做恢复测试；
- 把备份和数据库放在同一块磁盘，VM 磁盘损坏时一起丢；
- 备份文件权限过宽，任何本机用户都能读取；
- 把 `.env.production` 提交进 Git 或放进公开镜像；
- 恢复数据库后忘记清理 Redis，导致读到旧会话缓存；
- 误以为应用回滚和数据库回滚是同一件事（数据库回滚会丢失回滚点之后的新数据）。
