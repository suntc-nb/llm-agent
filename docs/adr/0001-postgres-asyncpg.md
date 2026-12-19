# ADR-0001: 使用 PostgreSQL + asyncpg，移除 SQLite

## 状态

Accepted（Phase 1 已落地）

## 背景

当前项目使用 SQLite，适合本地演示，但无法模拟真实生产环境的并发写入、连接池、事务隔离和迁移流程。项目目标是完整走一遍工业生命周期，数据库层需要尽量贴近生产。

## 决策

- 使用 PostgreSQL 16 作为唯一数据库，删除 SQLite 配置。
- 数据访问层使用 SQLAlchemy 2.x async + asyncpg 驱动。
- 数据库变更统一通过 Alembic 管理，不手写建表 SQL。

## 后果

- 本地开发需要启动 PostgreSQL 容器。
- 所有数据库调用改为异步，session 生命周期由 FastAPI 依赖管理。
- 测试需要真实 PostgreSQL 或仓储层 mock，不能再依赖内存 SQLite。
- 迁移脚本成为发布流程的一部分。

## 备选方案

- **继续使用 SQLite**：零部署成本，但并发、类型和迁移行为与生产差距大。
- **同步 SQLAlchemy**：改动小，但无法覆盖异步链路和连接池知识。
