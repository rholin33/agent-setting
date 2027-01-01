# Deploy 角色 Docker 发布与容器/镜像治理规范

本文档定义 Orca `deploy` 席位执行 Docker 容器与镜像发布时的统一工程规范，用于解决多次发布后容器与镜像持续堆积、容器命名冗长不统一、回滚基线不清晰等问题。

适用范围：所有经明确授权由 `deploy` 席位执行的 Docker / Docker Compose 发布、升级与回滚任务。

---

## 1. 命名规范（简短、固定、跨发布不变）

### 1.1 容器命名（`container_name`）

统一使用 **`<project>-<component>`** 格式：

- 仅使用**全小写英文字母、数字与连字符 `-`**，语义清晰、长度精简。
- **跨发布保持完全一致**：禁止在容器名中拼接时间戳、日期、版本号、Git SHA、随机后缀、主机目录全路径或多余修饰词（如 `-prod-server-container-v2-20261225`）。

| 组件角色 | 标准容器名格式 | 示例（以项目 `foo` 为例） |
| --- | --- | --- |
| 前端 | `<project>-frontend` | `foo-frontend` |
| 后端 | `<project>-backend` | `foo-backend` |
| 单体合并应用 | `<project>-app` | `foo-app` |
| 异步任务/Worker | `<project>-worker` | `foo-worker` |
| 反向代理/网关 | `<project>-nginx` / `<project>-gateway` | `foo-nginx` |
| 数据库/缓存 | `<project>-postgres` / `<project>-redis` | `foo-postgres`、`foo-redis` |

**特殊场景约束**：
- **多环境同机部署**：仅当同一宿主机同时承载多套环境时，才允许在组件前加入最小环境标识，格式为 `<project>-<env>-<component>`（如 `foo-staging-backend`）；生产环境默认省略环境词，直接用 `<project>-<component>`。
- **Docker Compose 项目**：在 Compose 文件中显式声明短项目名（`name: <project>` 或 `-p <project>`）及每个服务的 `container_name: <project>-<component>`，避免 Compose 自动生成冗长的 `<dir>_<service>_1` 或带长前缀哈希的名称。
- **存量旧命名迁移**：若目标主机已有运行中的旧命名容器，**严禁**跳过旧容器直接以新名称并行再起一套（导致双实例或端口/数据冲突）。应先核查反代配置、脚本、卷与网络引用，在确认无破坏性依赖并获得授权后，按“停旧删旧 → 标准名重建”统一收敛。

### 1.2 镜像命名与版本标签

- **镜像名称**：保持与容器一致的短命名，格式为 `<registry>/<project>-<component>`（无远端仓库的本机/内网构建使用 `<project>-<component>`）。
- **版本标签（Tag）**：每次发布必须使用**固定、不可变的版本标签或 Digest**（如 `v1.2.3` 或 `20261225-a1b2c3d`），禁止盲目依赖漂移的 `latest` 作为唯一发布依据；最终汇报必须写明完整 `image:tag` 与 `digest`。

---

## 2. 单实例原地替换（禁止容器堆积）

Docker 容器在更换镜像时必然会生成新的 Container ID，但**同一项目、同一组件在同一宿主机上，同一时刻只允许存在 1 个目标容器**。严禁通过改名并存或遗留历史 `Exited` 容器的方式完成发布。

### 2.1 Docker Compose 发布（首选）

1. 使用同一项目身份（固定 `-p <project>` 与 Compose 文件路径），保持原有持久化卷（volumes）、网络（networks）及受保护的环境变量文件不变。
2. 先拉取或构建目标版本镜像，**在新镜像未就绪前不得停止当前在线容器**。
3. 仅针对本次发生变更的服务执行原地重建，例如：
   ```sh
   docker compose -p <project> -f <compose-file> up -d --no-deps <service>
   ```
   确保 Compose 自动停止并移除该服务的旧容器，并用相同的 `<project>-<component>` 容器名拉起新容器。
4. 若更换的是后端容器且前端/网关存在上游 DNS/IP 缓存，发布后须核验反代连通性，必要时仅重载对应代理服务。

### 2.2 非 Compose（`docker run`）发布

1. 严禁直接执行 `docker run` 新建随机名、时间戳名或版本号后缀容器。
2. 新镜像就绪后，先记录当前运行容器的镜像 tag/digest、挂载卷、网络、端口及启动参数作为回滚基线。
3. 执行固定名称替换流程：
   ```sh
   docker stop <project>-<component>
   docker rm <project>-<component>
   docker run -d --name <project>-<component> <preserved-options> <image:tag>
   ```
4. 替换失败时，立即用回滚基线镜像按同一 `<project>-<component>` 名称恢复原服务。

### 2.3 发布后容器收敛检查

每次发布验收通过后，必须核对目标项目下的全部容器（`docker ps -a --filter "name=<project>-"`）：
- 不允许遗留该项目历史发布的 `Exited`、`Created`、`Dead` 容器或临时调试容器；
- 确认每个已发布组件均只有 **1 个**运行中且符合命名规范的容器。

---

## 3. 镜像留存与定向清理策略（防止镜像无限增长）

兼顾**磁盘整洁**与**快速回滚安全**，对目标主机上的项目镜像执行“固定上限 + 定向清理”：

### 3.1 留存上限：每个组件最多保留 2 个版本镜像

对每个发布组件（如 `<project>-backend`、`<project>-frontend`），在验收通过后仅保留：
1. **当前线上运行版本（Active）**
2. **上一已验证稳定版本（Rollback Anchor，用于快速回滚）**

### 3.2 清理动作（仅在发布验收通过后执行）

1. **定向删除本项目超额旧镜像**：按具体 `IMAGE ID` 或 `repo:tag` 删除该项目同组件下除“当前版本 + 上一稳定版本”以外的更早镜像（`docker image rm <old-image-id>`）。
2. **清理本次发布产生的悬空镜像（`<none>:<none>`）**：确认当前无其他并发构建任务后，仅清理悬空层/无标签镜像，避免长期堆积。
3. **构建复用缓存**：常规构建默认复用 Docker 层缓存，不无故使用 `--no-cache` 制造大量重复基础层；构建失败时保留原在线容器，并清理本次失败产生的无用临时产物。

### 3.3 严格禁止的危险清理命令

以下高风险全局清理操作一律**禁止**在常规发布中执行：
- `docker system prune -a --volumes`
- `docker volume prune`
- `docker compose down -v`
- 不加项目范围核对的全局 `docker image prune -a` 或 `docker container prune`

原因：上述命令可能误删其他项目镜像、持久化数据卷（数据库/上传文件）或正在排障的容器上下文。若宿主机整体磁盘紧张需要跨项目清理，必须先列出占用清单（`docker system df`）并向用户申请明确授权。

---

## 4. 标准发布检查清单与回执要求

### 4.1 发布前（Inspect Before Mutate）

- [ ] 核对授权范围（目标主机、目标项目、目标服务、固定镜像 tag/digest）。
- [ ] 盘点当前项目容器（`docker ps -a`）、镜像（`docker images`）、卷、端口及宿主机磁盘余量（`df -h`）。
- [ ] 记录当前在线容器名、镜像 tag/digest 及配置快照作为回滚锚点；涉及持久化数据变更前完成备份。

### 4.2 发布后（Verify & Converge）

- [ ] 确认新容器名称严格符合 `<project>-<component>`，无同组件多实例并存，无历史 `Exited` 残留容器。
- [ ] 确认服务真实可用（容器健康状态 + 关键业务路由/鉴权/数据读写），不以单一 HTTP 200 作为验收依据。
- [ ] 完成本项目超额旧镜像（超出“当前 + 上一稳定版”共 2 个上限）及本次悬空镜像的定向清理。

### 4.3 最终回执必填项

除 `deploy` 角色既有汇报要求外，每次 Docker 发布回执必须包含：
1. **容器状态**：最终容器名（`<project>-<component>`）、新 Container ID、运行状态、监听端口/地址；
2. **镜像与回滚锚点**：本次上线镜像 `tag + digest`、保留的上一稳定回滚镜像 `tag + digest`；
3. **收敛与清理结果**：本次替换移除的旧容器数量、定向清理的旧镜像数量/ID 与释放空间（若因依赖或权限未清理，须说明原因）；
4. **验收证据与剩余风险**：实际验证结果、备份位置及未决事项。
