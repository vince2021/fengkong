# 本机隔离 PostgreSQL 只读 preflight 演练

本文只记录本机合成环境的只读验收，不是客户试点或生产证据。命令不会迁移、写入业务表、登录 OIDC、执行备份或创建发布材料。

## 前提

- 使用当前用户所有、仅当前用户可访问的 Unix socket 目录。集群必须仍在运行；一键验收结束后会停止自己创建的集群。
- 从本次隔离集群确认 socket、端口、数据库名、连接角色和当前 Alembic 目标版本；不要复用历史记录中的路径或连接到现有业务库。
- 如果当前 shell 设置了 `PGHOSTADDR`、`PGSERVICE`、`PGSERVICEFILE` 或 `PGOPTIONS`，请先在本机验收 shell 中清除这些可能改变连接或会话的变量。

## 执行

下面使用占位符，替换成当前隔离实例的值；输出文件必须尚不存在。

```bash
../.venv/bin/python -m scripts.local_postgres_preflight \
  --socket-dir "/private/tmp/<本次私有socket目录>" \
  --database "<当前数据库>" --role "<当前连接角色>" \
  --migration-head "<当前目标迁移版本>" \
  --output "/private/tmp/<本次预检文件>.json"
```

本机入口只运行数据库只读探针（`SELECT 1`、库名、schema、角色及指定的迁移版本），不依赖客户证据即可验证隔离数据库。报告明确标记 `execution_scope=local-postgresql-read-only`、`customer_evidence=false`、`release_authorized=false`，这些字段纳入 `report_hash`。正式客户预检仍会先检查离线材料；用客户预检命令直接连接本机不能替代本机包装器。

## 结果解释

本机配置和连接正常时，`runtime_config`、`database_config` 和 `database_probe` 为 `passed`；`oidc_metadata_probe`、`evidence_intake`、`release_readiness` 为 `not_run`。若 socket 不可用、数据库探针失败或指定迁移版本不符，则看 `failed` 和对应检查说明。因此非严格模式报告为 `incomplete`，严格模式退出码为 `1`。这正是预期的安全边界：本机数据库连接成功不能替代客户 OIDC、业务冒烟、备份恢复、签名信任目录或独立复核。

客户环境执行时必须替换所有本机连接和测试 issuer，并由客户受控 runner 提供实际配置；不得把本文件中的结果摄取为客户 evidence。

## Readiness 报告字段速查

`scripts.pilot_readiness` 输出的顶层字段用于区分试点与生产缺口：

- `pilot_status`：试点是否已满足全部必需证据；`ready`、`incomplete` 或 `blocked`。
- `pilot_missing`：试点必需、但尚未生成证据文件的检查 key（例如 `oidc_e2e`）。
- `pilot_failures`：试点必需、已有文件但校验失败或格式无效的检查 key。
- `production_missing` / `production_failures`：生产额外必需证据的缺口和失败项；生产门禁还会检查 `production_degradations`。
- `checks`：每个 evidence spec 的逐项结果，包含逻辑文件名、状态、原因和安全的 provenance。

运维排障应优先查看 `pilot_missing`、`pilot_failures` 和 `checks`，不要读取不存在的 `missing` 或 `failed` 顶层字段。空目录在 `--strict` 下必须退出码为 `1`，表示尚未具备发布条件；这不是脚本异常，也不会生成通过证据。

## 每次尝试的报告留存

`--output` 必须使用新文件名；重复运行应更换文件名或按执行编号分目录，不能覆盖旧报告。入口在探针前拒绝已有文件（含符号链接），写入时使用排他创建防止并发覆盖；POSIX 下新报告权限为0600。严格模式返回1时仍保留 incomplete/blocked 报告，输出冲突返回2且保留原文件。此留存不构成客户证据或数字签名来源认证。
