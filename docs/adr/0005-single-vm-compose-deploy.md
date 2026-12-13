# ADR-0005: 单机 VM + Docker Compose 部署

## 状态

Accepted（Phase 8 落地）

## 背景

项目用于学习完整工业流程，不需要商用级别的高可用。Kubernetes 会引入大量与业务无关的运维复杂度，PaaS 又会隐藏部署细节。

## 决策

- 使用一台 Linux VM 承载全部服务，通过 Docker Compose 编排。
- Nginx 作为唯一入口，负责 TLS 终止和反向代理。
- 无域名，使用自签证书；客户端需手动信任。
- 应用镜像推送到 GitHub Container Registry，GitHub Actions 通过 SSH 在 VM 上执行 `docker compose pull && docker compose up -d`。
- 敏感配置通过 VM 上的 `.env.production` 注入，不进入镜像和仓库。

## 后果

- 存在单点故障，VM 宕机即全部不可用。
- 发布过程可能有短暂停机，需要记录回滚步骤。
- 自签证书会触发浏览器警告，仅适合学习环境。
- 备份、日志轮转、磁盘监控需要单独设计。

## 备选方案

- **Kubernetes**：高可用和弹性好，但对单机学习项目过重。
- **PaaS 直接部署**：操作简单，但隐藏了镜像、网络和反向代理细节。
- **物理机直接运行进程**：少一层容器，但环境一致性和回滚更麻烦。
