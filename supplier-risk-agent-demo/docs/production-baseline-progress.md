# 生产基线修复上下文

最新完成：第214阶段，评分卡开发只读预检与正式固化基线核对。当前工作与恢复上下文见本文件末尾；真实外部依赖仍按证据验收。

## 2026-09-28 第 44 阶段第一部分：启动安全与标准构建

用户在全项目审计后要求继续实施。产品目标仍是可视化指标配置、评分卡、规则引擎、企业评级及授信平台；本阶段优先解决生产交付阻断，不继续扩张业务状态和页面。

### 已实施

- 后端未配置时默认 `APP_ENV=production`、`AUTH_MODE=oidc`，缺少 OIDC 配置拒绝启动；开发令牌仅允许在显式 `development + dev` 下使用。
- 租户资产的授权环境同步默认生产，并对环境值做相同的空白/大小写处理，避免认证按生产启动但资产解析误用沙箱授权；回归覆盖缺失值、规范值和带空白的生产值，以及显式开发环境仍可使用沙箱授权。
- 严格校验环境、认证模式、OIDC URL 与 audience；非开发环境必须使用 HTTPS。认证模式拼写错误不再被隐式当作 OIDC。
- 删除 API 导入时的自动建表路径；`AUTO_CREATE_SCHEMA` 默认 `false`，其他值拒绝启动。结构变更只经 Alembic，不对现有默认库迁移、stamp、删除表或修复数据。
- 四个演示种子 CLI 要求显式开发环境和隔离数据库，拒绝默认库及 SQLite URI；客商种子不再 `create_all()`。内部种子函数保留，以供隔离测试调用。
- 恢复前端根 `tsconfig.json`，标准 `npm run typecheck` 和 `npm run build` 可执行，不再依赖绕行命令。
- 补充 `requirements-dev.txt` 与安全的演示/测试启动文档。演示初始化从新建隔离库迁移开始。
- 新增独立进程回归，覆盖默认值、缺失/错误配置、正式认证拒绝开发令牌、启动/健康检查零建表、种子命令保护及迁移后种子幂等与 schema 不变。
- 修复复核提醒测试的时钟混用：固定扫描与快照的测试时钟，并分别断言到期前有效、到期后失效，不改变生产逾期门禁。

### 验证

- 安全、启动配置和模型风险政策定向回归：`24 passed, 40 subtests passed`。
- 产品授权与租户资产专项：`6 passed, 3 subtests passed`。
- `npm run typecheck`、`npm run build` 通过。保留既有 JS 主包约 987KB、CSS 约 541KB 体积问题，不把标准构建通过描述为生产 OIDC 登录完成。
- 隔离 SQLite 从空库迁移到 `20260927_0114`，四种演示种子 CLI 均成功；初始化 42 个客商、201 个活动指标、32 个科创占位指标、25 个规则、4 个规则集和 3 个管线。API 读取指标目录仍遵循已发布活动指标筛选，不将占位指标算作可用业务指标。
- 本机 HTTP 验收通过：API 健康、前端入口、经前端代理的身份/客商分页/指标目录/规则目录均返回 200。未修改页面，不声称完成浏览器视觉或完整业务 E2E 验收。
- 最终全量回归：`567 passed, 51 subtests passed`，耗时约 110 秒；保留 108 条既有依赖弃用警告，主要来自 Starlette/httpx 与 Alembic 配置。
- 全量回归后正式库 SHA-256 与本轮基线完全一致，`git diff --check` 通过。未迁移或写入正式库，未提交、未推送 Git。

### 本地验收环境

- 前端：`http://127.0.0.1:5173/`；API：`http://127.0.0.1:8000/docs`。
- 数据库：`/private/tmp/fengkong-stage44-1.nJsQHt/preview.db`，仅用于本阶段隔离演示，服务使用显式 `development + dev` 配置。
- 正式库本轮基线 SHA-256：`d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。

### 已确认的剩余阻断

1. 默认 `data/platform.db` 标记为 `20260825_0054`，实际含后续表；不得直接 `alembic upgrade head` 或强行 stamp。先在副本盘点、制定版本基线与数据收敛方案，做备份恢复演练后再请求正式库操作授权。
2. 全新迁移库的 `alembic check` 仍失败，包含签名长度、可空性、索引及约束差异。Ed25519 签名超过旧迁移的 64 字符限制，需要新增迁移，而不是修改已发布迁移历史。
3. 前端仍使用演示身份，OIDC PKCE/BFF、令牌生命周期、退出、演示/生产构建隔离未实现；需要先确认客户身份提供方及部署域名。
4. Webhook 域名未做 DNS 与实际连接地址校验，存在 SSRF；Outbox 未在网络发送前领取租约，存在重复发送。重试需要新时间戳/签名，密钥轮换需要使预检证据失效。
5. CIDR 未实际校验，同步决策未执行日配额与 QPS，批任务限流为单进程；需要统一运行时门禁与分布式限流。
6. 未建立完整 CI、API/前端/Worker 镜像、真实 PostgreSQL 回归、压测、备份恢复、日志脱敏及统一可观测性。现有 Compose 只启动 PostgreSQL。
7. 前端主包约 987KB、CSS 约 541KB，没有组件/E2E 测试；超大仓储和页面需要按领域逐步拆分，不做一次性重写。

### 下一阶段

先以隔离数据库完成迁移/ORM 一致性修复和 schema 差异报告，加入 `alembic check` 发布门禁，再落地 Webhook 出口安全与投递租约。生产登录与客户环境配置单独实施，不用隐藏开发身份控件来冒充正式认证。

### 工作边界

- 未提交或推送 Git，未修改用户已有无关文件。
- 正式数据库只读；所有迁移、种子及验收使用临时隔离库。
- 本阶段不承诺平台已生产就绪，也不宣称已修复整个认证体系、数据库历史漂移或前一轮全部审计问题。

## 2026-09-28 第 44 阶段第二部分：迁移与 ORM 一致性、只读结构门禁

### 已实施

- 新建 `/private/tmp/fengkong-stage44-2.b8N0mU/schema.db`，从空库完整升级到 `0114`，初始差异 70 项；保留已发布索引与约束并对齐 ORM 后，确需迁移的差异为 9 项。
- 新增 `20260928_0115_schema_baseline_convergence`：签名字段扩展为 `TEXT`，缺失监督证据回填为空对象并设为非空，补齐 7 个索引。旧迁移不改，不重新封印或升级历史证据。
- ORM 显式沿用签发、附件、政策和调度的既有索引名，保留已发布唯一性、通知租户复合外键、历史冗余约束和 SLA 队列索引；循环外键设置已命名的 `use_alter`，不屏蔽外键比较。
- 新增 `scripts.check_schema`：显式目标、SQLite 文件只读、PostgreSQL 只读事务、JSON 报告及明确退出码；同时校验单一迁移头、当前版本与可检测结构差异，不建表、不迁移、不 stamp，不输出连接凭据。
- 新增 `tests/test_schema_baseline.py`：历史数据/索引/约束保留、缺失证据回填、升降级与再次升级、真实 Ed25519 签发、危险降级阻断、漂移检测及只读/脱敏回归。
- 新增根目录 `.github/workflows/platform-quality.yml`，配置后端全量回归、空库迁移与结构报告、前端标准构建。未推送、未执行远程 Actions，也未自动启用分支保护。
- 保存修复前后 JSON 证据及 `docs/schema-baseline-convergence.md`，说明门禁比较能力与回退边界。

### 验证

- 隔离库 `alembic check` 通过，JSON 门禁报告 `passed=true`、迁移头 `20260928_0115`、结构差异 0。
- 迁移、签发和风险政策联合回归 `19 passed, 93 subtests passed`，真实 88 字符 Ed25519 签名可持久化；危险降级在任何 DDL 前被拒绝，schema 与签名保持不变。
- TypeScript、标准生产构建、工作流 YAML 语法和 `git diff --check` 通过。
- 最终全量回归 `574 passed, 144 subtests passed`，约 104 秒；127 条依赖弃用警告，未发现循环外键排序警告。
- 全量回归后正式库 SHA-256 与本轮基线完全一致：`d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。正式库未变，未提交或推送 Git。

### 剩余边界与下一阶段

- 本阶段只证明新建 SQLite 迁移库与当前 ORM 一致；PostgreSQL 没有可用服务，实库验收待补。检查约束语义、部分索引谓词、服务端默认值和生产权限仍需专项验收。
- 正式 `data/platform.db` 的版本漂移未处理，不得直接升级到 `0115` 或强行 stamp；副本盘点、备份恢复和正式操作授权独立推进。
- 下一阶段优先修复 Webhook DNS/实际连接地址校验与 Outbox 投递租约，再处理重试签名和密钥轮换后的预检失效。
- 前端正式 OIDC 登录、分布式配额/CIDR、生产镜像、压测与可观测性仍未完成，不宣称整个平台生产就绪。

## 2026-09-28 第 44 阶段第三部分：通知 Webhook 安全与持久化投递租约

### 已实施

- 新增 `backend/webhook_transport.py`，验证 HTTPS URL、DNS 全部地址和实际 socket 对端，固定已批准公网 IP 连接，保留原域名 Host/TLS SNI 与证书校验。拒绝私网/元数据/回环/共享/保留/组播地址及常见 IPv6 映射、隧道和 NAT64 前缀。
- HTTPcore 直接传输，不继承环境代理、不跟随重定向，连接/TLS/读写共享截止时间，响应最多 64KiB；不保存原始响应正文。添加直接依赖 `httpcore>=1.0,<2`，本机已有依赖未额外下载安装。
- 新增 `0116`：四个可空租约字段和租户/状态/到期复合索引，不改变现有投递业务状态。发送前原子领取 120 秒租约、消耗尝试预算并提交，网络期间不持有主会话写事务，连接/写入前及结果提交时再次核验归属。
- 租约到期后接管保留 `unknown` 历史；旧工作进程不能覆盖新结果或停用取消状态。耗尽预算的中断尝试进入死信等待人工对账；人工重放的预算重置与计数增加也参与原子领取。
- 每次尝试重新生成时间戳与 HMAC，使用与签名完全一致的 canonical UTF-8 字节发送，保留稳定事件 ID、载荷与幂等键，并记录每次签名。安全拒绝直接死信，网络错误按预算重试，台账只记录异常类型或安全码。
- 扫描入队使用 savepoint 处理确有既存同幂等键记录的唯一冲突，不吞其他完整性错误。渠道停用撤销租约并记录在途结果未知；后台任务包含仍有未完成投递但没有活动渠道的租户，补偿停用/入队竞争。
- 增加整条降级路径的声明式前检，复用本轮尚未发布的 `0115` 签名长度保护与 `0116` 未对账租约保护。回归曾发现 SQLite 多步降级先执行 `0116` DDL 后被 `0115` 拒绝，现已在任何该路径 DDL 前拒绝，不削弱原签名/结构保留断言，不修改 `0114` 及之前已发布迁移。
- 新增 transport 与租约专项，扩展迁移回归；新增 `docs/notification-webhook-security.md` 并从 README 链接，明确原始字节验签、接收方幂等、停用与回退运维边界。

### 验证

- 最终通知/租约/transport/结构专项 `67 passed, 93 subtests passed`，包括双线程独立会话竞争、发送期间另一事务可写、过期接管、旧结果拒写、发送中停用、停用孤儿队列清理、预算耗尽、签名刷新、快照篡改拒绝和错误脱敏。
- 网络测试全部使用合成 HTTP 字节和模拟 socket/DNS，不向公网发送；验证 TLS SNI/Host、证书强校验、实际 peer、DNS 混合答案/重绑定、环境代理不继承、跳转不追踪、响应上限、截止时间和租约撤销拦截。
- 隔离库 `/private/tmp/fengkong-stage44-3.TpGnUC/schema.db` 从空库升级到 `20260928_0116`，`alembic check` 通过，JSON 结构门禁 `passed=true`、差异 0；0116 升降级保留冻结证据，已过期未对账租约仍拒绝降级，多步签名危险回退保持 schema 和签名不变。
- TypeScript 与标准生产构建通过，保留既有主 JS 约 987KB、CSS 约 541KB 体积问题。本阶段无页面改动，不声称浏览器视觉或业务 E2E 验收。
- 最终全量回归 `628 passed, 144 subtests passed`，约 110 秒；134 条既有依赖弃用警告。第一轮 `625 passed` 后补充非法 URL 和停用队列边界，最终以 628 项结果为准。
- 全量回归及本机验收后正式库 SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`，与本轮开始一致。
- 从本阶段空库结构复制到 `/private/tmp/fengkong-stage44-3.TpGnUC/preview.db` 并运行四个开发种子 CLI，启动前端 `http://127.0.0.1:5174/` 与 API `http://127.0.0.1:8001/docs`。前端使用 `/api/v1` 同源代理到 8001；API 健康、前端入口、渠道、投递台账和投递健康均返回 200，尚未配置渠道时健康明确为 `not_configured`，不是送达成功。

### 工作边界与后续

- 正式数据库只读，所有迁移与测试使用隔离库；未提交或推送 Git，保留用户原有修改。
- 只覆盖租户通知 Outbox；异步决策任务的独立回调仍为沙箱，不冒充正式网络送达。
- 不保证网络恰好一次；进程暂停、超时、未知回执和提交失败仍可能重发，接收方须持久化幂等去重。同步 DNS 的阻塞时间仍由系统解析器决定，正式部署须配合受控 DNS 与出口限制。
- 环境变量值的密钥轮换尚不能使预检自动失效。下一阶段优先引入密钥版本/受控轮换/强制复测，随后推进 PostgreSQL 实库验收与正式前端认证。
- 正式库 `0054` 版本漂移、OIDC 前端登录、CIDR/分布式限流、生产镜像和统一可观测性仍未完成，不宣称生产就绪。
- 旧本机预览库仍停留在 `0114`，旧 5173/8000 服务未停止或迁移；新预览使用 `0116` 隔离库，API/Vite 会话分别为 `34668`、`70648`。本机 socket 启动和 HTTP 检查经权限提升完成，不通过沙箱绕行实现。

## 2026-10-01 第 45 阶段第一部分：通知密钥版本化与受控轮换

### 已实施

- `tenant_notification_channels` 与 `tenant_notification_deliveries` 增加 `secret_generation`，历史数据回填为 1；渠道快照、投递记录、签名历史和审计事件都保留代次，便于证明每次尝试使用的配置。
- 新增 `POST /api/v1/notifications/channels/{channel_id}/rotate-secret`。接口只接受新的 `env:VARIABLE_NAME` 引用和业务原因，不接收明文、不保存摘要；使用当前 `row_version` 做并发保护，正式渠道会检查新引用已配置。
- 轮换原子递增代次、替换引用、停用渠道、撤销未完成投递并记录哈希审计；配置哈希包含代次，旧预检自动失效。轮换不会自动恢复渠道，必须重新测试并再次启用。
- 投递发送前复核快照代次、引用和渠道配置哈希；旧投递继续按原快照留存，新投递使用新代次，避免轮换过程中混用配置。
- 新增迁移 `20261001_0117_notification_secret_generations`，提供历史回填和降级前检；不改已发布迁移，不写正式数据库。

### 验证

- 通知轮换、租约、DNS transport 和 schema 专项 `31 passed, 93 subtests passed`；覆盖代次递增、渠道停用、待投递撤销、旧预检失效、明文拒绝、乐观并发冲突和历史快照保留。
- 隔离库 `/private/tmp/fengkong-stage45.4azoSF/schema.db` 升级到 `20261001_0117`，`alembic check` 通过，JSON 结构门禁差异 0；Python 编译通过。
- 全量后端回归 `629 passed, 144 subtests passed`，约 111 秒；134 条既有依赖弃用警告。期间发现并修复评分卡监控重复证据导致的唯一约束假失败，重复证据现在复用既有运行并保持调度幂等。
- 前端 `npm run typecheck` 与 `npm run build` 通过，保留既有 JS 约 987KB、CSS 约 541KB 大包提示。
- 新预览使用 `/private/tmp/fengkong-stage45.4azoSF/preview.db`：前端 `http://127.0.0.1:5175/`，API `http://127.0.0.1:8002/docs`；健康、前端入口、渠道列表和 OpenAPI `rotate-secret` 路由只读验收通过。正式库 SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。
- 正式库保持只读，未提交或推送 Git。

## 2026-10-01 第 45 阶段第二部分：密钥提供方边界与 PostgreSQL CI 门禁

### 已实施

- 新增 `backend/secret_provider.py`，以 `SecretProvider` 协议隔离投递仓储与具体密钥来源；默认 `EnvironmentSecretProvider` 只解析 `env:VARIABLE_NAME`，沙箱保留固定测试密钥，正式渠道缺失密钥 fail closed。
- `NotificationDeliveryRepository` 支持注入 provider，创建、轮换、领取和发送共用同一解析边界；不把密钥值写入数据库、接口、审计或错误文本。
- `WEBHOOK_SECRET_PROVIDER` 只允许当前已安装的 `env` provider；配置为未安装的 `vault`/`kms` 会明确拒绝，而不是假装已接入外部密钥服务。未来 KMS/Vault 适配器应通过依赖注入实现协议。
- GitHub Actions 新增 PostgreSQL 16 服务任务，执行 `alembic upgrade head`、`alembic check` 和只读 schema gate，并上传结构报告；本机没有 Docker/`pg_isready`，未宣称 PostgreSQL 实库已验收。
- 新增密钥提供方单元回归，覆盖引用格式、沙箱回退、缺失密钥、未安装 provider fail closed 和默认 provider 选择。

### 验证

- 密钥 provider、通知租约/轮换与就绪检查专项通过；本部分后的全量回归为 `637 passed, 144 subtests passed`。
- PostgreSQL CI 工作流 YAML 已写入，依赖 GitHub Actions 的 PostgreSQL service；本地只验证工作流文本与 Python 代码，不伪造实库结果。
- 本机 `pytest` 命令未加入 PATH，使用项目虚拟环境 `../.venv/bin/python -m pytest` 执行；保留 134 条既有依赖弃用警告。
- 正式库仍只读，哈希基线仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。

### 下一阶段入口

1. 在 CI 或可授权环境实际运行 PostgreSQL 并发/约束回归，检查索引谓词、租约 CAS 和 JSON/时间类型语义。
2. 实现经过安全评审的 KMS/Vault provider，并将 provider 健康、版本和轮换发布检查接入启动门禁。
3. 推进 OIDC 前端登录、生产镜像和统一可观测性；正式库历史漂移仍需独立副本与恢复演练。

## 2026-10-01 第 46 阶段第一部分：密钥提供方就绪诊断与启动门禁

### 已实施

- `backend/secret_provider.py` 增加非敏感 provider 状态摘要：只返回 provider 名称、状态和原因，不返回环境变量名、密钥值或引用内容。
- `backend.main` 启动时校验 `WEBHOOK_SECRET_PROVIDER`；未知或未安装的 provider 立即拒绝启动，避免运行到首次投递才暴露配置错误。当前环境变量 provider 仍可启动，但就绪状态明确为 `degraded`，不被标记为生产级密钥服务。
- 新增 `GET /api/v1/health/readiness`：未知 provider 返回 HTTP 503，环境变量 provider 返回降级状态；原有 `/health` 继续只承担存活检查。
- 增加 provider 状态、公开健康接口脱敏及启动失败回归；没有为 KMS/Vault 写伪适配器，也没有把环境变量部署误标记为生产就绪。

### 验证

- 定向回归 `21 passed, 23 subtests passed`，包含 provider 解析、状态脱敏、健康 503 和未知 provider 启动拒绝；全量回归 `642 passed, 144 subtests passed`；Python 编译与 `git diff --check` 通过。
- 前端 `npm run typecheck`、`npm run build` 通过；保留既有 JS 约 987KB、CSS 约 541KB 大包提示。
- 前端本阶段无代码改动；生产数据库保持只读，SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。
- 本机没有 PostgreSQL 服务，真实 PostgreSQL 并发/约束结果仍以 GitHub Actions 为准。

### 下一阶段入口

1. 在 CI 中运行真实 PostgreSQL 并发与约束回归，并补齐迁移/租约/JSON 时间类型差异证据。
2. 接入经过安全评审的 KMS/Vault provider，实现 provider 版本、连通性和轮换发布检查；未完成前继续保持环境变量 provider 的降级标识。
3. 建设正式 OIDC 前端会话、生产镜像、限流及统一日志/指标/tracing；正式库历史漂移仍需副本、备份恢复和独立操作授权。

## 2026-10-01 第 46 阶段第二部分：方向审计与前端身份闭环

### 方向结论

- 产品没有偏离对公客商信用评级与授信决策目标，核心的指标/评分卡/规则/管线/决策/审批/贷后链条已具备。近期迭代明显偏向治理与通知基础设施，客户可部署、可登录、可配置和可调用的端到端验收仍不足。
- 优先级回到市场路线图第 40 阶段：正式前端身份、真实 PostgreSQL/迁移、黄金路径 E2E、交付镜像与可观测性。逐项证据、风险和验收标准见 `docs/product-direction-audit-20261001.md`。

### 已实施

- 前端默认 `oidc`，使用 `oidc-client-ts` 的 Authorization Code + PKCE；只在显式 `VITE_AUTH_MODE=dev` 下展示演示角色。OIDC 配置缺失或无会话时不向 API 发送 `dev-*`，呈现明确的配置/登录状态。
- OIDC 用户、PKCE 状态保存在标签页 `sessionStorage`；登录回调清理 URL。临近过期优先使用 refresh token 更新，过期无可用刷新时返回登录界面；后端 401 同样结束工作台会话。退出发起 IdP 重定向，失败时清除本地会话并告知 IdP 可能未退出。
- 普通 API、CSV/PDF 和资料下载共用 access token；正式界面隐藏角色切换和自动切换身份的工作流按钮，按真实用户角色给出工作台指引。新增前端配置模板和部署约束文档。
- npm 安全审计发现 `nanoid` 与 `postcss` 两项传递依赖告警，使用兼容补丁更新后审计为 0 项；新增 Vitest 4 认证单测门禁，避免引入旧版测试工具告警。未声称真实 IdP 已联调或 BFF/HttpOnly cookie 已具备。

### 验证与边界

- 前端认证单元测试 `4 passed`，类型检查/构建通过；浏览器开发模式和正式模式门禁已验证，390px 登录页无横向溢出。正式模式用示例 authority 只验证登录入口，不向外部 IdP 登录。实际 refresh、登出、租户声明和跨租户权限需隔离 IdP E2E。
- 开发预览 `http://127.0.0.1:5190/` 使用显式开发身份，通过现有 8002 API 代理；正式模式验证端口已停止。前端主 JS 约 1MB，代码拆分仍是 P1 债务。
- 正式 `data/platform.db` 保持只读，不做迁移或 stamp；本阶段不提交、不推送 Git。
- `.github/workflows/platform-quality.yml` 加入 `npm test`，但该工作流仍是未跟踪文件，尚未在 GitHub 执行；PostgreSQL 结果不能据此视为已验证。

### 下一阶段入口

1. 隔离 Keycloak/OIDC 联调登录、刷新、退出、受众/租户/客户端声明、权限降级与跨租户拒绝，并加入浏览器 E2E。
2. 真实 PostgreSQL CI 并发/约束/迁移验证和独立数据库副本恢复演练；未达成前不称为生产可部署。
3. 把企业评级/授信黄金路径做成自动化试点验收，并拆分前端主包与超大仓储模块。

### 下一阶段入口

1. 补充真实 PostgreSQL 并发/约束验证及密钥服务接入边界。
2. 推进正式 OIDC 前端登录、令牌生命周期、生产镜像和统一可观测性，避免继续扩展仅依赖环境变量的演示部署。
3. 正式库历史漂移仍需副本盘点、备份恢复和独立操作授权；不直接升级或 stamp `data/platform.db`。

## 2026-10-01 第 47 阶段第一部分：对公授信 API 黄金路径验收

### 客户旅程与验收

- 新增 `tests/test_golden_path.py`，在一次隔离库测试中以同一合成供应商执行固定模型、规则集及管线版本的 Decision API，验证成功、证据哈希和重复请求幂等。
- 随后通过业务 API 完成建单、主体登记、三类资料上传及风控独立核验、补件、申请、选模、自动评分、额度/账期建议、分级会签和有条件授信。核对评分运行绑定审批单、建议绑定评分运行、未会签不能完成审批、额度记录与审批单一致，且决策执行、评分运行、额度各仅产生一条记录。
- 样本实际建议为“人工复核”，验收保持“有条件通过”，没有放宽模型结论。资料是合成 PDF 字节，仅验证系统完整性和人工核验流程，不是客户真实资料或真实尽调结论。

### 验证与边界

- `APP_ENV=development AUTH_MODE=dev ../.venv/bin/python -m pytest tests/test_golden_path.py -q`：`1 passed`；全量 `tests`：`643 passed, 144 subtests passed`，约 111 秒，134 条既有依赖弃用警告。
- Python 编译及空白检查通过。正式 `data/platform.db` SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`；临时 SQLite 自动清理，正式库只读。本阶段没有前端页面改动，也未启动页面预览；上阶段 `5190` 服务当前不可访问，不声称浏览器 E2E。
- 两条 API 路径目前以同一租户和企业运行，但 Decision Execution 尚未自动关联到 Approval Case；测试分别核对两侧快照，不宣称单一跨链证据血缘或线上决策自动转审批。真实 IdP、PostgreSQL 和用户浏览器操作仍需外部环境验收。
- 未提交、未推送 Git；本地 `.github/workflows/platform-quality.yml` 仍未跟踪，不能声称远端 CI 已运行。

### 下一阶段入口

1. 设计并实现受权限、租户、版本和幂等约束的“决策结果转审批单”显式关联，让 API 决策 trace 和审批证据可双向追溯；明确拒绝/人工复核分支与覆盖策略。
2. 对该链路补前端浏览器 E2E，覆盖业务角色切换（正式 IdP 需隔离身份提供方）、资料上传、评分、会签和额度结果，记录耗时与失败原因。
3. 将未跟踪 CI 工作流经专门提交审查后运行真实 PostgreSQL 迁移及并发门禁；正式库漂移继续在副本恢复演练后单独决策。

## 2026-10-02 第 47 阶段第二部分：Decision API 与授信审批证据关联

### 已实施

- `approval_cases` 新增可选 `decision_execution_id`，通过租户复合外键绑定不可变 `decision_executions`；同一决策执行最多关联一张审批单，迁移版本为 `20261001_0118`。
- `POST /api/v1/approval-cases` 支持可选 `decision_request_id`。只有同租户、同一平台客商、执行成功且结论为准入或人工复核的决策可以转入授信流程；拒绝结论、未知请求、跨企业和无建单权限均明确拒绝。
- 转入时只冻结请求号、trace、输入/资产/结果/证据哈希、模型和管线版本作为来源证明，不直接跳过资料核验、重新评分、额度建议或四眼会签。重复提交同一请求号返回原审批单并标记 `idempotent`。
- 审批详情返回来源决策摘要；拥有审批查看权限的决策查询返回 `approval_case_id`，集成角色只看到自身决策结果，不泄露审批跨域信息。
- 审批仓储拒绝修改已绑定的决策执行或来源证据；后续流程只能追加业务证据，不能覆盖原始决策血缘。
- 更新 schema baseline 测试，使其验证既有约束全部保留并显式检查本阶段新增的复合外键和唯一约束。

### 验证与边界

- 黄金路径专项覆盖：固定版本决策、决策幂等、转审批幂等、租户/企业/权限边界、拒绝分支、证据不可篡改、评分/会签/额度完成；专项组合 `77 passed`。
- 隔离库迁移到 `20261001_0118`，`alembic check` 和 JSON schema gate 均通过；全量后端回归 `643 passed, 144 subtests passed`，约 111 秒，134 条既有依赖弃用警告。
- 正式 `data/platform.db` SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`，未迁移、未写入。没有前端页面改动，未进行浏览器或真实 IdP 验收；PostgreSQL 结果仍需 CI/授权环境。
- 关联是显式业务动作，不会自动把每一笔集成决策生成审批单；拒绝决策保留在决策台账中但不能直接发起授信。当前仍未提供前端“从决策详情发起审批”按钮，下一阶段补齐页面入口和浏览器 E2E。
- 未提交、未推送 Git；`.github/workflows/platform-quality.yml` 仍是本地未跟踪文件。

### 下一阶段入口

1. 在前端决策详情加入“发起授信申请”入口，展示来源模型/管线版本和证据哈希，处理重复建单、拒绝和权限错误。
2. 用隔离 OIDC 身份完成浏览器 E2E：决策执行、转审批、资料核验、评分、会签、额度结果及跨租户拒绝。
3. 在 CI 运行真实 PostgreSQL `0118` 迁移、复合外键和并发幂等测试；通过后再评估是否进入可部署试点。

## 2026-10-03 第 47 阶段第三部分：前端决策到授信操作闭环

### 已实施

- 决策沙箱结果页增加 `request_id` 历史查询，可在切换业务角色后找回已固化执行证据。
- 对具备 `approvals:create` 权限、且结果来自平台客商的“准入/人工复核”决策显示“发起授信申请”；创建后直接进入审批队列。已关联的决策显示原申请编号，重复提交由后端幂等处理。
- 拒绝结论和直接 JSON 输入不展示发起授信操作，避免把不可落地或无法绑定平台主体的结果误转业务流程。
- 审批详情增加来源决策证据条，展示请求号、trace、模型/管线版本和证据哈希，并明确提示来源仅用于追溯，审批仍须资料核验、重新评分和独立会签。
- 扩展前端 `ApprovalCase`/`DecisionExecution` 类型及 API 调用，保留现有开发身份与正式 OIDC 边界。

### 验证与边界

- `npm run typecheck`、`npm test`（4 tests）和 `npm run build` 通过；构建仍提示主 JS 约 1MB、CSS 约 544KB，属于已记录的拆包债务。
- 浏览器本地隔离预览 `http://127.0.0.1:5194/` 使用临时 SQLite `preview.db` 验收：API 已连接、决策沙箱可加载契约/样本/版本、执行结果可查询，符合条件时显示“发起授信申请”，并展示来源证据。未点击实际创建按钮，避免在未确认下代替用户提交高风险授信业务；该动作由后端 `77 passed` 专项覆盖。
- 浏览器能力不支持临时 viewport 覆盖，本轮不声称移动端截图或完整浏览器 E2E；桌面截图确认新增查询条和证据区域未遮挡主工作区。真实 OIDC、PostgreSQL 和远端 CI 仍未验收。

### 整体方向反思

- 本阶段仍直接服务“对公客商评级→授信决策→审批”的核心旅程，新增的是客户可见的操作闭环，不是孤立的通知或治理数量；没有偏离产品目标。
- 目前链路已从“接口各自可用”推进到“决策证据可进入审批并可双向追溯”，但审批仍刻意重新核验资料和评分，避免把接口试跑结果冒充最终授信结论，符合成熟产品的四眼和版本冻结原则。
- 仍有三项不能包装成市场就绪的缺口：正式身份提供方联调、真实 PostgreSQL/CI 结果、前端完整浏览器 E2E。下一阶段应优先补这三类交付证据，再考虑扩展更多模型或通知功能。
- 未提交、未推送 Git；正式 `data/platform.db` 保持只读，历史 SHA-256 基线不变。

### 下一阶段入口

1. 在隔离 OIDC 下完成真实浏览器 E2E，包括角色权限、历史决策查询、转审批、拒绝和重复提交。
2. 让 GitHub Actions 实际运行 `0118` 的 PostgreSQL 迁移、复合外键和并发幂等门禁，并保存构建/测试证据。
3. 在上述交付证据完成后，再做前端主包拆分和“客户试点向导”，把产品从可演示推进到可部署试点。

## 2026-10-03 第 48 阶段：前端按需加载与工作区故障恢复

### 已实施

- `frontend/src/App.tsx` 将模型、指标、规则、沙箱、租户、客商治理等较重页面改为 `lazy()` 按需加载，并由统一 `Suspense` 承接加载状态；既有权限、租户、版本和业务 API 调用保持不变。
- 新增路由级 `RouteErrorBoundary`。懒加载 chunk、页面渲染或部署切换期间发生异常时，工作台显示可理解的恢复界面和重新加载入口，不再直接白屏；错误详情只用于标题/主机日志，不向用户展开堆栈。
- 正式构建主 JS 从上一阶段约 `1,004 KB` 降至约 `392 KB`（gzip 约 `112 KB`），重页面拆分为独立 chunk；CSS 仍约 `544 KB`，作为后续组件样式拆分债务单独跟踪。

### 验证与边界

- 前端 `npm run typecheck`、`npm test`（4 tests）、`npm run build` 和 `git diff --check` 通过；构建输出确认主包与页面 chunk 体积。
- 本轮隔离 API/Vite 预览期间已验证首页、指标配置、模型实验室和接入沙箱按需导航；临时 API、Vite 服务已停止。浏览器工具不支持临时 viewport 覆盖，因此不把本轮描述为移动端验收，也不把桌面导航验证描述为完整 OIDC E2E。
- 没有迁移或写入正式 `data/platform.db`；正式库 SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。本轮未提交、未推送 Git。

### 整体方向反思

- 本阶段直接服务客户首次进入平台和高频页面切换的可用性，也为后续试点部署降低首屏资源压力，没有偏离“客商评级→授信决策→审批与贷后”的主链路。
- 路由错误边界只是故障呈现与恢复能力，不等同于页面业务验收、真实身份联调或生产可观测性；不能把主包下降包装成平台已生产就绪。
- 下一步优先级仍是可重复的交付证据：真实 OIDC 浏览器 E2E、GitHub Actions 中 PostgreSQL 迁移/复合约束/幂等门禁、生产镜像与部署演练。CSS 拆分和客户试点向导排在这些门禁之后。

### 下一阶段入口

1. 将 GitHub Actions 工作流纳入受审查的版本变更，并在远端实际运行 PostgreSQL 16 迁移、Alembic 检查和关键幂等回归，保存 artifact 证据。
2. 在隔离 OIDC 身份提供方中执行浏览器黄金路径：登录、角色权限、历史决策、转审批、资料核验、会签和退出；记录失败原因，不用开发身份冒充正式验收。
3. 基于真实构建结果再拆分全局 CSS/组件样式，并增加客户试点向导和部署前检查清单。

## 2026-10-03 第 49 阶段：容器化试点部署基线

### 已实施

- 新增 `deploy/Dockerfile.api`：以非 root 用户运行 FastAPI，默认锁定 `APP_ENV=production`、`AUTH_MODE=oidc`、`AUTO_CREATE_SCHEMA=false`，只复制运行所需代码和 JSON 素材，不把正式 `data/platform.db` 烘焙进镜像。
- 新增 `deploy/Dockerfile.frontend` 与 `deploy/nginx.conf`：构建前端静态资源，通过同源 `/api/v1` 反向代理到 API，保留 OIDC 回调路径的 SPA fallback，并提供 `/healthz` 容器探针。
- 扩展 `compose.yaml` 为 PostgreSQL、一次性 `migrate`、API 和前端四段拓扑：数据库健康后才迁移，迁移成功后才启动 API，API 健康后才暴露前端；上传和报告目录使用独立 Docker volume。
- 新增 `.dockerignore`，排除 `.env`、正式 SQLite、上传文件、构建产物和本地依赖，降低凭据/历史数据进入构建上下文的风险；`.env.example` 增加前端 OIDC 构建参数。
- README 增加容器化试点启动、入口、故障边界和不等同生产就绪的说明。

### 验证与边界

- 前端 `npm run typecheck`、`npm test`（4 tests）和 `npm run build` 通过；后端启动/就绪专项 `11 passed, 23 subtests passed`；`git diff --check` 通过。
- 根目录 `.github/workflows/platform-quality.yml` 已增加 Compose 配置解析和 API/前端镜像构建任务；本地用 PyYAML 解析出四个 job，尚未在 GitHub 远端执行。
- 本机未安装 Docker/Compose，因此没有声称 API/前端镜像已构建、PostgreSQL 迁移已在容器内通过或反向代理已运行；下一次应在 GitHub Actions 或授权的 Docker 环境中执行 `docker compose config`、镜像构建、迁移和健康探针验收。
- 容器默认要求真实 OIDC 配置，未提供开发身份回退；数据库密码、OIDC 参数和 webhook 密钥仍应通过部署平台密钥服务注入，不应提交 `.env`。
- 正式 `data/platform.db` 未修改，SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。本阶段未提交、未推送 Git。

### 整体方向反思

- 这一阶段把平台从“本地代码可运行”推进到“有明确启动顺序、健康探针和数据边界的试点部署单元”，直接支撑客户路演后的安装、验收和交接，没有偏离核心产品目标。
- Compose 和 Dockerfile 只是交付基线，不能替代真实 IdP、PostgreSQL 约束/并发、备份恢复、日志脱敏、网络出口和容量压测；市场材料不得把容器能启动描述为生产认证。
- 仍应优先补远端构建/迁移证据和 OIDC 黄金路径，再做 CSS 拆分、试点向导和更多业务扩展。若远端构建失败，应先修复部署链路，不继续堆叠模型或通知功能。

### 下一阶段入口

1. 将未跟踪的 GitHub Actions 工作流经过提交审查后推送，并在远端实际运行容器构建、PostgreSQL 迁移和健康探针门禁，上传构建摘要与 schema 报告。
2. 用隔离 OIDC 身份完成登录、角色权限、决策转审批、退出和令牌续期浏览器 E2E。
3. 在授权 PostgreSQL 环境执行迁移、复合约束、并发幂等和备份恢复演练，形成可给客户查看的部署证据包。

## 2026-10-03 第 50 阶段：容器 Compose 冒烟门禁

### 已实施

- GitHub Actions 的 `container-build` 任务增加 Compose smoke：从 `.env.example` 生成隔离 CI 配置，启动 PostgreSQL、`migrate`、API 和前端完整拓扑，并在结束时销毁容器和卷。
- 冒烟验收等待前端容器就绪后，分别通过同源入口检查 `/healthz` 和 `/api/v1/health`；迁移失败、API 未健康或 Nginx 代理不通都会使 job 失败。
- 构建、配置解析、运行时冒烟被拆成同一交付证据链：镜像能构建不再被误认为服务能启动，服务能启动也不被误认为真实 IdP 已验收。

### 验证与边界

- 本地工作区没有 Docker/Compose，无法执行容器 smoke；已完成工作流 YAML 解析，保留远端执行结果为必需证据。本地前端 `typecheck`、4 项单测、构建以及后端启动/就绪专项 `11 passed, 23 subtests passed` 仍通过。
- Smoke 使用示例 OIDC 地址，只验证生产配置格式和服务启动，不执行真实登录、令牌签发、角色声明或跨租户权限检查；不会把示例身份提供方当成客户环境。
- `docker compose down --volumes` 只作用于 CI 临时项目，不涉及正式数据库。正式 `data/platform.db` 未修改，SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。本阶段未提交、未推送 Git。

### 整体方向反思

- 这一阶段补的是部署链路的可重复运行证据，直接降低路演后客户试点安装失败的风险；没有偏离评级、决策、审批平台的主目标。
- 仍未解决真实 OIDC 身份联调、PostgreSQL 业务并发/约束、备份恢复、网络出口、日志脱敏和容量压测。Smoke 只能证明拓扑基本可启动，不能替代生产认证。
- 下一步应进入隔离 OIDC 浏览器黄金路径和 PostgreSQL 业务回归；只有这些通过后，才适合做 CSS 拆分、更多销售向导或扩展模型数量。

### 下一阶段入口

1. 提交并运行 GitHub Actions，保存 Compose smoke、PostgreSQL schema 和前端构建 artifact；失败时优先修复部署链路。
2. 在可控 Keycloak/OIDC 测试租户执行登录、续期、退出、角色权限、决策转审批和跨租户拒绝的浏览器 E2E。
3. 增加 PostgreSQL 业务回归与并发幂等测试，覆盖 `0118` 决策来源复合外键及审批创建竞态。

## 2026-10-03 第 51 阶段：PostgreSQL 决策转审批竞态回归

### 已实施

- 新增 `tests/test_postgres_business_regression.py`，只在 `RUN_POSTGRES_TESTS=1` 且 `DATABASE_URL` 后端为 PostgreSQL 时执行；默认本地 `pytest` 会跳过，避免误写共享库。
- 回归测试在迁移后的真实 PostgreSQL schema 中灌入隔离演示租户、客商、指标和规则，执行固定模型/管线/规则版本的 Decision API，然后用两个并发请求创建同一来源审批单。
- 测试要求两个请求均成功返回、共享同一个 `case_id`，且幂等标记恰好为一次 `false`、一次 `true`；同时核对 `decision_executions` 和 `approval_cases` 各只有一条记录，并确认来源决策外键已落库。
- PostgreSQL CI job 在迁移后执行该回归，再执行 `alembic check` 和只读 schema gate；SQLite 后端回归与 Compose smoke 保持独立，便于定位失败层级。

### 验证与边界

- 本地默认执行结果：该 PostgreSQL 专项 `1 skipped`，因为当前环境没有 PostgreSQL 目标；语法编译和工作流 YAML 解析通过。不能把跳过结果描述为 PostgreSQL 已验收。
- 现有前端 `typecheck`、4 项单测、构建和后端启动/就绪专项仍通过；`git diff --check` 通过。
- 该测试只覆盖决策转审批的创建竞态和租户级唯一约束，不覆盖完整授信八阶段、PostgreSQL 备份恢复、连接池容量、锁等待、故障恢复或真实 OIDC。
- 正式 `data/platform.db` 未修改，SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。本阶段未提交、未推送 Git。

### 整体方向反思

- 本阶段验证的是“决策证据进入授信流程时，在生产数据库并发条件下仍保持幂等和血缘唯一”，直接服务平台最核心的风险决策链路，没有偏离目标。
- 测试仍使用合成客商和开发身份，仅验证事务与权限边界，不产生真实授信结论；市场演示和生产验收必须补真实 IdP、真实 PostgreSQL 服务和受控样本。
- 当前最重要的未知项从“代码有没有测试”转为“远端 CI 是否真实跑过并保存证据”。在该证据出现前，不将项目包装为生产就绪。

### 下一阶段入口

1. 推送经过审查的工作流和测试，在 GitHub Actions 实际运行 PostgreSQL 业务回归与 Compose smoke，保存 artifact 和失败日志。
2. 建立隔离 Keycloak/OIDC 测试租户，完成浏览器登录、令牌续期、退出、角色声明、决策转审批和跨租户拒绝。
3. 在授权环境增加 PostgreSQL 备份恢复、连接池/锁等待和迁移回滚演练，形成客户试点部署证据包。

## 2026-10-03 第 52 阶段：OIDC 前端认证契约回归

### 已实施

- 扩展 `frontend/src/auth.test.ts`，覆盖正式 OIDC 授权回调、退出回调、登录跳转、身份提供方不可用时的本地会话清理和回调路径恢复。
- 认证测试继续验证默认模式为 OIDC、正式模式不读取 `localStorage` 中的开发身份、过期 token 没有刷新能力时不会继续发送，以及远端身份提供方必须使用 HTTPS。
- 测试使用隔离的 `oidc-client-ts` mock，只验证浏览器端会话状态机和失败边界，不伪造真实身份提供方签名、角色声明或租户映射。

### 验证与边界

- 前端 `npm run typecheck` 通过，认证测试从 4 项扩展为 `8 passed`；本阶段未改变 API、权限计算和业务数据。
- 真实 Keycloak/OIDC 尚未接入，本机未执行浏览器重定向、PKCE、跨域 cookie、真实令牌续期或跨租户 E2E；mock 通过不能替代 IdP 验收。
- PostgreSQL 专项在无 PostgreSQL 环境下仍为 opt-in skip；正式 `data/platform.db` 未修改，SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。本阶段未提交、未推送 Git。

### 整体方向反思

- 本阶段补的是客户登录入口和会话生命周期的可靠性，属于平台可用、可部署、可审计的基础能力，没有偏离客商评级、授信决策和审批主链路。
- OIDC 测试契约只能保证前端状态机不会静默回退到开发身份；它不能证明身份提供方配置、角色/租户声明和后端 JWKS 校验已经正确。
- 下一步应优先在隔离 IdP 执行真实浏览器黄金路径，并将失败截图、网络日志和令牌声明脱敏后归档；在此之前不把开发模式演示包装成正式登录能力。

### 下一阶段入口

1. 在授权 Keycloak/OIDC 测试租户执行真实登录、PKCE 回调、令牌续期、退出、角色权限和跨租户拒绝 E2E。
2. 将真实 OIDC E2E 与 Compose smoke、PostgreSQL 业务回归绑定为试点发布前门禁。
3. 增加后端 JWKS 轮换、令牌过期和租户声明异常的集成样本，继续保持正式库只读和证据脱敏。

## 2026-10-04 第 53 阶段：OIDC 签名与声明校验回归

### 已实施

- 扩展 `tests/test_security.py`，使用临时 RSA 密钥和隔离 JWKS mock 验证合法 RS256 token 可以通过签名、issuer、audience 和过期时间校验。
- 分别增加错误 issuer、错误 audience、过期 token 和无效签名样本，确认后端统一返回 401 的“访问令牌校验失败”，不泄露底层 JWT 或密钥错误细节。
- 保留既有租户声明格式、Keycloak realm/client role 提取、HTTPS 配置、开发令牌隔离和成员授权测试；没有改变生产认证实现或放宽任何权限。

### 验证与边界

- `tests/test_security.py`：`9 passed, 21 subtests passed`；测试只在本地生成密钥并 mock JWKS，不访问真实身份提供方。
- 该回归覆盖 token 验签/声明层，不覆盖真实 JWKS 网络轮换、Keycloak 配置、浏览器 PKCE、cookie、角色/租户实际映射；真实 IdP E2E 仍待授权环境。
- 正式 `data/platform.db` 未修改，SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。本阶段未提交、未推送 Git。

### 整体方向反思

- 本阶段把“正式登录不能回退、令牌不能伪造、声明不能越权”落到可重复的后端证据，直接支撑多租户评级和授信数据隔离，没有偏离产品目标。
- 密码学单测不能代替真实 IdP；下一步必须验证实际 JWKS、令牌轮换和浏览器会话，避免只在 mock 环境中得到虚假的安全感。
- 在真实身份链路验收前，平台仍应维持开发模式仅用于隔离演示，不把当前认证状态包装成可直接交付的生产登录。

### 下一阶段入口

1. 在隔离 Keycloak/OIDC 测试租户运行真实浏览器 E2E，采集脱敏的 token 声明、网络错误和回调结果。
2. 在 CI 增加 JWKS 轮换/过期 token 集成样本，并将认证门禁与 Compose smoke、PostgreSQL 回归关联。
3. 完成真实认证后再制作客户试点账号、角色矩阵和部署验收清单。

## 2026-10-04 第 54 阶段：数据库就绪检查与敏感信息脱敏

### 已实施

- `GET /api/v1/health/readiness` 新增只读数据库连通性检查，返回数据库方言和连接状态；不执行 Alembic、不建表、不修改正式数据。
- readiness 现在按数据库和密钥 provider 汇总状态：数据库不可用或 provider 被阻断返回 HTTP 503；环境变量密钥 provider 仍明确标记为降级，避免把演示密钥源包装成生产就绪。
- 增加数据库不可用测试，确认连接异常只返回 `database_unavailable`，不会把连接 URL、账号或密码泄露到响应；原有 `/health` 仍只承担存活检查。
- README 更新就绪检查语义，使容器探针、API readiness 和迁移任务的职责边界一致。

### 验证与边界

- `tests/test_health_readiness.py`：`3 passed`；数据库连接检查使用 mock 故障，不触碰正式数据库。
- 当前 readiness 只证明数据库可以建立连接，不证明迁移版本正确、业务表完整、连接池容量足够或数据库具备恢复能力；schema gate 和迁移任务仍是独立门禁。
- 正式 `data/platform.db` 未修改，SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。本阶段未提交、未推送 Git。

### 整体方向反思

- 将“进程存活”和“可以真正访问数据库”区分开，直接提升客户试点部署和运营排障能力，仍服务评级、授信、审批主链路。
- readiness 不是迁移、备份恢复或业务验收的替代品；生产环境仍需把 schema gate、PostgreSQL 回归和备份演练纳入发布门禁。
- 下一阶段应把 readiness、Compose smoke、PostgreSQL 回归和真实 OIDC E2E 统一到试点发布检查清单，再处理非关键的 UI 扩展。

### 下一阶段入口

1. 在远端 CI 实际运行 Compose smoke，确认数据库不可用时 API/前端不会被错误标记为就绪。
2. 完成真实 OIDC 浏览器黄金路径，并将认证失败与 readiness 证据关联。
3. 增加迁移版本/业务表完整性检查的独立 schema gate 证据，不把连接成功当成数据库可用性的全部定义。

## 2026-10-04 第 55 阶段：容器就绪门禁与证据归档

### 已实施

- API Docker 健康探针从仅检查进程存活的 `/api/v1/health` 切换到 `/api/v1/health/readiness`；数据库不可连接时容器不会进入 healthy，依赖 API 健康的前端服务也不会提前启动。
- GitHub Actions Compose smoke 改为通过 Nginx 同源入口检查 readiness，并将无敏感信息的响应保存为 `container-readiness.json`。
- CI 新增 `container-readiness-report` artifact；即使后续步骤失败也尝试上传已有证据，便于区分数据库、密钥 provider、API 或代理层故障。
- README 更新容器探针语义，明确 `degraded` 可用于试点运行但不代表生产密钥服务已经就绪。

### 验证与边界

- 工作流 YAML 和 Dockerfile 文本可静态解析，`git diff --check` 通过；本机没有 Docker，因此未执行容器探针和 artifact 上传，不声明远端 smoke 已通过。
- readiness artifact 仅包含数据库方言/连接状态和 provider 非敏感摘要，不包含数据库 URL、账号、密码、密钥引用或 token。
- 该门禁能阻止数据库不可用时前端被提前标记为可用，但仍不验证 schema 版本、完整业务表、真实 OIDC 或数据库恢复能力。
- 正式 `data/platform.db` 未修改，SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。本阶段未提交、未推送 Git。

### 整体方向反思

- 本阶段把数据库 readiness 从 API 信息展示变成实际容器启动门禁和可下载证据，直接提升客户试点部署可靠性，没有偏离核心业务目标。
- 证据归档仍是 CI 级别，不等于客户环境验收。只有真实 IdP、PostgreSQL 业务回归、备份恢复和角色矩阵同时通过，才可进入生产交付评审。
- 下一阶段应把这些独立证据汇总为机器可读的试点发布检查清单，避免各项测试通过但缺少统一 Go/No-Go 结论。

### 下一阶段入口

1. 实现机器可读的试点发布检查清单，区分代码已实现、本地已验证、远端 CI 已验证和客户环境已验证。
2. 推送并实际运行 Compose smoke/PostgreSQL/OIDC 门禁，使用 artifact 更新检查清单，而不是手工声称通过。
3. 在真实 OIDC 测试租户完成角色矩阵和跨租户拒绝 E2E。

## 2026-10-04 第 56 阶段：机器可读试点发布检查清单

### 已实施

- 新增 `scripts/pilot_readiness.py`，以证据文件生成 `pilot-readiness-v1` JSON 报告，区分 `ready`、`incomplete`、`blocked`，不从文档或代码存在性推断验收通过。
- 清单当前跟踪 PostgreSQL schema、PostgreSQL 决策转审批并发回归、Compose readiness、真实 OIDC 浏览器 E2E 和备份恢复演练；每项记录 scope、证据路径、是否为试点/生产必需和失败原因。
- `container-readiness` 的数据库连接通过但密钥 provider 为 `degraded` 时，试点可标记 `passed_with_degradation`，生产仍不会自动变为 ready。
- GitHub Actions 新增 `pilot-readiness` 汇总 job：下载 PostgreSQL/Compose artifact，生成 `pilot-readiness.json` 并上传；缺失 OIDC 或备份证据会明确显示 `incomplete`，不伪造通过。
- PostgreSQL 业务回归通过后生成 `postgres-business-regression.json`，使测试结果可以被清单消费，而不是只存在于日志中。

### 验证与边界

- 本地 `scripts.pilot_readiness` 单元测试：`3 passed`；使用当前 `docs/evidence` 运行得到 `pilot_status=incomplete`，因为真实 PostgreSQL、Compose、OIDC 和备份恢复 artifact 尚未出现。
- 工作流 YAML 解析通过，`git diff --check` 通过；本机没有 Docker/远端 Actions，未声称汇总 job 已执行。
- 清单是发布证据汇总器，不会主动连接数据库、启动容器或登录 IdP；证据来源和生成时间由 CI/客户环境任务负责提供，后续仍需审查 artifact 的可信来源。
- 正式 `data/platform.db` 未修改，SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。本阶段未提交、未推送 Git。

### 整体方向反思

- 本阶段把分散的迁移、并发、容器和认证验收统一成可审计的 Go/No-Go 输入，解决的是平台能否交付和复现，而不是继续增加孤立业务功能，方向没有偏离。
- 清单当前诚实地给出 `incomplete`，这是正确结果；没有真实 IdP、PostgreSQL 和备份证据前，不能以代码覆盖率或本地演示代替客户试点验收。
- 后续每个阶段应优先补清单缺失证据，再根据报告决定是否进入 UI 扩展、销售演示或模型资产扩充。

### 下一阶段入口

1. 在 GitHub Actions 实际运行汇总 job，检查 artifact 下载路径和报告状态；必要时增加 artifact 签名/保留策略。
2. 在隔离 OIDC 测试租户生成脱敏 `oidc-e2e.json`，覆盖登录、续期、退出、角色和跨租户拒绝。
3. 在授权 PostgreSQL 环境生成 schema、业务回归和备份恢复证据，使试点清单从 `incomplete` 向 `ready` 收敛。

## 2026-10-04 第 57 阶段：数据库迁移头就绪门禁

### 已实施

- 数据库 readiness 在 `SELECT 1` 连通性检查之后只读查询 `alembic_version`，并与代码仓库的唯一 Alembic head 比较；不执行升级、stamp、建表或全量 schema diff。
- 生产/测试/预发布环境迁移版本不一致返回 `blocked + HTTP 503`，开发环境返回 `degraded`，既阻止错误生产部署，又保留历史演示库的诊断能力。
- readiness 返回 `expected_heads`、`current_heads` 和 `at_head`，只暴露迁移版本，不暴露数据库 URL、账号、密码或异常栈；迁移表不可读和迁移元数据不可用使用独立原因码。
- Compose API 探针和 `container-readiness.json` 自动继承该门禁，因此容器启动证据现在同时证明数据库可连接且处于当前迁移头。

### 验证与边界

- `tests/test_health_readiness.py`：`4 passed`；新增隔离 SQLite 引擎分别验证匹配 head 为 ready、生产环境不匹配 head 为 blocked。
- 正式历史 `data/platform.db` 仍只读且版本漂移，在开发环境 readiness 中会诚实标记 degraded；未对其 upgrade 或 stamp。SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。
- 迁移头一致不代表完整 schema 无漂移；`scripts.check_schema` 的 ORM 差异、约束和索引检查仍是独立 CI 门禁。完整备份恢复和数据完整性也未由 readiness 覆盖。
- 本阶段未提交、未推送 Git。

### 整体方向反思

- 本阶段防止“数据库能连但代码需要的新表/字段尚未迁移”的假健康，直接降低评级、授信和审批 API 在客户环境启动后才报错的风险，没有偏离产品目标。
- readiness 保持轻量，只做版本门禁；没有把昂贵 schema diff 或业务回归塞进每次探针请求，职责边界合理。
- 当前仍缺远端真实 PostgreSQL、OIDC 和备份恢复 artifact，机器清单保持 `incomplete` 是正确状态。

### 下一阶段入口

1. 在 GitHub Actions 实际运行迁移头 readiness、schema gate 和 PostgreSQL 业务回归，核对三个证据的一致性。
2. 为试点发布报告增加证据来源、commit SHA 和生成时间，拒绝过期或来源不明的 artifact。
3. 在隔离 OIDC 测试租户补齐客户环境证据，使试点清单开始向 ready 收敛。

## 2026-10-04 第 58 阶段：发布证据来源与完整性封套

### 已实施

- 新增 `scripts/evidence_envelope.py`，为 JSON 证据封装 `source`、`commit_sha`、`generated_at`、workflow run 和 `payload_hash`，使用 canonical JSON + SHA-256 固化内容完整性。
- `scripts/pilot_readiness.py` 现在只接受 `evidence-envelope-v1`；缺失封套、来源/commit/时间、未来时间、超过默认 7 天或 payload hash 不匹配时标记 `invalid`，不会作为通过证据。
- GitHub Actions 的 SQLite/PostgreSQL schema、PostgreSQL 业务回归和 Compose readiness artifact 均在上传前生成封套；汇总 job 下载封套后再生成 `pilot-readiness.json`。
- 增加封套生成、篡改/裸 JSON 拒绝和过期状态的单元测试，保留 `pilot_status=incomplete` 的诚实默认结果。

### 验证与边界

- 试点清单和 readiness 专项：`8 passed`；封套命令生成和 SHA-256 校验通过；工作流 YAML 解析和 Python 语法检查通过。
- 本机未执行 GitHub Actions，不能声称 artifact 已由远端生成；当前 `docs/evidence` 历史素材不是封套格式，因此默认报告仍为 `incomplete`，这属于预期行为。
- provenance 只证明封套内容在生成后未被篡改和声明了来源，不证明来源本身可信；远端 artifact 权限、保留策略、签名和客户环境上传流程仍需单独控制。
- 正式 `data/platform.db` 未修改，SHA-256 仍为 `d29b71a553dc4fce14dba9b046d4abaabc291081259b9c99f5a2f8e2a7b8fe81`。本阶段未提交、未推送 Git。

### 整体方向反思

- 本阶段把“测试通过”提升为“带来源、时间和完整性证明的测试证据”，直接支撑客户路演后的验收与审计，没有偏离评级/授信平台主目标。
- 证据封套不是数字签名，也不能证明 CI runner 或客户上传者可信；生产发布仍需要 GitHub artifact 权限、分支保护和独立复核。
- 当前最关键的剩余工作是生成真实 OIDC、PostgreSQL 和备份恢复封套，而不是继续扩展报告字段或 UI 装饰。

### 下一阶段入口

1. 在 GitHub Actions 实际运行封套化 job，确认 artifact 下载、过期策略和汇总报告路径正确。
2. 为 OIDC 浏览器 E2E 和备份恢复演练定义同样的封套生成规范，并由客户环境上传脱敏证据。
3. 将 `pilot-readiness.json` 接入受保护分支/发布审批，只有 `pilot_status=ready` 才允许试点交付评审。

## 2026-10-04 第 59 阶段：证据封套边界与 CI 路径回归

### 已实施

- `scripts/evidence_envelope.py` 现在拒绝不带时区的 `generated_at`，避免无时区时间先进入 CI artifact、再由汇总器被动判 invalid。
- `tests/test_pilot_readiness.py` 新增封套 payload 篡改、超过 7 天过期、未来时间和无时区生成时间测试，固定时钟验证发布门禁边界，避免依赖真实系统时间。
- 静态核对 GitHub Actions 的 PostgreSQL schema、PostgreSQL 业务回归和 Compose readiness 三类 artifact：上传名称、下载目录、readiness 消费文件名一致；汇总 job 在依赖失败时仍通过 `if: always()` 尝试生成报告。
- 新增 `scripts/pilot_release_gate.py`：试点或生产发布只能消费 `pilot-readiness.json` 的最终状态；普通 push/PR 不执行阻断，手动 workflow 勾选发布门禁后才会失败即阻断。
- 修正生产状态机：`passed_with_degradation` 仍可作为试点证据，但只要任一试点必需项降级，生产状态就保持 `blocked`，即使备份恢复证据已经存在。

### 验证与边界

- 后端全量回归：`655 passed, 1 skipped, 148 subtests passed`；专项 readiness/security/startup：`30 passed`（44 个子断言）。
- 前端 `npm run typecheck`、`npm test`（8 passed）、`npm run build` 均通过；主 JS 约 `391.88KB`，gzip 约 `111.75KB`，CSS 约 `544.36KB`。
- Python 语法、`git diff --check` 和 CI 证据路径静态契约检查通过。首次未显式设置开发环境变量时，测试被生产 OIDC fail-closed 配置阻止收集；按项目约定设置 `APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false` 后通过，这验证了默认安全边界仍生效。
- 发布门禁专项覆盖试点 ready、试点不完整、生产备份缺失、生产降级 provider 和报告格式错误，不允许以降级状态冒充生产 ready。
- 本机无 Docker，未执行 Compose smoke；GitHub Actions 尚未实际运行，不能声称 PostgreSQL、OIDC 浏览器 E2E 或备份恢复封套已经生成。正式 `data/platform.db` 未修改。

### 整体方向反思

- 本阶段没有继续堆叠指标、模型或 UI，而是把发布证据的时间、完整性和 CI 传递链路固化为可回归契约。这直接提升客户试点的可审计性和故障定位能力，仍然围绕评级/授信平台“可交付、可复现、可验收”的目标。
- 本地全量测试通过只说明代码回归和封套逻辑可靠，不等于真实依赖已验收；`pilot_status=incomplete` 在缺少远端 OIDC、PostgreSQL 和备份恢复证据时仍是正确结论。
- 当前最大的产品风险已从单点功能缺失转为交付环境证据缺失。下一阶段应优先跑通真实依赖和发布审批闭环，再决定是否投入客户向导或非关键 UI 扩展。

### 下一阶段入口

1. 授权后推送并运行 GitHub Actions，核对真实 artifact 的封套 provenance、保留策略和汇总报告状态。
2. 在隔离 OIDC 测试租户执行登录、PKCE callback、token refresh、logout、角色矩阵和跨租户拒绝，生成 `oidc-e2e.json` envelope。
3. 在隔离 PostgreSQL 环境保留 schema/业务并发回归证据，并完成一次备份恢复演练生成 `backup-restore.json` envelope；完成后再把 `pilot-readiness.json` 接入受保护分支发布门禁。

## 2026-10-04 第 60 阶段：试点/生产发布门禁接入

### 已实施

- 新增 `scripts/pilot_release_gate.py`，只消费 `pilot-readiness.json`，按 `pilot` 或 `production` 目标输出 `passed`/`blocked`/`invalid` 并返回可供 CI 使用的退出码；它不会重新运行测试、迁移数据库或写入业务库。
- GitHub Actions `workflow_dispatch` 增加 `enforce_release_gate` 和 `release_target` 输入。普通 push/PR 继续只生成 readiness 报告，只有手动勾选门禁时才启动 `pilot-release-gate` job，避免开发流程被尚未具备客户环境证据的报告误阻断。
- 生产门禁独立复核所有试点必需证据：`passed_with_degradation` 仅可用于试点，生产目标必须全部为 `passed`，并额外要求备份恢复证据。
- README 增加发布门禁命令、试点与生产的差异和不修改业务数据的边界说明。

### 验证与边界

- 发布 readiness/gate、健康、认证和启动专项：`36 passed`（44 个子断言）；覆盖报告缺失、格式错误、顶层状态篡改、降级 provider、备份缺失和目标选择。
- workflow 输入、手动 gate 条件、报告 artifact 下载目录和 gate 命令静态契约检查通过；`git diff --check` 和 Python 语法检查通过。
- 生产降级行为此前存在状态机缺口，已修正为 `production_status=blocked` 并增加回归测试；本地当前没有真实客户证据，因此没有把 gate 伪造为通过。
- GitHub Actions 尚未实际执行，本机仍无 Docker；真实 OIDC、PostgreSQL、备份恢复和受保护分支规则仍需远端环境验证。正式 `data/platform.db` 未修改，本阶段未提交或推送 Git。

### 整体方向反思

- 这一阶段把发布清单从“可查看报告”推进到“可被流程阻断的决策”，同时保留普通开发流畅度，直接服务于面向客户交付时的 Go/No-Go 控制，没有偏离平台目标。
- 修复降级 provider 的生产误放行说明发布治理比单纯增加功能更关键；今后新增证据类型必须同时定义试点、生产、降级和篡改语义，不能只增加一个 `passed` 字段。
- 在真实环境证据未到位前，继续扩展业务模块的边际收益低于完成 OIDC/PostgreSQL/备份恢复验证和分支保护接入。

### 下一阶段入口

1. 在 GitHub Actions 手动运行一次 `pilot` gate，确认报告 artifact 下载、门禁退出码和失败摘要可读。
2. 在隔离客户环境生成真实 `oidc-e2e.json` 和 `backup-restore.json` envelope，再运行 `production` gate 验证降级/缺失证据确实阻断。
3. 将 `pilot-release-gate` 作为受保护环境或发布分支的 required check，并保留独立复核人与 artifact 保留策略。

## 2026-10-04 第 61 阶段：客户环境证据结构化契约

### 已实施

- `scripts/pilot_readiness.py` 不再接受 OIDC 或备份恢复的裸 `{passed: true}`；两类客户证据必须分别使用 `oidc-e2e-evidence-v1` 和 `backup-restore-evidence-v1` schema，并通过必需检查项。
- OIDC 证据强制覆盖登录、PKCE callback、token refresh、logout、角色矩阵和租户隔离；备份恢复证据强制覆盖备份生成、checksum 校验、恢复完成、迁移头校验和 Decision 冒烟。
- 新增脱敏模板 [oidc-e2e-evidence-v1.json](docs/evidence-templates/oidc-e2e-evidence-v1.json) 和 [backup-restore-evidence-v1.json](docs/evidence-templates/backup-restore-evidence-v1.json)，模板明确禁止 token、cookie、client secret、数据库密码和客户业务明细。
- 新增回归覆盖结构化证据完整通过、检查项失败和历史布尔证据拒绝，避免客户环境只上传一句 `passed=true` 就进入发布链路。

### 验证与边界

- readiness/release gate 专项：`16 passed`；结构化证据校验与现有封套完整性、过期、篡改测试同时通过。
- 结构化契约只验证客户上传的脱敏结果和检查覆盖，不替代真实 IdP、PostgreSQL、对象存储或备份介质上的执行；本机没有这些外部依赖，未生成伪造通过证据。
- 现有 `docs/evidence` 历史 SQLite schema 文件不是客户 OIDC/备份证据，默认 readiness 仍为 `incomplete`；正式数据库未修改，本阶段未提交或推送 Git。

### 整体方向反思

- 本阶段把“客户验收需要做什么”从文档约定变成机器可拒绝的契约，减少试点交付中证据口径不一致的风险，仍然服务于评级/授信平台的可审计交付目标。
- 对 OIDC 和备份只接受结构化结果，没有在本地伪造真实执行；这保持了外部依赖边界，也让后续客户联调能够直接产出 readiness 可消费的 artifact。
- 下一步应把模板进一步接入客户试点向导/上传校验，并在真实环境生成第一份 OIDC 和备份 envelope；不应继续扩充孤立 UI 功能来掩盖验收证据缺口。

### 下一阶段入口

1. 为客户环境证据增加命令行上传前校验，确保 payload schema、封套和敏感字段扫描在离开客户环境前完成。
2. 在真实 OIDC 测试租户和隔离 PostgreSQL/备份环境执行模板中的全部检查，生成可追溯 envelope。
3. 在 GitHub Actions 手动运行 pilot/production gate，核对结构化证据失败时的阻断摘要和 artifact 留存。

## 2026-10-05 第 62 阶段：客户证据上传前校验

### 已实施

- 新增 `scripts/validate_customer_evidence.py`，支持 `--kind oidc` 和 `--kind backup`；命令先复用 readiness 的结构化 schema 校验，再扫描敏感字段键名，只有成功才生成 `evidence-envelope-v1` 输出。
- 校验失败返回非零且不写出目标文件；成功输出可直接放入 `pilot-readiness` evidence 目录的 envelope，并保留 source、commit SHA、生成时间和 payload hash。
- 敏感字段扫描覆盖 token、secret、password、cookie、authorization、private key、connection string、database URL 等键名；`checks.token_refresh` 等检查项标签被识别为 schema 名称，不会误判为凭据。
- README 增加客户环境上传命令，明确模板填写、脱敏和退出码语义。

### 验证与边界

- 结构化 readiness、release gate 和上传校验专项：`19 passed`；Python 语法与 `git diff --check` 通过。
- CLI 成功路径已生成并复验 envelope；当前仓库历史证据仍会使 pilot gate 返回 `blocked/incomplete`，没有伪造客户环境通过。
- 敏感扫描是上传前防误提交的键名级防线，不是 DLP 或密钥轮换系统；真实客户环境仍需使用独立 secrets manager、artifact 权限和人工复核。
- 本机未执行真实 OIDC、PostgreSQL 或备份恢复；正式数据库未修改，本阶段未提交或推送 Git。

### 整体方向反思

- 本阶段把客户联调的“证据填写和上传”变成可重复命令，减少人工格式错误和敏感信息泄露风险，继续围绕专业交付和审计可用性推进。
- 工具只验证结果声明，不冒充执行 IdP 登录或数据库恢复；外部环境证据的真实性仍由客户环境执行记录、权限和独立复核保证。
- 下一步重点是把该命令接入客户试点向导/CI artifact 入口，并在真实隔离环境产出第一批 envelope；继续增加模型指标不会解决当前主要交付瓶颈。

### 下一阶段入口

1. 在 GitHub Actions 增加客户证据 artifact 的可选下载与上传前校验步骤，保持缺失时 `incomplete`、格式错误时 `invalid`。
2. 在前端试点工作台展示证据清单、缺失项、过期时间、降级原因和 gate 失败摘要，避免客户只看原始 JSON。
3. 以真实 OIDC/备份 envelope 跑一次端到端 pilot gate，并记录独立复核和 artifact 保留信息。

## 2026-10-05 第 63 阶段：发布证据运营投影

### 已实施

- 新增只读 `GET /api/v1/operations/release-readiness`，仅审计/运营治理权限可访问；服务端从 `PILOT_READINESS_REPORT_PATH` 读取已生成报告，不执行测试、迁移或业务写入。
- API 返回去除文件系统路径和原始 payload 的安全投影，只保留试点/生产状态、缺失/失败/降级项、检查结果和最小 provenance，避免把客户目录或证据正文暴露到前端。
- 运营工作台新增“试点发布证据”卡片，展示试点/生产状态、缺失项、阻断/降级数量和每项证据结果；未挂载报告时明确显示“未配置”，不会与业务 SLA 状态混淆。
- Compose/.env 增加可选 `PILOT_READINESS_REPORT_PATH`，默认空值；客户可通过受控只读挂载报告后再开放运营查看。

### 验证与边界

- 后端全量回归：`669 passed, 1 skipped, 148 subtests passed`；release readiness API 投影与权限专项通过。
- 前端类型检查、单测 `8 passed`、生产构建通过；OperationsCenter 新增 chunk gzip 约 `14.14KB`，主 bundle 仍约 `391.93KB`。
- API 投影测试确认未泄露 `evidence_dir`、单项文件路径或原始证据 payload；默认历史数据库缺少启用租户时认证会按预期 fail-closed，测试使用依赖覆盖验证权限逻辑，不修改正式库。
- 本机无 Docker/真实 OIDC/备份介质，未声称客户环境 ready；本阶段未提交或推送 Git。

### 整体方向反思

- 本阶段完成了从 CI artifact 到平台运营界面的最小闭环，让客户和审计人员能在系统内看到“为什么还不能发布”，比继续堆叠模型功能更接近可销售、可交付产品。
- readiness 报告仍是外部验收输入，不应被业务 API 当作实时风控结果；只读投影和权限边界保持了交付证据与业务数据的职责分离。
- 下一步应在真实环境验证挂载、权限、过期和报告替换流程，再根据客户反馈优化试点向导，而不是把发布证据写入正式业务库形成新的状态源。

### 下一阶段入口

1. 在 Compose/客户部署文档中补充受控只读挂载和报告替换演练，验证旧报告不会被误认为当前 ready。
2. 在真实 OIDC 客户租户执行结构化证据上传工具，挂载报告后从前端运营页复核摘要与权限隔离。
3. 接入 artifact 保留/签名策略和发布审批记录，形成从证据生成、复核、门禁到交付的完整审计链。

## 2026-10-05 第 64 阶段：readiness 报告时效门禁

### 已实施

- `pilot-readiness-v1` 增加顶层 `generated_at`，明确区分“证据生成时间”和“汇总报告生成时间”。
- `scripts/pilot_release_gate.py` 默认拒绝超过 168 小时、缺失时区、来自未来或时间格式无效的 readiness 报告；可通过 `--max-age-hours` 在受控流程中调整，但不能以历史 ready 顶替当前验收。
- `backend.release_readiness` 对挂载报告执行同样的时效检查，过期返回独立 `stale` 状态；运营页显示“报告已过期”，不会继续呈现“试点可交付”。
- README 增加报告有效期说明，明确报告替换必须重新生成汇总，而不是手工修改状态。

### 验证与边界

- readiness、release gate 和安全投影专项：`22 passed`；覆盖旧报告 gate 阻断和前端 stale 投影。
- 前端类型检查、单测 `8 passed`、生产构建通过；Python 语法和 `git diff --check` 通过。
- 第 63 阶段全量后端回归 `669 passed, 1 skipped, 148 subtests passed` 仍通过；本阶段只增加报告时效契约和专项测试，未修改业务数据库。
- 报告时效不能证明 artifact 来源可信，仍需数字签名、GitHub artifact 权限、客户环境执行权限和独立复核共同保证。本阶段未提交或推送 Git。

### 整体方向反思

- 本阶段堵住了“长期复用历史 ready 报告”的交付治理漏洞，使运营视图和 CI gate 对当前性保持一致，直接提升试点和生产发布可信度。
- 当前本地可完成的发布代码闭环已经覆盖生成、结构校验、脱敏、完整性、汇总、门禁、权限投影和时效；下一阶段的主要价值来自真实环境执行与可信签名，而不是继续扩充状态字段。
- 业务主线没有偏离：这些能力保障指标、模型、规则和授信流程在客户环境中能够被可靠部署和审计，而不是替代核心风控功能。

### 下一阶段入口

1. 为 evidence envelope 增加可选 Ed25519 数字签名和受信公钥验证，区分普通 hash 与可信签发。
2. 在 GitHub Actions 使用受保护密钥或 artifact attestation 签发 CI 证据，并定义保留天数与独立复核责任人。
3. 在真实客户环境完成 OIDC/备份演练、生成签名 envelope、挂载 readiness 报告并从运营页复核完整闭环。

## 2026-10-05 第 65 阶段：evidence envelope 可选数字签名

### 已实施

- `scripts/evidence_envelope.py` 支持通过受控环境变量或参数使用 Ed25519 对 `envelope_version + provenance + payload_hash` 签名，封套保存算法、key id、公钥、指纹、签名正文和签名值。
- `scripts/pilot_readiness.py` 对存在的签名执行正文、SHA-256 公钥指纹和 Ed25519 验签；无签名仍保持兼容，但不会被误标记为已签名。
- `scripts/pilot_release_gate.py` 增加 `--require-signatures` 和 `--trusted-signing-fingerprint`，生产发布可要求全部必需证据签名，并限制为指定受信公钥指纹。
- GitHub Actions 手动发布参数增加 `require_signed_evidence`、`trusted_signing_fingerprint`；CI 通过 secrets/vars 可选注入签发私钥和 key id，普通 push/PR 不强制签名。
- 运营 readiness 投影只显示签名算法、key id 和指纹，不返回公钥或签名正文；前端证据卡片区分“已通过 · 未签名”和“已签名”。

### 验证与边界

- evidence/readiness/release gate/customer upload/API projection 专项：`27 passed`；包含签名往返、签名篡改、未签名强制阻断、受信指纹和权限隔离。
- 后端全量回归：`674 passed, 1 skipped, 148 subtests passed`；保留既有 135 条依赖弃用警告，不影响本阶段功能结果。
- 前端类型检查、单测 `8 passed`、生产构建通过；workflow 签名参数静态契约、Python 语法和 `git diff --check` 通过。
- 自带公钥的 envelope 只能证明签名密钥持有者，不能单独证明机构信任；只有 `--trusted-signing-fingerprint` 或外部可信目录/签发服务才能形成信任根。本阶段未配置真实私钥、未执行 GitHub Actions 签名 artifact。
- 本阶段未修改正式数据库、未提交或推送 Git；真实 OIDC/备份执行仍需客户隔离环境完成。

### 整体方向反思

- 证据链现在区分 hash 完整性、可选密码学签名和受信公钥约束，达到成熟风控平台交付所需的审计语义，没有把普通 SHA-256 包装成机构背书。
- 仍保持普通开发流程不被签名依赖阻断，生产发布才可逐步收紧；这兼顾研发效率与客户交付控制，不偏离产品目标。
- 下一步主要是外部执行和运营治理：密钥托管、artifact retention、独立复核、真实 IdP/备份演练。继续增加本地状态字段的收益已经低于完成这些外部闭环。

### 下一阶段入口

1. 在受控 KMS/签发服务中生成非开发 Ed25519 key，配置 GitHub Actions secret/variable 并运行一次签名 pilot gate。
2. 建立受信指纹目录和轮换/撤销流程，明确签发人与独立复核人职责，不把私钥或完整公钥材料写入客户业务库。
3. 在客户隔离环境执行 OIDC、PostgreSQL、备份恢复和报告挂载，形成 production gate 的第一份签名证据集。

## 2026-10-05 第 66 阶段：evidence signing 受信目录与密钥生命周期

### 已实施

- 新增 `backend/evidence_signing_trust.py`，定义独立的 `evidence-signing-key-directory-v1` 公钥目录格式。目录只保存 `key_id`、Ed25519 算法、公钥、公钥指纹、状态、有效期和撤销回执，不保存私钥。
- 目录自身使用 canonical JSON + SHA-256 `directory_hash` 封印，并支持发布流程提供独立哈希锚点；目录 schema、重复 key、非法时间、指纹不匹配、有效期倒置和缺少撤销回执均在加载时拒绝。
- `pilot_readiness` 支持 `--trusted-key-directory` 和 `--expected-trust-directory-hash`。配置目录后，所有已有必需证据必须带有效 Ed25519 签名，且 key id/算法、公钥材料、指纹、状态和有效期必须与目录一致；未知、撤销、未生效或过期 key 不会进入通过状态。
- `pilot_release_gate` 支持同一目录参数，读取目录 ID 并要求 readiness provenance 标记为 `trusted=true`，避免只看自带公钥或普通指纹就误判为机构可信签发。
- GitHub Actions 手动发布输入增加 `trusted_signing_directory` 和 `trusted_directory_hash`，可从受保护分支或客户专用工作流提供目录路径；普通 push/PR 仍不强制信任目录。
- 新增目录模板 `docs/evidence-templates/evidence-signing-key-directory-v1.json`，README 补充 active/retiring/revoked 轮换、撤销、目录哈希和私钥托管边界。

### 验证与边界

- evidence trust、readiness、release gate 专项：`24 passed`；覆盖活动 key、retiring 轮换、未知 key、撤销 key、过期 key、目录哈希锚定、错误公钥和目录可信标记。
- Python 语法/compileall、`git diff --check` 通过；没有修改正式数据库，也没有生成开发私钥或伪造客户环境签名证据。
- 当前受信目录仍需由客户/KMS 通过受保护流程提供；仓库模板中的公钥和哈希是占位符，不能直接作为生产信任根。GitHub Actions 尚未在远端执行，无法声称真实 artifact 已签名或目录已生效。

### 整体方向反思

- 本阶段把“签名存在”推进为“签名来自可轮换、可撤销、可独立锚定的信任目录”，直接补齐客户交付和审计最容易被质疑的信任根问题，没有偏离指标、模型、规则和授信平台的专业化目标。
- 目录验证保持在证据消费边界，不把公钥或信任状态写入业务数据库，也不把本地自带公钥当作机构背书；职责和数据边界清晰。
- 本地可自动完成的发布治理已基本闭环，后续主要价值来自真实 KMS/OIDC/PostgreSQL/备份环境和 GitHub 保护规则，不应继续用演示素材填充 ready 状态。

### 下一阶段入口

1. 为 CI artifact 增加明确的保留期、下载复核和独立复核人回执，确保报告替换与历史证据可追溯。
2. 在受控 KMS 生成客户环境 key，发布第一份真实受信目录并运行签名 pilot gate，验证轮换/撤销后的阻断行为。
3. 在隔离 OIDC、PostgreSQL 和备份环境生成结构化 envelope，挂载 readiness 报告，从运营页复核权限、时效和 trust directory 投影。

## 2026-10-05 第 67 阶段：独立发布复核回执与证据保留策略

### 已实施

- 新增 `scripts/release_review_receipt.py`，定义 `release-review-receipt-v1`。回执绑定 readiness 报告 canonical SHA-256、发布目标、复核人、角色、时间、结论、理由和独立复核声明，并对回执自身封印哈希。
- 通过回执时要求复核人角色为审计/发布管理/风险治理之一、理由达到最小长度、时间带时区且未过期；复核人不能与证据签发 `key_id` 相同，报告内容变化后原回执自动失效。
- `pilot_release_gate` 增加 `--review-receipt` 和 `--require-independent-review`，可在试点或生产手动门禁中要求人工回执；普通开发流、报告生成和本地测试不受影响。
- GitHub Actions 手动发布输入增加 `require_independent_review`、`release_review_receipt`；证据 artifact 默认保留 30 天，并在 README 中明确保留期不等于独立复核或生产验收。
- README 增加回执生成/校验命令和复核人职责说明，强调报告或信任目录变化后必须重新复核。

### 验证与边界

- 独立复核回执、签名目录和发布门禁专项：`15 passed`；覆盖批准、拒绝、报告篡改、回执篡改、签发人冒充复核人、过期和缺少独立声明。
- CI 静态契约、后端全量回归和前端标准构建已通过；artifact 保留配置仅完成工作流代码审查，GitHub 远端尚未实际执行。
- 回执是可审计的人工作业记录，不是数字签名或身份认证；正式环境仍需受保护分支、强身份认证、复核人目录和受控归档存储。没有真实复核人时，不生成伪造 approved 回执。

### 整体方向反思

- 本阶段把发布决策从“机器报告通过”推进到“机器证据 + 独立人审”的双重控制，更符合成熟授信/模型治理平台的四眼原则，也避免把 UI 展示或自带公钥误当作生产批准。
- 回执绑定报告哈希且不写业务库，保持发布治理与指标/模型/规则业务数据分离；过期、替换和签名轮换会自然触发重新复核，没有引入隐式状态源。
- 本地实现已覆盖证据生成、封套、信任目录、时效、门禁和独立复核；后续不能靠继续增加本地模拟状态来替代真实 KMS、OIDC、PostgreSQL、备份恢复和 GitHub 保护规则验收。

### 下一阶段入口

1. 在客户隔离环境生成真实 OIDC、PostgreSQL 和备份恢复 evidence envelope，挂载到运营页并由独立复核人签发第一份真实回执。
2. 在 GitHub Actions 运行一次带受信目录和独立回执的 pilot gate，核对 artifact 下载路径、保留期和失败摘要。
3. 将 gate 结果接入受保护环境 required check；未完成上述外部验收前，生产状态保持 `incomplete/blocked`，不宣称平台生产就绪。

## 2026-10-05 第 68 阶段：客户证据批量摄取与 readiness 运营摘要

### 已实施

- 新增 `scripts/intake_customer_evidence.py`，提供客户环境 OIDC/备份证据批量摄取入口。只接受固定文件名 `oidc-e2e.payload.json` 和 `backup-restore.payload.json`，先完成 schema、必需检查项、敏感字段和签名封套校验，再原子落地 `oidc-e2e.json`、`backup-restore.json`。
- 生成 `customer-evidence-intake-v1` manifest，记录 source、commit、目标环境、输入/封套 hash、接收/缺失/无效项和 manifest hash，不保存原始 payload；拒绝额外文件、符号链接和覆盖已有输出目录。
- `--strict` 支持生产 all-or-nothing：任一必需证据缺失、格式错误、敏感字段、额外文件或封套生成失败时只保留失败 manifest，不写入可被误用的 envelope。试点目标可对缺失备份给出明确 warning。
- `pilot_readiness` 支持 `--intake-manifest`，校验 manifest 时效、目标、manifest hash、accepted envelope 对应文件和 canonical envelope hash，并将安全摘要加入 readiness 报告。
- `pilot_release_gate` 支持 `--require-intake-manifest`，发布时可强制客户证据必须经过批量摄取边界；GitHub Actions 增加客户 envelope 目录、manifest 和强制选项入口。
- 运营 API/前端展示 intake 状态、目标、manifest 摘要哈希、已接收/缺失/无效数量；路径和原始 payload、敏感错误上下文不会返回到浏览器。
- README 增加批量摄取命令、严格模式和门禁使用说明。

### 验证与边界

- 客户摄取、readiness、release gate、运营投影和 CI 契约专项：`37 passed`。
- 后端全量回归：`691 passed, 1 skipped, 148 subtests passed`；前端类型检查、`8 passed`、生产构建通过；`git diff --check` 通过。
- 摄取工具只验证客户环境提交的脱敏结果，不执行 OIDC 登录、PostgreSQL 迁移或备份恢复；没有真实客户 payload 时不会生成 ready 报告，也没有生成伪造证据。
- GitHub Actions、真实 OIDC、PostgreSQL、备份介质、KMS 和分支保护仍需外部环境执行；本机未声称远端 artifact 或 production gate 已通过。

### 整体方向反思

- 本阶段把客户试点证据从“两个手工文件”提升为有固定入口、原子落地、完整性封印和目标环境语义的交付对象，降低漏传、错传和半套证据被消费的风险，直接服务评级/授信平台的可交付性。
- 将 intake 摘要投影到运营页但不把 manifest 或证据写入业务数据库，保持发布治理与企业评级、授信、规则业务状态分离；UI 只呈现足够的行动信息，不假装完成外部验收。
- 当前本地可自动化的证据链已经覆盖单项校验、批量摄取、hash/签名、受信目录、时效、独立复核、CI artifact、门禁和运营投影。下一步的主要价值转为真实依赖联调和 required check 配置，而不是继续堆叠本地模拟状态。

### 下一阶段入口

1. 在隔离客户租户按批量摄取流程生成真实 OIDC 与备份 envelope，分别运行 pilot/production gate 并保留独立复核回执。
2. 在 GitHub Actions 远端执行一次包含客户 evidence 目录、受信目录和 intake manifest 的 workflow，核对 artifact 下载、时效、签名和失败摘要。
3. 对真实 PostgreSQL、备份恢复和 OIDC 证据完成第一次闭环后，再把 `--require-intake-manifest`、签名和独立复核设置为生产 required check。

## 2026-10-05 第 69 阶段：客户试点真实依赖 preflight

### 已实施

- 新增 `scripts/customer_pilot_preflight.py`，定义 `customer-pilot-preflight-v1` 只读验收报告。报告逐项区分 `passed`、`failed` 和 `not_run`，整体状态区分 `ready`、`blocked`、`incomplete`，并使用 `report_hash` 固化报告内容；不会把未执行的真实依赖测试推断成通过。
- preflight 检查运行配置：`APP_ENV`、后端/前端 OIDC 模式、issuer/JWKS HTTPS、audience、`AUTO_CREATE_SCHEMA=false`，并且只输出 issuer 主机和非敏感配置摘要。
- preflight 检查 PostgreSQL 配置；显式 `--probe-database` 时只执行 `SELECT 1`，不迁移、不 stamp、不建表、不写业务数据。SQLite、缺失 URL 或探针失败均明确阻断/未完成。
- 显式 `--probe-oidc` 时通过 TLS 读取 discovery metadata，校验 HTTP 状态、issuer 与配置一致、discovery 返回的 `jwks_uri` 与 `OIDC_JWKS_URL` 完全一致且为 HTTPS；不保存或输出 metadata 正文。
- preflight 复用 intake manifest、受信签名目录、readiness 报告和独立复核回执校验，生产目标要求完整摄取、受信目录、readiness 和独立复核；缺失项分别列出，不混成一个模糊失败。
- GitHub Actions 手动发布增加 `run_customer_preflight`、`preflight_probe_database`、`preflight_probe_oidc`。只有明确勾选时才执行，且在发布 gate 前运行；普通 push/PR 不要求客户环境变量或网络可用。
- README 增加客户 preflight 命令、状态语义和外部边界说明。

### 验证与边界

- preflight、摄取、readiness、release gate、运营投影和 CI 契约专项：`43 passed`。
- 后端全量回归：`697 passed, 1 skipped, 148 subtests passed`；前端类型检查、`8 passed`、生产构建通过；workflow YAML 解析和 `git diff --check` 通过。
- 本机未执行真实 PostgreSQL 或 OIDC 网络探针，未配置客户数据库、身份提供方、KMS 或备份介质；因此本阶段没有生成 ready preflight，也没有伪造客户环境结果。
- preflight 只读检查不能替代真实浏览器登录、PKCE、角色矩阵、跨租户拒绝、备份恢复和业务并发回归；这些仍必须在授权隔离环境执行并转为签名 envelope。

### 整体方向反思

- 本阶段把外部依赖验收从“部署后逐个排错”推进为可重复的门前检查，并明确区分配置错误、探针失败和尚未执行，直接提升客户试点交付效率和路演后的专业可信度。
- 探针默认关闭且只读，避免普通研发流程意外访问客户网络或数据库；手动发布时由操作者显式选择真实环境检查，职责边界和审计责任清晰。
- 当前本地可自动完成的发布治理已覆盖封套、批量摄取、信任目录、时效、独立复核、preflight、CI artifact、发布门禁和运营投影。剩余工作不再是补充模拟状态，而是取得真实环境授权并保存第一套端到端证据。

### 下一阶段入口

1. 在客户隔离环境运行 `customer_pilot_preflight --probe-database --probe-oidc`，修复配置后执行真实 OIDC/备份流程和批量摄取。
2. 运行一次带受信目录、intake manifest、独立复核和 preflight 的 GitHub Actions 手动 workflow，保存完整 artifact 链。
3. 在审查通过后将 preflight、intake、签名和复核参数设置为生产 required check，并对失败/过期/撤销路径做一次演练。

## 2026-10-05 第 70 阶段：跨 artifact release bundle 复核与发布门禁闭环

### 已实施

- 新增 `scripts/verify_release_bundle.py`，定义 `release-evidence-bundle-verification-v1`。它同时消费 readiness、客户 preflight、intake manifest、证据封套、可选受信签名目录和独立复核回执，校验目标环境、时效、各类 hash、manifest/envelope 绑定、信任目录锚点和复核回执绑定关系。
- bundle 报告只输出安全摘要和 artifact hash，不携带客户 payload、凭据、签名公钥或文件系统路径；严格模式在任一输入缺失、过期、篡改或状态不一致时返回非零。
- `pilot_release_gate.py` 增加 `--bundle-verification` 和 `--require-bundle-verification`，复核 bundle 自身 `verification_hash`、目标、通过状态以及 readiness canonical hash 与当前报告一致；同时修复独立复核失败后仍保留 `passed=True` 的门禁逻辑。
- GitHub Actions 手动发布增加 bundle 复核输入和步骤。要求 bundle 时会先生成带输出文件的 customer preflight，再运行 bundle 严格复核、上传 30 天 artifact，最后由 release gate 二次校验；普通 push/PR 和未勾选的手动检查仍不强制客户 bundle。
- README 增加 bundle 生成、严格复核和门禁命令，并明确 bundle 不会代替真实数据库、OIDC、备份恢复探针。

### 验证与边界

- 新增 bundle 专项覆盖成功、readiness/preflight 哈希篡改、intake manifest 与 envelope hash 不一致、readiness intake hash 不一致、生产缺信任目录/独立复核、回执绑定错误和报告过期；专项结果 `22 passed`（含 gate/CI 契约）。
- Python `compileall`、`git diff --check` 和 GitHub Actions YAML 解析通过；本阶段未写入正式 `data/platform.db`，未生成伪造 OIDC、PostgreSQL、KMS、备份恢复或 GitHub 远端通过证据。
- bundle 只能证明本地 artifact 之间的完整性和批次一致性，不能把 `passed` 推断为客户环境已执行；生产 bundle 仍需真实受信目录、客户 evidence、独立复核回执和 preflight。

### 整体方向反思

- 本阶段解决了成熟交付中常见的“每个报告单独通过但并非同一发布批次”问题，把指标/模型/规则平台的发布治理提升为跨 artifact 的可审计对象，方向仍围绕企业评级、授信和规则引擎的专业化交付能力。
- bundle 复核保持在发布治理层，不把外部证据复制进业务数据库，也不把本地路径或 payload 暴露给运营前端；与前面的封套、信任目录、intake、preflight 和四眼复核职责边界一致。
- 当前本地可自动化的链路已闭合；继续堆叠模拟报告的收益有限，下一步应转向客户隔离环境、真实 KMS/OIDC/PostgreSQL/备份介质和 GitHub required check 的一次端到端验收。

### 下一阶段入口

1. 在授权客户隔离环境生成真实签名 evidence，运行 intake、preflight、bundle 和 production gate，归档同一批次的全部 artifact。
2. 在 GitHub Actions 手动 workflow 实际执行一次带 bundle 的 pilot gate，确认 artifact 下载、路径参数、保留期和失败摘要与仓库保护规则兼容。
3. 基于真实试点结果补充租户级发布批次归档、回滚演练和容量/并发验收，不再用本地样例替代生产就绪结论。

## 2026-10-05 第 71 阶段：发布批次归档索引与回滚前置边界

### 已实施

- 新增 `scripts/release_bundle_archive.py`，定义 `release-evidence-archive-v1`。它只接受已经通过的 release bundle，并生成 hash-only 归档索引：发布 ID、目标、artifact 文件名、canonical hash、bundle/readiness 绑定和回滚状态。
- 归档索引拒绝 blocked bundle、非法 release ID、符号链接、非 JSON artifact、重复 kind 和不安全文件名；不会复制客户 evidence、payload、凭据或写入正式数据库。
- `pilot_release_gate.py` 增加 `--archive-manifest` 和 `--require-archive-manifest`，校验归档自身 `archive_hash`、目标、artifact 列表、当前 readiness hash 与 bundle verification hash；同时拒绝“status=ready 但仍有 failures”的伪造归档。
- GitHub Actions 手动发布增加 `require_archive_manifest`、`release_archive_id` 和归档步骤。开启后先生成 bundle，再生成归档索引、上传 30 天 artifact，最后由 gate 二次校验；归档不启用时不改变普通研发流。
- README 补充归档命令和回滚边界，明确索引不会自动回滚模型、规则或数据库，正式回滚仍须引用上一通过版本并重新独立复核。

### 验证与边界

- 新增归档专项覆盖成功绑定、hash-only 输出、blocked bundle、归档 hash 篡改和不安全文件名；bundle/gate/CI 契约专项合计 `25 passed`。
- Python `compileall`、`git diff --check` 和 workflow YAML 解析继续通过；本阶段没有写入正式 `data/platform.db`，没有生成或声称真实客户依赖、KMS、备份恢复或远程 CI 通过证据。
- 归档是可追溯索引，不是备份介质本身；artifact 保留、受控存储、跨区域复制和真实回滚演练仍需客户/运维环境完成。

### 整体方向反思

- 本阶段把 bundle 从一次性门禁结果推进为可归档、可核对的发布批次对象，补上成熟风控平台在模型/规则发布后审计、交接和回滚准备中的运维缺口，没有把状态写入指标或授信业务表。
- 归档层仍严格消费前置证据，不把 hash-only 索引包装成真实备份或生产批准；这保持了证据治理、业务运行和客户环境验收三层边界。
- 本地自动化能力已覆盖生成、摄取、签名、信任目录、preflight、bundle、独立复核、归档和门禁。下一步最有价值的工作是拿真实客户环境验证这些边界，而不是继续增加模拟 ready 数据。

### 下一阶段入口

1. 在授权客户环境执行一次完整 production bundle + archive，验证受控对象存储中的下载、保留期和权限审计。
2. 用上一通过版本做一次只读回滚演练，确认模型/规则/数据库迁移的回滚顺序和审批责任，不直接修改正式库。
3. 在真实试点数据上开展容量、并发、延迟和失败重试验收，形成面向客户路演的可量化 SLO/SLA 证据。

## 2026-10-05 第 72 阶段：GitHub Actions 手动发布链路真实可执行性审计

### 已实施

- 审计发现 `pilot-readiness`、手动 `pilot-release-gate` 和 `container-build` runner 原先只配置 Python，没有安装执行 `pilot_readiness`、`customer_pilot_preflight`、`verify_release_bundle`、`release_bundle_archive` 和 `evidence_envelope` 所需的 SQLAlchemy、cryptography、psycopg 等运行依赖；本阶段为这些 job 增加 `setup-python` pip cache 和 `requirements.txt` 安装步骤。
- 保留后端回归/ PostgreSQL job 的 `requirements-dev.txt` 安装，避免把测试依赖混入客户发布 job；所有执行发布证据脚本的 job 现在都有明确的依赖来源和缓存依赖文件。
- 修正工作流条件：开启 `require_archive_manifest` 时自动触发客户 preflight、bundle 复核和 bundle artifact 下载，并在最终 gate 中强制 `--require-bundle-verification`，防止只生成归档却没有上游 bundle。
- CI 契约测试增加依赖安装、bundle/archive 输入和条件联动断言；README、归档边界和本阶段记录保持一致。

### 验证与边界

- 发布证据链、归档、门禁和 CI 契约专项：`25 passed`；后端全量回归：`711 passed, 1 skipped, 148 subtests passed`。
- 前端类型检查、单测 `8 passed`、生产构建通过；Python `compileall`、`git diff --check` 和 workflow YAML 解析通过。
- 本地只能证明 workflow 文本和脚本依赖关系正确，不能代替 GitHub runner 实际拉取依赖、Docker、客户网络、OIDC、PostgreSQL 或 KMS；远程 workflow 尚未运行，因此没有宣称真实 CI artifact 通过。

### 整体方向反思

- 本阶段修复的是“远程执行环境与本地开发环境不一致”的交付级问题。对客户试点而言，证据链必须能够在干净 runner 上复现，单纯本地测试通过并不足以支撑 release gate。
- 依赖安装按 job 职责分层，客户 gate 只安装 runtime 依赖，测试 job 才安装 dev 依赖；没有把客户凭据写入依赖或 artifact，也没有改变业务数据库边界。
- 现有本地自动化链路已具备可复制执行条件；下一步仍需要真正运行一次 GitHub Actions 手动 workflow，并在授权客户环境完成真实依赖验收，才能把“可执行”升级为“已验收”。

### 下一阶段入口

1. 在仓库远程运行一次 `enforce_release_gate=true`、`require_bundle_verification=true` 的 pilot workflow，确认干净 runner 的依赖安装、artifact 下载和路径参数。
2. 在客户隔离环境提供真实 PostgreSQL/OIDC/KMS/备份证据，执行 preflight、bundle、archive 和 production gate。
3. 依据真实运行耗时和失败记录补充 job 超时、重试、artifact 归档权限和容量 SLO，不以本地模拟结果替代外部验收。

## 2026-10-05 第 73 阶段：bundle/archive 时效与统一门禁时钟

### 已实施

- `pilot_release_gate.py` 为 bundle 和 archive 增加 `generated_at` 校验：缺失、无时区、未来超过 5 分钟或超过默认 7 天有效期均阻断。
- gate 在一次执行中固定 UTC 当前时间，并将相同时间和 `max_age_hours` 传给 readiness、bundle、archive 校验，避免跨秒执行造成不一致，也避免旧 bundle 重新挂载到新 readiness。
- `release_bundle_archive.build_archive_manifest` 支持显式 `now`，生产默认使用真实当前时间，测试/受控重放可固定时钟；归档生成时会先用同一时钟验证 bundle。
- 新增过期 bundle、过期 archive 和未来时间回归测试，覆盖门禁而非只覆盖报告生成器。

### 验证与边界

- bundle/archive/gate 专项：`25 passed`；此前后端全量 `711 passed, 1 skipped, 148 subtests passed` 仍为当前代码基线。
- Python `compileall`、`git diff --check`、前端标准检查和 workflow YAML 解析通过；未执行真实客户网络、数据库、KMS、备份介质或远程 GitHub workflow。
- 时效校验只证明 artifact 新鲜度，不能证明证据内容真实或外部操作已执行；生产仍须真实客户签名、隔离环境探针和人工复核。

### 整体方向反思

- 本阶段补齐了发布治理中常被忽略的“新鲜度”维度：完整性 hash 解决内容是否变更，时效解决内容是否仍代表当前环境，两者共同构成可审计门禁。
- 统一时钟和可控重放没有引入第二套状态源，也没有改变指标、模型、规则和授信业务表；治理 artifact 仍保持文件化、只读和可替换。
- 本地发布证据链已达到可交付自动化的主要边界，剩余不确定性来自真实客户环境和远程执行，而不是继续堆叠本地样例。

### 下一阶段入口

1. 在远程 GitHub runner 执行带 bundle/archive 的手动 workflow，确认时效窗口和 artifact 保留策略。
2. 在客户隔离环境完成真实 OIDC/数据库/备份证据摄取，并让签名、preflight、bundle、archive 和 production gate 使用同一 UTC 批次时间。
3. 对过期、撤销、回滚和重试路径进行授权演练，形成客户交付手册中的故障处置证据。

## 2026-10-05 第 74 阶段：OIDC discovery 与 JWKS 配置绑定

### 已实施

- 修复 `scripts/customer_pilot_preflight.py` 的 OIDC discovery 校验缺口：除了 issuer、HTTPS 和存在性，现在强制 discovery 返回的 `jwks_uri` 与部署配置 `OIDC_JWKS_URL` 完全一致（忽略末尾斜杠差异）。
- 保持 discovery 正文不落盘、不进入报告；失败摘要只返回 issuer host 和 HTTP 状态，不泄露完整 URL、token、cookie 或 client secret。
- 新增 metadata JWKS 端点偏离配置的回归测试，并同步更新生产基线说明。

### 验证与边界

- OIDC preflight、启动配置和安全专项：`25 passed, 44 subtests passed`。
- 本阶段没有访问真实 IdP，也没有把示例 discovery 响应当成客户通过证据；真实 PKCE、refresh、logout、角色矩阵和租户隔离仍须由客户环境生成结构化 envelope。
- Python/前端/工作流基线沿用第 73 阶段已验证结果；正式数据库未写入。

### 整体方向反思

- 该校验把“能访问某个 HTTPS JWKS”收紧为“访问的就是部署声明的 JWKS”，减少错误租户、错误 realm 或代理配置造成的假通过，直接提升客户试点可用性和安全可信度。
- preflight 仍只做只读 discovery，不替代真实登录和 token 验证；外部行为证据继续由 OIDC evidence schema 和独立复核承担，职责边界未改变。

### 下一阶段入口

1. 在授权 IdP 环境运行 discovery 探针，确认实际 canonical URL 与配置规范化规则一致。
2. 用真实 OIDC e2e envelope 验证 PKCE、refresh、logout、角色和跨租户拒绝，并接入同一 bundle/archive 批次。
3. 继续审计数据库只读探针和备份证据的环境绑定，避免只校验“可连接”而没有校验“连接到正确租户/实例”。

## 2026-10-05 第 75 阶段：PostgreSQL 只读身份探针与实例绑定

### 已实施

- `customer_pilot_preflight.py` 的数据库探针从单一 `SELECT 1` 扩展为 `SELECT 1` + `current_database()`/`current_schema()` 只读身份检查；不会迁移、建表、stamp 或写入业务数据。
- 生产目标要求配置 `DATABASE_EXPECTED_HOST` 和 `DATABASE_EXPECTED_NAME`，可选配置 `DATABASE_EXPECTED_SCHEMA`；URL host、数据库名称和 schema 任一与期望值不一致都会阻断。pilot 仍允许不绑定身份，但报告明确 `identity_pinned=false`。
- GitHub Actions 手动 preflight 从 `PILOT_DATABASE_HOST`、`PILOT_DATABASE_NAME`、`PILOT_DATABASE_SCHEMA` variables 注入期望值；README 补充配置和只读操作说明。
- 新增生产身份锚点缺失、正确身份通过和错误数据库名称阻断测试。

### 验证与边界

- preflight、安全配置和数据库探针专项：`10 passed`；全量回归在本阶段改动前后均保持通过，当前基线将随最终回归更新。
- 身份结果只用于比较和最小状态摘要，不输出 DATABASE_URL、用户名、密码或完整客户端点；没有连接真实客户数据库。
- 当前探针证明的是连接实例/数据库身份，不证明 schema 业务数据完整性、备份可恢复性或租户业务授权；这些仍由 schema gate、备份 envelope 和业务回归负责。

### 整体方向反思

- 该阶段把“网络连通性”推进为“连通到明确声明的目标实例”，降低多租户、错环境或错误 secret 引用导致的假通过风险，直接服务授信平台的客户交付可信度。
- 期望值通过 CI variables 注入而非硬编码进仓库；数据库探针继续保持只读，发布治理没有侵入业务数据库状态。

### 下一阶段入口

1. 在客户环境确认 host/name/schema 规范化约定，运行真实身份探针并将结果绑定到同一 release bundle。
2. 对备份恢复证据增加目标实例/迁移头/业务 smoke 的环境绑定校验，防止“恢复成功但恢复到错误库”。
3. 远程 GitHub workflow 运行一次 production preflight，验证身份 variables、secret URL 和失败摘要不会泄露敏感信息。

## 2026-10-05 第 76 阶段：备份恢复证据目标实例绑定

### 已实施

- backup evidence schema 增加脱敏 `restore_target`：`host`、`database`、`schema`。缺失或为空时，客户证据校验和 intake 均拒绝，不再只凭“restore_completed=passed”接受结果。
- `intake_customer_evidence` 在 manifest entry 中保存 restore target 的 canonical SHA-256，不保存目标值本身；`validate_intake_manifest` 支持使用客户环境期望 hash 做一致性校验。
- production preflight 读取 `BACKUP_EXPECTED_TARGET_HOST/NAME/SCHEMA`，要求三项同时配置并将其与 manifest hash 比对；目标实例、数据库或 schema 不一致时阻断。pilot 可不配置，但状态会反映未绑定身份。
- 更新备份证据模板、README、GitHub Actions variables 和测试 fixture，保持生产 artifact 不暴露连接串、密码、token 或业务明细。
- `.env.example` 增加数据库和备份恢复目标身份锚点占位变量，并明确这些是非敏感 CI variables，`DATABASE_URL` 仍必须来自 secret manager。

### 验证与边界

- OIDC、数据库身份、backup schema、intake 和 preflight 专项：`21 passed`；数据库只读探针仍只执行 `SELECT 1` 和身份查询，不迁移、不写库。
- 本阶段尚未连接真实客户数据库或备份介质；restore target hash 只能证明客户提交的脱敏目标与期望配置一致，不能证明备份恢复操作本身真实发生。
- 正式数据库未写入，Git 未提交/推送；全量后端和前端基线将在本阶段最终回归后更新。

### 整体方向反思

- 本阶段把备份证据从“操作结果声明”推进为“操作结果 + 目标环境绑定”，与 OIDC issuer/JWKS 和 PostgreSQL 实例身份校验形成一致的外部依赖验收口径。
- 目标值只在客户受控环境内用于比对，manifest 和运营摘要只携带 hash，兼顾审计可追溯与敏感信息最小暴露。

### 下一阶段入口

1. 在授权客户环境生成带 restore target 的真实备份/恢复 envelope，并验证目标实例 hash 与 preflight variables 一致。
2. 将真实备份恢复证据与同批次 OIDC、数据库身份、bundle/archive 和独立复核回执归档。
3. 对错误实例、错误 schema、恢复后迁移头漂移和业务 smoke 失败做阻断演练。

## 2026-10-05 第 77 阶段：backup target hash 语义完整性校验

### 已实施

- `validate_intake_manifest` 不再只相信 manifest entry 中声明的 `target_identity_hash`；对每个 accepted backup envelope 重新从 `payload.restore_target` 计算 canonical hash，并同时校验 envelope hash、entry hash 和客户环境期望 hash。
- 即使攻击者同时修改 manifest entry 和 manifest 自身哈希，只要 envelope payload 未同步修改，intake 也会以“与 envelope payload 不一致”阻断；若同步修改 envelope，则 envelope canonical hash 与 entry 绑定会继续阻断。
- 新增 manifest 语义篡改测试，覆盖错误 hash + 重算 manifest hash的路径；现有生产目标身份锚点和敏感字段边界保持不变。

### 验证与边界

- intake、backup schema、preflight 专项：`22 passed`；全量后端基线在第 76 阶段为 `720 passed, 1 skipped, 148 subtests passed`，本阶段仅增加校验和测试，最终回归待完成。
- 校验只在本地内存读取 envelope payload 计算 hash，不把 restore target 值写入 manifest、运营接口或新的持久化表。
- 该机制证明提交 artifact 内部的一致性，不证明客户确实执行了恢复；真实备份介质、恢复日志和独立复核仍是外部验收责任。

### 整体方向反思

- 本阶段补齐了证据链中“声明值不能自证”的问题：目标 hash 必须由被绑定的 envelope 内容重算，避免只保护 manifest 外壳而不保护语义。
- 这与 readiness payload hash、bundle verification hash、archive hash 和签名目录 hash 形成逐层绑定，继续沿着成熟风控平台的不可变证据方向推进。

### 下一阶段入口

1. 对 backup `migration_head_verified` 和 `decision_smoke` 增加可脱敏运行引用/版本绑定，验证恢复后的业务验证不是空声明。
2. 在客户环境演练错误实例、错误 schema、payload/manifest 双重篡改和签名撤销路径。
3. 运行最终全量回归并更新生产基线，随后将真实外部 workflow 执行列为唯一未完成的验收项。

## 2026-10-05 第 78 阶段：readiness 入口统一 backup restore_target 结构校验

### 已实施

- `pilot_readiness._status_for` 现在对直接挂载的 backup envelope 也校验 `restore_target.host/database/schema` 三字段，而不是只检查字段存在；通过 intake 和直接进入 readiness 的证据采用同一结构口径。
- 新增 malformed restore target readiness 测试，覆盖绕过 intake 直接挂载不完整 payload 的路径。
- 保持上一阶段的 manifest/envelope hash 语义绑定和生产 preflight 目标 hash 校验不变。

### 验证与边界

- readiness、intake、bundle 专项：`30 passed`；本阶段只增加结构校验和测试，没有修改数据库 schema 或业务表。
- 全量后端最新已验证基线为第 77 阶段 `721 passed, 1 skipped, 148 subtests passed`；前端、compileall、diff check、workflow YAML 基线保持通过。
- 仍未生成真实客户恢复通过证据，结构合法不等于恢复操作真实完成。

### 整体方向反思

- 证据链的每个消费入口现在都执行同样的最低结构约束，减少“intake 严格、readiness 直挂宽松”造成的策略旁路，符合专业发布治理的一致性要求。

### 下一阶段入口

1. 在真实客户环境执行最终 OIDC/数据库/备份闭环并归档 bundle/archive。
2. 对 migration head 和 decision smoke 增加脱敏引用绑定，继续降低备份结果的空声明风险。
3. 远程 workflow 验证通过后，把实际失败/过期/错误目标路径纳入客户交付演练记录。

## 2026-10-05 第 79 阶段：备份恢复 observation 版本与 smoke 引用绑定

### 已实施

- backup evidence 增加脱敏 `restore_observation`，要求 `migration_head` 和 `decision_smoke_reference` 均非空；validate、readiness 和 intake 三层统一校验。
- intake manifest 保存 observation canonical hash，并从 envelope payload 重算；生产 preflight 通过 `BACKUP_EXPECTED_MIGRATION_HEAD` 校验恢复证据对应期望迁移版本。
- 更新备份模板、`.env.example`、GitHub Actions variables、README 和所有测试 fixture；不保存 smoke 正文、业务明细、连接串或凭据。
- 新增缺失 observation、错误 migration head、manifest 语义篡改和 readiness 直接挂载 malformed observation 测试。

### 验证与边界

- backup schema、intake、readiness、preflight、bundle 专项：`45 passed`；本阶段最终全量回归待完成。
- observation reference 只证明客户提交了可追溯引用和期望版本匹配，不证明引用对应的日志/业务 smoke 真实存在；真实环境仍需独立复核和受控归档。

### 整体方向反思

- 本阶段把“恢复成功”进一步拆成目标身份、迁移版本和业务 smoke 三个可核对维度，减少备份恢复证据的空泛声明，直接服务授信平台的灾备和发布可信度。

### 下一阶段入口

1. 在客户隔离环境将 migration head、smoke run 和备份介质校验结果生成真实签名 envelope。
2. 运行同一批次的 OIDC、数据库身份、backup、bundle、archive 和独立复核 gate。
3. 对错误迁移头、错误 smoke reference、备份校验和失败执行阻断演练。

## 2026-10-05 第 80 阶段：backup 脱敏字段值级安全边界

### 已实施

- `restore_target` 和 `restore_observation` 的字段从“非空字符串”收紧为长度受限的 opaque reference，只允许字母、数字、点、下划线、冒号和连字符；URL、连接串、账号密码、路径和超长日志内容会被拒绝。
- validate、readiness、intake 三个入口采用一致的值级格式校验，避免绕过 intake 直接挂载 malformed/敏感 backup envelope。
- 新增 URL、超长 reference、readiness 直挂 unsafe value 测试；合法 migration head、目标 host/name/schema 和 smoke reference 不受影响。

### 验证与边界

- backup validate/readiness/intake 专项：`29 passed`；最终全量回归待完成。
- 该校验是敏感信息防泄露边界，不替代 secret scanner、客户 KMS 或真实备份恢复；所有真实操作仍需在客户隔离环境产生签名 envelope。

### 整体方向反思

- 本阶段将证据安全从 key 名扫描推进到 value 约束，降低客户误把连接串或日志 URL 填入脱敏字段的风险，避免发布 artifact 成为新的泄露渠道。
- 规则保持简单、可解释且跨入口一致，没有把 opaque reference 写入业务数据库或运营前端。

### 下一阶段入口

1. 完成最终全量回归，确认值级约束不破坏既有 evidence fixture。
2. 在客户环境执行带安全 reference 的真实 backup/OIDC evidence 摄取和 bundle gate。
3. 将 evidence payload schema、敏感字段策略和客户填写示例纳入交付手册培训材料。

## 2026-10-05 第 81 阶段：客户试点 release assembly 统一组装入口

### 已实施

- 新增 `scripts/customer_pilot_release.py`，以 `customer-pilot-release-assembly-v1` 统一组装 readiness、preflight、客户 evidence intake、受信目录和独立复核回执，复用既有 bundle/archive 校验逻辑。
- 支持一次命令生成 release bundle，并可选生成 hash-only archive；`--require-archive` 可把归档设为显式发布条件。
- bundle 未通过时只落地 blocked bundle，不生成成功 archive；缺少 `release_id` 或 archive output 时明确阻断。
- bundle/archive 均采用不可覆盖写入，拒绝覆盖已有 artifact；重复 `KIND=PATH` archive artifact 在 CLI 入口即拒绝。
- summary 仅返回状态、失败摘要和 hash，不返回本地路径、客户 payload、凭据或原始证据正文。
- README 增加统一组装命令和外部操作边界说明，专项测试覆盖成功路径、阻断路径、参数缺失、不可覆盖、脱敏和重复 kind。

### 验证与边界

- release assembly、bundle、archive、release gate、CI 契约专项：`33 passed`。
- 本阶段仍未执行真实数据库、OIDC、备份恢复、KMS 或远程 GitHub Actions；组装入口只证明已有 artifact 能够按一致参数复核和归档，不把本地 fixture 伪装成客户环境验收。
- 输出不可覆盖保护只针对本入口生成的 JSON artifact；正式发布存储仍需使用受保护、具备访问控制和保留策略的客户存储。

### 整体方向反思

- 本阶段把客户交付流程从“多个脚本手工拼接”收敛为一个可重复入口，降低了报告、bundle、archive 之间参数错配和漏归档的操作风险，同时没有把业务执行逻辑塞进治理工具。
- 该能力仍保持证据驱动边界：它不会替代 OIDC/数据库/备份真实探针，也不会因为组装成功就宣称 production ready。对外路演时应把它定位为“可审计发布包生成与门禁自动化”，并展示 blocked/过期/篡改的可解释结果。
- 下一步价值应来自客户环境的真实闭环和发布运维演练，而不是继续增加本地演示数据或绕过外部依赖。

### 下一阶段入口

1. 在隔离客户环境运行 assembly + strict gate，确认真实 OIDC、PostgreSQL、备份和签名证据可以一次性归档。
2. 在远程 GitHub runner 执行带 bundle/archive 的手动 workflow，验证 artifact 下载、路径和时效策略。
3. 补充发布包保留、撤销、回滚引用和失败重试的客户交付 runbook，并将演练结果作为下一批 evidence artifact。

## 2026-10-05 第 82 阶段：GitHub Actions 统一使用 release assembly

### 已实施

- 手动 `Platform Quality` workflow 在要求 bundle 或 archive 时改用 `scripts.customer_pilot_release`，统一生成 release bundle 和可选 archive；普通 push/PR 不触发该发布组装步骤。
- 保留原有 preflight、artifact 下载、30 天 retention 和最终 `pilot_release_gate` 二次校验；只替换 bundle/archive 的编排入口，不改变 gate 的独立校验逻辑。
- workflow 会将 release target、信任目录、复核回执、客户 intake manifest 和 archive artifact 参数传入同一 assembly 命令；archive 要求自动隐含 bundle 组装。
- CI 契约测试增加 assembly 接入和旧的直接 bundle/archive 命令不再作为 workflow 编排入口的断言；YAML 解析继续作为静态门禁。

### 验证与边界

- assembly、workflow 契约专项：`8 passed`；workflow YAML 解析通过，`git diff --check` 通过。
- 远程 GitHub runner 尚未实际运行；本地只能证明 workflow 文本、参数联动和脚本依赖关系，不能证明 GitHub artifact 下载、客户网络探针或 secrets/variables 配置真实可用。
- assembly 仍不执行数据库迁移、OIDC 登录、备份恢复、KMS 签发或业务写入；生产通过必须依赖客户受控环境真实生成的证据。

### 整体方向反思

- 本阶段消除了本地与 CI 在发布包编排上的两套路径，使路演和客户交付可以展示同一个可复制命令在开发机、隔离 runner 和受控发布流程中复用。
- 保留 gate 的独立复核和 hash 绑定，避免把“workflow 执行成功”误认为“业务发布获批”；CI 只负责生成和传递证据，授权仍由发布门禁和人工复核决定。
- 当前主要剩余风险已从代码拼接转为外部运行条件：远程 runner 权限、artifact retention、客户网络、OIDC、PostgreSQL、备份和密钥托管，需要真实演练数据闭环。

### 下一阶段入口

1. 运行一次真实手动 workflow（pilot、bundle、archive、独立复核）并保存 run URL、artifact 名称和失败重试记录。
2. 在客户隔离环境完成 production 目标的真实 OIDC/PostgreSQL/backup evidence 摄取，使用 assembly + strict gate 归档。
3. 基于演练结果补充 retention、撤销、回滚引用和重试 runbook；在没有外部证据前不把本地通过结果标记为 production ready。

## 2026-10-05 第 83 阶段：客户试点发布 Runbook

### 已实施

- 新增 `docs/customer-pilot-release-runbook.md`，将客户试点从 evidence 摄取、readiness/preflight、独立复核、assembly、最终 gate 到归档交付串成可执行流程。
- 明确客户执行人、平台交付人、独立复核人和审批人的职责边界，避免把 CI 通过、脚本成功和生产授权混为一谈。
- 增加 evidence/schema/sensitive field、preflight blocked、hash mismatch、过期、复核拒绝和不可覆盖等失败处置表。
- 增加 retention、撤销、回滚引用和验收记录模板，明确 release archive 只提供 hash-only 索引，不自动改变模型、规则或数据库状态。

### 验证与边界

- Runbook 中的命令均对应现有脚本和 README 参数；代码回归基线保持 `733 passed, 1 skipped, 148 subtests passed`，前端 `8 passed`，类型检查、生产构建、compileall、workflow YAML 解析和 `git diff --check` 均通过。
- Runbook 是交付操作规范，不构造客户执行结果；真实 OIDC、PostgreSQL、备份恢复、KMS、对象存储 retention 和远程 workflow 仍未在本地执行。
- 示例中的 `pilot` 和占位 release ID 不能直接当作 production artifact；生产必须替换为客户真实环境、真实 commit 和受保护存储。

### 整体方向反思

- 到本阶段，平台已从“有治理脚本”推进到“有可复用组装入口、CI 编排和客户交付方法”，更接近可路演、可试点、可审计的产品化形态。
- 继续增加本地模拟数据的边际收益已经很低；下一阶段的核心不是再堆页面，而是完成一次真实外部闭环并把运行证据反馈到产品的状态、告警和运营视图。
- 所有文档和脚本都保留明确边界：本地/CI 通过不等于 production ready，外部执行与授权责任必须由客户受控流程承担。

### 下一阶段入口

1. 由客户授权人安排一次真实 pilot workflow，留存 run URL、artifact retention 和失败重试记录。
2. 以真实客户 evidence 跑 production preflight、assembly、独立复核和 gate，验证目标身份与 migration head 绑定。
3. 根据真实演练补齐运营看板中的发布批次、失败原因、证据新鲜度、撤销状态和回滚引用，形成面向路演的端到端交付证据。

## 2026-10-05 第 84 阶段：readiness 原文路径脱敏

### 已实施

- `scripts/pilot_readiness.py` 不再把执行机绝对 `evidence_dir` 或证据文件绝对路径写入 readiness JSON；报告只保留固定 `evidence-dir` scope 和逻辑文件名。
- 保留内部按真实路径读取和校验证据的行为，未改变 envelope、intake manifest、签名、hash 或发布 gate 的语义。
- 新增路径泄露回归测试，验证 readiness artifact 不包含临时目录路径；运营 API 原有的 payload、公钥和路径投影脱敏继续生效。
- README 补充 readiness 原文的路径安全边界，避免客户把 CI artifact 误当作可包含执行机信息的调试日志。

### 验证与边界

- readiness、release-readiness API、bundle、assembly 专项：`38 passed`。
- 本阶段只修复 artifact 输出安全，不代表客户对象存储、日志系统或 GitHub artifact 已完成访问控制配置；这些仍需远程/客户环境验收。
- readiness 仍会保存 evidence 的逻辑文件名、来源、commit 和时间，用于审计绑定；原始 payload、连接串、token、公钥正文和本地路径不进入报告。

### 整体方向反思

- 证据驱动发布不仅要保证 hash 和状态正确，也要保证发布 artifact 本身不会成为环境信息泄露渠道。此次修复把“运营 API 脱敏”推进到“源报告即安全”，减少下载 artifact 后绕过 API 的风险。
- 该改动保持了发布链的可复核性：逻辑文件名足以定位证据类型，真实文件路径仍只存在于执行进程内，不参与业务决策或 hash 语义。
- 当前剩余高价值工作仍是外部闭环和运营状态反馈，而不是继续在本地报告中添加更多环境细节。

### 下一阶段入口

1. 运行一次远程 workflow，确认上传的 readiness artifact 中没有 runner 工作目录、客户挂载路径或敏感调试信息。
2. 在客户环境验证 OIDC、PostgreSQL、备份恢复 evidence 的实际留存权限和 retention policy。
3. 将真实发布批次的 artifact hash、过期/撤销状态和回滚引用反馈到运营看板，形成端到端可观测性。

## 2026-10-05 第 85 阶段：发布 artifact 安全契约扫描

### 已实施

- 新增 `scripts/verify_release_artifact_safety.py`，对 readiness、preflight、bundle、archive 等 JSON artifact 递归检查明显绝对路径和敏感字段键（token、secret、password、private key、cookie、authorization、连接串等）。
- 扫描结果只返回 artifact label、状态和失败位置，不回显原始值或文件系统路径；无法读取、非 JSON、符号链接和重复 kind 均按阻断处理。
- GitHub Actions 在上传 readiness 以及发布 bundle/archive 前执行安全契约扫描；只要要求 bundle/archive，安全扫描会覆盖同一批次全部发布 artifact。
- 新增安全扫描专项测试，覆盖正常 artifact、绝对路径、敏感键、非法 JSON、重复 kind 和输出脱敏。

### 验证与边界

- artifact safety、workflow 契约、readiness、assembly 专项：`28 passed`；compileall、workflow YAML 解析和 `git diff --check` 通过。
- 扫描只识别明确键名和绝对路径模式，不能替代客户 DLP、secret scanner、KMS、对象存储权限或人工安全审计；未知业务字段中的敏感内容仍需客户安全流程负责。
- 本阶段没有访问真实客户数据、远程 GitHub runner 或生产 artifact 存储，不把本地扫描通过写成外部安全验收通过。

### 整体方向反思

- 发布链路现在同时具备内容 hash、结构/语义校验、时效校验、目标环境绑定和交付物安全扫描，减少“门禁通过但 artifact 泄露环境信息”的盲区。
- 安全扫描作为独立 CLI 接入 workflow，不改变 readiness/bundle/archive 的业务语义；扫描失败会阻断上传/发布，但不会篡改或自动修复 artifact。
- 当前最关键的验证仍是远程 runner 和客户环境实际留存权限，后续应以真实 artifact 运行记录校准扫描规则，避免本地规则与生产配置脱节。

### 下一阶段入口

1. 在真实 GitHub Actions runner 运行安全扫描，检查上传 artifact 内容和 retention 权限。
2. 在客户隔离环境对 OIDC、PostgreSQL、backup evidence 及其引用执行同一安全契约，确认脱敏策略不影响审计定位。
3. 将 artifact safety 结果、失败原因和整改记录纳入发布运营看板与客户验收包。

## 2026-10-05 第 86 阶段：发布批次 commit 一致性锚定

### 已实施

- `validate_intake_manifest` 现在校验 manifest 的 `source`、`commit_sha` 与每个 accepted envelope 的 provenance 一致，防止只重算 manifest hash 就把不同来源或不同提交的证据拼接进同一批次。
- `pilot_readiness` 新增可选 `--expected-commit-sha`；提供后，CI evidence、客户 envelope 和 intake manifest 必须全部匹配期望测试提交，并将该锚点写入报告。
- GitHub Actions readiness job 自动传入当前 `GITHUB_SHA`；混合 commit 的 evidence 会在 readiness 阶段阻断，而不是等到发布后才发现版本不一致。
- 新增 provenance commit 篡改和 expected commit mismatch 回归测试，并同步更新 README 和阶段说明。

### 验证与边界

- intake、readiness、preflight、bundle 专项：`47 passed`；compileall 和 `git diff --check` 通过。
- commit 一致性只证明 artifact 声明和封套 provenance 属于同一 tested commit，不证明该 commit 已在客户环境真实部署；部署版本仍需客户数据库 migration、容器镜像和变更审批证据。
- 未设置 `--expected-commit-sha` 的本地兼容路径仍保留，但生产/CI 发布流程应始终提供显式 commit 锚点。

### 整体方向反思

- 证据链现在不仅绑定内容 hash 和生成时间，也绑定代码版本，避免“不同版本分别通过、组合后却被误判为同一发布批次”的供应链风险。
- 将 commit 锚点放在 readiness 生成阶段，能在最早且最接近 evidence 的位置失败；bundle/archive/gate 继续复核 readiness hash，不需要重复解析客户 payload。
- 该改动没有伪造部署版本或自动推断客户环境状态，保持了“可验证声明”和“真实外部验收”之间的边界。

### 下一阶段入口

1. 在真实 GitHub Actions runner 验证 `GITHUB_SHA` 与上传 artifact 的 provenance/manifest 一致性。
2. 在客户环境把部署镜像 digest、Alembic migration head 和 evidence commit 一起纳入受控验收记录。
3. 将 commit mismatch、部署漂移和证据过期状态反馈到发布运营看板与回滚 runbook。

## 2026-10-05 第 87 阶段：PostgreSQL live migration head 只读验收

### 已实施

- `customer_pilot_preflight --probe-database` 在配置 `DATABASE_EXPECTED_MIGRATION_HEAD` 时额外只读查询 `alembic_version.version_num`，并要求 live 数据库 head 与期望值完全一致。
- production `database_config` 现在强制要求数据库 host、database name 和 migration head 三个身份锚点；schema 可按客户部署显式配置。
- GitHub Actions 手动发布接入 `PILOT_DATABASE_MIGRATION_HEAD`，`.env.example`、README 和客户 Runbook 同步说明；探针仍不执行迁移、不写入业务数据。
- 新增 live migration head 通过、错误 head 和缺失配置测试，覆盖数据库身份与版本漂移阻断。

### 验证与边界

- preflight、readiness、intake、workflow 契约专项：`42 passed`；后端全量：`743 passed, 1 skipped, 148 subtests passed`。
- 前端类型检查通过，前端单测 `8 passed`，生产构建通过；compileall、workflow YAML 解析和 `git diff --check` 通过。
- 本地测试使用 mock 连接验证 SQL 和失败逻辑，没有连接真实客户 PostgreSQL；真实网络、权限、数据库 head 和部署镜像仍需客户环境验收。

### 整体方向反思

- 证据链现在可以同时核对“代码 commit、live 数据库 migration head、备份恢复 observation migration head”，更接近授信平台发布时需要的可追溯部署身份。
- 探针仍严格保持只读边界，避免把验收自动化变成隐式迁移器；任何 migration 必须由受保护变更流程执行并生成独立证据。
- 该阶段没有声称数据库真实通过，下一步应在客户隔离环境将 live head、备份 head、镜像 digest 和 release archive 一起演练。

### 下一阶段入口

1. 在真实客户 PostgreSQL 上执行只读身份和 migration head 探针，保留脱敏结果与权限审计。
2. 将部署镜像 digest 纳入 preflight 或独立 evidence envelope，核对 API、前端和数据库来自同一发布批次。
3. 把 live head mismatch、备份 head mismatch 和镜像漂移接入发布运营看板及回滚决策。

## 2026-10-05 第 88 阶段：部署镜像/代码/迁移身份 evidence

### 已实施

- 新增 `deployment-identity-evidence-v1` 模板和 readiness 证据项，production 必须提供镜像 `sha256` digest、tested commit、Alembic migration head 及三项绑定检查。
- GitHub Actions container job 在构建 API 镜像后使用 `docker image inspect` 读取 digest，并从迁移目录读取唯一 Alembic head，生成并封套 `deployment-identity.json`；pilot-readiness job 下载并校验该 artifact。
- readiness 对 deployment identity 执行 digest、commit、migration head 和 checks 结构校验，并继续受 `--expected-commit-sha` 约束。
- deployment identity 在上传前经过 artifact safety 扫描，不保存 registry 凭据、连接串或运行时 secret。
- 新增 production readiness 缺失/通过、错误 digest 和 workflow 接入测试。

### 验证与边界

- readiness、preflight、artifact safety、workflow 契约专项：`39 passed`；后端完整回归：`745 passed, 1 skipped, 148 subtests passed`。
- deployment identity 的本地测试验证 schema 和绑定逻辑，未访问真实 Docker registry、客户镜像、PostgreSQL 或远程 runner；本地通过不等于部署版本真实可信。
- 生产 readiness 现在会因缺少 deployment identity 而保持 incomplete；这是有意的发布门禁收紧，不会影响 pilot 目标的开发回归路径。

### 整体方向反思

- 证据链从“代码 commit + 数据库 head + backup observation”扩展到“实际构建镜像 digest”，开始覆盖供应商风控平台最容易发生漂移的运行时身份。
- 该 evidence 由受保护 CI 生成而非客户手工填写，减少 image tag 可变、镜像重建和迁移版本错配造成的误判；真实客户部署仍需用独立流程证明镜像已被部署并可达。
- readiness 只消费 digest 声明和绑定检查，不执行部署或拉取镜像，保持验收自动化的只读边界。

### 下一阶段入口

1. 在真实 GitHub runner 验证镜像 digest evidence 与上传 artifact 的 provenance、commit 和 migration head 一致。
2. 在客户环境将实际运行镜像 digest 与 CI digest 做只读比对，并将结果封套进客户 preflight 批次。
3. 将镜像漂移、migration head 漂移和 backup observation 不一致纳入运营看板、发布撤销和回滚演练。

## 2026-10-05 第 89 阶段：客户期望部署身份比对

### 已实施

- `customer_pilot_preflight` 新增 deployment identity check：production 必须配置期望的 image digest、commit SHA 和 migration head，并与 readiness 中的 deployment identity 逐项比对。
- GitHub Actions 接入 `PILOT_DEPLOYMENT_IMAGE_DIGEST`、`PILOT_DEPLOYMENT_COMMIT_SHA` 和 `PILOT_DEPLOYMENT_MIGRATION_HEAD`；`.env.example`、README 和客户 Runbook 同步说明。
- readiness 对 deployment identity 保留经过 schema 校验的安全 observed 摘要，preflight 只输出是否 pinned 和漂移字段，不回显敏感路径或原始 payload。
- 新增期望值匹配、镜像 digest 漂移和生产缺失配置测试；pilot 未配置该比对时保持兼容的 not-run 状态。

### 验证与边界

- preflight、readiness、bundle、workflow 契约专项：`47 passed`；compileall、workflow YAML 解析和 `git diff --check` 通过。
- 该检查比对的是客户受控配置与 CI evidence，不是自动探测客户正在运行的容器；真实运行镜像 digest 仍须由客户部署平台或独立运维审计产生观察证据。
- 本阶段没有访问客户网络、Docker registry 或生产服务，不将期望值匹配结果写成真实部署成功。

### 整体方向反思

- 发布证据现在形成“CI 构建身份 → readiness → 客户期望配置 → preflight”链路，image tag、commit、live 数据库和 backup migration head 的漂移会在 gate 前暴露。
- 将期望值放在客户受控变量而非代码默认值中，避免平台替客户猜测真实部署版本；生产责任边界更清晰，也便于客户变更审批和回滚引用。
- 下一步不应继续增加静态声明字段，而应接入一次客户真实运行时观察，并把观察结果作为独立 evidence envelope 绑定到 release archive。

### 下一阶段入口

1. 在客户部署平台生成运行时 image digest/commit/migration head 观察 evidence，并与 CI digest 做只读比对。
2. 在真实 GitHub Actions runner 执行完整 production preflight，验证 variables、artifact 下载和安全扫描联动。
3. 将部署漂移、配置缺失和实际观察不一致纳入运营告警、撤销和回滚 runbook。

## 2026-10-05 第 90 阶段：运行时部署身份只读观察

### 已实施

- API 新增 `/api/v1/health/deployment-identity`，返回 `deployment-runtime-identity-v1` 安全元数据：镜像 digest、release commit、migration head 和逐项检查状态；缺失或漂移时返回 HTTP 503/`blocked`。
- 运行时端点只读取 `RELEASE_IMAGE_DIGEST`、`RELEASE_COMMIT_SHA`、`RELEASE_MIGRATION_HEAD` 和现有数据库 migration head，不执行迁移、部署或业务写入，也不返回连接串、secret 或数据库身份细节。
- `customer_pilot_preflight` 新增显式 `--probe-runtime-identity` 与 `RUNTIME_IDENTITY_URL`，仅允许无凭据 HTTPS GET，并把运行时值与 `DEPLOYMENT_EXPECTED_*` 逐项比对；报告只保留 host、状态和 pinned 摘要，不回显 URL 或响应正文。
- GitHub Actions 增加 `preflight_probe_runtime_identity` 输入和 `PILOT_RUNTIME_IDENTITY_URL` variable；默认关闭，避免尚未暴露客户端点的 pilot 流程被隐式改变。
- `.env.example`、Compose、README、客户 Runbook 和健康/preflight 契约测试同步更新。

### 验证与边界

- 本阶段验证 API 端点在缺失 release metadata、migration head 漂移和全部匹配三种状态下的 HTTP 状态与脱敏响应；验证 HTTPS 探针拒绝 HTTP、未配置期望值和不一致 runtime identity。
- 本地测试不代表真实客户运行时已注入 release metadata，也不代表客户负载均衡、TLS、网络策略或容器 digest 已通过验收；必须在客户隔离环境由部署平台产生实际观察证据。
- 运行时探针保持显式开启，不能仅凭 endpoint 可达就推断 OIDC、备份恢复、业务回归或生产批准已经完成。

### 整体方向反思

- 证据链从“CI 构建身份 → 客户期望配置”推进到“运行实例只读观察 → 期望值比对”，开始覆盖 image tag 漂移、错误容器和数据库版本错配等真实部署风险。
- 端点只暴露可审计的非敏感身份，不把数据库连接、secret provider 或内部路径带入客户报告；探针失败时保留明确阻断原因，符合证据驱动发布目标。
- 下一阶段应把 runtime identity observation 封套成独立 evidence envelope，绑定 release archive，并在客户部署平台真实演练后再接入 production 严格门禁。

## 2026-10-05 第 91 阶段：运行时观察 evidence envelope

### 已实施

- 新增 `scripts/runtime_identity_evidence.py`，通过一次无凭据 HTTPS GET 捕获运行实例身份，生成 `evidence-envelope-v1` 封套和 `deployment-runtime-observation-evidence-v1` payload。
- payload 只保存脱敏 host、镜像 digest、commit、migration head、runtime 状态和三个检查项；URL、query、响应正文、连接串、token 和 secret 不会进入输出。
- 观察失败仍可生成 `blocked` envelope，严格模式返回非零，避免把网络失败或身份漂移伪装成 ready；成功观察可通过 `--archive-artifact runtime-identity=...` 绑定发布归档。
- readiness 新增可选 `runtime_identity_observation` evidence 识别和 schema 校验，当前不设 pilot/production 必需，等待真实客户运行时演练后再收紧门禁。
- 新增 HTTPS、身份匹配、漂移和 schema 识别测试，并同步 README/Runbook。

### 验证与边界

- 本阶段仅验证本地 mock HTTPS 响应、封套结构、blocked 语义和 readiness 校验；没有访问真实客户 endpoint，也没有伪造成功的运行时 observation。
- 可选 evidence 不会自动提升 readiness；只有客户部署平台真实生成的 endpoint 观察、CI digest、live migration head 和独立复核全部一致后，才适合转为 production 必需项。

### 下一阶段入口

1. 在客户隔离环境实际运行 runtime identity observation，并把 envelope 纳入 release archive 的固定 artifact 清单。
2. 将 runtime observation 与 release review receipt 的 batch/hash 绑定，避免独立生成的观察被拼接到其他发布批次。
3. 在真实 runner 和部署平台具备可审计输出后，再评估 production strict gate 是否强制该 evidence。

## 2026-10-05 第 92 阶段：运行时观察接入发布 workflow

### 已实施

- GitHub Actions 手动发布新增 `capture_runtime_identity_evidence` 输入；只有显式勾选时才执行 `scripts.runtime_identity_evidence`，不会默认访问客户网络。
- workflow 通过 `PILOT_RUNTIME_IDENTITY_URL`、部署身份期望 variables 和受保护 signing secret 生成 `runtime-identity-observation.json`，并单独上传 artifact。
- 启用 release archive 时，runtime observation 自动以 `runtime-identity` artifact 纳入 hash-only archive manifest；失败的 strict observation 会阻断该 workflow，不会生成 ready 声明。
- CI contract 测试同步验证输入、捕获步骤、artifact 上传和 archive 绑定字符串。

### 验证与边界

- 本地验证 workflow YAML、契约字符串和 runtime evidence 专项测试；没有在真实 GitHub runner 或客户 URL 上执行该输入，也没有声称客户 runtime observation 已通过。
- 运行时 evidence 仍是可选项，production strict gate 不会因未勾选而自动通过；客户应在 endpoint、TLS、期望身份和独立复核均具备后再启用。

### 下一阶段入口

1. 在真实 runner 演练 capture + archive，确认 signing key、artifact retention 和 archive hash 在同一 run 内一致。
2. 将 runtime observation 的 envelope hash 纳入 review receipt 的批次绑定校验。
3. 依据客户试点的真实失败样本完善运营告警和回滚判定，而不是继续增加静态声明字段。

## 2026-10-05 第 93 阶段：runtime observation 与独立复核绑定

### 已实施

- `release_review_receipt` 支持记录 `runtime_identity_observation_hash`；验证 bundle 时若提供 runtime observation artifact，必须要求回执绑定同一 canonical JSON hash。
- `verify_release_bundle`、`customer_pilot_release` 和 GitHub Actions assembly 接入 `--runtime-identity-observation`，runtime artifact 缺失回执或 hash 不一致会阻断 bundle，不生成成功 archive。
- 未提供 runtime artifact 的既有 pilot/production 流程保持兼容；只有显式捕获并纳入 assembly 时才提升为复核必需项。
- 新增回执 hash binding 测试，并继续保持 archive 只保存文件名和 hash，不复制 observation payload。

### 验证与边界

- 本阶段通过本地 JSON fixture 验证回执绑定、缺失 artifact 绑定和哈希漂移阻断；尚未在真实 GitHub runner 完成 signing key、artifact retention 和 customer endpoint 联合演练。
- 回执 hash 证明的是复核人看到的 artifact 与归档 artifact 相同，不证明其中的 runtime 声明本身来自客户真实部署；来源真实性仍依赖 HTTPS endpoint、部署平台和客户审计权限。

### 下一阶段入口

1. 在真实 runner 执行 capture、review receipt、bundle、archive 的端到端演练。
2. 将 observation 的 `observed_at`、CI workflow run 和客户变更单号作为非敏感批次元数据纳入复核上下文。
3. 收集真实失败样本后决定是否把 runtime observation 提升为 production 必需 evidence。

## 2026-10-05 第 94 阶段：修正 runtime observation 两步复核顺序

### 已实施

- 修正 `verify_receipt` 语义：preflight 默认只校验 readiness 回执，不要求它已经读取 runtime artifact；bundle 在提供 `--runtime-identity-observation` 时才强制回执绑定该 artifact hash。
- 保留严格 bundle 行为：runtime artifact 已提供但 review receipt 缺失、未绑定或 hash 漂移，都会阻断 bundle/archive。
- Runbook 和 README 明确两轮流程：先捕获并固定 observation，再由独立复核人生成带 hash 的 receipt，最后组装 bundle/archive。
- 增加回归测试，确认同一回执在 preflight 兼容路径通过，在严格 bundle 绑定路径按规则阻断或通过。

### 验证与边界

- 本阶段解决的是本地发布流程的时序和验证语义，不代表客户 runtime observation 已真实生成或复核。
- 同一 observation 文件必须保持不可变；若重新捕获导致 `observed_at` 或 payload 改变，必须重新生成 review receipt，不能复用旧 hash。

### 下一阶段入口

1. 将两轮流程包装成可下载/上传的客户试点操作清单，明确 artifact 命名和保留周期。
2. 在真实 runner 验证第一轮 capture artifact 可被第二轮安全下载、复核和重新绑定。
3. 根据真实客户操作反馈，评估是否需要 batch ID 或 workflow run 作为额外绑定字段。

## 2026-10-05 第 95 阶段：readiness/preflight 发布批次绑定

### 已实施

- `pilot_readiness` 和 `customer_pilot_preflight` 支持可选 `release_batch_id`，并校验为安全 opaque reference；CLI 可通过 `RELEASE_BATCH_ID` 注入。
- GitHub Actions 在同一 workflow run 中为 readiness 和 preflight 注入 `run-<github.run_id>`，确保两份报告带有同一批次标识。
- `verify_release_bundle` 在任一报告声明批次时要求两份报告都声明且完全一致；缺失、格式错误或 mismatch 会阻断 bundle/archive，并把批次摘要写入安全 artifacts projection。
- 旧的本地兼容报告没有批次字段时仍可按原逻辑运行；正式 CI 发布路径会自动带批次，减少跨 run 拼接风险。

### 验证与边界

- 本地测试覆盖 readiness/preflight 字段、批次 mismatch 阻断和 workflow 契约；批次一致只证明报告来自同一声明批次，不证明 workflow run 已在真实客户环境部署。
- `release_batch_id` 不包含凭据或客户业务数据；真实外部依赖仍需 OIDC、PostgreSQL、备份恢复和部署平台各自的只读/证据验收。

### 下一阶段入口

1. 将 batch ID 同步到 runtime observation payload 和 review receipt 的非敏感 provenance，形成完整批次链路。
2. 在真实 runner 演练跨 job artifact 下载，确认同一 `github.run_id` 贯穿 readiness、preflight、runtime 和 archive。
3. 将批次 mismatch 纳入运营看板和发布撤销原因，保留可审计失败分类。

## 2026-10-05 第 96 阶段：runtime observation 批次贯穿与 envelope 校验

### 已实施

- `runtime_identity_evidence` 支持 `--release-batch-id`/`RELEASE_BATCH_ID`，生成的 observation payload 会携带同一非敏感批次标识。
- GitHub Actions capture step 将 `run-<github.run_id>` 注入 runtime observation，与 readiness/preflight 使用同一批次。
- bundle 在传入 runtime artifact 时验证其确实是 `evidence-envelope-v1`，payload schema 必须为 `deployment-runtime-observation-evidence-v1`；若 readiness/preflight 有批次声明，还会强制 runtime payload 批次一致。
- 非 envelope、schema 错误、runtime batch 漂移均会阻断 bundle/archive；错误信息只输出安全摘要，不回显文件路径或 payload。

### 验证与边界

- 本地专项覆盖 runtime batch 字段和非 envelope 阻断；尚未下载或执行真实客户 runner artifact。
- batch 一致性与 envelope hash 只能证明本次发布文件彼此一致，不能替代客户部署平台、OIDC、PostgreSQL 或备份恢复的真实证明。

### 下一阶段入口

1. 增加客户试点 artifact custody 清单，明确第一轮 capture artifact 的下载、复核、上传和不可变保留方式。
2. 在真实 runner 演练同一 `github.run_id` 跨 job 传递，并验证 archive manifest 中的 runtime hash 与 review receipt 一致。
3. 收集失败分类后接入发布运营 API/看板，而不是只留在 CI 日志。

## 2026-10-05 第 97 阶段：客户 artifact custody manifest

### 已实施

- 新增 `scripts/customer_artifact_custody.py`，生成 `customer-artifact-custody-v1` hash-only manifest，记录 custody ID、接收人、目标、批次、文件名和 canonical hash，不保存本地路径或 evidence payload。
- custody verifier 支持重新读取当前文件，比对 hash、文件名安全性、批次、target、接收元数据和时效；runtime envelope、readiness、preflight 可被纳入同一 custody 清单。
- `verify_release_bundle` 和 `customer_pilot_release` 支持 `--custody-manifest`；提供 custody manifest 时，bundle 会把它的 hash 纳入 artifacts projection，并重新校验当前 readiness/preflight/runtime/review 文件。
- GitHub Actions 增加可选 `customer_custody_manifest` 输入、安全扫描和 artifact 上传；启用后可把 custody manifest 同时纳入 archive hash-only 索引。
- 新增 custody 生成、替换检测、批次漂移、过期和 bundle 接入测试。

### 验证与边界

- custody manifest 证明交付过程中的文件完整性和接收记录，不证明文件内容来自真实客户系统；OIDC、PostgreSQL、备份恢复和 runtime endpoint 仍需独立真实验收。
- custody 是可选门禁，未提供时保持已有发布流程；一旦提供，任何列出的 artifact 缺失或被替换都会阻断 bundle/archive。

### 下一阶段入口

1. 在客户试点 Runbook 中提供 custody manifest 的第一轮生成、第二轮复核和保留周期示例。
2. 在真实 runner 演练 custody manifest 的下载/上传与 archive 绑定，确认不会把客户原始 payload 暴露到日志或 artifact summary。
3. 将 custody failure 分类接入发布运营 API/看板和回滚记录。

## 2026-10-05 第 98 阶段：发布链路运营投影与失败分类

### 已实施

- `backend.release_readiness.load_release_operations` 将 readiness、customer preflight 和 custody manifest 汇总为安全的发布链路投影，统一输出目标、批次、批次对齐状态、preflight/custody 摘要和失败分类。
- `/api/v1/operations/release-readiness` 接入该投影；运营页面新增发布链路摘要，能够区分“未挂载、证据未齐、批次不一致、custody 阻断和报告过期”，不显示本地路径、原始证据、连接串或密钥。
- 发布链路保留 runtime observation 的 envelope/batch 校验边界：运营投影只消费既有报告，不执行客户网络探针、数据库迁移、备份恢复或部署操作。
- `.env.example`、Compose、前端类型和运营样式同步增加 preflight/custody 挂载配置及批次状态展示。
- 修正发布链路测试的时间夹具，使用当前时间生成合法报告，保留生产代码对未来时间戳的阻断，避免测试因机器时钟漂移产生误报。

### 验证与边界

- readiness、health、API 专项：`83 passed`；后端全量：`768 passed, 1 skipped, 148 subtests passed`。
- 前端 `npm run typecheck`、`npm test`（`8 passed`）和 `npm run build` 通过；Python `compileall`、工作流 YAML 解析和 `git diff --check` 通过。
- 运营投影只证明挂载文件之间的结构、hash、批次和 custody 一致性，不证明 OIDC、PostgreSQL、备份恢复、Docker 部署或客户运行时已真实通过；真实客户 runner 和外部服务仍必须由客户环境生成独立 evidence。
- 本阶段没有提交或推送 Git，没有修改正式数据库，也没有将本地 fixture 结果标记为 production ready。

### 整体方向反思

- 方向仍聚焦于“证据驱动发布 + 可审计运营”，没有回到增加静态配置字段或用页面状态替代真实验收；发布链路现在能在同一界面解释为什么可交付、为什么被阻断。
- 失败码和批次状态为后续撤销/回滚决策提供稳定机器可读基础；下一步应将其扩展为只读的回滚建议与变更记录关联，而不是自动执行回滚。

### 下一阶段入口

1. 增加发布撤销/回滚决策的只读投影：基于失败分类、批次漂移和 runtime identity 漂移输出建议动作与证据引用。
2. 为运营投影增加历史快照/审计事件的安全摘要，支持客户试点复盘而不保存原始 payload。
3. 在真实 GitHub runner 和客户部署平台完成一次端到端演练后，再评估是否收紧 production 必需 evidence。

## 2026-10-05 第 99 阶段：发布归档与回滚建议投影

### 已实施

- 发布运营投影支持可选 `PILOT_RELEASE_ARCHIVE_PATH`，只读取并校验 `release-evidence-archive-v1` 的 canonical hash、目标、release ID 和 artifact 数量/类型；非法、篡改或目标不一致的 archive 会进入 `archive_blocked`/`archive_invalid` 失败分类。
- 新增只读 `rollback_decision`：链路一致时建议继续发布；批次或 custody 不一致时建议发布前停止；其他失败进入人工回滚复核。输出原因码、archive 状态、hash-only 回滚引用是否存在及证据引用摘要，明确 `can_auto_execute=false`。
- 运营页面新增“回滚决策”摘要和 archive 引用状态；不提供一键回滚按钮，不执行数据库、模型、规则或部署变更。
- Compose、`.env.example`、README 和客户试点 Runbook 增加归档挂载与回滚建议边界说明。
- 对 release ID 做 opaque reference 校验，避免恶意 archive 把路径或任意长文本注入运营摘要。

### 验证与边界

- release readiness/health/API 专项：`85 passed`；覆盖合法 archive、hash 篡改、批次 mismatch 和“不可自动执行”语义。
- 前端 `npm run typecheck`、`npm test`（`8 passed`）和 `npm run build` 通过；本阶段构建产物的主 CSS 约 550KB，属于既有拆分优化项，不影响功能正确性。
- 归档只提供完整性和回滚引用线索，不证明版本已经部署到客户环境，也不证明回滚已经执行成功；真实变更单、双人复核、备份恢复和部署平台观察仍是客户责任边界。

### 整体方向反思

- 本阶段把发布状态从“是否通过”推进为“运营人员下一步应做什么”，但仍保持只读和不可伪造边界，符合面向企业客户路演时对审计、责任和故障处置的预期。
- 没有把“有上一份 archive”误解为可自动回滚；模型/规则/数据库的实际回滚仍必须在受保护发布系统中完成并生成新的独立证据。

### 下一阶段入口

1. 增加 hash-only 发布历史快照投影，支持按 release ID/批次查看当前与上一通过版本的安全差异。
2. 将发布撤销、人工回滚复核和恢复结果接入现有审计事件/变更单引用，但仍只保存摘要和哈希。
3. 在真实客户 runner、OIDC、PostgreSQL、备份恢复和部署平台完成联合演练后，依据失败样本决定 production gate 的最终必需项。

## 2026-10-05 第 100 阶段：发布历史快照与版本差异摘要

### 已实施

- 发布运营投影支持可选 `PILOT_RELEASE_ARCHIVE_HISTORY_PATH` 目录，读取最多 12 个有效 hash-only archive，按生成时间展示 release ID、artifact 数量和类型；无效索引只计数，不回显文件名或路径。
- 新增当前/上一通过版本差异摘要，输出 artifact 数量增减、新增类型和移除类型，帮助运营人员复盘发布批次变化；至少两个有效 archive 才会生成比较结果。
- 运营页新增“发布历史”摘要区，与回滚建议并列展示；仍不提供原始 payload 下载或自动变更入口。
- Compose、`.env.example` 和 API 运营投影接入历史目录配置；测试覆盖历史排序、差异计算和路径不泄露。

### 验证与边界

- release readiness 专项：`11 passed`；覆盖合法历史、空目录、无效索引及敏感路径隐藏。
- 前端 `npm run typecheck`、`npm test`（`8 passed`）和 `npm run build` 通过；Python 编译和 `git diff --check` 继续通过。
- 历史目录只提供发布索引比较，不代表上一版本仍可下载、可恢复或已在客户环境运行；真正回滚仍依赖客户受控存储、备份、变更单和独立复核。

### 整体方向反思

- 产品从“当前发布是否通过”扩展到“版本变化是否可解释”，更适合企业客户的上线评审和路演展示；数据范围仍限于安全摘要，避免把运营看板变成证据 payload 存储。
- 当前历史是文件目录投影，适合作为试点交付的低耦合方案；规模化后应迁移到受控对象存储/审计索引服务，并保持同样的 hash-only 合约。

### 下一阶段入口

1. 将撤销、人工回滚复核和恢复结果关联到变更单/审计摘要，形成可闭环的发布事件时间线。
2. 为历史快照增加 retention、签名目录和跨租户访问边界的验证，不允许通过目录挂载绕过授权。
3. 在真实客户环境联合演练后，基于真实故障样本收敛 production gate 和回滚 runbook，避免继续堆叠本地模拟证据。

## 2026-10-05 第 101 阶段：发布事件时间线与撤销/回滚复核摘要

### 已实施

- 新增 `scripts/release_event_log.py`，定义 `release-event-log-v1`：支持 `published`、`revoked`、回滚复核/批准/执行、失败和恢复事件，事件之间使用 `previous_hash`/`event_hash` 连续封印，日志整体使用 `log_hash` 封印。
- 事件字段仅允许 opaque reference、角色、变更单引用和原因码，不接受自由文本 payload；事件 ID 重复、时间倒序、目标/版本不一致、过期或任一哈希漂移都会阻断验证。
- 运营 API 支持可选 `PILOT_RELEASE_EVENT_LOG_PATH`，只投影事件数量、当前回滚状态、最近事件和安全摘要；挂载的 event log 与 archive release ID 不一致时新增 `event_log_archive_mismatch` 失败分类。
- 运营页新增发布事件时间线，区分当前生效、已撤销、回滚复核中、回滚已执行、回滚失败和已恢复；没有真实事件日志时明确显示未挂载。
- README、客户 Runbook、Compose 和 `.env.example` 同步说明事件日志来源责任和不可伪造边界。

### 验证与边界

- `release_event_log` 与 readiness 运营专项：`15 passed`；覆盖连续哈希、篡改、目标漂移、时间倒序、过期、事件投影和路径不泄露。
- 后端全量回归：`775 passed, 1 skipped, 148 subtests passed`；前端 `npm run typecheck`、`npm test`（`8 passed`）和 `npm run build` 通过；Python `compileall`、工作流 YAML 解析和 `git diff --check` 通过。
- 事件日志是客户变更系统或受保护发布 workflow 的观察/记录 artifact；本地 CLI 只封装已提供的事件，不证明事件真实发生，也不执行发布、撤销、回滚或恢复。
- 当前还没有将 event log 作为 production bundle 的必需门禁；真实客户完成变更系统导出、签名/受信目录和跨系统关联后，再决定是否纳入严格 gate。

### 整体方向反思

- 发布运营已经从“静态 readiness + archive”推进到“可核对的发布生命周期”，能在路演和客户复盘中解释撤销、回滚和恢复状态，同时保留责任边界。
- 事件时间线仍是外部系统事实的只读投影，不替代平台数据库审计链；下一步应把它作为 bundle 可选 artifact 接入，完成从事件记录到发布包绑定的闭环。

### 下一阶段入口

1. 将 `release-event-log-v1` 接入 bundle/archive 的可选 hash 绑定和 custody 清单，event log 与 release batch/archive 不一致时阻断组装。
2. 增加 retention、签名目录和跨租户/路径挂载边界验证，避免通过任意目录注入历史事件。
3. 在客户真实变更系统、OIDC、PostgreSQL、备份恢复和部署平台联合演练后，基于失败样本收敛 production gate，而不是把本地事件 fixture 升级为生产结论。

## 2026-10-05 第 102 阶段：发布事件日志与 bundle/archive/custody 绑定

### 已实施

- `release-event-log-v1` 增加可选 `release_batch_id`；当 readiness/preflight 声明批次时，bundle 验证会要求事件日志声明同一批次，事件日志缺失、过期、篡改或批次漂移会阻断 bundle。
- `verify_release_bundle` 支持 `--release-event-log` 和可选 `--release-id`，在 artifacts projection 中保存 `release_event_log_hash`；custody 校验会把事件日志纳入 `release-event-log` artifact 集合。
- `customer_pilot_release` 支持 `--release-event-log`，生成 archive 时自动加入事件日志 artifact，并校验事件日志 release ID 与 archive release ID 一致。
- GitHub Actions 手动发布新增 `release_event_log` 输入，assembly、artifact safety 和 artifact upload 均支持该文件；默认不启用，不会把本地或空事件日志伪装为真实发布事实。
- README、客户 Runbook、CI contract 和专项测试同步更新，覆盖事件日志 hash、release ID、批次和 custody 绑定。

### 验证与边界

- bundle、archive、assembly、custody、event log、readiness 和 CI contract 专项：`44 passed`；覆盖可选接入、批次漂移阻断、custody 重新 hash 和 archive 自动登记。
- 后端全量回归：`779 passed, 1 skipped, 148 subtests passed`；前端 `npm run typecheck`、`npm test`（`8 passed`）和 `npm run build` 通过；Python `compileall`、工作流 YAML 解析和 `git diff --check` 通过。
- 事件日志 hash 绑定只证明本次组装文件彼此一致，不证明事件在客户变更系统中真实发生；真实来源、签名目录、retention、变更单和恢复结果仍需客户环境证据。
- 没有新增数据库迁移或正式库写入；production 仍不会因本地 event log fixture 自动变为 ready。

### 整体方向反思

- 发布事件已从运营展示推进到 bundle/archive/custody 的可审计绑定，跨批次拼接和“只换 archive、不换事件日志”的风险进一步降低。
- 绑定仍保持可选，符合当前真实客户外部依赖尚未联合演练的事实；下一步重点应是签名/保留/租户边界和真实 CI runner 验收，不是继续增加未经验证的事件类型。

### 下一阶段入口

1. 为 event log 增加受信签名目录、retention 和跨租户挂载边界校验，并将安全扫描纳入 release gate。
2. 在真实 GitHub runner/客户变更系统演练 event log → bundle → archive → custody 的完整链路，保存失败样本。
3. 依据真实 OIDC、PostgreSQL、备份恢复和部署观察结果，决定哪些 evidence 由可选升级为 production 必需项。

## 2026-10-05 第 103 阶段：事件日志签名、受信目录与租户边界

### 已实施

- `scripts/release_event_log.py` 支持可选 Ed25519 签名：签名正文绑定事件日志版本、release ID、目标、release batch、tenant 和 `log_hash`；签名私钥只从调用方传入，不写入日志或运营投影。配置 `signing_key_id` 但缺少私钥会直接阻断，避免静默降级成未签名日志。
- 事件日志验证支持 `expected_tenant_id` 和受信签名目录。受信目录使用 `evidence-signing-key-directory-v1`，校验目录 hash、key ID、公钥指纹、active/retiring/revoked 状态和有效期；unknown、revoked、未生效、过期、签名篡改和租户漂移均阻断。
- 运营 API 通过当前登录主体的 `principal.tenant_id` 传入租户边界，并支持 `PILOT_RELEASE_TRUST_DIRECTORY_PATH`、`PILOT_RELEASE_TRUST_DIRECTORY_HASH`。运营页面仅展示签名算法、key ID、指纹、目录 ID/hash 和 verified/blocked/missing 状态，不泄露公钥、私钥、原始 payload 或挂载路径。
- `verify_release_bundle.py`、`customer_pilot_release.py` 和 GitHub Actions 手动组装流程支持可选 `--tenant-id`；如果传入受信目录，事件日志必须通过同一目录签名校验。新增 `release_tenant_id` workflow 输入，保持默认空值，不会把本地 fixture 自动升级为生产证据。
- README、客户发布 Runbook、Compose、`.env.example` 和前端类型/UI 已同步，明确签名目录的责任边界、KMS 私钥保管和跨租户阻断语义。

### 验证与边界

- 事件日志、readiness、bundle、assembly、custody、CI contract 专项：`44 passed`；新增签名成功、签名篡改、缺失签名、撤销 key、tenant mismatch、目录 hash 漂移和路径/公钥不泄露覆盖。
- 后端全量回归：`783 passed, 1 skipped, 148 subtests passed`；前端 `npm run typecheck`、`npm test`（`8 passed`）和 `npm run build` 通过；Python `compileall`、GitHub Actions YAML 解析和 `git diff --check` 通过。
- 本阶段只验证签名材料、目录状态和租户声明之间的一致性，不证明事件确实由客户变更系统产生，也不证明客户 KMS、对象存储 retention、GitHub runner 或真实租户配置已上线。
- 受信目录仍是文件化只读投影，未新增数据库表或自动密钥轮换；生产环境必须由客户提供目录发布、撤销回执、密钥轮换和留存审计证据。

### 整体方向反思

- 平台已从“事件日志可展示/可 hash 绑定”推进到“可验证的机构签名和租户边界”，这直接支撑企业客户的发布审计、跨租户隔离和路演中的证据可信度；仍保持只读、不执行回滚的职责边界，没有偏离指标、模型、规则与发布治理平台目标。
- 这一阶段没有继续堆叠业务指标或伪造生产成功，而是补齐发布证据的信任根。下一步应优先在真实客户环境联合演练签名目录、OIDC 租户声明、PostgreSQL/备份证据和 retention，再依据失败样本收紧 production gate。

### 下一阶段入口

1. 在客户隔离环境执行一次真实 `event log → bundle → archive → custody`，保存签名轮换、撤销和失败重试样本。
2. 将 archive/history 的 retention、租户归属和受控对象存储访问审计接入同一 hash-only 合约，仍不自动执行恢复。
3. 完成真实 OIDC、PostgreSQL、备份恢复、部署身份和 KMS 证据联演后，再评估哪些可选 artifact 可以升级为 production 必需门禁。

## 2026-10-05 第 104 阶段：archive 租户归属与 retention 元数据门禁

### 已实施

- `release_bundle_archive.py` 支持可选 `tenant_id`、`retention_until` 和 `retention_policy_ref`；字段只接受 opaque reference 和带时区时间，`retention_until` 必须晚于 archive `generated_at`，不会写入原始 evidence payload。
- `pilot_release_gate.verify_archive_manifest` 校验 archive 租户与期望租户一致、保留截止时间有效且未过期、策略引用格式安全；过期或归属漂移会阻断 archive gate。
- `customer_pilot_release.py`、GitHub Actions 手动发布输入和 gate 已支持上述参数；默认不配置，保持现有试点流程兼容。运营 API 在启用当前租户边界时会拒绝缺失/漂移 tenant 的 archive，并投影 `retention_status`、截止时间和策略引用。
- 发布运营页在回滚摘要中展示保留状态；不提供延长 retention、下载、删除或自动恢复按钮，避免把元数据声明误认为对象存储事实。

### 验证与边界

- archive、bundle、readiness、event log、CI contract 专项和新增 retention/tenant 用例：`50 passed`；后端全量回归：`785 passed, 1 skipped, 148 subtests passed`。
- 前端类型检查、8 项测试、生产构建、Python compileall、workflow YAML 和 `git diff --check` 继续作为交付门禁。
- retention 字段只是一份 hash-bound 约束声明，不能证明客户对象存储已启用 WORM、保留锁定、跨区域复制或访问审计；这些仍必须由客户平台提供独立 evidence envelope。

### 整体方向反思

- archive 从单纯的版本索引推进到“版本、租户、保留约束”三者可核对，增强了企业客户的多租户审计和路演可解释性；实现仍保持 hash-only、只读和不可自动恢复，没有偏离指标/模型/规则治理平台的主线。
- 当前不继续增加本地存储模拟或自动 retention 操作。下一步价值最高的是在真实受控对象存储和客户变更系统中验证 retention lock、撤销、密钥轮换和跨租户访问审计，并将真实结果绑定同一 release batch。

### 下一阶段入口

1. 在客户隔离对象存储执行一次 archive 上传、保留锁定、到期策略和下载审计演练，摄取脱敏回执。
2. 将 archive tenant/retention 与 OIDC tenant claim、custody manifest 和 release review receipt 做同批次交叉校验。
3. 只有真实客户演练证明稳定后，才考虑把 retention 或 signed event log 从可选字段升级为 production gate 必需项。

## 2026-10-05 第 105 阶段：OIDC/备份 evidence 的统一租户绑定

### 已实施

- `evidence_envelope.build_envelope` 支持可选 `tenant_id`，并把它纳入 provenance；如果封套带签名，租户字段同时进入签名正文，不能在签名后静默替换。配置 `signing_key_id` 但没有私钥也会阻断生成。
- `intake_customer_evidence` 将租户写入 intake manifest 和 OIDC/备份 envelope；`validate_intake_manifest` 校验 manifest、每个 envelope provenance 与期望租户完全一致。`validate_customer_evidence`、`runtime_identity_evidence` CLI 支持 `--tenant-id`/`EVIDENCE_TENANT_ID`。
- `pilot_readiness`、`customer_pilot_preflight`、`verify_release_bundle` 支持 `--expected-tenant-id`，会阻断缺失、漂移或来自其他租户的 readiness/intake/runtime evidence；bundle artifacts 保存安全的 tenant 摘要，不保存路径或 payload。
- GitHub Actions 手动发布把 `release_tenant_id` 贯穿 readiness、preflight、runtime observation、assembly 和最终 gate；默认空值保持兼容，但一旦启用就执行完整租户交叉校验。
- README、客户 Runbook、前端类型和运营投影同步说明租户绑定语义；旧批次未声明租户不会被自动推断为当前租户。

### 验证与边界

- evidence/intake/readiness/preflight/bundle/runtime 专项：`73 passed`；覆盖一致租户通过、租户漂移、缺失租户、manifest/envelope 不一致和不泄露原始 payload。
- 在第 104 阶段基础上，前端类型检查、8 项测试、生产构建、Python compileall、workflow YAML 和 `git diff --check` 均通过；后端全量回归：`789 passed, 1 skipped, 148 subtests passed`。
- 租户字段只证明发布 artifact 之间的声明一致，不能证明 OIDC token 的真实 tenant claim、realm、数据库 RLS、备份目标归属或客户 IAM 已正确配置；这些仍需要真实客户环境观察证据。

### 整体方向反思

- 本阶段修复了事件日志/archive 已绑定租户而 OIDC/备份 evidence 未绑定的结构性缺口，使证据链从“局部一致”推进到“跨 artifact 一致”，直接强化多租户风控平台的可信交付能力。
- 没有通过给旧 fixture 自动填充租户来制造通过结果；启用期望租户时旧证据明确阻断，符合企业客户审计和最小信任原则，整体方向仍围绕指标、模型、规则和授信发布治理。

### 下一阶段入口

1. 在真实 OIDC provider 中验证 token tenant claim、realm、JWKS、浏览器路径与平台租户映射，并生成带同一 tenant 的签名 envelope。
2. 在真实 PostgreSQL/备份目标中验证 RLS/数据库身份、restore target、migration head 与 tenant 的关联，绑定同一 release batch。
3. 在客户对象存储完成 archive retention lock、下载审计和跨租户拒绝后，再评估 production gate 的最终必需项。

## 2026-10-05 第 106 阶段：customer payload 租户声明与运行时租户核对

### 已实施

- 对 customer scope 的 OIDC、备份和运行时身份 envelope，严格模式除了校验 provenance `tenant_id`，还校验 payload 内 `tenant_id`；CI 内部 PostgreSQL/容器/部署证据不强制业务租户字段，避免概念混淆。
- `validate_customer_payload`、`intake_customer_evidence` 和 `validate_intake_manifest` 支持 payload 级租户校验；错误不会写出可被误认为 accepted 的严格 evidence 目录。
- `runtime_identity_evidence` 将期望租户传给客户运行时身份观察，远端响应 tenant 漂移会把 `expected_identity` 标为失败；封套 provenance 和 payload 由同一租户参数绑定。
- `pilot_readiness` 在读取 evidence envelope 时按 EvidenceSpec scope 应用 payload 级检查；README、Runbook 和测试说明了 customer/CI 两类证据的边界。

### 验证与边界

- readiness、intake、bundle、runtime 专项：`54 passed`；覆盖 envelope 租户一致、payload 租户漂移、运行时响应租户漂移和完整 bundle 租户一致路径。
- 本阶段改动后后端全量：`791 passed, 1 skipped, 148 subtests passed`；前端类型检查、8 项测试、生产构建、compileall、workflow YAML 与 `git diff --check` 均通过。旧的无租户 customer fixture 在启用期望租户时明确阻断。
- payload 里的租户字段仍是客户测试流程的脱敏观察值，不等于平台已经验证 JWT claim、realm、数据库 RLS 或备份系统的真实归属；这些仍需客户环境联演。

### 整体方向反思

- 证据链现在同时具备 provenance、签名、archive、manifest 和 customer payload 五层租户约束，降低跨租户 evidence 拼接风险；没有改变业务执行边界，也没有把本地样本升级成生产结论。
- 下一步应把 customer payload 的 tenant 结果与真实 OIDC token claim、备份目标权限和 PostgreSQL RLS 观察绑定，而不是继续增加静态字段。

### 下一阶段入口

1. 在真实 OIDC 浏览器黄金路径中采集脱敏 tenant claim 与 realm 结果，并用客户受信目录签名。
2. 在真实备份恢复目标和 PostgreSQL 会话中采集 tenant/RLS/身份观察，与同一 release batch 绑定。
3. 在真实客户 runner 上执行完整发布链路，确认新 tenant gate 的失败、重试和审计输出符合操作流程。

## 2026-10-05 第 107 阶段：PostgreSQL RLS/session tenant 只读身份锚定

### 已实施

- `customer_pilot_preflight --probe-database` 在配置 `DATABASE_EXPECTED_ROLE` 或 `DATABASE_EXPECTED_TENANT_SETTING` 时，额外只读执行 `current_user` 和 `current_setting('app.tenant_id', true)`，并与客户期望值比较；未配置时保持原有数据库名/schema/migration head 行为。
- 新增 `PILOT_DATABASE_ROLE`、`PILOT_DATABASE_TENANT_SETTING` workflow variables 和 `.env.example` 配置；探针输出只包含 `role_pinned`/`tenant_setting_pinned` 布尔摘要，不回显数据库角色、租户值、连接串或密码。
- 备份/OIDC/customer payload 的 tenant 约束与 PostgreSQL session tenant 锚点在同一 preflight/release batch 内可分别校验，避免把“应用租户声明”误当成“数据库会话实际租户”。
- OIDC/备份证据模板补充脱敏 `tenant_id` 字段；非法或缺失 tenant payload 在启用期望租户时阻断，CI 内部证据不强制客户业务租户字段。

### 验证与边界

- preflight、intake、readiness、runtime、bundle、CI contract 专项：`63 passed`；覆盖 role/tenant setting 正常、错配、payload tenant 缺失/非法和不泄露敏感连接信息。
- 完整后端回归：`795 passed, 1 skipped, 148 subtests passed`；前端类型检查、8 项测试、生产构建、Python compileall、workflow YAML 与 `git diff --check` 作为本阶段交付门禁继续执行。PostgreSQL 探针单元测试只验证 SQL/失败分类契约，不代表真实客户数据库已连接或 RLS 已开启。
- `current_setting('app.tenant_id', true)` 为空、错误或客户没有设置该参数时，在配置期望值的严格环境中会阻断；平台不会替客户自动设置 session tenant，也不会写业务数据。

### 整体方向反思

- 平台从“证据文件 tenant 一致”进一步推进到“应用证据与数据库会话身份可分别核对”，更接近企业授信系统的真实隔离验收要求；仍坚持只读探针和证据驱动发布，没有伪造 RLS/数据库通过结果。
- 下一步的关键不是继续增加静态字段，而是在客户真实 OIDC token、PostgreSQL RLS、备份恢复和对象存储上执行同批次联演，收集失败原因并决定 production gate 强制项。

### 下一阶段入口

1. 真实客户环境执行 database probe，保存角色/tenant setting 脱敏回执并与 OIDC tenant claim 对账。
2. 真实备份恢复后执行同样的 migration head、目标身份和 tenant/RLS 观察，纳入 custody 和 review receipt。
3. 在受控对象存储完成 archive retention lock、下载审计和跨租户拒绝演练，形成 production gate 决策材料。

## 2026-10-06 第 108 阶段：客户验收证据的 release batch 一致性门禁

### 阶段目标

把 OIDC、PostgreSQL/RLS、备份恢复、部署身份、readiness、preflight、事件日志、复核回执、custody 和 archive 统一到同一个 `release_batch_id`。批次只作为跨 artifact 的声明和哈希绑定，不把本地生成的批次号当成客户系统真实执行证明。

### 实施计划

1. 审计现有 artifact 的批次字段、生成入口和 bundle gate，列出仍可被跨批次拼接的路径。
2. 在生成与验证边界补齐批次一致性校验，并只在安全摘要中投影 `release_batch_id` 与各 artifact 的绑定状态。
3. 用正向、缺失、漂移和篡改样本覆盖门禁，复跑后端、前端和交付工具链全量验证。
4. 反思是否仍把声明性证据误当成真实客户环境结果；将下一阶段入口限定为客户联演所需的摄取与操作证据。

## 2026-10-06 第 109 阶段：客户证据 intake manifest 的批次封存

### 已实施

- `intake_customer_evidence` 支持 `--release-batch-id`/`RELEASE_BATCH_ID`，把批次写入 hash-bound `intake-manifest.json`；不写入客户原始 payload，也不自动推断批次。
- `validate_intake_manifest` 支持期望批次校验；`pilot_readiness`、`customer_pilot_preflight` 和 `verify_release_bundle` 在上游声明批次时会把该值传入 intake 验证，缺失、格式错误或漂移均阻断。
- 正向 bundle fixture 已从 payload 摄取阶段生成一致批次，不再通过事后改写 envelope/manifest 模拟通过；README 和客户 Runbook 补充了批次摄取命令与重新生成边界。

### 验证与边界

- intake/readiness/preflight/bundle 专项：`77 passed`；第 108 阶段跨 bundle/review/archive 专项：`43 passed`。
- 本阶段完整后端回归：`801 passed, 1 skipped, 148 subtests passed`；前端、compileall、workflow YAML 与 `git diff --check` 继续作为交付门禁。
- intake manifest 的批次只证明摄取 artifact 与发布批次声明一致，不能证明客户 OIDC 测试、备份恢复或 PostgreSQL 探针确实在该批次执行；真实执行仍必须由客户系统提供脱敏回执。

### 整体方向反思

- 证据链已从 readiness/preflight/bundle 的批次一致推进到 customer OIDC/备份 摄取边界，降低“旧客户证据 + 新发布报告”拼接风险；仍保持 hash-only、只读和不伪造外部结果。
- 继续增加本地模拟不会提升生产可信度。后续重点应是客户真实 runner 的批次注入、OIDC token claim、PostgreSQL RLS、备份恢复和对象存储 retention 联演，并把失败/重试回执带回现有 gate。

### 下一阶段入口

1. 在真实客户 runner 中用同一 `RELEASE_BATCH_ID` 执行 intake、readiness、preflight、review、bundle、archive 全链路，并保存失败重试样本。
2. 将客户真实执行回执的引用（不含 token、密码和业务明细）纳入 custody/review receipt，确认批次、租户、commit、migration head 四者一致。
3. 仅在联演稳定后，评估是否把 runtime observation、signed event log、retention lock 从可选观察项升级为 production 必需门禁。

## 2026-10-06 第 110 阶段：批次下沉到 evidence envelope provenance

### 已实施

- `evidence_envelope.build_envelope` 支持 `release_batch_id`，并将其写入 provenance；如果 envelope 使用 Ed25519 签名，批次字段自动进入签名正文，不能在签名后替换。
- OIDC/备份批量摄取、直接客户 evidence CLI 和 runtime identity evidence 均支持 `RELEASE_BATCH_ID`/`--release-batch-id`；intake manifest 会校验每个 accepted envelope 的批次一致性。
- `pilot_readiness` 在声明批次时校验所有 evidence envelope provenance；bundle 对 runtime observation 同时校验 payload 与 provenance，避免只修改 payload 字段形成假一致。
- GitHub Actions 将 `RELEASE_BATCH_ID=run-${{ github.run_id }}` 放入 workflow 环境，使 CI 生成的 envelope 与 readiness 使用同一批次；真实客户目录仍由受控 workflow/客户 runner 提供。

### 验证与边界

- evidence/intake/readiness/runtime/bundle/CI contract 专项：`64 passed`；第 109 阶段 intake/readiness/preflight/bundle 专项：`77 passed`。
- 本阶段新增字段后完整后端回归：`801 passed, 1 skipped, 148 subtests passed`；前端类型检查、8 项测试、生产构建、Python compileall、workflow YAML 和 `git diff --check` 均通过。本地测试只验证 provenance、签名和失败分类，不证明客户 runner 实际使用了该批次。
- 旧的无批次 envelope 在未启用期望批次时保持兼容；一旦 readiness/preflight 启用批次，缺失批次会明确阻断，平台不会从 workflow 时间或文件名推断补齐。

### 整体方向反思

- 发布批次现在覆盖 payload 摄取、envelope provenance、readiness、preflight、review、bundle、archive 和 custody，证据拼接风险进一步降低，仍没有把声明一致性误当成真实外部执行成功。
- 下一阶段的主要价值来自客户真实 runner 联演和失败回执，而不是继续堆叠本地 fixture；应优先验证批次注入、租户 claim、RLS、备份恢复和对象存储审计在同一 release ID 下的可重复性。

### 下一阶段入口

1. 在客户隔离 runner 实际执行同一批次的 OIDC、PostgreSQL、备份恢复和 runtime observation，摄取脱敏回执。
2. 将真实执行回执与当前 envelope/provenance、custody 和 review receipt 交叉核对；失败时保留原始失败事实并支持同批次重试或新批次重发。
3. 联演稳定后再决定 signed event log、runtime observation、retention lock 是否升级为 production gate 必需项。

## 2026-10-06 第 111 阶段：客户真实依赖执行回执契约

### 已实施

- 新增 `customer-execution-receipt-v1` 校验器和模板，支持 OIDC、database、backup_restore、runtime_identity、object_storage 检查；仅接受 opaque 执行引用、状态和 evidence hash，不接受 token、密码、连接串或原始 payload。
- bundle 在显式提供客户执行回执时按目标强制校验：pilot 至少有 OIDC，production 还必须有 database 与 backup_restore；批次、租户、target、时效、receipt hash 和状态必须一致。
- `customer_pilot_release`、custody、archive 和 GitHub Actions 支持 `--customer-execution-receipt`；回执 hash 进入 bundle/custody/archive 的安全 artifact 索引。平台不会生成、修改或执行回执中的外部操作。
- README、客户 Runbook 和 evidence template 已补充客户 runner 的提交方式及失败/重试边界。

### 验证与边界

- 客户执行回执、bundle、custody、archive、CI contract 专项：`35 passed`；包含通过、批次/租户漂移、缺失生产检查、敏感字段和哈希篡改。
- 本阶段完整后端回归：`806 passed, 1 skipped, 148 subtests passed`；前端类型检查、8 项测试、生产构建、Python compileall、workflow YAML 和 `git diff --check` 继续作为交付门禁。本地测试只能证明回执契约被正确拒绝/接受，不能证明客户 runner 确实执行了 OIDC、PostgreSQL、备份恢复或对象存储操作。
- 回执是客户系统提供的观察声明，不是平台自动探针结果；生产审批仍需客户变更系统、执行日志和独立复核人共同确认。

### 整体方向反思

- 平台现在能把“客户实际执行过什么、结果是什么、对应哪个批次”以最小脱敏引用纳入发布证据链，弥补仅靠静态 envelope 无法表达失败/重试事实的缺口；仍没有把声明当成事实，也没有扩大平台职责去代客执行外部系统。
- 下一步应在真实客户 runner 上验证回执生成、签名/保留、失败重试和跨租户拒绝，并据此决定哪些检查可以从可选 artifact 升级为 production gate 必需项。

### 下一阶段入口

1. 客户隔离 runner 生成真实执行回执，与 OIDC/备份 envelope、数据库探针、runtime observation 同批次提交。
2. 采集失败、重试、撤销和过期样本，验证 bundle/custody/archive 的不可覆盖和审计流程。
3. 联演通过后评估 signed event log、retention lock 和 runtime observation 的生产强制策略。

## 2026-10-06 第 112 阶段：客户执行回执生命周期链与重试审计

### 已实施

- `customer-execution-receipt-v1` 增加向后兼容的可选生命周期字段：`attempt`、`lifecycle_status`、`supersedes_execution_id`、`revoked_at`。单份回执默认 `active`/attempt 1；bundle 默认拒绝 `superseded` 或 `revoked` 回执，但历史链校验允许保留这些状态作为失败事实。
- 新增 `scripts/customer_execution_chain.py` 和 `customer-execution-chain-v1` 模板。链只索引客户 runner 已提供的文件名、执行引用、状态和 SHA-256，校验同一 target、release batch、tenant、时效、attempt 连续性、生成时间顺序、supersedes 指向和最新回执必须 `passed` 且未撤销；不会执行 OIDC、数据库、备份或对象存储探针。
- `verify_release_bundle`、`customer_pilot_release`、custody/archive artifact 索引支持可选 execution chain；若同时提供最新 receipt，bundle 会核对 `latest_receipt_hash`，链 hash 进入安全 artifact 摘要。旧的单份 receipt 调用路径保持兼容。
- Runbook 和 README 补充失败/重试/撤销处置、链生成命令及归档边界，明确链是客户执行历史的 hash-only 索引，不是平台生成的生产通过证明。

### 验证与边界

- 回执/生命周期链/bundle 专项：`38 passed`，覆盖单次通过、失败后重试通过、attempt 跳号、supersedes 漂移、最新回执撤销、链 hash 篡改及 bundle 最新 receipt hash 不一致。
- Python `compileall`、`git diff --check` 通过；既有完整后端、前端类型检查、生产构建和 workflow 解析门禁应在本阶段交付前复跑。
- 本地测试仅证明生命周期字段和 hash 绑定会正确接受/阻断，不能证明客户 runner 真正执行过 OIDC、PostgreSQL/RLS、备份恢复或对象存储操作；真实执行必须由客户受控系统产生 receipt，并由独立复核人和变更系统确认。

### 整体方向反思

- 本阶段没有继续增加本地模拟探针，而是补足了客户联演中最容易丢失的失败与重试事实，使发布包能同时回答“最终是否通过”和“之前是否失败、是否被撤销”。这仍然是证据治理能力，不等同于外部系统真实性。
- 当前仍未把 execution chain、runtime observation、signed event log 或 retention lock 自动升级为 production 必需项；必须先在真实客户 runner 收集脱敏回执、撤销/过期样本和对象存储审计结果，再基于失败率和运营可行性做门禁决策。

### 下一阶段入口

1. 在客户隔离 runner 真实生成多次 attempt 的 receipt/chain，演练失败、重试、撤销、过期和跨租户拒绝，并将链与同一批次 bundle/custody/archive 提交。
2. 对客户受控对象存储执行 retention lock、下载审计和跨租户拒绝，回传 hash-only receipt；不得用本地文件权限模拟 retention 成功。
3. 在一次真实联演后评估 production gate policy：明确哪些检查强制、哪些保留为观察项，并把决定记录到独立复核回执和变更单。

## 2026-10-06 第 113 阶段：客户依赖门禁策略可配置化

### 已实施

- bundle/assembly/执行链支持 `--require-customer-check`/`--require-check` 追加检查策略；pilot 默认始终包含 `oidc`，production 默认始终包含 `oidc`、`database`、`backup_restore`，追加项不能移除基线要求。
- 支持的追加项为 `runtime_identity` 和 `object_storage`（同时保留已有检查类型）；最终 `required_checks` 写入 chain/bundle 安全摘要，chain 与 assembly 策略不一致、未知检查或缺少对应客户回执都会阻断。
- 新增回归覆盖追加对象存储检查、策略漂移和默认门禁不可削弱；没有把本地 object storage 或 runtime mock 结果提升为真实客户通过证据。

### 验证与边界

- 生命周期链、策略和 bundle 专项：`40 passed`；本阶段收尾后完整后端回归 `813 passed, 1 skipped, 148 subtests passed`，Python compileall 与 `git diff --check` 通过；前端 `npm run typecheck`、`npm run build` 仍通过。
- 策略字段只是“本批次要求什么”的可审计声明，不能证明客户 runner 已执行；真实 retention lock、下载审计、跨租户拒绝和运行时身份仍必须由客户环境生成 receipt，并由 bundle/custody/review receipt 绑定。

### 整体方向反思

- 平台从固定检查清单推进到可审计的门禁策略，能适应不同客户的部署成熟度，又不会因为配置差异而降低 production 基线；这比继续增加静态 fixture 更接近可交付产品。
- 下一步不再扩张检查名称，而是用客户联演数据评估每个检查的失败模式、重试成本和独立复核要求，再决定是否把 `runtime_identity`、`object_storage` 或 signed event log 升级为全局 production 强制项。

### 下一阶段入口

1. 在真实客户 runner 以同一追加策略生成 object storage/runtime receipt，演练 retention lock、下载审计、跨租户拒绝和部署身份漂移。
2. 将策略摘要、执行链、custody 和独立复核回执交给客户审批，记录每项检查的证据时效与失败处置时间。
3. 基于至少一轮真实联演结果冻结 production gate policy；在冻结前不宣称平台已完成客户生产验收。

## 2026-10-06 第 114 阶段：GitHub Actions 客户执行链交付闭环

### 已实施

- `Platform Quality` 手动 workflow 新增 `customer_execution_chain` 与 `required_customer_checks` 输入；chain 会贯穿 assembly、archive artifact、发布 JSON 安全扫描和 workflow artifact upload。
- workflow 将逗号分隔的追加检查拆成独立 `--require-customer-check` 参数，保留 pilot/production 默认门禁，不通过 shell 拼接执行任意命令；空值保持旧流程兼容。
- 新增 CI contract 断言，确保 workflow 文本持续包含 chain 输入、追加策略参数、artifact safety 和上传步骤，避免脚本能力与实际客户交付入口脱节。
- README 和客户 Runbook 记录手动 workflow 的路径和输入约束，明确 workflow 只传递、验证和封存客户提供的 hash-only chain，不生成或伪造外部执行结果。

### 验证与边界

- workflow contract、回执链、bundle/custody 相关专项：`35 passed`；完整后端回归 `813 passed, 1 skipped, 148 subtests passed`，YAML 解析、Python compileall 和 `git diff --check` 通过。workflow 尚未在远程 GitHub runner 执行，本地文本/解析检查不能证明 GitHub artifact 权限、客户网络或 secrets/variables 配置真实可用。
- 客户 chain artifact 仍只应包含执行引用、状态和 hash；原始 receipt 如果含敏感字段会被 bundle safety 阻断，不能因为 workflow 上传路径存在就视为安全。

### 整体方向反思

- 本阶段修复了“功能已实现但客户发布入口未接通”的交付断层，平台现在可以在受控 workflow 中消费第 112/113 阶段产物；没有把 workflow 成功等同于客户外部依赖成功。
- 下一步价值不在继续扩展 workflow 输入，而在真实 runner 联演：验证 OIDC、PostgreSQL/RLS、备份恢复、对象存储 retention 和 runtime identity 的回执如何在同一批次下生成、失败和重试。

### 下一阶段入口

1. 在隔离 GitHub runner 或客户受控 CI 中运行一次带 chain 和追加策略的手动 workflow，保留 artifact 下载、权限和失败日志摘要。
2. 将真实客户 runner 回执与 workflow 生成的 readiness/preflight/bundle/archive/custody 逐项对账，确认 commit、migration head、tenant 和 release batch 一致。
3. 根据联演结果冻结 production gate policy，并将 signed event log、retention lock 和 runtime observation 的强制性决定写入客户变更/复核记录。

## 2026-10-06 第 115 阶段：客户执行回执签名与受信目录绑定

### 已实施

- `customer-execution-receipt-v1` 支持可选 Ed25519 签名；签名正文绑定 receipt version、target、execution ID、release batch、tenant、generated_at 和不含签名字段的 receipt hash，避免只重算顶层 hash 绕过签名。
- 新增 `scripts.sign_customer_execution_receipt`，只封印客户已经生成的 receipt，不执行 OIDC、数据库、备份、对象存储或运行时探针；私钥只从调用方/KMS/CI secret 注入，输出不包含私钥。
- `verify_customer_execution_receipt` 复用 `evidence-signing-key-directory-v1`，校验签名算法、公钥指纹、签名正文、目录 hash、key 状态、有效期和撤销引用。bundle 启用 `--trust-directory` 时，提供的 customer receipt 必须通过同一受信目录；execution chain 需要同时提供最新 signed receipt 才能被视为受信来源。
- 未启用受信目录时保持既有 hash-only receipt/chain 兼容，并明确这是完整性校验而不是机构级来源证明；没有把本地测试密钥或模板公钥写成客户生产信任根。

### 验证与边界

- 新增签名回执专项覆盖有效 key、正文篡改、公钥指纹漂移、撤销 key、缺少签名和 chain/bundle 受信策略；本地只生成合成 Ed25519 key，不接触客户真实私钥或外部系统。
- 签名回执/执行链/bundle 专项：`35 passed`；本阶段完整后端回归 `816 passed, 1 skipped, 148 subtests passed`，Python compileall 与 `git diff --check` 通过。前端标准类型检查和生产构建继续通过。
- 受信目录只能证明 receipt 由目录登记 key 签发且内容未被替换，不能证明客户 runner 真的执行了 OIDC/PostgreSQL/备份/对象存储操作；真实执行事实仍需客户变更系统、执行日志和独立复核回执共同确认。

### 整体方向反思

- 本阶段把“hash 完整性”和“受信来源”分开，减少客户回执被普通上传者自签后误当成机构验收结果的风险；仍保留兼容模式，避免在没有客户密钥目录时伪造或强行升级可信等级。
- 下一步应在真实客户 KMS/受控 runner 完成签名目录发布、密钥轮换/撤销和一次带 chain 的 workflow 联演，再决定是否将 signed customer receipt 升级为 production 的全局必需项。

### 下一阶段入口

1. 客户提供脱敏的受信目录、signed receipt、chain、bundle 和 custody，验证 key rotation、revocation、过期和跨租户拒绝。
2. 在真实 GitHub runner/客户 CI 运行带 `--trust-directory` 的手动 workflow，核对 artifact retention、权限和失败摘要。
3. 将签名回执的来源信任结果纳入独立 review receipt 和 production gate policy 决策。

## 2026-10-06 第 116 阶段：独立复核回执绑定客户执行 artifact

### 已实施

- `release-review-receipt-v1` 支持 `customer_execution_receipt_hash` 与 `customer_execution_chain_hash`，CLI 可直接从 customer artifact 计算 canonical hash 写入复核回执。
- `verify_release_bundle` 在提供 customer execution receipt/chain 且启用独立复核时，要求 review receipt 精确绑定对应 hash；artifact 替换、hash 漂移、声明了未提供的 artifact 或缺少绑定均阻断。没有 customer artifact 的既有 readiness-only review receipt 保持兼容。
- Runbook、README 和 workflow 复用现有 `release_review_receipt` 输入路径，明确客户执行事实、受信来源和独立复核是三层不同证据，不能只凭其中一层放行。

### 验证与边界

- customer receipt/chain/review/bundle 专项：`42 passed`；本阶段完整后端回归 `819 passed, 1 skipped, 148 subtests passed`，Python compileall 与 `git diff --check` 通过；前端标准类型检查和生产构建继续通过。
- 本阶段未修改客户数据库、OIDC、备份或对象存储；真实客户 runner、变更单和独立复核人仍需提供可审计来源，平台不会自动生成批准回执。

### 整体方向反思

- 发布链现在同时具备内容完整性（receipt hash）、来源信任（Ed25519/受信目录）和治理责任（独立 review hash binding），更接近成熟授信/模型治理产品的证据闭环。
- 下一步重点转为真实联演和运营可观测性：验证失败/重试/撤销在客户变更系统中能否与 review、custody、archive 同批次对账，而不是继续增加本地 fixture。

### 下一阶段入口

1. 客户受控 CI 生成 signed receipt、chain 和绑定 customer review receipt，执行一次完整 workflow。
2. 记录 artifact 下载、签名目录轮换、撤销、过期和 review hash mismatch 的真实失败回执。
3. 根据联演结果冻结 customer execution 与独立 review 的 production gate policy，并保留未通过样本用于审计复盘。

## 2026-10-06 第 117 阶段：发布证据对账报告

### 已实施

- 新增 `scripts/reconcile_release_evidence.py`、`release-evidence-reconciliation-v1` 模板和同名报告。它在 bundle/archive/custody 生成后对已下载 artifact 做二次对账，校验 canonical hash、`release_batch_id`、tenant、target 以及 bundle 对各 artifact 的声明是否一致。
- 对账器复用现有 archive/custody 校验，不执行客户 OIDC、数据库、备份、对象存储或运行时身份探针；缺失 bundle 声明的客户 receipt/chain、archive 绑定漂移、custody hash/批次漂移都会阻断。
- GitHub Actions 在发布 bundle 或 archive 请求时自动生成并上传 reconciliation artifact，失败会保留报告以便客户复盘。该步骤不改变既有 release gate 的放行逻辑，也不会把 hash-only 对账结果写成外部依赖通过证明。

### 验证与边界

- 新增对账专项覆盖完整 bundle/archive、archive 绑定漂移和 bundle 声明 artifact 缺失；workflow contract 同步检查对账步骤和 artifact 上传路径。
- 本阶段只验证交付文件在传输/下载后的内部一致性；真实客户 CI、KMS、对象存储 retention、数据库/RLS 和运行时身份仍需客户受控 runner 产生 receipt，并由独立复核人确认。

### 整体方向反思

- 发布链现在有“生成时验证”和“交付后对账”两道检查，能识别 artifact 被替换、漏传或跨批次拼接等运营问题，减少仅凭单个 bundle JSON 判断发布完整性的风险。
- 仍不把本地测试、GitHub workflow 成功或 reconciliation passed 等同于客户生产验收；下一步应使用真实联演的下载/权限/撤销样本校准哪些证据升级为 production 强制门禁。

### 下一阶段入口

1. 在客户受控 CI 运行带 signed receipt、execution chain、review receipt、custody 和 archive 的完整 workflow，并下载 reconciliation artifact。
2. 对账真实失败样本（artifact 漏传、hash mismatch、跨租户、密钥轮换/撤销、retention 失败），记录处置时长和责任人。
3. 基于联演数据冻结 production gate policy；在冻结前保留观察项，不宣称平台已完成外部生产验收。

## 2026-10-06 第 118 阶段：客户证据留存完整性

### 已实施

- GitHub Actions `Platform Quality` 现在在发布门禁启用时，对 `release_review_receipt` 进行 artifact safety 扫描，并分别上传 `customer-execution-receipt` 与 `release-review-receipt`。
- execution chain 不再是唯一被留存的客户执行材料；chain 绑定的最新 receipt 和独立复核责任材料会与 bundle/reconciliation 一起保留，客户下载后可以完成第 117 阶段的 hash 对账。
- 上传步骤仍使用 hash-only/敏感字段安全护栏，路径只接受 workflow 输入声明的相对仓库路径；不会因为“已上传”就把客户 OIDC、数据库、备份或对象存储操作判为通过。

### 验证与边界

- workflow contract 新增 receipt、review receipt 的 safety 与 artifact retention 断言；YAML、`git diff --check` 和专项测试应在本阶段收尾复跑。
- 当前未在远程 GitHub runner 执行 workflow，无法证明客户仓库权限、artifact retention、网络、secrets 或真实外部依赖可用；这些仍属于客户受控联演验收项。

### 整体方向反思

- 该阶段补齐了“报告里绑定了某个 hash，但交付包里没有对应文件”的运营断层，使客户可以从 workflow 下载完整的复核和执行证据，而不是只拿到索引链。
- 仍保持职责分离：平台负责安全扫描、hash 绑定和留存，客户 runner 负责真实依赖执行，独立复核人负责批准；三者不能由同一份 workflow 成功日志替代。

### 下一阶段入口

1. 在受控客户 runner 下载新增的 receipt/review/reconciliation artifacts，验证 artifact 权限、保留期和跨租户访问拒绝。
2. 运行密钥轮换、撤销、receipt 缺失和 review hash mismatch 的真实失败样本，并将处置结果纳入变更记录。
3. 在真实联演数据基础上决定 signed receipt、execution chain、reconciliation 和 retention lock 的 production 强制级别。

## 2026-10-06 第 119 阶段：Preflight 来源封印与可配置强制门禁

### 已实施

- `customer_pilot_preflight` 支持可选 Ed25519 签名，签名正文绑定报告版本、target、生成时间、release batch、tenant 和 `report_hash`；私钥只从受控环境注入，不写入报告。
- 新增 `verify_preflight_report`，可校验报告自身 hash、时效、批次/租户边界、签名正文、公钥指纹和受信目录 key 生命周期。`verify_release_bundle` 复用该校验，带签名的 preflight 不会因签名字段加入而破坏原有 `report_hash` 计算。
- release assembly、bundle CLI 和 GitHub Actions 增加 `--require-signed-preflight`/`require_signed_preflight`；默认保持历史 unsigned preflight 兼容，显式启用后缺少签名或受信目录校验失败会阻断。

### 验证与边界

- 新增 preflight 签名、篡改、缺签名和 trusted directory 回归；bundle 强制签名开关和 workflow contract 一并覆盖。
- 本阶段只验证报告来源封印和完整性，不证明报告内的 OIDC、数据库或备份探针真实执行；探针仍必须由客户受控 runner 运行，签名也不能替代独立复核。

### 整体方向反思

- 发布证据现在区分底层客户 evidence 的来源信任与平台 preflight 结论的来源信任，且强制级别可按客户成熟度逐步开启；没有把兼容模式误报成 production 强制。
- 下一阶段应在客户真实 KMS/CI 轮换和撤销 key 的联演中验证 preflight 签名，再决定是否将 `require_signed_preflight` 作为 production 默认策略。

### 下一阶段入口

1. 客户受控 CI 使用真实 KMS/secret 生成 signed preflight，运行 key rotation、revocation、过期和目录 hash 漂移样本。
2. 将 signed preflight 与 signed customer receipt、execution chain、review、custody、archive 一起下载并执行 reconciliation。
3. 根据真实失败率和处置流程冻结 production 的签名强制策略。

## 2026-10-06 第 120 阶段：客户试点复核材料完整留存

### 已实施

- 发布 workflow 在启用 bundle/archive 门禁时单独上传 `customer-pilot-preflight.json`，避免客户只能拿到 bundle 摘要而无法复核 preflight 细节。
- 当输入存在时，workflow 同时上传 `customer-intake-manifest` 和 `trusted-signing-directory`；二者先经过 artifact safety 检查，前者是 hash-only 摄取清单，后者只包含公钥和生命周期信息，不包含私钥。
- 这些 artifact 与 bundle、reconciliation、customer receipt、execution chain、review receipt、custody、archive 一起保留，方便客户在下载后独立重算 hash 和验证签名目录。

### 验证与边界

- workflow contract 增加 preflight、intake manifest、trust directory 的安全扫描和上传断言；本地 YAML、Python compileall、专项测试和全量后端回归需通过。
- 上传成功只证明 GitHub artifact 路径配置正确，不证明客户网络、OIDC、数据库、备份或对象存储真实可用；远程 workflow 和客户受控 runner 仍未在本地伪造执行。

### 整体方向反思

- 客户试点交付从“可验证的 bundle”推进到“可独立复核的证据包”，减少客户必须回到平台构建机才能验证 preflight 或信任根的运维摩擦。
- 下一步应在真实客户下载端验证 retention、权限和跨租户拒绝，并将下载后的 artifact 重新送入 reconciliation；在此之前不把 retention 约束升级为已验收事实。

### 下一阶段入口

1. 受控 runner 下载完整证据包，执行签名目录 hash、preflight 签名、receipt/review/custody/archive 对账。
2. 记录 artifact 过期、越权下载、目录轮换和跨租户拒绝的真实审计结果。
3. 基于联演结果冻结生产发布材料的强制留存清单和 retention policy。

## 2026-10-06 第 121 阶段：对账覆盖 intake manifest 与信任目录

### 已实施

- `reconcile_release_evidence` 新增 `--intake-manifest` 和 `--trust-directory` 输入，对账时分别重算 `manifest_hash` 与受信目录 `directory_hash`，并和 bundle 声明的 hash 精确比对。
- archive entry 的文件名和 canonical content hash 仍会单独复核；custody 对账也会把新增的 intake/trust artifact 纳入当前文件映射，避免只验证 bundle 摘要而漏掉下载后的原文件替换。
- GitHub Actions reconciliation 步骤自动传入 workflow 使用的 intake manifest/trust directory；客户下载后的手工对账命令和 Runbook 已同步补充这两个参数。

### 验证与边界

- 对账专项新增 intake manifest hash 漂移和 archive entry 覆盖测试；workflow contract、Python compileall、YAML 和 `git diff --check` 通过。
- trust directory 校验只证明 JSON 内部 hash、schema 和 key 生命周期一致，不证明 KMS 发布、对象存储 retention 或客户身份系统真实可用。

### 整体方向反思

- 第 120 阶段解决“材料被上传”，本阶段解决“上传的材料被重新核对”，交付包的独立复核路径已经覆盖 preflight、intake、trust root、bundle、archive 和客户执行证据。
- 下一阶段仍应优先做真实客户下载/权限/保留期联演；在没有真实审计日志前，不把本地对账通过升级为客户生产验收。

### 下一阶段入口

1. 在受控客户环境下载完整 artifact 集合，核对不同租户无法读取对方 trust/intake/review 文件。
2. 演练 trust directory 轮换、manifest 替换、archive entry 漂移和 retention 到期，保留失败日志与处置责任。
3. 根据联演结果冻结最终交付 artifact 清单和 retention/SLA 门禁。

## 2026-10-06 第 122 阶段：对象存储 retention 与访问证据结构化

### 已实施

- `customer-execution-receipt-v1` 对 `object_storage` 的 `passed` 检查增加结构化验收字段：retention mode/until、retention lock 引用及 hash、下载审计引用及 hash、跨租户拒绝引用及 hash。
- 校验器拒绝未知 retention mode、过期/早于执行时间的 retention、非 opaque 引用和非 SHA-256 证据 hash；默认未启用 object storage 时保持兼容，只有将该检查作为 required 且标记 passed 时才强制字段完整。
- 更新客户执行回执模板、Runbook、README 及链回归，明确字段只是客户 runner/对象存储审计证据索引，不执行或伪造真实 WORM、retention lock、下载和跨租户操作。

### 验证与边界

- 对象存储通过/缺字段专项、execution chain 回归已通过；本阶段不访问客户对象存储、不生成 retention 成功结果。
- 真实 retention lock、下载审计和跨租户拒绝仍必须由客户受控系统提供可审计引用，并在后续 bundle/reconciliation 中绑定。

### 整体方向反思

- 对象存储门禁从“一个 passed/hash”推进到能被审计复盘的最小证据结构，减少把单一自声明误当成 retention 验收的风险。
- 仍不把结构化字段本身当作事实证明；下一阶段重点是客户联演中的真实失败样本、对象存储审计和 retention SLA，而不是继续堆叠本地模拟。

### 下一阶段入口

1. 客户 runner 真实执行 retention lock、下载审计和跨租户拒绝，生成带上述字段的 signed receipt。
2. 将 receipt/chain/review/custody/archive 重新对账，记录 retention 过期和权限失败样本。
3. 根据真实审计结果决定 object storage 是否升级为 production 默认必需检查。

## 2026-10-06 第 123 阶段：修正 signed preflight 运营投影一致性

### 已实施

- `backend/release_readiness.py` 不再自行计算与生成器不同的 preflight hash，而是复用 `verify_preflight_report` 的 canonical 规则；`report_hash` 和 `signature` 都会按第 119 阶段约定排除/验证。
- 运营投影增加 `verification_failures` 和安全签名摘要，只返回算法、key id、公钥指纹及签名状态，不返回公钥、签名正文、响应原文或文件路径。
- 保持 unsigned 历史 preflight 兼容；签名字段被篡改时会进入 `preflight_invalid` 阻断链路，不会被当作普通 hash 报告继续展示。

### 验证与边界

- 新增签名 preflight 正向投影和签名篡改回归；专项 `test_release_readiness.py`：`16 passed`。
- 本阶段修复的是平台投影一致性，不证明客户 KMS、OIDC、数据库、备份或对象存储真实执行；签名本身也不替代独立复核。

### 整体方向反思

- 这项修复避免了“客户已经按约定签名，但运营台显示 invalid”的交付级误判，保证生成器、bundle 校验器和运营投影共享同一事实来源。
- 继续保持证据与事实分离：投影只呈现可验证元数据，不能把签名存在包装成外部依赖通过。

### 下一阶段入口

1. 将 preflight 投影与受信签名目录绑定，覆盖未知、撤销、过期 key 和目录 hash 漂移。
2. 客户受控 runner 使用真实 KMS/CI 进行 key rotation/revocation 联演后，再决定 production 是否默认强制签名。

## 2026-10-06 第 124 阶段：Preflight 受信目录绑定与安全状态投影

### 已实施

- `load_release_operations` 现在先加载并校验 trust directory，再将其传入 preflight 验证；配置目录时自动要求 signed preflight 通过受信 key，而不是接受任意自签公钥。
- preflight 投影增加 `trust_directory` 摘要及签名 `trust_status`、目录 id/hash；目录加载失败、hash 漂移、未知 key、撤销/过期 key 都会阻断发布链路。
- 事件日志原有的 trust directory 校验保持兼容，preflight 与 event log 现在共享同一受信根输入，形成一致的发布证据边界。

### 验证与边界

- 新增受信 key 正向、未知 key 阻断和签名安全字段回归；专项 `test_release_readiness.py`：`18 passed`。
- 全量后端：`832 passed, 1 skipped, 148 subtests passed`；Python compileall、前端 `npm run typecheck`/`npm run build`、workflow YAML 解析和 `git diff --check` 均通过。
- 本阶段仍未访问客户 KMS、OIDC、PostgreSQL、备份或对象存储，不将本地 trust directory 校验写成客户生产验收结果。

### 整体方向反思

- 发布证据治理从“有签名”推进为“签名来自受信且在生命周期内的 key”，更符合大型企业审计与多租户交付要求。
- 当前最大剩余价值不在继续堆叠本地 fixture，而在客户受控 runner 的真实联演、artifact 权限/保留期和失败处置闭环；这些外部事实必须由客户环境提供。

### 下一阶段入口

1. 在客户隔离 runner 下载完整 artifact 集合，执行 trust/preflight/receipt/review/custody/archive 的端到端对账。
2. 记录 key rotation、revocation、目录漂移、越权下载和 retention 到期的真实审计结果。
3. 按联演结果冻结 production 的 `require_signed_preflight`、receipt 签名和对象存储 retention 强制级别。

## 2026-10-06 第 125 阶段：运营中心展示 preflight 信任状态

### 已实施

- 前端 `Release Chain` 卡片新增签名与受信目录状态，区分“未签名”“已签名但待信任”“受信签名”“签名无效”和“目录阻断”。
- 展示最多三条安全的 preflight 校验失败摘要，帮助审计/运维人员定位阻断原因；不展示公钥、签名正文、目录原文或文件路径。
- `ReleaseReadiness` TypeScript 类型同步后端新增字段，保留旧报告/旧 API 响应兼容；桌面宽屏使用四列，窄屏自动收敛为单列。

### 验证与边界

- 前端 `npm test`：`8 passed`；`npm run typecheck`、`npm run build` 通过。
- 本阶段只改善运营可见性，不改变发布门禁判定，也不把签名/目录摘要当作客户外部依赖已验收。

### 整体方向反思

- 对标成熟企业平台，发布治理信息必须可被非开发人员读懂；将信任根状态放在同一张发布链卡片中，减少审计人员依赖日志或人工解读 JSON 的成本。
- 继续控制信息最小化，避免为提升可见性而把密钥材料、客户路径或原始证据带入前端。

### 下一阶段入口

1. 在受控客户 runner 完成完整证据包下载后的 UI/API 对账演练，确认前端展示与 reconciliation 结果一致。
2. 补充发布链 API schema/version contract，避免前后端字段演进时静默降级。
3. 基于客户联演失败样本完善操作手册和生产强制策略。

## 2026-10-06 第 126 阶段：发布链投影 schema 版本化

### 已实施

- 后端 `release_chain` 投影新增 `schema_version: release-chain-projection-v1`，前端 `ReleaseReadiness` 类型同步约束该版本。
- 发布链现有状态和安全字段保持兼容；版本字段为后续增加新状态、信任根或 retention 摘要提供明确的契约边界。
- 增加运营投影回归断言，防止后端返回结构变化却没有被前端/API 契约测试发现。

### 验证与边界

- release readiness 专项：`18 passed`；前端类型检查和 `8 passed` 前端测试通过；Python compileall 与 `git diff --check` 通过。
- schema 版本只保证接口结构演进可识别，不代表发布证据或客户外部依赖已验收。

### 整体方向反思

- 当前工作已从单纯功能堆叠转为“证据生成、信任、对账、运营展示、接口契约”完整闭环，更接近可对外路演和企业试点交付的产品形态。
- 仍不能用本地全量测试替代客户环境联演；下一阶段优先级应回到真实 runner、IdP、PostgreSQL/RLS、备份恢复与对象存储审计。

### 下一阶段入口

1. 在客户隔离环境执行一次完整发布证据下载、对账和权限验证，并保存失败处置记录。
2. 运行真实 KMS key rotation/revocation 和 retention 到期演练，决定 production 默认门禁。
3. 将联演结果回写客户 Runbook 与 release review receipt，不以本地 fixture 代替外部事实。

## 2026-10-06 第 127 阶段：信任根错误的全局阻断传播

### 已实施

- 当配置了 trust directory 或独立目录 hash 但目录无法读取、schema/hash 不匹配时，发布链统一增加 `trust_directory_invalid` 失败码。
- 即使当前未挂载 event log 或 preflight，信任根配置错误也不会被降级为普通 incomplete；运营台会进入 blocked，避免后续操作人员误以为只是证据尚未上传。
- 保持最小信息披露：失败码只说明信任根不可用，不返回目录路径、密钥材料或客户连接信息。

### 验证与边界

- 发布运营专项：`19 passed`；覆盖无 event log 的 trust directory 损坏场景。
- 本阶段收尾全量后端：`833 passed, 1 skipped, 148 subtests passed`；前端上一阶段类型检查、构建和 `8 passed` 测试结果保持通过。
- 本阶段只加强本地发布链失败语义，不执行客户 KMS、对象存储或权限探针；真实目录发布/轮换仍需客户受控系统产生审计证据。

### 整体方向反思

- 对企业交付来说，信任根是所有签名证据的前置依赖，不能只在某个 artifact 存在时才检查；本阶段把配置错误从“局部提示”提升为“发布级阻断”。
- 证据治理的成熟度不以通过数量衡量，而以异常是否可被明确分类、停止传播和追责为准。

### 下一阶段入口

1. 对真实客户下载包执行完整 trust/preflight/receipt/review/custody/archive 对账，并验证阻断码在 UI、CLI、review receipt 中一致。
2. 将 trust directory 轮换、撤销和恢复动作纳入变更单与独立复核记录。
3. 根据联演结果冻结 production 的信任根缺失、签名缺失和 retention 失败策略。

## 2026-10-06 第 128 阶段：下载后 reconciliation 复用签名与门禁校验

### 已实施

- `reconcile_release_evidence` 现在复用 `verify_preflight_report`、`verify_customer_execution_receipt`、`verify_execution_chain`、`verify_release_event_log` 和 `verify_receipt`，下载后复核不再只比较文件 hash。
- 新增 `--expected-trust-directory-hash` 与 `--require-signed-preflight`，当信任目录存在时，preflight、客户回执/链和事件日志必须通过同一受信 key 生命周期校验；批次、租户、时效、最新 receipt 绑定和独立复核也会再次检查。
- GitHub Actions reconciliation 步骤传入 trust directory hash 和 signed preflight 策略；客户 Runbook 增加完整 CLI 示例，避免组包通过后下载文件被替换或签名篡改而未被发现。
- 新增 signed preflight 正向/篡改后下载对账回归，验证 bundle hash 被同步更新也不能绕过签名校验。

### 验证与边界

- 证据专项（reconciliation、bundle、receipt、chain、workflow contract）：`45 passed`。
- 全量后端：`834 passed, 1 skipped, 148 subtests passed`；前端 `8 passed`、类型检查、生产构建、Python compileall、workflow YAML 解析和 `git diff --check` 均通过。
- 本阶段仍只对本地提供的 artifact 做离线复核；不证明客户 KMS、OIDC、数据库/RLS、备份恢复、对象存储 retention 或真实下载权限已经成功。

### 整体方向反思

- 交付闭环现在同时具备“组包时验证”和“下载后重新验证”两道独立边界，降低 artifact 传输、存储或人工交付环节的替换风险。
- 这比继续增加本地模拟探针更接近客户可用性；下一步应把失败样本、重试、key 轮换和访问拒绝交给客户受控 runner 真实产生并纳入 review receipt。

### 下一阶段入口

1. 客户隔离环境下载完整 artifact，使用生产 trust directory、release batch 和 tenant 约束执行 CLI 对账。
2. 真实演练 preflight/receipt 签名篡改、key rotation/revocation、跨租户下载拒绝和 retention 到期，保留审计日志及处置责任。
3. 根据联演结果确定 production 默认 `--require-signed-preflight`、客户 receipt 签名和 retention/SLA 强制级别。

## 2026-10-06 第 129 阶段：发布门禁 bundle/archive 租户边界修复

### 已实施

- 修复 `pilot_release_gate` 调用 `verify_bundle_report` 时传入未声明的 `expected_tenant_id` 参数导致的运行时 `TypeError`；现在 bundle 门禁明确校验 readiness 与 bundle 的租户均匹配当前租户。
- 修复 CLI 门禁调用 `verify_archive_manifest` 时遗漏 `expected_tenant_id` 的问题，archive 的租户归属不再绕过 bundle 级校验。
- 增加 bundle 租户不一致、archive 租户不一致，以及带 `--tenant-id` 的真实 CLI 门禁回归，确保错误返回 `blocked` 而不是异常或误通过。

### 验证与边界

- 门禁、archive、customer release、reconciliation 专项：`35 passed`；门禁单项：`15 passed`。
- 全量后端：`837 passed, 1 skipped, 148 subtests passed`；前端 `8 passed`、类型检查、生产构建、Python compileall、workflow YAML 解析和 `git diff --check` 均通过。
- 本阶段修复的是本地发布门禁的多租户安全边界，不代表客户租户声明、身份系统或对象存储跨租户拒绝已经在真实环境完成验收。

### 整体方向反思

- 发布门禁必须把 tenant boundary 贯穿 readiness、bundle、archive、reconciliation 和运营投影；只在某一层校验会给多租户交付留下可绕过的断点。
- 当前本地发布链的主要代码缺口已明显减少，后续价值集中在客户联演产生真实的 tenant claim、访问拒绝和处置审计，而不是继续制造同类 fixture。

### 下一阶段入口

1. 在客户隔离 runner 以两个租户执行 bundle/archive/reconciliation，确认错误租户输入均返回 `blocked` 且不泄露对方 artifact。
2. 将 tenant mismatch、trust directory mismatch、签名篡改和 retention 过期统一纳入 release review receipt 的失败处置记录。
3. 按真实联演结果冻结生产门禁默认值，并由客户变更审批人确认上线。

## 2026-10-06 第 130 阶段：下载后证据对账的 intake 与归档完整性强化

### 已实施

- `reconcile_release_evidence` 现在校验 intake manifest 的 target、tenant、release batch 和 `manifest_hash`；production 目标额外要求 manifest 为 `accepted`。
- 支持通过 `--evidence-dir` 重新执行 envelope、provenance、payload tenant、批次和 backup evidence 的完整 intake 校验，下载后不再只比较 manifest 文件哈希。
- archive 声明了但未提供的 artifact、提供了但 archive 未声明的 artifact 都会阻断；避免漏传或混入未知文件后仍显示对账通过。
- GitHub Actions reconciliation 传入 evidence 目录、受信目录 hash 和 signed preflight 策略；客户 Runbook 同步补齐对账参数和边界说明。
- 新增 target 漂移、archive 缺少 preflight entry、signed preflight、bundle、receipt、chain 与 workflow contract 回归覆盖。

### 验证与边界

- reconciliation/evidence CI 专项：`48 passed`。
- 全量后端：`839 passed, 1 skipped, 148 subtests passed`。
- 前端 `npm run typecheck` 通过，Vitest `8 passed`，生产构建通过；Python `compileall`、workflow YAML 检查和 `git diff --check` 通过。
- 本阶段仍是下载后离线一致性校验，不证明客户 OIDC、PostgreSQL/RLS、备份恢复、对象存储 retention 或跨租户拒绝已在真实环境成功；这些必须由受控 runner 生成 evidence envelope 和执行回执。

### 整体方向反思

- 发布链已经具备组装时和下载后的双重边界，且 intake manifest 不再是可被重新计算顶层 hash 绕过的单点信任来源。
- 当前继续增加本地 fixture 的边际价值已经降低；下一阶段应把真实客户联演的结果、失败处置和变更审批结构化沉淀，避免“测试通过”被误读为“生产验收通过”。

### 下一阶段入口

1. 增加客户联演验收记录 schema/CLI，绑定 release batch、tenant、artifact hashes、失败/重试/撤销/回滚和责任人。
2. 将验收记录纳入 bundle/archive/reconciliation 的可选强制门禁，并在运营中心仅展示安全摘要。
3. 在两个租户的受控 runner 执行真实下载与访问拒绝演练，使用验收记录回填 production 默认门禁决策。

## 2026-10-06 第 131 阶段：客户联演验收记录与对账绑定

### 已实施

- 新增 `customer-pilot-acceptance-v1` hash-only artifact 与 CLI，固定 target、release id、release batch、tenant、操作人、独立批准人、最终结论和 artifact SHA-256。
- 验收记录支持 `passed`、`failed`、`retry`、`revoked`、`rollback_*` 事件，但只保存事件类型、UTC 时间、责任人和短说明，不复制客户 payload、凭据、数据库输出或对象存储路径。
- `reconcile_release_evidence` 增加可选 `--customer-acceptance`；会校验验收记录哈希、批次、租户、release id 和其声明的当前 artifact hash，production 目标要求 `decision=accepted`。
- GitHub Actions 增加 `customer_acceptance` 输入、artifact safety 检查、下载后 reconciliation 参数传递和验收记录上传；客户 Runbook 与模板同步更新。

### 验证与边界

- 客户验收与 reconciliation 专项：`17 passed`；包含篡改、租户/批次漂移、production conditional 阻断和责任分离校验。
- 全量后端：`845 passed, 1 skipped, 148 subtests passed`。
- 前端类型检查、8 个前端测试、生产构建、Python compileall、workflow YAML 解析和 `git diff --check` 均通过。
- 验收记录是客户真实联演的责任与结果索引，不会伪造或升级 OIDC、PostgreSQL/RLS、备份恢复、对象存储 retention、跨租户拒绝等外部事实。

### 整体方向反思

- 产品闭环从“生成和校验证据”进一步延伸到“由客户责任人签收真实联演结果”，更适合企业试点、审计和路演场景。
- 该记录必须在客户受控 runner 产生；本地 fixture 只能验证格式和阻断逻辑，不能替代客户审批或生产上线结论。

### 下一阶段入口

1. 为验收记录增加运营中心安全摘要投影，并与 release chain schema version 一起提供 API contract 测试。
2. 在受控双租户 runner 执行真实下载、错误租户拒绝、撤销和回滚演练，回填验收事件。
3. 根据客户联演结果决定 production 是否默认强制验收记录、signed preflight、retention 和独立复核。

## 2026-10-06 第 132 阶段：客户联演验收的运营投影

### 已实施

- `backend.release_readiness` 增加客户验收安全投影：仅返回状态、decision、操作人/批准人、事件类型、失败摘要和 acceptance hash，不返回 rationale、客户 payload、凭据、路径或原始探针结果。
- 运营 API 通过 `PILOT_CUSTOMER_ACCEPTANCE_PATH` 挂载验收记录；production 的 conditional/rejected、批次/租户/release 漂移会进入 release chain failure codes。
- Operations Center 的 Release Chain 卡片新增“客户联演验收”状态，区分未挂载、已接受、有条件接受和需整改，并显示有限失败摘要。
- `.env.example`、README、前端 `ReleaseReadiness` 类型与 GitHub Actions 输入保持同步。

### 验证与边界

- release readiness、验收记录和 reconciliation 定向测试：`35 passed`（包含运营 API contract 投影）。
- 全量后端：`847 passed, 1 skipped, 148 subtests passed`；release readiness 专项为 `21 passed`。
- 前端 `npm run typecheck`、Vitest `8 passed`、生产构建、Python compileall、workflow YAML 解析和 `git diff --check` 均通过。
- 运营投影只做安全展示和阻断传播，不执行客户环境操作，也不把挂载验收文件等同于真实依赖已成功；真实事实仍必须来自客户受控 runner。

### 整体方向反思

- 发布链现在覆盖“证据生成、签名信任、组装、下载对账、客户签收、运营投影”六个可审计边界，产品叙事已从功能演示提升到企业交付治理。
- 下一步的主要价值不在继续增加本地模拟，而在双租户、撤销/回滚、保留策略和身份依赖的真实联演，并据此冻结生产默认门禁。

### 下一阶段入口

1. 用客户受控 runner 生成双租户联演包，验证错误租户下载和 acceptance/reconciliation 均阻断且不泄露 artifact。
2. 形成撤销、回滚、retention 到期和 key rotation 的事件链验收记录，并纳入客户变更审批。
3. 依据真实联演回执确定 production 默认强制项，更新 Runbook、workflow defaults 和路演验收材料。

## 2026-10-06 第 133 阶段：客户联演验收接入正式发布门禁

### 已实施

- `scripts.pilot_release_gate` 新增 `--customer-acceptance` 和 `--require-customer-acceptance`，校验验收记录的 target、release id、release batch、tenant 与 readiness/bundle/archive 的 SHA-256 绑定。
- 显式启用客户验收门禁时，缺失记录直接阻断；production 目标提供记录时必须为 `decision=accepted`，conditional/rejected 不会被升级为通过。
- GitHub Actions `Platform Quality` 增加 `require_customer_acceptance` 输入，并在 Enforce Release Gate 传递客户验收记录；保留原有可选兼容行为，便于 pilot 逐步切换。
- 增加 CLI 门禁正向/缺失验收回归与 workflow contract/template 检查。

### 验证与边界

- 发布门禁与证据 CI 专项：`21 passed`。
- 全量后端：`850 passed, 1 skipped, 148 subtests passed`；前端类型检查、8 个前端测试、生产构建、Python compileall、workflow YAML 解析和 `git diff --check` 均通过。
- 本阶段只强化本地门禁和 artifact 绑定，不伪造客户联演结论；真实 production 默认是否强制验收，仍需客户受控 runner、独立审批和变更单共同确认。

### 整体方向反思

- 客户验收记录已经从“对账后的运营展示”进入“可选正式发布门禁”，发布链责任边界更加清晰。
- 当前剩余的关键风险不是本地代码缺口，而是外部依赖证据是否真实、可追责、可撤销以及是否跨租户隔离；下一阶段应优先获取这些受控环境事实。

### 下一阶段入口

1. 在客户受控 runner 执行双租户下载/拒绝演练，使用同一 acceptance、bundle、archive 和 reconciliation 运行 gate。
2. 将 trust key rotation/revocation、retention 到期、撤销和回滚事件写入客户变更系统并摄取 hash-only event log。
3. 依据真实回执更新 workflow production 默认值和客户路演验收清单。

## 2026-10-06 第 134 阶段：客户验收纳入独立复核回执

### 已实施

- `release_review_receipt` 支持 `customer_acceptance_hash`，独立复核人可以把客户联演验收记录绑定到同一份 review receipt。
- `reconcile_release_evidence` 在提供客户验收记录时，会要求 review receipt 绑定相同 hash；记录缺失、替换或 review receipt 漂移都会阻断。
- `pilot_release_gate` 在验收门禁启用时同时校验 review receipt 的 acceptance hash，避免复核人只批准 readiness 而未确认客户联演结论。
- Runbook 补充 review receipt 的 `--customer-acceptance` 参数；原有没有客户 artifact 的 readiness-only 流程保持兼容。

### 验证与边界

- review receipt、发布门禁和 reconciliation 专项：`36 passed`。
- 全量后端：`851 passed, 1 skipped, 148 subtests passed`；前端类型检查、8 个前端测试、生产构建、Python compileall 和 `git diff --check` 均通过。
- 本阶段只验证 hash 绑定和责任链完整性，不把 review receipt 当作 OIDC、RLS、备份恢复、retention 或跨租户访问成功的替代证据。

### 整体方向反思

- 客户验收现在同时受到“客户责任人签收”和“独立复核人确认”两道治理约束，发布门禁的责任边界更接近企业审计要求。
- 下一阶段应优先完成真实双租户联演和撤销/回滚事件回填，再决定是否将该绑定从可选策略升级为 production 默认强制。

### 下一阶段入口

1. 在客户受控 runner 生成同一批次的两个租户验收记录，验证 gate、reconciliation 和 review receipt 均拒绝跨租户拼接。
2. 摄取真实 trust key rotation/revocation、retention 到期和 rollback event log，并保留变更单引用。
3. 根据客户审批记录更新 production workflow 默认门禁策略。

## 2026-10-06 第 135 阶段：OIDC/备份 envelope 与执行回执的 hash 绑定

### 已实施

- `customer_execution_receipt` 增加可选 `expected_evidence_hashes`，当 OIDC 或 backup check 为 passed 时，可要求其 `evidence_hash` 精确指向本批次 intake manifest 中已接受 envelope 的 SHA-256。
- `verify_release_bundle` 和 `reconcile_release_evidence` 在 production 默认启用该交叉校验；pilot 可通过 `--require-intake-evidence-binding` 或 GitHub Actions 同名输入启用。
- customer execution chain 在生成阶段复用同一绑定校验，避免重试链中的 passed attempt 引用未摄取或跨租户证据。
- Runbook、workflow contract 和回归测试已同步更新；哈希绑定只验证 artifact 关系，不执行或伪造 OIDC、备份恢复或数据库操作。

### 验证与边界

- OIDC/备份、execution receipt/chain、bundle、reconciliation 和 workflow contract 专项：`52 passed`。
- 全量后端：`853 passed, 1 skipped, 148 subtests passed`；前端类型检查、8 个前端测试、生产构建、Python compileall、workflow YAML 解析和 `git diff --check` 均通过。production 默认绑定策略只在提供 customer execution receipt/chain 时产生约束，旧的 readiness-only pilot 流程保持兼容。
- 当 production 只提供 execution chain 而未提供 latest receipt 时，bundle/reconciliation 会明确阻断，因为 chain 摘要本身无法证明最新 passed attempt 的 OIDC/备份 envelope hash。

### 整体方向反思

- 证据链现在不仅验证“回执格式正确”，还验证“回执引用的证据确实属于当前 intake manifest”，更接近真实客户验收而不是单纯的 hash-only 自洽。
- 仍不能据此推断 OIDC 登录、备份恢复或 RLS 实际成功；真实性、执行人和外部系统审计仍需客户受控 runner 提供。

### 下一阶段入口

1. 在真实客户环境生成 OIDC/备份 envelope 与 execution receipt，验证跨批次、跨租户和替换 envelope 都被绑定校验阻断。
2. 把同一绑定结果写入 review receipt、custody manifest 和 customer acceptance，形成完整的责任链。
3. 基于真实失败样本决定 pilot 是否默认开启 intake evidence binding。

## 2026-10-06 第 136 阶段：下载与组包阶段重新验证 intake envelope 受信签名

### 已实施

- `validate_intake_manifest` 新增 `trusted_directory` 与 `require_trusted_signature` 参数，对每个 accepted envelope 重新校验签名算法、签名正文、公钥指纹、Ed25519 签名以及受信目录中的 key 状态和有效期。
- `verify_release_bundle` 和 `reconcile_release_evidence` 将同一套校验接入下载后/重新组包路径；production 默认要求受信签名目录，pilot 可通过 `--require-intake-trusted-signature` 显式启用。
- 无签名 production envelope、未知/撤销/过期 key、签名正文或签名值被篡改时，manifest 校验会返回明确失败原因，不会仅凭 envelope hash 放行。
- 新增有效签名、生产缺失受信目录和签名篡改回归用例，保持既有 pilot 未签名 fixture 的兼容性。

### 验证与边界

- intake、bundle、reconciliation、受信目录专项：`52 passed`。
- 本阶段仅强化离线 artifact 的密码学完整性与信任根复核，不证明客户 KMS、OIDC、备份恢复或跨租户隔离在真实环境中执行成功；生产仍必须提供客户受控 runner 生成的签名 envelope 和可信目录哈希。

### 整体方向反思

- 组包和对账不再默认信任 readiness 阶段的验签结果，发布链形成“生成时验签、组包时复核、下载后再复核”的纵深防护，符合企业交付与审计场景的证据链要求。
- 当前主要剩余风险转向真实密钥目录分发、轮换/撤销事件和双租户受控联演，而不是继续堆叠本地模拟证据。

### 下一阶段入口

1. 在客户受控 runner 验证 trust key rotation/revocation、目录哈希漂移和 envelope 过期的完整事件链。
2. 将签名复核结果绑定到 custody、review receipt 和 customer acceptance，确保责任链覆盖原始 envelope。
3. 以真实联演失败样本决定 pilot 的签名门禁默认值，并同步路演验收清单。

## 2026-10-06 第 137 阶段：生产对账强制完整 intake 复核输入

### 已实施

- `reconcile_release_evidence` 对 production 明确要求受信签名目录；即使 bundle 自身带有 trust-directory hash，也不会在对账端省略目录文件。
- production 对账只要提供 intake manifest，就必须同时提供 `evidence_dir`，以便重新读取每个 accepted envelope 并执行签名、密钥生命周期、租户和批次校验。
- 缺少 trust directory 或 envelope 目录时返回独立失败原因，避免将 manifest/bundle 的 hash 对账误报为客户证据已完成复核。
- 新增 production 输入不完整的回归测试，pilot 兼容路径不变。

### 验证与边界

- intake、bundle、reconciliation 专项：`49 passed`；第 136 阶段完整专项累计 `52 passed`。
- 此门禁只验证交付包是否具备可复核的签名材料，不替代客户受控 runner 对 KMS、OIDC、备份恢复和双租户隔离的实际执行。

### 整体方向反思

- 发布链现在拒绝“只有摘要、没有可重新验证原件”的生产对账输入，证据治理从自洽 hash 提升为可复核 artifact 集合。
- 后续优先级应转向真实客户 runner 的密钥轮换/撤销和跨租户下载演练；继续增加本地 fixture 的边际收益已经很低。

### 下一阶段入口

1. 在真实受控环境验证轮换前后 key、撤销 key、过期 envelope 与 trust-directory hash 漂移的对账行为。
2. 将 envelope 复核结果摘要绑定 custody、review receipt 和 customer acceptance。
3. 依据真实失败样本冻结 production 与 pilot 的签名/对账默认策略。

## 2026-10-06 第 138 阶段：独立复核回执绑定 intake envelope 哈希

### 已实施

- `release_review_receipt` 支持 `customer_evidence_hashes`，可将 OIDC/backup accepted envelope 的 SHA-256 映射写入独立复核回执，并在 hash 漂移或缺失时阻断。
- `verify_release_bundle` 与 `reconcile_release_evidence` 在启用 intake evidence binding 时，要求 review receipt 绑定同一组 envelope hashes；CLI 增加 `--intake-manifest` 以便从 manifest 生成映射。
- 复核回执仍只保存 kind 与摘要，不复制客户 payload、token、数据库结果或文件路径；现有 pilot 未启用绑定的流程保持兼容。
- 增加回执正向、漂移和“声明但未提供 bundle 证据”回归测试。

### 验证与边界

- release review、bundle、reconciliation 专项：`45 passed`。
- 该阶段只完善 artifact 责任链，不能把 review receipt 视为客户 OIDC、备份恢复、KMS 或 RLS 操作本身的证明；这些仍需受控 runner 的原始签名 envelope。

### 整体方向反思

- 证据链已覆盖 envelope 生成/复核、执行回执、独立复核、客户验收和 custody 的关键摘要关系，适合形成企业客户路演中的“可审计交付闭环”。
- 继续扩展本地治理字段的收益有限；下一阶段应以真实客户联演产生的 key rotation、跨租户拒绝和撤销/回滚事件为输入，校验这些默认门禁在现实流程中的可操作性。

### 下一阶段入口

1. 组织受控 runner 的双租户 production rehearsal，并把两租户 envelope、execution、review、acceptance 和 custody 统一绑定。
2. 摄取 key rotation/revocation、retention 到期、rollback 的 hash-only event log，验证过期证据无法重新组包。
3. 根据实际操作时长和失败处置反馈，优化 workflow 参数、Runbook 和路演演示路径。

## 2026-10-06 第 139 阶段：release event log 生命周期状态机

### 已实施

- `release_event_log.verify_release_event_log` 新增可配置生命周期校验：`published` 后才能进入撤销或回滚流程，`rollback_approved` 前不能执行 rollback，`rollback_executed` 后才能记录 restored，`rollback_failed`/`restored` 才能回到 active 状态。
- `verify_release_bundle`、`reconcile_release_evidence` 和 `customer_pilot_release` 对 production 默认启用生命周期校验；pilot 可使用 `--require-event-lifecycle` 显式启用。
- 保留原有事件哈希链、时间顺序、签名目录、release/batch/tenant 绑定；生命周期失败会以独立 failure code 返回，不会改变原始客户事件内容。
- 新增合法完整回滚链与“未审批即执行”阻断测试。

### 验证与边界

- event log、bundle、reconciliation、pilot release 专项：`48 passed`。
- 生命周期状态机只判断客户提交事件的顺序一致性，不证明 rollback、restore、KMS 或部署系统真的执行成功；真实执行仍必须由客户 runner 生成 signed receipt。

### 整体方向反思

- 发布治理从“事件存在且不可篡改”进一步提升到“事件语义不能绕过审批状态”，更适合授信/评级平台的生产变更审计和路演展示。
- 下一阶段仍应以真实客户变更系统事件为准，验证事件缺失、重复投递、key rotation 和跨租户拼接在实际工作流中的失败处置。

### 下一阶段入口

1. 用真实客户变更单导出完整 published/revoke/rollback/restore 事件链，验证 production 默认门禁。
2. 将 lifecycle failure code 纳入 customer acceptance、review receipt 和运营健康看板。
3. 根据真实事件缺失/重试样本完善事件摄取 Runbook 和告警规则。

## 2026-10-06 第 140 阶段：运营投影暴露生命周期失败码

### 已实施

- `backend.release_readiness` 在 production 运营投影中启用 release event lifecycle 校验，与 bundle/reconciliation 使用同一状态机。
- lifecycle 失败会在 `release_chain.failure_codes` 中增加 `event_lifecycle_invalid`，同时保留受限的失败摘要；不暴露客户路径、原始 payload、签名公钥或凭据。
- Operations Center 继续沿用既有 release chain 展示，因此客户路演和运维人员能直接看到“事件日志被阻断”的具体责任类别，而不需要读取服务器日志。
- 增加 production 非法回滚顺序的运营投影回归测试。

### 验证与边界

- release readiness、event log 专项：`28 passed`。
- 运营投影只呈现安全摘要和建议动作，不自动执行撤销或回滚；真实操作仍需变更单、客户 runner 和独立审批。

### 整体方向反思

- 平台已经形成从证据验证到可操作失败分类的闭环，能够支撑企业客户演示“为什么阻断、下一步由谁处理”。
- 当前仍不应把本地状态机当作客户变更系统的事实来源；下一阶段应验证真实事件导出、重复投递和跨租户错误事件的摄取行为。

### 下一阶段入口

1. 增加 event log 重复投递/幂等校验，并把重复 event_id 与生命周期冲突区分为不同 failure code。
2. 在真实客户变更系统演练事件缺失、重试和撤销后恢复，回填 acceptance/review receipt。
3. 根据运营人员反馈优化 Operations Center 的失败分类筛选和路演演示数据。

## 2026-10-06 第 141 阶段：重复事件投递的独立失败分类

### 已实施

- 保持 release event log 对重复 `event_id` 的 fail-closed 校验，不把重复事件悄悄合并或覆盖原始事实。
- Operations Center 的 `release_chain.failure_codes` 新增 `event_duplicate`，与 `event_lifecycle_invalid`、通用 `event_log_blocked` 分开，便于运维定位重复投递、生命周期冲突和其他完整性错误。
- retention 生成、有效期和到期阻断逻辑已完成审计，本阶段未重复实现客户对象存储能力，避免把本地时间字段误报为真实 retention lock。
- 增加重复 event_id 的运营投影回归测试。

### 验证与边界

- release readiness、event log、archive 专项：`36 passed`。
- `event_duplicate` 只是对客户提交事件的校验分类，不代表客户消息系统已经完成幂等消费；真实重复投递仍需客户变更系统或 runner 提供证据。

### 整体方向反思

- 证据链现在能把“不可篡改”“生命周期不合法”“重复投递”三类问题分开呈现，降低企业客户试点中的排障成本。
- retention、幂等消费和跨系统事件一致性仍属于外部依赖事实，下一阶段应通过真实 runner 验收，而不是继续扩大本地模拟。

### 下一阶段入口

1. 在真实客户事件源演练重复投递、乱序投递和重试，确认平台只接受可证明的最终链。
2. 将 `event_duplicate`、`event_lifecycle_invalid` 纳入客户 acceptance/review receipt 的失败摘要绑定。
3. 验证 retention 到期后 archive、custody、reconciliation 和运营投影的一致阻断结果。

## 2026-10-06 第 142 阶段：客户验收绑定 release-chain failure code

### 已实施

- `customer-pilot-acceptance-v1` 新增可选 `acknowledged_failure_codes`，客户责任人可明确声明已知悉并处置的 `event_duplicate`、`event_lifecycle_invalid` 等失败码。
- `verify_acceptance` 校验 failure code 格式、重复项和 hash；CLI 增加 `--acknowledge-failure-code`，Runbook 与模板同步更新。
- Operations Center 安全投影显示已声明处置码；conditional 验收若未覆盖当前链路失败码会增加 `customer_acceptance_missing_failure_ack`，accepted 验收在链路仍失败时会增加 `customer_acceptance_unexplained_failure`。
- 不复制客户 payload、token、数据库结果、原始路径或签名公钥；failure code 只作为责任链摘要。

### 验证与边界

- acceptance、release readiness、reconciliation、release gate 专项：`57 passed`。
- 全量后端：`862 passed, 1 skipped, 148 subtests passed`；前端类型检查、8 个测试、生产构建、Python compileall、Workflow YAML、验收模板 JSON 和 `git diff --check` 均通过。
- failure code acknowledgement 只证明责任人声明已知悉/处置，不证明外部 OIDC、备份、KMS、RLS 或 retention 操作成功。

### 整体方向反思

- 客户验收从“签收 artifact”进一步提升为“对阻断原因负责”，更接近企业试点上线和审计场景。
- 真实客户联演仍是最后事实来源；本地测试不会把 accepted 或 acknowledged 字段当成外部依赖成功的替代品。

### 下一阶段入口

1. 在真实 runner 生成带 failure code 的 conditional/rejected acceptance，验证与 review receipt、custody、reconciliation 的一致性。
2. 演练 retention 到期、event duplicate、lifecycle conflict 的完整阻断和责任人处置闭环。
3. 根据客户操作反馈完善 Operations Center 的 failure code 筛选和路演演示说明。

## 2026-10-06 第 143 阶段：customer execution receipt 声明检查范围

### 已实施

- `customer_execution_receipt-v1` 支持 `required_checks` scope 声明；production receipt 必须明确声明本次 runner 承诺覆盖的检查集合。
- bundle、reconciliation 和 execution chain 校验会将 receipt scope 与发布门禁要求精确比较，缺失、未知、重复或少检查项都会阻断。
- pilot 继续兼容历史未声明 scope 的 receipt，但显式追加的 required check 仍会按现有规则严格校验。
- 该 scope 只声明检查范围，不生成或推断 OIDC、数据库/RLS、备份恢复、对象存储或 runtime identity 的实际结果。
- 新增 production scope 正向和漂移阻断测试，并保持历史 pilot chain fixture 可用。

### 验证与边界

- execution receipt、execution chain、bundle、reconciliation 专项：`50 passed`。
- scope 声明仍必须由客户受控 runner 生成并签名；本地校验只确认“声明范围与发布策略一致”，不会把 scope 声明当作执行成功。

### 整体方向反思

- 证据链现在同时具备“结果、来源、签名、租户/批次、检查范围”五类绑定信息，减少客户交付中漏跑关键依赖的风险。
- 下一步价值最高的是在真实客户 runner 中生成带 scope 的 signed receipt，并验证 scope 漂移、重试和撤销链的实际运维行为。

### 下一阶段入口

1. 在真实 production rehearsal 中生成 OIDC/database/backup scope receipt，验证跨租户和 scope 漂移均被阻断。
2. 将 scope 摘要安全投影到 customer acceptance、review receipt 和路演验收清单。
3. 基于真实 runner 反馈决定是否把 pilot 的 scope 声明也升级为默认必需。

## 2026-10-06 第 144 阶段：execution chain 传播 receipt 检查范围

### 已实施

- execution chain 的每个 execution summary 现在保留 receipt 的 `required_checks` 安全列表，便于审计和运营定位本次 runner 声明的检查范围。
- production chain 默认要求每份 receipt 声明完整的 `oidc`、`database`、`backup_restore` scope，并在 receipt、chain summary 和发布策略之间做集合精确比对。
- `verify_execution_chain` 支持显式 `require_declared_scope`，bundle 与 reconciliation 对 production 传入该门禁；pilot 继续兼容未声明 scope 的历史 receipt。
- 新增 production scope 正向、scope 漂移阻断、summary 传播和 pilot 历史兼容回归测试。

### 验证与边界

- execution receipt、execution chain、bundle、reconciliation 专项：`53 passed`（含本阶段新增 3 个 chain 回归测试）。
- scope 只证明客户 runner 声明了计划覆盖的检查集合，不证明 OIDC、数据库/RLS、备份恢复或对象存储操作真实成功；真实结果仍必须来自受控 runner 生成的原始 signed receipt。
- 尚未把 pilot scope 升级为强制项，避免无迁移计划地破坏历史试点材料。

### 整体方向反思

- 证据链的摘要现在能回答“这次执行声称检查了什么”，与“检查结果是什么”“由谁签名”“属于哪个租户/批次”形成更完整的可审计交付关系。
- 本地 scope 门禁的边际收益已经有限；后续应优先验证真实 runner 的 scope 生成、签名轮换、跨租户拒绝和失败重试，而不是继续增加无法代表外部事实的模拟数据。

### 下一阶段入口

1. 将 execution scope 摘要投影到 customer acceptance、review receipt 和 Operations Center，保持只展示安全摘要。
2. 为 scope 漂移和缺失增加统一 failure code，并验证 acceptance/reconciliation 的责任链绑定。
3. 准备一份双租户 production rehearsal fixture，供客户联演时替换为真实 signed receipt，不把 fixture 当作客户验收事实。

## 2026-10-06 第 145 阶段：Operations Center 展示 execution chain scope

### 已实施

- 后端 release readiness 增加可选 `PILOT_CUSTOMER_EXECUTION_CHAIN_PATH` 摄取入口，对 execution chain 做租户、批次、目标和生产 scope 复核。
- 运营投影只保留链状态、声明的 `required_checks`、尝试次数、最新执行标识、签名策略、每次执行的状态/生命周期和受限失败摘要，不暴露客户路径、原始 payload、token 或公钥。
- execution chain 阻断/无效分别进入 `customer_execution_chain_blocked` 或 `customer_execution_chain_invalid` failure code，并沿用 customer acceptance 的失败责任链。
- Operations Center 的 Release Chain 增加“客户执行链”和“检查范围”栏目；环境示例和 Compose 两个服务入口同步配置。
- 新增 release readiness 安全投影、scope 传播和无效链路分类回归测试。

### 验证与边界

- release readiness 专项：`26 passed`；前端类型检查通过。
- 该投影只能说明平台验证了客户提交的 hash-only chain 及其声明范围，不能证明 OIDC、数据库/RLS、备份恢复或签名密钥轮换已在客户环境成功执行。
- 没有配置 execution chain 时维持 `not_configured`，不会因为尚未接入真实客户 runner 而伪造“通过”。

### 整体方向反思

- 运营界面现在能把“客户执行链是否挂载”“本次声称检查了哪些依赖”“失败责任码是什么”放在同一条发布链上，路演时可以演示从声明到验收的可追溯关系。
- 下一步不宜继续扩张展示字段；应将 scope 摘要绑定到 review receipt 和 acceptance artifact hash，并用双租户真实 rehearsal 验证跨租户拒绝、scope 漂移和重试链。

### 下一阶段入口

1. 在 `release_review_receipt` 和 `customer_pilot_acceptance` 中加入可选的 execution scope 摘要哈希绑定，防止“验收看过的范围”和实际 chain 不一致。
2. 为 bundle/reconciliation 增加该绑定的正向与漂移阻断测试，保持 pilot 旧材料兼容。
3. 准备双租户 production rehearsal 的最小操作清单，并明确哪些证据必须由客户 runner 提供。

## 2026-10-06 第 146 阶段：execution scope 绑定 review 与 acceptance

### 已实施

- `customer_execution_chain` 新增稳定的 scope summary/hash：只包含 target、required checks、attempt count、execution id 和每次 scope，不包含客户原始 payload。
- `release_review_receipt` 支持 `customer_execution_scope_hash`，production bundle 在存在 execution chain 时要求 review receipt 绑定同一 scope；pilot 仍保持旧回执兼容。
- `customer_pilot_acceptance` 支持同名 scope hash，production reconciliation 会将验收记录与当前 execution chain 精确比对，漂移会阻断。
- bundle artifacts 记录 scope hash；reconciliation 同时校验 bundle 声明、当前 chain、review receipt 和 acceptance 的一致性。
- 新增 acceptance/review scope 正向与漂移阻断测试，并确认既有 pilot bundle/reconciliation fixture 不需要迁移。

### 验证与边界

- acceptance、review、bundle、reconciliation、release readiness 专项：`78 passed`。
- scope hash 只能证明责任链看过同一份非敏感范围摘要，不能替代客户 runner 的 signed receipt、OIDC/database/backup 实际结果或独立复核。
- production 旧材料若没有 scope hash 会在启用 execution chain 时阻断，需要客户重新生成 review/acceptance；pilot 旧材料继续按兼容策略运行。

### 整体方向反思

- 发布链现在把“检查范围声明”贯穿到 chain、bundle、独立复核和客户验收，降低了运营人员只看结果哈希而遗漏范围漂移的风险。
- 这类本地责任链已经接近合理上限；下一阶段重点应从代码扩展转向双租户生产联演、密钥轮换和失败重试的可操作 Runbook，验证系统在真实证据缺失时是否能清晰阻断。

### 下一阶段入口

1. 增加双租户 production rehearsal 的 hash-only fixture 生成器和校验命令，明确 fixture 仅用于演示/联演准备。
2. 在 CI contract 中要求 production bundle/reconciliation 传递 scope hash，避免未来调用方漏接参数。
3. 更新客户试点 Runbook：把 scope 漂移、签名轮换、重复投递和跨租户失败码放入同一处置表。

## 2026-10-06 第 147 阶段：双租户 production rehearsal 准备工具

### 已实施

- 新增 `scripts/customer_rehearsal_fixture.py`，生成恰好两个租户的 production rehearsal 结构模板，固定 required checks 为 `oidc`、`database`、`backup_restore`。
- fixture 中的 execution chain 明确为 `blocked`、`attempt_count=0`，带有 `fixture_only` 和 `prohibited_for_release` 标志，不产生任何“通过”结果，也不接受客户凭据、路径或原始 payload。
- 每个租户模板包含 runner、跨租户拒绝、scope 比对和独立验收的操作清单，便于客户联演时替换为真实 signed receipt。
- CI contract 测试固定检查 bundle、reconciliation、review receipt、acceptance 四个责任链都保留 `customer_execution_scope_hash`，避免未来调用方漏接范围绑定。

### 验证与边界

- 新增 rehearsal fixture 和 CI contract 测试；fixture 只是一份不可发布的准备材料，不能直接喂给 production release gate。
- 该工具不执行 OIDC、数据库、备份恢复、RLS 或对象存储探针，不生成客户签名，也不代表任何客户环境已通过。

### 整体方向反思

- 平台已经有可演示的“结构模板→真实 runner→scope 绑定→独立复核→客户验收”路径，下一步重点是把操作顺序交给客户实际执行，而不是继续在本地补造成功样本。
- 生产化判断仍以客户双租户联演的 signed evidence 为准；本地 fixture 只能帮助发现漏项和防止误把准备文件当证据。

### 下一阶段入口

1. 将 rehearsal fixture 的操作清单同步进 `docs/customer-pilot-release-runbook.md`，形成失败码、责任人和重试入口的单页表。
2. 为真实 runner 产生的双租户 chain 增加跨租户拼接阻断测试，确保 tenant_id 不能在 chain、review、acceptance 之间漂移。
3. 完成全量后端/前端/静态验证并保存第 147 阶段上下文，再评估是否需要真实客户联演输入才能继续。

## 2026-10-06 第 148 阶段：交付流程同步与整体偏离审计

### 已实施

- 将 rehearsal fixture、scope summary hash、production review/acceptance 绑定和“fixture 不得发布”的操作顺序写入 `docs/customer-pilot-release-runbook.md` 与 README。
- 复核环境变量、Compose、Operations Center 类型和后端投影入口保持一致；未发现把客户路径、token、原始 payload、公钥或本地 fixture 当作运营事实的新增泄露路径。
- 本轮阶段记录已连续补齐 144 至 148，明确每阶段的实施项、验证结果、外部依赖边界和下一阶段入口，后续可从第 149 阶段继续。

### 最终验证

- 后端全量：`873 passed, 1 skipped, 148 subtests passed`。
- 前端：`npm run typecheck` 通过，`8 passed`，生产构建通过。
- Python `compileall`、证据模板 JSON、Workflow YAML、`git diff --check` 全部通过。

### 整体方向反思

- 当前开发方向没有偏离供应商风险评级/授信/模型治理平台目标：核心交付价值集中在指标、规则、模型和可审计发布链，而不是继续堆不可验证的外部系统模拟。
- 本地代码和 CI 已覆盖“如何校验与阻断”；真实客户 OIDC、PostgreSQL/RLS、备份恢复、KMS、对象存储 retention、跨租户拒绝和双租户重试仍必须由客户受控 runner 提供 signed evidence，不能由本地阶段自动完成或宣称完成。
- 因此第 149 阶段的启动条件应是拿到真实客户 rehearsal 输入或明确的受控 runner 合同；在此之前继续扩展本地门禁的收益低于完成一次真实联演。

### 下一阶段入口

1. 使用两个真实租户执行 production rehearsal，提交带 scope、签名、租户和批次绑定的 receipt/chain。
2. 用真实失败样本验证跨租户拼接、密钥轮换、scope 漂移、重复投递和撤销/回滚链的处置时长。
3. 根据联演结果决定 production scope 强制策略、客户 acceptance SLA 和 Operations Center 告警优先级。

## 2026-10-06 第 149 阶段：双租户 execution chain 统一验证

### 已实施

- 新增 `scripts.verify_customer_rehearsal`，一次性校验两个 production chain 的租户数量、release batch、target、required checks、受信签名目录和全局 execution_id 唯一性。
- 双租户验证只输出 hash-only summary；每个租户保留 chain hash、scope hash、attempt count、latest execution id 和签名状态，不读取或复制客户原始 payload，也不执行外部探针。
- production receipt/chain 缺失 `tenant_id` 现在直接阻断，避免在调用方忘记传 expected tenant 时把未绑定证据当作通过。
- chain/receipt 模板补齐 `required_checks`；新增跨租户拼接、缺失 tenant、双租户重复 execution id、受信签名要求和模板 contract 测试。
- Runbook/README 增加真实双租户 chain 验证命令，fixture 仍明确禁止进入 release gate。

### 验证与边界

- 本阶段定向测试：`32 passed`（含不同租户重试次数但 scope 相同的兼容回归）。
- 全量后端：`882 passed, 1 skipped, 148 subtests passed`；前端类型检查、`8 passed`、生产构建、Python compileall、Workflow YAML、证据模板 JSON 和 `git diff --check` 均通过。
- 双租户验证器在没有 trusted directory 时会保持 blocked；测试中的 unsigned chain 只用于验证校验逻辑，不代表 production evidence。
- 跨租户唯一性只能覆盖提交到验证器的两份 chain；客户数据库/RLS 是否真正拒绝跨租户读取，仍需客户 runner 提供 signed evidence。

### 整体方向反思

- 平台现在可以把双租户联演从“人工逐份检查”收敛为一个可重复的 hash-only 验收步骤，且不扩大敏感数据进入平台的范围。
- 继续本地扩展验证器的收益已经下降；下一阶段应优先接入真实客户 chain 和失败样本，测量签名轮换、重试、撤销/回滚及跨租户拒绝的实际处置时长。

### 下一阶段入口

1. 使用真实受信目录和两个真实租户 signed chain 运行 `verify_customer_rehearsal --strict`。
2. 将 rehearsal verification hash 纳入 customer acceptance/review receipt 的 artifact 清单，验证下载后再次对账。
3. 根据真实失败码和 SLA 反馈调整 production gate 的必需检查集合与 Operations Center 告警排序。

## 2026-10-06 第 150 阶段：双租户 rehearsal verification 贯穿发布责任链

### 已实施

- `customer-production-rehearsal-verification-v1` 增加报告级完整性校验：验证版本、canonical hash、production target、release batch、生成/过期时间、两个不同租户、required checks、chain/scope hash、受信签名状态和 trusted directory 绑定。
- release bundle、独立 review receipt、archive custody、下载后 reconciliation 和 production customer acceptance 现在绑定同一 rehearsal verification hash；文件缺失、替换、过期、租户/批次或信任目录漂移都会阻断。
- `customer_pilot_release` 自动登记 `customer-rehearsal-verification` archive artifact；GitHub Actions 增加相应输入、组装、artifact safety、对账和独立上传契约。
- pilot 流程保持兼容，只有 production 双租户联演传入该报告；证据模板保持 `status=blocked`、`signatures_verified=false`，明确禁止把本地模板当作客户执行事实。
- README、客户试点 Runbook、review/acceptance 模板和 CI contract 已同步更新。

### 验证与边界

- rehearsal、review、bundle、release assembly、reconciliation、acceptance 和 CI contract 专项：`75 passed`。
- 全量后端：`887 passed, 1 skipped, 148 subtests passed`；前端类型检查、`8 passed`、生产构建、Python compileall、Workflow YAML、证据模板 JSON 和 `git diff --check` 均通过。
- verification 报告只证明两份已提交 chain 的结构、签名目录和责任链哈希一致，不证明客户 OIDC、PostgreSQL/RLS、备份恢复、KMS、对象存储 retention 或跨租户访问控制已真实成功。

### 整体方向反思

- 双租户联演结果现在从独立校验输出贯穿到组包、复核、保管、对账和客户验收，已形成可追责的企业交付闭环，没有偏离指标、规则、模型和授信决策平台的生产化目标。
- 本地继续添加同类 hash 字段的收益已经很低。下一阶段应把重点放在客户验收时效、阻断处置和运营告警优先级，或者直接接入真实客户 signed rehearsal；在缺少真实外部输入时必须维持 blocked/unknown，而不能自动宣称 production ready。

### 下一阶段入口

1. 为 production customer acceptance 定义可配置的提交时限和处置时限，输出明确的 overdue failure code，并在 Operations Center 安全展示。
2. 用真实双租户 signed rehearsal report 运行 assembly、下载后 reconciliation 和 acceptance，记录签名轮换、重试及跨租户拒绝的实际耗时。
3. 根据真实 SLA 数据再决定 workflow 是否默认强制 rehearsal verification 与 customer acceptance，避免用本地假设冻结客户生产策略。

## 2026-10-06 第 151 阶段：客户验收 SLA 与运营阻断闭环

### 已实施

- 增加可选部署策略 `PILOT_CUSTOMER_ACCEPTANCE_SUBMISSION_SLA_HOURS` 和 `PILOT_CUSTOMER_ACCEPTANCE_REMEDIATION_SLA_HOURS`；未取得客户批准前保持为空，不内置假定时限。
- 提交 SLA 优先以 release archive 的 `generated_at` 为稳定起点，缺少 archive 时依次使用 preflight/readiness 时间；conditional/rejected 的整改 SLA 以客户验收记录 `accepted_at` 起算。
- release chain 安全投影新增提交、整改、起点和到期状态；迟交、缺失且逾期、整改逾期或策略不可计算分别生成 `customer_acceptance_submission_overdue`、`customer_acceptance_remediation_overdue`、`customer_acceptance_sla_invalid` failure code 并阻断。
- Operations Center 新增“验收 SLA”栏目，只显示按时/待完成/逾期、到期时间和策略状态，不展示验收理由或客户原始证据；前端类型、环境示例、Compose、README 和客户试点 Runbook 已同步。
- 浏览器端到端检查发现并修复未挂载 release event log 时缺少空 `failures` 数组导致运营工作区崩溃的问题；后端现在返回稳定空结构，前端同时兼容旧投影。

### 验证与边界

- release readiness、customer acceptance 和 CI contract 专项：`45 passed`。
- 全量后端：`892 passed, 1 skipped, 148 subtests passed`；前端类型检查、`8 passed`、生产构建、Python compileall、Compose/Workflow YAML、证据模板 JSON 和 `git diff --check` 均通过。
- 浏览器在桌面 `1280×720` 与窄屏 `390×844` 实测：Release Chain、验收 SLA 和 pending 状态可见，无整页或字段卡片水平溢出，修复后未进入错误边界。
- 当前环境未安装 `docker`，因此不能运行 `docker compose config`；已完成 Compose YAML 解析和环境变量结构检查。SLA 只衡量平台已挂载时间锚点与验收记录的时效，不证明真实客户依赖、审批工单或整改动作已经发生。

### 整体方向反思

- 本阶段把证据完整性进一步转化为可运营的责任时限和明确告警，服务于企业客户试点交付、审计和路演，没有转向与指标、规则、模型、评级授信主目标无关的功能堆叠。
- SLA 当前只在运营发布链投影中阻断，尚未写入离线 bundle/reconciliation 的策略输入；这避免在客户未批准时改变交付契约，但也意味着 production workflow 的强制策略仍需真实客户 SLA 决策。
- 可继续自动完成的本地高价值工作已接近边界。真实 OIDC、PostgreSQL/RLS、备份恢复、KMS、对象存储 retention、双租户 signed rehearsal 和客户 SLA 数值仍必须由受控环境提供，不能由本地代码或测试替代。

### 下一阶段入口

1. 在客户批准 SLA 后，将同一策略作为显式输入接入 production reconciliation/release gate，并绑定策略引用或审批单，而不是使用隐藏默认值。
2. 用真实双租户 signed rehearsal 记录验收提交、失败重试和整改耗时，校准 Operations Center 告警优先级。
3. 若暂时没有真实客户输入，优先补充发布链前端组件级测试与 API schema contract，避免继续新增低收益的本地证据字段。

## 2026-10-06 第 152 阶段：发布链前端组件契约回归

### 已实施

- 为 Operations Center 的 Release Chain 和 Release Event Log 摘要组件增加可直接渲染的命名导出，不改变页面路由或业务行为。
- 新增服务端静态渲染契约测试，固定客户验收 SLA 的 pending/到期展示，并确认页面不会渲染原始 `rationale`。
- 新增旧 API 兼容回归：release event log 未携带空 `failures/timeline` 数组时，组件仍应展示“未挂载事件日志”，不能再次触发整页错误边界。

### 验证与边界

- 前端：`2` 个测试文件、`10 passed`，TypeScript 类型检查和生产构建通过。
- Python compileall 与 `git diff --check` 通过；本阶段只增加前端组件契约测试，后端全量基线沿用第 151 阶段的 `892 passed, 1 skipped, 148 subtests passed`。
- 测试验证安全投影的渲染契约，不替代真实浏览器、客户身份或外部依赖验收；桌面和窄屏浏览器验证已在第 151 阶段完成。

### 整体方向反思

- 本阶段修补的是“测试通过但运行时仍可能崩溃”的真实工程风险，提升可维护性和路演稳定性，没有扩张低价值功能面。
- 当前本地开发已到明确外部依赖门槛：继续自动生成 production evidence、客户 SLA 数值或 signed rehearsal 会制造错误事实，反而偏离企业级风控平台的可信目标。

### 下一阶段启动条件

1. 客户确认验收提交/整改 SLA 数值及审批单引用，才能把该策略接入离线 reconciliation/release gate。
2. 提供两个真实租户、受信公钥目录和 signed execution chain，才能执行 production rehearsal、签名轮换和跨租户拒绝验收。
3. 提供客户环境的 OIDC、PostgreSQL/RLS、备份恢复、KMS/对象存储证据后，才能冻结 production workflow 默认门禁并宣布对应能力就绪。

## 2026-10-08 第 153 阶段：客户验收 SLA 策略全链路治理

### 已实施

- 新增 `customer-acceptance-sla-policy-v1` 校验与封存工具，验证 target、tenant、审批引用、生效窗口、批准状态、1-8760 小时时限和 canonical policy hash；模板固定为 `draft`、时限为 `0`，不能直接进入发布链。
- customer acceptance、独立 review receipt、bundle、archive custody、下载后 reconciliation 和 release gate 绑定同一 policy artifact hash；文件缺失、替换、过期、租户/目标漂移或未获批准都会阻断。
- release gate 以 archive `generated_at` 作为提交 SLA 唯一起点，并检查迟交和 conditional/rejected 整改逾期；不内置提交或整改小时数。
- Operations Center 支持 `PILOT_CUSTOMER_ACCEPTANCE_SLA_POLICY_PATH`，只投影 policy ref/hash、生效窗口和时限；批准 policy 优先于旧 hours 环境变量，二者不一致按策略漂移阻断。
- GitHub workflow 已接入 policy 的组包、安全扫描、reconciliation、最终 gate 和独立 artifact 上传；README、Runbook、Compose、环境示例、前端类型和组件契约同步更新。
- bundle 增加 preflight tenant 前置校验，修复“组包通过但下载后 reconciliation 因租户不一致失败”的契约缺口。

### 验证与边界

- SLA policy、acceptance、review、bundle、assembly、reconciliation、release gate、运营投影和 CI contract 专项：`131 passed`。
- 后端全量：`905 passed, 1 skipped, 148 subtests passed`；前端类型检查、`10 passed` 和生产构建通过。
- Python `compileall`、Workflow/Compose YAML、证据模板 JSON 和 `git diff --check` 通过；当前环境没有 `docker` 命令，因此没有本地执行 `docker compose config`，仅完成结构解析。
- policy 只证明 artifact 中的批准声明和时限契约被一致绑定，不证明外部审批系统、客户责任人或实际整改动作真实发生。测试中的 approved policy 仅是 fixture，不是客户批准事实。

### 整体方向反思

- 本阶段消除了 SLA 在环境变量、验收记录和离线发布链之间的策略漂移，直接服务客户试点交付、责任时限和审计，没有改变指标、规则、模型及授信决策的核心产品定位。
- 发布证据链的本地完整性已接近合理上限。继续增加 hash 字段的边际收益低于市场化黄金路径的真实浏览器验收、客户接入和核心配置易用性；下一阶段回到可销售产品的端到端旅程。

### 下一阶段入口

1. 为“方案首页 -> 企业导入 -> 指标/评分 -> 规则命中 -> 额度/账期 -> 决策解释”建立可重复的浏览器黄金路径验收和稳定测试数据。
2. 优先覆盖三类结果（自动准入、人工复核、拒绝）及 Champion/Challenger 对比，确保演示重置后结果可复现。
3. 真实 OIDC、PostgreSQL/RLS、备份/KMS/对象存储和双租户 signed rehearsal 仍等待客户受控环境输入，不以本地 fixture 宣称生产就绪。

## 2026-10-08 第 154 阶段：市场化黄金路径与真实种子集成修复

### 已实施

- 为制造业稳健供应商、优质渠道客户和优先支持科创企业补齐既有指标组合要求的变更与负面新闻字段；没有虚构外部查询结果，所有记录仍标记为固定合成演示数据。
- 固定回放和制造业场景现在稳定覆盖自动准入、人工复核、拒绝三类结论；稳健制造业样本完整度为 100%，连续 10 次执行结果与证据哈希一致。
- 浏览器真实初始化发现指标工厂边界缺陷：灌入 201 项已发布指标后，无显式 `scorecard_type` 的通用/制造业模型会错误评估整个指标池，导致自动准入率降为 0%。现已把“可治理指标池”与“模型绑定指标组合”分离，行业模型只评估自身显式或默认选定指标，空配置的指标池预览仍可评估全部指标。
- 增加真实种子顺序回归：灌入完整指标池后，固定回放仍必须同时存在自动、复核和拒绝结果；未绑定的新指标不得隐式改变已发布模型结论。
- 首页在租户没有实时客商、审批或资料台账时改用固定演示口径，不再同时展示“42 笔回放”和“0 户/0 万/0 单”；演示额度明确标注“回放估算，非生产敞口”。
- 修正演示高风险口径：25 是 42 笔模型回放中的高风险结论数，不再错误标为 25 户；实时模式仍按客商户数展示。

### 验证与边界

- 浏览器在独立迁移库和完整开发种子上验证：API 已连接，固定回放 42 笔，自动准入率 14%、人工复核率 43%、拒绝/禁入率 43%；制造业三故事分别为自动准入、人工复核和禁入。
- 同一稳健制造业故事通过页面连续执行 10 次，唯一证据哈希保持为同一值；桌面 1280 宽和移动端 390x844 均无整页水平溢出，移动端未发现可见文本截断。
- 临时清空业务台账后，首页显示 14 户固定合成样本、演示建议额度、25 笔高风险结论和 18 笔人工复核结论，并明确非生产口径；随后已恢复临时库种子。
- 指标工厂与销售演示专项：`27 passed`；后端全量：`908 passed, 1 skipped, 148 subtests passed`。
- 前端类型检查、`12 passed` 和生产构建通过；Python compileall、演示数据 JSON 和 `git diff --check` 通过。
- 固定回放没有真实表现标签，风险捕获率、KS 和混淆矩阵继续明确不可计算；演示额度、评级分布和三类结论均不能当作客户生产收益或审批事实。

### 整体方向反思

- 本阶段直接强化了“数据 -> 指标组合 -> 模型 -> 规则 -> 评级/额度/账期 -> 解释证据”的市场化黄金路径，没有偏离指标配置、评分卡、规则引擎和授信决策主线。
- 最大收获不是增加页面元素，而是发现了指标池扩容会隐式改变已发布模型的集成风险。成熟产品必须将指标上架与模型绑定分开治理，否则丰富指标池反而会破坏模型稳定性。
- 当前路演数据和核心计算已可复现，但首次启动仍依赖人工正确设置后端/前端认证、API 路径、迁移与四类种子命令；这会继续造成“服务已启动但页面不可用”的交付风险。

### 下一阶段入口

1. 将迁移、开发租户、客商、指标与规则种子以及黄金路径 smoke check 收敛为可重复的演示初始化命令，失败时给出明确原因。
2. smoke check 必须验证三类决策、42 笔回放、固定证据一致性和 API/前端必要环境契约，不能只检查进程端口。
3. 保持 production 默认 OIDC、禁止自动建表和禁止默认业务库写入；演示初始化只能在显式 development 与隔离数据库中运行。

## 2026-10-08 第 155 阶段：受约束的一键演示初始化与业务 smoke check

### 已实施

- 新增 `scripts.bootstrap_sales_demo`，以一条命令完成空库 Alembic 升级、开发租户、客商主数据、指标工厂和规则中心种子，并在完成后执行黄金路径业务验收。
- 命令必须同时提供隔离 SQLite 文件路径和 `--confirm-development-demo`；默认 `data/platform.db`、不存在的父目录、SQLite URI、非文件目标、冲突的 production/OIDC 环境变量、自动建表或不一致的 `DATABASE_URL` 均会在写库前拒绝。
- smoke check 不只检查表和进程：固定验证 3 个租户、42 条租户客商记录、201 项已发布指标、32 项未启用科创占位、25 条规则、4 个规则集、3 条管线和当前 Alembic head。
- 业务验收固定覆盖制造业稳健/关注/高风险三故事、42 笔回放、三类结果比例、证据重复性和无标签证据降级；任何一项失败都会使初始化命令失败。
- 输出包含后端与前端必要启动契约，明确前端必须同时使用 `VITE_AUTH_MODE=dev`、同源 `/api/v1` 和对应后端代理，避免再次出现“页面已启动但认证/API 地址错误”。
- README 已将该命令设为首次演示的优先路径，并保留逐步迁移和种子命令作为排障入口。

### 验证与边界

- 在全新 `/private/tmp` 隔离库真实执行成功：Alembic revision 为 `20261001_0118`，三类故事分别为 AAA 自动准入、B 人工复核、D 禁入，固定回放为 42 笔，自动/复核/拒绝比例为 14%/43%/43%。
- 新增端到端子进程测试，覆盖缺少确认标志、生产环境冲突、首次初始化、同库重复初始化和稳定证据哈希；重复执行不会重复创建客商、规则、规则集或管线版本。
- 初始化专项连同指标/销售演示回归：`30 passed`；后端全量：`911 passed, 1 skipped, 148 subtests passed`。
- 前端类型检查、`12 passed` 和生产构建通过；Python compileall 与 `git diff --check` 通过。
- 初始化器只生成 development/dev 的合成演示环境，不启动生产服务，不创建真实客户租户，不配置 OIDC、PostgreSQL/RLS、备份、KMS 或对象存储，也不构成客户验收或生产就绪证据。

### 整体方向反思

- 本阶段减少了路演与试点准备的人工步骤，并把成功标准从“端口能打开”提升为“指标、模型、规则和三类授信结论可重复计算”，直接服务可销售和可交付目标。
- 安全边界没有放松：生产默认仍是 OIDC，API 仍禁止自动建表，默认历史数据库仍禁止种子写入；便捷性只存在于显式确认的隔离开发环境。
- 当前 smoke check 仍主要调用领域构建器。它能发现模型与指标集成问题，但尚未覆盖认证、租户授权、HTTP schema、租户主数据解析和同步 Decision API 的组合路径。

### 下一阶段入口

1. 在初始化后的隔离库上增加租户原生 API smoke：认证、客商查询、同步决策和证据返回必须使用同一真实 FastAPI 路由与租户授权链。
2. 用已种子的租户主数据执行自动、复核和拒绝样本，确认结果与固定演示口径一致，且跨租户读取仍被拒绝。
3. 保持 smoke 只处理合成数据；真实客户导入、字段映射和生产授权仍需客户数据合同与受控环境。

## 2026-10-08 第 156 阶段：租户原生 Decision API 黄金路径验收

### 已实施

- 一键演示初始化现在通过真实 FastAPI 路由验证 `GET /auth/me`、`GET /counterparties`、`GET /decisions/contract`、`POST /decisions` 和 `GET /decisions/{request_id}`，不再只依赖领域构建器结果。
- smoke 从当前租户 Decision contract 解析 general 模型及其绑定管线，显式固定模型和管线版本；request id 绑定模型 resolution hash、版本与管线配置指纹，资产变化后会生成新的验收请求。
- 主租户固定校验 `erp-integration-sandbox` 身份上下文和 14 条租户客商数据，并使用已种子的稳健、关注、高风险企业分别验证自动准入、人工复核和禁入三类结论。
- 每类请求立即重复执行，要求命中幂等结果且 trace id、请求/输入/资产/结果/trace/evidence 哈希全部保持不变；同库再次运行初始化时继续复用同一不可变证据。
- 使用 `dev-integration-alt` 读取主租户专属 request id 时必须返回 `404 DECISION_NOT_FOUND`，避免通过响应差异泄露另一租户的决策是否存在。
- 初始化 JSON 新增 `tenant_api` 摘要，输出认证租户、客户端、客商数量、契约版本、固定模型/管线、三类决策与跨租户拒绝结果，便于区分种子、鉴权、资产解析和隔离故障。

### 验证与边界

- 初始化子进程测试覆盖首次初始化、同库重复初始化、三类真实 API 决策、幂等证据稳定和第二租户读取拒绝：`3 passed`。
- 初始化、指标工厂、销售演示、Decision API 和客商主数据专项：`44 passed`。
- 后端全量：`911 passed, 1 skipped, 148 subtests passed`；前端 TypeScript 类型检查、`12 passed` 和生产构建通过。
- Python `compileall` 与 `git diff --check` 通过。测试仍有 Starlette `TestClient/httpx` 和 Alembic legacy path separator 弃用预警，未在本业务阶段扩大依赖升级范围。
- smoke 使用 `TestClient` 经过完整 FastAPI 依赖、鉴权和数据库会话链，但仍是同进程合成演示验收；它不证明反向代理、TLS、真实 OIDC、PostgreSQL/RLS、外部网络、备份、KMS 或客户数据已经可用。

### 整体方向反思

- 本阶段把“可重复算出结果”提升为“已登记租户能通过正式 API 契约取得固定版本、可幂等、不可跨租户读取的结果”，直接增强路演、客户联调和后续企业交付可信度。
- 领域构建器和 HTTP API 两层 smoke 同时保留是合理的：前者快速定位指标/模型计算问题，后者覆盖认证、主数据、资产解析、持久化和隔离；二者目的不同，不是重复测试。
- 当前缺口已从本地计算正确性转向运行进程与浏览器之间的部署接线。继续增加同进程断言的收益有限，下一阶段应验证实际监听端口、前端代理和页面身份模式是否与初始化输出一致。

### 下一阶段入口

1. 增加针对已启动后端的只读/受控远程 smoke，验证 health、认证、契约和已初始化资产，不在未知目标上自动写入决策。
2. 将前端代理目标、认证模式和后端数据库身份做成可见但不泄密的运行时诊断，减少“页面能打开但接错 API/数据库”的路演故障。
3. 真实 OIDC、PostgreSQL/RLS 和客户网络验收仍等待受控环境输入；本地 dev token 与 SQLite smoke 不得作为生产通过事实。

## 2026-10-08 第 157 阶段：可见的工作区运行时接线诊断

### 已实施

- 新增需租户认证的 `GET /api/v1/health/workspace`，只返回后端环境、认证模式、当前租户/客户端、数据库类型、连接状态和 Alembic head 对齐状态，不返回连接串、凭据、密钥或业务数据。
- 前端每次加载或切换身份时读取运行时诊断；桌面侧边栏区分 API 连接中断、环境降级、环境阻断和正常连接，并显示实际的开发/测试/预发布/生产、DEV/OIDC、数据库类型和租户。
- 连接诊断失败不会阻断已有业务页面加载；认证或核心工作区加载失败仍按原有错误路径处理，避免辅助诊断成为新的单点故障。
- 一键演示初始化纳入运行时诊断校验，要求 scope 与主租户集成客户端一致、环境为显式 `development/dev`、数据库处于 ready 且迁移已到当前 head。
- README 增加工作区诊断接口、认证要求和非敏感边界说明。

### 验证与边界

- 诊断接口测试覆盖未认证 401、真实租户认证、数据库迁移对齐和响应防泄露；初始化、health、销售演示及 Decision API 专项：`33 passed`。
- 前端新增运行时状态组件契约，覆盖正常接线和连接中断；TypeScript 类型检查、`14 passed` 和生产构建通过。
- 后端全量：`913 passed, 1 skipped, 148 subtests passed`；Python `compileall` 与 `git diff --check` 通过。
- 在独立 SQLite 演示库和真实 `uvicorn + Vite proxy` 上完成浏览器验收：桌面 `1280` 宽显示“开发 · DEV · SQLITE · tenant-demo-hengxin”，迁移已对齐；窄屏 `390x844` 无整页横向溢出、标题和身份控件无重叠。
- 诊断只说明当前进程声明、已认证 scope 和 live database migration 状态；development/SQLite 明确显示为开发环境，不证明生产 OIDC、PostgreSQL/RLS、TLS、反向代理或外部依赖已验收。

### 整体方向反思

- 本阶段没有新增业务概念，而是让现有指标、模型、规则和决策能力更可部署、可定位，直接降低路演和试点最常见的“前端可打开但后端/数据库/身份接错”风险。
- 把诊断放在常驻侧边栏而非新增大页面，保持了操作型平台的信息密度；移动端侧边栏按既有规则折叠，核心业务布局未因运维信息受损。
- 当前浏览器验收证明了本机这一组进程接线正确，但仍依赖人工打开页面观察。下一阶段应提供只读的实际端口 smoke 命令，既可探测后端直连，也可探测 Vite/Nginx 同源代理，且不得在未知目标上创建决策或业务数据。

### 下一阶段入口

1. 增加只执行 GET 的运行中工作区 smoke，校验 health、租户认证、运行时诊断、客商读取和 Decision contract，可用前端同源 `/api/v1` 作为目标验证代理链。
2. token 只从显式环境变量读取，不写入命令行、报告或错误信息；非本机 HTTP 目标必须拒绝，远程目标只允许 HTTPS。
3. 真实客户域名、证书、OIDC token 和租户预期值仍必须由客户受控环境提供，缺失时保持未验收而非自动降级为通过。

## 2026-10-08 第 158 阶段：运行中前端代理到租户 API 的只读 smoke

### 已实施

- 新增 `scripts.smoke_running_workspace`，对已运行后端直连地址或前端同源 `/api/v1` 代理固定执行 5 个 GET：health、auth/me、health/workspace、counterparties 和 decisions/contract。
- 探针必须显式提供期望租户；逐项校验 API 服务身份、认证租户/客户端、后端认证模式、数据库迁移 head、客商租户隔离和可用模型/管线目录，避免只凭 200 状态误判。
- 探针保证 `read_only=true`，不调用同步决策、审批、导入、种子或任何写接口；报告只保留 host、检查状态和安全摘要，不输出令牌、完整 URL、端口或响应原文。
- token 只从 `--token-env` 指定的全大写环境变量读取。带凭据、query 或 fragment 的 URL 在联网前拒绝；HTTP 只允许 localhost/127.0.0.1/::1，远程目标必须使用 HTTPS。
- README 增加通过前端代理执行开发 smoke 的命令示例，并明确客户远程目标的 HTTPS 与受控令牌要求。

### 验证与边界

- 新增测试覆盖固定 GET 路径、令牌防泄露、非本机 HTTP/query 拒绝、租户漂移和 DEV/OIDC 模式漂移；与 health、初始化专项合计 `15 passed`。
- 使用真实 Vite `5196 -> 8004` 代理和隔离演示库执行成功：5 项检查全部 passed，租户 `tenant-demo-hengxin`、客户端 `erp-integration-sandbox`、14 条客商、7 个模型、3 条管线、SQLite 及 migration-at-head 均符合预期。
- 后端全量：`916 passed, 1 skipped, 148 subtests passed`；本阶段沿用第 157 阶段前端 TypeScript、`14 passed`、生产构建和真实浏览器验收结果。
- Python `compileall` 与 `git diff --check` 通过。探针只证明指定时点、指定 endpoint host 和 token scope 的只读契约，不证明 TLS 配置质量、OIDC 签发链、PostgreSQL/RLS、备份恢复、KMS 或客户网络长期稳定。

### 整体方向反思

- 从第 154 阶段开始的市场化黄金路径现在形成完整本地闭环：真实种子与模型组合稳定、受约束初始化、租户 API 与幂等隔离、页面运行时诊断、实际前端代理只读探针。它直接服务路演、POC 和交付排障，没有偏离指标配置、评分卡、规则引擎和授信决策主线。
- 本地继续增加模拟生产证据或更多 hash 字段的边际收益已经很低。下一阶段的专业性不应来自伪造“生产就绪”，而应来自真实客户域名、OIDC、PostgreSQL/RLS 和数据合同下的失败样本、延迟和责任闭环。
- 目前仍有 Starlette `TestClient/httpx` 与 Alembic `path_separator` 弃用预警；它们是明确的依赖维护项，但没有影响 916 项业务回归，不应在缺少独立升级窗口时与客户试点功能混合变更。

### 下一阶段启动条件

1. 客户提供受控 HTTPS 域名、OIDC 测试身份和期望 tenant/client scope 后，用本阶段只读探针执行真实代理链验收，并封存脱敏结果。
2. 客户提供 PostgreSQL 测试实例和 RLS 策略后，执行双租户写入/读取拒绝、并发幂等和迁移回滚演练；SQLite 结果不得替代该阶段。
3. 客户确认字段映射、标签定义、审批 SLA 和至少一批脱敏历史样本后，再校准评分卡、规则阈值、Champion/Challenger 和监督指标；无标签数据继续保持 `non_supervised`。

## 2026-10-08 第 159 阶段：运行中工作区 smoke 证据摄取与发布链绑定

### 已实施

- `scripts.smoke_running_workspace` 增加 `development/pilot/production` 目标契约和拒绝覆盖的 `--output`，输出 `running-workspace-smoke-v1` 脱敏 payload；固定保留 observation 时间、host、transport、tenant/client、运行时摘要和六项检查，不记录令牌、完整 URL、端口或响应正文。
- pilot/production 探针在联网前要求非本机 HTTPS，并在运行时强制 OIDC、PostgreSQL、迁移 head 对齐和目标环境匹配；pilot 仅接受 staging/production，production 只接受 production。development/dev/SQLite 可以用于本机排障，但不能升级为客户验收证据。
- readiness 新增必需的 `workspace_smoke` 客户证据，严格校验只读声明、安全引用、目标、transport、环境、认证、数据库和完整检查状态；本地或 blocked payload 保持 invalid/failed，不按其它证据推断通过。
- customer evidence intake 新增固定输入 `workspace-smoke.payload.json` 和输出 `workspace-smoke.json`。pilot 现在必须同时接受 OIDC 与 workspace smoke，production 还必须接受 backup；strict 模式继续保持全有或全无，不落地半套 envelope。
- intake manifest 复核新增 kind/output 对应、重复 kind、必需 entry 是否 accepted、payload schema/tenant/target 的重新校验，避免只验证 envelope hash 却遗漏当前门禁语义。
- customer execution receipt/chain、bundle、reconciliation、review receipt、双租户 rehearsal 和 CI 统一加入 `workspace_smoke` 检查及 intake envelope hash 绑定；模板、README、客户发布 Runbook 和 workflow 传递路径同步更新。

### 验证与边界

- workspace smoke、customer intake、readiness、execution receipt/chain、bundle、reconciliation 和 rehearsal 专项：`131 passed`；新增 strict 缺失 workspace 和 target 漂移原子拒绝测试另行通过。
- 后端全量在修复两处旧 fixture 后通过：`921 passed, 1 skipped, 148 subtests passed`；前端 TypeScript、`14 passed` 和生产构建通过。
- Python `compileall`、11 份 evidence template JSON、Workflow/Compose YAML 和 `git diff --check` 通过。
- 在全新隔离 SQLite 演示库启动真实后端后执行 development smoke：transport、health、auth、runtime、counterparties、decision contract 全部 passed，读取 14 条客商、7 个模型和 3 条管线，迁移处于 head；服务随后已停止。
- 上述真实执行仍明确标记为 `development/dev/SQLite/local_http`，不能被 pilot/production intake 接受。客户 HTTPS、OIDC、PostgreSQL/RLS、备份、KMS、对象存储和签名回执仍需客户受控环境产生，平台没有伪造通过事实。

### 整体方向反思

- 本阶段把第 158 阶段的诊断工具接入可审计发布链，解决了“命令运行通过但发布包没有绑定该结果”的交付断层；它提升的是试点可信度和可运营性，没有改变指标、评分卡、规则和授信决策主线。
- 将 workspace smoke 设为 pilot 必需证据是合理的：仅有 OIDC 登录成功不能证明同源代理、租户 scope、数据库、迁移和核心资产目录指向同一套客户运行环境。
- 发布证据链在本地可实现部分已经较完整。继续增加形式化 hash 的收益低于客户字段映射、首批数据质量、模型校准和业务验收旅程；下一阶段应回到客户数据接入和核心配置可用性，同时保持外部依赖未执行即 blocked。

### 下一阶段入口

1. 建立“客户字段字典 -> 平台标准字段/指标 -> 转换规则 -> 数据质量门槛 -> 导入批次”的可复用接入合同，避免每个试点靠线下表格解释。
2. 在现有企业导入与指标工厂上增加映射预检、必填/枚举/单位/时间口径诊断和可下载的脱敏差异报告；不自动修正高风险字段。
3. 将通过的数据合同版本绑定到模型回放、评分卡校准和 Decision API 证据，确保同一客户数据口径可追溯，而不是只验证文件成功入库。

## 2026-10-10 第 160 阶段：版本化客商数据合同与批次质量证据

### 已实施

- 新增 `counterparty-master-v1` 客商主数据合同，统一发布 16 个标准字段的业务用途、数据类型、必填性、枚举和单位；申请/当前额度明确使用人民币元，账期明确使用自然日，平台不对客户来源单位做隐式推断或换算。
- 新增 `GET /api/v1/counterparties/import-contract`，按既有客商导入权限返回合同版本、合同哈希、文件限制、原子提交策略、未知字段保留策略和质量门禁，企业客户身份不可读取。
- 每次预检生成并持久化 `counterparty-import-quality-v1` 报告，包含必填映射覆盖率、必填值完整率、无效率、来源字段、未映射字段、逐字段完整度/来源类型、聚合问题、门禁结论和规范化报告哈希。
- 导入请求哈希绑定数据合同版本，预检哈希绑定完整质量报告；审计摘要保留合同版本和质量报告哈希，防止同一批次在字段口径变更后被静默复用。
- 新增 Alembic `20261008_0119` 迁移，为历史批次回填空质量报告；前端对历史空报告显式显示“未生成”，不伪造新口径结果。
- 客商导入工作台新增可展开的标准字段目录和批次质量面板，展示质量门禁、未映射但已保留字段、聚合问题及报告哈希，桌面与窄屏沿用同一操作路径。
- README 同步记录合同接口、质量门禁、单位边界和持久化证据。

### 验证与边界

- 客商导入与迁移基线专项：`19 passed, 93 subtests passed`；覆盖合同权限、字段用途/枚举/单位、质量报告、哈希绑定、历史迁移和 schema 收敛。
- 后端全量：`922 passed, 1 skipped, 148 subtests passed`；前端 TypeScript 类型检查、`14 passed` 和生产构建通过。
- Python `compileall` 与 `git diff --check` 通过。仍保留既有 Starlette `TestClient/httpx` 和 Alembic legacy `path_separator` 弃用预警，未在本阶段混入依赖升级。
- 使用迁移到 `20261008_0119` 的全新隔离 SQLite 演示库启动真实后端与 Vite 代理；页面成功读取 16 字段合同，并对包含一个未知字段的样本生成门禁通过报告：必填映射 100%、必填值完整 100%、无效率 0%，未知字段 `legacy_grade` 明确保留。
- 浏览器在默认桌面尺寸和 `390×844` 窄屏下均无整页、导入面板、合同目录或质量报告横向溢出，控制台无 warning/error；临时服务已停止，测试数据仅存在隔离临时库。
- 质量报告证明格式、映射和字段级完整度符合当前合同，不证明来源真实性、客户业务口径已签字、金额单位已由客户确认或数据足以校准模型；这些仍需要客户数据责任人和真实样本证据。

### 整体方向反思

- 本阶段把“文件能导入”提升为“客户数据按明确口径进入并生成可复验质量证据”，直接服务后续指标计算、评分卡校准、规则回放和授信决策，没有偏离核心产品目标。
- 合同目录和质量报告放在现有导入工作台，而不是新建孤立的数据治理页面，减少试点实施人员在字段字典、导入任务和错误回执之间切换；历史批次不回算新报告，保持证据时间边界。
- 当前合同覆盖主数据和模型常用原始域，但还没有把某一客户已确认的数据合同版本冻结到回放数据集和 Decision API 输入证据。下一阶段应完成这一绑定，否则“同一字段名、不同客户口径”仍可能在模型验证环节产生歧义。

### 下一阶段入口

1. 将客商数据合同版本与质量报告哈希绑定到可复用的客户回放数据集快照，禁止缺少通过报告的批次进入评分卡校准或 Champion/Challenger 客户验证。
2. 为回放准备度提供可见门禁：区分数据格式通过、标签不可用、观察窗未成熟、关键指标缺失和业务口径未确认，不把无标签样本包装成监督验证。
3. 在客户受控环境接入真实字段字典和脱敏样本后生成合同差异清单；客户单位、标签定义和转换规则仍必须显式确认，平台不得自动推断为已验收。

## 2026-10-10 第 161 阶段：客户回放数据质量证据与验证准备度

### 已实施

- 回放快照新增不可变 `source_evidence`，可绑定已原子提交的客商导入批次；平台重新校验当前质量报告版本、报告哈希、预检哈希和质量门禁，不能只信任前端传入的批次编号。
- 新增 `GET /api/v1/rule-center/governance/replay-data-sources`，按当前租户列出可绑定质量来源及不合格原因；跨租户批次继续按不存在处理。
- 固化快照时校验全部样本主体均属于绑定批次，并将合同版本、质量报告哈希、源文件哈希、预检哈希及主体匹配摘要写入快照内容哈希。
- 新增 `replay-validation-readiness-v1`：区分开发回放与客户验证候选，逐项记录质量证据、标签、观察时间、脱敏和业务口径确认状态；条件不完整时明确标记 `non_supervised`，不包装为监督验证。
- Champion/Challenger 新增 `require_quality_evidence` 门禁并在前端默认启用；未绑定已通过数据合同的快照禁止进入客户双模型验证。
- 修复质量报告真实性缺陷并将修正口径升级为 `counterparty-import-quality-v2`：必填字段继续按规范化有效值统计，可选字段改按原始来源路径统计；空字符串、空对象和空数组不再被平台默认值误计为客户已提供数据。历史 `v1` 原样保留但不能进入当前严格模型验证。
- 规则中心数据资产表单增加验证用途、质量批次和业务口径引用，快照列表展示验证准备度；回放 JSON 编辑器字号修正为可读的 `11px`。

### 验证与边界

- 客商导入、回放数据集、双模型比较及受影响评分卡专项通过；后端全量为 `927 passed, 1 skipped, 148 subtests passed`。
- 前端 TypeScript 类型检查、`14 passed` 和生产构建通过；Python `compileall` 与 `git diff --check` 通过。
- 在迁移到 `20261010_0120` 的独立 SQLite 库启动真实后端与 Vite 代理，页面成功显示 `STAGE161-UI-SOURCE`、客户验证候选、业务口径引用和默认启用的质量证据门禁。
- 真实 API 以仅含四个必填字段和空 `external` 的样本复验：必填覆盖率为 100%，`requested_limit`、`financial`、空 `external` 等可选字段完整度均为 0%，未再使用模型默认值冒充来源数据。
- 浏览器默认桌面尺寸和 `390×844` 窄屏均无整页横向溢出，质量来源与双模型门禁可正常操作，控制台无 warning/error。
- 质量绑定只证明指定批次按当前数据合同通过并与快照主体一致；不证明客户字段真实性、业务定义已由真实责任人签字、标签观察窗已成熟或模型具备生产表现。业务口径引用目前是受控引用字符串，仍需客户审批系统提供真实记录。

### 整体方向反思

- 本阶段把数据合同从导入环节延伸到模型验证，解决了“文件质量通过但回放样本来源不明”的断层，直接服务指标、评分卡和 Champion/Challenger 主线。
- 默认阻断未绑定质量证据的双模型验证，比继续增加演示指标更接近成熟风控产品：模型结论必须能回答使用了哪批数据、什么合同版本以及为何具备监督验证资格。
- 当前回放证据已有来源绑定，但同步 Decision API 仍只冻结规范化输入哈希，尚未公开输入来自哪个已验证批次。下一阶段应把同一质量来源证据延伸到在线决策 trace，同时保持手工/合成数据为未验证状态。

### 下一阶段入口

1. 为同步 Decision API 增加输入质量证据声明、复验和 trace 绑定；使用平台客商时自动识别最近一次有效导入来源，内联输入必须显式指定来源。
2. 支持调用方要求 `require_quality_evidence`，缺少或篡改质量证据时在执行模型前阻断，并把质量证据纳入幂等请求和最终证据哈希。
3. 在接入沙箱展示合同版本、质量报告哈希及证据等级；历史手工/种子客商继续显示未绑定，不推断为客户验证通过。

## 2026-10-10 第 162 阶段：同步 Decision API 输入质量证据链

### 已实施

- 同步 Decision API 请求新增 `input_evidence`，支持声明客商导入批次并要求强制质量证据；该声明进入请求哈希和幂等边界，旧请求在默认空声明下仍可兼容重放。
- 平台客商自动查找当前租户最近一次可验证导入来源；直接 JSON 输入必须显式绑定批次。平台重新校验批次已原子提交、质量报告为当前 `counterparty-import-quality-v2`、报告哈希、预检哈希、质量门禁和主体归属。
- 新增当前画像一致性校验：导入后被人工修改的企业不能继续冒用旧批次证据；缺少、跨租户、主体不匹配、历史 `v1` 或陈旧证据均在模型和规则执行前以 `DECISION_INPUT_QUALITY_REQUIRED` 阻断。
- 输入 trace 固化合同版本、导入批次、质量报告哈希、来源哈希、预检哈希、验证状态和原因，并生成独立 `input_quality_hash`；该哈希进入审计摘要和最终 `evidence_hash`。
- Decision contract 升级为 `2026-10-10` 并公开质量门禁错误码。接入沙箱增加批次 ID、强制质量证据配置和结果证据条；历史执行缺少新字段时安全显示为未绑定。
- 批量任务保持非严格兼容设置，避免尚未接入批次证据的现有联调任务被无提示改变；后续由平台治理策略统一收紧，而不是依赖调用方永久自觉传参。

### 验证与边界

- 客商导入、回放数据集、双模型比较、同步 Decision API、异步任务和黄金路径专项：`49 passed`；后端全量：`929 passed, 1 skipped, 148 subtests passed`。
- 前端 TypeScript 类型检查、`14 passed` 和生产构建通过；Python `compileall` 与 `git diff --check` 通过。仍有既有 Starlette `TestClient/httpx` 和 Alembic legacy `path_separator` 弃用预警，本阶段未混入依赖升级。
- 在本地 development/dev/SQLite 与真实 Vite 代理上完成同步决策：已验证批次显示合同、报告哈希和独立质量证据哈希；手工种子客商明确显示未绑定。桌面 `1280` 与移动端 `390x844` 均无整页横向溢出，控制台无 warning/error。
- 当前规则中心本地库没有回放数据集，因此未伪造临时数据填充页面；历史 `v1` 不合格和当前 `v2` 可绑定的判定由回放专项测试覆盖。
- 本地 SQLite、开发令牌、合成企业和生成的哈希只证明实现与契约可执行，不证明客户来源真实性、业务口径签字、生产 OIDC/PostgreSQL/RLS 或模型生产表现已经验收。

### 整体方向反思

- 本阶段把“数据合同 -> 导入批次 -> 回放验证”延伸到在线决策，解决了客户路演与审计最关键的问题之一：某次评级、准入、额度或账期结论究竟使用哪批数据，以及该批数据是否通过当时的质量门禁。
- 为未绑定输入保留明确的非严格沙箱路径是必要的，但由调用方自行决定是否强制证据不够成熟；生产级平台应由租户和业务场景策略决定最低门禁，调用方只能请求更严格、不能自行放宽。
- 当前质量门禁验证整份合同和主体画像，尚未将所选模型/评分卡实际依赖字段与批次覆盖率联动。继续增加通用指标数量的收益低于先完成“这套资产对这笔输入是否可执行”的结构化准备度。

### 下一阶段入口

1. 增加平台治理的在线决策输入质量策略，按租户和业务场景确定 `optional/required`，调用方不得覆盖为更宽松模式；将有效策略快照和哈希写入 trace 与证据链。
2. 计算模型、评分卡和管线所需字段与当前输入/质量报告的覆盖情况，在执行前返回结构化准备度，区分缺少来源证据、关键字段缺失和画像已漂移。
3. 在接入沙箱展示“平台策略”和“调用方请求”的合并结果，避免一个布尔开关给客户造成调用方可以绕过生产门禁的误解。

## 2026-10-10 第 163 阶段：租户与场景治理的在线输入质量门禁

### 已实施

- 新增 `decision-input-quality-policy-v1`，在租户记录中持久化默认模式、四类场景覆盖、策略版本及规范化配置哈希；新 Alembic `20261010_0121` 为历史租户回填 v1 观察模式，保留既有联调兼容性。
- 平台管理员可在“租户与产品 -> 输入质量门禁”配置供应商准入、企业评级、额度与账期场景，或通过 `PATCH /api/v1/tenant-admin/tenants/{tenant_id}/decision-input-policy` 更新；修改需要租户乐观锁版本和变更依据，审计保存策略前后快照。
- 每笔新 Decision API 在模型执行前读取有效租户策略；最终模式由平台最低要求与调用方额外严格请求合并，`required` 不能被调用方传 `false` 绕过。未知业务场景继承默认门禁，不按未知场景自动放宽。
- 输入质量证据新增冻结策略快照，记录租户、策略版本、配置哈希、场景、平台/调用方/最终模式和 `caller_can_relax=false`，通过原有 `input_quality_hash` 与 trace hash 进入最终证据链。
- 策略结构或哈希异常会在执行及 contract/sandbox 查询时返回 `503 DECISION_INPUT_POLICY_INVALID`，不静默回退观察模式；contract 升级为 `2026-10-10-r2`。
- 策略变更不会改变历史幂等结果；尚未执行的异步项目按实际执行时的平台策略校验。前端明确展示这一边界和平台/调用方合并结果。
- 降级预检拒绝丢失已有治理策略；迁移保持 JSON 类型绑定，支持 SQLite 与 PostgreSQL 方言。修复租户页签被通用按钮样式覆盖的问题，窄屏改为三列多行。

### 验证与边界

- 策略、租户控制面、同步决策、异步任务、黄金路径和迁移专项：`41 passed, 101 subtests passed`；后端全量：`937 passed, 1 skipped, 156 subtests passed`。
- 前端 TypeScript、`16 passed`、production build、Python `compileall` 与 `git diff --check` 通过。新增前端组件契约覆盖场景说明、不可放宽边界、历史证据说明与空租户安全降级。
- 全新隔离 SQLite 库从空 schema 迁移到 `20261010_0121`，真实种子、三类黄金路径、租户 API 与跨租户读取拒绝均通过；共享开发数据库未升级或写入临时策略。
- 真实浏览器保存额度场景 `required` 后，策略升级到 v2；集成管理员未勾选额外严格开关时仍返回 `DECISION_INPUT_QUALITY_REQUIRED`，企业评级观察场景继续执行并显示冻结策略 v2。
- 桌面 `1280` 与移动端 `390x844` 无整页横向溢出，策略配置与证据条可读，控制台无 warning/error。
- 当前策略使用既有平台管理员即时控制与审计，不等同于产品包/模型的四眼发布治理。收紧前须由真实客户确认数据接入；SQLite 合成样本不证明客户生产证据已通过。PostgreSQL 实例、OIDC、RLS 与客户数据校准仍需受控环境执行。

### 整体方向反思

- 本阶段把数据质量从“调用方自愿声明”提升为平台可运营的租户/场景门禁，直接支持专业客户接入和企业评级、额度、账期决策，不是孤立的运维功能。
- 使用现有租户控制面和审计快照控制范围合理；但涉及生产门禁放宽时，当前单管理员即时修改仍是明确治理缺口，后续应评估独立复核与生效排期，而不是把审计哈希当作审批授权。
- 数据合同通过只证明主体字段和结构满足合同，不代表所选模型/评分卡的计算字段齐全。下一阶段应回到核心模型可用性，给出可解释的输入准备度和关键字段清单。

### 下一阶段入口

1. 复用现有指标计算、评分卡与企业资料准备度能力，为固定版本在线决策提供结构化模型输入预检，明确必需字段、缺失/无效字段和覆盖率，不执行实际审批或发布。
2. 将准备度写入执行 trace，并在接入沙箱增加可见诊断；允许业务定义的缺失值策略继续发挥作用，不把所有可选字段误当硬门槛。
3. 对在线质量策略放宽增加独立复核方案，并检查异步入队/执行之间策略变化的责任边界；真实客户生产校验仍不由本地样本替代。

## 2026-10-10 第 164 阶段：固定资产模型输入准备度与只读预检

### 已实施

- 新增 `POST /api/v1/decisions/input-readiness`，使用同步请求契约和执行权限，按当前租户目录固定版本解析完整资产图；预检不运行模型、不创建灰度路由、不保存决策或审批、不占用业务 request_id。
- 新增 `decision-model-input-readiness-v1`，区分传统模型20个硬字段、治理评分卡分箱、企业评级中性50分/完整度策略和科创模型默认输入；基础额度缺失默认0，但不计为已提供。治理评分卡预检复用执行分箱函数，保持边界和类别匹配一致。
- 缺少硬字段、非有限数、类型无效或评分卡无法命中分箱会给出字段级阻断；企业模型合法缺失和交易数据不可用分别显示降级，保持原有模型缺失值策略。诊断不修改或补写输入。
- 预检独立返回来源质量门禁状态，即使平台要求的导入证据不满足，也可看到评分字段清单。真实执行重新检查最终灰度路由或异步冻结资产，失败返回 `422 DECISION_INPUT_NOT_READY`；成功将诊断、输入哈希、资产解析哈希和诊断哈希写入 trace、审计摘要，由 trace hash 绑定最终证据。
- 接入沙箱新增只读预检和冻结诊断，显示覆盖率、阻断与降级原因、范围说明；请求修改后旧预检显示失效。contract 升级为 `2026-10-10-r3`。

### 验证与边界

- 专项 `36 passed, 97 subtests passed`；后端全量 `945 passed, 1 skipped, 253 subtests passed`。数据库 SQL 监听验证预检不发生 INSERT/UPDATE/DELETE；验证预检/执行诊断一致、历史幂等不变、硬缺失与无效类型、评分卡边界、科创默认字段和企业评级降级。
- 前端 TypeScript、`18 passed`、production build、Python compileall 与 diff check 通过；测试覆盖降级说明、质量门禁独立显示和冻结诊断。
- 隔离开发库的真实浏览器完成传统模型 `24/24` 输入预检与执行冻结诊断；仅身份三字段的内联输入返回 `3/24`，列出硬阻断字段和额度默认值。更改请求后旧预检明确失效。桌面1280和移动390x844均无整页横向溢出，控制台无 warning/error，已恢复默认视口。
- 预检只承诺评分及基础额度输入范围，不承诺规则条件/外部指标覆盖、生产性能或客户业务通过；当前企业资料治理映射入口保持原有独立流程，在线API没有静默改用另一份治理画像。
- 本地 SQLite、开发身份与合成样本只证明实现可执行，真实客户数据、生产 PostgreSQL/OIDC/RLS、校准阈值和业务签字仍需客户受控环境验收。

### 整体方向反思

- 本阶段直接改善客户模型接入体验，把原先执行失败的零散错误提前为可操作字段清单；区分“支持缺失计分”和“输入齐全”，避免将默认值包装成真实数据。
- 复用评分卡分箱而非另写评分引擎，保留核心架构；传统/科创字段清单仍需随引擎演进维护，已加入所有种子模型/客商兼容回归。
- 下一缺口是评分之外的规则/风险筛查输入依赖。仅显示评分100%仍可能给客户造成全部规则有资料的误解，应继续给出只读规则依赖诊断，明确运行时派生字段与原始字段，而不是添加更多形式化哈希。

### 下一阶段入口

1. 按固定管线和有效规则提取条件字段，区分原始输入、模型配置和运行时派生输入，显示缺失/未检查状态，不把规则未命中误称为风险不存在。
2. 按现有租户指标目录研究风险筛查依赖，优先复用现有计算与缺失判断，不静默改写业务规则或扩大阻断范围。
3. 将上述诊断延伸到异步任务失败修正和客户接入说明；质量策略放宽的独立复核仍保留在治理路线。

## 2026-10-10 第 165 阶段：固定规则图的静态输入依赖诊断

### 已实施

- 新增 `decision-rule-input-readiness-v1`，在原有只读预检中独立返回 `rule_readiness`，遍历所选固定管线、引用规则集与启用规则的条件表达式，未引用/停用规则不计入输入覆盖。
- 表达式引擎将白名单解析提取为共享函数；静态依赖提取与实际求值使用同一安全校验，不执行算术、布尔条件或业务规则。安全函数名不误算为业务字段。
- 区分原始输入、模型配置与运行时派生变量；配置使用最终模型快照，`current_result` 与 `indicator_screening` 不信任调用方同名内容。相应前置阶段存在时仅标记 deferred，不宣称已计算；筛查阶段本身可作为该阶段规则的派生数据提供者。
- 返回条件级缺失名称、点路径（仅在当前资料可唯一解析时）、扁平名称冲突、表达式无效与前置提供者缺失。保持既有规则命中和动作行为，不把所有规则缺失改成硬门禁。
- 成功执行冻结静态规则诊断及哈希到 trace/审计，最终证据通过 trace hash 绑定；contract 升级为 `2026-10-10-r4`。沙箱分别展示评分与规则依赖，明确“评分100%不代表规则资料齐全”。

### 验证与边界

- 表达式安全、规则求值、规则依赖、同步/异步决策及黄金路径专项 `60 passed, 9 subtests passed`；前端 `20 passed`、TypeScript、production build、Python compileall 与 diff check 通过。
- 后端全量 `951 passed, 1 skipped, 260 subtests passed`，既有依赖弃用预警保持记录。
- SQL监听仍验证预检零业务写入；验证静态/执行冻结诊断一致、空数据、停用/未引用规则、保留0/false、null与无效数值、变量名称冲突、配置缺失、派生数据来源顺序、伪造调用方运行结果不计入覆盖。
- 浏览器通用管线显示11个条件、静态7/7，4个筛查条件保留“待运行检查”，执行结果保留相同冻结诊断。390x844无整页横向溢出，控制台无warning/error，默认视口已恢复。
- 该诊断明确为 static_only、diagnostic_only，不证明条件可求值、业务没有风险或客户生产通过；外部筛查指标原始依赖/目录版本仍未纳入。冻结诊断是执行前快照，不能作为运行时完整性证明。

### 整体方向反思

- 本阶段围绕规则引擎真实接入障碍推进：变量从哪里来、哪些资料未提供、哪些必须等待评分/筛查产生，直接服务客户联调和规则配置。
- 目前实际规则引擎仍把缺失/求值异常降级成未命中，并且执行轨迹主要保存命中规则。静态诊断只能提前提醒，下一阶段应补齐所有规则的运行证据，不能靠更多静态覆盖百分比替代。
- 风险筛查目前仍读取活动指标池；固定资产图没有完整冻结其定义，此问题保留为核心模型治理缺口，后续需统一租户指标解析和回放快照，避免宣称全链固定版本已完全实现。

### 下一阶段入口

1. 保存逐规则、逐条件的运行时求值状态，区分正常未命中、缺失/无效输入、表达式异常与首条命中策略跳过，保持现有动作顺序与保守合并行为。
2. 在同步trace与沙箱展示运行完整度，让客户能从静态预检跟踪到真实运行证据；历史记录无新增证据时明确显示未提供。
3. 随后处理筛查指标池冻结、异步失败修正与治理策略独立复核；生产验收仍依赖真实客户受控环境。

## 2026-10-10 第 166 阶段：逐规则运行时求值证据

### 已实施

- 新增 `rule-runtime-evaluation-v1`，每个管线规则阶段保存全部引用规则的求值轨迹，分别标识 evaluated、degraded、skipped_disabled、skipped_first_hit 和无效规则集策略跳过；未执行规则 `triggered=null`，与正常未命中false区分。
- 条件级记录正常求值、缺失变量/null结果、表达式安全/语法失败、算术异常、输入/比较类型异常及稳定错误码。引入缺失字段异常子类保持既有安全异常兼容，不向错误信息透出额外原始数据。
- 保留 first_hit 优先级、all/any关系、短路表达式和动作顺序；any关系中一个条件缺失但另一个命中时仍保留原动作，同时记录求值降级。非有限标量结果明确降级为无效输入，避免作为正常比较结果。
- 兼容的 `evaluate_rule_set` 返回接口仍为有序命中列表；管线改用带证据接口，所有同步、异步、评级与治理回放共享运行轨迹。证据进入既有trace哈希链。
- 沙箱新增“规则实际执行证据”，异常阶段默认展开，显示逐条件缺失变量和降级原因；历史缺证据与仅评分无规则管线分别说明，不把旧记录补标为已通过。

### 验证与边界

- 规则、表达式、管线、同步/异步决策、种子规则与黄金路径专项 `75 passed, 13 subtests passed`；后端全量 `956 passed, 1 skipped, 267 subtests passed`。
- 前端 `23 passed`、TypeScript、production build、Python compileall 和 diff check通过。覆盖历史证据缺失、first_hit跳过非未命中、规则异常提示和无规则阶段场景。
- 浏览器通用管线显示2/2规则阶段有证据，强规则4条正常未命中、筛查4条中1条命中；将同一资料用于企业评级后，17条企业规则中11条明确降级，缺失的被执行/财务变化/交易完整度变量逐项列出。该样本只用于验证降级说明，不代表企业评级模型可用于缺资料的客户生产。
- 桌面与390x844无整页横向溢出，控制台无warning/error，默认视口已恢复。使用隔离SQLite及开发身份，未更改共享租户/业务配置。
- 运行证据改善可解释性，不自动新增“缺失即拒绝”政策；是否按关键规则降级转复核应由后续治理配置控制。被短路跳过的表达式分支没有被求值，不推定每个静态字段均实际使用。

### 整体方向反思

- 本阶段弥补了此前只有命中记录的核心审计缺口，能够解释规则为何没有采取动作，直接支持成熟规则平台的联调、模型管理和风险责任追溯。
- 浏览器11条降级进一步说明仅“模型可算”不够；继续增加指标数量的优先级低于固定实际依赖、确保数据/计算版本一致。
- 下一优先项是风险筛查指标定义的租户解析和冻结。当前模型/规则/管线固定仍有活动指标池读取边界，必须补齐后才能扩大“固定版本决策”承诺。

### 下一阶段入口

1. 将管线风险筛查使用的指标定义、依赖与权重纳入租户资产快照，执行时使用冻结定义，避免入队或比较后指标发布改变计算。
2. 复用指标工厂求值函数提供筛查输入准备度，明确缺失降级与目录缺失的区别，不复制另一套指标算法。
3. 更新快照兼容边界、异步任务与双模型回放验证，保留真实环境验收及业务校准事项。

## 2026-10-10 第 167 阶段：租户筛查指标定义与有效权重冻结

### 已实施

- 租户运行时资产图按当前模型选择解析筛查指标目录，遵循固定版本、租户覆盖、暂停及授权边界；冻结定义、依赖、实际有效权重和来源，纳入资产图解析哈希。模型选择权重优先于目录默认权重，选择过程不修改ORM对象。
- 指标工厂求值器支持传入冻结定义与选择，复用原有拓扑排序、求值和聚合算法；租户固定管线、同步决策、异步任务、治理双模型及发布包候选回放不再读取活动指标池或部署后默认选择文件。
- 新增 `tenant-screening-indicators-v1`、`screening_snapshot_hash`，校验整个指标集合（包含有效权重）及逐定义哈希。缺失/循环依赖返回目录依赖错误，不降级回活动指标池。
- 尚未执行的历史任务/灰度图缺少完整筛查快照时明确 `ASSET_SNAPSHOT_INCOMPLETE`，须重新提交/审批；已完成幂等结果保持原证据。篡改返回 `ASSET_INTEGRITY_FAILED`。Decision contract 升至 `2026-10-10-r5`。
- 沙箱增加可折叠的筛查指标版本证据，展示指标数量、定义版本、来源及最终有效权重；历史缺证据不补标通过。阶段输出标记 frozen_snapshot/active_catalog及快照哈希。

### 验证与边界

- 后端全量 `959 passed, 1 skipped, 272 subtests passed`；前端 `23 passed`、TypeScript、production build、Python compileall及diff check通过。
- 新增/扩展测试覆盖入队后发布指标与管线新版本仍执行旧图、新解析采用新定义、禁止冻结执行读取活动池或默认选择、租户覆盖真实参与计分且隔离其他租户、目录暂停拒绝执行、缺失及篡改快照拒绝。
- 专项最初暴露测试使用复核前的旧目录版本号，已改为读取最新乐观锁版本；修正后专项及完整全量回归通过。权重断言按模型选择优先语义校正，未改动业务权重优先级。
- 隔离开发库浏览器 `STAGE167-FROZEN-INDICATORS` 显示8个固定指标及各自v1、有效权重；390像素无整页横向溢出，控制台无warning/error，默认视口恢复。
- 无管线legacy及独立工厂预览保留原活动目录边界；未自动引入依赖闭包或扩大输入缺失硬门禁。SQLite合成样本不代表客户生产验收；共享库、Git提交/推送均未触动。

### 整体方向反思与下一入口

- 本阶段修复实际计算版本漂移，补齐核心“配置—冻结—决策—回放”闭环，而不是仅增加展示哈希。拒绝无完整快照的历史待执行任务是明确兼容代价，不能静默补取新定义假装仍是旧版本。
- 冻结定义不证明输入充分，指标求值器目前仍将缺字段、表达式失败和算术异常统称“待补充”。第168阶段应复用同一求值器给出逐指标原因、筛查诊断和实际执行证据；保持诊断与业务门禁分开。
- 后续优先异步失败修正旅程与输入策略放宽独立复核；真实PostgreSQL/OIDC/RLS、客户字段口径及模型校准继续等待受控环境证据，不生成模拟通过结论。

## 2026-10-10 第 168 阶段：冻结筛查输入诊断与实际求值原因

### 已实施

- 指标工厂求值器新增逐指标 evaluation_status、稳定error_code及missing_inputs，区分缺字段/null结果、已访问依赖不可用、表达式无效、算术异常和输入/分箱异常；保留正常0/false与短路语义，不把未访问的缺依赖误归为计算异常原因。
- 非有限筛查值NaN/Infinity不进入正常分箱，沿用配置missing_score降级并记录 `INDICATOR_NON_FINITE_VALUE`。有效样本与正常分箱算法保持一致，不新增拒绝/复核动作。
- 新增 `decision-screening-input-evidence-v1`，从同一求值器提取诊断元信息，不复制评分算法、不返回底层字段原值。只读预检复用冻结定义计算筛查诊断，不运行模型评分或规则动作，不创建路由/决策/审批。
- Decision API返回独立 `screening_readiness`；实际执行从runtime真实筛查输出生成同结构诊断和哈希，进入trace与审计。contract升为 `2026-10-10-r6`，评分准备度、静态规则依赖和筛查诊断分别说明范围，筛查诊断不影响现有输入硬门禁。
- 沙箱将按钮改为“只读预检决策输入”，新增筛查输入与实际求值诊断，显示降级指标、待检查字段及missing_score；无筛查阶段与缺少运行证据明确区分。修改请求仍使旧预检失效。

### 验证与边界

- 同步/异步、筛查、租户运行时、灰度及发布包专项 `62 passed, 9 subtests passed`；增加最后的短路/直接依赖null测试后全量 `965 passed, 1 skipped, 276 subtests passed`。
- 前端 `25 passed`、TypeScript、production build、Python compileall和diff check通过。测试覆盖0/false、短路未访问字段、依赖值不可伪造、复合缺失字段、非有限/无效数值、表达式与算术错误、诊断无原始值、无筛查阶段/缺证据分离。
- SQL监听继续验证完整预检没有INSERT/UPDATE/DELETE；相同资产与输入下预检筛查诊断与实际执行完全一致，历史幂等结果保留原输入证据。
- 浏览器 `STAGE168-SCREENING-EVIDENCE` 评分24/24但筛查5/8，准确提示负面新闻、股东变更及法人/主要人员变更共3个指标、4个缺字段；实际执行留存相同诊断。直接JSON补齐四个字段为0后预检8/8，证明0不算缺失；仅改沙箱输入，不修改平台客商画像。
- 390像素无整页横向溢出，控制台无warning/error。诊断不证明客户数据来源真实或业务口径正确；布尔型既有转换语义仍由正式引擎决定，“可求值”不等同于严格类型合同通过。SQLite/dev与客户生产验收边界保持独立。

### 整体方向反思与下一入口

- 已打通“按租户配置—冻结指标—只读定位—实际求值追溯”，直接服务指标配置、企业评级与客户接入，避免将形式化覆盖率当成生产结论。
- 当前批量任务保留失败details，但前端主要展示错误码/消息，缺少字段诊断及安全修正入口。第169阶段应提供失败项定位和生成新请求的修正旅程，原任务及证据不改写，不盲目重跑成功项或绕过当前质量策略。
- 输入门禁放宽的独立复核、生产PostgreSQL/OIDC/RLS与真实标签校准仍是后续治理/受控环境事项，整体目标保持active，不能以本地回归宣告产品全部完成。

## 2026-10-10 第 169 阶段：批量失败项诊断与可追溯修正旅程

### 已实施

- 批量任务台账展示逐失败项details，可生成新请求并带入单笔沙箱；新增只读 `GET /api/v1/decision-jobs/{job_id}/failures/{item_index}/draft`，要求执行权限和严格同租户归属，响应no-store。
- 来源校验检查终态失败项、原请求哈希、成功/失败结果哈希、索引与原request_id对应。草稿使用新request_id，清除旧模型/管线/规则版本覆盖，保留原输入来源、业务场景、输入批次及调用方严格要求；页面重新加载当前目录并选择当前可用资产。
- `metadata.recovery_origin`携带批次、失败索引、原请求号及批次证据哈希；预检/执行再次核验，不信任调用方自行写入的来源。拒绝跨租户、成功项、格式/来源不一致、篡改或使用原request_id。
- 修正后重新执行当前质量门禁；调用方false不能绕过平台required。成功的独立决策将已核验来源、原单请求哈希、输入来源/资产选择是否改变写入trace及审计。原任务、原失败记录和成功项不改写、不自动重跑。
- 沙箱显示修正来源、新版本边界与“尚未执行”说明，保留非内置来源客商/场景选项；支持结束修正进入普通新请求。contract升为 `2026-10-10-r7`，修正成功后展示后端核验的来源。

### 验证与边界

- 决策/批量专项 `29 passed`；后端全量 `969 passed, 1 skipped, 276 subtests passed`，前端 `25 passed`、TypeScript、production build、Python compileall与diff check通过。
- 新测试覆盖草稿零INSERT/UPDATE/DELETE、no-store、新请求独立执行且原任务不变、成功项/跨租户/只读身份拒绝、篡改请求/失败证据拒绝、伪造来源/布尔索引/复用原request_id拒绝，以及平台required仍阻断修正请求。
- 隔离SQLite合成批次 `STAGE169-FAILURE-RECOVERY` 为1成功/1失败，浏览器从失败的客商编号打开新草稿，生成 `RECOVERY-0759a58c-5e66-4e15-89ea-c0d2fbff6ef1`；修正为有效样本后预检24/24，新决策显示“修正来源已核验”。返回原台账仍保留原失败项，成功项未重跑。
- 390像素无整页横向溢出，控制台无warning/error。仅在本轮隔离库创建合成批次与决策，未修改共享画像、共享数据库、Git提交或远端。
- 修正请求按当前资产和当前输入重新计算，不能称为原冻结图重放；平台客商输入读取当前画像，内联输入保留原JSON供用户修正。当前逐笔修正，未添加整批盲重试，也未将失败项来源核验等同于客户数据真实性验收。

### 整体方向反思与后续入口

- 第164至169阶段现已形成可操作的“模型输入—规则依赖—筛查定义冻结—实际求值—失败修正”旅程，直接改善客户接入、指标配置与决策平台可用性，没有扩大为独立运维产品。
- 下一阶段优先治理输入质量策略的放宽：目前平台管理员仍能即时修改最低门禁，只有审计而无独立复核。应复用既有四眼治理模式，为required降到observe、移除强制场景等变化增加独立复核和乐观锁，防止绕开证据门禁；不能把更多哈希当作审批授权。
- 真实PostgreSQL/OIDC/RLS、客户字段合同、成熟标签及业务阈值校准仍需客户受控环境证据。可本地完成的开发继续自动推进，整体goal保持active，不宣告“所有后续阶段/生产验收已全部完成”。

### 连续开发上下文

- 分支 `feature/indicator-factory`，大量累计及用户改动必须保留；未获新提交/推送授权。无AGENTS.md，不主动派生子代理。
- 当前验证服务为本轮隔离库 `/private/tmp/fengkong-stage163-gfMmQU/demo.db`，后端8019、前端5210；用户原有5207/5208等服务不动。完成本轮验收后停止本轮自建服务，下次按需重启，不迁移/污染共享库。
- 浏览器runtime继续复用browser、stage163Tab(id8)和stage162Viewport，默认视口已恢复；tab当前在批量台账。skill及浏览器完整文档此前已读，无需重复初始化。
- 验证命令：项目根 `env -u DATABASE_URL APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false PYTHONPATH=. ../.venv/bin/python -m pytest tests -q`；frontend分别typecheck、test -- --run、build；Python compileall、git diff --check。

## 2026-10-10 第 170 阶段：输入质量门禁放宽独立复核

### 已实施

- 按默认（含未知/未来场景）及四个支持场景比较最终有效门禁；任意required降为observe均须复核，混合收紧/放宽整份提交。删除覆盖但仍继承required不算放宽。原PATCH拒绝放宽，避免旧客户端或管理员通配权限绕过。
- 新增租户门禁变更持久表与迁移0122，冻结基线配置/哈希/版本/租户row_version、候选配置、提出人与理由。同租户最多一个pending_review，状态/四眼/复核证据/生效版本具备数据库约束；有复核证据时拒绝有损降级。
- 提出人可撤回，另一名平台人员可批准/驳回；按subject防自审。批准同时检查提案乐观锁与完整性、当前租户row_version及策略版本/哈希。收紧可继续，但使旧提案基线过期，须撤回或驳回后重提。
- 批准原子更新策略、提案与两条审计；审计异常、租户并发更新或提案冲突均回滚。待复核不会降低在线门禁，批准后仅新决策采用新策略，历史幂等结果保留。
- 前端展示有效变更影响、复核历史、基线过期、前后配置、maker/reviewer及意见；提出人只有撤回入口。历史加载失败或已有待办时不允许提交新放宽，收紧入口保留。新增复核区响应式布局。

### 验证与边界

- 治理/单笔/租户/策略/迁移专项44 passed、107 subtests；后端全量979 passed、1 skipped、282 subtests。前端28 passed、TypeScript production build、Python compileall、git diff --check通过。
- 隔离库升级0122后alembic check无差异。新增测试覆盖默认/未知场景、等价覆盖、混合变更、旧PATCH拒绝、pending不生效、自审、权限与目标租户隔离、重复待办、乐观锁、基线过期、篡改、撤回/驳回重提、审计异常回滚、并发租户变更回滚、数据库状态约束和降级证据保护。
- 在线执行回归证明pending仍返回DECISION_INPUT_QUALITY_REQUIRED；独立批准后新执行标记observe/not_bound，旧request_id仍返回原始证据。
- 浏览器以平台管理员提出“额度required→observe，账期observe→required”的混合变更，v2保持生效且提出人仅可撤回；切换平台复核人批准后显示v3，意见与原基线保留。390像素展开前后JSON时无整页横向溢出，console无warning/error，默认视口恢复。
- 仅使用本轮隔离SQLite合成证据，不证明真实OIDC人员独立、PostgreSQL/RLS或客户数据验收。未改动共享数据库及Git远端。

### 整体方向反思与后续入口

- 本阶段补齐核心决策输入政策的职责分离，防止通过管理员单人操作降低来源要求；没有增加排期/自动批准等外围流程。已形成输入策略—独立复核—实际执行—证据回溯闭环。
- 批量失败项已有修正旅程，但成功项目前仅显示摘要与哈希，不能直接进入完整单笔证据；客户仍需手工复制请求号。下一阶段优先完成批量成功项只读核验与决策查看，并明确原批次与单笔记录一致性，避免将“同名请求”或篡改记录误当原批次证据。
- 继续围绕指标、评分卡、规则、评级/额度/账期及客户接入推进；生产PostgreSQL/OIDC/RLS、真实字段合同及标签校准仍需受控环境证据，整体goal保持active。

### 连续开发上下文

- 分支feature/indicator-factory；保留累计与用户改动；不提交/推送、不派生子代理。后端治理实现backend/decision_input_policy_governance.py，专项tests/test_decision_input_policy_governance.py。
- 当前隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db已升级0122，tenant-demo-hengxin策略v3：默认observe、credit_limit observe、payment_term required。此配置仅供本轮合成验收。
- 本轮后端8019 session28449、前端5210 session61149继续供下一阶段验收；用户原服务不动，结束本轮开发时停止自建服务。
- 浏览器复用browser，stage170Tab为本轮新建页（原stage163Tab已不在会话）；stage170Viewport默认已恢复，页停留质量门禁。Browser skill已读，浏览器完整API及viewport说明已恢复，无需再次初始化。

## 2026-10-10 第 171 阶段：批量成功项只读核验与冻结详情

### 已实施

- 新增同租户只读GET `/api/v1/decision-jobs/{job_id}/results/{item_index}/evidence`，只要求decision_api:view，审计身份可用。没有重新执行、补造证据、审批创建或写入审计副作用，响应no-store。
- 重新计算批次请求、资产、结果与完成终端哈希，校验条目索引覆盖、计数、原请求号及成功摘要。按租户查询原执行，核对请求、输入、资产、结果、Trace与终端封印，并检查Trace身份/输入/输出/公开资产一致及批次绑定。
- 正常新执行核对入队冻结图；幂等命中保持首次执行证据，明确reused_idempotent_execution，不假定新队列图等于旧执行图。旧请求默认字段按契约比较，不改写历史记录。核验范围明确为stored_content_and_batch_linkage，不声称外部签章、来源真实性或客户生产验收。
- 台账新增成功项查看按钮和就地详情，无需手工复制request_id或离开批次。复用输入、筛查快照、筛查求值和实际规则证据组件，显示评分/评级、额度/账期、原策略、完整响应与关联核验范围。切换/刷新批次或卸载时使异步旧响应失效。
- 修正共享模型诊断的冻结态说明，使历史查看与只读预检文案准确区分；历史缺失诊断/质量证据不补造就绪结论。

### 验证与边界

- 决策/批量专项35 passed、10 subtests；后端全量984 passed、1 skipped、292 subtests。前端30 passed、TypeScript production build、Python compileall、git diff --check通过。
- 新增覆盖SQL零INSERT/UPDATE/DELETE、审计权限、跨租户404、无权限/未认证、未完成任务/失败索引、批次与执行各类内容篡改、重新封印摘要仍与单笔不符、幂等首次图与新队列图区分。前端验证零值、缺证据、冻结版本、幂等说明与只读无审批入口。
- 浏览器使用dev-auditor读取既有STAGE169-FAILURE-RECOVERY成功项，展示99.9/AAA、人工复核、640000元/60天、原v2观察门禁、24/24评分输入、8个冻结指标及3个实际降级原因；当前租户策略为v3，历史v2保持。审计身份不能执行或修正。
- 390像素展开核验JSON无整页横向溢出，console无warning/error，默认视口恢复。浏览器仅查询既有合成证据，没有新增决策/任务或修改共享画像。

### 整体方向反思与后续入口

- 本阶段直接缩短“批量决策—逐笔解释—输入定位”的客户使用路径，并区分执行成功和业务准入/审批通过，仍服务核心模型/规则平台。复用既有证据展示，未复制评分算法。
- 批量任务创建目前直接执行，用户必须等失败后才能发现逐客商输入缺口。下一阶段可提供整批只读预检，复用单笔评分输入、来源门禁、规则和筛查诊断，先展示阻断/降级及修正方向，再明确执行；不能将诊断伪装为业务授信批准或冻结承诺。
- 生产数据库/OIDC/RLS及真实客户合同和成熟标签仍待受控环境验收；本地回归不能代替生产验证。整体goal保持active，不提交/推送Git。

### 连续开发上下文

- 后端backend/decision_job_evidence.py；前端DecisionBatchEvidencePanel.tsx，由DecisionBatchPanel就地加载。tests/test_decision_jobs.py与DecisionBatchEvidencePanel.test.tsx新增回归。
- 隔离库仍/private/tmp/fengkong-stage163-gfMmQU/demo.db（0122、策略v3）；后端8019当前session15354，前端5210 session61149。本轮完成后停止自建服务，用户原服务不动。
- 浏览器browser/stage170Tab/stage170Viewport继续复用，默认视口已恢复，当前审计身份停留批量成功详情；没有新建外部环境或远端动作。

## 2026-10-10 第 172 阶段：整批只读输入预检与逐客商诊断

### 已实施

- 新增POST `/api/v1/decision-jobs/input-readiness`，复用DecisionJobCreate完整契约与单笔preflight_decision_input，最多100笔且request_id不重复。要求decision_api:execute，响应no-store。
- 返回逐项ready/ready_with_diagnostics/blocked/error、完整单笔诊断及汇总；单笔客商/目录/来源错误单独记录，不吞掉其他项结果。评分输入与强制来源门禁决定blocked，规则/筛查及观察模式未验证来源作为诊断，不新增业务拒绝政策。
- 不调用创建/执行/路由/配额计量/回调，不创建任务、决策、审批或证据记录；报告与哈希仅随响应返回。不预留job_key/request_id，不冻结当前资产/画像、不承诺幂等占用、实时配额或投递能力。
- 批量创建区新增预检按钮、汇总、逐客商展开、阻断/错误默认展开及范围说明；复用既有诊断组件。请求选择、批次号或回调变化使旧报告失效；组件卸载丢弃未完成响应。执行仍是独立明确动作，不因诊断新增隐藏的执行硬门禁。
- 前端预检与创建共用同一类型化payload，避免请求漂移；Decision contract升至2026-10-10-r8并公开batch_input_readiness端点和边界。

### 验证与边界

- 批量专项21 passed、10 subtests；后端全量987 passed、1 skipped、292 subtests。前端31 passed，TypeScript production build、Python compileall与git diff --check通过。
- 新测试覆盖SQL零INSERT/UPDATE/DELETE、可计算/阻断/不可预检并存、单笔与批量诊断一致、来源门禁仍强制、规则/筛查降级不误加阻断、同ID不同租户画像隔离、无权限/未认证、重复/空/超100笔请求拒绝、预检不预留job_key。
- 浏览器集成管理员对三户样本预检显示可计算3/阻断0/错误0、3户有诊断，原任务台账无新增。取消第三户时旧报告明确失效；重检两户结果2/2，展开首户评分24/24、静态规则与筛查诊断。
- 390像素展开诊断正文无整页横向溢出，console无warning/error，默认视口恢复。未点击创建/执行按钮，没有新增业务批次或决策，仍使用隔离SQLite合成环境。

### 整体方向反思与后续入口

- 第169至172阶段串起“执行前发现问题—逐笔执行—成功证据核对/失败修正—输入策略独立复核”，直接改善客户接入和核心指标/模型/规则平台可用性，没有扩张为外围运维系统。
- 当前批量创建器仍固定general模型、supplier_admission场景，尽管后端已支持多模型与四类场景。下一阶段优先开放前端批量模型/版本/管线/业务场景选择及调用方更严格证据要求，让评级、额度、账期模型可在同一批次工作台验证；预检payload与执行payload保持一致，选择改变须使旧预检失效。
- 后续再补多模型/场景的可复用客户验收旅程，避免只堆叠证据字段。真实PostgreSQL/OIDC/RLS、客户字段合同与成熟标签校准继续等待受控环境证据，不能以演示预检宣告生产验收完成。整体goal保持active。

### 连续开发上下文

- 实现backend/decision_batch_readiness.py，路由backend/routers/decision_jobs.py；前端DecisionBatchReadinessPanel.tsx与DecisionBatchPanel.tsx。专项继续tests/test_decision_jobs.py；文档README和本文件完整记录170—172。
- 当前分支feature/indicator-factory，保留所有累计和用户改动，不提交/推送，不派生子代理。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db为0122、策略v3（默认observe、credit_limit observe、payment_term required）。
- 本轮后端8019 session39852、前端5210 session61149；阶段验收完成后停止自建服务，后续需要时按既有环境变量重启。用户原5207/5208/8018服务不动。
- 浏览器复用browser、stage170Tab、stage170Viewport；已恢复默认视口并保留handoff，集成管理员停在批量预检工作区。skill/API说明本轮已读，无需重复初始化。

## 2026-10-10 第 173 阶段：批量多模型、版本与业务场景配置

### 已实施与验证

- 批量工作台开放模型/版本、管线/版本及准入、评级、额度、账期四场景；模型或版本变化自动联动对应管线，保留tenant-vN版本字符串。无可用资产时禁止预检和执行，预检/执行期间锁定配置及选择。
- 来源系统、统一导入批次ID和调用方严格来源要求进入同一类型化jobPayload；任意配置变化使旧报告失效。显示当前场景平台策略和本批次有效要求，只能收紧。批次号限制4—119位，为逐笔请求号后缀留空间。
- 前端33 passed、typecheck/build及git diff --check通过。本阶段无后端改动，沿用172阶段后端987 passed、1 skipped、292 subtests基线。
- 浏览器科创模型自动选择科创管线并对三户报告缺少tech_enterprise；企业信用模型账期场景被v3强制来源门禁阻断，评级场景调用方收紧同样阻断；解除调用方收紧后单户可计算且明确有诊断。
- 隔离合成批次STAGE173-CORPORATE-RATING执行1成功/0失败；成功项核验显示corporate_credit_v2、PIPELINE-CORPORATE@v1、enterprise_rating和STAGE173-ISOLATED-DEMO与选择一致。评分56.9/B、人工复核、0元/0天；输入覆盖13/43及缺失诊断保留，不能理解为授信批准。
- 390像素页面scrollWidth=390，console无warning/error，默认视口恢复。只写本轮隔离SQLite合成批次，不变更共享库、Git远端或生产环境。

### 整体方向反思与后续入口

- 批量工作台现可实际验证企业评级、额度和账期模型，复用现有决策与门禁算法，没有增加外围运营产品。
- 批量创建器仍只有六户内置样本，真实导入或手工创建的租户客商不可选，阻断实际接入旅程。第174阶段优先复用租户客商分页API提供搜索、类型筛选和跨页选择，保留内置演示入口，最多100户，逐户自动识别来源；不因增加前端选择绕过后端权限或来源门禁。
- 真实PostgreSQL/OIDC/RLS、客户字段合同及成熟标签校准继续等待受控环境证据；整体goal保持active，不宣告后续阶段全部完成。

### 连续开发上下文

- 实现frontend/src/DecisionBatchPanel.tsx及styles.css；测试DecisionBatchPanel.test.tsx。分支feature/indicator-factory，保留所有累计和用户改动，不提交/推送、不派生子代理。
- 隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db已升级0122，策略v3（默认observe、credit_limit observe、payment_term required）。后端8019 session39852、前端5210 session61149继续供下一阶段验收；本轮停止时关闭自建服务，保留用户原5207/5208/8018服务。
- 浏览器复用browser、stage170Tab(id9)、stage170Viewport；默认视口已恢复。当前集成管理员位于批次成功项详情，完整Trace已展开。Browser skill及API已读。

## 2026-10-10 第 174 阶段：当前租户客商搜索与跨页批量选择

### 已实施与验证

- 新DecisionBatchCounterpartyPicker复用租户客商分页API，支持名称/编号/信用代码搜索、供应商/客户筛选，每页20户，只查active。演示与租户来源切换清空选择；搜索/翻页保留顺序，逐户移除、添加本页及清空均支持，最大100户。
- 已选列表保留名称与编号，顺序直接决定逐笔请求号后缀；重复添加不重复请求，不因列表刷新变动既有选择顺序。加载/错误/空结果/重试单独显示，序列检查丢弃旧请求响应，错误不会回退为演示样本。预检/执行期间锁定选择。
- 只向已有预检/创建API发送counterparty_id和input:null，服务端重新读取当前画像与证据，不信任列表携带的画像。变化使旧报告失效。来源显示demo_seed/批量导入/手工维护；新增选择区名称13px、编号12px，390窄屏单列。
- 前端36 passed，TypeScript production build、git diff --check通过。后端未改动，相关客商主数据/导入/批量回归38 passed、10 subtests；后端全量基线仍为172阶段987 passed、1 skipped、292 subtests。
- 隔离SQLite中分别在平台内部与演示客户两个租户导入同名9户合成资料，并各归档1户。客户目录在仅平台导入时仍为14户，客户租户提交后为22户，搜索导入记录仅8户，归档009未出现；跨租户数据未混入。
- 浏览器验证第1页选导入001、第2页选科创客商，搜索导入关键字后仍保留2户；移除科创客商后在payment_term强制来源场景预检通过，自动绑定客户租户导入批次833c513e-5481-48c5-93de-bc5abd66bd3b。
- 合成批次STAGE174-IMPORTED-PAYMENT-TERM正式执行1成功/0失败，核验99.9/AAA、人工复核、建议640000元/60天、v3强制门禁、来源已验证，Trace场景与来源批次一致。另对8户整批只读预检8可计算、0阻断，移除一户使旧报告失效；筛选空结果仍保留7户，切换演示后清空。评级和建议均不代表授信批准。
- 390像素无整页横向溢出，console无warning/error，默认视口恢复。本阶段只使用明确标记合成数据，不代表真实客户验收，未变更共享库或远端。

### 整体方向反思与后续入口

- 第173—174阶段把多模型/场景从内置演示推进到租户主数据，可直接用于客户导入后的评级/额度/账期联调，继续服务核心产品主线。
- 已提交导入批次仍需离开客商中心后手工搜索选择、复制批次ID。后续优先补“导入批次→批量决策草稿”承接：只准备已提交批次中成功创建/更新且仍有效的客商，排除跳过/拒绝/归档项，超过100户明确分页；不自动执行、不把预检或跳过行伪装成已验证来源。
- PostgreSQL/OIDC/RLS、客户字段合同和成熟标签阈值仍待受控环境证据，整体goal保持active。每阶段继续检查是否改善核心模型使用和客户接入，避免无限扩张运维功能。

### 连续开发上下文

- 新frontend/src/DecisionBatchCounterpartyPicker.tsx及test；由DecisionBatchPanel调用。前端无新依赖，后端/数据库无变更。分支feature/indicator-factory，保留全部累计及用户改动，不提交/推送、不派生子代理。
- 隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db（0122、客户策略v3），本轮后端8019 session39852、前端5210 session61149。合成fixture脚本/private/tmp/fengkong-stage174-fixture.py；仅用于本轮隔离环境。
- 客户租户导入批次833c513e-5481-48c5-93de-bc5abd66bd3b，平台内部批次ca012fae-29fe-44dd-aa3b-525ea9a93725；各9提交/1归档。浏览器browser/stage170Tab(id9)/stage170Viewport复用，默认视口已恢复，当前演示来源0选择，已有174成功证据仍可查看。

## 2026-10-10 第 175 阶段：已提交导入批次到批量决策草稿承接

### 已实施

- 新同租户只读GET `/api/v1/counterparties/imports/{batch_id}/decision-draft`，limit最多100、offset非负，同时要求imports:view、counterparties:view、decision_api:execute，响应no-store。复用质量来源核验并重新检查原文SHA-256，拒绝未提交、旧/损坏质量报告及篡改预检证据。
- 按导入顺序选择实际create/update、当前active且存储/重算画像哈希均与原批次一致的客商；skip/拒绝、重复主体、缺失、归档、画像变化分别排除并返回原因。最多500行原导入按最多100户选择分页；不写SQL、不预留ID、不创建任务/评分/审批/用量/回调。
- 客商中心已提交批次增加分组与准备入口，有执行权限才提供承接。跨页面带入本组选择、来源批次ID、调用方严格要求、新job_key及enterprise_rating默认场景；关闭模拟Webhook。进入现有批量工作台后选择适用模型、只读预检并明确执行。
- 展示原导入来源、本组/总可用户数、排除明细及可编辑草稿边界；改动后仍按最终请求检查。身份切换/会话失效清空未消费承接，准备请求序列随批次切换或卸载失效；草稿消费后不随重复导航自动重建。

### 验证与边界

- 专项42 passed、16 subtests；后端全量991 passed、1 skipped、298 subtests。前端37 passed、TypeScript production build、Python compileall、git diff --check通过。
- 新测试覆盖105户100/5分页与顺序、SQL零INSERT/UPDATE/DELETE/REPLACE、100上限、未提交/无权限/未认证、跨租户404、skip/归档/缺失/画像变化排除、update正常承接、原文/预检哈希/质量报告篡改拒绝。前端验证租户来源、原批次、新批次号、评级场景及排除说明。
- 浏览器客户经理从STAGE174-ISOLATED-IMPORT准备草稿：8户带入、1户009归档排除，来源批次833c513e-5481-48c5-93de-bc5abd66bd3b、enterprise_rating、严格要求true，平台observe下有效required；8户预检可计算、0阻断，筛查降级继续显示。
- 承接及预检后台账仍只有169/173/174三个既有批次，没有新增执行。本阶段没有点击创建执行；174阶段已验证同来源正式执行。390像素无整页横向溢出、来源说明和排除明细可读，console无warning/error，默认视口恢复。
- 只使用本轮隔离SQLite合成资料，不能证明真实OIDC、PostgreSQL/RLS、客户字段业务口径或实际模型区分能力。无数据库迁移，无Git提交/推送。

### 整体方向反思与后续入口

- 173—175阶段形成“导入主数据→配置模型/场景→整批预检→逐笔执行→成功解释/失败修正”的使用链，直接减少实际客户接入的手工搬运，仍服务指标、模型、规则和评级/额度/账期主线。
- 来源核验不能代替业务资料完整或模型准确。下一步优先把预检缺口变成按模型可下载的补数清单/字段用途提示，帮助客户补齐科创/企业信用专属输入，而不是继续增加外围证据字段或假造完整样本。先复用已有模型输入诊断与字段合同，避免复制评分规则。
- 真实受控环境的PostgreSQL/OIDC/RLS验证、客户字段合同确认及成熟标签阈值校准继续待外部依赖；整体goal保持active，不宣告“所有阶段/生产验收全部完成”。

### 连续开发上下文

- 后端backend/counterparty_decision_draft.py、counterparty_schemas及counterparties路由；前端CounterpartyImportPanel→App→DecisionSandbox→DecisionBatchPanel承接，复用DecisionBatchCounterpartyPicker。测试test_counterparty_imports.py、DecisionBatchPanel.test.tsx。
- 保留全部累计与用户改动，分支feature/indicator-factory；不提交/推送、不派生子代理。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db保持0122及客户策略v3，合成批次见174记录。
- 本轮后端8019重启后session1600，前端5210 session61149；完成本轮开发时停止自建服务，用户原5207/5208/8018不动。浏览器browser/stage170Tab(id9)/stage170Viewport继续复用，默认视口恢复；当前正验证切换审计身份后无前一身份草稿承接。

## 2026-10-10 第 176 阶段：可下载的预检补数与配置清单

### 已实施与验证

- 单笔及整批预检新增补数与配置清单，展示汇总和前10条预览，完整CSV按请求/客商保留模型及版本、字段或依赖、预期类型、用途及处理建议。基于原诊断标记整理，不重复评分、规则求值或缺失判定。
- 评分/来源阻断、观察模式来源提醒、静态规则输入、配置异常、运行派生量及筛查降级分别标记。派生量提示检查前置阶段，配置错误由模型/规则管理员处理，规则/筛查保持diagnostic_only。请求无法预检时明确清单不能列全字段缺口。
- 不导出原始字段值或建议填充值，缺失默认0/引擎默认值不视为真实观察；币种、单位、比例口径不自行推断，要求按客户合同确认。请求/资产/选择变化后旧清单随原预检失效，不再提供下载。无诊断时禁用空下载。
- CSV使用UTF-8 BOM、CRLF与完整引号转义，对公式前缀和控制字符进行文本化；文件名过滤不安全字符。预览表格只在容器内横向滚动，390像素无整页溢出。
- 前端42 passed、TypeScript production build、git diff --check通过。本阶段无后端改动，沿用175阶段991 passed、1 skipped、298 subtests。新增测试覆盖阻断/降级分离、available零值/false不补造缺口、观察/强制来源差异、派生量不当作必填原始值、配置异常、部分无法预检、公式/引号/逗号/换行安全与无诊断入口。
- 初次构建发现组件和helper文件仅大小写不同导致模块解析冲突，已将helper改名decisionSupplementExport.ts，重启本轮前端清除旧模块缓存。最终构建与浏览器恢复通过，重启后的验收无新增warning/error，保留此前错误记录而不宣称全过程无错。
- 浏览器单笔科创缺口清单实际下载54行/14列：1执行输入阻断、49诊断提醒、4运行阶段检查，首项tech_enterprise，模型tech_enterprise_basic；Python CSV解析核对中文、列数与计数。切换模型后旧预检/清单失效。
- 浏览器三户样本payment_term强制来源批量清单实际下载24行：3来源阻断、9筛查诊断提醒、12运行阶段检查；3户均定位input_evidence.counterparty_import_batch_id。只预检和下载，没有新增任务、执行或审批。

### 整体方向反思与后续入口

- 173—176阶段把“导入→模型/场景配置→批量预检→补数协作→执行及解释”变成可操作的客户接入流程，功能用途和处理责任更加明确，没有扩展外围通知/运维产品。
- 清单目前依据模型诊断提供字段路径、类型和通用用途；企业信用、科创专属字段仍缺统一的中文业务释义、数值单位/比例尺度和枚举范围。后续优先从仓库已有模型定义与材料整理模型专属字段合同，并连接导入映射与预检；缺少依据的口径明确待客户确认，不能以路径命名推测或填造资料。
- PostgreSQL/OIDC/RLS受控环境、客户字段合同签认、成熟标签及业务阈值校准仍待实际依赖。整体goal保持active，本轮阶段完成不代表所有后续开发或生产验收已完成。

### 连续开发上下文

- 新frontend/src/decisionSupplementExport.ts、DecisionSupplementChecklist.tsx及decisionSupplementChecklist.test.tsx；接入DecisionSandbox和DecisionBatchReadinessPanel。无新依赖、后端或数据库迁移。分支feature/indicator-factory，保留全部累计与用户改动，不提交/推送、不派生子代理。
- 本轮隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db保留0122、客户门禁v3与173/174合成执行，175/176无新执行。两个下载验证文件位于/Users/ocean/Downloads/decision-supplement-SANDBOX-DECISION-20261010192706.csv及decision-supplement-STAGE176-BATCH-GAP.csv，均为合成样本诊断，不是客户数据。
- 浏览器browser/stage170Tab(id9)/stage170Viewport继续复用；默认视口已恢复，集成管理员停留三户账期只读预检。当前完整阶段记录170—176均已保存于本文件与README。
- 本轮自建服务停止前为后端8019 session1600、前端5210 session66935；本轮交接停止这两个服务，保留用户原5207/5208/8018。下次按既有环境变量在同一隔离库按需启动；不能以共享库替代。

## 2026-10-10 第 177 阶段：模型专属字段用途、单位与导入口径

### 已实施与验证

- 新backend/decision_input_contract.py复用客商主数据合同、固定企业信用指标定义及现有科创评分/模拟定义，给评分输入使用项增加中文名称、用途、单位、数值尺度、识别值、导入目标、依据与确认状态。说明版本decision-model-input-contract-v1，API契约r9。仅添加说明，不改缺失、类型、阻断、分箱或实际评分逻辑。
- 明确科创与交易比例0.07=7%、企业信用财务百分数70=70%，企业规模亿元与科创/申请额度人民币元；学历、专精特新与布尔字段说明当前识别值。治理评分卡读取自身固定绑定，不因路径相同借用native单位，未明确尺度保留needs_confirmation，未知provider路径不编造导入映射。
- 预检及冻结诊断新增可展开的全部字段口径表，包含已提供、降级与暂不可用项；问题项增加中文名和填写提示。冻结证据保存当时说明及哈希，历史缺metadata明确未提供，不读取当前模型补造合同。
- 补数CSV由14列扩展至20列，增加中文名称、单位、填写口径、识别值、导入目标与确认状态；预览同步提示。规则/筛查未提供权威口径时保留按定义及合同确认。CSV原值/建议填充值仍不导出，保留公式文本化、BOM/CRLF与转义。
- 导入目标区分运行画像根级路径与extensions存储路径。新增真实API回归按说明映射科创研发占比0.07、收入1234567.89元、审计false、企业负债率70、收入1.25亿元及完整性true；提交后读取保持原数值与类型，不做单位换算。CSV叶子不会自动转数值/布尔，页面和清单明确提醒JSON类型与导入后重检。
- 后端全量996 passed、1 skipped、311 subtests（136.94秒）；前端44 passed、TypeScript production build、Python compileall与git diff --check通过。首轮新增治理测试fixture漏indicator_version，已补齐并全量通过；实际代码同时处理分箱values:null，避免说明生成异常。
- 浏览器科创50项、企业信用43项字段表均核验，查看比例/亿元/学历枚举与extensions导入路径；模型切换后旧诊断与清单消失。实际科创CSV54行/20列：1阻断、49提醒、4运行检查，研发占比与导入目标匹配。390像素无整页横向溢出，已检查截图，表格在容器内横滚；默认视口恢复。
- 验收只在隔离SQLite合成资料上只读预检及下载，没有新执行/审批；无数据库迁移、无Git提交或推送。历史真实环境待验项目未被声明通过。

### 整体方向反思与后续入口

- 本阶段把“能计算”推进到“客户能理解并按正确口径供数”，直接降低指标配置、模型评分与额度/账期接入的单位错误，继续围绕核心产品。
- 下一步优先提供按当前模型字段说明生成的可编辑导入空白模板与映射配置，减少用户手写嵌套JSON/导入目标；必须把说明和数据分离，不带入客商原值、不生成示例营业收入/负债率或默认false，不把空白模板误称可执行数据。复用现有原子导入与质量门禁，避免新增平行数据入口。
- PostgreSQL/OIDC/RLS受控环境、客户字段合同签认、成熟标签及模型阈值校准继续待实际依赖。整体goal保持active，阶段完成不代表全部开发或生产验收已完成。

### 连续开发上下文

- 新backend/decision_input_contract.py；readiness、API契约、前端types/DecisionInputReadinessPanel/补数组件/helper和样式接入。测试test_decision_input_readiness.py、test_counterparty_imports.py、decisionSupplementChecklist.test.tsx。保留全部累计与用户改动，分支feature/indicator-factory，不提交/推送、不派生子代理。
- 隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db仍为0122、客户策略v3；自建服务后端8019 session22807、前端5210 session39431。浏览器browser/stage170Tab(id9)/stage170Viewport复用，企业信用只读预检STAGE177-CORPORATE-CONTRACT。实际下载/Users/ocean/Downloads/decision-supplement-STAGE177-TECH-CONTRACT.csv为合成诊断文件。

## 2026-10-10 第 178 阶段：模型驱动空白供数模板与导入草稿加载

### 已实施与验证

- 新frontend/src/modelImportPreparation.ts与ModelImportPreparationPanel.tsx，单笔/逐笔批量预检提供模型供数JSON下载和来源列字典预览。按当前合同准备主体必填四列及可映射评分输入，全部值为null，不带入客商原值、默认0/false、身份、输入哈希或完整资产配置。
- 文件结构decision-model-import-preparation-v1，data_template/fields/field_mapping分离。记录使用安全平面来源列，旁边字典保留中文名、用途、路径、类型、单位、识别值及口径；对象容器由叶子构建，同目标去重。未知来源、父子映射冲突及200列上限之外部分逐项说明，历史缺合同不能生成模板。
- 客商中心支持文件选择及粘贴整个模板后显式解析，复用同一验证/应用函数。解析后仅保留记录和映射到当前编辑草稿，清除旧预检/已选映射模板，产生新批次号并恢复拒绝重复。模板模型版本仅作供数参考，不代替当前目录授权、业务合同或来源凭证；不自动保存模板、预检、提交或执行。
- 模板与页面明确覆盖更新替换完整主数据，不能当作局部补数，须保留已有资料。仅覆盖评分供数，规则/筛查/来源/额度账期其他资料另行核对。预检质量证据冻结最终用户记录草稿与映射，模板说明不进入画像，不把说明文件当作客户已确认的数据合同。
- 解析验证支持版本、模型说明、1—200列、主体必填映射、1—500行、来源列声明、重复/父子冲突、目标范围及原型危险字段检查；普通JSON仍走原导入路径，错误在替换草稿前显示。文件读取增加序列/卸载检查，旧响应不覆盖当前页面。
- 前端最终49 passed（16 files）、TypeScript production build、git diff --check、Python compileall通过。后端无新增变更，专项42 passed、116 subtests；完整基线沿用177阶段996 passed、1 skipped、311 subtests。首轮新增前端断言文本与实际提示不一致，修正语义断言后通过。
- 实际下载企业信用模型文件/Users/ocean/Downloads/model-import-corporate_credit_v2.json，43列、0未映射、所有值null。用实际解析helper核对无records/输入哈希；浏览器从粘贴路径加载该下载文件，记录和43列映射正确分离，没有自动保存或执行。文件选择与粘贴共用解析/应用函数；本轮未宣称浏览器实际操作过文件选择器。
- 隔离SQLite中STAGE178-EMPTY-TEMPLATE预检1行被阻断，主体必填值完整率0%、未写入客商。填写10列合成资料后STAGE178-SYNTHETIC-MODEL-IMPORT预检通过并显式提交1户（batch_id=14bcdcc1-bd4c-475b-a58a-d12909777d5c）。新客商stage178_contract_001、信用代码STAGE178SYNTH001，合成名称有明确阶段标记。
- 存储核验收入1.25亿元、资产负债率70、治理结构false、正常经营true、交易完整false及申请1200000元保持原值与类型；extensions仅含corporate_profile/data_quality，不混入字典、模板模型说明或空白默认值。
- 从该提交批次承接1户批量草稿，选择企业信用模型，job_key=STAGE178-IMPORTED-CONTRACT-PREFLIGHT，仅只读预检1可计算、0阻断、来源verified，false等已提供字段显示available；缺失交易/其他资料仍降级。未创建新决策任务、评分或审批，已有169/173/174三个任务保留。
- 模板字典在390像素仅容器内横滚，无整页溢出，截图已验；默认视口恢复。无新依赖、后端端点、数据库迁移或Git提交/推送。

### 整体方向反思与后续入口

- 177—178把模型专属字段口径连接到实际供数模板、原子导入和批量预检，减少客户手写嵌套路径和比例/金额误填，继续服务指标、评分卡、规则和评级/额度/账期目标。
- 当前模板仍依赖用户填写JSON。后续优先增加按字段字典生成的结构化供数编辑，显式区分未提供、0与false，展示比例/金额口径及导入/评分必填差异，只准备/下载草稿并复用已有预检提交；不直接覆盖存量画像或绕过资产治理。该入口应服务实际客户接入，不另建平行模型评分或数据校验引擎。
- 真实PostgreSQL/OIDC/RLS、客户合同签认、成熟标签及模型有效性校准仍待外部依赖；不能以合成演练代替生产验收。整体goal保持active，不声称“所有阶段完成”。

### 连续开发上下文

- 新modelImportPreparation.ts、ModelImportPreparationPanel.tsx及modelImportPreparation.test.tsx；DecisionSandbox/DecisionBatchReadinessPanel接入，CounterpartyImportPanel共用文件/粘贴准备函数。保留全部累计与用户改动，分支feature/indicator-factory，不提交/推送、不派生子代理。
- 隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db仍0122、客户策略v3，新增178合成主数据及两次导入预检；现客户active23户。前述173/174任务及175—177只读结果仍可复用，真实客户/共享环境未变更。
- 本轮自建服务8019 session22807、5210 session39431；归档时停止这两项，用户原5207/5208/8018不动。浏览器browser/stage170Tab(id9)/stage170Viewport复用，默认视口恢复，客户经理停留178导入后的批量只读预检及模板字典。

## 2026-10-10 第 179 阶段：结构化供数编辑与跨页面导入草稿承接

### 已实施与验证

- 新modelInputDraft.ts与ModelInputDraftEditor.tsx，单笔及逐笔批量预检的模型模板增加中文字段表单、用途/单位提示、枚举建议、未提供/true/false三态、多企业独立草稿、删除当前草稿和字段搜索。初始不复制预检主体资料或默认值，未知保持空白/null，0与false计为已填。
- 字段合同增加可选input_type，治理评分卡按固定绑定的numeric/categorical/boolean说明填写类型，前端模板消费该类型；单位/比例尺度未知仍needs_confirmation，不借用native单位。新增字段为可选说明，历史不回填，不变更评分/缺失/阻断逻辑或数据库结构。
- 前端检查JSON填写类型与数值表示，不做评分分箱或业务校验。带百分号/千分位/币种、非有限数、下溢及不安全整数提示纠错，保留原编辑文本并禁用错误草稿导出/承接，不用null“修正”错误。数值不缩放，类别识别值仅作建议，其他值仍交原导入合同/评分器判定。
- 可下载填写后的model-import-*-draft.json，允许主体未补齐的有效JSON草稿保存；直接带入前要求每户4项主体已提供、无格式错误。App按租户及客商manage/view/imports:view权限提供承接，消费后清空；文件名model-input-form-draft.json、新批次号、默认reject，复用既有预检/哈希核验/显式提交。只做浏览器内草稿搬运，不保存映射、不自动预检、提交、决策、审批或覆盖存量。
- App在身份切换、会话失效、加载身份失败时清空待消费供数草稿，客商中心/沙箱按tenant+subject重建；原预检/请求变化仍使编辑区失效。没有localStorage/后台自动存储，页面说明离开前下载保存。已消费草稿不因重复导航重放。
- 前端54 passed（17 files）、TypeScript production build、git diff --check、Python compileall通过；后端专项42 passed、116 subtests，全量996 passed、1 skipped、311 subtests（136.32秒）。测试覆盖空白/0/false、原比例/金额、错误数值、极小/过大数、文本与枚举保留、对象/布尔类型、多户独立、500上限、缺主体但可保存草稿及权限依赖承接入口。治理numeric/category的input_type有实际断言。
- 浏览器科创表单初始0已填、4主体缺口；输入7%显示格式错误并禁用下载/带入，改0.07恢复。填0软件著作权、审计false、主营业务收入1234567.89元及4主体字段，共8已填；新增第二户全部空白、主体缺口4，删除第二户恢复第一户；搜索研发仅过滤显示，已填资料保留。
- 实际下载/Users/ocean/Downloads/model-import-tech_enterprise_basic-draft.json，50列/1户/8已填；真实解析核验0、false、0.07、1234567.89及未填银行数量null。390像素表单一列、字体及提示可读，整页scrollWidth=390；截图验收并恢复1280默认视口。
- 直接带入客商中心后记录与50列映射一致；SQL核验承接前后导入批次仍4、目标客商仍0，证明未自动预检或写主数据。随后明确预检STAGE179-STRUCTURED-FORM-IMPORT通过并显式提交1户，batch_id=41cd5357-6390-474e-ab2d-aeaea5bdaad0，新stage179_form_001/STAGE179SYNTH001/阶段179合成科创供数企业。
- 存储tech_enterprise恰好四项：software_copyright_count=0、rd_staff_ratio=0.07、main_business_revenue=1234567.89、audited_financial_report=false，未填叶子不进入扩展画像，无模板说明混入。
- 从提交批次承接到科创只读预检STAGE179-STRUCTURED-TECH-PREFLIGHT：1可计算、0阻断、来源verified；四项已提供available，银行数量仍missing/降级。未创建新评分、任务或审批，沿用169/173/174三个执行任务。
- 切换审计身份后旧预检、编辑器和带入按钮均清空；恢复客户经理进入客商中心时文件内容为空、无旧模型草稿说明，确认已消费承接不重放。所有验收只在隔离SQLite合成数据进行，不替代真实客户或生产依赖验证。

### 整体方向反思与后续入口

- 本阶段让业务用户按中文字段和用途准备科创/企业信用评分输入，减少手写JSON与来回上传，并维持统一导入、质量来源和模型预检链路，继续服务核心产品而非扩张外围运营能力。
- 草稿已可下载，但尚不能恢复到结构化编辑器继续填写；后续优先补“保存草稿→按当前固定模型合同核对→恢复编辑”，严格比较模型/运行配置/映射，不信任文件字典替换当前口径，不自动转换旧类型或覆盖当前草稿。先补这个闭环，避免继续堆叠入口。
- 真实PostgreSQL/OIDC/RLS、客户合同签认及成熟标签校准仍待实际受控环境。输入预检可计算、导入来源verified均不等于已批准授信或模型实际有效。整体goal保持active，无Git提交/推送。

### 连续开发上下文

- 新modelInputDraft.ts、ModelInputDraftEditor.tsx、modelInputDraft.test.tsx；ModelImportPreparationPanel及helper、DecisionSandbox、DecisionBatchPanel/ReadinessPanel、App、CounterpartyImportPanel、styles/types接入。后端只增decision_input_contract.input_type及相关断言，无新端点/依赖/迁移，保留全部累计与用户改动。
- 隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db仍0122/客户策略v3，客户active24户，新增179合成客商/来源批次。新批次及上面下载包可用于恢复编辑验收，178下载包仍为企业信用空白模板。
- 原tab9已关闭；browser连接保留，新tab10用stage179Tab绑定，旧stage170Tab不可再使用。stage170Viewport仍对应当前browser，默认已恢复。当前客户经理在客商中心，内容为空、无自动重放。
- 本轮自建后端8019 session14316、前端5210 session92259，归档时停止；用户原5207/5208/8018未动。下一轮按隔离库按需启动。分支feature/indicator-factory，不提交/推送、不派生子代理。

## 2026-10-10 第 180 阶段：已保存供数草稿核对与恢复编辑

### 已实施与验证

- 新ModelInputDraftRestore.tsx接入结构化编辑器，支持JSON文件（最大2MB）与粘贴。先预览企业列表、已填数量和主体缺口，明确恢复替换当前全部草稿，显式确认后才应用；取消或任何核对错误均不改变现有rows。异步文件读取有序列保护，切换输入、取消或卸载使旧读取失效。
- restoreModelInputDraft复用既有模板解析，再严格比较模型key/version/runtime_config_hash、input_contract_version和完整来源→目标映射，映射对象键顺序不影响结果。文件fields/instructions不替换当前口径；数据按当前字段类型转换成表单文本并逐项校验往返值，整包有错不部分恢复。
- 数字字符串、布尔字符串及错误对象类型不自动纠正；空/纯空白文本不能与null区分时明确拒绝。缺列/null恢复空白，0/false和原始比例/金额保持。原始JSON数值扫描跳过字符串，拦截解析前的下溢、非有限数和不安全整数，避免1e-400静默恢复成0。
- 前端61 passed（17 files）、TypeScript production build及git diff --check通过。新增恢复测试覆盖多户往返、缺主体继续保存、可选列省略、BOM、伪造字段字典不影响当前口径、模型/配置/合同/映射不一致、错误类型与空白文本、JSON对象、不安全数及2MB上限。初轮3项测试fixture/预期错误已修正；最终全量通过。本阶段纯前端，无新增后端/依赖/迁移，沿用179后端996 passed、1 skipped、311 subtests，不宣称本轮重复执行后端全量。
- 浏览器使用179实际下载的50列科创草稿。预览1户/8已填时现有企业名保持，取消后仍保留；明确恢复后0、false、0.07、1234567.89与未填银行数量均正确。旧模型版本拒绝且无替换入口，现有表单保持。
- 恢复两户草稿，第二户3项已填、3项主体缺口，第一户内容独立，直接带入按钮禁用。第一户研发比例改0.08后实际再次下载2户/50列；Node逐项对比第一户除该项外全部与179原草稿相同，第二户0/false/null保留。文件为/Users/ocean/Downloads/model-import-tech_enterprise_basic-draft (1).json。
- 390像素整页scrollWidth=390，截图检查恢复表单、提示和按钮可读，默认视口已恢复。模型切企业信用后旧编辑器与恢复区均消失。文件选择和粘贴复用同一helper，本轮浏览器实际验收粘贴路径，未宣称操作过系统文件选择器。
- 验收仅只读预检和本地草稿操作，无新导入/评分/审批请求。隔离库观测imports5、executions14、jobs3、approvals0；保留179合成客商，不覆盖用户原服务或真实资料。

### 整体方向反思与后续入口

- 177—180已形成“字段口径→空白模板→结构化填写→下载保存→恢复继续→统一导入”的完整准备旅程，降低企业评分和授信供数错误，仍围绕核心产品。
- 业务可用性仍有明显缺口：此能力入口集中在接入沙箱，业务人员需先生成技术预检才能准备资料。后续优先把按模型准备资料与缺口诊断接到客商中心，复用租户资产目录、只读预检和统一导入链路，并区分空白新建与已有资料覆盖，避免另建评分或写入通道。
- 真实PostgreSQL/OIDC/RLS、客户字段合同签认及成熟标签/模型校准继续待受控依赖；整体goal保持active。本阶段完成不代表所有后续开发或生产验收完成，不提交/推送Git。

### 连续开发上下文

- 新frontend/src/ModelInputDraftRestore.tsx；modelInputDraft.ts、ModelInputDraftEditor.tsx、modelInputDraft.test.tsx、styles.css接入。保留所有累计与用户改动，分支feature/indicator-factory，不派生子代理。
- 隔离库仍/private/tmp/fengkong-stage163-gfMmQU/demo.db，0122/客户策略v3/active24户；无新主数据、决策任务或审批。179原下载与本轮(1)下载均保留，仅为合成演练。
- browser连接保留；tab列表起初为空，新stage180Tab绑定本轮页面（请下次先确认tab列表），stage170Viewport继续使用且已reset。当前客户经理在沙箱，模型已切企业信用，旧科创预检/编辑已失效。
- 本轮自建后端8019 session91930、前端5210 session37439；后续持续开发可复用，归档时只停止这两项，用户原5207/5208/8018不动。

## 2026-10-10 第 181 阶段：客商中心业务模型供数工作区

### 已实施与验证

- 新CounterpartyModelPreparationPanel.tsx、counterpartyModelPreparation.ts及测试。客商中心置顶可展开的“按模型准备客商资料”，先选择当前租户未归档企业，按名称/编号/信用代码查找；搜索保留已选企业。支持企业评级、供应商准入、授信额度、账期四场景与授权模型/版本/配套管线版本。
- 当前租户目录按需加载，可重试/刷新；模型版本只配其声明的pipeline_code，缺少配套授权配置时禁用检查，不自动选无关活动管线；字符串版本原样保留。复用POST /decisions/input-readiness，只传客商编号/input:null让后端读取当前画像，来源自动核对，调用方不覆盖平台政策，不发起评分/审批。
- 复用补数清单、字段合同及模型供数模板/结构化编辑/草稿恢复。单独展示执行输入是否通过与来源阻断原因，保留规则/筛查诊断性质。初始表单全空，不复制当前客商原值，不把部分评分字段当成完整存量主数据。
- 企业、画像hash/row_version/updated_at、模型/版本、管线版本、场景变化清除旧报告与编辑区；目录刷新先清旧报告。序列防止旧请求、旧目录和卸载后响应回写。提示关闭/切换前下载，关闭工作区销毁临时编辑。
- App按decision_api:view+execute提供业务检查入口，导入承接仍额外要求客商manage/view/imports:view并核对tenant_id。CounterpartyImportPanel从仅mount消费改为响应新的承接草稿，先缓存待载入、消费App临时消息，明确提示替换当前记录/映射/预检；确认才applyPreparation并默认reject，取消保留当前编辑。沙箱跨页承接也采用此确认保护，不再自动载入。身份切换按既有tenant+subject key清空工作区、待载入与导入编辑。
- 页面功能分区更新为模型供数、主数据导入、组合评级、企业画像；新工作区及确认按钮沿用平台主次按钮样式，窄屏单列、提示可读。无新增API/依赖/数据库迁移。
- 前端65 passed（18 files）、TypeScript production build、git diff --check通过。新增测试验证配套管线隔离、未授权版本/缺少管线拒绝、字符串版本、不携带行内画像/质量策略覆盖、四场景请求与按需进入的说明。初次测试fixture的source_scope与asset_type不符合实际类型，已按真实契约修正，最终构建通过。本阶段无后端改动，沿用179全量996 passed、1 skipped、311 subtests。
- 浏览器客户经理在客商中心选择stage179_form_001及科创模型，生成只读报告、59条清单及50列表单；执行输入通过，表单仍0已填/4主体缺口。恢复179真实下载草稿得到8项输入，再同页承接到导入区。预览/取消均保持“阶段181需保留的导入草稿”；确认才载入1户/50映射、JSON格式和reject策略。
- 切账期后旧报告消失，页面显示必须可核验来源；检查cp_supplier_low_001显示“当前输入没有已通过数据合同的质量证据”，不以本地表单绕过。刷新目录后旧结果消失。
- 审计身份没有供数工作区、编辑器或待载入；回客户经理时工作区关闭、导入内容为空，已消费草稿不重放。390像素scrollWidth=390，最终截图核对主按钮及控件样式，已恢复默认视口。验收未自动导入/执行，SQL前后imports5、executions14、jobs3、approvals0，均不变。

### 整体方向反思与后续入口

- 业务人员可在客商中心完成“选择模型→检查资料→按口径填写/恢复→送统一导入”，解除能力只藏于技术沙箱的使用障碍，直接服务企业评级/额度/账期核心流程。
- 下一主要缺口是存量补数：当前全量覆盖合同仍要求用户完整保留已有资料。后续先调查服务端完整画像、扩展字段、版本和导入来源冻结方式，设计受控合并与提交前差异核对；必须保留未提供/清空的区别、原有字段和乐观锁，不用空白模板覆盖存量，不直接添加绕过质量证据的平行写接口。
- 当前只读检查通过或来源verified不等于业务授信批准或成熟模型有效性。真实PostgreSQL/OIDC/RLS、客户字段合同签认、成熟标签及阈值校准继续待受控依赖；整体goal保持active，不声称所有开发或生产验收完成。

### 连续开发上下文

- 新CounterpartyModelPreparationPanel.tsx、counterpartyModelPreparation.ts、counterpartyModelPreparation.test.tsx；App、CounterpartyImportPanel、styles.css与本记录/README更新。保留所有累计与用户改动，feature/indicator-factory，不提交/推送Git，不派生子代理。
- 沿用隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db，0122/客户策略v3/active24户，无新增主数据/导入批次/决策任务/审批。本轮180下载(1)及179原草稿仍可用于恢复回归。
- 当前browser tab11绑定stage180Tab，旧stage179Tab/tab10不再使用；stage170Viewport已reset。客户经理停留客商中心，供数工作区关闭、导入草稿为空，无待载入消息。
- 自建服务仍8019 session91930、5210 session37439；归档时只停止这两项。用户原5207/5208/8018不动。后续继续从受控存量补数调查入手。

### 下一阶段已完成的只读调查

- CounterpartyRepository._view把extensions_json展开至响应根级，profile_hash则对包含extensions容器的完整存储内容计算；不能把客商响应简单复制成导入主体或丢弃未知根级扩展。当前CounterpartyView允许额外字段，前端Counterparty静态类型尚未声明完整扩展合同。
- 普通CounterpartyUpdate有expected_row_version，external/internal/financial/extensions都是整体容器替换，不能直接当深层补丁使用。另行手工维护会改变画像并使旧来源证据不匹配，不能把“保存成功”当成重新获得导入来源。
- CounterpartyImportRepository在预检时冻结_expected_row_version和_expected_profile_hash，提交时重查；当前CounterpartyImportPrecheck没有客户端读基线版本/哈希参数。因此若先读旧画像、合并草稿，再在预检前遭遇并发更新，现有提交锁不能识别客户端的过旧合并基线。受控补数必须覆盖这个窗口，不能仅靠前端深合并后普通update导入。
- 此处仅记录调查，尚未新增补数合并端点、基线合同或实现第182阶段。后续优先设计复用导入质量报告和原子提交的受控补数，而非绕开既有门禁。
- 本轮归档已停止自建8019 session91930与5210 session37439；用户原服务不动。下轮按既有隔离库环境启动，browser/stage180Tab(tab11)/stage170Viewport仍可按实际tab列表复用。

## 2026-10-10 第 182 阶段：存量企业受控模型补数与并发闭环

### 已实施与验证

- 新backend/counterparty_supplement.py，从完整存储字段明确提取canonical资料，保留extensions容器、未知客户资料及既有评级/额度/账期。新只读POST /counterparties/{id}/supplement-draft，需要客商维护/查看/导入查看及决策查看/执行权限，先锚定当前租户活动客商，再复用输入预检重新核对readiness_hash、模型运行配置及字段合同。SQL监听证明预览没有DML，成功响应no-store。
- 单户按当前模型目标路径补数，主体若填写须一致；数值/布尔不自动转换。未提供/null深层保留，0/false写入，不支持清空；拒绝危险/父子冲突路径、对象与单值破坏性替换、空白文本、非有限数和不安全整数。空/全null对象不新建无意义容器；复用CounterpartyCreate最终验证。
- 下载和承接完整counterparty-supplement-import-v1文件，含records、tenant_id、baselines、patches，最大2MB。原导入预检要求update+空映射、逐户编号一一对应，核对读基线、重新合并并比较完整记录，过期/被改合并结果阻断；原文、质量报告和预检哈希冻结全链路，原提交锁与原子事务继续保护预检后变化。质量报告supplement_lineage记录基线、变化路径与继承资料不是新事实。
- 客商工作区复用空白供数表单，支持不填主体只补变化项，预览中文名称/技术路径/原值/新值，显式确认后才替换导入区完整草稿、update及空映射。取消保留原编辑；修改表单、切企业/模型/场景/画像、刷新、卸载使旧预览和异步响应失效。普通导入仍需主体齐全且默认reject。差异区增加固定页头滚动间距与窄屏表格约束。
- 后端全量1003 passed、1 skipped、333 subtests passed；前端67 passed（19 files）、production build、compileall与git diff --check通过。新增7项后端测试覆盖只读完整继承、新来源强制核验、读取→预览→预检→提交三窗口、权限/跨租户/归档、合同/内容/映射篡改、类型与身份、递归合并、两户冲突后前行回滚。初轮fixture缺少配套管线及跨租户检查顺序已修复，不放宽生产资产校验。
- 浏览器在隔离库选择stage179_form_001/科创模型，只填bank_credit_count=0、主体留空，预览未提供→0；改为1使旧预览清除，取消预览/取消载入不写主数据且保留原导入文本。确认载入完整16字段+基线v1+patches，原四项科创数据及台账均保留。承接前后imports5、executions14、jobs3、approvals0，主数据v1，证明没有自动预检/提交。
- 显式预检并提交STAGE182-CONTROLLED-SUPPLEMENT，batch_id=93189661-fa18-4ddc-aaff-1b771c33c1e3，企业v2仅增加银行数量0，原0/false/0.07/1234567.89保持。提交后旧报告清除；账期required场景重新检查通过来源门禁，评分输入覆盖9/50→10/50，清单59→58。另预览研发比例0.07→0.08但未承接/提交。390像素scrollWidth=390，截图检查中文标签/提示/按钮后恢复默认视口；审计角色无供数区，回客户经理草稿不重放。
- 最终隔离库imports6、executions14、jobs3、approvals0；仅增加已显式提交的合成补数批次，不修改真实客户或用户原服务。本轮验证不替代PostgreSQL/OIDC/RLS或真实客户验证。

### 整体方向反思与后续入口

- 本阶段补齐“存量企业检查缺口→只填变化→比较合并→统一质量导入→复检”的主业务闭环，避免部分模型供数覆盖完整画像，继续服务指标、评分卡、评级/额度/账期而非扩张外围功能。
- 下一入口优先消除保存补数包后再次使用的摩擦：当前文件仍可走JSON导入，但用户须手动保持update及空映射；补数基线与继承边界也只在差异预览清晰展示。应识别保存的补数包、显式载入正确配置，并在历史批次展示变化路径/基线与继承边界，复用原提交链路，不另建写入接口或宣称来源真实性。
- 真实PostgreSQL/OIDC/RLS、客户字段合同签认、成熟标签及阈值校准仍待受控依赖；goal保持active，不宣称全部阶段或生产验收完成，不提交/推送Git。

### 连续开发上下文

- 新backend/counterparty_supplement.py、frontend/src/modelSupplement.ts及测试；counterparty_import_repository/routers/counterparties、工作区/编辑器/导入承接、types/api/styles接入。无新依赖或迁移；保留全部累计与用户改动，不派生子代理。
- 沿用/private/tmp/fengkong-stage163-gfMmQU/demo.db，0122/客户策略v3/active24户；stage179_form_001当前v2含5项tech_enterprise资料，新补数来源批次见上。179/180下载草稿仍是当时输入，不能当作当前完整存量覆盖。
- browser现tab12绑定stage182Tab，旧tab11失效；stage170Viewport已reset。客户经理回客商中心，待下一轮确认实际页面状态。自建8019 session14652、5210 session61582可在持续开发期间复用；归档仅停止这两项，用户原5207/5208/8018不动。

## 2026-10-10 第 183 阶段：保存补数包恢复与历史批次业务解释

### 已实施与验证

- 新modelSupplementImport.ts识别counterparty-supplement-import-v1；完整核对租户声明、1—500户记录、逐户基线/patches、唯一编号、版本/哈希/补数字段路径、2MB限制。不支持的版本、缺失基线、额外/错配编号或危险路径明确报错，不悄悄提取records当普通覆盖。
- 解析仅用于识别信封和展示摘要，原文除UTF-8 BOM外逐字保留，不parse后重序列化完整资料，避免继承资料数值被前端JSON舍入。原数据、null/0/false、未知扩展和全部基线保持；服务端继续是内容与并发有效性的最终检查。
- CounterpartyImportPanel文件选择/粘贴/同页承接共用补数载入函数，完整原文+JSON+update+空映射，清除旧模板选择和预检，提示仅检查文件结构。损坏包不改变当前映射与策略；普通模型模板仍走原解析和reject。修改文本清除过时载入摘要，补数包声明租户不当作当前授权。无新后端接口/依赖/数据库迁移。
- 新CounterpartySupplementLineage.tsx在V2批次质量报告旁展示继承边界和预检时状态；展开每户读取版本、画像哈希和可核验变化路径，明确历史匹配不代表当前有效。错误行无变化路径时不推断缺口为零，基线过期指引重新检查生成。内容长时局部滚动，哈希和路径换行；182差异表窄屏三列同时可见。
- 前端71 passed（20 files）、production build及git diff --check通过。新增4项测试覆盖完整原文保留（含不能舍入的继承数字字面量）、普通文件不误识别、损坏/未知版本/编号/版本哈希/路径/2MB拒绝及历史状态说明。后端无本阶段变更，沿用182全量1003 passed、1 skipped、333 subtests，不宣称重复跑全量。
- 浏览器将182基线v1旧包重新粘贴载入，逐字比较原文一致，旧错误映射被设为空、策略update。显式预检STAGE183-RESTORED-STALE-SUPPLEMENT（4eeaac89-db97-4401-8cad-d58e8ba48c45）被阻断，无提交按钮，主数据仍v2。历史182已提交批次展示基线v1及银行数量变化，文字明确是预检时匹配；390像素scrollWidth=390，截图检查哈希/路径换行，恢复默认视口。
- 缺失基线的损坏包加载报错，当前skip策略和keep→name映射保持。首次连续操作遭遇身份切换后加载未稳定、表单被刷新，分步确认页面稳定后重新验证通过；不将失败步骤算成功，不修改服务端门禁。
- 当前v2画像重新预览研发比例0.07→0.08并实际下载/Users/ocean/Downloads/model-supplement-stage179_form_001.json。CLI核对包含原5项资料、v2基线及唯一比例patch；从实际下载内容粘贴恢复，显式预检STAGE183-RESTORED-CURRENT-SUPPLEMENT（ef794813-23b8-4457-8a7d-5fbbffe4be34）通过，等待显式提交。本阶段没有提交该包，存量研发比例仍0.07，v2保持。文件选择与粘贴共用helper，实际浏览器验证下载→粘贴路径，未操作系统文件选择器。
- 最终隔离库imports8（本阶段新增1阻断+1预检通过）、executions14、jobs3、approvals0；stage179_form_001仍v2/银行数量0。全部合成演练，不替代客户生产来源或真实依赖验收。

### 整体方向反思与后续入口

- 177—183已形成按模型准备、填写、保存恢复、存量差异合并、统一导入和来源复检的主业务闭环。当前补数可用性已明显改善，后续不继续无限扩张文件格式与外围运营能力。
- 下一优先回到模型使用效果：评估在受控补数预览中展示同一固定资产下“补数前后输入覆盖、阻断/降级字段变化”，只做只读诊断，不把缺口减少表述为评分提升或授信批准。应先核对现有完整运行输入映射与只读预检复用方式，保证前后模型/管线版本和原值语义一致，不新增平行评分实现。
- 真实PostgreSQL/OIDC/RLS、客户字段合同签认、成熟标签与阈值校准仍待受控依赖；goal保持active，不宣称所有阶段或生产验收完成，不提交/推送Git。

### 连续开发上下文

- 新frontend/src/modelSupplementImport.ts、CounterpartySupplementLineage.tsx、modelSupplementImport.test.tsx；CounterpartyImportPanel、CounterpartyModelPreparationPanel、types/styles及README/本记录更新。保留全部累计和用户改动；feature/indicator-factory，不派生子代理。
- 隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db保持0122/客户策略v3/active24户。183当前包尚未提交；文件保存的是v2基线、比例0.08合并结果，不能把它当作已落库资料。旧182v1包按预期过期。
- browser仍stage182Tab/tab12、stage170Viewport已reset。当前客户经理在客商中心，工作区科创模型、v2比例变化预览；导入区选中183当前预检通过批次但未提交。连续开发可复用8019 session14652、5210 session61582；归档时仅停止这两项，用户原5207/5208/8018不动。

## 2026-10-10 第 184 阶段：同一固定资产下补数前后输入诊断对比

### 已实施与验证

- 先核对完整运行输入映射：CounterpartyRepository._view在根级展开extensions，标准字段和读取元数据覆盖扩展键；不能把canonical的extensions容器直接当运行输入。补数服务从完整合并结果按相同投影形成内存候选，保留未修改资料及读取元数据，不构造/保存ORM新画像，不借用旧来源门禁判定草稿已验证。
- preflight_decision_input新增仅内部可用的comparison_input关键字参数，公共请求合同不变。一次resolve_graph后，当前画像和候选共用同一assets对象及assess_decision_input，复用现有治理评分卡分箱匹配，不另建评分/规则/筛查引擎。不路由、不执行管线、不创建评分或审批。
- 新compare_model_input_readiness核对模型运行配置、完整资产图、字段合同及模型类型一致，按字段与模型位置保留重复引用。返回前后可用输入/覆盖/阻断/降级/可计算状态、解除与新增阻断、输入状态变化、读取诊断哈希及comparison_hash；不返回草稿quality_gate或ready_for_execution_inputs，不把当前来源证据提升给未提交草稿。未修改源值不复制成新来源事实。
- 新ModelInputComparisonPanel.tsx接入补数差异区，中文前后对照、覆盖百分点和状态变化，新增阻断明确提醒；已有有效值变动导致覆盖不变时明确不能推断评分或业务结论不变。固定资产/合同/校验哈希按需展开，复用编辑/选择/刷新失效保护，窄屏三列同时可读。
- 后端全量1005 passed、1 skipped、336 subtests passed；前端73 passed（21 files）、production build、compileall与git diff --check通过。新增后端测试验证null非法输入→真实0/false解除3项阻断、无主数据变化和对比哈希；治理评分卡命中边界变化新增阻断、有效值变化覆盖不变以及不同配置/资产/合同拒绝。沿用182 SQL监听覆盖新预览路径无DML；前端测试验证百分点、输入与批准边界、新增阻断和覆盖不变说明。
- 浏览器基于当前stage179_form_001/v2预览研发比例0.07→0.08，前后均10/50、20%、0阻断/40降级，明确覆盖0个百分点、不能推断评分不变。再填国内发明专利数量0（原未提供），草稿11/50、22%、降级39，唯一输入状态变化为该字段missing→available，未将0当未知。已存在银行数量0同值不算变化。
- 390像素scrollWidth=390，实际截图检查原值/新值和对比三列、中文说明；已恢复默认视口。切账期场景清除原诊断与对比，然后关闭工作区。未载入/预检/提交本阶段候选，数据库imports8、executions14、jobs3、approvals0均不变，存量仍v2/研发0.07/银行0，无发明专利字段。
- 本阶段无新端点、依赖或迁移；验证使用隔离SQLite合成数据，不替代真实客户、PostgreSQL/OIDC/RLS及表现标签验证。

### 整体方向反思与后续入口

- 补数能力已从“填入并保存”提升为“解释这次补数改善了哪些模型输入”，继续服务指标、模型和企业评级/额度/账期主线。输入改善与评分、授信和模型有效性明确分开，避免为路演效果生成虚假收益或默认好值。
- 下一阶段应围绕治理评分卡验证这一闭环：用固定、合成且可追溯的评分卡实例走“指标/分箱/权重→发布资产绑定→客商输入预检→补数新阻断/解除阻断→统一导入→正式模型执行证据”，检查当前功能之间是否仍有断点。优先复用现有评分卡管理、模型绑定与决策端点，先调查已有测试/演练再补缺失，不新增平行评分或自动授信路径。
- 当前输入覆盖仍低，缺失默认值可计算不代表客户资料完整或模型成熟；真实合同、标签、校准和生产依赖继续待受控环境。goal保持active，不宣称全部开发/生产验收完成，不提交/推送Git。

### 连续开发上下文

- 新frontend/src/ModelInputComparisonPanel.tsx及测试；backend/decision_input_readiness、decision_api内部参数、counterparty_supplement、前端types/工作区/styles和README/本记录更新。保留全部累计/用户改动；feature/indicator-factory，不派生子代理。
- 沿用/private/tmp/fengkong-stage163-gfMmQU/demo.db，0122/客户策略v3/active24户，仍只有182补数已提交。183旧包blocked、当前包prechecked且未提交；实际下载包/Users/ocean/Downloads/model-supplement-stage179_form_001.json保存v2比例0.08，未包含184只读演练的发明专利0。
- browser仍stage182Tab/tab12、stage170Viewport已reset；客户经理在客商中心，模型供数工作区关闭。184内存候选随关闭清除，不代表已落库。下一轮先确认实际tab列表，旧tab11不使用。
- 本轮为加载184代码停止旧8019 session14652并重启为session10813；前端5210 session61582。归档时仅停止本轮自建两项，用户原5207/5208/8018不动。后续从治理评分卡端到端调查继续，先读已有测试/进度避免重复开发。
- 184归档已停止自建8019 session10813和5210 session61582，后端全量测试进程81584已正常退出。用户原服务不动；下轮按上述隔离库和环境变量启动，需要时复用实际浏览器连接。最终diff --check通过。

### 第185阶段：治理评分卡显式输入口径与自定义供数闭环（2026-10-10）

本轮承接用户“自动完成后续所有阶段”的授权，继续围绕指标配置、评分卡、规则和企业评级/额度/账期主线，逐阶段开发、验证和记录。没有提交或推送Git，没有使用子代理，保留所有累计与用户改动。

发现的业务断点是治理评分卡可以引用 `enterprise_risk.*` 等自定义运行字段，但供数工作区没有可复核的导入映射，只能排除。新增可选 `ScorecardIndicatorBinding.input_contract`：`source_kind`（raw/derived/provider）、`value_scale`、`unit`、`purpose`、`source_basis`、`import_target`。旧配置省略该字段；Pydantic序列化不为历史绑定新增null键，历史已存JSON和哈希不改写。不会借用同名内置模型的单位。

实现与边界：

- 独立 `backend/scorecard_input_contract.py` 校验来源、类型、尺度、单位及精确映射。只有显式raw允许映射；标准external/internal/financial叶子直接映射，自定义安全根的叶子映射到 `extensions.<运行路径>`。拒绝保留/身份/台账路径、危险键、超长路径及错误映射。比例单位必须为%，尺度分别区分小数比例和百分数值；倍数单位为倍；全局申请额度必须保持数值原值与元。
- 同一运行字段的重复引用必须具有一致的数据类型、来源、单位、尺度与目标；不同用途说明可独立保留。无合同旧卡保持原有语义；不自动放开未知路径的导入映射。派生/provider声明无手工映射，不代表计算链或服务已经建立。无效声明即使进入诊断也不能生成供数映射。
- HTTP schema与领域发布门禁双重覆盖；直接repository保存的无效合同只能作为无效草稿，不能提交。租户评分卡及模型嵌入评分卡覆盖在创建/更新、提交及批准时重新校验声明。保持已有“当前租户目录解析有效评分卡、执行时冻结资产图”的产品设计，不擅自改成始终使用旧嵌入版本。
- `describe_model_input`复用显式口径并保留分箱识别值；新合同进入现有预检哈希、空白供数模板、类型化表单和受控补数，不另建计算引擎、写接口、迁移或并行导入流程。来源声明本身不是已核验来源证据。
- 新前端独立编辑器解释每项用途；原始资料映射只读且按运行字段固定，切换派生/provider清空映射。新增只读摘要供独立复核页和已发布资产逐项查看，避免只有作者能看到合同。统一字体、输入控件、焦点和窄屏布局。

验证：新增自动化真实走通评分卡API创建/提交/独立发布→TRAIN/VALID/OOT合成快照开发验证/独立批准→绑定模型候选→固定快照Champion/Challenger比较及门禁→模型提交/独立发布→合成企业普通导入→自定义缺失字段预检→提供0的受控补数→原子导入提交→带质量证据的正式决策。核对命中“无变更”箱、评分卡版本/哈希、持久化资产快照里的完整输入声明、normalized输入及幂等重放证据；原额度30万元和账期30天保持不变。没有通过手动改状态绕过发布门禁。测试比较阈值用于合成流程演练，不代表客户机构验证阈值适用性。

浏览器技能验收：隔离演练库新增 `STAGE185_INPUT_CONTRACT` v1草稿，保存输入来源/单位/用途/依据，切换provider时映射清空、恢复raw映射；只读复核明细显示正确。草稿未提交、未发布、未绑定模型，没有修改生产模型或客户授信。390像素视口实际截图检查，scrollWidth=390；控件初始原生字体和边框已统一，视口已恢复。浏览器只操作正常UI，完整模型发布链路由隔离自动化测试完成。

最终验证：后端全量1029 passed、1 skipped、336 subtests passed；前端77 tests（22 files）通过，production build、compileall、diff --check通过。最终回归session24350已正常退出；首次增强断言发现版本为字符串及存储列名为normalized_input_json，按现有合同修正测试断言后完整回归通过，未改动运行时版本策略。

方向反思：本阶段消除了“评分卡可配置但客户不知道如何提供自定义输入”的实际断点，强化从配置到决策的可用性，仍服务于评级、授信、额度和账期主线。复用既有版本治理和供数入口，没有扩张出重复平台。真实生产依赖、真实OIDC/备份及客户标签有效性仍需独立证据，不以合成测试替代。

下一阶段候选：核对规则/筛查专用输入在供数工作区的责任说明与覆盖缺口，优先解决“评分可算但规则缺少资料”的用户困惑；先读取已有诊断、规则编辑和测试，避免重复建设。继续每阶段回归并保存反思，目标保持active，不宣称后续全部阶段或生产验收已经完成。

恢复上下文：仍在 `feature/indicator-factory`；演练库 `/private/tmp/fengkong-stage163-gfMmQU/demo.db`，原182—184企业补数与183未提交导入批次保留。本轮自建后端8019 session88057、前端5210 session13602继续供186阶段验收使用。浏览器复用连接变量browser，新变量stage185Tab，旧stage182Tab已无实际tab；stage170Viewport已reset。用户原服务不动。

### 第186阶段：客商供数的评分、来源、规则和筛查四类诊断（2026-10-10）

承接185阶段继续开发。核对现有实现发现：补数CSV已经包含规则/筛查项，接入沙箱也已有对应诊断组件，但客商供数工作区只直接展示模型评分与来源门禁，用户须下载清单才能看到非评分缺口。“执行输入检查通过”容易被误读为全部资料已齐全。没有重复建设导出清单，也没有凭规则表达式推断可手工供数的单位或映射。

新增独立 `DecisionPreparationDiagnostics`，复用同一次只读预检中的四类证据。摘要分别显示模型覆盖、来源是否绑定、规则静态覆盖与待运行条件、筛查实际求值与降级。观察来源明确“来源未验证（观察模式）”；已绑定通过质量门禁仍不等于每项事实均已核验。来源阻断保留alert。无筛查证据、证据不完整和本管线无筛查阶段分别说明，不将缺证据视作不适用。

原规则依赖诊断和筛查输入诊断通过可展开明细接入工作区，既有补数清单继续复用。说明本页表单仅承接评分合同中已有导入目标的字段；规则/筛查专用资料交数据团队核对，派生量交前置运行阶段，配置错误交模型/规则团队；不提供猜测值或自动映射。评分与来源摘要改为“评分与来源门禁通过”，明确规则/筛查当前diagnostic_only，不改变原决策阻断政策、不执行决策、不修改导入流程或数据库。

验证：前端全量80 tests（23 files）通过、production build及diff --check通过。新增组件测试覆盖评分100%但规则缺失/运行待产出/筛查降级、观察模式与来源阻断、筛查缺失/不完整/不适用的不同表现，确认不会变更报告或出现执行决策动作。186仅改前端展示；后端沿用185最终1029 passed、1 skipped、336 subtests passed，无后端变更，不重复跑相同回归。

浏览器技能验收：客户经理在隔离5210工作区选择内置演练企业 `cp_supplier_low_001` + general。实际只读预检显示评分24/24（100%）、规则静态7/7且4个条件待运行、筛查5/8并有3项缺失。展开规则/筛查明细，看到具体缺口及missing_score，不误导为无风险。390像素截图通过，scrollWidth=390；视口恢复，切换模型后旧四类诊断立即清除，关闭工作区结束演练。未提交导入、未创建决策或审批。

方向反思：这是让业务人员在同一入口理解决策资料完整度的可用性改进，继续服务于指标、评分卡、规则和企业评级主线；复用已有诊断和清单，未增加重复模块或放宽发布门禁。规则/筛查专用字段尚不能仅凭诊断自动进入受控补数，后续应先核对显式字段合同与指标来源治理，避免把计算产物或外部服务字段伪装为原始资料。真实外部依赖及客户数据验收仍待独立证据。

后续优先顺序：先核对“规则/筛查原始输入的显式合同与指标目录来源定义”是否具备可复用治理入口，再决定扩充供数合同；同时继续围绕客户首次接入、配置、验证、发布、决策与证据的完整操作链，不用无关运营功能替代主线。总目标保持active，阶段完成不等于所有后续工作或生产验收完成。

186归档上下文：演练库查询确认decision_executions仍14、counterparty_import_batches仍8；本轮185只增加一个评分卡草稿，186没有增加业务写入。自建8019 session88057与5210 session13602已停止，用户原服务不动。浏览器变量browser/stage185Tab可复用但须先确认实际tab列表；停服后页面不能继续调用API，按185记录环境重启即可。stage170Viewport已reset，客户经理在客商中心且工作区已关闭。所有阶段记录在本文件和README；无Git提交或推送。

### 第187阶段：筛查原始类型边界与错误信号修复（2026-10-10）

承接用户自动连续开发授权，先核对筛查依赖、指标工厂发布、租户冻结资产与评分输入合同。发现工厂指标原始口径尚无与评分卡等价的完整治理合同，不能从字段名、source_references或扁平依赖名猜出安全供数映射；本阶段未扩张手工补数范围。核对本机command -v，未发现docker、psql、podman；docs/evidence目前为既有本地schema证据，不能当作客户生产验收。

调查发现实际执行缺陷：boolean_hit及composite_boolean使用Python真值转换，字符串false、0及空对象可能被当成真实命中或未命中；numeric_bands的float转换会接受数字字符串，字符串Infinity还能绕过仅检查int/float的有限数保护。旧版JSON回退也有相同行为。这会改变风险信号、有效覆盖及后续筛查规则依据，应优先修复。

实施：

- 新rating/screening_input_validation.py作为工厂和旧版回退共用的输入边界，接受原有JSON数字/布尔语义，拒绝字符串、对象和错误数值布尔类型；非有限数及不能表示的超大整数沿用INDICATOR_NON_FINITE_VALUE。新INDICATOR_INPUT_TYPE_INVALID区分输入类型问题与通用分箱/配置问题。
- 不改变分箱评分公式、版本资产或准入政策；错误输入使用已有missing_score并标记待补充，不计入有效覆盖。工厂将无效求值结果设为None，依赖指标继续按原机制降级，不能用调用方同名指标值覆盖实际依赖。合法0、false、数值型命中标记和联合变更真实次数保持兼容，不把次数型字段强制改为布尔。
- 工厂布尔分箱边界必须是真实true/false，不再将字符串false边界转为true；此类错误仍是配置异常。无效原始类型的诊断不暴露实际原值。
- 筛查诊断页面和CSV补数清单提供类型纠错说明，提示数值用JSON数字、布尔用true/false、次数保留真实次数，字符串/对象不自动变成风险信号。无新接口、迁移或依赖，无额外自动拒绝/复核政策。

验证：针对性后端42 passed、22 subtests；最终后端全量1034 passed、1 skipped、357 subtests passed（143.29秒），前端全量82 passed（23 files），production build、compileall和diff --check通过。新增测试覆盖字符串false/0、数字字符串/Infinity、对象/列表、错误布尔边界、工厂与旧版回退一致、依赖传播、无原数据变更；合法联合次数及数值型标记保持原分数。真实run_decision_pipeline_sandbox执行评分→冻结风险筛查，核对字符串false不计严重命中、false正常无风险、true正常命中，并核对实际管线证据与同一冻结资产预检逐项一致。管线演练使用内置合成数据，无存量写入。

浏览器技能验收：新建stage187Tab，在隔离5210接入沙箱通过正常直接JSON表单补充四个筛查字段，其中负面新闻次数故意填写字符串0。只读预检显示评分24/24、筛查7/8、1项类型降级，页面明确纠错口径；实际截图显示文字正常换行。修改为数字0立即清除旧诊断，重新预检筛查8/8且类型提示消失。未执行同步决策、导入或审批。恢复内置客商模式，内联修改只属当前前端草稿，主数据未变化。最终隔离库executions14、imports8不变；本阶段未进行新390像素验收，不把桌面截图描述为移动验收。

方向反思：本阶段从继续扩展展示转向决策计算可靠性，直接保护指标、规则、企业评级与额度/账期的真实依据，未偏离主线。保留既有合法数值标记和联合次数，修复不可靠输入，避免为严格类型而破坏内置业务语义。来源真实性、客户口径签认、真实标签校准与PostgreSQL/OIDC/备份验收仍独立待办；输入检查通过不等于模型成熟或可生产上线。

后续优先：先审视筛查指标配置的领域校验（分箱边界、缺失分、权重等）在租户创建、提交和独立发布时是否一致，防止错误配置流入实际执行；同时设计可治理的筛查原始输入口径，只有具备明确来源、类型、单位、精确映射并经过既有复核链，才纳入统一补数。不要继续堆叠发布hash或自动伪造外部服务结果。goal保持active，阶段完成不等于全部后续开发完成；不提交/推送Git，不派生子代理。

187恢复上下文：仍在feature/indicator-factory，保留全部累计及用户改动，上级目录新增QCC材料等未动。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db维持0122、客户策略v3及既有草稿/导入批次。自建后端8019 session83450、前端5210 session33048用于本阶段浏览器验收；187归档停止这两项，用户原5207/5208/8018不动。后端全量session38439正常退出。browser连接仍可复用，旧tab列表曾为空，新stage187Tab为本轮界面，下轮先确认实际tabs；未修改视口。恢复服务用185记录环境变量。下一轮从筛查配置领域校验调查继续，先核对既有实现和测试，避免重复建设。

### 第188阶段：筛查指标领域校验、发布门禁与目录类型一致性（2026-10-10）

承接自动连续开发授权，核对发现租户指标覆盖此前主要校验身份与哈希，平台publish_indicator也未验证完整可执行分箱。错误边界、分数、缺失分及权重可能进入发布版本；内容哈希一致不能证明定义有效。本阶段补齐共用领域校验，未新增写接口、迁移或并行评分实现，没有Git提交/推送或子代理。

实施与兼容边界：

- 新rating/indicator_definition_validation.py，覆盖必需身份元数据、合法层级与点路径、受限表达式语法/安全、自引用与重复依赖、评分类型、全部分箱的运算符/边界/分数、缺失分及默认权重。数值边界和分数要求有限JSON数字，布尔边界要求true/false；错误报告包含scoring_json.bands[index].字段位置。
- 按现有聚合公式(weighted_score-1)/2约束筛查1至3分刻度、max_score=3。默认权重与Numeric(10,2)存储一致，0.01至99999999.99且最多两位小数，拒绝落库变0或舍入造成声明不一致的值。支持既有数值类型及ratio/percentage/days等目录可识别数值子类型，不为单位或来源做猜测。
- 保留数字分箱按顺序首次命中的业务语义；不因==0与<=2有交叠而重排/拒绝现有种子。报告明确语法/数值校验不证明区间覆盖、单调性或阈值适用，仍需固定样本与独立复核。跨指标缺失依赖与环继续交既有运行资产图验证，字段真实性和客户口径另行签认。
- 平台publish_indicator在读取/退役活动记录前校验，记录完整验证报告和原配置哈希；平台种子发布仍是已有受控维护入口，不宣称新增平台四眼审批。租户创建、更新、提交和独立批准复用同一校验，历史匹配哈希的错误草稿也不能通过；退回修改仍可用。新运行资产图拒绝历史错误定义，不回退另一个活动指标池，不改写旧发布行或冻结JSON/哈希。
- TenantRuntimeAssetResolver.indicator_definition在内存中统一应用可选字段默认值，供目录解析及冻结执行共用。真实API测试走创建→提交→独立批准→冻结求值，证明省略expression/dependencies/max_score/default_weight/seed_source仍能按声明默认值执行，冻结配置与哈希保持逐字结构一致，避免保存成功后运行AttributeError。
- 201项种子在第一笔写入前整批校验；--dry-run也检查全部定义。测试证明末项错误不会先写前面指标、发布记录或审计。该保护只针对种子配置错误，不宣称逐项commit的灌入对数据库/并发失败具备整批原子性。
- 全量检查发现“新成立企业”eri_4a0579982909读取external.established_years并用数值分箱，却标为boolean。按实际语义将种子改为years；没有静默更新既有数据库或哈希。已有错误版本使用前须经受控新版本或租户覆盖独立复核修订。
- 评分卡目录对既有池编码使用实际发布版本的名称与数据类型；自定义已发布年限/次数等数值子类型统一显示numeric，用正确连续分箱编辑器。保留原目录分类展示，未改变租户解析优先级。租户覆盖JSON编辑器增加筛查与评分卡刻度区别、权重及首次命中用途说明，并增加可访问名称。新docs/indicator-configuration-governance.md说明配置、发布、默认值和既有元数据修订路径。

验证与事实：

- 最终后端全量1050 passed、1 skipped、601 subtests passed（142.76秒）；前端82 passed（23 files）、production build、compileall、diff --check通过。最终后端session81528；针对性47 passed、274 subtests覆盖最后稀疏配置边界。首次全量1048、补种子后1049均通过；新增稀疏配置修复后重新跑最终全量，不拿早先结果替代最终代码。
- 201项源定义逐项验证且不修改/重排配置；实际python -m scripts.seed_indicators --dry-run返回count201、exit0。平台无效新版本不能退役原活动版本，也不新增版本/审计。租户错误创建/更新不改变有效草稿、版本与哈希；历史错误提交保持draft、错误批准保持pending_review且不活动，随后可正常reject。
- 首轮检查定位实际种子类型错误而非放松校验；测试中模拟历史错误发布后，补充finally恢复隔离夹具，避免污染后续用例。没有修改真实数据库来让回归表面通过。
- 浏览器技能验收新建stage188Tab：模型管理员在隔离5210模型实验室选股东变更，建立跟随平台、允许覆盖的目录。missing_score=0创建被422阻断，页面明确字段路径，数据库该指标覆盖数仍0。改成missing_score=1、名称“第188阶段隔离指标校验草稿”，正常创建tenant-v1 draft；未提交、未批准、is_active=0。实际截图检查说明正常换行，当前解析仍平台v1。浏览器没有执行决策、导入或审批；恢复客户经理并回客商中心。本阶段未做新390像素验收，不将桌面截图当移动验证。
- 最终演练库executions14、imports8不变。新增一条股东变更目录和一条未提交指标草稿；原评分卡STAGE185_INPUT_CONTRACT及182—184补数/183未提交批次保持。查询证实既有“新成立企业”仍boolean/v1，说明种子修订未暗改历史发布记录；当前默认模型未选择该错误定义。

方向反思：本阶段把指标配置的技术可执行性从“有版本和哈希”推进到“发布前验证内容”，同时消除指标类型与前端分箱不一致，直接保护企业评级、额度和账期决策的实际依据。没有继续叠加外围运营或形式证据，也没有声称校验通过即模型成熟。真实PostgreSQL/OIDC/备份、客户口径签认和真实标签校准仍待受控证据，goal保持active。

后续优先：现在可回到筛查专用输入的可治理供数闭环，先设计明确来源、类型、单位、尺度和精确映射，优先原子字段及联合指标的已声明原始路径。调查是否可在既有scoring_json中承载可选合同并随租户复核/冻结，不先假定需要新列/迁移；派生量、provider及扁平名称不得反推为手工字段。随后使已治理的筛查资料进入现有统一导入/受控补数，独立于模型评分覆盖，不误改diagnostic_only政策。仍要通过配置→独立发布→客户准备→正式执行的整链验收，不止继续增加诊断文案。

188恢复上下文：feature/indicator-factory及全部用户/累计改动保留，上级目录素材未动。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db仍0122、客户策略v3。新指标草稿asset_type=indicator、asset_code=eri_shareholder_changes_1y、tenant-v1、missing_score1、非活动，未提交；目录跟随平台、允许覆盖。自建8019 session12725、5210 session89430已停止，用户原5207/5208/8018不动。browser可复用但tabs曾为空后重建，新变量stage188Tab；下轮先查实际tabs，不复用旧失效tab；未改视口，客户经理在客商中心。最终后端回归session81528已确认正常退出，exit0。下一轮按上述筛查输入合同调查推进，不提交/推送Git，不派生子代理。

### 第189阶段：筛查输入合同、独立复核与统一供数闭环（2026-10-10—11）

用户授权继续自动开发全部后续阶段，每阶段验证、保存上下文并结合产品目标反思。承接188的指标配置校验，打通筛查专用资料从配置到正式决策的实际供数流程；不将阶段完成当作全部开发或生产验收完成。

已实现：

- 评分与筛查共用rating/input_contract.py中的合同、精确映射和保留路径边界；backend/scorecard_input_contract.py保留兼容导出，客商schema复用同一保留字段集合，避免rating反向依赖backend schema。
- 原子筛查可在scoring_json.input_contracts逐项声明field_path、numeric/boolean及input_contract，包含raw/derived/provider来源责任、单位、尺度、用途、统计依据和精确导入目标。联合原子指标按input_fields逐字段声明真实次数或布尔；派生/复合层不能从表达式名称反推手工路径。未知字段、重复、类型、单位、映射或来源冲突的单项合同由既有领域校验拒绝，复用平台发布、租户创建/更新/提交/批准和运行图检查。
- 合同嵌入原JSON，未新增列或迁移；没有重写旧定义或哈希。新声明按类型收紧真实求值器输入，旧资产保留187的既有合法类型边界。合同本身不创建外部服务或计算任务，不是来源真实性证据。
- screening_readiness新增不带原始值的input_fields，从冻结定义投影合同、类型及指标版本；原求值诊断及diagnostic_only保持。preflight新增只读supply_contract，合并评分与直接筛查路径，保留各引用的口径明细，按类型/尺度/单位/来源/映射比较并排除冲突映射。缺少筛查合同也不任意继承评分口径。
- 存量补数从服务器统一供数字典重新计算允许路径，不信任前端模板；原readiness_hash已经绑定完整asset_resolution_hash及画像，所以筛查版本或合同变化也会使旧基线409失效。补数仍经完整画像合并、受控导入预检和原子显式提交，0/false与未知值保持区别。
- 补数新增同一冻结指标下的screening_comparison，与评分input_comparison分开；筛查补齐不计入评分覆盖，不生成决策或审批。
- 前端供数模板与在线表单复用统一字典，标明筛查用途，冲突字段在未映射列表解释。保存草稿包含supply_contract_hash，评分模型相同但筛查合同变化也拒绝直接恢复。旧模板版本不改，旧响应仍按已有评分合同显示，不补造筛查合同。
- 租户资产目录新增结构化筛查合同编辑、当前生效口径只读明细、待复核口径与完整JSON。复用评分合同编辑器并调整资产说明；JSON原配置、分箱及其他合同保持。补充布局样式、README和指标治理说明。

验证：

- 后端全量1081 passed、1 skipped、601 subtests passed，145.23秒；session84801确认exit0。前端86 passed（24 files）、production build、compileall和diff --check通过。
- 真实API链覆盖配置创建→提交→禁止本人批准→独立批准→重新预检→筛查专用补数→原子导入提交→正式决策；验证合同与tenant-v1指标版本冻结，筛查求值增加1而评分available_delta保持0。
- 同一链还验证后续独立发布另一份单项合法但与模型单位冲突的合同：新预检排除该路径，服务器拒绝手工补数，先前决策冻结记录不变。该补充断言在全量之后定向1 passed；没有再改运行代码。
- 合同单元验证覆盖201内置旧定义兼容、不可投射/保留路径、重复和错误形状、派生/provider手工映射禁止、联合次数与布尔、同字段多引用冲突和一致去重；前端回归验证筛查列不计评分、冲突排除、复核只读和合同漂移草稿恢复阻断。
- Browser技能在隔离5210验收：股东变更原188草稿使用结构化编辑声明raw；缺少单位保存返回422并显示“数值输入必须声明单位”，补齐次后保存成功，精确映射external.shareholder_change_count_1y。截图确认可读、输入框及说明正常换行。仅桌面验收，未声称移动设备验证。
- 演练库只更新原指标tenant-v1 draft，row_version2、is_active0，新增合同仍未提交/批准；正式解析仍平台v1。决策14、导入8不变；原185评分卡草稿及其他补数批次保持。

方向反思：这次把筛查配置变成客户能准备并提交的真实资料入口，直接支撑指标、规则、企业评级与额度/账期，未继续扩张外围运营模块。所有“可供数/可计算”仍与来源核验、模型有效性、授信批准区分。当前跨作用域冲突只保护手工供数，不是发布级的全资产语义验证；需继续完善可定位的配置修订流程，不能宣称所有单位矛盾均已在发布时阻断。真实PostgreSQL/OIDC/备份、客户口径签认和标签校准仍待外部证据，goal保持active。

后续优先：让统一供数中的冲突可定位、可修订并可验证解决。服务器已有references口径明细，前端尚未展开各评分/筛查引用的类型、单位、尺度、来源及指标版本；先补全清晰的冲突诊断与配置跳转，再调查复用现有治理的候选影响检查，避免把错误单位通过另一入口带进执行。不为此自动增加缺失资料拒绝政策，也不将派生/provider伪装成原始输入。继续按“配置→复核→供数→正式执行”验收，禁止以新增hash或文案代替真实功能。

189恢复上下文：项目supplier-risk-agent-demo、feature/indicator-factory，全部用户和累计改动保留；上级目录新素材未动。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db仍0122及客户策略v3；指标草稿bb23e149-10d0-48f4-b613-cddd0488db76更新到row_version2，name仍第188阶段隔离指标校验草稿，missing_score1，合同numeric/raw/absolute/次，purpose近一年股东变更次数用于控制权稳定性风险筛查，source_basis明确第189阶段隔离演练且须独立核验，未发布。8019 session51026已正常退出，5210 session10637已Ctrl-C退出130，用户5207/5208/8018未动。浏览器binding继续复用，最新tab变量stage189Tab；最后客户经理在客商中心，未改视口；下轮先查tabs，不重建browser连接。最终后端84801、定向64406均exit0。没有提交/推送Git，没有子代理。下一阶段按上述冲突定位与修订闭环继续，总目标不标完成。

### 第190阶段：供数冲突配置定位、候选影响检查与原子版本切换（2026-10-11）

承接自动连续开发授权，完成从供数冲突识别到配置修订及重新验证的流程。新增只读检查，不修改原审批政策，不宣称全平台发布门禁完成。

- 评分及筛查输入投影configuration_asset，包含资产类型、编码、固定版本、配置哈希和来源；治理评分卡保留固定indicator_version。供数字典references保留输入类型及来源，conflict_dimensions明确类型、来源、尺度、单位、映射的差异。
- 页面展开各引用，按models:view与tenant_assets:view权限导航至对应资产目录，并自动过滤/选中编码。目录为当前配置，供数表为固定快照；提示离开前下载未保存草稿。配置与检查区改为全宽，目录列表独立限高，消除390px侧栏长表和大片空白。
- 新tenant_input_contract_preview复用真实租户解析器，在内存替换指标、评分卡或模型候选，支持draft/rejected/pending_review，校验租户、row_version、哈希、目录覆盖许可和领域配置。POST /tenant-assets/overrides/{id}/input-contract-preview需要目录及模型查看权限；当前/候选图都实际解析，当前错误不伪造基线。空画像仅枚举评分字段并丢弃缺失/分箱结果，不运行模型评分、筛查、决策或写入。大小写使用解析后的规范身份，避免小写评分卡绑定漏替换。
- 比较所选模型及配套管线，返回before/after、新增/消除/仍存在冲突、字段变化和未引用状态。未枚举全部消费者，不检查规则变量口径，不作为自动批准凭证。前端仅检查已保存候选，dirty禁用，变更即清旧结果，异步序号及租户/候选/模型校验拒绝旧响应，渲染额外校验当前身份与版本。
- 全量回归暴露真实发布缺陷：SQLAlchemy按UUID主键排序更新，候选可能先激活而撞部分唯一索引，导致第二次覆盖批准随机失败。修复review_override在同一事务先flush退役旧版，再激活候选，最后一次commit；StaleDataError/IntegrityError结构化409并rollback。没有放松唯一约束或修改测试逃避问题。

验证：最终后端1085 passed、1 skipped、605 subtests passed，145.89秒，session3847确认exit0；前端88 passed（25 files）、production build、compileall、diff --check通过。专项43 passed、47 subtests覆盖租户运行、供数导入与活动版本切换。固定旧UUID大/新UUID小，确认新版先排序仍可批准；分别注入激活IntegrityError及并发StaleDataError，检查旧版本确已在事务退役后失败，并确认rollback恢复所有版本状态、目录row_version/快照及审计ID集合；正常重试成功且候选row_version仅增1。API链验证候选检查零写入、不执行筛查、越权及跨租户隔离、现有冲突不误归因、修正→提交→独立批准→正式预检恢复映射、模型及小写评分卡引用与固定指标版本。

浏览器技能：隔离5210客户经理供数区无配置跳转，模型管理员能从注册年限筛查引用精确定位eri_registration_years。建立跟随平台且允许覆盖目录，创建未发布草稿，单位月检查显示仍存在4项冲突；改年未保存时旧结果清除、检查禁用，保存后重新检查消除external.established_years，仍存在3项。截图确认全宽配置、说明正常换行；仅桌面验收，未声称移动验证。仅新增目录与草稿，未提交/批准、未决策或导入；库executions14、imports8不变。新草稿91c17876-2090-4d37-85d5-54b65268ea20、tenant-v1、row_version2、draft/is_active0，来源明确隔离演练须独立核验；旧股东变更及评分卡草稿保持。

方向反思：本阶段让模型管理员可直接定位并修订影响评级供数的配置，修复真实版本发布可靠性，属于指标/评分卡/规则平台核心流程。没有继续堆外围模块。候选检查仍属所选图诊断，不能视为发布前跨消费者检查；真实客户口径、监督标签与PostgreSQL/OIDC/备份依赖验收仍待外部证据。

190恢复上下文：feature/indicator-factory，全部累计与用户改动保留，上级素材未动，不提交/推送Git、不使用子代理，goal保持active。自建8019现session90450（加载版本切换修复），前端5210 session24574仍运行，供后续只读界面验收；用户5207/5208/8018不动。browser及stage190Tab（tab17）可复用，最后模型管理员在注册年限草稿与候选检查；未改视口。下一阶段优先调查实际模型页面“额度上限NaN%/评级下调空白”：观察到执行器动作使用新规则动作键而前端按旧贷策键展示，须先核实真实执行/证据形状，避免只遮盖NaN。随后推进跨消费者配置影响及真实输入可靠性；所有阶段完成前不标总目标complete。

### 第191阶段：租户固定资产运算一致性与真实贷策动作解释（2026-10-11）

从第190阶段页面验收发现的NaN追溯到真实数据流：管线动作使用limit_multiplier_cap/payment_term_days_cap/score_adjustment，页面错误按旧版limit_cap_ratio/term_cap_days/rating_notch_down读取。进一步查明模型trace和impact虽然先解析租户资产，却调用rate_counterparty重读活动规则；ratings/run在实际执行后又调用旧池覆盖筛查结果。本阶段修复计算/展示来源，未改业务阈值或发布资产。

- ratings/trace通过execute_rating使用解析图，再将同一实际结果交给build_score_calculation_trace做解释，避免重复执行；models/impact向共用模拟函数注入同一固定图执行器，前后共用资产，响应保留public asset_resolution。函数默认调用仍供旧离线入口使用。
- ratings/run删除另取活动池覆盖；trace顶层筛查与result筛查同源，模拟也不补算活动池。无筛查阶段时明确null且delta=null；前端提示未执行及不能排除风险，避免展示另一份无关筛查结果。
- 执行投影execution_definition以解析后的code/version生成内存定义，复用于评级及Decision API的管线、规则集、规则和筛查。租户配置JSON可能仍保留平台基线version，运行证据此前误报1；现在新轨迹使用tenant-vN。原冻结JSON/config_hash不变，历史轨迹不重写。DecisionExecution记录原有整数pipeline_version列仍保留配置基线整数兼容，真实解析身份在asset_snapshot/trace，未声称该列已迁移为租户版本。
- triggered_rules新增version；risk_screening_policy保留ordered actions、action_schema、rule_version、stage_index、rule_set和conditions，旧action映射兼容保留。多筛查阶段before采用第一阶段基线，保留逐阶段前后效果，评分变化也纳入changed，不将重复同类型动作丢成最后一个。pipeline聚合标识pipeline_stage_policies，公式提示后续映射/准入可能继续收紧。
- 新RiskPolicyResult组件按真实动作展示评分扣减、评级收紧、额度、账期、准入及人工复核，展示固定版本，保留历史映射兼容及未知/无效动作提示。旧limit_cap_ratio相对申请额度，新limit_multiplier_cap相对阶段进入额度，严格区分；扣分不冒充下调评级档数，0仍有效。无声明不补默认值，多阶段分别展示实际变化，修正NaN和空白，改进动作列表字体与换行。

验证：最终后端1088 passed、1 skipped、605 subtests passed，145.60秒，session7463确认exit0。前端92 passed（26 files），production build、compileall、diff --check通过。专项80 passed、55 subtests后追加Decision API版本断言，再以最终全量验证；补充断言初次将既有200接口误写为201，按实际契约纠正测试，不改接口状态码。早期新测试还揭示解析版本与JSON基线版本不同，已修正执行投影，未放宽断言。

真实API链：发布租户RSP-CRITICAL覆盖（固定命中、20%/7天），独立批准后trace、impact前后、正式rating均应用同一候选，追溯及模拟不允许调用rate_counterparty或活动指标loader，筛查快照哈希与资产一致，保存结果同源；Decision API逐规则和triggered_rules版本为tenant-v1且动作相同。发布scoring-only管线覆盖，trace/impact返回null筛查并保留tenant-v1管线轨迹。实际sandbox两次筛查各执行重复-2/-3动作，验证总计-10、首基线、逐阶段效果及完整有序动作，未改原输入/轨迹。前端测试覆盖现代/旧动作、比例基数、0、数字字符串无效、未知动作、重复动作及多阶段。

浏览器技能只读验收：隔离5210模型管理员重新打开模型实验室，真实PIPELINE-GENERAL v1显示两条命中；RSP-CRITICAL显示评分扣减5、本阶段额度50%、账期30，不再NaN/空白，规则/规则集版本及阶段正确。截图检查动作与前后评分正常显示；将诉讼金额1600000模拟为1000000，实际总分91.2→91.6、额度225万元/账期30保持，页面无NaN。没有提交新决策、评级、导入或审批；库executions14、imports8、rating_runs0保持。仅桌面，不宣称移动验证。

方向反思：本阶段直接修复客户看到的计算解释与正式运行结果不一致，比继续堆诊断面板更贴近可用产品目标；不通过补假默认数遮盖NaN，不改种子规则阈值或旧证据。尚有模型元数据接口使用平台治理配置、已选指标与模拟列表来自静态池的问题，需让“当前有效模型”与治理草稿基线分开标明，不能把同源执行修复扩大为全部页面已一致。跨消费者发布影响、客户样本校准、真实外部依赖证据仍待推进。

191恢复上下文：项目/分支/全部累计改动保留，不提交推送、不使用子代理，goal保持active。自建后端8019 session90657已加载本阶段修复，前端5210 session24574仍运行，用户5207/5208/8018不动。browser和stage190Tab(tab17)继续可用，最后模型管理员在模型实验室的只读影响模拟；未改变视口。隔离190注册年限草稿仍draft row_version2未发布；189股东变更和185评分卡保持。下一阶段先处理模型实验室“当前有效配置”元数据与正式租户资产一致性，并明确平台治理候选基线，避免页面静态指标/权重误引导配置；随后跨消费者候选检查。不要标goal完成，也不要把外部PostgreSQL/OIDC/备份验收伪造为通过。

### 第192阶段：当前租户配置上下文、实际规则清单与治理基线分离（2026-10-11）

承接191的同源执行，处理模型实验室仍按平台元数据展示版本、模拟清单及旧强规则的问题。保留GET /models/{key}作为现有平台治理基线，避免将租户覆盖意外写回平台候选。没有新增写接口、迁移、依赖、提交/推送或子代理。

- 新backend/model_runtime_context.py从本次实际解析资产图纯投影model-lab-runtime-context-v1，随ratings/trace返回：当前租户模型名称/版本/来源/配置哈希/权重/阈值、实际筛查定义/路径/刻度/有效权重/版本、各阶段规则集版本/求值策略及完整规则条件/动作。直接引用原resolution_hash，不额外叠加新哈希或持久化状态。
- 模型实验室结果卡使用当前租户模型身份，另标平台治理基线及配置入口。灰度路由明确另由业务入口执行，不将只读固定解析冒充线上分流。平台治理草稿仍接原ModelDetail，增加独立说明，不改变其创建/发布流程。
- 可模拟数值字段来自实际运行配置和筛查定义，服务端impact校验与前端清单复用同一投影；支持租户指标自定义原始路径/名称/单位，不再只认静态池。派生/复合与严格布尔筛查不新增到数字模拟器；原离线调用兼容。未声明数值单位显示待确认，未执行筛查不补静态清单。
- 规则区按当前各阶段显示规则、版本、条件关系、表达式、有序动作及求值策略，支持租户覆盖。说明配置启用不等于实际命中，不把平台草稿开关当作当前管线规则。固定筛查配置可展开核对名称、路径、版本、权重、公式与真实missing_score，不再统一宣称缺失都按2分。
- 旧指标证据表单仍使用静态池API，现仅列出当前固定定义与该入口字段/类型/分箱一致且非租户覆盖的原子指标；其余提示统一供数或版本化接入。此为实验室UI入口资格限制，不是API全入口新门禁，也没有追溯变更旧已核验证据。原表单仍存在未知值默认0/false的既有语义，留作下一阶段优先修复，不将此次筛选声称为证据治理全部完成。
- 新ModelRuntimeConfiguration组件显示运行/平台身份、实际筛查及规则清单，来源、阶段与求值策略中文说明。截图发现原四列卡片表达式过窄，改为自适应双列/窄屏单列并清除固定段落空白、增加13/14px字体及换行；只做桌面截图，不宣称移动设备验收。

验证：最终后端1089 passed、1 skipped、605 subtests passed，144.07秒，session66228确认exit0；前端96 passed（27 files），最终样式调整后production build、compileall、diff --check通过。专项18 passed、11 subtests验证租户运行及候选检查；前置89项API/实验室专项也通过。新测试真实发布租户模型及注册年限指标覆盖，修改自定义输入路径、名称/合同后，trace context与实际图hash一致、版本tenant-v1、阈值0.07、指标路径/单位/名称准确，SQL捕获零INSERT/UPDATE/DELETE；GET平台模型仍原版本/阈值。impact接收该实际自定义字段并按固定定义计算实际值6。既有191链新增断言实际租户规则清单version/actions一致，scoring-only无筛查/规则阶段/筛查模拟项。全量保留跨租户隔离回归。

前端测试覆盖运行身份与平台基线分离、阶段/规则集/规则版本、首条命中策略说明、配置启用不冒充命中、实际输入路径/缺失分与口径提示、旧表单资格筛选及缺少上下文时不提供观察值入口。没有为样式变更增加镜像测试。

浏览器技能：在隔离5210重新加载模型实验室，当前运行身份和平台基线同时显示；规则区显示当前强规则与风险筛查两阶段、固定版本、真实条件/动作；模拟列表显示当前筛查名称，固定配置说明可用。真实截图对比四列与最终双列，最终表达式、动作和字体可读。没有新增决策、评级、导入、审批或发布；最终executions14、imports8、rating_runs0。190注册年限及189股东变更草稿均tenant-v1/row_version2/draft/is_active0。恢复客户经理客商中心后，仅停止本轮自建8019/5210；用户原服务未动。

方向反思：本阶段减少客户面对“展示一套、运行另一套”的理解和配置成本，继续围绕指标、评分卡、规则与企业授信主线，没有增加外围运营模块。运行配置可读不代表模型已成熟；真实客户口径、标签校准、跨消费者发布影响及PostgreSQL/OIDC/备份验收仍未完成。保护旧表单只是过渡方案，应继续消除输入缺失被默认为零的根因，不无限堆叠说明页。

192恢复上下文：supplier-risk-agent-demo，feature/indicator-factory，全部累计及用户改动保留，上级QCC等素材未动，不提交推送Git、不用子代理，goal保持active。自建后端8019 session69858正常退出0，前端5210 session24574退出130；用户5207/5208/8018未动。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db仍0122及客户策略v3，executions14/imports8/ratings0，188—190草稿和既有补数批次保持。browser连接可复用，最新stage190Tab(tab17)最后客户经理客商中心；下轮先查tabs，不重建browser连接，未改视口。下一阶段优先修复实验室指标证据的未知值默认0/false及模拟异步旧响应回填：现observationValues仍数值/布尔、useEffect将缺失初始化零/false，simulate无序号；须保存真实0/false与未提供的区别，并避免模型/客商切换后旧模拟结果显示。随后跨消费者候选影响检查及旧证据口径漂移治理。继续阶段验证与方向反思，不伪造外部验收，不标总目标complete。

### 第193阶段：实验室缺失值、有效输入与异步结果归属（2026-10-11）

承接自动连续开发授权，消除证据表单将未知资料转成0/false，以及模拟当前值来自原客商列表的问题。没有新增写接口、迁移或依赖。

- 新modelLabInputs保留空白、真实0和严格布尔false。只从单字段、类型正确且有效的实际筛查值初始化；联合指标汇总结果不反推各字段。数值清空不变成0，布尔增加待确认；提交前逐字段完整性及类型校验，0/false可正常提交，来源说明与日期仍必需。更换指标/计算上下文清除证据说明，避免沿用上一份来源。移除台账空态固定宣称缺失均按2分的旧文案。
- ratings/trace从同一prepared rating_input投影simulation_inputs，只列当前授权可模拟路径；含已生效治理补数和已核验证据，不暴露整份画像。缺失、布尔及非有限/错误类型不当作有效数值。模拟器据此展示当前值，未知保持空白；缺少新响应字段时也不回退原列表或补0。页面说明新模拟仍重新读取有效资料，并未冻结跨请求的数据版本。
- 模拟请求序号保护成功、错误与finally；客商、模型、指标、数值、trace、身份/角色、查看/模拟权限改变及卸载时失效。layout effect在绘制前清除旧结果，加载分析也使在途模拟失效。分析请求在切换上下文/身份和卸载后不回填。证据提交/复核在用户切换后完成仍针对原请求，但不再触发旧上下文重新加载或提示。

验证：后端全量1090 passed、1 skipped、605 subtests passed，145.53秒，session15718确认exit0；前端100 passed（28 files）、production build、diff --check通过。API链真实提交并独立核验证据，断言trace的模拟当前值由缺失变3，与impact.old_value一致；租户自定义路径缺失保持null，白名单不泄漏整画像，0与布尔输入分别处理。前端测试覆盖缺失/无效/零/false、联合字段、提交精确键及真实表单空白/禁用状态。

浏览器技能在隔离5210检查：股东变更当前值“未取得有效数值”、模拟值空白且禁用；明确输入0及来源后证据可提交，键盘Backspace清空后重新禁用；联合字段均空白，切换指标清来源。浏览器工具fill('')未清掉原输入，改用真实键盘删除确认，不将工具行为当作代码修复。只读模拟缺失→0正常返回，修改模拟值即清旧结果，切换客商重新加载。未提交证据、审批、评级、决策或导入；没有人为延迟注入的浏览器竞态测试，不夸大验收范围。只做桌面验收。

方向反思：这一步让指标补数及敏感性分析尊重真实数据缺失，直接支持评级、额度/账期解释，未继续扩张外围模块。一次模拟内部同源不代表跨请求始终同一数据/资产版本；旧已核验证据口径漂移、跨消费者候选影响及真实客户标签仍待治理。专项曾注入通用模型核心字段的字符串/None并遇原评分逻辑422，此为评分入口缺失/类型行为，未通过扩大本阶段范围或放宽执行断言隐藏；改为真实可执行的筛查缺失、0与布尔案例，并保留后续评估事项。外部PostgreSQL/OIDC/备份验收不能伪造通过。

193恢复上下文：项目/分支/累计改动和上级素材均保留，不提交推送、不用子代理，goal active。自建8019 session78097、5210 session1372运行，用户原服务未动；隔离库仍/private/tmp/fengkong-stage163-gfMmQU/demo.db。browser及stage193Tab(tab17)复用，最后模型管理员在模型实验室，选择cp_supplier_low_001，尚未改变视口。下一阶段推进跨消费者候选影响检查，仍复用租户授权解析，区分所选模型、当前各模型配套管线和显式/历史执行选择，不把诊断当发布批准。随后处理旧观测口径漂移、跨请求模拟基线及核心评分缺失行为，持续验证并保存上下文。

### 第194阶段：跨模型默认运行链的候选口径影响（2026-10-11）

在190所选图诊断之上新增`POST /tenant-assets/overrides/{id}/input-contract-consumers`，复用真实租户解析与候选校验，不执行评分、筛查、决策或写入。不改独立批准政策，不新增数据库状态或依赖。

- 当前消费者来自租户模型目录与兼容模板并集，包含仅存在数据库的模型和默认回退模板；按真实授权、固定订阅、覆盖优先级及各自默认管线分别解析。候选只在内存替代目标资产，指标/评分卡/模型均复用既有身份规范化与内容校验。目标资产授权重新核验，所选图旧接口也补齐此检查。
- 每模型返回当前版本/默认管线、前后解析hash、是否引用、变化字段、新增/消除/仍有冲突及候选图冲突字段。已有冲突不会冒充新冲突；未引用只针对已检查默认链。错误按current/candidate/comparison分开，referenced保持null，不能当作未引用。未授权模型只列排除原因，不返回其图hash或口径；全未授权、没有成功图、解析错误、分页未完成均incomplete。
- 有界分页默认50、最多100，严格校验offset/limit/row_version。覆盖统计区别发现、成功、引用、冲突、失败、未授权排除和后续待检查。后页结果不声称完成整个枚举。检查限定当前默认链，不覆盖任意自选管线、历史/冻结图、在途任务、灰度固定图、其他租户，也不验证规则变量统计口径或模型有效性。
- 页面保留所选图入口并增加“检查当前各模型运行链”；按模型展示检查表，可读取任一模型的完整前后口径，明细模型身份独立于实验室所选模型。未保存修改、租户/候选身份/版本/hash变化后两类结果失效，layout effect与卸载清理阻止旧响应回填。表格使用可横向滚动容器、13px字体和长编码换行；桌面截图已检查。

验证：后端全量1093 passed、1 skipped、605 subtests passed，145.71秒，session11454确认exit0；前端103 passed（29 files）、production build、compileall及diff --check通过。专项21 passed后新增授权/比较错误测试，由最终全量覆盖。真实接口创建第二数据库模型及固定订阅，断言两条消费者使用当前指标候选，默认模板也被枚举；捕获零SQL写入，禁止调用评分/筛查；候选保持draft/原版本/hash。缺候选管线与暂停当前管线分别报告失败，跨租户404不泄漏hash，错误页与分页无假通过；全部模型授权排除时不判未引用，比较配置异常不计成功。

浏览器技能在隔离5210检查190注册年限草稿：7个模型检查成功且引用，6个运行图仍含既有冲突、科创图无冲突；新增冲突0，原注册年限缺口均消除，其他冲突保持。逐模型可查看corporate_credit_v2完整口径，未保存本地改名后报告与明细同时清除、检查禁用，恢复原JSON后重查正常。没有保存或提交草稿、独立批准、评级、决策或导入；库executions14/imports8/ratings0保持。截图只验收桌面，不宣称移动验证。

方向反思：客户现在能回答“改一个指标会影响哪些当前模型”，直接支撑指标、评分卡及额度/账期配置，仍沿产品核心流程。已暴露的既有冲突不能靠标绿掩盖，后续须按真实口径修订；当前诊断不应直接扩大为生产发布门禁或自动改变缺失拒绝政策。真实外部验收及客户标签校准仍待证据。下一阶段优先治理旧已核验证据在当前固定指标口径改变后的适用性，避免新配置继续吃到旧单位数据；兼顾跨请求模拟基线与通用核心评分缺失行为。

194恢复上下文：项目supplier-risk-agent-demo、feature/indicator-factory，全部累计和用户改动保留，上级素材未动，不提交推送、不用子代理，goal active。8019已重启为session67513，5210 session1372继续运行；用户原服务未动。隔离库仍/private/tmp/fengkong-stage163-gfMmQU/demo.db，188—190草稿未发布、executions14/imports8/ratings0。browser和stage193Tab(tab17)复用，最后模型管理员在注册年限草稿的消费者影响表及construction明细，未改视口。不要重复全量验证，除非后续代码变化；每阶段保存并反思，不把外部依赖结果伪造通过。

### 第195阶段：指标证据定义快照、复核漂移保护与无损迁移（2026-10-11）

新提交证据固定实际理解的指标定义，复核重新核对内容；不重写旧历史，不改变此阶段旧已核验记录的运行时应用政策。

- 新indicator_observation_contract通过真实租户目录检查授权、暂停、固定订阅及覆盖。旧表单仅承载静态池已知且字段/类型/分箱一致的定义；租户覆盖或口径不一致返回结构化409，引导统一供数。无活动目录且无显式绑定的原型路径在授权检查后可明确标legacy_pool，不编造版本。
- definition_snapshot包含schema、指标编码、版本、来源、配置哈希、完整定义及冻结entry_contract（路径、类型、分箱、统计周期、范围、过滤及来源）。提交/复核审计保存定义指纹；独立批准前验证实际值hash、快照hash、定义hash及当前内容一致。无版本或篡改不能批准，仍可驳回；原记录不原地补造来源。
- 迁移0123增加两个nullable列，不回填历史。无新证据时可升降级往返，任一列有定义证据时拒绝有损降级。保留索引及外键完整性；真实隔离库升级前通过SQLite VACUUM INTO备份到/private/tmp/fengkong-stage163-gfMmQU/before-stage195-0123.db，随后升级成功。
- 台账改称已核验，可展开提交时口径；明确历史无快照及审核不代表任意后续模型适用。API运行时应用治理留第196阶段，不把这次展示与复核保护说成已经全部完成。

验证：后端全量1097 passed、1 skipped、608 subtests passed，149.50秒，session86754确认exit0；前端105 passed（30files）、production build、compileall及diff --check通过。真实API专项验证0保留、四眼、审计、提交后发布新路径导致复核及旧表单绕过被阻断、无版本/快照篡改/值篡改不能批准而可驳回。迁移专项检查旧值/状态/版本不改、索引保留、升降级往返、新证据有损降级被拒及foreign_key_check为空。曾因迁移fixture只seed客商未seed其租户导致外键失败，补齐真实租户种子后通过，未删除断言；前端测试样本缺必填字段导致tsc失败，补完整类型样本后构建通过，未放宽类型检查。浏览器本阶段只恢复既有隔离页，未声称新增交互验收。

方向反思：为客户可追溯的指标补数及评分来源打基础，属于评级、规则、额度/账期主线。新提交与复核可靠不代表旧已核验证据能安全应用新口径；下一阶段必须在实际/冻结资产图上筛选适用证据，并修复审批评分重读活动池的问题。真实客户口径、标签校准及外部PostgreSQL/OIDC/备份验收仍待证据，goal保持active。

195恢复上下文：项目/分支/全部累计和用户改动保留，上级素材不动，不提交推送、不用子代理。隔离库现0123，备份见上；未新增演练证据/评级/决策/导入/审批，executions14/imports8/ratings0保持。8019 session98248重新启动，5210 session1372继续运行，用户原服务不动。browser及stage193Tab(tab17)可复用，先读DOM再操作，不读浏览器内部state/storage。第196阶段按固定图验证证据适用性，readiness区分applied/excluded并纳入data_snapshot_hash，所有评级及审批入口显式传assets；Decision API独立输入合同不擅自注入旧观测。审批scoring约662行evaluate_indicator_pool覆盖冻结筛查须移除。模拟跨请求基线及核心评分错误类型行为仍后续评估。

### 第196阶段：证据运行时适用性与审批冻结图同源（2026-10-11）

- 新indicator_observation_applicability纯筛选本次实际/冻结图中的指标证据，复用完整性校验。无版本、篡改、配置哈希漂移、非原子/无效字段类型、未被引用、评分与筛查合同冲突、多个证据覆盖相同或嵌套字段分别排除。不按返回顺序覆盖，不回退更旧记录，不修改旧状态或补0；真实0及false保留。旧静态池要求显式legacy_pool和定义/录入口径一致。
- 复用统一供数合同判断同字段多消费者冲突，不凭字段同名推断单位兼容；保留原基础资料。评级单次/组合、trace、impact、审批选模/评分均显式传本次assets，数据治理rating-readiness也改为真实租户解析。applied/excluded附带原因、版本及实际图hash，只计applied并纳入data_snapshot_hash，证据在选模后变化时评分409。旧选模快照不一致需重新预检，不修写旧快照。
- 审批scoring删除evaluate_indicator_pool覆盖，正式结果保持execute_rating使用的冻结筛查；scoring-only明确未执行。Decision API独立规范化输入、在途任务与历史重放不自动注入旧观测。源证据查询增加确定性id排序，内容相同且不同显示来源不单凭来源排除；配置内容不一致保守要求重新供数。
- 实验室显示本次使用/排除数量、逐条原因，分开审核状态与实际适用性；无运行适用性结果不冒充已应用。独立核验按钮及成功提示不再宣称一定生效。证据定义/说明按纵向排版，13/14px字体及长编码换行。

验证：后端全量1104 passed、1 skipped、612 subtests passed，151.12秒，session78585确认exit0；前端106 passed（30files）、production build、compileall及diff --check通过。专项97 passed、15subtests。真实API链覆盖新证据→独立核验→trace/impact/正式评级同值，rating-readiness与trace数据hash一致；捕获只读入口零SQL写入。真实自动选模后独立发布新指标分箱：当前trace排除旧证据，审批按原冻结定义继续应用且筛查hash与冻结图一致，禁止活动loader及旧池补算。scoring-only审批无筛查；篡改已核验证据后评分409且零rating_run。无版本/错误形状/快照/值篡改保留历史，注册年限跨评分/筛查合同冲突保留原输入；联合及单项重叠证据交换顺序结果与hash一致、输入/资产不突变。显式legacy_pool布尔false及统计周期改变分别验证应用和排除。最初fixture未发布模型导致绑定404，补标准模型发布记录；数值/布尔旧静态池路径包含enterprise_risk，改复用现有raw_import_target及保留字段保护，未缩窄合法种子。

浏览器技能只读验收隔离5210：重新打开实验室，实际响应显示本次使用0/排除0和新的口径说明，空态不冒充已应用。演练库无证据，逐条应用/排除显示由真实接口及前端渲染回归覆盖，未声称浏览器已交互验证这些非空情况。没有新增隔离库证据、发布、审批、评级、决策或导入；库0123、executions14/imports8/ratings0/observations0保持。

方向反思：直接防止客户换指标口径后继续使用旧单位或旧范围数据，补齐配置→证据→计算→审批主线。缺少兼容合同的共享字段会保守排除证据，需要通过真实客户口径修订，不能为演示标绿。不将口径匹配当作来源真实性、时效性或模型已成熟的证明。下一阶段处理跨请求模拟基线，随后评估核心评分错误类型；真实客户标签及外部依赖验收仍待证据，总goal保持active。

196恢复上下文：项目supplier-risk-agent-demo、feature/indicator-factory、全部用户与累计改动保留，上级素材不动，不提交推送、不用子代理。自建8019 session65495已加载196，5210 session1372继续运行，用户原服务不动。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db仍0123，备份及188—190草稿保持。browser和stage193Tab(tab17)复用，最后模型管理员风险指标分区，无视口修改。下一阶段给trace提供实际prepared input及资产图基线，impact可核对调用者期望的同一基线，变化409要求重新加载，保持老调用兼容且不把hash当持久化/签名或保证跨事务不变。

### 第197阶段：模拟与分析的跨请求数据/资产一致性（2026-10-11）

- trace新增model-impact-baseline-v1，复用本次实际prepared rating_input的内容指纹及已有asset resolution hash，不再创建数据库快照。impact的可选baseline按严格schema和64位hash校验，在模拟执行前比较当前准备资料与资产；变化409 MODEL_IMPACT_BASELINE_CHANGED，资料已不满足既有门槛时409 MODEL_IMPACT_BASELINE_UNAVAILABLE。原调用省略基线仍兼容，响应baseline_check明确matched或not_requested。
- ModelImpactRequest严格拒绝布尔、字符串及非有限模拟值，真实整数/浮点/0保留。参数白名单、范围、权限和租户解析仍独立校验，基线不作为授权凭证。
- 实验室必须有本次基线才运行模拟；只接受matched且两个指纹与当前分析一致的响应。未知或漂移不展示结果，基线失效后禁用继续模拟，提供重新加载分析；修改参数不能绕过失效状态。成功重新加载才恢复资格，不自动重跑。193异步请求归属保护继续生效。

验证：后端全量1109 passed、1 skipped、616subtests passed，154.63秒，session44640确认exit0；前端108 passed（31files）、production build、compileall和diff --check通过。专项34 passed、19subtests。真实API PATCH客商申请额度、独立发布租户规则及独立核验证据后旧基线均409，patch模拟执行函数断言拒绝发生在计算前；重新trace取得新基线后可模拟，资产hash及input hash不能单独忽略。实际不完整治理资料导入导致原门槛失败，基线不可复验时409，不执行模拟。API校验无基线明确not_requested、非法schema/hash/额外字段422、布尔/字符串模拟值422、审计身份403；捕获正常trace/impact零SQL写入，模拟不保存rating_run。前端回归验证缺响应、未校验、单hash变化均不接受，说明要求重新加载而非伪称已持久化版本。

浏览器技能只读验收隔离5210：先前旧服务未提供基线时模拟禁用，重启197后点击重新加载分析即取得基线并恢复；诉讼金额1600000→1000000成功只读模拟，总分91.2→91.6，额度225万元及账期30保持。实际桌面截图核对基线提示、重新加载按钮及输入区域可读。没有在浏览器制造真实资料/配置漂移，该失败链由真实API及前端回归覆盖；未声称完整浏览器竞态或移动验收。隔离库executions14/imports8/ratings0/observations0，草稿未发布。

方向反思：补齐敏感性分析作为客户试用工具的可信比较前提，直接服务指标权重、规则与额度/账期解释。基线仅证明同一请求所准备内容与先前分析一致，不保证外部状态不变，不构成签名、永久快照或正式模型验证。下一阶段优先补通用核心评分输入的类型诊断：目前字符串/None多在管线捕获后422，布尔伪数值还可能静默参与运算；需保持既有缺失政策并给出具体字段错误，不新增缺失拒绝业务政策。外部依赖与客户口径/标签仍待证据，goal保持active。

197恢复上下文：项目/分支/累计用户改动保留，上级素材不动，不提交推送、不用子代理。8019 session85811已加载197，5210 session1372继续运行，用户原服务未动；隔离库仍0123且备份、188—190草稿保持。browser和stage193Tab(tab17)复用，最后模型管理员在评分与模拟区，诉讼模拟值1000000、成功结果显示；未改视口。下一阶段调查rating.scorecard原生通用评分与decision_pipeline._run_generic_scoring共用类型校验，并与decision_input_readiness的LEGACY_FIELDS同源。不得把筛查missing_score套入主评分或把缺失补0。

### 第198阶段：通用主评分字段诊断与资料类型持久化（2026-10-11）

- LEGACY_FIELDS移入rating/generic_input_validation领域模块，readiness及原生/管线通用主评分同源。数值严格非布尔且有限，文本非空，布尔真实；缺必填与错误类型分别返回FIELD_REQUIRED/FIELD_TYPE_INVALID，未提供requested_limit保持原默认。企业信用、科创及治理评分卡保留各自政策，筛查missing_score不套给主评分。失败不进入后续规则和筛查，不输出评分。
- rating_failure_detail保留RATING_INPUT_INVALID及input_errors，贯通评级、trace、impact及审批；Decision API错误详情保留诊断。前端解析结构化字段，实验室提供具体修正清单，未知不建议改0/false；旧服务无字段信息不造诊断。
- 真实API回归发现Python 0==False导致SQLAlchemy JSON变更可能漏写、profile_hash却按新类型计算。客商编辑及批量导入共用set_profile_json，用内容指纹判断并显式标记JSON变更，精确保存嵌套类型；unchanged及history.changed_fields同样按JSON内容比较。不追改历史资料、审计或证据。

验证：最终后端全量1115 passed、1 skipped、644subtests passed，152.63秒，session41153确认exit0；本阶段前端110 passed（32files）、production build通过，compileall和diff --check通过。新增真实编辑和预检→提交→GET导入往返覆盖0/false及1/true、四类JSON、数据库精确类型、row_version、profile_hash重算及审计changed_fields；重复相同编辑仍422。真实选模后错误资料使现代选模409，测试模拟旧无数据hash选模仍422字段诊断且零rating_run。trace、run、impact均返回同一具体错误；只读检查无写入。领域回归拒绝字符串、布尔、无穷、NaN、巨大整数，真实0/false保留。旧模拟测试原先将主评分布尔当数值继续计算，改为分别断言可选筛查降级和主评分422，保留零值及最小投影断言。资料类fixture独立恢复合成样本，避免把持久化跨测试污染误认作产品问题。

浏览器技能在隔离5210点击重新加载，198服务下当前样本仍91.2分、225万元/30天，评分和模拟区域桌面截图可读。未在演练库伪造错误资料或非空错误界面，该部分由真实API和前端渲染测试覆盖。只读计数库0123、executions14/imports8/ratings0/observations0；没有新增演练资料、审批、发布或决策。

方向反思：直接修复资料→指标→主评分可信性，属于企业评级、额度及账期主线。后续优先减少跨页面操作成本，打通实验室到供数工作区、再回原组合重新分析；不继续堆外围运营状态。真实客户口径、标签校准、PostgreSQL/OIDC/备份仍待外部证据，不能凭本地测试称全部阶段或生产验收完成。

198恢复上下文：项目supplier-risk-agent-demo/feature/indicator-factory、全部累计及用户改动保留，上级素材不动，不提交推送、不用子代理。自建8019 session27751加载198，5210 session1372继续运行，用户原服务不动。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db仍0123，195前备份及188—190草稿保持。browser/stage193Tab(tab17)复用，最后评分模拟区域，模型管理员、general/cp_pharma_watch_001。第199阶段正在实现前端上下文定位：modelPreparationNavigation.tsx及App/ModelLab/CounterpartyModelPreparationPanel已开始编辑，未验证完成；需补范围/精确模型选择测试、样式及真实浏览器往返。总goal保持active。

### 第199阶段：实验室与供数工作区上下文衔接及配置定位（2026-10-11）

- 实验室新增显式资料准备入口，无需成功计算即可进入；root按客商查看、Decision API查看/执行权限及当前客商范围提供。ModelPreparationFocus只保留租户、subject、客商、模型及定位请求，不携带原输入、版本hash或模拟结果。目标工作区自动打开、定位所选客商和模型，重新读取授权活动版本及其配套管线；不可用不回退首个客商/模型/旧版本/无关管线。
- 返回入口说明离开前下载供数草稿，带原客商及模型回实验室重新分析；不自动提交资料或执行正式评级。供数检查与评级证据范围分别说明，未确认的检查结果不冒充已应用指标观测。身份切换、会话结束及工作台加载失败清除定位，返回再次检查租户/subject及可见客商。新版本选择增加空白提示，目录加载失败不会视觉冒用首个选项。
- 浏览器发现233项资产目录异步展开会推走分析工具，现主工具置前，资产目录默认折叠；保持内部组件挂载以保留编辑内容，配置定位自动展开。配置目标及治理发布的滚动不竞争，返回分析工具稳定可见。
- 同时发现兼容模型在当前已发布资产目录不存在时原页面仍展示无关首行。现筛选目标类型/编码、清空选择并明确“当前目录无法定位”，提示核对已发布版本及授权；真实不存在不伪造目录或发布。已存在指标仍精确定位和展开，原草稿及受控操作保留。

验证：前端最终114 passed（32files），session28992确认exit0；production build session60781 exit0、diff --check通过。新增4项测试覆盖tenant/subject范围、精确非首个客商及当前活动版本、缺失/归档/跨租户/无活动版本/无配套管线不替换、显式入口与返回提醒/无假通过结果。第198阶段后端1115 passed、1 skipped、644subtests仍为最新全量，本阶段未修改后端及数据库，不重复声称新增后端验收。

浏览器技能真实桌面验证：general/cp_pharma_watch_001→供数工作区自动带入→主动只读检查显示评分24/24、筛查降级→返回仍91.2分/225万元/30天；tech_enterprise_basic/cp_tech_mid_001非默认组合往返保持科创模型、珠海企业及TECH-BASE-20260711-001，重新分析90分/560万元/45天。资产默认关闭，返回toolbarTop约110px，未被233项目录推走。模型管理员切换审计角色后无供数执行入口，切回后普通工作区关闭且无旧定位。供数合同点击缺少目录的tech模型，自动展开并显示无法定位、0/233及目标编码；点击eri_registration_years则自动展开、1/233、选中正确指标及原tenant-v1草稿。桌面截图核对说明和按钮可读；未声称浏览器验证新资料提交、非空评分错误、并发竞态或移动设备。

方向反思：本阶段减少“有诊断但不知道去哪处理”的客户试用断点，并让模型计算先于大型资产表展示，直接服务前端配置、供数和评级主线。尚未完成客户真实来源签认、模型效果校准和生产依赖验收；继续开发应按核心操作闭环及交付问题排序，避免用阶段数量或更多治理面板代替可用性。总goal保持active，不称所有阶段完成。

199恢复上下文：项目/分支及全部累计用户改动保留，上级素材不动，不提交推送、不用子代理。8019 session27751继续198后端，5210 session1372运行199前端。隔离库0123、executions14/imports8/ratings0/observations0（只读检查），没有新增资料、审批、发布或业务运行；188—190草稿及195前备份保留。browser/stage193Tab(tab17)复用，最后在模型管理员的tech模型页面，供数定位eri_registration_years，租户资产区已展开，选中原草稿；未保存、提交或批准。下一阶段须结合产品主线收敛主评分两条执行实现的重复逻辑，或处理真实可验证的核心体验缺口；外部PostgreSQL/OIDC/备份及客户口径/标签仍待证据，不得临时造通过。

### 第200阶段：主评分计算同源与配置定位客商上下文（2026-10-11）

- rating.scorecard新增score_generic_counterparty，承担严格输入检查、维度计算、权重汇总、基础评级及额度/账期/准入映射、解释输出。原生通用评级及decision_pipeline通用评分阶段共用这份计算，移除重复实现；保持原生强规则/风险策略与管线固定规则/筛查独立，scoring-only不额外执行。企业信用、科创及治理评分卡继续各自内核，未合并其缺失政策。
- refactor前实际运行并记录5个合成样本的基础和原生强规则后结果。新回归固定正常99.9/AAA、关注70.2/BBB、高风险41.2/D、拒绝42.8/D、医药96.2/AAA的原生通用基准，关注额度125万元→75万元的SR-004效果保留。此为关闭风险策略的原生基准；实际完整管线医药91.2分/225万元/30天仍保留，不把96.2和91.2误称不一致或强行统一。
- 浏览器连续验收发现供数跳资产时原先仅带模型而默认选首个企业，科创模型因此对医药企业尝试分析。SupplyAssetTarget现在可携带实际检查客商，workspace从本次选择注入，root核对当前租户/客商范围后带入实验室；不根据模型猜测企业，不用已失效原定位替代本次选择。配置定位与分析滚动分别处理。

验证：专项38 passed、32subtests；最终后端全量1118 passed、1 skipped、654subtests passed，151.75秒，session21171确认exit0。新增tests/test_generic_scoring_consistency.py覆盖重构前正常/关注/高风险/拒绝/医药业务结果、强规则动作保留、scoring-only无额外筛查及无输入/配置突变；外部维度权重1时医药90.4分、诉讼阈值100万元时90.0分，两入口逐字段解释与结果一致；企业信用/科创禁止调用通用内核仍成功。保留198错误类型、全API、绑定评分卡、租户冻结图及审批回归。

最终前端114 passed（32files），session5666 exit0；production build session77929 exit0、compileall和diff --check通过。本阶段后端重启为8019 session46737。只读schema gate实际隔离库通过：0123单头、difference_count0；仍为SQLite验收，不冒充PostgreSQL生产证据。

浏览器技能验证最新服务：通用模型general/cp_pharma_watch_001仍91.2分/225万元/30天；科创tech_enterprise_basic/cp_tech_mid_001仍90分/560万元/45天。科创供数只读检查后点击eri_registration_years配置，资产区自动展开且1/233选中正确原草稿，实验室同时保留cp_tech_mid_001并成功生成科创分析，不再误选首个医药企业。没有执行资料导入、发布、审批或正式评级。隔离库executions14/imports8/ratings0/observations0保持；未声称完整竞态或移动验收。

方向反思：聚焦可维护的评分核心和配置→资料→解释操作闭环，避免核心逻辑随入口增长而漂移。仅计算基础同源，模型/规则/来源合同的真实业务有效性仍须客户确认。当前阶段已完成并保存，不代表自动开发总目标或所有生产验收完成；客户口径/标签、真实PostgreSQL、OIDC及备份恢复仍须外部证据。

200恢复上下文：项目supplier-risk-agent-demo、feature/indicator-factory、全部累计及用户改动保留，上级素材不动，不提交推送、不用子代理。后端8019 session46737运行200，前端5210 session1372运行最新代码，用户原服务未动。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db仍0123，195前备份及188—190草稿保留。browser/stage193Tab(tab17)可复用，最后模型管理员/general/cp_pharma_watch_001在评分与模拟区域，资产focus仍eri_registration_years且未编辑。最新验证完整通过，无待收尾测试。下一阶段评估通用模型权重/配置校验（validate_weights目前只检查合计，非有限/负数及维度完整性需调查全部发布入口后处理），保持评分业务策略，避免盲目增加外围面板。总goal保持active。

### 第201阶段：模型维度权重领域校验与发布/回滚保护（2026-10-11）

- 只读复现旧通用validate_weights和租户覆盖均接受负权重但合计1、NaN、布尔及缺失维度。新model_weight_validation共用严格非空对象、实际消费维度、有限非布尔JSON数值、0至1及合计1容差0.0001检查。通用四维、企业信用三维分别校验，合法0保留。科创加减分、绑定评分卡不消费模型层旧维度权重，继续自身计算，未套通用四维或改变缺失政策。
- 平台治理候选仍按原基线元数据字段集合检查，严格数值请求避免bool/string预先转换。仓储create/update/submit/publish重验实际权重及config_hash，回滚在退役当前版前检查目标权重和哈希；失败不创建坏草稿、不替换有效版本。租户覆盖create/update/submit/approve同源检查，错误历史草稿仍可驳回。
- 活动、候选、历史解析及冻结execute_rating重新检查实际消费权重。原生入口在管线前检查，通用及企业信用评分内核同时保护；错误返回MODEL_WEIGHTS_INVALID、无评分，不因重算配置哈希变为有效。不重写历史配置、旧评分或审计，无数据库迁移。

验证：新增tests/test_model_weight_validation.py，覆盖13类非法权重、实际API创建/更新零额外草稿及审计写入、草稿hash/版本保持、历史非法草稿不能提交/批准但可驳回、校验快照漂移、已重算hash的非法活动模型、回滚错误目标仍保留原活动版。合法整数0/1、通用90.4、企业信用三维及科创90分均保留。新专项初次8 passed/43subtests；扩展专项61 passed/66subtests。既有比较证据测试的模拟模板原无权重，补齐合法四维元数据，未放宽真实运行校验或删除原比较断言。

后端全量1126 passed、1 skipped、697subtests passed，152.78秒，session87313 exit0。随后只增加回滚复验和对应测试，最终专项tests/test_model_weight_validation.py+tests/test_api.py为77 passed、45subtests passed，session83889 exit0；不能把前次全量称为覆盖最后回滚一行，回滚及既有正常发布/回滚由最后专项覆盖。回滚接口原有ValueError语义为409，测试最初误写422，按实际合同更正；拒绝和原活动版保持断言保留。compileall及diff --check通过。前端未改，沿用200阶段114项及build，不声称新UI验收；浏览器及演练数据库未操作。

方向反思：权重错误可直接扭曲评级、额度和账期，属于产品核心正确性；本阶段未新建外围运营面板。校验仅证明权重可执行，未对企业信用内部矩阵、科创规则、评分卡分箱及完整模型配置宣称全面有效。页面仍把科创/绑定评分卡的旧模型权重作为可编辑主参数，下一阶段应明确实际评分方式及用途，避免客户调整无效参数。真实客户口径/标签、PostgreSQL、OIDC及备份恢复仍待证据，总goal保持active。

201恢复上下文：项目/分支、全部累计及用户改动保留，上级素材不动，不提交推送、不用子代理。8019 session46737仍200旧进程（未热重载），5210 session1372继续，需下一阶段完成后只重启自建8019。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db保持0123，未有本阶段资料/审批/发布/运行写入。browser/stage193Tab(tab17)复用且本阶段未操作。201代码完成、验证与记录已保存；下一阶段202实现评分方式和权重用途说明，并考虑无效参数可编辑问题。勿重复201全量；后续后端变化再全量验证。

### 第202阶段：实际评分方式与权重配置用途说明（2026-10-11）

- describe_scoring_method按真实执行分支优先级描述通用四维、企业信用锚定三维、科创模块加减分及绑定评分卡；同源供权重领域校验使用。模型详情增加scoring_method/native_scoring_method，实际资产图运行上下文投影scoring_method；仅响应投影，不改资产JSON/hash或数据库。
- ModelWeightConfiguration说明小数/百分比、0权重、资料/规则检查及验证发布流程。企业信用经营财务锚定、外部信用、交易行为使用中文业务标签。科创与绑定评分卡不消费的旧维度权重改为可展开只读元数据，不让客户误当有效评分参数。选择绑定评分卡时切换说明，取消时按底层原生算法恢复；旧服务不提供评分方式时不猜测。
- 当前租户结果概览从真实trace运行上下文显示评分方式；平台治理候选的配置说明继续按平台基线及本地绑定选择，不用平台方法替代租户实际运行。说明/表单使用13/14px、标题15px、长说明换行及焦点可见，不新增配置状态表。

验证：后端专项43 passed、64subtests；最终全量1129 passed、1 skipped、705subtests passed，153.37秒，session34688 exit0，包含201最后回滚保护。新增真实详情API只读/三类模型及绑定发布链返回方法、绑定优先及解除绑定原生方法、runtime context与实际租户图同源断言。前端新增5项测试覆盖合法零权重、企业信用三维中文、科创只读、绑定/取消不改值、错误合计及未知方法不假通过；最终119 passed/33files，production build通过，session68657 exit0。compileall及diff --check通过。

浏览器技能在自建5210真实检查通用四维40/30/20/10及100%说明、企业信用锚定65/20/15中文及三输入、科创零权重编辑输入且可展开原四维兼容元数据；桌面截图未见重叠。最后科创tech_enterprise_basic/cp_tech_mid_001结果90分/560万元/45天保持，并显示“评分方式：科创模块加减分”。现库评分卡下拉仅“不绑定”，未为验证而创建演练发布资产，绑定切换由前端分支测试与真实API合成发布链覆盖，不称浏览器已验收该切换，也未验证移动端。只读库0123、executions14/imports8/ratings0/observations0保持。

方向反思：让客户清楚“改哪里会改变实际评分”直接服务前端指标权重、评分卡、规则及授信产品主线。算法说明不代表阈值成熟、客户数据已核验或模型效果已验证。仍有Number(空字符串)自动变0的前端编辑缺口，下一阶段203应保存空白为未完成输入并阻断误保存；不能用合法零权重掩盖未填写。科创/绑定模型其他阈值的实际用途仍待后续逐字段核对；不宣称完整模型配置审计已结束。外部生产证据仍待真实材料，goal保持active。

202恢复上下文：项目/分支/全部累计及用户改动保留，上级素材不动，不提交推送、不用子代理。自建8019已加载201—202为session81308，5210 session1372继续，用户服务不动。browser绑定保持；旧stage193Tab(tab17)已消失，列表为空时仅新建stage202Tab，未重新初始化browser或重读浏览器运行文档。stage202Tab当前为科创模型/珠海企业，最后只读展开旧权重元数据，页面因HMR一度重置通用后已重新选择并确认科创结果。隔离库同上，无业务写入。最新全量/前端/构建都通过，无待完成测试。下一阶段203修复模型权重空白编辑与误保存，不需重跑后端全量除非新后端修改。

### 第203阶段：权重未完成输入与保存前保护（2026-10-11）

- ModelWeightDraft将number与空字符串分别保存，权重输入不再Number(空字符串)自动改成0；多项空白和其他编辑值同时保留。空白显示待填写、aria-invalid及具体字段原因，合计在未完成时不冒充数值。明确填写0按合法数值继续校验。
- assessModelWeightDraft在客户端检查非空、有限0至1和合计1，只有通过才生成纯number字典。ModelGovernancePanel的创建及更新在忙碌状态/API调用前检查，不让未完成、范围错误或错误合计直接发送请求；服务端201领域校验独立保留。科创/评分卡不消费模型层元数据，但未完成元数据仍不得默默丢弃或变0，绑定模式说明先补全旧草稿。
- 未改后端、接口合同、数据库或已有资产。未新增草稿存储、自动保存或后台发布；合法0权重的原评分/规则/输入检查保持。

验证：前端新增4项测试覆盖空白与0的显示和载荷资格、多未完成项及其他值保持、NaN/Infinity/范围/错误合计无数值载荷、浮点加总容差、绑定/取消不丢未完成输入。最终123 passed/34files、production build通过，session84741 exit0；diff --check通过。后端沿用202最终1129 passed、1 skipped、705subtests，因无后端改动未重复全量。

浏览器技能使用真实键盘Meta+A/Backspace清空外部风险，显示空白而非0、待完整填写及具体错误；填写S203TEST变更原因后点击创建治理草稿，收到相同修正提示。已先清空本任务后端日志游标，点击后读取无新请求输出，演练库model_changes234/audit_events300保持。再清空内部履约，两项空白同时保留，财务0.2/关联0.1不丢失；依次填写1/0/0/0，合计100%、错误消失，未点击合法提交。最后通过真实键盘恢复0.4/0.3/0.2/0.1、清空变更原因并关闭提示，无待保存演练修改。早期fill未触发本页React受控变更，改用真实键盘验证；没有据此放宽断言或声称fill行为验证成功。未验证移动设备或跨模型未保存草稿恢复。

只读SQLite仍0123，model_changes234/audit_events300/executions14/imports8/ratings0/observations0；本阶段无业务资料、草稿、审核、发布或运行写入。

方向反思：本阶段解决配置操作中空白误变0的实际风险，直接提高权重配置和受控发布的可用性。客户端预检是编辑辅助，不能替代服务端或证明客户模型已校准。下一阶段204优先检查阈值的有限JSON数值、负值政策及各评分方式的实际用途，再收敛通用/企业信用/科创配置说明；不以更多外围面板代替可用核心。真实客户口径/标签、PostgreSQL、OIDC和备份恢复仍需外部证据，不称全部开发或生产验收完成，goal保持active。

203恢复上下文：项目supplier-risk-agent-demo、feature/indicator-factory，全部累计及用户改动保留，上级素材不动，不提交推送、不用子代理。8019 session81308运行202（203无后端修改），5210 session1372运行203；用户原服务未动。browser/stage202Tab继续，最后通用general/cp_pharma_watch_001权重配置区，40/30/20/10已恢复、变更原因空、提示已关闭。stage203SetWeight为浏览器键盘辅助函数，可复用；浏览器evaluate仅只读DOM，勿fetch、读storage/state或改viewport。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db及195前备份/188—190草稿保持。最新验证全通过，无待完成测试。下一阶段204按上述阈值配置缺口继续，不重复已通过的后端全量，除非修改后端。

### 第204阶段：阈值完整性、单位用途与未完成输入保护（2026-10-11）

- 复现旧通用模型NaN阈值返回ok及NaN总分、Infinity诉讼阈值使扣分失效。新增model_threshold_validation，所有阈值须有限非布尔JSON数值，通用评分七项及启用原生规则的thresholds引用须完整。保留零诉讼阈值、企业信用收入/利润负百分数及原基线自定义signed政策；不额外预设比例上限、整数次数或客户校准策略。
- 平台请求不预转换bool/string；候选评估、仓储创建/更新/提交/发布/回滚、租户覆盖及活动/历史/候选解析、冻结执行、各原生评分器共同校验。失败返回MODEL_THRESHOLDS_INVALID或对应治理错误，无错误评分、不替换有效版本，不因重算hash而变有效。未迁移数据库、未重写历史。
- 模型详情提供阈值业务标签、单位及原生用途；页面区分比例/百分数，列出当前原生强规则引用及开关，无原生引用项折叠只读保留。绑定评分卡取消原生主评分用途，原生规则用途仍保留。管线规则是独立版本，seed固定比较值不会自动改写，动态config_thresholds引用另查运行链。未知服务/自定义单位不假造用途。阈值草稿保留空白，保存前只有通过完整性/有限性/负值政策检查才生成纯数字载荷。

验证：新增后端阈值12项及前端6项回归，覆盖非法12类、零值、负百分数、原生引用、专用算法、真实API创建/更新无坏写入、旧草稿提交/批准/回滚及活动/历史/候选解析。最终后端1141 passed、1 skipped、747subtests passed，153.89秒，session11442 exit0；前端129 passed/35files，production build通过，session21299 exit0。compileall及diff --check通过。双模型比较既有模拟模板补齐合法阈值，未放宽产品校验。模拟旧False阈值须flag_modified才落库，资产JSON类型等值持久化作为下一阶段审计线索，不据fixture宣称生产已复现。

浏览器技能真实键盘验收：通用诉讼阈值清空显示未完成，输入S204TEST并点击创建治理草稿被客户端拦截；先清空后端日志游标，点击后无新请求，草稿234/审计300保持。明确填写0解除字段错误，未合法提交，恢复500万元并清空原因。切换企业信用/英纳法广州，收入-30%及利润-30%显示正确百分数及CR-101/102/103原生规则用途，收入暂改-35仍合法，已恢复-30。科创/珠海企业显示模块加减分、560万元/45天，阈值主评分不读取、原生规则引用项可编辑、未引用2项折叠。桌面截图核对阈值两列可读无重叠；不声称移动验收。库无绑定评分卡可选，绑定分支由前端及真实API合成链覆盖，未造发布资产。最后回通用/南京医药；模型切换已清除提示，无待保存演练修改。

方向反思：阈值直接影响分数及授信决策，本阶段围绕可执行配置和可理解用途收敛核心，而非增设外围面板。单位说明不等于业务参数已校准，原生引用不等于管线规则同步。下一阶段205调查资产JSON中合法0/false、1/true或整数/浮点等值更新是否漏写并与hash漂移，先真实复现再修复。客户标签/来源口径及PostgreSQL、OIDC、备份恢复仍待真实证据，goal保持active，不称全部阶段完成。

204恢复上下文：项目/分支及全部累计用户改动保留，上级素材不动，不提交推送、不用子代理。自建8019 session72484已加载204，5210 session1372继续最新前端；用户服务不动。browser/stage204Tab可复用，旧tab18已消失后新建，无需重新初始化browser。stage204SetThreshold为真实键盘辅助函数，fill未可靠触发本页React，不据fill行为声称成功。演练库/private/tmp/fengkong-stage163-gfMmQU/demo.db仍0123，model_changes234/audit_events300/executions14/imports8/ratings0/observations0，195前备份及188—190草稿保留。204代码、验证、页面验收及文档已完成，无新增业务写入。下一阶段205按上述持久化线索继续，勿无变化重复204全量。

### 第205阶段：资产配置JSON类型变更持久化一致性（2026-10-11）

- 实际API复现四条草稿更新漏写：租户合法阈值0→0.0、模型/规则条件字面值0→false、评分卡刻度中旧允许的false→0.0。Python对象相等令SQLAlchemy忽略config_json更新，但配置/验证/影响哈希更新，租户批准真实返回409 ASSET_INTEGRITY_FAILED。测试始终重开session读取，未据内存响应冒充落库证据。模型合成条件最初缺label导致422，补齐fixture后同样复现；未改产品规则行为。
- replace_asset_config按content_hash语义比较并deepcopy，变化时显式flag_modified。平台模型、评分卡、规则中心及租户覆盖的四条更新复用，内容/哈希及版本同事务写入。无变化不额外强制JSON写入，保留乐观版本、独立复核和原证据失效机制；没有改数据库类型或迁移，也没有批量重封旧错误记录。

验证：新增tests/test_asset_configuration_persistence.py六项，覆盖真实API持久化、整数/浮点往返、嵌套0/false/1/true/1.0及负零、租户提交/独立批准/解析、规则和评分卡提交/独立发布、版本递增及过期写入409且无额外审计。平台模型保存后hash一致，但缺Champion/Challenger证据仍被提交门禁拒绝，未绕过治理门禁称发布通过。专项48 passed、106subtests passed，session31951 exit0。最终后端全量1147 passed、1 skipped、758subtests passed，155.90秒，session2510 exit0；compileall及diff --check通过。前端未改，沿用204的129项及build，不虚报新增UI测试。

只读schema gate确认SQLite 0123、单头、difference_count0。演练库model_changes234/audit_events300/executions14/imports8/ratings0/observations0保持，无新业务写入。浏览器仅复核204界面已恢复：general/南京医药91.2分、225万元、30天，诉讼阈值500万元、原因空、无错误提示；未为本阶段新建演练资产。

方向反思：客户保存配置后应得到可信且可审核的同一份内容，属于指标、模型和规则平台的核心可靠性。修复不证明配置业务有效。只读继续审计发现绑定评分卡仅核hash及字段路径：NaN分箱分数仍可返回ok/100分，Infinity/NaN刻度可返回非有限scaled_score，错误指标对象抛AttributeError；原领域检查也接受NaN边界、bool/string分数，巨大分数抛OverflowError。下一阶段206须把评分卡结构/数值有效性收敛为评分、平台及租户共同领域校验，先补回归，不用新面板代替核心正确性。客户生产依赖/口径/标签仍待真实证据，goal保持active。

205恢复上下文：项目/分支、全部累计用户改动及上级素材保持，不提交推送、不用子代理。8019 session72484仍204后端（未热重载205），5210 session1372运行前端；待206后统一只重启自建8019。browser/stage204Tab仍通用模型原值，无演练修改。隔离库同204，备份/旧草稿不动。205已全量验证并保存，无未完成测试。下一阶段206按上述绑定评分卡非有限配置缺口继续；无需重复205全量，后端新改后再验证。

### 第206阶段：评分卡定义治理与执行同源校验（2026-10-11）

- 只读复现旧绑定评分卡NaN分箱分数返回ok/100分，Infinity或NaN刻度返回非有限scaled_score，错误指标对象抛AttributeError；原领域检查接受NaN边界、bool/string分数，巨大分数抛OverflowError。新增rating.scorecard_validation，backend原模块保留兼容导出，避免评分核心依赖后台校验实现。
- 共用有限非布尔JSON数值、指标/分箱对象及列表、名称/字段/版本/类型、正权重、唯一缺失箱、边界及重叠、可选WOE、刻度及方向检查。权重上限沿用平台API的1000并统一租户边界；枚举去空格/大小写不敏感去重，与实际匹配一致。无界使用null，合法零/负分、WOE空值、合计非100相对归一化及反向算法保留。仅在分箱有效后计算单调性警告，错误报告本身保持JSON安全。
- 平台评分卡草稿创建/更新拒绝错误定义，提交/发布继续复验。原输入口径测试保留创建前拒绝，并显式模拟旧错误草稿确保提交仍阻断。租户覆盖含嵌入模型评分卡共用完整定义校验。模型仓储保存/提交/发布/回滚检查绑定，运行活动/历史/候选解析及直接/冻结执行重验。SCORECARD_CONFIG_INVALID无评分；有限数字的加权运算溢出返回SCORECARD_CALCULATION_INVALID，不被clamp变成虚假100分。未重写旧配置，无数据库迁移。

验证进度：新增tests/test_scorecard_definition_validation.py十项，32类错误定义、错误结构、JSON安全诊断、正常100/14.3/0分及900/385.71/300刻度、反向85.7/814.29、枚举实际匹配冲突、有限乘法溢出、真实API创建/更新无坏写入、旧租户草稿提交/批准拒绝且可驳回、旧模型绑定提交/发布及活动/历史/候选解析。专项初次43 passed/89subtests，扩展64 passed/102subtests（session54719 exit0）。205评分卡持久化回归改为合法旧整数分数经API更新浮点，保留实际落库及独立发布断言，不再把现已拒绝的非布尔评分方向作为合法候选。

第一次全量1156 passed、1 failed、1 skipped、836subtests：跨刻度比较旧fixture只有刻度，没有完整绑定及指标。现通过真实仓储创建、独立发布合法合成评分卡，原比较断言保留；中间直接插入asset遗漏非空change_id，已改走完整发布链而非绕过约束。最终比较+新增校验专项20 passed/78subtests（session6383 exit0）。最后全量1157 passed、1 skipped、836subtests passed，156.02秒，session42182确认exit0。

浏览器技能已在最新后端复核general/南京医药91.2分/225万元/30天、科创/珠海90分/560万元/45天，并恢复通用选择。库无绑定评分卡可选，不为验收造演练发布资产；绑定分支由真实API合成发布链及执行回归覆盖，不声称浏览器已验收。只读schema gate0123/difference_count0；model_changes234/audit_events300/executions14/imports8/ratings0/observations0保持。

方向反思：本阶段直接防止错误评分卡输出虚假分数，服务前端评分卡、模型、授信核心。数值/结构校验不等于客户口径、区间全覆盖或效果已校准。下一阶段207优先解决评分卡设计页Number(空字符串)变0的未完成输入问题：分箱分数、权重及最低/最高分须明确未填写，null边界与可选WOE继续保留语义。真实PostgreSQL/OIDC/备份及客户标签/来源仍待证据，goal保持active，不以阶段数量代替可用性。

206恢复上下文：8019旧session72484已正常停止，新服务session96924已加载205—206，5210 session1372继续；首次启动被沙箱拒绝监听，按规定require_escalated已获允许启动，仅本任务服务受影响。browser/stage204Tab及原演练库/备份/旧草稿保持，无业务写入。项目/分支及所有累计改动保留，不提交推送、不用子代理。前端未改，沿用204的129项及build；compileall/diff检查通过。206全量验证及文档已完成，无未完成测试；下一阶段207处理评分卡未完成数字编辑。

### 第207阶段：评分卡数字未完成编辑与保存前保护（2026-10-11）

- 新scorecardDraft区分number与空字符串，覆盖最低/最高总分、指标权重及分箱分数。assessScorecardDraft检查完整数字、有限性、正权重/上限1000及递增刻度/边界，只有通过才生成ScorecardDefinitionPayload。IndicatorCenter创建/更新均在忙碌状态和API调用前预检，不将空白自动变0、不丢多项未完成值。
- 分箱分数及最低刻度保留合法0和负分；权重0仍错误，正小数0.001合法，不沿用模型权重的零值政策。修正相对权重帮助说明，合计不必100，仍归一化。可选边界留空仍为null无界，WOE留空仍为null未配置。预览未完成时不显示伪零合计/分数范围，有限乘法溢出显示待检查。输入口径编辑器泛型仅约束实际需要的元数据字段，保持数字草稿类型，不用不安全数值载荷绕过检查。
- 必填数字增加中文可访问标签、aria-invalid及说明关联；边界、标签和WOE也有明确定位标签。说明13px、行距1.7，错误字段及键盘焦点可见。桌面截图发现旧分箱表min-width720造成706px容器横向裁切WOE，按五列实际最小宽度改为660；当前桌面所有列在706px完整显示，小屏仍保留局部横向滚动。未宣称移动验收。

验证：新增scorecardDraft.test.tsx六项，覆盖空白/明确0/负值/小权重、多未完成项及其他值保持、合法null边界/WOE数值载荷、NaN/Infinity/错误权重/刻度拒绝、相对权重非100及溢出预览、可访问错误态。最终前端135 passed/36files、production build通过，session92821 exit0；diff --check通过。后端未改，沿用206最后1157 passed、1 skipped、836subtests，不重复全量或虚报新后端验收。

浏览器技能真实键盘：加入交付延迟次数指标，填写S207TEST编码/名称/说明，只清空第一箱分数，显示具体未完成提示；点击保存草稿被拦截。先清空自建后端日志游标，点击后无新请求；model_changes234/audit_events300保持。再清空最低总分及权重，三项未完成同时保留，高值20分/缺失10分及其他字段不丢；明确填写最低0、权重1.5、第一箱0后错误消失，预览0至20及0至900。权重0明确错误，0.001合法解除错误；没有点击合法保存。最终点击“新建”恢复空表单、默认300/900、无指标、无S207TEST、保存按钮禁用；提示已先关闭。原在途草稿1项保留。桌面截图核对说明可读，DOM只读测量分箱clientWidth/scrollWidth由706/720变706/706。

只读SQLite仍0123，model_changes234/audit_events300/executions14/imports8/ratings0/observations0保持，无新增草稿、资料、审批、发布或业务运行。

方向反思：把用户尚未填完与实际零分分开，直接改善前端评分卡、分箱和指标权重配置体验。客户端数字预检不能冒充完整分箱校验或模型效果证明。下一阶段208应检查治理评分卡实际输入类型/非有限值：_in_range仍float转换、枚举字符串化，错误实际资料是否落入正常分箱需先复现；保持缺失箱明确语义。客户口径/标签与生产PostgreSQL/OIDC/备份恢复仍待真实证据，goal保持active。

207恢复上下文：项目supplier-risk-agent-demo/feature/indicator-factory及全部累计用户改动保留，上级素材不动，不提交推送、不用子代理。8019 session96924运行206后端，5210 session1372运行207前端，用户服务未动。browser/stage204Tab仍可复用，最后指标配置/评分卡设计空表单，stage207SetInput为真实键盘辅助函数；无未保存演练配置。隔离库/备份/188—190草稿同前。207已完成验证及上下文保存，无待收尾测试；下一阶段208按实际输入类型审计，不重复已通过全量除非修改后端。

### 第208阶段：治理评分卡实际输入与分箱一致性（2026-10-11）

- 合成只读复现numeric无界分箱接受bool、数字字符串、NaN/Infinity；开发分析拒绝非有限值但实际评分命中无界，巨大整数两侧抛OverflowError。category字符串化甚至可匹配对象文本；boolean可接收字符串/整数，与供数合同不符。
- 新rating.scorecard_input统一分箱匹配和输入类型：number只接受有限非布尔JSON数字，boolean只接受实际bool，categorical保留现有有限标量/文本/布尔值的去空格大小写不敏感匹配，拒绝对象/列表/非有限与溢出整数。缺字段/null继续显式缺失箱，不把未知值当缺失；诊断兼容历史无data_type的部分定义，仅从分箱种类推断。
- 预检、直接/冻结评分及开发样本匹配复用。评分收集各错误字段，以RATING_INPUT_INVALID返回FIELD_TYPE_INVALID或NO_MATCHING_BIN，不回传错误实际值、不产生分数或执行策略。类型合同明确scalar并更新受控补数检查；在线枚举填写JSON文本/数字/布尔，导出和恢复保持类型，拒绝结构、溢出及过小数值。界面区分类型与分箱覆盖问题。

验证：新增tests/test_governed_scorecard_inputs.py六项及27subtests，含NaN/Infinity/巨大整数、合法false/0/缺失、有限枚举兼容、多个错误、实际API run/trace返回422且无评级/额外审计写入。先前专项59 passed/185subtests、扩展47 passed/134subtests。后端全量1163 passed、1 skipped、863subtests passed，157.53秒，session69397 exit0；全量启动后仅调整历史部分定义类型推断的空配置回退，不改变已验证完整评分卡路径，后续209全量需覆盖最后版本。前端最终138 passed/36files及production build通过，session78606 exit0；最初文案断言期望“有限数值”，恢复连续表述并保留新增JSON数值说明，未删断言。compileall/diff检查通过。

浏览器技能复用stage204Tab，仅只读检查5210评分卡设计空表单，无已发布评分卡可绑定，未造演练资产，不声称新错误分支浏览器验收；新分支由真实API及前端测试验证。演练库只读schema0123/difference_count0，model_changes234/audit_events300/executions14/imports8/ratings0/observations0保持。

方向反思：统一实际输入口径直接保护评级、额度与账期结果，仍沿核心配置主线。额外只读复现开发报告16条成熟标签中8条不能计分，最低样本门槛却按16条通过、AUC=1且整体验证通过。下一阶段209补齐实际计分覆盖证据和审批门禁，检查样本评分归一化与线上运行的溢出差异，不以性能高分掩盖未计分资料。真实客户来源/标签、PostgreSQL/OIDC/备份恢复仍待证据，总goal active。

208恢复上下文：全部累计/用户改动保留，不提交推送、不用子代理。自建8019仍206代码session96924（未热重载），5210 session1372最新208；209完成再重启本任务后端。browser/stage204Tab空表单无演练修改，隔离库/备份/旧草稿不动。208验证已结束并保存；下一阶段209已确认上述覆盖问题，尚未改209代码。首次复现脚本因导入测试fixture触发缺OIDC的环境验证而退出，改用纯合成定义及显式dev环境后成功，未改生产认证政策。

### 第209阶段：实际计分覆盖、共同计算与验证批准门禁（2026-10-11）

- 只读合成复现16条成熟标签中8条因数值字符串无法计分，report.gates仍按16条/12事件通过，validation_gate显示通过且AUC=1。v5报告逐训练/验证/时间外集合新增eligible_sample_count、unscored_sample_count和scoring_coverage_rate；空集合覆盖null，不填100%。未计分数大于0独立阻断，并按实际计分样本/事件/非事件检查既有最小数量，避免用其他集合或无效资料凑数。缺失箱正常计分仍计入覆盖，但不等同于观察资料真实完整。
- 新rating.scorecard_calculation共用线上及开发样本的加权、理论范围、归一化和刻度有限性检查。开发分析不再把有限配置的乘法溢出截成虚假100分；输入/计算失败明确成为未计分证据。开发报告入口重验完整评分卡定义，错误历史资产不能生成新验证报告。保留原线上一位与验证六位的输出精度及反向评分算法。
- 新批准、approved_validation_evidence模型绑定及整改复验要求v5。旧报告原内容、哈希和批准记录保留，可读/可驳回；不重写旧模型或下线活动版本。修复v5报告在_development_run补充快照哈希投影中的版本识别，保持历史v1-v4投影原样。页面新增成熟标签/实际计分/未计分/覆盖和用途说明，历史资料不推断覆盖，旧报告不能选择为新的批准候选。

验证：新增tests/test_scorecard_sample_coverage.py七项，覆盖三集合分别未计分而AUC=1仍阻断、实际数量不能借用标签数量、缺失箱及无标签、线上/样本反向分数同源、有限乘法溢出、错误旧定义、真实复核API拒绝并允许驳回、旧v4有效hash不能新批准且不重写。前端新增两项覆盖数字和旧/空证据显示。初次专项因漏加v5补充快照识别出现18个完整性失败，补齐版本投影后55 passed/105subtests；新API合成样本最初漏name/counterparty_type、数据集编码冲突及历史fixture更新后行版本变化，已补全真实合同、唯一编码及新行版本，没有放宽业务限制。最后专项52 passed/30subtests，session19047 exit0。

最终后端全量1170 passed、1 skipped、866subtests passed，160.51秒，session45110 exit0，覆盖208最后部分定义回退。最终前端140 passed/37files及production build通过，session40763 exit0；compileall/diff --check、只读schema gate0123/difference_count0通过。无数据库迁移。

浏览器技能在最新本任务后端复核通用/南京企业91.2分/225万元/30天、科创/珠海企业90分/560万元/45天保持。当前演练库无评分卡/开发运行，未为浏览器验证制造发布资产，新覆盖分支由真实API与前端测试验证；未声称新卡片已浏览器或移动验收。库model_changes234/audit_events300/executions14/imports8/ratings0/observations0保持。

方向反思：验证证据要说明哪些样本没有进入模型，属于评分卡可用性和模型治理核心。本阶段未增外围运营功能，也不把100%可计分解释为模型效果或来源已校准。下一阶段210优先核对开发验证的预测概率供数：_scored_rows仍float强转、未捕获巨大整数溢出，概率覆盖是否只在少量有效值上计算Brier须先复现；不能套主评分缺失政策或伪造客户PD/标签。生产PostgreSQL/OIDC/备份恢复及客户真实来源/标签仍待证据，总goal保持active。

209恢复上下文：全部累计用户改动及上级素材保留，不提交推送、不用子代理。旧8019 session96924已正常关闭，新8019 session32714运行208—209；普通启动session57025因沙箱监听被拒，按规定require_escalated启动成功，用户服务未动。5210 session1372继续。browser/stage204Tab最后科创/珠海结果，无未保存配置；隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db、备份及188—190草稿保持。209验证/文档保存完成，无未完成测试；下一阶段210按概率证据线索继续，不无变化重跑已通过全量。

### 第210阶段：预测概率类型、覆盖与校准证据（2026-10-11）

- 合成只读复现_scored_rows把true强转为1.0、数字字符串接受为概率，巨大整数抛OverflowError；其他错误值默默丢出概率子集。改为finite_number及0至1范围，只接受实际非布尔JSON数字，0/1保留。概率错误不删已经合法计分的标签样本，不生成缺失PD或由分数换算概率。
- v6报告逐集合新增probability_evidence：not_configured/untestable/complete/partial/unavailable、计分样本基数、有效/缺失/无效数量；未配置及空集合的覆盖率null。错误值不回传证据摘要。Brier和校准曲线仍描述有效概率子集，有明确覆盖警告；可选缺失概率不冒充整体校准，也不自动否定合法排序证据。
- require_probability_evidence启用时，全部已提供训练/验证/时间外集合须概率覆盖complete，新增完整性门禁，不只凭子集Brier过线。保留原Brier上限、排序指标及其他门槛。新独立批准、候选绑定、整改复验要求v6；v5及更早报告原哈希/批准记录不重封，补充快照投影继续兼容旧版本。
- 页面增加概率实际用途、字段路径、覆盖数字、合法0/1、严格JSON类型与降级范围；不把缺概率显示成100%或由评分补造PD。机构可选与必需政策分别说明，历史证据不推断当前完整覆盖。

验证：新增tests/test_scorecard_probability_evidence.py六项/11非法类型subtests及tests/test_scorecard_sample_coverage.py实际API概率审批保护；最后专项53 passed/14subtests，session26218 exit0。测试最初假设无概率校准返回空列表，既有实现保留五个空箱；改为逐箱断言0样本、predicted_rate/actual_rate均null，保留无虚假校准要求。最后后端全量1177 passed、1 skipped、877subtests passed，158.68秒，session46185 exit0。前端新增2项，最后142 passed/38files及production build通过，session23068 exit0。compileall/diff --check、只读schema0123/difference_count0通过。

方向反思：概率供数须有独立可用证据，不能把主评分和风险概率混用，仍服务评级/评分卡模型验证主线。尚不证明PD已校准或客户标签真实。进一步只读复现validation_thresholds接受bool最低AUC/KS，false被当0，反向预测合成样本AUC=0仍门禁通过；NaN、字符串布尔及未知键也未被领域入口拒绝。下一阶段211统一验证策略数值/布尔类型、有限性与范围检查，保护草稿/审核/解析/样本入口并修复阈值编辑空白。真实PostgreSQL/OIDC/备份与客户来源/标签仍待证据，总goal active。

210恢复上下文：全部累计用户改动保留，不提交推送、不用子代理。自建8019旧session32714已正常关闭，新session95840已加载210；5210 session1372最新前端，用户服务未动。browser/stage204Tab最后通用/南京结果91.2分/225万元/30天，无演练配置修改，概率新分支由API与前端测试覆盖，演练库无开发运行未造资产。隔离库/备份/旧草稿同前，计数234/300/14/8/0/0保持。210全量/专项/前端/文档保存完成，无未完成测试。下一阶段211暂无代码修改，按验证门槛严格类型与空白编辑线索继续；勿无变化重复210全量。

### 第211阶段：验证门槛严格合同、冻结证据保护与未完成编辑（2026-10-11）

- 新rating/scorecard_validation_thresholds共享默认、字段范围及normalized_validation_thresholds。数值仅有限非布尔JSON数值，开关仅bool，未知字段/null/list拒绝；合法0、部分字段省略默认保留。空对象明确选择默认门禁，完全不提供validation_thresholds的历史分析继续不造门禁。
- ScorecardValidationThresholds请求校验及领域样本入口共用合同；草稿创建/更新、提交、发布、生效策略解析均重验。thresholds_json更新显式标记变更，兼容历史整数转float等值持久化，不让新hash和存储类型失配。非法发布在退役旧默认前拒绝，旧submitted坏配置仍可驳回。
- 固定运行新批准、模型候选绑定、整改提交及独立复验通过重验标签策略/报告/机构冻结门槛一致；哈希相同不当作语义合法。旧报告/hash不改写，v6版本不因这次数值修复再升级，历史非法运行仍可驳回。
- API新增JSON安全RequestValidationError响应，保留loc/msg/type而不返回原始input/ctx。原始NaN/Infinity及复合错误返回422，避免500及输入内容回显。
- 前端ValidationThresholdDraft保留空白，字段严格有限/范围校验后才组API载荷；自动机构默认解析为只读实际策略，失效/不适用选项阻断并要求重选。新增用途说明及可访问错误关联；旧非法配置明确告警，不把bool显示成0。

验证：新增tests/test_scorecard_validation_thresholds.py领域/API治理链，专项10 passed/173subtests（包含导入的3项既有覆盖API用例），session49066 exit0；相关既有专项43 passed/14subtests，session93441 exit0。后端全量1187 passed、1 skipped、1050subtests passed，161.93秒，session38687 exit0。前端146 passed/39files与build通过，session39626 exit0；最终只读summary显示修改后另行build确认。compileall/diff检查通过，schema0123/difference_count0及演练计数234/300/14/8/0/0保持，无迁移。

浏览器技能：原tab19已清理，复用browser并新建stage211Tab；5210 API正常连接。实际键盘清空最低AUC显示未完成、保存disabled；明确输入0按钮恢复可用。重置编辑，未保存/发布任何演练策略。截图核对当前桌面页面说明，无移动验收或默认策略已有真实资产的声明，机构默认解析由前端测试及后端治理链覆盖。

方向反思：本阶段服务评分卡验证/发布与模型治理核心，避免错误门槛自动放宽；数值合法不证明阈值适合行业或客户。下一阶段212检查开发运行样本量、成熟期、表现窗口、分群最低数与分类阈值，目前int/float强转及前端Number(空白)仍可能改变样本/混淆矩阵口径。真实PostgreSQL/OIDC/备份恢复及客户来源/标签仍缺证据，总goal保持active。

211恢复上下文：项目/feature/indicator-factory及全部累计用户改动/上级素材保留，不提交推送、不用子代理。旧8019 session95840正常停止，新session91564获自动允许启动并加载211；5210 session1372继续。browser/stage211Tab最新验证策略页，已重置本次编辑，stage204Tab失效勿复用。原隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db、备份及188—190草稿保持。211已完成，后续按212运行参数线索继续，不无变化重跑211后端全量。

### 第212阶段：开发与监控样本/分类参数同源校验（2026-10-11）

- 只读合成复现：min_sample_count等接受true作为1、maturity_days false作为0、classification_threshold false作为0.0，min_segment_sample_count true也被接受。新rating/scorecard_development_parameters要求计数/天数实际JSON整数及既有范围，classification_threshold有限非布尔0至1；省略保留默认，显式null或错误值拒绝，0天成熟期/0分类阈值合法。
- 开发分析/验证、create_development_run、监控计划创建/更新、监控执行及固定运行新批准/绑定/整改复验共用严格合同。历史非法参数不重写证据，仍可驳回；监控旧坏参数运行返回失败，记录scheduled_run_failed而不造开发运行。run_config_json更新标记修改，支持旧false修复为合法0且实际存储数值类型不被ORM等值比较漏写。
- schema抽出ScorecardDevelopmentNumbers供单次和监控共用；请求非法参数422且不回传原始值。前端新增scorecardDevelopmentNumberDraft及ScorecardDevelopmentNumberEditor，两处均配置7项，不再让监控数字参数只藏在默认配置中。空白未完成、范围/整数检查和保存/运行前保护；0仅适用于成熟期/分类阈值。
- 说明实际用途：分群最低数决定可比较群体，成熟期按时间排除未成熟样本，表现窗口记录标签口径不补标签；分类阈值只处理完整事件概率，未满概率不生成误判率，不改变评分/评级。表现窗口短于成熟期仍保留既有警告，未擅改客户口径为硬失败。

验证：新增tests/test_scorecard_development_parameters.py五项及107subtests，包含真实API开发/监控请求拒绝且无写入、冻结非法运行审批/绑定拒绝及可驳回、监控保存/更新拒绝、旧false→0持久化修复、旧坏计划失败无开发运行。初次API监控测试漏plan包装，35subtests未到目标字段；补齐真实请求合同后5 passed/107subtests，session29204 exit0。最终专项34 passed/107subtests，session62832 exit0。后端全量1192 passed、1 skipped、1157subtests passed，160.62秒，session64370 exit0。前端149 passed/40files及build通过，session52712 exit0；compileall/diff检查、只读schema0123/difference_count0通过，无迁移。演练计数234/300/14/8/0/0不变。

浏览器技能：stage211Tab/5210实际查看单次及监控新参数和说明；键盘清空成熟期出现未完成告警，明确0保留，单次因无发布评分卡按钮本已disabled，未夸称靠它验证按钮解除。刷新丢弃编辑，未保存监控计划/运行/发布资产。DOM验收覆盖新字段，截图为当前桌面页面，不声称移动或新策略真实发布验收。

方向反思：补齐从单次验证到持续监控可配置的同一业务口径，仍服务模型效果检验与上线后迭代；不扩大通知状态。对照原市场化路线，核心配置与真实接入仍优先，不能以本地通过冒充生产。下一阶段213优先样本排除规则可用性：只读复现actual 0匹配expected false，actual false不匹配页面文字false，in条件的a,b文字不会匹配a。前端目前全部String编辑，需类型明确及列表输入；更改匹配语义需评估历史报告门禁版本，保留原证据不重封。真实PostgreSQL/OIDC/备份和客户来源/标签依旧待真实证据，goal active。

212恢复上下文：全部累计用户改动及上级素材保留，不提交推送、不用子代理。自建8019旧session91564正常停止，新session74631加载212，自动审批允许启动；5210 session1372继续。复用browser/stage211Tab，目前指标配置/开发验证/监控计划，无未保存本轮编辑；stage204Tab失效。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db、备份及188—190草稿保持。所有212专项/全量/前端/文档完成，无未完成测试；213仅只读调查，尚无代码改动。
### 第213阶段：类型明确的排除规则及逐集合证据（2026-10-11）

修复actual 0与expected false等值、页面false只能作为文本、in文字无法表达列表的问题。新增rating/scorecard_exclusions共用严格规范化与JSON类型比较，开发、监控、API、批准/模型绑定共用；非法旧监控运行记录失败，不生成开发证据。新报告v7保存exclusion_evidence逐集合首次命中统计，历史v1—v6及哈希保留，v6补充快照投影显式兼容。前端共用类型编辑器、证据卡及当前报告版本常量，解释缺失、不等于和保留数用途。

验证：相关专项58 passed/294subtests；新增排除专项9 passed/37subtests。后端全量1201 passed、1 skipped、1194subtests passed（161.38秒）；前端154 passed/41files及production build通过。compileall、diff检查通过；schema20261011_0123单head、difference_count0，无迁移。演练计数234/300/14/8/0/0保持。浏览器实际检查空规则、boolean false、in的JSON切换、非法false,0及有效[false,0]，桌面布局正常；删除未保存规则，没有保存/运行/发布演练资产。演练库无开发运行，不声称统计卡已由真实资产浏览器验收。

方向反思：该阶段直接服务评分卡开发样本口径与验证可靠性；排除合法不证明客户样本代表性。下一阶段214增加正式运行前样本与排除影响预检，复用正式计算、版本和租户边界，预检不写运行/审计/审批/发布资产，旧结果随配置失效。真实PostgreSQL、OIDC、备份恢复及客户来源/标签/校准仍待外部证据，目标保持active。

恢复上下文：全部累计及用户改动/上级素材保留，不提交推送、不用子代理。自建8019 session44867加载213，5210 session1372继续；browser/stage213Tab有效，stage211Tab失效。隔离库/private/tmp/fengkong-stage163-gfMmQU/demo.db及旧备份/草稿保持。213代码与全部验证完成，文档已保存；214此前仅调查，没有代码。

### 第214阶段：运行前只读样本预检与固化基线（2026-10-11）

抽出ScorecardRepository._prepare_development_evidence，预检与正式运行共用参数校验、固定评分卡/三快照hash、租户边界、机构策略、主体隔离与完整分析。POST /api/v1/indicator-center/scorecard-development-preflight使用原models:manage权限，返回只读结果及绑定租户/完整证据的preflight_hash，无运行/审计/审批写入。正式创建可选expected_preflight_hash，重新计算且在去重/写入前核对，不一致409；监控及原API省略hash保持兼容，冻结证据不包含预检请求字段。报告口径未变，沿用v7，无迁移。

页面先预检再固化，展示各集合排除、成熟标签/实际计分覆盖、事件/非事件、门禁和警告以及固定版本/hash。失败可固化诊断证据但不能批准/绑定。配置、选择资产/策略/快照、身份权限变化后立即清除预检并忽略在途旧响应；按租户+subject重新挂载。修正空策略选项发送空字符串，应省略后采用机构/内置默认。

验证：新增API专项7 passed/3subtests，覆盖重复只读、正式精确匹配及去重、参数/排除/默认策略漂移409无写入、租户hash绑定/越权、坏hash、422及原权限、覆盖失败仍不可批准。相关既有专项68 passed/147subtests。后端全量1208 passed、1 skipped、1197subtests passed（162.76秒，session26589 exit0）；前端157 passed/42files（session40577 exit0）及production build通过。compileall/diff检查通过；只读schema0123单head/difference_count0。浏览器stage213Tab/5210实际确认双按钮、空状态指引及无桌面横向溢出；演练库缺发布评分卡/快照，没有运行预检或固化演练资产，完整结果由API与前端测试覆盖，不声称完整浏览器链路已验收。

方向反思：先理解样本影响再固化证据，直接提升模型开发可用性；没有扩大通知或治理状态。下一阶段215有实证问题：三套合成快照全部观察时间None、字段声明仍存在时，30天成熟期竟然gate_passed=True，各计分8条且无时间缺失警告。需要统一样本筛选、逐集合取舍明细及时间可验证门禁；不能把缺观察时间的标签称为成熟，也不能靠丢弃这些样本让模型自动过关。真实生产依赖/客户标签和校准仍待外部证据，goal active。

214恢复上下文：全部累计改动/用户资料保留，不提交推送、不用子代理。自建8019旧session44867已停止，新session68006通过自动审批加载214；5210 session1372继续。browser/stage213Tab当前开发验证/运行与证据，无未保存本轮编辑；stage211Tab失效。原演练库及备份/草稿保持；215仅只读复现，尚无代码。

### 第215阶段：观察时间核验、成熟标签与样本取舍证据（2026-10-13）

只读复现发现：三套合成快照的`observed_at`均为None时，旧逻辑仍将30天成熟期样本当作可用标签，门禁可能通过。现新增`_select_development_samples`作为开发、三集合验证和监控的同源筛选器；当成熟期大于0或有观察窗口时，必须同时具备快照`observed_at_field`声明和每条有标签样本的可解析观察时间。无声明即使行里有同名日期也不采信。时间无法核验的有标签样本不进入eligible，单独记录并新增`{split}.labeled_time_unverifiable_count <= 0`阻断，不能用删除样本逃过最低数量门槛。

当前报告升级为`scorecard-development-report-v8`，保留v1—v7历史报告、哈希和补充快照投影；新批准、模型候选绑定、持续验证整改提交及复验必须通过v8的样本时间与计分覆盖证据。前端增加“样本如何进入验证”卡片，展示各集合排除、时间缺口、窗口外、未成熟、无标签、可用标签及实际计分的区别；成熟期为0且无观察窗口时说明不强制时间字段，但不宣称标签或来源已核实。预检面板复用同一证据，门禁失败只可作为诊断运行，不能批准。

验证：新增样本时间核验专项2项，相关专项80 passed/323 subtests；前端全量157 passed/42 files，production build通过；compileall、git diff --check通过。第214阶段预检专项7 passed/3 subtests及后端全量1208 passed/1 skipped/1197 subtests在v8改动前通过，v8改动后专项需再完成全量回归。只读schema仍应检查migration head及difference_count；本阶段无迁移。浏览器沿用5210/stage213Tab，页面仅验证预检空状态和新说明，没有发布评分卡或快照，不能声称真实演练验收。

方向反思：本阶段修复的是证据完整性而非模型算法，直接防止成熟期和样本量门禁被缺日期数据绕过；这比继续增加指标更优先。下一阶段216应检查标签字段本身的来源、生成时间、事件定义与快照证据，区分“有标签”与“标签已由客户确认”；继续复用只读预检和版本化报告，不自动补标签或联网推断。真实PostgreSQL、OIDC、备份恢复、客户来源/标签/校准仍需外部证据，goal保持active。

215恢复上下文：全部累计改动及用户资料保留，不提交推送、不用子代理。自建API服务沿用本地8019；前端5210继续，browser/stage213Tab仍有效。演练库`/private/tmp/fengkong-stage163-gfMmQU/demo.db`业务计数保持234/300/14/8/0/0；没有保存本阶段浏览器演练资产。当前v8代码与专项验证完成，待后端全量、schema只读检查后正式收尾。

### 第216阶段：标签来源、生成时间与事件定义证据（2026-10-23）

- 回放快照导入新增可选 `label_evidence`（`label-evidence-v1`）：明确标签来源类型（客户确认、客户系统、内部推导、合成、未知）、来源引用、生成日期和事件定义引用；客户确认还必须提供确认日期与确认人。生成/确认日期不得晚于快照时间截面，已脱敏数据不能声明合成标签，合成数据不能冒充客户来源。证据被写入不可变快照 coverage 并参与 source/content hash；旧快照不重写，缺失证据继续可用于开发回放但不会被解释为客户监督证据。
- 客户验证候选门禁现在同时要求质量来源、完整标签、完整观察时间、业务口径引用和客户系统/客户确认标签证据。准备度展示 `label_provenance`、`customer_label_confirmed` 及 `LABEL_EVIDENCE_MISSING`/`LABEL_EVIDENCE_NOT_CUSTOMER_VERIFIED` 原因；评分卡开发报告额外输出每个集合的标签证据摘要（来源、生成时间、事件定义），不把“有标签”改写成“客户已确认”。
- Rule Center 导入表单增加标签来源类型、来源引用、生成日期、事件定义和客户确认字段，并在数据集条带显示标签来源；说明明确内部推导/合成/未知仍为非监督证据。

验证：新增回放标签证据专项，最终相关专项 `20 passed / 3 subtests`；后端全量 `1212 passed, 1 skipped, 1197 subtests passed`（约157秒）；前端 `157 passed / 42 files`，`npm run build` 通过；`compileall`、`git diff --check` 通过。临时隔离 SQLite `/private/tmp/fengkong-schema-216.db` 只读 schema gate 通过：migration head `20261011_0123`、single head、`difference_count: 0`。原计划的演练库 `/private/tmp/fengkong-stage163-gfMmQU/demo.db` 当前不存在，脚本按设计拒绝检查；未创建或伪造该业务库，也未声称历史业务计数仍可验证。本阶段无数据库迁移、无演练业务写入、无 Git 提交/推送。

方向反思：本阶段把“样本有标签”与“客户确认的真实事件标签”分开，直接服务评分卡验证、Champion/Challenger 比较和客户试点验收，避免把质量导入或标签字段存在包装成真实监督证据。来源声明仍是客户提供的可核验元数据，不等于平台已完成真实客户、OIDC、PostgreSQL、备份恢复或模型校准验收。下一阶段217优先把同一标签证据合同接到租户 outcome/持续监控升级链，并检查发布门禁是否在快照、运行报告和前端摘要中保持同源；继续保留本地合成数据的明确降级。

216恢复上下文：项目 `supplier-risk-agent-demo`、所有累计用户改动和参考资料均保留；不提交、不推送 Git，不删除下载目录素材。后端本地服务与前端服务未因本阶段重启，浏览器仅需重新加载 Rule Center 即可看到新增标签证据字段。第215阶段报告 v8、迁移 head 0123、旧快照/历史哈希均保留。当前目标仍 active，真实客户标签、OIDC、PostgreSQL、备份恢复和客户试点 E2E 仍缺外部证据。

### 第217阶段：租户 outcome、持续监控与发布门禁复用标签证据（2026-10-23）

- 租户单条结果标签、批次 JSON 导入、CSV 导入和冲正版本复用共享 `backend/label_evidence.py` 合同。页面新增来源类型、来源引用、生成日期、事件定义引用及客户确认日期/确认人；未声明路径明确标为历史兼容/非监督，不会被误显示为客户监督。
- CSV 上传支持通过 multipart `label_evidence` 元数据作为批次默认值，并由后端 canonical importer 写入每一行；冲正替代版本不再丢弃显式标签证据。单条、批次和 CSV 的证据都会进入标签规范化载荷与哈希，旧标签和缺失元数据保持兼容。
- 灰度策略创建页增加 `require_customer_label_evidence` 发布门禁。开启后，成熟标签必须全部来自 `customer_system` 或 `customer_confirmed`；内部推导、合成、未知或缺失仍只能作为非监督/诊断证据。策略列表、监控门禁、监督评估、标签台账分别显示客户来源覆盖与未声明数量，不把 `evidence_level=supervised` 等同于客户确认。

验证：新增后端修正/CSV 标签证据回归，`tests/test_tenant_outcomes.py` 全部 `20 passed`（含客户来源门禁、冲正保留和 CSV 批次默认元数据）；相关后端专项 `30 passed`，后端全量 `1215 passed, 1 skipped, 1197 subtests passed`。前端新增 `TenantRolloutPanel.test.tsx` 3 项证据合同测试，前端全量 `160 passed / 43 files`，`npm run build`、`compileall` 与 `git diff --check` 通过。本阶段未新增数据库迁移；临时只读 SQLite schema gate 仍为 head `20261011_0123`、single head、difference 0。

本阶段没有真实客户系统、OIDC、PostgreSQL 或备份恢复环境，因此只证明本地 API 合同、哈希冻结和页面降级语义，不声称完成外部依赖验收。未提交或推送 Git，未删除下载目录资料。

本轮尝试通过本地浏览器做只读页面检查；沙箱内浏览器与提权启动的 Vite 进程网络隔离，页面返回连接拒绝，未把该次尝试记作视觉验收。页面布局与交互由前端全量测试和 production build 覆盖，后续在用户已运行的前端标签中可继续复核。

方向反思：标签来源合同只有在租户回流、监控快照和发布门禁中保持同源，才不会出现回放阶段谨慎、线上阶段却把“监督”泛化的断层。本阶段补的是证据链连续性和操作可用性，不是客户标签真实性或模型校准证明。下一阶段应继续围绕真实依赖验收自动化：为 OIDC、PostgreSQL、备份恢复和客户试点提供可摄取的签名证据包与明确阻断状态，并在发布检查中区分“本地合同通过”和“外部验收缺失”。

217恢复上下文：项目 `supplier-risk-agent-demo` 及所有累计用户改动/参考素材保留；不提交、不推送 Git，不清理下载目录。无数据库迁移，schema 仍应以临时隔离 SQLite 验证 head `20261011_0123`、单 head 和差异为 0；原演练业务库不存在时不能伪造旧计数。当前 goal 仍 active，真实客户标签、OIDC、PostgreSQL、备份恢复及客户试点 E2E 仍缺外部证据。

### 第218阶段：intake 批次交叉绑定与 preflight 受信签名闭环（2026-10-26）

- 审计客户证据摄取与发布前置链时发现两个可导致证据链漂移的缺口。`validate_intake_manifest` 原先只在调用者传入 `expected_release_batch_id` 时比较 envelope 批次；即使 manifest 自身声明了新批次并重新计算 `manifest_hash`，也没有强制每个 envelope provenance 与 manifest 批次一致。现在每个 accepted envelope 都同时核对外部期望批次（如有）和 manifest 自身的 `release_batch_id`，漂移会明确返回失败。
- `customer_pilot_preflight` 原先加载了 trust directory 并将其用于 readiness，但 `_intake_check` 没有把目录传给 intake 校验。现在 preflight 将同一目录传入 intake，目录显式配置时要求每个客户 envelope 具备可验证且在目录中受信的 Ed25519 签名；生产目标没有目录仍由独立 trust-directory 必选门禁阻断。`pilot_readiness.build_report` 也复用相同签名要求，避免摘要层和 preflight 层给出不同结论。
- 新增负例覆盖 manifest 批次被改写、配置受信目录但 envelope 未签名两类情况；未改变 hash-only 本地/试点兼容路径，也不为缺失外部证据推断通过。

验证：intake/preflight/readiness/release bundle 专项 `93 passed`；开发认证隔离环境下后端全量 `1217 passed, 1 skipped, 1197 subtests passed`（约152秒，另有既有依赖弃用警告）；`python -m compileall` 与 `git diff --check` 通过。第一次全量在未加载 README 要求的 `APP_ENV=development AUTH_MODE=dev` 环境下于收集阶段失败，原因是默认 OIDC 缺少外部 issuer/JWKS，随后按项目隔离命令重跑通过；该失败不被计为代码回归。没有新增数据库迁移，也未连接真实客户 OIDC、PostgreSQL 或备份环境。

方向反思：这一阶段把“发布批次”和“签名信任”从可选的调用上下文提升为 manifest、preflight、readiness 三层同源约束，减少客户证据被错批次复用或未签名混入的风险；它仍只证明静态证据包的完整性和来源声明，不证明 OIDC 浏览器黄金路径、生产 PostgreSQL、备份恢复或客户标签真实性已经发生。下一阶段应继续检查真实依赖 evidence envelope、execution receipt/chain、release bundle 的租户与版本交叉校验，并在 OperationsCenter 显示 `not_configured / incomplete / blocked / stale` 的可解释状态。

218恢复上下文：项目 `supplier-risk-agent-demo`、全部累计用户改动和下载目录参考资料保留；不提交、不推送 Git，不删除或移动素材。本阶段修改集中在 `scripts/intake_customer_evidence.py`、`scripts/customer_pilot_preflight.py`、`scripts/pilot_readiness.py` 及其负例测试；schema 仍为迁移 head `20261011_0123` 的既有基线，无新迁移。目标仍 active，下一阶段从 release bundle 的租户/批次/版本交叉绑定和运营状态投影继续，真实客户依赖证据仍待客户环境提供。

### 第219阶段：生产执行回执门禁与跨租户发布链一致性（2026-10-26）

- 审计 `scripts/verify_release_bundle.py` 发现 production 的 customer checks 虽然默认包含 OIDC、database、backup_restore 和 workspace_smoke，但只有调用者显式追加 `required_customer_checks` 时才要求 customer execution receipt/chain。现在 production bundle 默认必须提供 receipt 或 chain；既有 pilot 的可选兼容路径不变，production chain 若只提供历史链而无最新 receipt，原有 intake evidence binding 仍会继续阻断。
- bundle 未带外部 `expected_tenant_id` 的离线复核也不再放过 readiness、preflight、intake manifest 三者各自声明不同租户的组合。外部 API 调用传入期望租户时，原有逐 artifact 校验继续生效；离线场景至少先做三份声明的互相一致性检查，防止跨租户证据拼接后仍被摘要层接受。
- `backend/release_readiness.py` 的 OperationsCenter 投影对 production 缺少 customer execution chain 增加 `customer_execution_chain_not_configured` 失败分类，状态为 blocked，而不是仅因 readiness/preflight ready 就展示 release chain ready。该投影仍为只读建议，不执行回滚或客户探针。

验证：release bundle 与 release readiness 专项 `61 passed`；按 README 开发认证隔离环境运行后端全量 `1219 passed, 1 skipped, 1197 subtests passed`（约158秒，既有依赖弃用警告）；`python -m compileall` 与 `git diff --check` 通过。无数据库迁移、无真实客户环境连接、无 Git 提交或推送。生产缺少 trust directory、独立复核或 customer execution receipt/chain 的负例均保持阻断；没有把本地 intake envelope 当作客户真实执行回执。

方向反思：发布链的“静态证据完整”与“客户 runner 已在目标环境执行并回执”是两层不同事实，生产门禁必须同时要求。跨租户一致性也不能只依赖 API 传入的当前租户，离线 bundle 复核同样要防止声明漂移。本阶段没有补造 OIDC 浏览器、PostgreSQL、备份恢复或模型校准证据；下一阶段应继续补齐 release bundle 中 commit/migration/部署镜像版本的同源绑定，并让运营页明确展示本地 CI 通过与外部客户验收缺失的差异。

219恢复上下文：项目 `supplier-risk-agent-demo`、全部累计用户改动和下载目录资料保留；不提交、不推送 Git，不删除或移动文件。修改集中在 `scripts/verify_release_bundle.py`、`backend/release_readiness.py` 及 `tests/test_verify_release_bundle.py`、`tests/test_release_readiness.py`；schema 仍以既有迁移 head `20261011_0123` 为基线，无新迁移。当前 goal 仍 active，下一阶段优先审计 commit、migration head、image digest 与 readiness/preflight/customer execution receipt 的交叉绑定及运营状态可解释性。

### 第220阶段：部署身份与备份/运行时版本同源绑定（2026-10-26）

- 发现 release bundle 过去只验证各类 artifact 的 envelope/hash 和 readiness 状态，没有强制 production readiness/preflight 提供可解析的 `deployment_identity`（镜像 `sha256`、commit、migration head），也没有把这些值与 intake manifest commit、备份恢复 observation 或可选 runtime identity observation 比较。现在 production bundle 必须同时具备 readiness 与 preflight 的通过 identity check；两者三项值逐项一致，readiness 的 `expected_commit_sha`（如声明）和 intake manifest `commit_sha` 也必须一致。
- production 备份恢复 payload 的 `restore_observation.migration_head` 与 deployment identity migration head 不一致会阻断；如果提供运行时部署身份 envelope，其 image digest、commit、migration head 也必须与同一 identity 完全一致。预检报告的 deployment identity projection 现在保留这三项非敏感值，供离线 bundle 做同源比较，未包含探针响应、凭据或数据库连接信息。
- 运营手册补充了版本绑定规则。该逻辑不把可变镜像 tag、单文件 hash 或本地 CI 通过推断成客户运行时一致；没有真实 deployment identity/客户观察仍保持 `incomplete` 或 `blocked`。

验证：bundle、preflight、release readiness 相关专项 `86 passed`（其中 bundle 专项 28 passed）；代码变更后的后端全量 `1220 passed, 1 skipped, 1197 subtests passed`（约158秒，既有依赖弃用警告），`compileall` 与 `git diff --check` 通过。无数据库迁移、不连接真实客户 OIDC/PostgreSQL/备份环境、不提交或推送 Git。

方向反思：版本同源是证据驱动发布的关键边界——“每份文件没被改过”不等于它们描述同一镜像、同一代码和同一数据库结构。本阶段把版本交叉校验放在最终 bundle，而不是只依赖 preflight 自己声明；下一阶段继续核对 execution receipt/chain 是否能携带并绑定版本摘要，并完善 OperationsCenter 对版本缺失、漂移和过期的安全投影。

220恢复上下文：项目 `supplier-risk-agent-demo` 和全部累计用户改动/下载目录素材保留；不提交、不推送、不清理文件。修改集中在 `scripts/verify_release_bundle.py`、`scripts/customer_pilot_preflight.py` 及相关测试/运行手册；schema 仍为既有 head `20261011_0123`，无新迁移。goal 仍 active，下一阶段优先处理客户 execution receipt/chain 的版本摘要绑定及运营状态展示。

### 第221阶段：execution receipt/chain 部署版本摘要绑定与运营投影（2026-10-26）

- `customer-execution-receipt-v1` 新增可选的非敏感 `deployment_identity`：`image_digest` 必须为 `sha256:` 加 64 位小写十六进制，`commit_sha` 与 `migration_head` 使用受控 reference 格式。该对象自动进入 `receipt_hash`，已有签名正文通过 receipt hash 间接绑定；pilot 旧回执可省略，production 回执必须声明并可由 bundle 传入 readiness identity 做逐项交叉校验。
- `customer-execution-chain-v1` 保存链顶层和每个 attempt 的 deployment identity，校验所有 attempt 一致、最新 attempt 与链顶层一致，并将身份纳入新的 execution scope summary/hash。对没有该字段的历史 pilot chain 保留旧 scope summary 形状，不重写历史 hash；production 缺失、漂移或与 release identity 不一致会阻断。
- release bundle 与 reconciliation 复用同一 identity 合同，核对 customer receipt、chain、readiness/preflight 以及 bundle/reconciliation 摘要是否同源。运营中心只投影 commit、migration head 和截断后的镜像 digest，不返回凭据或客户 payload；缺失/漂移进入 `deployment_identity_missing` 或 `deployment_identity_mismatch`，不把本地静态证据解释为客户探针已执行。
- execution rehearsal 同样要求生产 chain 携带版本摘要，并检查双租户链的版本一致；runbook 与 receipt/chain 模板已说明版本摘要只是 hash/版本交叉证据，不等于真实 OIDC、PostgreSQL、备份恢复或运行时探针已完成。

验证：receipt、chain、bundle、reconciliation、rehearsal、release readiness 专项 `108 passed`；后端全量 `1226 passed, 1 skipped, 1197 subtests passed`（约151秒，既有依赖弃用警告）；前端 `npm run typecheck`、160 项测试与 production `npm run build` 通过；`python3 -m compileall -q backend scripts tests` 与 `git diff --check` 通过。无数据库迁移，schema 仍为既有 head `20261011_0123`；未连接真实客户 OIDC、PostgreSQL 或备份恢复环境，未提交或推送 Git。

方向反思：本阶段把“客户声明了某次执行”进一步收敛为“客户回执、链、发布准备和运行时版本必须描述同一部署”，并在运营页把版本缺失与漂移显式化，减少跨版本拼接证据的空间。版本摘要仍是客户 runner 的声明和 hash 绑定，不是平台对外部环境的事实创造；真实客户 runner、签名密钥、OIDC、PostgreSQL、备份恢复和标签验收仍需现场或受控 CI 证据。下一阶段应继续检查 release archive/custody/review/acceptance 是否全量携带并复核 deployment identity，同时把生产真实依赖验收纳入可重复的客户交付演练。

221恢复上下文：项目 `supplier-risk-agent-demo`、全部累计用户改动和下载目录素材保留；不提交、不推送、不删除或移动文件。修改集中在 `scripts/customer_execution_receipt.py`、`scripts/customer_execution_chain.py`、`scripts/verify_release_bundle.py`、`scripts/reconcile_release_evidence.py`、`scripts/verify_customer_rehearsal.py`、`backend/release_readiness.py`、运营中心类型/展示、execution 模板、runbook 与本进度文档；schema 仍为迁移 head `20261011_0123`，无新迁移。pilot 旧 receipt/chain 兼容路径保留，production 新合同已覆盖负例；goal 仍 active，下一阶段优先审计 archive/custody/review/acceptance 对部署版本摘要的完整绑定以及真实外部依赖验收自动化。

### 第222阶段：归档、保管、复核和客户验收统一绑定部署版本（2026-10-26）

- 新增 `scripts/deployment_identity.py`，复用 execution receipt 的三字段规范化合同，统一提取 readiness/preflight、bundle、runtime observation 和各类交付回执的非敏感版本摘要。`verify_release_bundle` 保留原提取函数导入兼容入口，新增 `artifacts.deployment_identity`；最终 bundle gate 与 reconciliation 直接比较 readiness 和 bundle 的版本，不只依赖文件 hash。
- archive 与独立 review receipt 自动继承 readiness 的通过身份；custody 从实际收到的文件提取身份并核对所有声明，核验时重新读取当前文件，防止重新计算文件及 manifest hash 后把另一版本混入。production 必须携带有效身份；旧 pilot 不声明身份时仍保持原产物形状及历史 hash，不会被验证器原地改写。
- 客户 acceptance 新增 `deployment_identity`，生产生成/验证均要求有效值；CLI 从 `--artifact readiness/bundle-verification/release-archive` 等已声明身份的文件自动提取并比较，或通过 `--deployment-identity` 读取仅含三项值的 JSON。`--verify` 的同一参数作为独立期望身份。最终发布 gate、reconciliation 和运营投影再与当前 readiness 比较，显式传入的身份不能替代跨文件复核。
- OperationsCenter 的保管清单、当前归档和验收记录按同一 readiness 身份判定漂移，发布链输出版本失败码，页面展示保管/归档的具体失败原因。历史归档仍按自身生产合同检查，不与当前部署比较，避免错误拒绝旧版本回滚引用。手册和客户验收模板同步说明用途、生产要求及真实执行边界。

验证：新增 `tests/test_delivery_deployment_identity.py` 的 29 项合成合同测试，覆盖五类产物三字段漂移且重算 hash、生产缺失、构建器拒绝、旧 pilot 形状/hash 兼容、custody 重读源文件、CLI 生成/核验和运营投影不泄露 payload/路径。相关专项共 `164 passed`；后端全量 `1255 passed, 1 skipped, 1197 subtests passed`（153.23 秒，既有依赖弃用警告）；前端 `160 passed / 43 files` 与包含 TypeScript 检查的 production build 通过。`python3 -m compileall -q backend scripts rating tests` 与 `git diff --check` 通过；只读 `alembic heads` 为唯一 `20261011_0123 (head)`，无新迁移。本轮没有连接真实客户 OIDC、PostgreSQL 或备份恢复环境，没有 Git 提交/推送。

方向反思：这一阶段闭合的是从执行到交付的同版本约束，服务于客户拿到文件后可重复复核和试点可用性；它不验证客户 runner 的真实执行，也不证明模型校准。继续增加静态状态或文件类型不足以完成市场化交付，下一阶段223应优先审计并打通客户受控 CI 的实际执行与证据回传路径：现有 rehearsal fixture 仅生成明确禁止发布的准备模板，workflow 提供探针和既有证据输入，仍需核对执行器输出、签名、OIDC/备份结果摄取、失败退出码与下载后重验的可运行衔接。保留缺配置/未执行阻断，不能从本地合成测试推断客户已验收。

222恢复上下文：用户最新询问下载目录文件时只做了只读核对；截图临时文件已不存在，未将猜测的截图内容当作事实，未删除/移动任何素材。随后按持续目标恢复第222阶段，全部累计用户改动/未跟踪文件保留，不用子代理、不提交或推送。主要新增共享部署合同及交付合同专项测试，修改 bundle/gate/archive/custody/review/acceptance/reconciliation、运营投影与页面、验收模板及 runbook。此前临时 SQLite `/private/tmp/fengkong-schema-216.db` 已不存在，本轮未伪造差异为0或历史业务计数；迁移仅核对代码单 head。未启动/重启本地业务服务、未做浏览器视觉验收。当前 goal 仍 active，真实客户 runner、受信签名密钥、OIDC 浏览器黄金路径、PostgreSQL、备份恢复及客户试点 E2E 仍缺外部实证；下一阶段优先真实依赖验收自动化和证据回传路径，而非继续扩张治理文件。

### 第223阶段：客户受控命令执行与 OIDC/备份证据摄取衔接（2026-10-26）

- 审计发现现有 intake、preflight、rehearsal fixture 和发布 workflow 能验证既有文件，但缺少统一入口执行客户测试命令并摄取其本次输出。新增 `scripts.customer_evidence_runner`：配置固定 target、tenant、batch、execution、commit 和部署身份；以 `argv` 数组依序执行客户 OIDC、workspace、backup adapter，无 shell、无默认成功实现，每条命令使用全新工作目录及输出文件。pilot 允许省略可选 backup；production 要求三项、部署身份和执行前通过受信签名配置校验。
- 任一命令启动失败、超时、非零退出、缺失/超大/符号链接/无效输出、错误租户、OIDC 执行编号不一致、workspace 观察时间异常或备份迁移版本漂移，立即阻断并停止后续命令。成功退出仍须通过原有结构化证据校验，不会由 runner 自动补写 passed。失败仅交付脱敏 `runner-summary.json`，不留下部分通过的 envelope；重试保留原目录，使用新执行编号和新目录。
- 完成后投影原合同必需字段、调用原 intake 封套/签名，再验证 manifest、签名信任、commit、tenant、batch、backup migration 与交付安全字段。stdout/stderr、命令参数、截图和额外业务响应不进入交付；签名私钥不传给 adapter 子进程。输出为可直接交给现有 readiness/preflight 的 `evidence/` 和排障摘要。摘要恒为 `release_authorized=false`，不是新的生产证据类型，也不生成客户 execution receipt 或生产批准。
- 新增 `scripts.customer_workspace_adapter`，从 runner 上下文和客户受限环境变量直接调用已有 HTTPS/OIDC/PostgreSQL 工作台只读 probe；OIDC 浏览器套件与备份/恢复命令仍由客户提供。配置模板的占位值不可直接运行，runbook 3.0 说明适配器输入输出、解释器/PYTHONPATH、签名、退出码、重试、后续数据库探针/回执/门禁衔接。平台默认 GitHub workflow 未改成自动执行客户命令或恢复数据库。

验证结果：新增 runner 31项与 workspace adapter 4项测试；使用真实本地子进程和显式合成 payload 验证执行/超时/退出/摄取/签名/漂移/原目录保留，workspace 网络调用由测试替身验证参数，未连接客户环境。相关专项 `91 passed`；首轮后端全量 `1290 passed, 1 skipped, 1197 subtests passed`（153.56秒）。收尾进一步限制额外响应字段的投影后，专项再次 `91 passed`，最终代码全量 `1290 passed, 1 skipped, 1197 subtests passed`（154.01秒，session37353 exit0，既有依赖弃用警告）。compileall、git diff检查、配置模板JSON语法和CLI --help通过。无前端修改，未重跑前端；第222阶段前端160项与 production build 是最近验证，不将其描述为本阶段新增验证。只读 `alembic heads` 仍唯一 `20261011_0123`，无新迁移。

方向反思：本阶段把客户现有测试工具接到真实可运行的本地/客户 CI 入口，而不是继续增加静态门禁文件；“命令完成并输出有效证据”仍不等于“客户 OIDC、备份或模型业务已由平台验收”。真实套件、身份系统、恢复目标和签名密钥仍需客户提供；保持原数据库探针、执行回执、独立复核、版本绑定和下载后对账，不因 runner 成功就放行。下一阶段224优先检查这一入口与客户 CI 工件交接、同批 readiness/preflight 和失败重试回执的衔接，验证能否无需把客户证据提交到源码仓库完成交付；避免把新 runner 摘要升级成重复的治理证据。

223恢复上下文：项目及全部累计用户资料/未跟踪文件保留，不提交、不推送、不删除或移动下载目录素材，不用子代理。新增 runner/workspace adapter、对应35项测试和配置模板，修改 README/runbook/本进度文档；未新增依赖或迁移、未启动业务服务、未做浏览器验收。真实 OIDC/备份/工作台网络及PostgreSQL没有在本环境运行，只运行了本地合成子进程测试；当前 goal 仍 active。最终代码全量 pytest session `37353` 已exit0，当前验证完成，不必重复。只读检查确认 `.github/workflows/platform-quality.yml` 的客户证据输入仍主要是仓库相对路径；现有 download-artifact 步骤只获取同次平台CI产物，没有客户runner run-id/artifact回传入口。第224阶段应优先解决客户CI工件接收和同批验证，避免要求把客户证据提交源码仓库；继续保留签名、版本、独立复核和最终门禁，不把runner摘要当作执行回执或客户批准。

### 第224阶段：客户 CI 固定工件接收与发布工作流接入（2026-10-26）

- 新增 `scripts.receive_customer_artifact`，以独立批准的 repository/workflow ID、固定 run/attempt/artifact ID、工件名和 ZIP SHA-256 接收客户 CI 材料。核对来源成功状态、workflow_dispatch 事件、非 fork repository、40位 commit、当前 attempt 创建时段和时效；API digest、请求 digest 与实际下载字节必须一致。默认仅连接 GitHub.com；下载跳转仅允许受限 HTTPS blob 主机，GitHub 令牌不传给 blob，不打印响应正文或签名 URL。
- 安全解包只允许固定 envelope/manifest 和少量既有交付文件，拒绝目录穿越、重复项、符号链接、非普通文件、加密或损坏 ZIP、过大压缩包/文件和未知条目。先在临时目录复核签名信任、独立目录 hash、commit、tenant、batch、时效及备份 migration，再交付到全新目录，不覆盖源码或既有证据、不重新封套或改签。可选 receipt/chain/custody/rehearsal/acceptance 仅原字节运输，仍须原 assembly/reconciliation/gate 验证；接收摘要恒为 release_authorized=false、delivery_contracts_verified=false。
- Platform Quality 使用 repository variables `CUSTOMER_EVIDENCE_ARTIFACT_REQUEST` 和 `CUSTOMER_EVIDENCE_WORKFLOW_ID` 配置来源。readiness 固定通过验证的请求和工作流 ID，最终发布 job 复用此快照，重新下载同一不可变工件并重验；两个 job 只增加 actions:read。发布批次取客户执行前分配的批次，所有内部 CI envelope/readiness/preflight/reconciliation 使用同一值，不再把客户旧签名批次改成后生成的平台 run id。原路径模式保留；禁止工件模式与旧客户路径混用。通过验证的原材料与脱敏摘要留存为 customer-evidence-reception artifact。
- 手工发布输入从34个顶层选项收敛为10个常用项，其他25项迁入 `release_options` JSON；新增 `scripts.release_workflow_options` 校验白名单、布尔/字符串类型及相对路径。未知/错误配置先阻断，always 诊断步骤也要求该校验成功，避免失败后插值未校验的布尔字段。原 workflow-dispatch API 调用须迁移，高级字段名保持不变；README、runbook 3.0.1 和两个配置模板同步说明。实际 GitHub 服务未在本地执行，YAML/表达式上下文的本地检查不等于远程验收。
- 测试发现并修复共享 intake 缺口：验证签名后还须重算实际 payload 摘要，并与封套及 entry 声明比较；同时核对 envelope 版本与封套自身时效，防止重算外层 manifest/ZIP 后修改内容或刷新旧证据。交付安全扫描修复合法 Ed25519 base64 以 / 开头被误判为绝对路径的问题，仅豁免规范编码且固定32/64字节的公钥/签名字段，真实绝对路径及敏感键仍阻断。

验证：本阶段新增真实 ZIP + 合成受信 envelope、mock GitHub HTTP/重定向、配置白名单和共享 intake 负例；没有访问 GitHub 网络或客户私网。初轮相关专项192项通过、后端全量1372 passed / 1 skipped / 1197 subtests passed（153.94秒，session32718 exit0）。收尾补充损坏 deflate、HTTP 超长/截断响应的安全异常处理及负例后，最终相关专项195 passed（session46312 exit0）；最终后端全量1375 passed / 1 skipped / 1197 subtests passed（155.04秒，session73012 exit0；143条既有依赖弃用警告）。YAML解析、10项顶层输入检查、38段 shell 的 bash -n、模板JSON解析、CLI --help、compileall 和 git diff --check 已通过。只读 alembic heads 仍唯一20261011_0123，无新增依赖或迁移，无前端修改，未把上一阶段前端测试当作本阶段验证。

方向反思：该阶段减少客户交付对源码仓库的依赖，补的是实际工件运输和同批交接，并未新增业务门禁类型。当前自动入口限定同仓库、已批准的手动来源工作流；实际 OIDC 浏览器套件、客户 PostgreSQL、备份恢复、客户标签和独立复核仍需外部环境。下一阶段应优先把客户首次接入的配置准备、真实运行、失败定位及人工复核后的材料交接串成可执行演练，审查跨阶段人工材料的时序依赖，避免继续扩张孤立治理文件，也不能把测试替身或本地通过当作生产批准。

224恢复上下文：主项目仍为 supplier-risk-agent-demo，全部历史改动/未跟踪文件及下载素材保留；不提交、不推送、不删除/移动文件，不用子代理。新增 receive_customer_artifact/release_workflow_options、对应测试及两个模板，修改 workflow、共享 intake、交付安全扫描和文档；接收目录 _customer-evidence 已加入忽略规则。未创建远程工作流/变量、未启动业务服务、未做浏览器验收，真实外部证据仍缺。goal 保持 active；本阶段最终后端 pytest session73012 已exit0（1375 passed / 1 skipped / 1197 subtests passed），收尾相关专项session46312也已exit0（195 passed）；当前没有待轮询测试。compileall、diff检查与最终YAML/38段shell语法检查通过，迁移仍唯一20261011_0123；不必无新修改重复全量。下一阶段225优先真实客户首次接入演练与人工复核材料的跨阶段时序衔接，避免重复静态治理扩张；实际外部运行仍须受控来源、真实执行与独立复核，不可从本地通过推断。

### 第225阶段：人工复核准备模式与固定材料交接（2026-10-26）

- 审计确认实际时序断点：production preflight 原先要求先有独立复核回执，但复核人需要查看本轮刚生成的探针/运行时材料；如果重跑整条 CI 补回执，readiness 的时间和 hash 会改变，原复核对象失效。新增 preflight `--prepare-review`，依旧运行全部配置检查及所请求只读探针，只将独立复核设为明确 pending。报告保持 incomplete / review_preparation / release_authorized=false，只有复核这一项待办时 strict 模式才成功退出；正常 preflight 的默认行为及最终 bundle 必须 ready 的要求保留。
- 新增 `scripts.customer_review_handoff`，将已验证 readiness、签名准备版 preflight、受信 intake envelope、公开信任目录便利副本及可选现有交付文件按原字节复制到全新目录，并固定 SHA-256。下载后 `--verify` 强制独立提供 handoff hash、公钥目录 hash、target、tenant、batch 和40位commit，重新核对文件集合/内容、当前时效、preflight签名、readiness及intake；拒绝文件/目录替换、重算包内hash、额外目录/文件和符号链接。该目录是运输快照，release_authorized=false / delivery_contracts_verified=false，不生成或替代独立审批、执行回执及最终门禁。
- 工作流高级选项新增 `prepare_customer_review`，配置校验拒绝准备模式同时提供 review receipt。客户环境 job 在该模式显示 Prepare Customer Review (No Release)，先完成 preflight/runtime capture，再导出并上传 customer-review-handoff；准备模式跳过最终 assembly/reconciliation/gate。默认发布路径继续执行原合同；顶层输入仍10个，高级项从25增加到26。下载后在受控终端先验证固定包，再由真实复核人产生目录外回执，使用同一份 readiness/intake 重新执行正常 live preflight，最终报告写到目录外并交给现有 assembly/gate。没有自动批准或篡改准备报告的续跑路径。
- 复查真实 CI 参数传递时发现内部 CI envelope 未显式带发布租户，而 readiness 会要求同一租户。五个 CI 封套步骤现在各自注入 EVIDENCE_TENANT_ID，避免污染后端回归等无关步骤；evidence_envelope CLI 将空环境值规范为未配置，普通 push/PR 的无租户检查仍可运行。没有放宽客户 envelope 的租户要求。
- README、runbook 3.2.1 和高级选项模板同步更新，说明独立 hash 来源、两阶段顺序、真实复核决定、冻结目录外保存最终文件、同批最终探针及 custody 重建。明确本阶段是下载后继续原 CLI 的交付路径，尚未提供人工回执上传后自动续跑原 GitHub job；production 执行证明、双租户联演、SLA、客户验收和时效仍由原门禁阻断。

验证：新增25项 handoff/准备模式/CLI合成合同测试，以及配置冲突负例；使用真实临时文件和 Ed25519 签名，数据库/OIDC网络探针明确使用测试替身。覆盖生产准备报告即使有批准回执也不能通过bundle，以及 pilot 完整“准备→下载后核验→独立复核→重新调用探针入口→正常preflight→bundle通过”的同一readiness字节路径。初轮专项108 passed；补齐CI租户传递后最终专项110 passed（session57277 exit0）。初轮全量1399 passed / 1 skipped / 1197 subtests passed（154.69秒，session54470 exit0）；最终代码全量1401 passed / 1 skipped / 1197 subtests passed（153.60秒，session44808 exit0，143条既有依赖弃用警告）。CLI --help、compileall、git diff --check、YAML解析、10项输入和39段shell的bash -n通过；只读alembic heads唯一20261011_0123，无新依赖或迁移，无前端改动。未执行真实GitHub Actions、客户OIDC/PostgreSQL/备份恢复或浏览器验收。

方向反思：本阶段解决的是“生成真实检查材料后如何让人复核并继续同一发布批次”的可用性断点，避免复核回执与新报告相互追赶；没有增加新的发布批准类型。准备/运输成功和生产合同验收继续区分，完整正例只证明本地合成 pilot 流程可连通，不证明 production 外部执行或客户批准。下一阶段226优先审查保留固定readiness和批次后，独立复核材料从受控来源回传到CI的自动续办入口；也要核对production的后置验收/custody与最终preflight时序，减少手工拼路径，不继续无边界扩张静态治理文件。

225恢复上下文：项目及所有历史修改、未跟踪资料和下载素材保留；不提交、不推送、不删除/移动文件，不用子代理。本阶段新增customer_review_handoff及测试，修改customer_pilot_preflight、release_workflow_options、evidence_envelope、workflow、高级选项模板、README/runbook及本进度文档，冻结目录加入忽略规则。未创建外部工作流/变量，未启动业务服务，真实外部验收仍缺，goal保持active。最终后端pytest session44808已exit0，1401 passed / 1 skipped / 1197 subtests passed；专项session57277已exit0，110通过。当前无待轮询测试；最终YAML/39段shell语法、compileall、diff检查通过，迁移仍唯一20261011_0123，无新修改不必重复全量。后续恢复请先核对最终测试记录，不重复已完成的阶段；自动CI续办仍是下一阶段工作，不将本阶段的本地CLI交接说成已支持远程续跑。

### 第226阶段：固定交接材料与独立复核回传后的 CI 续办（2026-10-26）

- 新增 `scripts.resume_customer_release` 及独立 `.github/workflows/customer-release-resume.yml`，不重新运行 Platform Quality，不刷新 readiness 或改写原租户/批次。复用 GitHub.com 固定来源接收的网络边界；共享 `fetch_pinned_archive` 与固定文件安全解包，分别验证 handoff / reviewer 的成功手动来源、同仓库、同commit、run/attempt/artifact ID/name、ZIP digest 和时效。两个批准 workflow ID 必须不同，由独立 repository vars 配置，复核包不能覆盖冻结文件；输入验证失败不留下发布目录，也不调用客户探针。
- 新入口要求回执同时绑定原 readiness、独立 handoff hash、accepted intake envelope hash 及实际提供的 runtime/执行回执/链/联演/SLA/客户验收文件。`release_review_receipt` 新增可选 `handoff_hash` 与 CLI 参数；普通旧合同保持兼容，CI续办强制提供。回执仍是原 hash-only 人工合同，其来源依靠受保护独立工作流及固定工件，不声称新增了复核人数字签名身份，也不自动生成批准。
- 受控输入通过后重新调用 PostgreSQL、OIDC metadata、runtime identity 三个真实只读探针入口，生成目录外新的签名正常 preflight，再串联原 assembly/bundle/archive、reconciliation 和 final gate。保留旧 runtime 文件供已批准回执绑定，同时实际 runtime 探针重新执行；签名执行 scope 中的追加检查传入最终 bundle，不降回默认最低检查。准备 preflight 和旧 custody 原字节保留，绑定准备版 preflight 的清单会阻断，不自动改写或丢弃。
- reviewer 包只允许固定回执、可选后到客户验收及既有事件日志；后到验收必须由真实客户确认、只声明已存在的冻结 readiness，并被独立回执绑定，不伪称验收未来才生成的 bundle/archive。production 仍要求原执行证明及 accepted 客户验收；要求验收最终文件或重建 custody 的客户继续使用原最终交付流程。工作流9项输入、只读 contents/actions 权限、显式 customer-release environment、可配置私网 runner；管理员仍需实际配置环境审核人及分支限制，配置文件本身不等于保护已生效。
- 完整生产合成用例发现原对账缺少 runtime observation 输入，导致归档含 runtime 时必然失败。为 `reconcile_release_evidence` 增加 runtime 参数、bundle/archive/custody/review hash 对账及签名/时效/租户/版本复验；Platform Quality 对账同步传入实际 runtime 文件。共用 `verify_runtime_observation` 避免续办与对账各自实现验证。最终 gate 的可调用入口接受 argv/now，并把同一时钟和 max-age 传给复核验证，默认 CLI 行为不变。
- 诊断安全扫描通过才允许上传材料，探针/门禁失败可保留安全诊断，含敏感字段则禁止上传。摘要显式区分 release_ready、release_authorized=false 和 deployment_performed=false；技术门禁通过不代表执行部署。README、runbook 3.2.2、runtime 对账说明和忽略规则已同步，未新增依赖、数据库迁移或前端修改。

验证：新增38项续办合同测试，本地使用实际 ZIP、临时文件、Ed25519 签名和明确的 GitHub/客户网络测试替身，覆盖 pilot 完整续办、production 完整已有合同及客户验收、来源/版本/批次/回执漂移、拒绝审批、追加scope、旧custody、runtime漏传/改写/未签名、敏感诊断阻止上传、CLI脱敏等。初轮全量1433 passed / 1 skipped / 1197 subtests passed（155.07秒，session96677 exit0）；收尾增加回执完整绑定、追加scope与上传阻断后专项177 passed（session24416 exit0）。最终代码全量1439 passed / 1 skipped / 1197 subtests passed（154.24秒，session44333 exit0，143条既有依赖弃用警告）。两份工作流YAML解析、原10/新9输入、39+2段shell bash -n、只读权限与上传guard检查、CLI help、compileall、git diff --check通过。alembic heads唯一20261011_0123。未访问GitHub或客户网络，未执行真实Actions、OIDC浏览器、PostgreSQL/备份验收或部署。

方向反思：本阶段把已存在的复核、真实探针和最终门禁串成可执行续办流程，补的是交付可用性和一次真实接口断点，没有新增审批类型。完整生产正例只验证本地合成合同可连接，不证明客户依赖、业务表现或人工批准真实发生。平台面向指标/评分卡/规则的业务目标保持不变；后续应优先推动真实客户首接入演练、环境保护核查和失败定位，减少手工配置/工件拼接，避免继续增加孤立治理文件。缺少外部配置时应列明实际缺项，不生成假的执行结果或客户验收。

226恢复上下文：全部历史用户修改、未跟踪资料及下载素材保留；不提交、不推送，不移动/删除用户文件，不用子代理。新建resume脚本/测试/工作流，修改receiver共享运输、review receipt、runtime验证、reconciliation、gate及文档，输出目录已忽略。主项目仍supplier-risk-agent-demo，工作区根.github为真实工作流目录。最终pytest session44333已exit0（1439 passed / 1 skipped / 1197 subtests passed）；专项session24416已exit0（177 passed），无运行中测试，不必无新修改重复全量。YAML/41段shell、compileall、diff检查和唯一迁移head通过，无依赖/迁移/前端改动。真实GitHub Actions、私网探针及客户独立审批仍未运行或配置，goal保持active；第227阶段优先实际首次接入演练与失败定位，外部配置不足则明确缺项，不继续无边界新增治理合同。用户截图临时文件已失效，已说明无法逐一识别，等待重发；确认项目位于Downloads/ai coding/fengkong，不自行整理下载素材。

### 第227阶段：客户首次接入离线配置检查与脱敏排障（2026-10-26）

- 审查当前实际输入，工作区仅发现 runner 配置模板，没有可直接运行的客户适配配置。沿用现有 `customer_evidence_runner`，新增 `--check-config`，汇总配置字段、目标必需 adapter、常见解释器/脚本路径、签名和独立信任目录的全部缺项并给出固定修复建议。配置与签名校验由检查模式和原执行模式共用，避免检查通过后按另一套规则执行；正常执行仍要求全新输出目录、失败即停、真实退出码与有效 payload，生产签名门槛保持。
- 检查模式不创建证据/输出目录、不启动适配命令、不连接客户环境、不导入客户模块。内置 workspace 命令额外检查绝对 PYTHONPATH 中的模块文件、非本机 HTTPS /api/v1 地址和受限令牌是否存在；不执行其他解释器以试探依赖，也不声称可静态证明自定义工具/业务参数正确。`configured` 仅表示对应本机配置检查通过；固定 purpose=runner_configuration_diagnostic、adapters_executed=false、external_checks_performed=false、release_authorized=false，不能作为 intake 或 release evidence。pilot 原本地无签名兼容性保留，跨CI运输的强签名、独立锚点和40位commit仍由原接收门禁要求。
- 原执行摘要对启动失败、超时、非零退出、payload格式/大小/租户/执行ID/版本/时效及摄取失败增加固定 action；不复制命令或日志。workspace 非零退出若输出同租户、同目标的失败 JSON，只投影已有固定检查名的 failed/not_run 和预置修复建议；拒绝符号链接、过大、错误scope/schema和未知状态，不复制 reason、异常、原始响应、敏感字段及未知检查名。诊断不提升状态、不重试恢复，后续 backup 仍不运行。
- 实际在本地调用新 CLI 对仓库当前模板做离线检查，exit2/blocked，识别13项配置缺口：tenant、batch、execution、commit、deployment identity、签名材料、公钥目录、独立hash、OIDC脚本、workspace模块路径/endpoint/令牌、backup脚本。adapters_executed=false、external_checks_performed=false，项目顶层新增路径为0。该结果只说明当前模板/当前注入环境不足，不能推断客户其他系统不存在配置；未访问客户网络或GitHub，未执行真实OIDC/备份恢复或生产验收。
- README、runbook 3.0 补充先检查后执行、退出码、脱敏排障与 configured 的边界；没有新增发布证据类型、治理审批或独立门禁。未新增依赖、数据库迁移、前端修改或工作流修改。

验证：新增35项诊断/失败投影/实际合成子进程测试，覆盖禁止网络/适配执行、汇总多项错误、恶意字段不回显、不同配置形状、临时工作目录路径、内置workspace依赖、签名/信任缺项、同批失败投影以及诊断不能冒充实际执行证据。相关 runner/workspace/receiver/resume 专项172 passed（session25316 exit0，3.20秒）。最终代码后端全量1474 passed / 1 skipped / 1197 subtests passed（154.75秒，session28881 exit0，143条既有依赖弃用警告）。CLI实际模板检查/help、compileall、git diff --check通过；只读alembic heads仍唯一20261011_0123。没有把合成子进程或静态配置通过当作外部验收。

方向反思：本阶段减少客户拿到大量配置却无法定位首个接入错误的障碍，同时保持凭据和业务响应不进入交付材料；这是对现有执行入口的可用性改进，不继续扩张证据目录和审批类型。真实客户执行仍缺适配程序、批准环境、身份与连接信息，当前实际完成的是离线检查与合成回归。下一阶段228应优先把客户批准代码、来源CI工作流和现有runner/工件上传串为可直接采用的执行入口，减少客户手工搭建；不得提供默认成功OIDC/备份程序，任何外部运行和恢复都需客户受控环境的真实执行与批准。

227恢复上下文：保留全部历史用户改动、未跟踪文件及下载素材，不提交/推送、不移动/删除用户文件，不用子代理。仅修改现有customer_evidence_runner及README/runbook/进度记录，新建tests/test_customer_runner_setup.py；无依赖/迁移/前端/工作流修改。专项session25316已exit0，172通过；最终全量session28881已exit0，1474 passed / 1 skipped / 1197 subtests passed，当前没有待轮询测试，不必无新修改重复全量。CLI/help/compileall/diff检查通过，迁移仍唯一20261011_0123。实际本地模板检查13项缺口，没有客户网络/恢复/Actions运行，没有新证据目录。第228阶段优先受控客户来源CI执行入口，沿用已完成runner、固定工件接收和独立复核续办；不能新增默认成功适配程序或把静态诊断当执行回执。goal保持active，不把第227代码完成等同于真实试点已完成。

### 第228阶段：可手动采用的客户证据来源 CI（2026-10-26）

- 新增工作区根 `.github/workflows/customer-evidence.yml` 及 `scripts.customer_evidence_ci`，串联既有离线配置检查、真实适配 runner、签名 intake 和固定工件上传。仅支持 GitHub.com 同仓库手动触发，固定 checkout 的 github.sha，contents 只读且不保留 checkout 凭据；受 `customer-evidence` environment 约束，管理员仍须实际设置审核人与允许的分支/标签。可配置客户私网 runner，不自动安装客户 OIDC/备份工具，不从下载材料执行代码。
- 表单5项：目标、租户、预分配批次、check/execute、备份授权。默认 check 仅检查，不运行 adapter 或上传证据；选择 execute 才调用原 runner。只要配置包含 backup（包括 pilot 可选项），必须明确授权，否则在运行任何 adapter 前阻断；每租户串行且不取消正在执行的任务。客户仍须确认隔离恢复目标及跨租户共享目标的锁，checkbox 本身不证明隔离已经生效。
- 客户配置和公钥目录使用受控 checkout 中的仓库相对普通文件，拒绝目录越界、符号链接及超大输入。配置目标、租户和批次必须与表单完全一致。CI 专用字面量 workflow-commit / workflow-execution 仅在内存中绑定本次40位源码 SHA 和 gha-run-attempt 执行编号，部署声明 commit 同步受约束；具体旧值不匹配即拒绝，原配置文件不改写，避免配置内嵌自身 commit 的循环依赖。部署声明不是实际部署观测，仍由原 runtime/preflight 门禁核验。
- pilot 与 production 的跨CI来源都强制私钥/key ID、受信公钥目录和独立目录 hash；执行结束再强制复验 intake 的签名、scope、备份迁移以及固定上传文件集合。上传目录仅包含 runner-summary、manifest 和本次 adapter 对应的既有 envelope；无部分失败证据、原始 payload、日志、配置或信任目录。未知文件、符号链接、敏感字段和超大输出阻止上传；安全通过才上传固定 customer-evidence 工件，保留7天。失败摘要只留在客户 runner，不新增诊断工件类型。
- 上传完成后从 actions/upload-artifact 的真实 artifact-id / artifact-digest 生成既有 customer-artifact-request-v1 候选请求，在 Job Summary 输出，不改写已上传目录。固定 source_run_success_verified=false、release_authorized=false；只有来源工作流全部成功结束后，发布负责人独立批准其 workflow 数字 ID，现有 receiver 才核对来源/成功状态/版本/API digest/实际 ZIP。不会自动设置 repository vars、触发平台发布或生成执行回执/审批；production 原签名执行证明及客户验收要求保持。
- README、runbook 3.0.2、忽略规则与阶段记录同步。未新增依赖、迁移、前端修改或发布证据合同。实际本地调用 CI CLI，因无 GitHub 手动上下文返回 exit2/manual_workflow_required，safe_for_upload=false；未运行客户 adapter、网络探针或创建证据目录。

验证：新增44项合同测试，使用真实合成子进程、Ed25519 签名、ZIP及明确的 GitHub API 替身，覆盖 pilot/production 完整运行→实际上传请求字段→原接收器、来源未结束拒收、只检查不执行、错误来源/版本/租户/批次、pilot强签名/错误锚点/撤销密钥、恢复未授权、已有目录保留、失败即停、上传前证据/文件集合/敏感字段篡改和候选请求边界。初轮专项曾发现两处测试 fixture/预期错误（production workspace仍为pilot合同、receiver成功状态应为received），已修正；前40项及相关 runner/receiver 专项170 passed（session58661 exit0，3.09秒），补充4项后最终全量1518 passed / 1 skipped / 1197 subtests passed（session76258 exit0，154.17秒，143条既有依赖弃用警告）。新workflow YAML解析、5输入、只读权限与3段shell bash -n、CLI/help、compileall、git diff --check通过；迁移head仍唯一20261011_0123。没有真实 GitHub Actions、客户网络、OIDC登录、备份恢复或外部批准结果。

方向反思：本阶段补齐客户首次执行的实际入口，复用既有合同，降低手工上传/拼接成本，符合真实依赖验收与试点可用性的当前目标。合成链路通过仍不能证明业务模型效果、客户环境可达或试点完成。接下来优先取得真实客户批准配置，执行首次check及失败定位，再在批准环境进行真实演练；缺少外部配置时应明确缺项，避免继续扩张孤立审批/治理模板。指标、评分卡、规则与授信业务仍是产品主线，发布基础设施应服务一次真实试点落地。

228恢复上下文：保存全部历史脏工作树与下载素材；不提交、不推送、不移动/删除用户文件，不用子代理。新建customer_evidence_ci脚本、44项测试、根.github/workflows/customer-evidence.yml；修改README、runbook、.gitignore和本记录。无依赖/迁移/前端改动。最终全量session76258已exit0（1518 passed / 1 skipped / 1197 subtests passed），专项session58661已exit0（170 passed，随后补充4项已由全量覆盖），无运行中测试，不必无新修改重跑全量。新workflow尚未在Actions执行，环境保护、私网runner、客户配置/工具/密钥/信任锚仍需真实准备；goal保持active。下一阶段229优先实际来源配置首接入和差距核对，不伪造执行/审批，不无边界新增治理合同。用户问下载目录文件，截图7eda3703临时路径也已失效，已告知重发截图或文件名；仅确认本项目位于Downloads/ai coding/fengkong，未整理下载目录。

### 第229阶段：客户来源配置的实际版本绑定与首次接入差距核对（2026-10-26）

- 复核第228阶段发现真实断点：虽然来源 workflow 固定 checkout SHA，runner 原先只检查配置/目录的位置与普通文件属性，没有核对内容确实属于该版本。自托管 runner 的残留、未跟踪文件或执行前改动可能因此进入适配配置。本阶段在现有 customer_evidence_ci 内补充 Git 仓库根目录与 HEAD 核对，并读取所选 commit 的普通 blob 元数据，对配置/公钥目录原始字节计算 Git blob ID 后逐一比较。拒绝未纳入该版本的文件、仅暂存的改动、内容漂移和原tree中的符号链接；不要求整个用户工作树干净，不修改无关文件。
- Git只运行有10秒超时的本地 rev-parse / ls-tree，无 fetch、checkout、add、reset、源码提交或远程动作；使用字面量路径，禁用replace对象，隔离Git环境重定向/全局及系统配置。Git子进程只接收必要系统环境，不接收签名私钥、客户凭据或GitHub token。Git blob SHA-1仅对应GitHub当前40位对象格式下的源码一致性，不替代独立SHA-256信任锚或Ed25519签名。
- 配置以核对后的内存快照执行，不重新读取后续改动的命令配置；公钥目录在既有配置检查后再次核对。固定来源错误码及修复方法写入runbook 3.0.2，异常不回显Gitstderr、路径或文件内容。该核对不能证明环境审批已生效，也不覆盖仓库外客户工具的来源审查；既有实际适配、签名、租户/批次、固定上传及最终发布门禁均继续执行。
- 实际扫描本地JSON合同，仅发现runner配置与公钥目录两份模板，未发现可执行客户实例。只读核对当前HEAD与模板内容，runner模板返回 controlled_file_not_in_commit（当前模板未纳入本地HEAD）；仅检查当前进程的7个明确配置键是否存在，配置路径、公钥目录路径/独立hash、签名key ID/私钥、workspace地址/令牌均未注入。报告固定adapters_executed=false、external_checks_performed=false、release_authorized=false，没有生成证据目录。此结果仅说明当前工作区/进程未就绪，未查询或推断客户GitHub environment、secret store或私网系统的实际状态。

方向反思：本阶段修复既有执行入口的来源一致性缺口，没有新增治理合同或孤立审批。下一步能证明真实试点进展的材料仍是客户批准的配置版本、公钥目录及独立锚点、实际runner/适配工具、客户HTTPS/身份与受控恢复目标，以及真实环境审批。应围绕这些缺项推进首次check和演练，不把继续编写合成测试或模板当成客户已接通；指标、评分卡、规则及授信业务目标保持，当前发布基础设施必须服务实际客户落地。

验证：扩展原来源CI测试为61项（新增17项），合成正例使用pytest临时目录中的真实Git对象/refs、真实签名及适配子进程，不改动项目Git对象或提交项目代码。覆盖配置/公钥目录未跟踪、暂存与未暂存漂移、Git根目录与HEAD不符、原tree符号链接、字面量文件名、Git环境重定向与replace对象、Git不可用/超时、配置内存快照、公钥目录检查中变化及Git子进程凭据隔离；原pilot/production完整签名接收链继续通过。初轮59项通过（session9577 exit0，5.73秒）；补充replace后相关专项190 passed（session10453 exit0，7.83秒）；最终增加凭据隔离并运行全量1535 passed / 1 skipped / 1197 subtests passed（session13936，160.21秒，143条既有依赖弃用警告）。compileall与git diff --check通过，无依赖、迁移、前端或workflow更改，未执行真实客户检查、Actions、恢复或批准。

229恢复上下文：保留全部历史用户修改/未跟踪文件/下载资料，不提交或推送项目Git、不移动删除用户文件、不用子代理。本阶段只修改customer_evidence_ci及其原测试、README、runbook与本记录。真实客户实例未在本地找到，现有两份JSON为模板，当前进程7项来源/签名/workspace注入均不存在；不据此断言客户远端系统没有配置。第228的工作流仍待真实采用，customer-evidence环境保护、客户runner/工具、批准配置与公钥目录版本、独立hash及凭据都需实际准备；不得自行填入虚构客户/endpoint/通过证据，也不得为运行CI自动提交或推送。下一阶段230优先由客户给出批准配置文件路径及可用的CI environment/runner名称（凭据通过受控环境注入），然后执行首次check和必要排障；在这些外部材料缺失时明确缺项，避免无边界增加治理合同。goal保持active，整体真实试点尚未完成。

### 第230阶段：真实首次接入条件的只读核对（2026-10-26，演练尚未启动）

- 按第229阶段交接继续核对可用接入渠道，未收到新的客户批准配置路径或CI environment/runner信息。当前PATH未找到gh、docker、psql；这只描述当前命令环境，不能推断整机或客户系统没有相应工具。当前进程无GH_TOKEN/GITHUB_TOKEN，也没有CUSTOMER_EVIDENCE_CONFIG_PATH。没有搜索系统钥匙串、复制其他项目凭据或安装新依赖。
- 解析origin后仅保留经格式校验的GitHub仓库标识 vince2021/fengkong，不回显可能包含凭据的原始remote。当前无GitHub连接器工具可供认证查询。沙箱内GitHub只读连接失败后，按权限规则请求并获准重试；实际以无认证GET查询固定GitHub API路径，未写入远端配置、发送消息、启动Actions或执行发布。
- 只读结果：仓库元数据HTTP200，确认该公开仓库可访问且名称匹配；actions/workflows/customer-evidence.yml返回404，environments/customer-evidence与environments/customer-release均返回404；actions/runners返回401。含义仅为当前公开访问无法取得这些工作流/环境资源，runner查询需认证，不能把404/401推定为客户已配置或断言全部远端资源不存在。没有取得环境审核人/分支限制、批准workflow数字ID或可用runner的真实证据。
- 真实演练仍缺：客户批准的runner配置文件路径及对应版本、公钥目录路径与独立hash、签名及客户依赖的受控凭据注入、实际CI environment/runner信息，以及真实OIDC/备份工具与获准的隔离恢复目标。配置、密钥、连接目标及授权均不能由本地模板或合成测试代替；当前“不提交/不推送”限制继续有效，不为远端出现workflow而自动发布本地改动。

验证与边界：本轮仅增加本条记录，不修改应用代码、测试、依赖、迁移或workflow；不重复已在第229阶段通过的1535项全量测试。本地工具/环境存在性与GitHub HTTP状态均为实际检查结果；没有适配执行、真实OIDC/数据库/恢复验收、发布批准或新证据目录。GitHub GET只证明仓库公开元数据可达，不证明任何客户业务依赖可达。完成记录后运行git diff --check。

方向反思：经过第228/229阶段实现和回归，当前最关键缺口已是外部客户配置与执行环境。继续增加治理文件、虚构客户配置或重复合成测试不会让真实试点更接近完成；应保留现有入口，取得真实输入后先运行check，再按客户批准范围执行适配与门禁。整个目标仍未完成，不把只读核查称作客户验收通过。

230恢复上下文：保留全部历史工作树和下载素材，不提交/推送、不移动/删除用户文件、不用子代理。本轮只改本记录，所有测试进程均已退出，最近代码全量仍为第229的session13936 exit0（1535 passed / 1 skipped / 1197 subtests passed）。真实接入已穷尽当前可用的安全只读渠道，外部材料仍未提供；本轮首次以就绪审计确认无法独立推进真实验收，goal保持active，不在首次明确阻塞时标记blocked。下一轮先检查是否有新的客户配置路径、批准版本、CI环境/runner或受控凭据注入；若没有，不启动伪造的开发阶段、不重复全量、不擅自push或配置远端。相同阻塞若连续至少三轮且无可独立推进事项，再按goal规则标记blocked；解除需要用户提供真实配置路径和CI environment/runner信息，凭据走受控secret注入。

第230阶段后续核对，第2轮连续阻塞（2026-10-26）：新的自动续办未提供客户配置路径、版本或CI环境/runner信息。重新只读扫描JSON合同，仍只有两份模板；当前进程10项明确的客户配置/信任/签名/workspace/runner/GitHub认证键均未注入，只输出存在性，不输出值。不重复上一轮远端请求，不重复全量测试，不新建开发阶段或验收材料；仅保存本记录并检查diff格式，现有1535项代码验证结果保持原时间/原语义。本轮仍无法在真实环境推进；goal暂保持active，第3轮若相同阻塞且无新输入，按规则标记blocked。继续需要客户批准配置路径及版本、可用CI环境/runner，凭据通过受控环境注入。

第230阶段后续核对，第3轮连续阻塞（2026-10-26）：本轮仍只有自动续办指令，没有客户配置或执行环境输入。重新检查当前文件与进程，仅有两份合同模板，前述10项配置/认证键均未注入；此前安全只读渠道仍不足以验证真实环境保护和runner，未收到可用的替代接入渠道。同一外部阻塞已连续三轮，无法在缺少客户真实配置、身份和执行环境的情况下独立完成验收；本轮按goal规则将整体目标标记blocked，绝不标记complete。不改应用代码，不运行重复测试或远端请求，不伪造检查/审批，不提交或推送。上下文保持在本记录；恢复需要客户批准配置文件路径与版本、实际CI environment/runner、受控签名/信任与客户连接注入。拿到真实输入后先执行check，再按实际授权范围执行适配、摄取、复核和最终门禁。最近代码验证仍为session13936 exit0（1535 passed / 1 skipped / 1197 subtests passed），没有正在运行的测试。

2026-10-27恢复核对，第1轮：目标重新激活后按新的阻塞周期核查，不沿用旧周期直接标记blocked。本轮自动续办没有提供客户配置或CI环境信息；当前工作区仍只发现两份合同模板，当前进程前述10个明确配置/认证键均未注入。新增的可视化可写目录不提供客户执行身份或依赖配置，不能替代这些输入。实际客户演练仍无可独立推进的接入渠道；仅更新本记录并检查diff，不改应用代码、不重复测试/外网查询、不生成执行证据、不提交推送。goal保持active；同一阻塞需在本次恢复后的至少三轮连续核查仍成立，才能重新标记blocked。恢复所需仍为客户批准配置路径及版本、CI环境/runner，以及经受控secret store注入的信任/签名与客户连接配置。

2026-10-27恢复核对，第2轮：当前文件核查仍只有runner/公钥目录模板，当前进程10项明确配置/认证键均未注入，也没有新的客户配置路径、批准版本或CI/runner信息。相同接入阻塞在本次恢复周期连续两轮成立；保留完整目标，不将本地合成检查替代真实客户验收。仅更新本记录并检查diff，不改应用代码、不重复全量/外网请求、不提交推送；goal仍active。需要用户给出真实接入配置；如果尚无客户环境，需用户明确计划部署位置/方式后才能据此准备实际试点环境，不擅自使用其他项目的身份或数据。

2026-10-27恢复核对，第3轮：本次恢复后连续三轮均未收到客户批准配置、CI环境/runner或目标部署方式。重新核查仍只有两份模板，当前进程10项明确配置/认证键均未注入，没有可独立推进真实验收的新增渠道。本轮按规则重新将goal标记blocked，保留原完整目标，不标记complete；仅保存上下文并检查diff，不修改应用代码、不重复测试/外网请求、不伪造验收、不提交推送。最近实际代码全量仍为第229阶段session13936 exit0（1535 passed / 1 skipped / 1197 subtests passed）。恢复输入：已有环境请提供配置文件路径及版本、CI环境与runner名称，并经受控环境注入凭据；尚无环境请说明本机/服务器/云端的实际部署计划，以据此准备试点。取得输入后先检查配置，再执行有实际授权的适配、摄取、复核与最终门禁。

2026-10-27第二次恢复，第1轮：自动续办仍未携带接入信息；实际核对仍只有两份模板，10项明确配置/认证键均未注入。按新恢复周期计数，不立即再次标记blocked；保留完整目标和原验证结果。仅记录本轮状态并检查diff，不改应用代码、不重跑全量/远端请求、不提交推送。需要用户明确继续使用已有客户环境（提供批准配置路径/版本及CI/runner）或准备本地隔离试点（须明确此部署方向）；不会将本地试点冒充客户验收。

2026-10-27第二次恢复，第2轮：文件和环境存在性实查未变，仍无真实客户配置、CI/runner信息或部署方向回复，10项配置/认证键为空。本周期同一阻塞连续两轮；不修改业务代码、不重复测试和远端请求、不提交推送，仅保存上下文并核对diff格式，goal保持active。第3轮如仍无新输入且无独立推进渠道，重新标记blocked；目标、恢复材料和最近1535项代码验证的适用范围不变。

2026-10-27第二次恢复，第3轮：实际文件与进程核查仍为两份模板、10项明确配置/认证键均未注入，用户尚未提供客户配置或选择本地试点方向；没有新的独立推进渠道。同一阻塞在该恢复周期已连续三轮，按规则将goal重新标记blocked，不缩小目标或声称完成。不修改业务代码、不运行重复测试或远端请求、不提交推送；仅更新上下文并检查diff。恢复仍需客户批准配置路径/版本及CI环境/runner，或明确本地隔离试点部署方向；客户依赖与签名凭据通过受控环境注入。最近代码验证保持第229阶段1535 passed / 1 skipped / 1197 subtests passed的原有范围，不代表真实客户验收完成。

当前恢复审计（2026-10-27，第三次恢复）：已连续核对3轮，同一接入阻塞始终成立，按规则将goal标记blocked。三轮实际核查均仅两份模板，当前进程10项明确配置/认证键均未注入，没有新的客户配置或部署方向输入，也没有可独立推进真实验收的渠道。不更改业务代码、不重复测试/远端请求、不提交推送；仅保存上下文并检查diff，不缩小目标或声称完成。恢复所需仍为客户批准配置路径/版本及CI环境/runner，或用户明确本地隔离试点方向；原验证结果和整体目标不变，最近代码全量为第229阶段1535 passed / 1 skipped / 1197 subtests passed。

当前恢复审计（2026-10-27，第四次恢复）：已连续核对3轮，同一外部接入阻塞仍成立，按规则将goal重新标记blocked。实际核查仍仅两份模板，10项明确配置/认证键均未注入，没有新的客户配置或部署方向输入，也无可独立推进真实验收的渠道。只更新记录及检查diff，不改业务代码、不重复测试/远端请求、不提交推送；完整目标未完成，不标记complete。恢复需要客户批准配置路径及版本、CI环境/runner信息，或用户明确本地隔离试点部署方向；最近代码验证仍为第229阶段1535 passed / 1 skipped / 1197 subtests passed，不代表客户实际验收。

### 第231阶段：真实 PostgreSQL 17 迁移与备份恢复验收（2026-10-27）

方向纠正：此前把缺少客户接入配置扩大成了全部后续工作的阻塞，判断过窄。客户真实验收仍需要其批准环境、身份和配置，但本地真实数据库兼容性和业务恢复可以独立推进。本阶段停止重复配置扫描与阻塞记录，用一次性 PostgreSQL 集群验证已有实现，实际发现并修复 SQLite 回归未暴露的部署问题；没有创建新的治理合同或审批类型。

- 使用临时目录 `/private/tmp/fengkong-postgres-9OgcSo`，运行 PostgreSQL 17.10，仅监听该目录的 Unix socket（端口标识56439），TCP监听禁用。所有数据库由本轮创建，仅含合成种子、决策与审批；没有连接客户数据库或修改 `data/platform.db`。本机缺少 Docker、PostgreSQL 客户端，因此下载预编译服务端，并从官方17.10源码编译 `pg_dump`/`pg_restore`，均只放临时目录，未安装系统组件或改变项目依赖。
- 服务端包 `@embedded-postgres/darwin-arm64@17.10.0-beta.17` 实际版本17.10，51,141,714字节，SHA512 `E2dxhSllrcyAJBHuvgTrBTx2BaPlX2vvjXClPKHxfwBezk+nTZ01uAEraKiRJMpzHSCyN8J1dTjKh4q/uTsBLQ==`；官方源码 `postgresql-17.10.tar.bz2` 21,664,720字节，SHA256 `078a03516dcdbdb705fecaf415ea3d13a956c589e46f09fed68a06fb00598c90`。下载后已核对整包hash，客户端与服务端实际版本一致。
- 修复历史迁移0060、0071、0109的超长索引名：通过 `op.f` 采用与 ORM 自动命名一致的确定性截断，创建与删除保持对应；不改变 SQLite 名称。0090给重复绑定的租户参数显式字符串类型，解决 psycopg 的参数类型歧义；将 comparison 的租户复合唯一键移到引用它的外键之前，满足 PostgreSQL 的约束依赖顺序。
- 历史回退实测进一步发现0090将管线版本字符串改回整数时缺少 PostgreSQL `USING`，已为 champion/challenger 两列补上显式转换。此修复不保证带任意字符串版本的历史业务数据可降级，不批准业务库回退。`clear_persistent_data` 改为先删除审批，再删除其引用的决策证据，保留 RESTRICT 外键，解决真实数据库测试清理失败。
- 扩展原 opt-in PostgreSQL 模块为三项：并发决策转审批幂等；真实 custom-format 备份、单事务恢复、迁移/结构检查、全部 ORM 表行数及决策/审批证据一致性；四个历史迁移边界的升级→回退→再升级至head。恢复后在独立解释器连接恢复库执行新增决策和重复审批，确认源库快照未变。目标库先拒绝非空表/视图/序列或额外用户schema；恢复后再次调用空库检查必须拒绝且不改变数据。每次复跑重新分配空目标，未覆盖已有恢复数据。
- 质量工作流 PostgreSQL 从16调整为与Compose一致的17，在一次性服务中额外分配 `platform_restore_ci` 与 `platform_migration_ci`，配置工具容器和两份独立目标连接。只有业务回归命令成功才生成原业务证据payload。README补充测试条件、破坏性源库清理、三个一次性数据库、工具路径、跳过语义、复跑方式及证据范围。没有新增迁移revision、依赖或前端改动，未执行远端Actions。

实际验证：首轮完整迁移曾分别暴露索引名、参数类型和复合外键依赖问题，修复后空库全迁移成功，PostgreSQL只读结构门禁为 `20261011_0123`、single_head=true、at_head=true、difference_count=0、passed=true。加入历史往返后初次专项session93435为2 passed / 1 failed（0090回退缺少USING）；修复并新建空恢复/迁移库后，最终session72446为 **3 passed / 3 warnings，8.73秒**。源库为 `fengkong_source`，最终恢复库 `fengkong_restore_verified`、历史迁移库 `fengkong_migration_verified`；早期失败/成功尝试另用不同名称，保留追溯，不重用非空目标。服务端最终只读核验再次确认17.10、TCP禁用、数据目录正确及源库零结构差异。compileall、workflow YAML及40段shell语法、三个目标配置和git diff --check通过，迁移仍唯一head `20261011_0123`。默认后端全量session79372已exit0：**1535 passed / 1 skipped / 1197 subtests passed，171.51秒，143条既有依赖弃用警告**；默认跳过的是需显式授权连接的PostgreSQL模块，已由上述真实专项单独验证。

方向反思：本阶段直接消除了新部署和恢复演练会遇到的真实数据库故障，服务于企业评级、授信和审批可用性。它证明的是本地合成数据上的真实PostgreSQL兼容性，不是客户OIDC、恢复时限、网络可达、生产权限或客户验收。后续优先复用既有企业授信黄金路径，覆盖评级→会签→额度/账期落地的真实PostgreSQL链路；客户材料到位时再沿现有runner推进真实接入，避免继续扩张孤立治理文件。

231恢复上下文：保存全部历史脏工作树、未跟踪素材和下载文件，不提交/推送、不移动/删除用户文件，不用子代理。修改范围为原PostgreSQL专项、四个历史迁移、repository清理顺序、质量工作流、README及本记录。临时PostgreSQL已用核验后的明确data路径执行fast stop，命令exit0、日志确认database system is shut down，postmaster.pid已不存在；工具和合成库文件保留在上述临时目录，当前没有数据库后台服务。最近实际专项session72446为3 passed，默认全量session79372已exit0（1535 passed / 1 skipped / 1197 subtests passed），当前没有运行中的测试，不必无新改动重复全量。下一阶段优先真实PostgreSQL授信主链验收，复用既有黄金路径并验证额度、账期及审批证据关联；不把未提供的客户配置视为所有本地工作都受阻。整体目标保持active，真实客户试点未完成。

### 第232阶段：真实 PostgreSQL 企业授信与用信黄金路径（2026-10-27）

- 核查确认既有 `CorporateCreditGoldenPathTest` 的类初始化固定创建 SQLite，即使外部设置 PostgreSQL URL也不能证明真实数据库上的评级、会签和额度落地。将其 API 场景抽成同文件的普通 `CorporateCreditGoldenPathScenario`，保留原SQLite测试类的隔离建表和种子方式；PostgreSQL opt-in模块新增继承该场景的独立测试类，明确断言实际引擎方言为postgresql，复用模块的合成种子和清理，使用从空库Alembic迁移的结构，不调用create_all或切换到SQLite。
- 共用场景继续验证固定模型/管线决策、重放幂等、来源决策不可篡改、权限/另一租户决策不可读、拒绝决策不能建审批、资料上传与逐项核验、补件、评级、授信建议、未会签拒绝和多角色会签后额度落地。新增最终额度、账期与评级结果核对；通过独立会话直接查询审批、决策、评级、额度记录，检查同租户、case外键和证据哈希关联，而不只检查API响应。
- 沿用最终审批产生的真实额度继续用信：无权限客户操作403，经理占用额度成功；相同交易号重试返回同一记录、余额与版本不变；新交易使用旧版本409，超额占用422；全额回款释放本次占用后重新读取台账，核对已用0、可用恢复、账期不变及仅两笔交易，并在数据库核对精确金额和关联。没有直接插入伪造完成的审批或额度来绕过主链。
- 场景通过addCleanup在失败时也关闭TestClient、清除测试存储覆盖并回收临时附件目录，避免影响后续测试。资料及人工核验均为明确标注的合成测试，不代表真实财务材料、人员审批或客户验收。没有新增业务API、数据库迁移、依赖、前端或独立门禁类型；现有质量工作流运行整个PostgreSQL模块，会自动包含新增场景，README同步四项验收范围与边界。

实际验证：SQLite共用黄金路径session36171为 **1 passed / 1 warning，2.84秒**。复用第231阶段临时17.10工具，仅Unix socket，启动后只读核验data目录及TCP监听禁用，再新建本阶段专用空库 `fengkong_credit_source_232`、`fengkong_credit_restore_232`、`fengkong_credit_migration_232`。源库全迁移session15320 exit0；四项真实PostgreSQL专项session88057为 **4 passed / 3 warnings，9.83秒**，覆盖本阶段完整授信/用信及原并发、恢复、历史迁移。最终源库只读结构门禁passed=true、single_head=true、at_head=true、difference_count=0、head仍 `20261011_0123`。本阶段没有发现需要修改生产代码的新故障，不声称修复未出现的问题。compileall与git diff --check通过；默认全量session59816已exit0：**1535 passed / 1 skipped / 1197 subtests passed，173.45秒，143条既有依赖弃用警告**。PostgreSQL模块按默认条件跳过，已由独立真实专项覆盖。

方向反思：本阶段把验证从部署基础设施推进到企业评级、审批和额度/账期的实际产品主线，减少真实部署后才发现核心流程不兼容的风险。仍是本地真实数据库、合成数据和开发角色的API集成验收，不是浏览器体验、真实OIDC、并发额度争抢的专项证明，也没有验证附件对象存储随数据库备份恢复。后续优先补齐备份恢复后的完整授信资产读取/用信能力及附件存储边界，继续复用现有链路；客户接入材料到位后执行真实配置check与批准范围内的适配，不继续扩大治理模板。

232恢复上下文：保留全部历史工作树、未跟踪素材和下载文件，不提交/推送、不移动/删除用户文件，不用子代理。本阶段只修改tests/test_golden_path.py、tests/test_postgres_business_regression.py、README与本记录。临时PostgreSQL已明确路径fast stop成功，日志确认关闭、postmaster.pid不存在，合成库与工具保留临时目录，无数据库后台服务。真实专项session88057已exit0（4 passed）；默认全量session59816已exit0（1535 passed / 1 skipped / 1197 subtests passed），当前没有待轮询测试，无新代码修改无需重复全量。下一阶段优先恢复后的授信资产与用信验证，明确数据库元数据和附件对象的恢复边界，不把临时本地存储或开发角色等同客户存储/OIDC验收。整体目标active，真实客户试点与外部身份/权限验收仍未完成。

### 第233阶段：授信业务与附件恢复联演、下载完整性修复（2026-10-27）

- 核查原恢复专项只包含决策及初始审批，附件文件不在pg_dump范围；并发现普通资料下载直接返回对象内容、将数据库中的旧sha256附入成功响应头，却未验证内容。先新增API回归复现：截断对象及同长度篡改对象均返回200，两个子测试失败（session24107 exit1）。修复下载入口，在返回文件前核对实际字节数和SHA-256；缺失保持404，大小或指纹不匹配返回409和可理解的存储/恢复核查说明，不返回附件正文或成功指纹头，不改写元数据。
- 新API回归覆盖缺失、截断、同长度篡改及正确恢复后再次下载，同时检查原指纹与行版本保持不变。修复后session1923为1 passed / 2 subtests passed；黄金路径及相关资料专项session45095为 **11 passed / 2 subtests passed，4.08秒**。下载授权和客商范围仍在读取对象之前检查，错误响应不泄露对象key或文件内容。
- 扩展既有PostgreSQL恢复专项，不新增证据类型或工作流门禁。备份前复用第232的真实API黄金路径产生完整已审批额度、评级、三份已核验合成资料和两笔用信/回款；场景支持测试专用存储根目录并保存结果标识，不绕过审批直接插入完成状态。数据库快照除原行数、决策/审批外，进一步比较评级、模型快照、额度、交易、资料全部列，保证恢复前后证据和金额一致。
- 将三份附件按数据库大小和SHA-256检查后备份到独立临时本地对象目录，数据库单事务恢复到另一个空库。新解释器只绑定恢复库和独立恢复对象目录：附件未恢复时逐份下载404；正确复制后将第一份改成同长度错误内容，下载409而其他资料仍可读；这两轮结束数据库快照必须完全不变。再恢复正确字节，逐份核对下载内容、大小与指纹头后，读取原已完成审批/评级/额度/账期，继续占用1.25、幂等重试、回款0.25，确认余额1.00、交易仅新增两笔，最后新增决策及幂等审批。源库快照和源/备份/恢复附件指纹全部保持不变。
- README与客户runbook明确：数据库恢复不包含附件，客户需协调实际数据库/对象存储备份时间点；仅元数据列表或行数不能证明附件可用，不能通过重写hash绕过失败。此处仅临时本地对象存储，不证明S3恢复、加密、保留策略、时间点一致性或RPO/RTO，也不自动生成客户验收通过或审批。没有新增迁移、依赖、前端、合同或远端执行。

实际验证：复用临时PostgreSQL17.10，核对data路径与TCP禁用，新建 `fengkong_credit_source_233`、`fengkong_credit_restore_233`、`fengkong_credit_migration_233`，源库全迁移session46110 exit0。最终真实数据库专项session75993为 **4 passed / 3 warnings，13.85秒**，包含完整授信、并发建审批、扩展恢复联演和历史迁移往返。最终只读结构门禁passed=true、single_head=true、at_head=true、difference_count=0，head仍20261011_0123。compileall与git diff --check通过。默认全量session21414已exit0：**1536 passed / 1 skipped / 1199 subtests passed，174.01秒，143条既有依赖弃用警告**；默认跳过PostgreSQL模块，其四项已通过独立真实专项验证。

方向反思：本阶段从“数据库能恢复”推进到“已有授信和资料恢复后确实能使用”，同时修复了会误导用户的损坏文件下载，直接服务客户试点可用性，没有扩张孤立治理模板。本地合成数据与角色只证明应用边界，不代表真实客户、财务材料或身份系统验收。下一步优先验证真实PostgreSQL上的额度并发争抢、同号重试与回款余额约束，覆盖资金使用的关键一致性风险；真实客户OIDC与备份配置仍待提供，沿既有runner接入，不伪造外部通过结果。

233恢复上下文：保留全部历史工作树及下载文件，不提交/推送、不移动/删除用户文件，不用子代理。本阶段修改资料下载路由、原API测试、黄金路径/PG专项、README、客户runbook和本记录。临时数据库fast stop已成功，日志确认关闭、postmaster.pid不存在，工具与合成库保留临时目录。最近真实专项session75993 exit0（4 passed）；默认全量session21414已exit0（1536 passed / 1 skipped / 1199 subtests passed），没有待轮询进程，无新修改不重复全量。下一阶段优先真实PostgreSQL额度并发争抢与回款一致性，复用完整API场景获取真实审批额度，不直接插入伪造业务完成态。整体goal保持active，外部客户验收未完成。

### 第234阶段：额度/回款真实并发一致性与审批重试修复（2026-10-27）

- 复用完整API黄金路径生成已批准的真实合成额度，不直接插入伪造完成态；抽出原测试中的场景调用小函数供恢复和竞争共用。新增五种PostgreSQL场景：不同交易号争抢可用额度、同号同内容占用、同号不同金额、不同交易号争抢可还金额、同号同内容回款。通过测试专用before_flush事件让两个独立会话在实际写入前同步，设15秒屏障超时，finally移除监听；不替换SQL、约束、业务方法或HTTP结果，明确断言两个会话确实都到达写边界。
- 初轮五项均失败（session90669，5 failed，3.54秒）：一笔成功、另一笔500；同号重试也500。核对 `CreditFacilityRepository.transact` 发现审计append内部flush会先写入额度/交易，而try原先只包commit。将审计、使用率预警产生/消除及commit全部纳入原IntegrityError/StaleDataError回滚范围；同租户/同号/同额度/同类型/同金额的已提交交易才返回幂等结果，其他竞争保持409，不自动重做金额操作。没有禁用乐观锁、唯一键或审计约束。
- 修复后初轮额度专项session91973为5 passed，2.81秒。再将竞争金额提升至批准额度95%，同步验证高使用率预警只产生一条、回款后正确消除；检查可用/已用余额、精确Decimal金额、版本只递增一次、账期不变、仅一笔新交易、原审计前缀不变/只追加一条/哈希父链连续及交易ID关联。冲突回滚不得留下孤立交易、审计或额外预警。
- 扩大到整个模块时实际暴露原“决策转审批并发”偶发缺陷（session38721，8 passed / 1 failed，13.72秒）：仓储save把唯一键IntegrityError转换成ConcurrentUpdateError，接口只捕获前者，导致后者外抛。接口改为同时处理两者；回滚后仍只在同租户、同来源决策已有审批时返回该审批，否则409。将原审批并发也接入同一写前同步助手，确保两条请求均已准备插入同来源审批，避免原测试偶然串行掩盖问题。代码修复直接来自本次实测，不把先前偶然通过当作充分验收。
- 最终现有质量工作流运行整个PostgreSQL模块会包含九项回归；README同步范围、并发结果、客户端刷新语义与审计/预警事务边界。没有新增业务API、迁移revision、依赖、前端、门禁合同或远端执行。独立测试会话和开发角色不等同于客户真实身份、负载压测或生产SLA验收。

实际验证：复用临时17.10工具，核对临时data目录与TCP禁用，创建源库 `fengkong_credit_source_234` 及初轮空恢复/迁移库，源全迁移session19785 exit0；最终使用另建空库 `fengkong_credit_restore_234_verified`、`fengkong_credit_migration_234_verified`，保留初轮数据不覆盖。最终真实专项session82979为 **9 passed / 3 warnings，12.87秒**，包括完整授信、五种额度竞争、同步建审批、完整数据库/附件恢复和历史迁移往返。最终源库只读结构门禁passed=true、difference_count=0、head仍20261011_0123。compileall和git diff --check通过。默认全量session66284已exit0：**1536 passed / 1 skipped / 1199 subtests passed，160.16秒，143条既有依赖弃用警告**；默认跳过的PG模块九项已独立真实运行。

方向反思：本阶段针对用户实际用信和回款的并发可靠性补强，实测发现并修复两处会造成500/破坏幂等体验的异常边界，直接推进可用产品与真实依赖验收，没有扩张审批模板。九项只证明本地真实PostgreSQL上的这些受控竞争与合成业务流程，不证明生产吞吐、任意隔离级别、跨库事务或客户验收。下一步结合核心授信主线核查金额、账期及版本输入边界，以实际复现决定修复，不预设缺陷；真实客户环境材料到位后沿现有runner接入，不伪造OIDC、S3或审批结果。

234恢复上下文：保留全部历史工作树、未跟踪素材及下载文件，不提交/推送、不移动/删除用户文件，不用子代理。本阶段仅修改repository额度事务范围、审批创建异常捕获、原PostgreSQL测试、README及本记录。临时PostgreSQL已fast stop成功，日志确认关闭、postmaster.pid不存在，全部合成库/工具留在原临时目录；没有数据库后台服务。最近真实专项session82979 exit0（9 passed）；默认全量session66284已exit0（1536 passed / 1 skipped / 1199 subtests passed），无待轮询任务，无新修改无需重复全量。下一阶段从核心金额、账期和版本输入边界的实测核查入手，沿用已有业务流程，不新增孤立治理合同。整体goal保持active，客户真实试点及身份/存储/SLA验收仍未完成。

### 第235阶段：授信金额、账期与版本号输入边界（2026-10-27）

- 接续本阶段已复现的边界缺陷：申请及建议阶段缺少金额/账期约束，最终批准用float/int强制转换，非有限金额可能通过、小数天数被截断、无穷大天数可能抛未处理异常。核心命令的Pydantic宽松类型还会将布尔/数字文本转成金额或版本。新建 `rating/credit_inputs.py`，仅接受真实数字且金额有限，限制单笔金额在NUMERIC(18,2)范围，保留按分ROUND_HALF_UP；正向申请、批准、续授信和交易要求舍入后大于零，拒绝模型建议/拒绝审批/管控目标保留零额度。账期仅接受0—365整数天数，有效期仅接受30—1825整数天数，布尔、文本和小数不再转换。
- 审批工作流共用校验，并在最终审批计算偏差证据前验证输入；续授信创建、额度落库、交易和压降目标同时防御。通用 `_money` 只补有限性校验，不给组合汇总强加单笔数据库上限。核心审批/会签/额度命令采用严格正整数版本，保留合法过期版本409；交易、续授信、管控和预警处置金额使用严格有限数值及专用金额检查，复评/延期等相关整数天数字段拒绝隐式转换。没有迁移数据库类型、批量改写历史数据或扩展到无关模型。
- 单元回归覆盖三阶段非法金额、四类非法天数、输入失败不改变原case；正向覆盖现结0天、365天、有效期30/1825天、零拒绝建议、零拒绝批准、最终批准省略金额/账期时原有fallback合同，以及0.005/1.005的按分舍入和数据库金额上限。
- 扩展SQLite/真实PostgreSQL共用完整API黄金路径，在合法推进和交易之前发送非法版本、申请金额/账期、最终批准金额/账期/有效期、用信金额，以及管控、续授信和复评命令。每个非法请求必须422，并比较审批、额度、交易、偏差、预警和审计六张表的完整持久化快照不变；原有合法会签、激活、用信、同号重试、拒绝超额和回款必须继续通过。原始请求正文同时覆盖解析器可接受但业务禁止的NaN/Infinity，避免只在客户端序列化器处拒绝而未测到接口。
- 针对性API/工作流/黄金路径session3076 exit0：**77 passed / 141 subtests passed，13.42秒**。真实PostgreSQL17.10先核对临时data路径与禁用TCP监听，新建 `fengkong_credit_source_235`、`fengkong_credit_restore_235`、`fengkong_credit_migration_235`，源库完整迁移session29081 exit0；专项session26615 exit0：**9 passed / 84 subtests passed / 3 warnings，17.93秒**，涵盖完整授信及新增边界、五种额度竞争、同步创建审批、真实数据库/附件恢复和历史迁移往返。
- 只读PostgreSQL结构门禁passed=true、single_head=true、at_head=true、difference_count=0，迁移头仍为20261011_0123；compileall与git diff --check通过。临时数据库fast stop成功，日志确认关闭、postmaster.pid不存在；库及工具留在原临时目录。README已说明业务输入合同、422/409语义和失败请求无副作用验证。默认全量session24760已exit0：**1540 passed / 1 skipped / 1338 subtests passed，163.76秒，143条既有依赖弃用警告**；默认跳过的PostgreSQL模块九项已单独真实验证，没有待轮询进程。

方向反思：本阶段针对真实授信配置和资金使用中会造成错误批准、静默截断或500的输入缺口，直接提升试点可用性；沿用现有审批、额度、偏差与审计链，没有增加孤立门禁合同。当前结果只证明本地开发身份、合成案例和真实PostgreSQL受控场景，不代表客户OIDC、S3、生产负载或正式审批验收。下一阶段优先核查冻结/到期授信的回款与额度释放，以及最终审批枚举和状态边界，先以业务合同及实际复现确定修改，不预设所有操作都应放行。真实客户环境材料到位后继续沿已有runner摄取，不生成虚构通过证据。

235恢复上下文：保留全部既有工作树、未跟踪素材和下载文件，不提交/推送、不移动/删除用户文件、不用子代理。本阶段修改credit_inputs、approval_workflow、schemas、repository、审批路由、工作流单测、黄金路径、README和本记录。真实专项session26615已exit0（9 passed / 84 subtests passed），默认全量session24760已exit0（1540 passed / 1 skipped / 1338 subtests passed），没有待轮询进程，无新修改无需重复全量。临时PG已fast stop并确认关闭，库与工具保留在 `/private/tmp/fengkong-postgres-9OgcSo`；新一轮恢复/迁移测试需另建空目标库。下一阶段优先核查冻结/到期授信的回款和最终审批枚举/状态边界，结合已有业务约束及实测决定修复。整体goal保持active，客户真实试点及身份/存储/SLA验收仍未完成。

### 第236阶段：冻结/到期回款闭环与最终审批选项（2026-10-27）

- 先新增回归复现：原额度交易在区分占用/回款之前统一拒绝非active或实际到期台账，导致冻结、实际到期未扫描、扫描后expired三种场景都无法归还余额；前端同样按active统一禁用按钮。最终策略只验证结论/禁入一致性，未知文本和布尔可能落入审批，准入数组/对象还会抛TypeError。初轮session62264 exit1：**16 failed / 9 passed / 232 subtests passed，4.82秒**，包括12种枚举缺口、3种回款失败和后续余额未结清断言；不把回归中的预期失败描述成通过。
- 仓储改为按交易类型验证：新占用仍要求active且未实际到期；active/frozen/expired的存量余额可回款，仍检查权限、版本、按分金额和可还余额。回款不改变授信状态、批准额度、账期或有效期，不自动关闭到期预警；已关闭/未知状态不能新增交易。到期台账在余额归零后允许有权角色执行关闭，非零余额仍阻断。既有同租户同号同内容幂等、冲突回滚、使用率预警及审计链约束继续保留。
- 抽出 `rating/credit_policy.py` 共用最终审批词汇、比较顺序和首次复评间隔；审批工作流在偏差证据生成之前、额度落库入口在状态转换之前检查已提供选项，只接受支持的文本值。保留正常/优先/标准准入、不建议准入、周度和半年度等已有词汇，未知值/布尔/数组/对象422。准入别名的建议结论、周度相对月度的严格度和半年/半年度等价含义进入前后端逻辑；周度首次复评7天、半年/半年度180天，不再落入默认月度。未批量重算或重写历史审批、偏差或封印证据。
- 前端抽出实际使用的 `FacilityTransactionForm`，按交易类型和有效期控制操作；冻结/到期有余额时默认归还。显示可占用/可归还上限（精确到分）、原因要求、关闭/零余额状态和“回款不解冻、不延长有效期”说明；提交前再次检查当前状态、有限金额及余额上限，服务端仍是最终权威。审批表单补齐既有选项，拒绝建议不再默认成有条件通过。没有新增API权限、依赖、迁移版本或另建审批流程。
- 共用黄金路径新增完整“真实审批额度→95%占用→冻结部分回款→解冻后跨过有效期、未扫描时部分回款→扫描为expired后结清→关闭”场景。模拟时间边界仅修改合成台账expires_at，其余通过真实API。逐步验证禁止新增占用/超额回款/有余额关闭、拒绝无权与旧版本、同号重试只记一次及同号不同金额拒绝，失败前后比较六张业务/证据/审计表的完整快照；核对状态、有效期、余额、版本、交易ID、使用率预警消除、到期预警保留和完整审计哈希父链。原已完成审批的推进、自动编排、异常动作和会签四条接口均409且快照不变，保留原终态保护。
- 真实PostgreSQL额度竞争参数新增冻结和到期的争抢回款/同号回款四种场景，合计九种竞争，分别通过API冻结或实际到期扫描进入状态。双会话在真正flush前同步，验证两笔竞争只形成一笔交易、余额不负、状态/有效期不变、版本只增一次、无孤立审计/预警。整个PG模块现为十四项，原质量工作流运行全模块自然包含这些场景，README同步数量与业务合同。

实际验证：业务针对性session59192 exit0：**87 passed / 287 subtests passed，15.76秒**。临时PostgreSQL17.10核对data路径与TCP禁用，新建 `fengkong_credit_source_236`、`fengkong_credit_restore_236`、`fengkong_credit_migration_236`，源完整迁移exit0；真实专项session3599 exit0：**14 passed / 218 subtests passed / 3 warnings，24.23秒**，没有跳过，包含新增回款生命周期/并发、完整授信、数据库/附件恢复和历史迁移往返。只读结构门禁passed=true、difference_count=0、head仍20261011_0123。临时PG已fast stop成功，保留库和工具；compileall与git diff --check通过。最终前端session37163为 **44文件 / 165测试全部通过**，生产构建session68035 exit0；前端验证为组件静态渲染、逻辑测试和构建，未声称完成真实浏览器或客户OIDC验收。

全量初轮session57906 exit1：**1 failed / 1545 passed / 1 skipped / 1484 subtests passed，167.89秒**。唯一失败为原租户隔离测试期待提示包含“失效”，新提示改成“到期”；状态、隔离和拒绝行为正确。恢复“失效”兼容措辞并保留禁止占用/允许存量回款说明，原失败单项session74901为1 passed，1.67秒。最终默认全量session13557已exit0：**1546 passed / 1 skipped / 1484 subtests passed，163.22秒，143条既有依赖弃用警告**；默认跳过PG模块，其十四项已独立真实运行通过，没有待轮询进程。

方向反思：本阶段把原先只能“冻结/到期阻断”的功能补成可收回存量余额、可结清关闭的实际贷后流程，同时防止无效最终结论进入授信证据，推进客户试点可用性。没有为了生成更多发布报告而扩张独立门禁。开发角色、合成资料和本地真实数据库只证明这些受控业务边界，不替代客户身份、S3、业务审批和生产负载验收。下一阶段优先核查贷后汇总对冻结/到期未结余额的展示口径，以及浏览器交易在响应丢失后的交易号保留和幂等重试；先实测确认缺口，不以增加模板代替业务闭环。真实OIDC/对象存储材料到位后沿既有runner接入，不伪造外部通过结果。

236恢复上下文：保留全部既有工作树、未跟踪素材和下载文件，不提交/推送、不移动/删除用户文件、不用子代理。本阶段涉及credit_policy、approval_workflow、repository、decision_governance、PostCreditCenter、FacilityTransactionForm、App、相关前后端回归、PG专项、README和本记录。真实PG专项session3599 exit0（14 passed / 218 subtests passed），最终全量session13557 exit0（1546 passed / 1 skipped / 1484 subtests passed），前端session37163 exit0（165 passed），构建session68035 exit0；没有待轮询进程，无新修改不重复全量。临时PG已停止且postmaster.pid不存在，合成库及工具保留在 `/private/tmp/fengkong-postgres-9OgcSo`；恢复/迁移再跑须另建空目标库。下一阶段优先核查冻结/到期未结余额的组合汇总口径及浏览器响应丢失后的交易号保留/幂等重试，先复现再改。整体goal保持active，客户真实试点及身份/存储/SLA验收仍未完成。

### 第237阶段：完整风险敞口与额度交易待核对恢复（2026-10-27）

- 接续前轮新增黄金路径的实际失败：session96531为4 failed / 1 passed / 200 subtests passed，冻结/到期未结余额608000在原summary中变成0，实际到期未扫描账户仍被统计为active，后续结清断言亦因前序子测试失败而失败。页面交易号每次点击生成新值的问题来自代码核查；没有声称已通过真实浏览器故障注入复现。
- `CreditFacilityRepository.summary` 按同一 `as_of` 时点区分实际未到期active、未到期frozen、已到期和closed账户。`used_limit` 改为全部未结余额；批准额度、可新增占用额度、active数量和高使用率数量只统计实际可用active。新增生效、冻结、到期、关闭、其他状态余额及受限未结合计，冻结后到期只入到期桶，异常关闭/未知状态余额不能从总风险敞口中消失。金额按Decimal汇总，不将单笔数据库上限强加于组合；没有改变租户/客户过滤或在读取时触发扫描、写状态。
- 新增实际使用的 `FacilityExposureSummary`，区分“全部待回款余额”和“可新增占用额度”，用元且保留分展示状态余额和异常提示。SQLite/PG共用完整回款生命周期逐步核对状态变化前后汇总，并在结清关闭后用旧版本重发原成功回款：返回相同交易、幂等为真、closed不变、六张业务/证据/审计表完整快照不变。
- 新增 `FacilityTransactionRecovery`，发送前保存完整命令至当前标签页sessionStorage；键包含租户、subject、client_id和台账，首次自动号采用UUID，快速双击合并为同一个Promise。待核对时只用原交易号、类型、金额、版本、原因；余额不足、版本变化或台账关闭不阻止原请求向服务端核对。网络错误、5xx、401/403/404保留不确定记录；仅明确的409/422解除当前记录，成功时清除匹配记录，迟到的旧响应不能清除新交易。存储不可写时不发送，损坏或范围不匹配的记录阻断新提交，不静默删除。
- 贷后表单恢复并锁定待核对内容，提供“使用原交易号核对结果”，即使当前已结清/关闭仍可核对。交易明确拒绝后刷新余额及版本；交易确认但刷新失败时阻断下一笔并提示刷新。详情/汇总读取增加过期响应与卸载保护，交易完成刷新保留当前选中台账，避免切换后旧响应清空其他草稿或将用户拉回旧台账。App按可信身份组合重新挂载工作台，防止身份切换保留上个身份的交易状态。sessionStorage只覆盖同一标签页会话，不保证关闭标签页或清除数据后恢复，不作为入账或审批凭据。
- 协调器测试以模拟传输验证“入账成功但响应丢失→重建协调器→沿用原请求、仅记一次”、快速双击、状态码不确定性、明确拒绝、身份/台账隔离、存储失败/损坏和迟到响应保护；组件静态渲染验证待核对和异常存储时的按钮/说明。新增混合状态API回归覆盖一租户七种账户状态/时间组合、第二客户及另一个租户，以精确到分的业务数值核对汇总、分桶守恒和客户视图；异常关闭/未知余额仅由合成历史夹具构造，未放开正常业务命令。README与用户手册同步统计目的、回款行为及恢复范围，没有新增依赖、权限或数据库迁移。

实际验证：前轮已完成任务在本轮恢复后读取退出结果，后端针对性session40864为 **99 passed / 220 subtests passed，32.45秒**，前端session42477为182 passed。补充混合状态/客户隔离单项session8312为 **1 passed / 22 subtests passed，1.67秒**。最终默认全量session58702已exit0：**1547 passed / 1 skipped / 1506 subtests passed，165.44秒，143条既有依赖弃用警告**；唯一默认跳过的是显式opt-in PostgreSQL模块。最终前端session12355为 **46文件 / 182测试全部通过**，生产构建session67156 exit0；compileall与git diff --check通过。前端证据为逻辑/静态渲染测试和构建，不宣称真实浏览器、真实断网或客户身份验收。

真实PostgreSQL17.10：先只读核对data目录及禁用TCP监听，新建 `fengkong_credit_source_237`、`fengkong_credit_restore_237`、`fengkong_credit_migration_237`，未复用非空恢复目标。源完整迁移session64167 exit0；专项session31702已exit0：**14 passed / 218 subtests passed / 3 warnings，23.40秒**，包含上述回款/关闭后重试、九种额度竞争、完整授信、真实备份/附件恢复和历史迁移往返。只读结构门禁passed=true、single_head=true、at_head=true、difference_count=0，唯一迁移头仍 `20261011_0123`。临时PG已fast stop成功，日志确认关闭、postmaster.pid不存在，库及工具保留原临时目录，没有后台数据库服务。

方向反思：本阶段解决资金风险在冻结/到期后被汇总漏计，以及响应丢失时前端可能换号重做的业务缺口，直接服务授信可用性和可追溯性；没有继续堆积发布模板或将本地结果包装为客户验收。当前仍缺客户真实OIDC、对象存储、批准身份及生产SLA证据，须沿既有runner摄取和验证。下一阶段优先核查续授信新旧台账切换时的实时余额承接、汇总守恒和并发占用/回款边界，先从现有实现与业务回归确定缺口，再选择修改；页面异步交互的真实浏览器验证仍是待补证据。

237恢复上下文：保留全部既有工作树、未跟踪素材及下载文件，不提交/推送、不移动/删除用户文件、不用子代理。用户刚询问下载文件夹中的文件；所给截图临时路径已不存在，已说明项目实际路径并请其补充截图或文件名，未猜测文件归属或处理任何文件。随后收到持续goal续行，完成本阶段。涉及repository.summary、types、App身份挂载、PostCreditCenter、FacilityExposureSummary、FacilityTransactionForm、facilityTransactionRecovery及其测试、黄金路径、租户隔离测试、README、用户手册及本记录。最终后端session58702、PGsession31702、前端session12355、构建session67156均exit0，无待轮询进程，无新修改无需重复全量。临时PG停止，数据/工具保留 `/private/tmp/fengkong-postgres-9OgcSo`；再跑恢复/迁移须新建空目标。下一阶段先核查续授信余额承接和并发边界，保留真实浏览器及客户试点验收的证据缺口，整体goal保持active。

### 第238阶段：续授信实时余额承接与并发冲突闭环（2026-10-27）

- 先用现有API完整推进主体、资料上传与独立核验、续授信风险复核、评级、额度建议、授权会签和最终审批。新增顺序回归在发起续授信后继续占用100.01元、归还25.02元，验证最终使用最新余额而非申请快照，原快照不变，旧台账归零关闭，新台账记入对应opening_balance，汇总待回款余额守恒，旧台账禁止新增交易但成功流水仍可原号核对。首次SQLite单项session53325已exit0：1 passed / 103 subtests passed，3.78秒；现有顺序承接正确，没有将未发现的余额丢失描述为既有缺陷。
- 真实PostgreSQL增加四种交错：占用/回款先提交，以及续授信先提交。通过Session before_flush事件在请求读取来源余额和版本后暂停真实写入，让另一独立请求实际提交，不替换SQL、仓储方法或业务结果。修复前session59049已exit1：**2 failed / 2 passed，5.87秒**，来源交易先提交的两项续授信返回500，反向顺序已正确409。原事务未提交部分由会话关闭回滚，未发现已入账余额被覆盖；确认的缺口是激活方法提前flush抛出的StaleDataError没有被统一转换。
- `CreditFacilityRepository.create_from_completed_case` 对完整激活过程增加异常边界，保留内部原有业务实现和外部显式commit；任一提前flush发生IntegrityError/StaleDataError，回滚当前事务中的审批、偏差、新台账、来源余额及关联证据，再转换为ConcurrentUpdateError，接口沿既有处理返回409，并提示刷新台账和审批后重试。没有自动重做审批、复用过期风险复核或忽略余额上限，没有新增权限、模型、依赖或数据库迁移。
- 修复后四项session30730已exit0：**4 passed，5.82秒**。进一步在胜出请求完成、失败请求尚未恢复时取得只读数据库快照，失败请求退出后再次比较，确认没有额外持久化写入；快照扩展包含偏差、完整审计及预警列，原备份恢复回归同时覆盖这些证据。来源交易先提交时，申请仍处理中、原版本及授权不变、没有残留新台账，随后原审批命令可重试并承接最新余额；续授信先提交时，来源关闭、失败的竞争交易不存在。所有场景核对只有一份最终偏差及新台账、总余额守恒、可用额度、新旧审计哈希链、原已成功交易不重复记账。
- 完整共用黄金路径新增一项，因此PostgreSQL模块由十四项增至十九项（新增一个完整续授信顺序场景、四个真实交错场景）；既有质量工作流执行整个模块，自然覆盖新项，没有改写或手工生成通过payload，也未执行远端Actions。README和用户手册说明在途不自动冻结、申请快照与生效余额的区别、409刷新重试以及承接后旧台账的业务限制。

实际验证：针对性API/黄金路径session35855已exit0：**72 passed / 323 subtests passed，16.85秒**。临时PostgreSQL17.10先只读核对data路径和禁用TCP监听，新建 `fengkong_credit_source_238`、`fengkong_credit_restore_238`、`fengkong_credit_migration_238`，源完整迁移session40102 exit0。最终真实专项session53187已exit0：**19 passed / 321 subtests passed / 3 warnings，28.90秒**，没有跳过，包含完整续授信、四种交错、原九种额度竞争、备份/附件恢复及历史迁移往返。只读结构门禁passed=true、single_head=true、at_head=true、difference_count=0，唯一head仍为20261011_0123；临时PG已fast stop，日志确认关闭且postmaster.pid不存在。compileall与git diff --check通过。本阶段没有前端代码变更，没有声称新增浏览器或前端交互验收。

默认全量session32561已exit0：**1548 passed / 1 skipped / 1609 subtests passed，167.85秒，143条既有依赖弃用警告**；默认跳过的是显式opt-in PostgreSQL模块，其十九项已由上述真实专项单独全部验证。所有本阶段验证进程均已退出，无待轮询任务。

方向反思：本阶段沿原有企业评级→授信审批→额度→续授信主线，补上真实数据库才显现的冲突响应缺口，并验证资金承接和审批/审计原子性；没有将工作转向新增孤立治理合同。受控提交顺序和合成资料不证明任意隔离级别、生产吞吐或客户验收；真实OIDC、客户对象存储、批准身份、SLA证据仍需沿现有runner接入。下一阶段优先核查承接余额形成高使用率时的即时预警、旧新台账风险提示及贷后任务联动，先按现有业务约束和回归确认缺口；真实浏览器交互仍是待补证据。

238恢复上下文：保留全部既有工作树、未跟踪素材和下载文件，不提交/推送、不移动/删除用户文件、不用子代理。本阶段仅修改repository授信激活的异常边界、共用黄金路径、PostgreSQL专项、README、用户手册和本记录；没有前端/依赖/迁移修改。新增 `prepare_open_balance_renewal` 通过完整API准备已会签的在途续授信，供SQLite/PG顺序回归和四种PG交错复用。修复前session59049为2 failed / 2 passed（两项500），修复后session30730为4 passed；最终专项session53187 exit0（19 passed / 321 subtests passed），默认全量session32561 exit0（1548 passed / 1 skipped / 1609 subtests passed），针对性session35855 exit0（72 passed），没有待轮询进程，无新修改无需重复全量。临时PG已停止且确认无postmaster.pid，库和工具保留 `/private/tmp/fengkong-postgres-9OgcSo`，本阶段库后缀238；再跑恢复/迁移需另建空目标。下一阶段先核查承接余额达到高使用率时的新台账即时预警、旧风险提示和贷后任务联动，不预设必须关闭所有旧预警，不自动复用已失效风险复核。客户真实OIDC/对象存储/批准身份/SLA及真实浏览器证据仍未完成，整体goal保持active。

### 第239阶段：续授信高使用率预警与风险任务衔接（2026-10-27）

- 沿用完整API续授信准备流程，构造来源高使用率、未处置司法风险和两项审批控制措施。初次回归session5389出现两个业务子测试失败和一个夹具字段错误（任务队列字段应为condition_id而非task_id）；修正夹具后、生产代码修改前再次实测session21066 exit1：**3 failed / 100 subtests passed，3.78秒**，分别为新台账扫描前无高使用率预警、旧预警未关闭、重复扫描后旧预警仍未关闭。新控制措施已经可进入风控任务队列，没有将已有正常的任务生成说成缺陷。
- 授信激活时直接按新批准额度和期初承接余额计算使用率，达到90%就在同一事务中创建严重high_utilization预警，复用既有dedup_key和扫描机制。来源余额归零关闭后，只对来源high_utilization预警执行自动闭环，说明中保留新台账ID并明确不等于企业风险解除；承接审计记录本次闭环预警ID，激活审计记录是否新开使用率预警。通用 `_resolve_alerts` 增加可选说明和返回ID，原回款/复评调用保留默认说明。所有预警变化仍在第238阶段完整激活回滚范围内，没有提前提交、改写历史审计或批量处理既有台账。
- 新增SQLite/PostgreSQL共用完整场景：来源达到高使用率后新增合成司法风险，由风控重新复核并独立会签，采纳两项控制措施，批准后在任何扫描前核对新严重预警、旧使用率预警闭环及承接说明、司法风险和关联预警保持原事实；检查两项新控制措施及对应个人待办ID、严重预警数和高使用率账户数。最终使用精确90%边界，重复扫描两次不能增加同类预警，回款降低新台账使用率后只关闭使用率预警，司法风险与控制任务仍待办理；承接审计和激活审计保留可查证据。第238阶段低使用率顺序场景同时新增“不得误开预警”断言。
- 既有PostgreSQL入口继承共用黄金路径，自然新增一项，模块现为二十项；质量工作流执行全模块，无需增加新的证据类型或手工通过报告。README和用户手册同步解释自动闭环范围、90%即时触发和回款不等于风险/控制条件完成。没有前端、权限、依赖、数据库迁移或新审批流程。

实际验证：针对性API/黄金路径session41264已exit0：**73 passed / 426 subtests passed，18.28秒**。补充精确90%及汇总/待办/激活审计断言后，真实PostgreSQL17.10使用本轮新建的 `fengkong_credit_source_239`、`fengkong_credit_restore_239`、`fengkong_credit_migration_239`，预先核对data路径与禁用TCP监听；完整源迁移exit0。最终专项session85597已exit0：**20 passed / 424 subtests passed / 3 warnings，30.44秒**，没有跳过，包含新增高使用率/任务闭环、四种续授信交错、原额度竞争、备份/附件恢复和历史迁移往返。只读结构门禁passed=true、single_head=true、at_head=true、difference_count=0，head仍20261011_0123；临时PG已fast stop成功，数据库和工具保留原目录。compileall与git diff --check通过，本阶段没有声称完成浏览器或真实客户验收。

默认全量session54742已exit0：**1549 passed / 1 skipped / 1712 subtests passed，168.97秒，143条既有依赖弃用警告**。默认跳过的是显式opt-in PostgreSQL模块，其二十项已由真实专项单独全部验证；本阶段全部验证进程已退出，没有待轮询任务。

方向反思：本阶段把续授信资金承接与贷后风险队列连接起来，使高使用率不再等待扫描、旧使用率信号不再失真，同时保留真实风险和措施责任，直接提升客户使用时的可解释性。没有把企业风险简单等同于台账余额，也没有扩张新的发布合同。当前证明仍是开发身份、合成业务及本地真实PostgreSQL；客户OIDC、对象存储、批准身份、SLA和真实浏览器验收仍需沿已有工作流补足。下一阶段优先核查额度压降等改变使用率的既有业务操作是否也即时同步预警，以及人工处置与扫描的状态边界；先复现再修改，不预设所有历史预警都应自动关闭。

239恢复上下文：保留全部既有工作树、未跟踪素材及下载文件，不提交/推送、不移动/删除用户文件、不用子代理。本阶段仅修改repository激活中的使用率预警及通用自动闭环返回说明、共用黄金路径、README、用户手册和本记录；没有前端/权限/依赖/迁移修改。`prepare_open_balance_renewal` 增加可选opening_ratio，原调用保持40%；新增完整场景用精确90%边界，先复核司法风险再独立会签，验证新旧使用率预警与风险/任务的不同生命周期。初轮session5389含测试字段错误，修正后生产修复前session21066为3 failed / 100 subtests passed；最终针对性session41264 exit0（73 passed / 426 subtests passed），真实PG专项session85597 exit0（20 passed / 424 subtests passed），默认全量session54742 exit0（1549 passed / 1 skipped / 1712 subtests passed），没有待轮询进程，无新修改无需重复全量。临时PG已停止，日志确认关闭、postmaster.pid不存在；库与工具保留 `/private/tmp/fengkong-postgres-9OgcSo`，本阶段库后缀239，再跑恢复/迁移需另建空目标。下一阶段优先核查额度压降后的即时使用率预警，以及人工处置与扫描边界，先用现有API复现；不批量关闭司法/经营等企业风险或未完成控制条件。真实客户OIDC/存储/批准身份/SLA及真实浏览器证据仍未完成，整体goal保持active。

### 第240阶段：额度压降即时预警与并发处置原子性（2026-10-27）

- 新增完整API场景，以实际审批授信→45%占用→额度压降一半形成精确90%使用率，继续验证人工处置/扫描重开、回款降至80%、风险处置压降到存量余额，以及冻结台账回款后再次压降。初轮session40498除即时预警子测试失败外，夹具误用`/disposition`导致404；修正为既有`/dispose`后、修改生产代码前，session51132 exit1：**3 failed / 1 passed / 101 subtests passed，3.49秒**，独立复现直接压降、处置压降及冻结压降均未即时生成/重新打开使用率预警。人工闭环后生效台账仍触发时扫描重开同一ID是已有行为，不作为缺陷改变。
- 新增真实PostgreSQL两种竞争：同一台账不同目标额度的直接压降，以及同一风险预警的处置压降。复用独立会话真实before_flush同步，在控制审计写入前让双方同时到达实际写事务，不替换业务结果。修复前session40608 exit1：**2 failed，3.57秒**，两种场景均一方200、一方500。原因与第238阶段同类：控制和处置方法在commit异常边界之外提前执行audit/flush。
- 抽出既有90%规则的 `_ensure_utilization_alert`，授信激活、占用、扫描和额度压降共用同一预警类型、严重级别及去重键；合法生效/冻结台账压降时立即检查新分母，零额度安全跳过除法，不改变存量余额和状态。直接控制将完整_apply_control及commit纳入IntegrityError/StaleDataError回滚范围；预警处置将控制、关联事件闭环、预警和审计的全部写入纳入同一异常边界，并沿既有接口返回409。没有自动重做人工决定、修改权限或变更已有人工闭环语义。
- 修复后两种真实竞争session62898 exit0：**2 passed，3.52秒**。核对只有一个目标额度提交、余额和原状态不变、版本只加一、恰好一条严重使用率预警；处置场景仅有一份风险闭环及两项关联审计，直接控制仅有一项审计，旧审计前缀不变、完整哈希链可验证。顺序回归同时核对同一预警ID复用、回款自动闭环、冻结台账压降也即时重开、不能压降到余额以下且失败快照不变、人工处置历史仍在审计中。
- 共用黄金路径新增一项，PG增加两项竞争，模块现二十三项，既有质量工作流运行全模块自然覆盖。页面补一段功能说明，README和用户手册同步阈值、压降分母效应、409刷新重试和人工处置/扫描的区别；只增加说明文字，无新的交互流程、权限、依赖或迁移。

实际验证：针对性API/黄金路径session19521已exit0：**74 passed / 530 subtests passed，20.45秒**。移除内部重复的commit异常分支后执行最终完整验证，临时PostgreSQL17.10先核对data及禁用TCP监听，新建 `fengkong_credit_source_240`、`fengkong_credit_restore_240`、`fengkong_credit_migration_240`，源全迁移exit0。最终专项session85875已exit0：**23 passed / 528 subtests passed / 3 warnings，32.98秒**，无跳过，包含全部新增业务及原备份/附件恢复、历史迁移和竞争。只读结构门禁passed=true、single_head=true、at_head=true、difference_count=0，head仍20261011_0123。临时PG已fast stop，日志确认关闭、postmaster.pid不存在，保留库和工具；compileall与git diff --check通过，前端生产构建exit0。页面变化仅文字与构建验证，不宣称真实浏览器或客户身份验收。

默认全量session81881已exit0：**1550 passed / 1 skipped / 1816 subtests passed，171.13秒，143条既有依赖弃用警告**。默认跳过显式opt-in PostgreSQL模块，其二十三项已由上述真实专项全部验证；本阶段所有验证进程均已退出，没有待轮询任务。

方向反思：本阶段直接消除压降后风险队列延迟，以及并发处置遇到500的不确定性，仍围绕授信可用性和证据一致性。连续发现提前flush异常边界遗漏表明下一步应系统核查剩余贷后写入的事务边界，避免只逐接口重复修补；随后对齐现有真实PG回归与发布门禁所需证据，优先补有事实依据的执行覆盖缺口，不新增孤立模板。当前只证明本地合成业务和真实PostgreSQL受控竞争，不证明客户OIDC、对象存储、正式批准、生产SLA或真实浏览器流程；外部材料仍应沿现有runner接入。

240恢复上下文：保留全部既有工作树、未跟踪素材及下载文件，不提交/推送、不移动/删除用户文件、不用子代理。本阶段修改repository贷后压降预警与控制/处置事务边界、共用黄金路径、PostgreSQL竞争场景、页面功能说明、README、用户手册和本记录，无权限/依赖/迁移变化。最终默认全量session81881 exit0（1550 passed / 1 skipped / 1816 subtests passed），真实PG专项session85875 exit0（23 passed / 528 subtests passed），前端生产构建exit0；没有运行中验证，无新修改无需重跑。临时PG已停止，工具与本阶段后缀240的库保留在 `/private/tmp/fengkong-postgres-9OgcSo`，恢复/迁移再次验证须另建空目标。下一阶段系统检查贷后剩余写入的flush及commit异常边界，以可复现故障确定修复范围，并核查现有CI执行证据。用户询问的截图临时路径已不存在，尚未识别截图文件，不猜测归属、不移动或删除。真实客户OIDC、对象存储、批准身份、SLA及浏览器证据仍未完成，整体goal保持active。

### 第241阶段：风险事件并发回执与贷后复评原子性（2026-10-27）

- 恢复时先实际读取第240阶段session81881最终退出结果，补齐全量统计和恢复上下文，不重复已完成验证。系统检查CreditFacilityRepository的公开写入入口及其辅助查询、审计flush和commit边界，发现风险事件的首次flush、贷后复评的自动闭环查询/审计位于原异常处理范围外。使用完整API授信黄金路径准备真实台账，没有直接伪造完成审批或用SQLite代替PostgreSQL。
- 新增三项真实PostgreSQL竞争：相同来源/外部编号/内容的重复事件、同来源同编号但内容不同的事件，以及同版本不同评级/下次复评间隔的两份人工复评。通过独立ORM会话的before_flush同步真实写入，竞争辅助器同时支持新增和脏记录。修改业务代码前session10300 exit1：**3 failed，4.04秒**；两种事件均为201/500，复评为200/500，明确复现异常边界遗漏。
- 风险接入公开方法统一覆盖内部完整接入事务，包括插入、预警、审计及commit；IntegrityError/StaleDataError均先rollback，再按当前租户、来源及外部编号读取胜出回执。台账及内容完全匹配才返回idempotent=true；不同内容保持409且不能覆盖胜出记录，原有顺序重复内容校验不变。贷后复评将评级、时间、复评到期预警闭环、审计和commit纳入同一冲突处理边界，失败方返回409，不自动重做人工结论。
- 首次修复后session33193到达后置断言，暴露测试夹具的两项问题：经理无审计读取权限（403响应被误当列表），以及UTC审计时间和数据库会话+08:00时间虽相等但文本不同。修正夹具为审计员并明确断言200，以带时区datetime比较同一时间；没有放宽产品权限或改写时间存储。最终三项专项session55605 exit0：**3 passed，4.27秒**。
- 回归核对仅一条事件、关联预警及接入审计，相同重发返回完全相同的事件/预警；同号冲突无部分写入、台账整体不变、胜出事件再次重发为只读且数据库快照不变。复评核对最终评级/时间匹配胜出结果，台账与预警版本只各增加一次，余额/额度/状态/账期不变，旧审计前缀不变并逐项验证完整哈希链。README和用户手册同步说明重发、409及核对方式；没有前端、权限、依赖、迁移或独立发布合同变化。

本轮事务边界核查结论（区分已验证与待验证）：

| 入口 | 当前证据与后续边界 |
| --- | --- |
| 授信激活/续授信、额度交易、授信控制、预警处置 | 既有完整异常边界及真实PG受控并发回归，本轮全模块复验；不扩展为任意隔离级别或吞吐保证 |
| 风险事件接入、贷后复评 | 本轮明确复现并修复三项500，验证幂等或409及写入一致性 |
| 预警确认 | audit.append仍位于原commit异常处理外，且当前路由没有冲突转换；下一阶段优先用真实重复确认/确认对处置复现，尚未修改或声称通过 |
| 延期申请、延期审批、控制条件完成 | 已有局部flush/commit处理，但通知、查询autoflush、关联预警及条件状态竞争需要独立验证；尚未证明完整并发闭环 |
| 租户扫描、全域扫描 | 共用_scan没有统一冲突转换；须区分API重试和后台任务事务所有权，先复现而非直接套用自动重试 |

实际验证：先核验临时PostgreSQL17.10的data目录及TCP禁用，新建 `fengkong_credit_source_241`、`fengkong_credit_restore_241`、`fengkong_credit_migration_241`；旧库保留。源完整Alembic迁移exit0。最终全模块session66935 exit0：**26 passed / 528 subtests passed / 3 warnings，35.81秒，无跳过**，包含全部新增竞争和原黄金路径、备份/附件恢复、历史迁移。只读结构门禁exit0：passed=true、single_head=true、at_head=true、difference_count=0、head仍20261011_0123。临时PG已fast stop成功，日志确认database system is shut down、postmaster.pid不存在，库与工具全部保留。compileall和git diff --check通过。前端没有改动，不额外重复前端构建或声称浏览器验收。默认后端全量session75142已exit0：**1550 passed / 1 skipped / 1816 subtests passed，171.27秒，143条既有依赖弃用警告**；默认跳过显式opt-in PostgreSQL模块，其二十六项由上述真实专项全部验证。全部本阶段验证进程已退出。

方向反思：本阶段把风险上游重发和人工复评的确定性直接落实到数据库与审计证据，继续服务企业评级、授信和贷后操作可用性。系统检查形成明确剩余项，避免把重复的异常修复当作所有贷后事务已安全。现有CI运行整个PG模块，将自动包含新增三项；当前workflow通过pytest退出后写passed=true，尚无逐项执行/跳过证据，后续应核查能否严格证明恢复与迁移真的执行，而非增加新孤立模板。仅本地合成数据真实PG验证，没有远端Actions、客户OIDC、对象存储、批准身份、SLA或浏览器验收证据，整体目标未完成。

241恢复上下文：保留全部历史工作树、未跟踪素材与下载文件，不提交/推送、不移动/删除、不用子代理。本阶段修改backend/repository.py的风险事件接入完整异常边界及复评事务范围、tests/test_postgres_business_regression.py的竞争辅助器和三项业务测试、README、用户手册及本记录，无前端/权限/依赖/迁移变化。修复前session10300为三项500；首轮修复后夹具的审计身份/时区断言已纠正，最终专项session55605为3 passed，完整PG session66935 exit0（26 passed / 528 subtests passed），默认全量session75142 exit0（1550 passed / 1 skipped / 1816 subtests passed）。没有待轮询任务，无新修改无需重复全量。临时PG已停止，库后缀241及工具保留 `/private/tmp/fengkong-postgres-9OgcSo`，恢复/迁移再次执行须新建空目标。下一阶段优先处理既有PG CI执行证据：`.github/workflows/platform-quality.yml` 位于仓库根（非demo子目录），业务步骤目前pytest后静态写passed=true；模块在缺少POSTGRES_RESTORE_DATABASE_URL或POSTGRES_MIGRATION_DATABASE_URL时可跳过单项且pytest仍exit0，pilot_readiness对postgres_business当前仅检查布尔passed。应以实际测试执行结果证明确实运行核心场景/恢复/迁移、无skip，而非仅检查退出码，不增加孤立模板。之后继续上表的预警确认、延期/条件及扫描并发边界，先复现。真实客户OIDC、对象存储、批准身份、SLA、远端CI及浏览器验收未完成，整体goal保持active。

### 第242阶段：PostgreSQL逐项执行证据与跳过阻断（2026-10-27）

- 核查现有质量工作流确认：原业务步骤在pytest退出0后静态写入passed=true，恢复/历史迁移缺少配置时各自pytest.skip仍可exit0；pilot_readiness只检查布尔passed。先新增两项反向断言并运行，实测 **2 failed，0.45秒**：旧布尔证据、声明两项跳过但passed=true的证据都被旧门禁错误接受。不是假设远端CI已发生失败。
- 新增与现有流程直接连接的 `scripts.postgres_business_evidence` 执行入口；只有显式RUN_POSTGRES_TESTS=1及配置的真实PostgreSQL引擎只读探针成功后才运行固定完整模块。pytest钩子采集每个收集项的setup/call/teardown、重复报告、排除、收集错误和子测试结果。退出码、逐项状态、汇总计数和十三类必需场景最低覆盖（当前共26项）独立交叉检查；skip、deselect、collect-only、xfail/xpass、清理失败、漏跑、重复、失败子测试均不能判通过。新增测试会随完整模块自动收集，场景覆盖约束不依赖只看总数。
- 执行输出只包含固定模块相对标识、状态、整数计数和固定失败码；不保存断言文本、子测试上下文、连接串或业务资料，不安全的节点标识也不进入结果。未授权/错误目标或连接失败保持未通过；输出使用新文件独占创建，不覆盖成功或失败的旧尝试。该入口沿用原一次性源库数据清理约束，不连接客户库或自动新建/覆盖业务库。
- workflow去掉静态passed=true，改为调用采集入口；原always封套和上传步骤继续保留成功/失败结果。pilot_readiness使用无pytest依赖的纯校验函数重新检查执行记录，旧布尔格式失效，不能兼容性地放行；通过的readiness项附带实际执行计数。仍沿用封套提交/租户/批次/签名校验，不增加新的发布模板或孤立审批流程。README同步正式命令、失败保留、直接pytest退出码局限及旧证据重跑要求。
- 新增33项采集/门禁回归，其中真实pytest子进程观察通过、跳过、失败、teardown失败、失败子测试、deselect、xfail、xpass和collect-only，核对敏感断言与上下文不进入JSON；还覆盖计数矛盾、布尔冒充整数、缺恢复/迁移场景、重复记录、错误类型及未显式授权/重复输出文件。既有readiness与客户独立复核交接的合成夹具改为明确的完整执行记录，未放宽原业务判断。针对性session54945 exit0：**94 passed，1.86秒**。

真实验证：核验临时PostgreSQL17.10的数据目录及TCP禁用，新建三个后缀242的专用库，完整源迁移session67447 exit0。先用同一源库故意不提供恢复与迁移连接，经新入口运行完整模块，session15132 **exit1**：内部pytest为 **24 passed / 2 skipped / 528 subtests passed，25.21秒，原始exit_code=0**，采集器正确输出passed=false、postgres_execution_incomplete，而不是沿用pytest的0。恢复及迁移目标尚未使用。再补齐两个全新空目标及pg_dump/pg_restore工具，经同一入口运行，session84624 **exit0：26 passed / 528 subtests passed / 3 warnings，39.83秒，无跳过**，原始exit_code=0、全部setup/call/teardown通过、collection_errors/deselected/not_run/失败或跳过子测试均为0。

两份真实执行文件保留 `/private/tmp/fengkong-pg-evidence-242-eg6oAF/`：missing-dependencies.json和complete-execution.json；各自沿既有evidence_envelope命令生成missing/complete下的postgres-business-regression.json，source明确为local-postgres-regression、不是远端Actions。实际build_report消费后分别得到failed和passed；通过分支的整体pilot仍incomplete，缺依赖分支为blocked，没有把缺失客户OIDC等证据补成通过。两份封套通过现有verify_release_artifact_safety --strict；这仅为既有明显敏感字段/绝对路径检查，不替代客户DLP。只读数据库结构门禁passed=true、single_head=true、at_head=true、difference_count=0、head仍20261011_0123。workflow YAML及40段shell语法、compileall、git diff --check通过；临时PG已fast stop成功，日志确认关闭、postmaster.pid不存在，库/工具保留。默认后端全量session91620已exit0：**1585 passed / 1 skipped / 1816 subtests passed，182.93秒，143条既有依赖弃用警告**。默认跳过的是显式opt-in PostgreSQL模块，其二十六项已通过上述独立完整运行；本阶段全部验证进程退出，无待轮询任务。

方向反思：本阶段把前面累积的真实业务回归接入可核验的发布证据，消除“缺少真实依赖但被汇总为通过”的具体缺口；仍围绕企业评级/授信可交付和客户试点，不是继续扩张模板。验证只证明本地真实PostgreSQL与合成业务的执行、既有封套/门禁兼容，不证明远端Actions、客户OIDC/对象存储、批准身份、生产SLA或浏览器验收。下一阶段回到已登记的预警确认与处置并发边界，先在真实PG复现；客户配置到位时仍沿已有runner补齐外部证据，不用本地passed替代客户验收。

242恢复上下文：保留全部历史工作树、未跟踪素材及下载文件，不提交/推送、不移动/删除、不用子代理。本阶段新增scripts/postgres_business_evidence.py（纯校验导入无pytest/DB副作用，显式CLI才执行真实PG）和33项采集回归，修改pilot_readiness、仓库根.github/workflows/platform-quality.yml的业务执行命令、readiness/交接合成夹具、README和本记录；无业务API、前端、权限、依赖、迁移变化。旧格式反向复现2 failed；针对性session54945 exit0（94 passed），真实缺配置session15132 exit1（pytest本身exit0、24 passed / 2 skipped），完整session84624 exit0（26 passed / 528 subtests passed），默认全量session91620 exit0（1585 passed / 1 skipped / 1816 subtests passed），无待轮询任务。证据及两份封套保留 `/private/tmp/fengkong-pg-evidence-242-eg6oAF/`，已实测既有门禁分别failed/passed及脱敏检查通过；不能称为远端CI或客户验收。临时PG已停止，242三个库与工具保留 `/private/tmp/fengkong-postgres-9OgcSo`，重跑恢复/迁移需新空目标和新输出文件。下阶段优先第241阶段表中的预警确认（audit提前flush在catch外）及确认对处置竞争，随后延期/控制条件/扫描；若增加PG用例，新入口会自动全量收集，必需场景基线REQUIRED_SCENARIOS只在业务验收范围有意调整时更新，不能为了失败缩减覆盖。真实客户OIDC、对象存储、批准身份、SLA、浏览器及远端Actions仍未完成，整体goal保持active。

### 第243阶段：预警确认、处置与审计链并发一致性（2026-10-27）

- 核对确认入口，发现alert修改和audit.append的flush在原commit异常边界外，且路由没有409转换。新增六项真实PostgreSQL竞争：同一预警同时确认、同台账不同预警争用一条审计链，以及持续监控/冻结两种处置分别先于/后于确认提交。全部通过完整API黄金路径准备台账和合成司法风险；before_flush仅同步真实写入，不替换业务或SQL结果。控制处置暂停在首个写入前，避免测试自行持锁再等待另一请求造成假死锁。
- 修改生产代码前session42647 exit1：**4 failed / 2 passed，7.37秒**。同预警和不同预警确认均出现200/500，处置先提交时落后的确认两种都返回500；确认先提交时旧版本处置已有409和完整回滚，没有把已正常行为算作本轮修复。
- 确认把状态、确认人/时间、审计和commit全部纳入IntegrityError/StaleDataError处理。先完整rollback，再按当前租户重新读取预警：已确认/已闭环返回其已保存结果，不重复写入或自动覆盖闭环；仍待确认时明确报并发冲突，由路由转换409；已不存在保留404。原接口不新增版本参数，不改变权限或“确认不等于风险解除”的语义。页面使用返回状态，若已闭环则提示“预警已由其他操作闭环，当前结果已更新”，不再统一称本次已确认。
- 修复后六项session30716 exit0：**6 passed，6.80秒**。重复确认返回完全相同回执及仅一项审计；不同预警竞争只提交一项，另一项409，重试后按序形成第二项，整条审计链逐项验证。处置先提交时迟到确认返回已闭环结果，数据库快照不变，风险事件及冻结状态保留；确认先提交时旧处置409且没有部分控制，刷新后重试成功，确认历史、闭环依据、事件状态和审计链连续。重复读取已确认/已闭环回执不改变持久化记录；只确认不会自动解除司法风险。
- 六项场景加入现有执行证据的必需覆盖，当前十五类最低32项；另加两项反向单元回归，证明即使其他计数自洽但缺确认/处置场景也不能通过。新入口和既有workflow自然全量执行，没有新建发布流程。README及用户手册同步说明重复确认、已闭环回执、409重试和确认/处置的职责区别；前端仅按已返回状态调整通知，无新控件、依赖、权限或迁移。

实际验证：核验PostgreSQL17.10 data目录和TCP禁用，新建 `fengkong_credit_source_243`、`fengkong_credit_restore_243`、`fengkong_credit_migration_243`，源完整迁移session19809 exit0。最终通过第242阶段同一执行采集入口运行全模块，session30647 **exit0：32 passed / 528 subtests passed / 3 warnings，41.93秒，无跳过**；逐项阶段全部通过，deselected、not_run、collection_errors及失败/跳过子测试均为0。真实原始文件与既有封套保留 `/private/tmp/fengkong-pg-evidence-243-flNj2P/`，source明确为local-postgres-regression；既有pilot_readiness消费该封套得到postgres_business=passed、整体pilot=incomplete，未伪造缺失客户证据。封套通过现有artifact safety严格检查。只读结构门禁passed=true、single_head=true、at_head=true、difference_count=0、head仍20261011_0123；临时PG已fast stop，日志确认关闭、postmaster.pid不存在，库及工具保留。前端生产构建exit0，compileall及git diff --check通过；没有声称真实浏览器交互验证。默认后端全量session72489已exit0：**1587 passed / 1 skipped / 1816 subtests passed，172.78秒，143条既有依赖弃用警告**；默认跳过显式opt-in PostgreSQL模块，其三十二项由上述真实专项全部验证。本阶段全部验证进程退出，无待轮询任务。

方向反思：本阶段解决操作台中真实的并发500、虚假确认提示和审计冲突响应，保留风险处置与授信控制的业务含义；新增验收直接进入现有发布证据，未扩大孤立治理模板。当前实测是合成业务、开发身份与本地真实PostgreSQL受控顺序，不是生产负载或客户验收。下一阶段继续此前登记的控制条件延期申请、审批、完成与扫描的事务边界，重点核对条件完成后是否可能留下新的待批延期，先复现再决定修复范围。客户OIDC、对象存储、批准身份、SLA及真实浏览器仍须沿已有客户runner补齐，整体目标保持active。

243恢复上下文：保留全部历史工作树、未跟踪素材及下载文件，不提交/推送、不移动/删除、不用子代理。修改repository确认完整异常边界、路由409转换、页面按当前结果提示、PG竞争辅助器（支持不同路径）及六项新场景、现有执行证据必需覆盖和两项反向用例、README/手册/本记录；无权限、依赖、迁移变化。修复前session42647 exit1（4 failed / 2 passed），修复后session30716 exit0（6 passed），最终执行采集session30647 exit0（32 passed / 528 subtests passed），默认全量session72489 exit0（1587 passed / 1 skipped / 1816 subtests passed），前端构建exit0，无待轮询任务，无新修改无需重复全量。真实执行文件/封套位于 `/private/tmp/fengkong-pg-evidence-243-flNj2P/`，已实测既有门禁passed且整体试点仍incomplete、脱敏检查通过；不是远端CI或客户验收。临时PG已停止，243后缀源/恢复/迁移库及工具保留 `/private/tmp/fengkong-postgres-9OgcSo`，再次恢复/迁移需新空目标和新证据文件。下阶段核查request_control_extension、review_control_extension、complete_control_condition及_scan，重点复现延期申请读到pending后与完成条件竞争的交错，避免已完成条件仍留待批延期。旧局部flush/commit处理不等于完整并发安全；扫描还有后台事务所有权，不能直接重试人工操作。真实客户OIDC、对象存储、批准身份、SLA、浏览器及远端Actions仍未完成，整体goal保持active。

### 第244阶段：控制条件延期、完成与预警确认的事务一致性（2026-10-27）

- 延期申请原来只读取条件版本，未写父条件；完成条件与新延期交错时，两种提交顺序都能出现条件completed却遗留pending延期。审批完成后原待批通知仍unread。另实测确认先提交、落后完成在审计flush关联预警时返回500。新加八项真实PG竞争，修改前session5466为 **5 failed / 3 passed，10.59秒**；其中驳回不递增父条件版本是本轮新增聚合保护要求，不能冒称原来驳回本身500；已有正常409的交错也明确保留。
- 申请、批准、驳回均使父条件版本增加一次，完成与新申请/审批争用同一版本，落后方409并完整回滚。三种公开操作把查询autoflush、通知、关联预警、审计及commit纳入统一IntegrityError/StaleDataError边界；不自动重做人工决定。审批同时关闭原待批通知；完成仍取消待批延期、闭环对应条件预警及任务，保留其他控制条件与余额。申请/审批成功后调用方必须刷新条件版本，现有前端已reload，无需改动页面。
- 六种延期申请/批准/驳回与完成顺序，另两种完成与确认顺序，验证失败后完整行快照不变、刷新后可重试、仅一份完成审计/取消通知、原审批通知已读、其他条件仍pending、额度/余额不变、审计链连续。修复后专项session88768 **8 passed，10.24秒**；针对性默认回归session77016 **193 passed / 552 subtests passed，38.13秒**。执行采集基线加入两类最低6+2项及缺失场景反向测试，当前17类、40项；README和用户手册同步业务语义。

完整验证：三个244后缀一次性PG库，源完整迁移成功。真实采集session74265 **exit0：40 passed / 528 subtests passed / 3 warnings，59.65秒，无跳过**；逐项阶段通过，collection_errors/deselected/not_run及失败/跳过子测试为0。raw和既有封套保留 `/private/tmp/fengkong-pg-evidence-244-6iLVrO/`，实际execution_error为null，build_report得到postgres_business=passed、整体pilot=incomplete；封套strict安全检查通过，仅声明local-postgres-regression。只读schema检查passed=true、single_head/at_head=true、difference_count=0、head仍20261011_0123。默认全量session19551 **exit0：1589 passed / 1 skipped / 1816 subtests passed，191.93秒，143条依赖弃用警告**；默认显式跳过PG模块，另有上述40项真实执行。compileall与git diff --check通过，无本阶段前端改动，不声称浏览器验收。

方向反思：本阶段直接保证人工授信措施的完成、延期审批、通知和预警可一起提交/回滚，解决真实操作冲突与悬空待办，新增验收进入既有发布门禁，没有增加孤立治理页面。所证明的是开发身份、合成业务及本地真实PG的受控并发，不是客户身份、生产负载或客户验收。客户OIDC、对象存储、批准身份、SLA、远端Actions及真实浏览器证据仍待现有runner采集，整体目标未完成。

244恢复上下文：保留历史脏工作树、未跟踪素材与下载文件，不提交/推送、不移动/删除、不用子代理。全部本阶段测试进程已退出，40项真实证据与门禁已验证。临时PG `/private/tmp/fengkong-postgres-9OgcSo` 仍运行（仅socket，TCP禁用，port56439，userplatform），源/恢复/迁移库均244后缀；为紧接扫描竞争验证暂保留运行，后续阶段结束需fast stop核验并记录。244恢复/迁移库已使用，不能覆盖重跑，完整重跑须新建空目标。下一阶段检查_scan与完成/延期审批竞争，区分租户API、全域scan和commit=False外层事务所有权；先真实复现，不能简单自动重试人工决定或把失败扫描当成功。用户截图临时文件不可读取，已如实说明并请重发；未据此移动或清理任何文件。

### 第245阶段：旧扫描与控制条件更新的版本保护及受控恢复（2026-10-27）

- 真实复现：扫描已经读到pending逾期条件、尚未查询预警时，另一独立请求完成条件或批准未来截止日的延期；旧扫描随后读取到resolved预警，按旧条件快照重新打开，且没有修改父条件，不触发版本冲突。租户扫描、全域调度和外层commit=False三种入口、两种业务操作共六种交错均实测失败。初轮session85154为5 failed / 1 passed（其中一项为测试错误租户键）；补齐入口session77897为8 failed / 2 passed（其中两项是人工扫描身份缺sla:scan权限导致未进入竞争，不能算生产缺陷）。夹具已改用API返回的租户和有权限的dev-operations，没有扩大权限。
- 扫描修改或新建控制条件预警时，也校验并递增它所依据的父条件版本；升级督办如果已经flush并保护父版本，不重复递增。没有实际变更的重复扫描不增加条件版本。这样条件完成/延期批准先提交时，旧扫描不会重开预警，也不能追加成功扫描证据；失败结果保留原期限、条件、延期及预警。扫描、查询autoflush、审计和commit统一捕获IntegrityError/StaleDataError并转业务并发冲突；commit=True由扫描回滚，commit=False保留外层事务所有权，由既有SLA编排统一回滚及登记执行结果。
- 贷后扫描和运营人工SLA扫描将该冲突转409；全域调度沿既有失败事件/通知/租约结束流程记录failed，不静默跳过或自动重做人工决定。真实恢复测试经retry_failed_sla_scan重新扫描最新状态，成功后两份失败通知resolved，重复恢复被拒绝。最初新增恢复断言误用read（系统既有闭环为resolved），已修正断言，没有修改通知业务语义。
- 新增八项真实竞争（tenant/manual/scheduler/all_transaction × complete/approve）及两项外层事务归属/无变化扫描测试；核对失败后的完整业务行快照、没有成功扫描事件、外层之前写入一起回滚、成功commit=False不提前提交、升级可正常保存及重复扫描不使页面版本失效。专项session66263 **10 passed，14.03秒**，补充恢复断言后session93824 **2 passed，4.08秒**；默认针对性session59286 **195 passed / 552 subtests passed，42.28秒，71条既有依赖弃用警告**。采集覆盖基线新增两类最低8+2项，当前19类、50项，增加两项缺失场景变异测试；README和用户手册同步。无前端、依赖、权限或迁移变更，compileall和git diff --check通过。

完整验证：新建245后缀源/恢复/迁移三个专用PG库，源完整迁移session50910 exit0。真实采集session78365 **exit0：50 passed / 528 subtests passed / 3 warnings，75.16秒，无跳过**。实际raw检查passed=true、execution_error=null、collected/passed均50；collection_errors/deselected/not_run/失败及跳过子测试均为0。沿既有evidence_envelope生成封套，source为local-postgres-regression；build_report实际消费得到postgres_business=passed、整体pilot=incomplete，未伪造缺失的客户或容器证据。两份文件保留 `/private/tmp/fengkong-pg-evidence-245-ycaZiX/`。封套通过verify_release_artifact_safety --strict；只读schema检查passed=true、single_head/at_head=true、difference_count=0、head仍20261011_0123。临时PG已fast stop，日志确认database system is shut down，postmaster.pid不存在，244/245及旧库、工具和证据保留。默认后端全量session78590 **exit0：1591 passed / 1 skipped / 1816 subtests passed，192.92秒，143条既有依赖弃用警告**；默认跳过的是opt-in PG模块，其五十项另有上述完整真实执行。本阶段无前端变动，不重复构建或声称浏览器验收；compileall与最终git diff --check通过，全部验证进程已退出。

方向反思：本阶段修复旧扫描覆盖人工措施闭环的实际产品缺陷，并把失败、恢复、通知和不可提前提交的事务归属接入真实依赖发布证据，直接服务贷后操作和试点可靠性。没有扩张新页面、重复模板或审批层。不能由控制条件竞争通过推断所有扫描都具备一致性：一般授信预警仍依赖扫描早先读取的台账版本，高使用率/复评/续授信与扫描的交错需独立复现。后续先核查这些有明确触发的剩余项；客户配置可用时优先沿既有客户runner采集OIDC、同源工作区、对象备份恢复、部署身份与SLA证据。本地PG合成业务不代替真实客户身份、生产负载、远端Actions、浏览器验收或发布批准，整体目标未完成。

245恢复上下文：保留全部历史脏工作树、未跟踪素材及下载文件，不提交/推送、不移动/删除、不用子代理。改动repository扫描完整异常边界及条件预警父版本保护、credit_facilities与operations扫描路由409转换、十项PG专项、既有执行采集两类覆盖及两项缺失变异、README/手册/本记录，无前端/依赖/权限/迁移变化。session66263十项专项通过，session93824补充两项受控恢复通过，session59286针对性195通过，最终真实采集session78365五十项通过，默认session78590为1591通过；没有待轮询任务，无新代码无需重复全量。临时PG `/private/tmp/fengkong-postgres-9OgcSo` 已停止，245三个库及证据 `/private/tmp/fengkong-pg-evidence-245-ycaZiX/` 保留；再次恢复/迁移需新建空目标和新输出文件。下一阶段复现一般台账扫描与回款/贷后复评/续授信之间的旧台账快照问题，重点查看_execute_scan、_ensure_utilization_alert和_ensure_alert是否能在父台账已更新后重开无效预警；先真实复现，避免把所有轮询都改成递增版本或自动重试人工命令。真实客户OIDC、对象存储、批准身份、SLA、浏览器及远端Actions仍缺可核验证据，整体goal保持active。

### 第246阶段：台账预警扫描与回款、复评、续授信及关户的一致性（2026-10-27）

- 修改生产代码前，新增八项真实PG竞争，在扫描读取台账后、查询预警前暂停，独立API完成回款/复评/续授信/关户再恢复扫描。session23584 **8 failed，10.19秒**：回款结清仍重开高使用率、复评完成仍重开旧复评逾期、续授信承接后仍重开旧台账高使用率、零余额关户后仍新开临期预警；每种都覆盖租户扫描与全域调度，旧代码分别返回200或记录completed。没有替换SQL或业务结果。
- 根因是通用预警的新建/重开没有参与父台账版本保护。现在扫描只在新建/重开通用预警时递增所依据的台账版本；到期已经改变状态并flush的台账沿用其既有版本保护。与回款、复评、续授信、关户争用旧版本时，沿第245阶段统一异常边界完整回滚，租户API返回409、全域调度保留failed及故障通知。不自动重做人工决定，不改变余额、额度、评级、有效期或审批结论，没有变更的重复扫描不递增版本。
- 修复后八项专项session8497 **8 passed，10.77秒**。再加入两项相反顺序：扫描先新开/重开仍有效的预警，在途旧版本回款/复评409、完整快照无变化；刷新后原命令可成功，回款只入账一次、预警闭环、审计链逐项重算连续。十项合跑session52424 **10 passed，11.78秒**。扫描先提交只使台账版本+1，无变化重复扫描不使页面版本反复失效；原交易号回执和续授信余额守恒另有验证。
- 新十项直接进入既有采集入口，新增两类最低8+2项及两项漏跑变异，当前21类、60项必需覆盖。README和用户手册说明版本刷新与扫描冲突行为；无前端、依赖、权限或迁移变动。compileall、git diff --check通过。

首轮完整验证发现共享黄金路径仍以扫描重开预警前的台账版本提交回款，按新契约正确409。PG采集session75780 **exit1：1 failed / 59 passed / 525 subtests passed，108.42秒**；默认全量session29821 **exit1：1 failed / 1592 passed / 1 skipped / 1813 subtests passed，240.33秒**，均只失败在test_limit_reductions_immediately_update_utilization_alerts。共享场景已改为刷新版本，明确断言只增加一次，并先验证旧版本回款409且完整快照不变，再以新版本继续合法回款及后续冻结/压降，未放宽生产保护。更新后真实PG专项session97575 **1 passed / 105 subtests passed，2.38秒**。现有前端scan成功后本来就await reload，无需改页面。

失败raw保留 `/private/tmp/fengkong-pg-evidence-246-CmsudV/complete-execution.json`，封套保留failed/postgres-business-regression.json，实际门禁postgres_business=failed、pilot=blocked，未覆盖或改成passed。已使用的恢复/迁移246库保留，另新建空246_retry后缀恢复/迁移库。源完整迁移session93474 exit0。文件名核查只找到.env.example与客户配置模板，没有发现已落地的客户runner配置，不能以模板代替客户验收。

最终完整验证：真实PG采集session68695 **exit0：60 passed / 529 subtests passed / 3 warnings，116.18秒，无跳过**；raw的collected/passed均60、execution_error=null，collection_errors/deselected/not_run/失败或跳过子测试均0。成功raw与封套保留complete/下，实际build_report得到postgres_business=passed、整体pilot=incomplete；失败和成功两份封套均通过strict artifact safety检查（仅明显敏感字段和绝对路径检查，不替代客户DLP）。只读schema门禁passed=true、single_head/at_head=true、difference_count=0、head仍20261011_0123。默认全量session22195 **exit0：1593 passed / 1 skipped / 1817 subtests passed，256.83秒，143条既有依赖弃用警告**；默认跳过opt-in PG模块，其六十项由上述真实执行全部验证。compileall及最终git diff --check通过；无前端变动，不重复构建或声称浏览器验收。临时PG已fast stop成功，日志database system is shut down、postmaster.pid不存在，全部库/工具/失败及成功证据保留，没有待轮询验证任务。

方向反思：这一组阶段从真实业务冲突及发布证据出发，修复人工操作被旧扫描覆盖、错误成功与孤立预警，直接保证企业授信和贷后操作可靠性。第241阶段登记的风险接入、复评、确认、延期/完成及扫描边界已有对应真实PG证据，不能因此宣称所有并发或生产负载已验收。回看产品方向审计，继续无边界扩张治理与通知会延迟客户接入；下一阶段应转向现有客户验收执行链的可执行性与真实浏览器/OIDC/备份适配缺口，优先使客户能部署、登录并验证黄金路径，避免把新的孤立模板当交付。当前本地受控PG和开发身份不能替代客户OIDC、对象存储、批准身份、SLA、远端Actions及浏览器证据，整体目标未完成。

246恢复上下文：保留全部历史脏工作树、未跟踪素材与下载文件，不提交/推送、不移动/删除、不用子代理。修改repository._execute_scan通用预警的父台账版本保护（仅新开/重开）、十项PG竞争、共享黄金路径扫描后的版本刷新与旧命令拒绝断言、采集两类覆盖及两项缺失变异、README/手册/本记录，无前端/权限/依赖/迁移变化。修复前session23584八项失败，修复后session8497八项通过、session52424十项通过；首轮PG session75780与默认session29821均只失败于共享黄金路径旧版本，更新后专项session97575通过，最终session68695为60 passed / 529子测试，默认session22195为1593 passed / 1 skip / 1817子测试。全部进程已退出，无新代码无需重复全量。证据 `/private/tmp/fengkong-pg-evidence-246-CmsudV/` 保留失败根raw、failed封套及complete下成功raw/封套，门禁实测分别failed/passed且成功分支整体试点仍incomplete。临时PG `/private/tmp/fengkong-postgres-9OgcSo` 已停止，source_246、restore/migration_246和restore/migration_246_retry均保留；重跑恢复/迁移必须新空目标及新输出。下一阶段核查frontend现有oidc-client-ts会话和客户runner提供的浏览器/备份命令是否具备可执行、可复现的验收路径；本轮文件名检查未发现实际客户配置，前端package.json也没有Playwright/e2e脚本，不能推断已有真实浏览器验收。先检查现有适配合同和运行能力，优先复用已有runner、预检、摄取、签名与门禁，不新造并行审批流程或把本地结果包装为客户验收。整体goal保持active。

### 第247阶段：可执行 OIDC 浏览器验收适配器与隔离演练（2026-10-27）

- 核查客户 runner、现有前端 oidc-client-ts 会话和证据合同：runner 已能执行客户命令、检查新输出并摄取，但项目没有可执行浏览器 OIDC 入口，原 auth 单测只 mock 认证库。本阶段补充 scripts/customer_oidc_browser_adapter.cjs，沿用原 runner、摄取、签名和门禁，不新增审批流程，不生成 execution receipt 或发布批准。
- 适配器实际点击前端机构登录、在已配置 issuer 单源表单填写从环境注入的凭据，观察 authorize/callback/token POST 的 code/state、客户端、精确回调及有效 verifier 对应 S256 challenge；真实后端 /auth/me 必须匹配 subject、tenant、client 和单一角色。等待实际时间与页面自然刷新，确认真实 refresh grant 200、access token 更新和身份不漂移；不伪造时钟、过期时间或会话内容。
- 用三个隔离浏览器 context 验证代表性权限：风控读取审计200、客户经理读取审计403但读取客商200；两租户各自独有业务 ID 先本租户读取200，再双向跨租户404。真实退出需观察 IdP 请求及退出回调、本地用户会话删除、登录按钮和无 bearer 的 /auth/me401。不将这组读取检查外推为全部权限/资源已隔离；退出不证明旧 access token 撤销或所有 IdP SSO 会话失效。
- 配置严格检查字符串/对象类型、角色/主租户/异租户/不同 subject、凭据环境引用、窗口、未知字段及 URL。客户路径只接受非本机 HTTPS（明确拒绝127网段、0网段、localhost及子域和常见IPv6 loopback）；rehearsal 只接受127.0.0.1 HTTP及独立目标。配置为绝对路径非符号链接普通文件且不超过64KiB；输出独占创建、0600、旧结果不覆盖。异常仅固定阶段码，未执行保持not_run，不输出凭据、token、原始响应、URL查询、HAR或截图。
- 新增 scripts.oidc_browser_rehearsal，在独立临时目录和随机loopback端口启动合成RSA/JWKS IdP、完整Alembic迁移的临时SQLite真实API及真实Vite前端，前后端均oidc模式。IdP夹具执行一次性code/S256、refresh轮换和退出；临时数据库/存储环境显式覆盖并不继承客户连接/凭据。只保留脱敏状态与计数，结束停止服务并清理自己创建的临时运行目录；原项目库、下载文件及旧证据不动。
- 本地输出使用 oidc-browser-rehearsal-v1、evidence_scope=local-synthetic-rehearsal，不使用客户oidc-e2e-evidence-v1。回归同时用实际浏览器输出及独立全通过夹具验证现有客户摄取器拒绝该schema。客户正常入口仍要求pilot/production及真实HTTPS配置；本轮没有执行客户路径或签发客户通过证据。
- 新增客户配置模板、OIDC浏览器验收指南，并更新README/试点Runbook：覆盖三账号/两租户材料、单步表单、IdP客户端/回调与refresh准备、Node/Playwright/浏览器预装、绝对路径接入、真实等待与外层timeout、检查范围和MFA/联邦需定制的限制。没有增加产品运行依赖、修改前端/后端业务代码、迁移或默认认证策略。

实际验证：离线Node合同最终 **78 passed，无跳过**，覆盖缺失/错误类型、URL/loopback/角色/租户/凭据、重复输出保护、配置符号链接及固定脱敏错误。pytest相关执行链/预检/校验/摄取/workspace/新适配器最终session90749 exit0：**100 passed / 5 skipped，2.78秒**；五项为默认明确opt-in的真实浏览器，不将跳过当通过。随后/并行显式浏览器专项最终session92804 exit0：**7 passed，86.25秒，无跳过**，其中两项为合同/schema隔离、五项为真实浏览器success/deny-refresh/deny-logout/wrong-tenant/wrong-password。success真实观测3次登录、3次PKCE兑换、1次刷新、1次退出，六项检查全通过；四个负向均adapter退出1、正确阶段failed、后续未执行项not_run，pytest验证预期失败而通过。

演练开发中如实保留两次失败：session83182（pytest-137）在刷新失败，合成IdP错误改变auth_time，客户端正确拒绝；修正夹具保持原登录时间。session37923（pytest-138）其余五项通过但退出失败，夹具错误强制可选logout state；按现有客户端协议允许缺state，不修改平台退出逻辑或放宽回调检查。首轮五场景合跑session78345为7 passed /86.09秒；补强负向计数/后续not_run断言与最终版本校验后，session92804再次完整通过。失败结果未改写成成功。

最终证据保留 /private/tmp/fengkong-oidc-browser-247-QHCyMq/，results.xml及pytest下各场景的oidc-browser-rehearsal.json、summary.json。成功两份JSON通过strict artifact safety，范围仅明显敏感字段键/绝对路径，不代替DLP。node --check、Python compileall、git diff --check通过。只读进程核查没有本轮adapter、临时uvicorn或oidc-rehearsal Vite遗留；没有待轮询任务。无业务/PG代码改动，不重复第246阶段60项PG或全量1593项，不声称它们本轮重新执行；本轮直接运行真实前端浏览器，未额外构建发布包或运行远端Actions。全部历史工作树保留，没有提交或推送Git。

方向反思：交付风险从“有认证代码”推进到“有可重复执行的真实前端/后端登录验证及客户适配入口”，直接帮助客户部署、登录和确认权限边界。没有扩张新治理页面、通知功能或重复证据模板。合成IdP只证明本地集成，不能证明客户商业IdP/MFA/TLS、PostgreSQL生产负载、对象存储、批准身份、SLA或远端CI已验收，整体目标仍未完成。下一阶段应优先把内置OIDC适配器的配置/依赖预检接入原runner诊断，并核对既有客户CI的凭据注入及预装工具路径，避免客户运行到浏览器才发现缺配置；保持不执行客户脚本/不联网的离线诊断边界。随后围绕已有备份恢复合同补可执行适配与失败保护，复用既有PG恢复证据而非重复制造发布流程；有客户配置时优先实跑客户验收。

247恢复上下文：保留全部历史脏工作树、未跟踪素材和下载文件，不提交/推送、不移动/删除用户文件、不用子代理。新增CJS浏览器适配器、Python本地合成IdP/真实API+Vite演练、Node78项合同及pytest7项（5项opt-in浏览器），新增配置模板和验收指南，更新README/Runbook/本记录，无运行业务/前端/迁移/依赖变更。session90749为100 passed/5 skip，最终真实session92804为7 passed/86.25秒。证据 /private/tmp/fengkong-oidc-browser-247-QHCyMq/，先前失败pytest-137/138的result在系统pytest临时目录仍保留但后续pytest轮换可能清理；不能将失败当成功或称客户验收。全部本轮服务进程已退出，无新代码无需重复本轮测试。Node/Playwright使用本机预装包通过NODE_PATH指定，Chrome指定可执行路径，机器路径未写入产品代码。现有.github/workflows/customer-evidence.yml只注入通用CUSTOMER_OIDC_ADAPTER_CREDENTIAL，不自动安装Playwright或注入本模板六账号凭据，客户须按指南实际注入；下一阶段核查/完善原runner的内置OIDC静态诊断和CI接入，不能假定已有客户环境配置。真实客户OIDC/对象备份/批准身份/SLA/远端Actions仍缺证据，整体goal保持active。

### 第248阶段：OIDC离线接入诊断、CI凭据映射与浏览器配置版本绑定（2026-10-27）

- 核查第247阶段交付后的实际缺口：原runner预检只识别通用可执行命令和Python脚本，不核对CJS浏览器配置、三账号凭据、Playwright/core或浏览器；既有Customer Evidence工作流只注入一个通用OIDC凭据。没有客户配置或远端通过证据，本阶段完善同一执行链，不新建验收/发布流程。
- 新增scripts/customer_oidc_setup.py并接入inspect_runner_setup，识别内置CJS调用，返回固定oidc_browser_*检查及修复建议：脚本绝对路径/参数、配置非符号链接普通JSON及64KiB上限、合同字段、非本机HTTPS及不同origin、账号角色/租户/不同subject、三组用户名密码引用、选择器、刷新窗口与外层timeout。使用runner配置范围，不依赖继承环境的目标/租户；签名私钥本就不会传给child，预检也拒绝把该私钥作为浏览器凭据引用。
- 预检仅读取本机文件，不启动Node/npm/适配器、不导入JavaScript、不创建证据或网络socket。按脚本安装目录（解析符号链接）的祖先node_modules和绝对NODE_PATH查找Playwright/core，检查入口、包名和同版本声明；浏览器检查显式绝对可执行文件或core manifest对应revision的常见平台headless-shell缓存，支持绝对PLAYWRIGHT_BROWSERS_PATH、0及默认缓存。非标准布局/平台override需显式浏览器路径。不把文件存在外推为代码完整性、解释器/系统库兼容、CSS有效或登录通过。
- 根.github/workflows/customer-evidence.yml映射模板六项用户名/密码secret和浏览器配置相对路径、包/浏览器/缓存变量；不自动安装Node/Playwright/浏览器或修改客户environment保护。保留通用自定义适配器凭据、受保护手动执行、备份显式授权、串行与固定工件上传边界。
- CI选择内置入口时，新增浏览器配置的当前commit普通blob原始字节核验，预检后再次比较。未纳入版本、修改、符号链接、绝对路径、穿越和缺凭据均在执行前阻断。check模式不写副本；execute给原runner提供已核验字节的独立0600临时快照，完成后清理，不重新读取后续被改写的checkout配置、不上传配置。自定义其他入口不要求浏览器配置；没有提交/推送项目Git。
- 顺带修复CJS合同的两处实际静态边界：localhost末尾点现在也识别为本机；opaque引用与凭据变量名不允许结尾换行（避免JS的$锚点将末尾换行误认为合法）。同步Node回归；正常真实浏览器流程重新验证，没有放宽检查或更改产品认证策略。
- README、OIDC浏览器验收指南与试点Runbook同步静态诊断范围、工具文件检查局限、六secret和变量映射、所选commit浏览器配置与快照、客户实际预装/批准责任。无前端、业务后端、迁移或运行依赖变化。

验证过程：首批session9645为152 passed/5 skip、CI专项session29433为11 passed。扩大畸形输入后session95678 **1 failed /228 passed /5 skipped，11.83秒**：包含NUL的脚本路径在解析真实安装路径时触发ValueError，导致预检抛异常而非结构化阻断。已拒绝NUL调用并在文件路径解析边界安全返回不可用，不回显异常或路径。修复后最终相关session22453 exit0：**229 passed /5 skipped，11.79秒**；覆盖执行/签名/配置预检、摄取、CI和新OIDC检查，其中显式RUN_OIDC_DEPENDENCY_CHECK=1实际读取本机预装Playwright/core及Chrome文件，并用禁止Popen/socket断言证明依赖检查不执行程序或网络。五项skip仅为未在该轮启用的浏览器场景，不能算通过。

Node合同最终 **80 passed，无跳过**。显式真实浏览器session14009 exit0：**7 passed，87.81秒，无跳过**（两项合同/schema隔离、五项真实浏览器成功及拒绝刷新/拒绝退出/错误租户/错误密码），成功观测3次登录、3次PKCE兑换、1次刷新、1次退出；四个负向仍按预期阻断。证据 /private/tmp/fengkong-oidc-browser-248-cGDEBl/，含results.xml及pytest下各场景脱敏payload/summary，仍为本地合成schema而非客户验收。工作流YAML用系统Ruby YAML解析成功；项目Python与Node未安装yaml解析包的两次尝试如实失败，未为此安装依赖或把静态字符串断言替代解析。compileall、node --check、git diff --check通过。只读进程核查没有本轮adapter、临时uvicorn或oidc-rehearsal Vite遗留，全部任务退出。未重复无改动的PG60项、全量后端1593项或前端发布构建，不声称这些本轮重跑或远端Actions已经运行。

方向反思：本阶段让客户首次接入能在运行浏览器前定位具体缺项，并将其配置与执行版本绑定，减少“文档能写、CI不能跑”和检查后配置漂移的交付风险；直接服务部署登录与证据可核查性，没有增加治理页面或新的审批层。真实客户凭据/IdP/TLS/对象存储/批准身份/SLA及远端CI仍未具备可验证结果，不能由本机文件和合成浏览器推断客户验收或生产可发布。下一阶段转向已有备份恢复合同的可执行适配与失败诊断，优先复用真实PG备份/恢复/附件/迁移与黄金路径证据，明确获准隔离恢复目标和对象备份边界；有客户配置时沿现有runner实际执行，不重复制造模板。

248恢复上下文：保留历史脏工作树、未跟踪素材、下载文件，不提交/推送、不移动/删除用户文件、不用子代理。新增customer_oidc_setup和对应静态/CI测试；修改runner接入离线诊断、customer_evidence_ci核验浏览器配置并提供0600快照、根Customer Evidence workflow六secret及工具变量、CJS末尾点/换行校验、Node两项回归和README/Runbook/指南/本记录。无前端/业务后端/迁移/依赖变化。最终session22453为229 passed/5 skip且实际预装依赖文件检查通过，Node80通过，真实session14009为7 passed/87.81秒；全部进程已退出，无新代码无需重跑本轮验证。证据 /private/tmp/fengkong-oidc-browser-248-cGDEBl/，第247阶段证据也保留。下一阶段查看已有backup-restore-evidence合同、scripts.customer_evidence_runner及真实PG恢复测试，补实用适配与失败保护，不能连接/清空客户库或把本地恢复伪装成客户对象存储验收。当前CI配置仍需客户实际准备commit内浏览器配置、六secret、预装工具与environment审批；本轮只更改工作流代码，没有配置GitHub或运行远端。真实客户OIDC/对象备份/批准身份/SLA/远端Actions仍缺证据，整体goal保持active。

### 第249阶段：PostgreSQL与本地附件实际备份恢复适配器（2026-10-27）

- 新增 scripts.customer_postgres_backup_adapter，读取严格版本化配置与环境URL，要求本次execution ID授权、客户target/tenant、固定迁移身份、源/目标system identifier、数据库及角色。比较实际数据库OID，拒绝同物理库URL别名。目标须独立、离线、无其他连接且无public relation/function/type、额外schema/extension；持有同适配器协调锁，不清库、不create/drop、不upgrade/stamp。任意客户端仍可在检查后接入，运维需在整个窗口隔离目标。
- 源REPEATABLE READ/READ ONLY，导出同一快照执行pg_dump及全部public表的行数/内容SHA-256指纹；全量资料按元数据大小/指纹复制源→私有归档→新恢复目录，拒绝路径穿越和符号链接。pg_restore使用single-transaction/exit-on-error/no-owner/no-privileges；恢复前后核对dump hash，逐表内容和附件必须一致。
- 源与恢复均只读检查实际迁移head和ORM结构；对当前租户指定已存决策核验输入/资产/结果hash，按冻结管线、模型、规则及指标实际回放且结果一致。此smoke不启动API、不新增用信/回款，不代替客户完整恢复环境验收。配置与输出独占保护，不覆盖旧尝试；工具使用受限环境，不继承PGSERVICE/PGOPTIONS/签名密钥。
- 成功客户输出沿用backup-restore-evidence-v1五检查，本地显式rehearsal使用postgres-backup-rehearsal-v1及local-synthetic-rehearsal，摄取器拒绝其作为客户证据。固定阶段失败码、不回显路径/SQL/凭据。私有database.dump、objects和checksums.json含业务数据且覆盖全部租户，根0700/文件0600，不上传证据工件。
- 原runner通用化失败投影，备份失败仅保留已知failed/not_run检查名及固定建议；零退出但passed=false仍失败，非零保持失败，不交付此前部分通过封套。同步workspace旧合同及敏感数据保护测试。
- 新增24项配置/附件单元测试、3项显式opt-in真实PG专项、11项备份诊断回归，配置模板及验收指南；更新README/Runbook。无业务前后端、迁移或依赖变动。标准CI专属备份配置快照、URL/工具变量映射及离线预检尚待下一阶段接入。

验证如实记录：最初真实session30111为3 errors，原因是完整迁移会预置tenant，夹具错误要求tenant=0；改为检查业务表为空，不清空旧库。随后session4315为3 passed/3 warnings/3.48秒。继续核查发现恢复前dump校验误放在dump创建之前，已移至第二次空目标检查后、pg_restore之前；passed=True仅在连接上下文完整退出后设置，异常明确false。最终使用三个全新库重新迁移和验证，session61094 exit0：**3 passed /3 warnings，3.65秒**。实际快照/三附件恢复、schema与固定回放通过，源业务快照不变；有独立函数的目标、已恢复目标复用及同物理源库别名均拒绝，旧数据保留。

相关回归session64777 exit0：**257 passed /1 skipped，13.56秒**，包含备份/runner离线诊断/执行/CI/OIDC配置/摄取/客户payload合同；跳过的是显式opt-in的预装OIDC依赖文件检查，无OIDC代码改动，不重跑浏览器。Python compileall、git diff --check通过。首轮与重试证据保留 /private/tmp/fengkong-backup-adapter-249-wbtpWE/；最终证据 /private/tmp/fengkong-backup-adapter-249-final-CEiEef/（results.xml、pytest各场景result及私有合成归档）。归档不是待上传交付物。

临时PG位于 /private/tmp/fengkong-postgres-9OgcSo，仅Unix socket、port56439、TCP禁用。新source_249_final、restore_249_final、function_249_final及早先249各库全部保留；恢复目标不可复用。session stop已正常退出且postmaster.pid不存在。没有提交/推送Git，没有移动/删除用户文件或下载材料。用户“这些文件”截图临时文件已失效，已说明项目自身位于Downloads/ai coding/fengkong，未能识别截图文件，不自行整理。

方向反思：本阶段补上客户部署后最关键的可恢复性执行入口，复用现有证据摄取和门禁，不扩展新治理页面。全库恢复、附件完整和冻结授信决策一致性已有本地实际证据；仍不能据此宣称客户商业IdP/S3、RTO/RPO、批准身份、SLA或远端CI通过。下一阶段应把本入口静态配置/工具预检、所选commit配置快照及当前执行授权接入原Customer Evidence流程，避免客户运行时才发现缺变量；外部配置到位后优先实跑，不把合成结果包装成客户证据。整体目标保持active。

249恢复上下文：保留历史脏工作树、未跟踪素材和下载文件，不提交/推送、不移动/删除、不用子代理。备份入口/模板/指南、两类测试、原runner备份诊断及README/Runbook/本记录完成；24单元、257相关回归/1 skip、真实最终3项均已通过，全部进程退出。PG保留上述目录与source/restore/function_249和_249_final数据；若重跑完整专项须新source及两个新空目标、新输出，不能清空复用。无新代码不重跑旧全量1593项或PG60项。下一阶段从customer_evidence_ci.run_ci、customer_evidence_runner.inspect_runner_setup与根Customer Evidence workflow检查备份接入，参考OIDC已实现的Git blob核验与0600快照，复用原流程，不制造新通过合同。客户真实配置/批准/S3/SLA/远端Actions仍无证据。

### 第250阶段：备份离线诊断、CI版本快照与当前执行授权（2026-10-27）

- 新增 scripts.customer_postgres_backup_setup，接入原inspect_runner_setup，识别内置Python模块调用，固定backup_*检查覆盖调用/PYTHONPATH、普通JSON及64KiB限制、两个URL引用、连接环境、固定迁移head、严格配置合同/目录、工具文件和执行权限、外层timeout。使用runner自身target/tenant/execution/deployment范围，不相信继承环境的旧范围；仅本机文件读取，不连接PG、不执行工具/客户代码、不创建输出或证据。文件存在不证明工具版本、依赖、实际库身份/空库、空间、对象一致性或SLA。
- 离线检查不要求提前批准恢复：授权缺失时该项not_configured且optional，仍可configured；已给错误execution则失败。用于验证配置的临时范围不会返回或变成执行授权，实际run_backup依旧要求当前ID。测试明确确认configured后运行时仍拒绝缺授权。
- 原Customer Evidence CI对内置备份配置新增所选commit普通Git blob及原始字节核验，预检后再比对。拒绝缺路径、未跟踪、修改、符号链接、绝对/穿越。check模式无快照/执行/上传；execute使用核验字节的0600临时快照，和OIDC配置可同时冻结，结束/异常均清理临时副本，不读取后来改写的checkout文件、不上传配置。
- CI清除继承的CUSTOMER_BACKUP_RESTORE_AUTHORIZED，只有mode=execute且原authorize_backup=true时才绑定当前gha-run-attempt；不能通过继承旧编号跳过原显式执行开关。根工作流映射CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH、CUSTOMER_POSTGRES_BIN及模板两个URL secret；不安装PG工具、不配置客户私网/对象目录/目标库/environment保护，不生成客户批准。
- 核查发现源/目标SQLAlchemy默认主机可能为Unix socket，而工具默认TCP127.0.0.1；URL缺主机时存在身份检查与实际操作端点不一致风险。现在SQL检查和pg_dump/restore共用单一规范端点，省略时两边均127.0.0.1:5432；拒绝多主机、非法端口/控制字符以及配置或实际进程的PGSERVICE/PGSERVICEFILE/PGHOSTADDR/PGOPTIONS改向。URL明确的socket/主机和端口保持支持；新增13项端点/环境保护回归并再跑真实恢复。
- 配置诊断捕获SQLAlchemy畸形URL异常；输出目录父路径严格解析，发现缺父目录或递归符号链接即阻断，不到运行时才mkdir失败。新增静态/CI/混合双快照及授权测试，全部使用合成配置/工具和pytest临时Git来源，不提交项目Git。README、Runbook、备份指南已同步实际变量、操作与局限，保留上一阶段历史记录。

验证过程：首批session12727为2 failed/53 passed，两个快照测试夹具遗漏显式backup开关且错误假定run ID；按真实fixture223/attempt2及明确授权修正，未放宽产品保护，session49611为55 passed。加入混合快照及授权不外溢后session27833为311 passed/1 skipped。畸形边界扩测session47087为1 failed/312 passed/1 skipped：Python3.14的resolve(strict=False)保留递归父路径，诊断错误configured；已严格核对新输出父路径，补缺父目录案例，session9765为314 passed/1 skip。

端点/连接环境保护后最终相关session88357 exit0：**331 passed /1 skipped，14.80秒**；skip仍仅显式opt-in预装OIDC依赖文件检查。本轮未改OIDC执行逻辑，不重复浏览器或全量1593/PG60测试。新建source_250完整迁移至20261011_0123和两个全新空restore/function_250，真实session27862 exit0：**3 passed /3 warnings，3.79秒**，覆盖实际快照/附件/逐表校验/冻结决策回放、源不变和误目标拒绝。warnings为既有TestClient与Alembic配置弃用提示。Ruby工作流YAML解析、Python compileall、JSON模板解析及git diff --check通过。

证据保留 /private/tmp/fengkong-backup-adapter-250-YySqsl/：unit-results.xml、postgres-results.xml及pytest下各result和私有合成归档；JUnit显示unit tests332/failures0/errors0/skipped1，PG tests3/failures0/errors0/skipped0。XML含本机运行元数据，私有归档含合成业务内容，不作为待上传客户工件。所有第249/247/248旧证据不动。

临时PG仍使用 /private/tmp/fengkong-postgres-9OgcSo，确认TCP禁用；本轮已正常fast stop，postmaster.pid不存在。source_250、restore_250和function_250及所有旧库保留，不清空复用。无本轮待轮询进程、没有项目Git提交/推送、无业务前后端/数据库迁移/运行依赖变动，没有移动/删除下载或用户文件。

方向反思：已把“能手工执行恢复”推进为“客户受控流程能预检、固定版本、明确授权并调用真实恢复”，直接服务可部署/可恢复交付，继续复用原摄取和发布门禁。后续优先补恢复后完整业务API验证及实际客户接入，不增加新的审批或证据层。当前本地实际结果仍不是客户商业IdP/S3、RTO/RPO、批准身份、SLA、远端Actions通过；代码未提交，不能声称远端已具备本轮新实现。外部验收仍需客户批准的运行环境和配置，整体目标保持active。

250恢复上下文：保留全部历史脏工作树、未跟踪素材、下载文件，不提交/推送、不移动/删除、不用子代理。完成customer_postgres_backup_setup、新静态/CI测试、runner预检接入、CI配置快照/当前授权、根workflow四变量/secret映射、adapter规范单端点及隐式改向拒绝、13项适配器安全测试与指南/README/Runbook/本记录。最终session88357为331 passed/1 skip、session27862真实PG3 passed；无新修改不重复全量或浏览器。证据 /private/tmp/fengkong-backup-adapter-250-YySqsl/；PG已停且保留source/restore/function_250及全部249旧库，重跑模块须新源/两个新空目标/输出，不复用或清库。下一阶段先核查现有tests.test_postgres_business_regression恢复后API/授信用信回款断言与新adapter固定回放差距，优先复用并补全恢复后业务API及资料授权下载验证；只有明确批准的隔离合成恢复库才允许写入，不对客户生产额度做写入测试，不把rehearsal schema改成客户通过合同。标准CI代码已接入但客户runner/工具/所选commit配置/URL secret/environment reviewers仍须实际准备；无远端运行或真实客户配置证据，不凭空生成通过材料。

### 第251阶段：恢复后真实业务 API、授信操作与资料下载核验（2026-10-27）

- 复核原真实PG测试的恢复后API能力与备份入口的冻结回放差距，新增独立只读工具 scripts.restored_business_probe。capture通过源API读取一条已完成审批、其关联评级/授信/同步决策和全部样本资料，保存0600私有引用及内容指纹；verify要求独立确认的规范JSON SHA-256，不接受替换样本ID，核对原审批—客商—评级—决策关系、评级及决策内部hash、额度/余额/账期/交易、资料元数据和全部实际下载正文大小/SHA-256及响应头。所有客户请求为GET，不启动服务或创建业务记录。
- scope/runtime验证实际tenant/client、PostgreSQL、迁移head及目标运行环境；pilot/production须非本机HTTPS和OIDC，production须实际production，rehearsal限本机development。匿名读取同一授信和其中一份附件均须401；不据此宣称完整角色矩阵或双向租户隔离通过。无代理/跳转、JSON4MiB/文档20MiB/最多100文档限制，错误仅固定阶段码，后续not_run；私有输入64KiB、独占新输出及0600保护。诊断无客户证据schema，release_authorized恒false，原摄取器拒绝其作为backup/workspace通过材料。
- 扩展原显式opt-in真实PG备份专项：先启动独立源uvicorn采集基准并停止，再实际dump/restore及附件复制，启动只连接恢复库与恢复附件的独立uvicorn，通过真实HTTP核验。错误租户、临时移走及等长损坏合成恢复附件均如实失败；finally恢复附件后核验通过，源库及只读阶段恢复库的完整业务快照均未变。仅在该合成恢复库进行用信1.25、回款0.25、重复幂等、旧版本409、超额422、角色403和新决策/审批；最终余额1.00、4条交易、版本+2、账期/原审批不变，新审批第二次同ID且幂等。写入后原基准核验在facility失败，证明能识别内容漂移。源及私有归档不受这些写入和附件故障注入影响。
- 新增操作指南 docs/restored-business-api-verification.md，README、备份指南、试点Runbook同步入口和边界。顺序GET不具跨请求事务快照，应在业务静默窗口采集并备份；内容一致不能证明API连接的物理库，运维须独立核对恢复映射；该样本不覆盖全系统、S3、RTO/RPO或所有业务分支。私有引用、hash、源/恢复进程日志和归档均不上传客户工件，不伪造客户执行或批准。

验证：首批离线工具42项通过，补客户目标/流量限制/异常脱敏后相关session14457 exit0：**192 passed，1.12秒**。真实session50479 exit0：**3 passed /3 warnings，7.54秒**，JUnit确认tests3/failures0/errors0；warnings仍为既有TestClient/Alembic弃用。收尾发现runtime.scope为null/list/string会AttributeError，新增3项先复现失败（session9b33e1），补显式对象类型校验后最终sessiona329a3 exit0：**195 passed，0.70秒**，JUnit确认tests195/failures0/errors0/skipped0。该补丁只拒绝异常响应格式，正常真实HTTP路径已由先前专项验证；不为此重复备份或清库。compileall、git diff --check通过，无前端、业务后端、迁移或依赖变动。

证据保留 /private/tmp/fengkong-restored-api-251-en2MgQ/：unit-results.xml、unit-results-final.xml、postgres-results.xml和pytest各场景报告。source-capture/restored-api/attachments-corrected及synthetic-write-summary为本地合成通过；wrong-tenant、missing-attachment、corrupt-attachment及business-changed-after-synthetic-write为预期负向失败，不改写为passed。source-expectations、数据库归档、附件和进程日志仍为私有材料，不提交或上传。

临时PG /private/tmp/fengkong-postgres-9OgcSo仅Unix socket、port56439，已正常fast stop并确认postmaster.pid不存在；源/恢复API进程已随上下文退出。source/restore/function_251及全部249/250旧库、下载材料、用户文件均保留。没有项目Git提交/推送或文件整理。用户再次询问下载目录文件的截图已失效，已如实说明无法识别具体名称及项目目录本身位于Downloads，未据猜测移动/删除。

方向反思：本阶段从“能还原数据库”推进到“恢复后关键评级/授信内容和附件可读取、隔离合成环境能继续办理业务”，直接服务客户试点可用性，沿用原backup/runner/发布门禁，没有增加并行审批或证据层。客户真实IdP、S3、受控runner、批准身份、恢复时限、SLA及远端Actions仍无实跑证明，整体目标保持active；不以本地绿色测试声称市场交付完成。后续应优先降低真实客户接入成本并补实际依赖缺口，而不是反复新增治理页面或重复已有回归。

251恢复上下文：保留全部历史脏工作树、不提交推送、不移动删除用户文件/旧库/历史证据、不用子代理。本阶段脚本、50项工具测试、增强真实PG3项、README/三份指南及本记录完成，最终相关195 passed；真实PG3 passed，全部进程退出。证据目录与私有边界如上，临时PG已停且所有库保留。无新正常逻辑变化不重复旧全量1593/PG60/OIDC浏览器或真实备份；如必须重跑备份专项，需全新源和两个空目标、新输出，不能清空复用。下一阶段先结合现有客户试点流程及对象存储配置检查实际剩余缺口，复用原runner/摄取/门禁；真实外部配置缺失时明确列出待客户提供的环境事实，不伪造实跑或新增替代通过合同。

### 第252阶段：S3资料错误语义、读取流回收与业务失败保护（2026-10-27）

- 从恢复验收反查实际对象存储实现，发现S3ObjectStorage.get直接把NoSuchKey暴露为ClientError，本地FileNotFoundError约定没有落实到S3；资料下载、核验和报告中的缺失保护因而可能变成500。下载响应Body也没有关闭。新增SDK协议测试首先真实复现4项失败（session381db5）：3类404响应未按文件缺失处理、成功读取后底层流仍打开。测试使用botocore Stubber，不访问任何真实桶或客户端点。
- S3 get现在仅在明确NoSuchKey且HTTP404同时匹配时转FileNotFoundError，使资料下载沿用404、资料核验/报告沿用既有业务缺失处理。复核时收紧首版对通用NotFound/404的接受：这些也可能来自错误端点/代理，最终必须按不可用而非认定对象缺失。AccessDenied、NoSuchBucket、通用404/NotFound、NoSuchKey配错误HTTP状态、服务故障、连接失败及读取中断均规范为ObjectStorageUnavailableError；put/delete也统一转换SDK/网络异常，不自动重试或删除。
- 应用为该特定异常提供固定503响应和reason_code=object_storage_unavailable，不输出桶名、对象键、端点、SDK消息或凭据。get使用finally关闭Body，成功、正文不完整、读取超时及底层OSError均验证关闭。已经完整读取但与资料元数据大小或SHA-256不符，继续沿用409而不是伪装成服务故障；本地存储逻辑保持原语义。底层SDK自身的既有重试策略未调整，此处“不自动重试”指平台不新增业务上传/删除重试。
- 新tests/test_storage.py最终30项，覆盖真实SDK协议形状/参数、7类服务错误×3操作、连接中断、流成功/失败回收和重复删除。原ApiTest新增3项S3业务测试，使用实际路由及隔离SQLite元数据，SDK响应合成：下载404/409/503/成功恢复，匿名请求在存储读取前401，失败没有下载hash头，资料hash/审核状态/row_version不变；上传put拒绝503且无新元数据；核验get拒绝503且未批准、未改元数据、未追加成功审核审计。SDK测试不是实际S3服务验证。
- README、用户手册8.2和试点Runbook更新用户处理说明及边界。明确上传响应中断不能保证远端未写入；元数据失败时仅尝试清理，存储不可用可能留下孤儿对象，需核对而不是重复上传/盲删。未引入自动修复、重写指纹、新证据类型、审批层、依赖或数据库迁移。

验证过程：初轮SDK修复26 passed；首轮联合API因命令未显式development/dev触发既有安全默认值，在收集阶段拒绝缺OIDC配置（session13660），未连接客户环境，随后按项目测试规范设置开发身份及隔离数据库，session46442为31 passed /11 subtests passed /67 deselected。相关回归session38781为176 passed /34 subtests passed。最后收紧模糊404分类并补服务错误场景后，最终session13319 exit0：**180 passed /34 subtests passed，33.10秒，1条既有Starlette/TestClient弃用警告**；范围包含全部ApiTest、SDK存储、验证附件、报告签发、信用报告、资料预检/比较/补件SLA、启动默认值、恢复只读工具和workspace探针。JUnit确认tests214（含34子场景）/failures0/errors0/skipped0，compileall及git diff --check通过。未为合成SDK错误语义改动重跑旧1593项、PG60、OIDC浏览器或真实备份。

证据保留 /private/tmp/fengkong-s3-storage-252-C0fSR3/results.xml（首轮176项）及results-final.xml（最终180项），为本机合成测试报告，不是客户S3/备份证据。没有安装额外工具、启动新服务或连接外部S3；第251阶段临时PG仍已停，postmaster.pid不存在，所有旧库/私有归档/下载材料和历史证据不动。没有项目Git提交或推送，没有整理、移动或删除用户文件。

方向反思：本阶段直接修复客户日常资料上传、核验和下载在S3部署下的真实缺陷，改进故障可解释性及失败时业务状态保护；没有继续扩张治理页面或制造合成通过证据。整体仍处于客户试点接入和真实依赖验收推进中，客户商业IdP/S3、批准身份、RTO/RPO、SLA和远端Actions未实际验证。下一阶段优先核查现有对象存储验收/执行合同与本机S3兼容服务联演能力，补实际服务协议验证或客户可执行接入缺口；结果必须明确区分本地合成服务与客户环境，不因没有客户配置而生成假的正式通过或新替代合同。

252恢复上下文：本轮完成第251阶段收尾与第252阶段S3修复，两个阶段上下文已保存；始终保留脏工作树，不提交推送、不移动删除用户文件/旧库/历史证据、不用子代理。新存储错误类及三个操作异常归一、get流finally关闭、main特定503处理、30项新SDK测试、3项ApiTest、README/手册/Runbook完成。最终相关180 passed/34 subtests passed，前阶段195回归和真实PG3项结果另见251；全部进程退出。S3当前缺失判定仅NoSuchKey+404，通用404/NotFound不能改成资料缺失。仅SDK合成响应，无客户S3实跑或网络服务结果。下一阶段先读现有object_storage执行回执字段、storage配置和已有依赖验收入口再决定实现，优先真实协议与业务可用性，不重跑无关全量，不新增平行审批。若重启真实PG备份专项须新源及两个新空目标/输出，不能复用或清空现有251/250/249库。整体目标保持active。

### 第253阶段：真实S3兼容服务、独立API与故障联演（2026-10-27）

- 核查object_storage原执行回执：通过仍需保留模式/到期时间、对象锁、下载审计、跨租户拒绝的引用与hash，不能以SDK合成测试替代。本机无Docker/MinIO/Go，MinIO官方下载地址实际HTTP410；从SeaweedFS官方固定4.51 release取得Darwin ARM64归档，仅放本轮/private/tmp，不安装系统或项目依赖。44,107,366字节归档下载首次超时后续传，SHA-256与官方asset digest一致：80000b9ee9129194740d5a766851a536ab8b14c46d18895399fc4bbef2d53c8d。解压仅weed，实际version为4.51/153ab668c99731a6d29492bf6c61d0b4fa701101，二进制SHA-256为1466ba514fdd3f6206411dc4453d6226d4dbe3fd7947f2d8df92e02764e53ca6。
- 新增scripts.s3_service_rehearsal，要求显式确认、规范绝对可执行文件、独立hash和全新输出目录；默认只读核验输入，不执行二进制或连接服务。实际调用只创建本轮本机SeaweedFS及独有桶、合成S3身份、迁移到head的新SQLite、既有合成IdP和三个独立uvicorn API；不接受客户URL/数据库/桶/凭据参数，不继承客户OIDC/S3/AWS/代理/签名环境，AWS共享配置固定为空的本地文件。API启用OIDC签名与真实JWKS读取，使用项目已有合成身份/租户夹具，不声称商业IdP或浏览器OAuth流程通过。
- 实际HTTP验证15项：签名S3就绪、主/另一租户真实读取权限与scope、API上传/直接S3正文与指纹、授权下载、匿名401、有资料读取权限的另一租户404及其列表为空；只删除本轮合成对象后真实NoSuchKey及API404，缩短/等长损坏均409，恢复正文后下载成功；真实有效但无目标桶权限的S3身份AccessDenied，配置该身份的独立API对正常业务身份返回503，上传/核验失败不改资料或增加对象；真实NoSuchBucket导致503；独立风控核验成功且版本+1；强制停止本轮存储进程后API上传/下载503，已有元数据不变；所有进程/身份线程关闭。故障注入不操作客户或历史对象。
- 复用managed_process，只增加可选cwd参数，既有调用仍默认项目根。最终采用SeaweedFS server模式，仅开启master/volume/filer/S3，八个动态HTTP/gRPC端口显式绑定127.0.0.1，关闭遥测、WebDAV、SFTP、MQ、IAM、Iceberg/Lance；避免mini默认管理服务/worker及固定端口。配置每次卷增长1份、最多4卷、每卷32MiB；数据、元数据、凭据和日志都在本轮private目录，默认短Unix socket仍由服务按端口在/tmp创建。根/private为0700，工具写入的配置/身份/日志/摘要0600，不删除旧数据或用户材料。
- 新tests/test_s3_service_rehearsal.py：15项默认离线保护，2项显式opt-in实际服务测试（完整业务路径、就绪检查异常时实际进程回收）。摘要purpose=s3_service_rehearsal、scope=local-synthetic-rehearsal、release_authorized恒false，无客户schema；原backup/workspace校验器拒绝其作为客户材料。输出仅固定检查/失败码、实现/版本/工具hash，私有日志/数据库/凭据/正文不进入工件。README、原试点Runbook和docs/s3-service-rehearsal.md说明准备、实际命令、范围、故障含义及隐私边界；未新增证据类型、审批流程、业务前后端修改、迁移或依赖。

验证过程及真实失败保留：首次CLI（session1403）使用mini，15检查通过；首轮自动专项session46756为17 passed/22.54秒（含15离线+2真实）。查看实际日志发现mini即便admin.ui=false仍启动Admin/worker，因此改server而非声称已禁用这些进程。server首轮session42010为1 failed/16 passed/35.45秒，业务检查到独立核验均通过，service_outage_unavailable失败：服务graceful stop超过12秒；日志还显示pytest长路径Unix socket无效和默认每次7卷超出夹具容量。已不指定长Unix socket路径，按官方scaffold将每次卷增长设1并把容量上限改4；中断场景明确改为对本轮隔离进程模拟崩溃，不再把退出缓慢当业务503失败，也不声称验证了该存储服务的优雅停机或崩溃恢复。

最终真实专项session90839 exit0：**17 passed，19.33秒（15离线保护+2实际服务测试）**，JUnit17/failures0/errors0/skipped0。正常摘要15项passed；故意抛出就绪异常的摘要保留service_ready=failed及后续not_run，测试独立断言进程已退出，不把负向摘要改成passed。最终相关默认回归session80473 exit0：**125 passed /7 skipped，0.89秒**，JUnit132/failures0/errors0/skipped7；7项是未启用的本模块2项真实联演及既有5项浏览器专项，前者已另行真实运行，后者未改浏览器正常行为，不重复运行。覆盖S3/SDK保护、原OIDC适配器合同、执行回执/客户payload、只读恢复工具/workspace和工件脱敏。compileall、git diff --check通过。

证据根 /private/tmp/fengkong-s3-protocol-253-capBSh/：官方归档与weed、attempt-1初轮CLI、pytest-1（mini通过）、pytest-2（server原失败）、pytest-3（最终server正常及故障回收）全部保留；real-service-results.xml、real-service-final.xml、real-service-final-v2.xml及unit-results-final.xml逐次记录不覆盖。各private目录保留合成SQLite、S3数据、身份和日志，仅summary.json为脱敏本地诊断，不能上传整个证据根。最终服务日志没有Admin/worker启动或长Unix socket错误，显示master/volume/filer本机地址和S3所选端口。一次实际lsof观察仅确认当时尚存的两个master监听为127.0.0.1，不把这个瞬时观察扩大成全端口运行时审计。

结束时pgrep精确匹配本轮二进制无进程；最终三个uvicorn PID 18875/18902/18907经只读ps确认无存活，完整流程及失败清理均通过进程上下文结束。临时PG未重启，所有249/250/251库与历史证据仍保留。没有项目Git提交/推送，没有移动/删除用户文件或下载材料；仅联演里对新建合成S3对象执行预先限定的故障操作并恢复正文。

方向反思：把第252阶段SDK错误合同推进为真实S3签名/权限/对象读写与独立业务API实证，改进客户试点交付前发现集成问题的能力，而非新增治理页面。真实服务仅本机SeaweedFS，业务/身份仍合成且数据库为SQLite；客户云S3、对象锁/保留、下载审计、真实批准、商业IdP、恢复时限及远端Actions仍无证据。下一阶段应结合原object_storage回执和客户受控接入方案补实际对象保留/权限与业务下载验收入口，复用现有摄取/签名/门禁，不能将此摘要或合成引用自动填成客户通过。整体目标保持active。

253恢复上下文：保留全部历史脏工作树、未跟踪材料、旧库/证据，不提交推送、不移动删除用户文件、不用子代理。新增s3_service_rehearsal脚本/15离线+2opt-in测试/指南及README/Runbook；managed_process仅新增可选cwd。官方SeaweedFS4.51及hash、所有初轮/失败/最终证据位于上述根；最终真实17项（其中2实际服务）和默认125/7skip通过，全部进程退出。无新修改不重跑旧1593/PG60/浏览器或本轮完整测试。后续若需复跑S3专项，使用相同已核验二进制、RUN_S3_SERVICE_TESTS=1、LOCAL_S3_SERVICE_BINARY及LOCAL_S3_SERVICE_BINARY_SHA256，并分配全新输出/basetemp/XML；不能复用pytest目录，避免pytest清理旧证据。对象锁/保留与客户实际S3仍未验收，下一阶段先核查现有回执约束和客户可执行接入能力，再选择实际缺口，不增加平行审批或伪造正式材料。

### 第254阶段：资料下载实际审计、并发一致性与原发布证据约束（2026-10-27）

- 核查原object_storage执行回执：仍要求真实保留模式/有效期、对象锁、下载审计及跨租户拒绝的引用/hash；客户runner依旧只接oidc/workspace/backup。本轮发现普通资料下载仅校验身份/范围和正文完整性，没有真实下载审计，先修复业务缺口，不创造新的客户证据schema或平行门禁。
- DocumentRepository新增record_download_prepared；通过原document聚合hash链持久追加document_download_prepared。actor为认证subject，payload固定tenant/client/subject、资料/客商/审批引用、资料row_version、大小/SHA-256；不记录令牌、文件名、对象键、正文或底层异常。必须提交成功才返回文件，响应X-Download-Audit-Id/Hash关联持久记录，Cache-Control=private,no-store。事件准确表示“授权及正文校验完成，准备返回”，不宣称客户端已完整收件或存储对象已锁定。
- 存储读取后再SELECT FOR UPDATE重新读取资料并与原metadata逐项比较；并发元数据变化409，PostgreSQL资料行锁串行化下载追加，保留原唯一父hash约束，不增加资料业务版本。SQLAlchemy写入/提交异常回滚并固定503，不返回正文、文件指纹、附件响应头或成功审计头。数据库已提交但确认链路中断时不能凭503断言审计绝不存在，文档明确查询核对、不自动重试。SQLite无同样行锁保证，写竞争应阻断而非放开审计。
- 新增4项API场景：重复下载的真实身份、响应关联与hash链、资料不变/租户隔离；匿名/客商范围/角色/另一租户拒绝无成功事件；append/commit失败无正文且审计回滚；读取期间元数据更新409。增强既有本地/S3缺失、损坏和不可用用例，逐项核对失败审计不变。第一次测试命令缺development/dev导致OIDC配置收集失败，补环境后复现旧实现返回文件/没有审计/忽略并发变化；同时纠正新测试中误用平台管理员查询业务租户及不存在的dev-admin-alt令牌，保持实际租户边界。
- 适配restored_business_probe：全部请求仍为GET、业务内容只读，但下载会追加审计。诊断改为business_read_only=true及download_audit_appends=true，不保留错误的全库read_only声明。恢复专项新增精确快照差异验证：全部表行数、原有资料/授信等已采集关键业务内容及历史审计逐项不变，仅允许本次指定资料、主体及客户端的预期数量事件，并独立验证指纹/完整链。快照覆盖原_database_snapshot所选内容，不扩大成全部表逐字段比较。源capture后才确定备份基线，恢复后首先采集快照一致，恢复API再允许预期追加；错误租户、首份附件缺失/损坏保持全快照不变。旧恢复专项“损坏一份、其余两份可下载”精确允许那两条真实审计，不忽略整表。
- 真实S3联演新增download_audit检查，每次成功下载都通过原审计API核对前缀/新增事件、真实subject/client、当前资料版本、文件hash、响应审计头并复算整链；失败请求前后链不变，另一有audit:view权限租户查不到主租户审计，核验后的下载记录使用新资料版本。新增11项离线反伪造检查（含1正常+10负向）；旧服务协议及失败清理用例保持。
- 新增真实PG六路同时读取后并发下载场景，均200且事件ID独立，业务快照不变、只追加6事件且链无分叉/断链。原scripts.postgres_business_evidence的REQUIRED_SCENARIOS加入该场景；新缺场景负向验证器测试确保不能以旧通过标志绕过。新要求沿用原schema，缺下载审计场景的旧执行摘要须重跑完整当前套件，不将两项专项包装成完整通过证据。
- 新增docs/document-download-audit.md；README、恢复指南、S3指南及试点Runbook同步说明实际语义。阶段251历史记录中的“只读”在本阶段明确为业务只读、审计追加，不重写历史证据。

验证及证据（均实际运行，局部与完整套件存在重叠，不相加冒充独立覆盖）：

- session78155新增API专项：4 passed/2子场景。首次相关回归session73830：171 passed/2 skipped/13子场景，后续增强后由最终回归覆盖。
- session61636真实S3：28 passed/20.87秒，其中26离线、2实际服务；正常摘要16检查passed，故意就绪失败用例仍保留failed/not_run并确认回收。沿用已核验官方SeaweedFS4.51二进制及SHA-256 1466ba514fdd3f6206411dc4453d6226d4dbe3fd7947f2d8df92e02764e53ca6，全部新输出。之后只增加响应缓存头，由最终API回归验证，未无故重跑协议联演。
- session41577 PG专项：2 passed/59 deselected/7.84秒，含六路下载和原真实dump/restore；session25937独立备份入口：3 passed/6.11秒，真实源API采集—备份—恢复API—合成用信回款/新决策审批及失败保护。
- session66845最终相关默认回归：258 passed/2 skipped/564子场景/37.87秒，覆盖API、恢复probe、存储、S3保护、黄金路径、租户隔离、备份适配器及工件脱敏。JUnit824/failures0/errors0/skipped2；两项真实S3已另跑，不是缺失结果。session30255门禁及执行证据回归：125 passed/2.25秒，JUnit125全过。
- session63375通过原收集器完整执行PG：61 passed/529子场景/69.13秒，JUnit590/failures0/errors0/skipped0。postgres-execution.json实际collected61/passed61，其他失败/跳过/未运行/反选/收集错误均0；独立execution_error返回None，新增下载审计场景status=passed。含完整授信黄金路径、并发、恢复和历史迁移往返，不是仅两项专项绿灯。未产生远端Actions或客户批准。
- compileall及git diff --check通过。已有Starlette TestClient与Alembic path_separator弃用提醒保留，本轮未更换依赖。

证据根 /private/tmp/fengkong-download-audit-254-ClJU2z/（0700）：unit-initial.xml、unit-final.xml、gate-unit.xml；s3-first/及s3-first.xml；postgres-first/及postgres-first.xml；backup-first/及backup-first.xml；postgres-complete/、postgres-complete.xml、postgres-execution.json、postgres.log。private下仍有合成凭据/正文/数据库/日志，不得上传整个目录。最初PG启动命令空-h参数无效，未启动；随后使用原postmaster.opts的Unix socket配置成功启动，TCP关闭。

保留新库source_254/restore_254/function_254/restore_business_254，以及完整套件专用source_gate_254/restore_gate_254/migration_gate_254；全部与旧249—251库分开，旧库/证据未动。结束时PG正常fast stop、postmaster.pid不存在；精确pgrep未见本轮weed二进制进程，S3/API日志均有关闭记录（主API22661、受限22713、缺桶22718、备份源23130/恢复23152）。未提交推送Git、未移动删除用户文件，未使用子代理。

方向反思：本阶段补的是客户实际资料访问的责任追溯、恢复后审计完整性和证据门禁覆盖，使试点更可交付；复用原资料/审计/验证链，没有增加治理页面。真实PG与本机S3只是合成依赖验证，客户云S3保留/对象锁、商业IdP、实际批准、恢复SLA及远端Actions仍无证据，整体目标保持active。下一阶段优先核查现有客户对象存储回执可执行验证缺口，围绕实际保留/版本、下载审计及跨租户拒绝提供受控诊断/接入方案；沿用原摄取/签名/门禁，不把本机摘要自动转为客户通过，也不凭配置声明替代服务观测。

254恢复上下文：先读本阶段记录及docs/document-download-audit.md。代码/API、真实S3联演和恢复snapshot断言、原PG执行证据必需场景均已完成并验证；无新修改不重复383相关默认用例、PG完整61/529、S3专项28或备份3。PG与各服务已停，证据/全部新旧库保留。若需重跑完整PG或备份入口，须重新分配全新源/目标/历史迁移库及输出，不复用已填充目标或pytest basetemp；不得清理本轮/历史证据。下步继续真实依赖与客户试点接入，不提交推送、不移动删除用户文件、不用子代理。

### 第255阶段：客户指定S3版本的只读保留状态探针（2026-10-27）

- 重新核查customer_execution_receipt的object_storage合同：passed必须有实际保留模式/未到期时间、锁定/下载审计/跨租户拒绝引用和hash。现有代码只验证这些字段，并无直接查询实际指定S3版本的工具。本阶段实现缺失的实际观测入口，沿用原回执/摄取/签名/门禁，不增客户证据schema或平行发布条件。
- 新增scripts/s3_retention_probe.py及私有配置模板s3-retention-probe-config-v1.json。配置固定批准端点/区域/桶/所属账号、对象键、非null明确VersionId、独立正文大小/SHA-256、制度所需模式/最短到期时间；须独立确认规范JSON hash，不自动选择最新版本，不以ETag/默认桶规则替代对象事实。严格字段、重复JSON键、16KiB上限、绝对规范路径、无符号链接；新输出0600且拒绝覆盖。pilot/production要求非本机HTTPS及12位ExpectedBucketOwner，本机rehearsal才允许不提供owner，并明确输出bucket_owner_enforced=false。
- 探针显式加载本次S3_PROBE_ACCESS_KEY_ID/SECRET_ACCESS_KEY及可选SESSION_TOKEN，客户端隔离共享配置/profile、自定义SDK模型目录、环境端点和代理；自动重试关闭、TLS校验开启。SDK发送前再次限制批准origin与GET/HEAD方法，阻断跳转主机或写入。所有对象请求携带固定VersionId，客户请求均携带ExpectedBucketOwner；不调用STS，也不声称credentials步骤等于独立主体鉴别。
- 实际顺序：GetBucketVersioning=Enabled、GetObjectLockConfiguration=Enabled、指定版本HEAD核对版本/大小/非删除标记/实际保留状态、GetObjectRetention与HEAD一致、流式GetObject核对同版本正文大小/SHA-256，最后再次HEAD和Retention确保模式/期限未漂移且结束时仍未过期。正文最大20MiB，连接/读取及正文预算1—30秒，流始终关闭。缺失/暂停版本控制、无实际对象保留、权限/服务失败、短期/过期/模式不符、错误/删除版本、损坏正文、重查漂移均固定失败码，后续not_run，摘要不含账号/端点/桶/键/版本/凭据/正文/SDK异常。
- 输出purpose=s3_retention_diagnostic、read_only=true、release_authorized=false，无客户schema；只在实际成功后给出保留模式/期限。固定business_download_version_verified=false：当前业务资料元数据尚未固定S3 VersionId，download仍按object_key读取。本探针核验明确指定版本，不证明业务API命中该版本，更不推断GOVERNANCE绕过权限安全、锁删除强制执行、KMS生命周期、持续漂移或备份恢复。原下载审计和跨租户验收仍独立核对。
- 新增tests/test_s3_retention_probe.py：最终66离线保护+1opt-in真实专项。SDK Stubber精确验证每个请求使用固定版本/owner；覆盖模式、时间/大小/版本/正文及前后状态、各步骤AccessDenied、配置/输出/路径/hash、SDK环境隔离、重定向/写入拒绝、流关闭及诊断不能冒充客户backup/workspace。实际专项使用全新本机SeaweedFS4.51/独有锁定桶，CLI成功读取COMPLIANCE保留版本，同键新增无保留版本后明确失败，再按原VersionId读取历史锁定版本成功。
- 初轮离线64中发现AWS_PROFILE仍会被botocore读取：set_config_variable(profile,None)不抑制环境回退。改为仅本Session使用ConstantProvider(None)固定profile/data_path，不修改进程环境；同样修复原s3_service_rehearsal._client，并新增其直接客户端环境隔离用例。该辅助函数仅加可选read_timeout，原默认3秒保持。
- 首次真实专项session40555：64 passed/1 failed/14.03秒。失败发生在夹具首次带版本/保留的PUT，而非探针断言；原3秒超时早于冷卷分配及master/filer成员就绪，日志有cluster0filers/no lock server。未重试这次不确定写入、未复用其目录；夹具初始化改为30秒单次读取等待，探针原8秒预算不变。第二轮session22552：65 passed/24.10秒。随后补真实CLI执行（不只调用函数）及两项额外离线边界，再做最终专项。
- 新增docs/customer-s3-retention-verification.md，说明权限、明确版本/独立hash、实际检查、使用命令、输出范围与下一步缺口；README/试点Runbook同步。模板全部占位值和0字节必须替换，不生成或预填passed执行回执。

最终验证与证据：

- session76848真实专项：tests/test_s3_retention_probe.py + tests/test_s3_service_rehearsal.py共 **96 passed /42.54秒**，JUnit96/failures0/errors0/skipped0，其中93离线检查、3真实本机服务用例（新保留CLI1、原业务S3及失败回收2）。既验证新探针，也回归共享SDK隔离改动对原合成OIDC、上传/下载审计、跨租户、故障处理的实际影响。
- session5591相关默认回归：**154 passed /3 skipped /3.27秒**，JUnit157/failures0/errors0/skipped3。覆盖两类S3工具、客户执行回执/链、runner与工件脱敏；3项opt-in已通过上面的真实执行，不把默认跳过当实跑。没有改业务API、数据库结构或PG门禁，本轮不重复第254阶段的383/PG61或备份3。
- 独立读取最终实际JSON：locked-version-diagnostic及historical-locked-version-diagnostic八步passed、mode=compliance；unretained-version-diagnostic在object_metadata失败，后续object_retention/version_content/retention_recheck为not_run。三者均release_authorized=false、business_download_version_verified=false、bucket_owner_enforced=false；不把本机owner例外扩成客户账号验证通过。
- compileall、git diff --check通过。正式客户云S3、TLS、ExpectedBucketOwner真实服务行为及商业身份未运行，不伪造结果。

证据根 /private/tmp/fengkong-s3-retention-255-2g29pA/：real-first/及real-first.xml保留首次PUT超时，real-second/及real-second.xml保留第二轮成功，real-final/及real-final.xml为最终CLI/原业务联演；unit-final.xml为相关默认结果。新保留夹具retention-service含approved-private-config.json、三份脱敏诊断、identities.json、服务日志和对象数据，外层0700、配置/诊断0600；身份/对象/日志仍为私有材料，不上传整个证据根。沿用已核验SeaweedFS4.51二进制及SHA-256 1466ba514fdd3f6206411dc4453d6226d4dbe3fd7947f2d8df92e02764e53ca6，没有下载或安装新依赖。

结束时精确pgrep未发现本轮weed进程；原业务联演日志API27753/27785/27789均有Finished记录，夹具上下文确认各服务退出。PG本轮没有启动、所有旧库/证据保留；没有移动/删除用户文件，没有Git提交/推送，没有使用子代理。

方向反思：由“填写保留声明”推进为对真实版本/正文/期限的直接观测，是客户交付能力的实际补足；没有用新的治理页面或自造批准替代业务可信性。真实服务验证同时暴露业务目前未固定S3版本的关键缺口，同键的锁定历史版本不能保证按键下载读到它。因此整体目标仍active，下一阶段优先实现资料对象版本固化及读取/审计关联，再把保留观测与业务实际版本串联。先评估新增可空版本字段迁移与现有固定migration_head/备份合同的影响，历史资料不得凭空补版本、不改写旧封套和历史指纹；继续保留现有租户/权限/完整性/失败阻断约束。

255恢复上下文：本阶段新探针/67用例/指南/模板及共享SDK隔离修复均已完成，最终真实96和默认154/3skip通过；3项实际服务已另跑，CLI真执行已验证。不得复用或清理本轮及旧pytest证据，若重跑须全新输出。PG及服务均停，下一阶段从业务S3 VersionId固化缺口开始，不重复无新修改的旧完整测试，不把指定版本诊断当成业务版本已验证或客户已批准。持续不提交推送、不移动删除用户文件、不用子代理。

### 第256阶段：普通资料上传版本绑定、精确读取及恢复保护（2026-10-27）

- 延续255发现的实际业务缺口：仅核验同键历史锁定版本，不能证明业务下载按该版本读取。ObjectStorage.put现在返回实际上传VersionId或None，S3读取/补偿删除支持明确version_id。对固定版本，SDK请求带VersionId且返回版本必须一致；NoSuchVersion/NoSuchKey+404才判定缺失，绝不回退最新对象；权限、版本不符及服务错误维持脱敏503。S3流始终关闭，本地存储拒绝服务非空S3绑定，避免切换后静默降级。未返回版本或字面null保持None，不猜测版本。
- documents增加可空object_version_id；0124增量迁移不回填、不改写旧资料row_version/审计，直接及跨多版本降级均先拒绝丢失非空绑定。SQLite专项实际从0123含历史资料/审计升级、空绑定往返、非空绑定降级至0123/0114拒绝且完整schema不变。原真实PG历史迁移场景增加0124往返，以及独立目标库中带绑定资料的两种降级拒绝，核对public列/索引/约束/物理对象、全表行数与关键内容和head不变。
- 普通资料上传保存实际版本；下载、逐项核验、预检、补件比较、续授信承接、审批资料检查与信用报告附带普通资料检查统一按绑定读取。下载增加X-Object-Version-Id，上传/核验/下载准备事件含实际版本，承接事件同时含来源及新复制对象的不同版本。失败元数据只补偿本次实际版本；锁定/删除拒绝仍需运维核对孤儿对象，不绕过保留。信用报告PDF本体、模型验证附件等其他对象尚未绑定，本阶段不能概括为所有S3对象已固化。
- 补充检查发现续授信承接提交后的响应刷新失败，会进入旧通用清理并删除已持久引用的副本。现先从待清理列表移除已提交资料，后续失败只处理未使用副本；清理前移除本次对象，防止失败删除又被异常处理自动重试。新增四项承接回归：原本地时效/幂等/审批行为、来源版本读取与新版本保存、提交后刷新失败不删除、未使用复制版本删除拒绝仅尝试一次。后两项是合成故障，不声称真实云锁删除已测试。
- 恢复业务probe将可空版本纳入资料元数据指纹，要求实际下载头一致；私有expectation资料清单保持原v1结构，不额外保存VersionId，不改写历史期望或封套。迁移/head/指纹变化需新采集。PostgreSQL+本地附件备份入口在创建归档前拒绝任何非空S3绑定，因为本地目录复制不能恢复S3版本；新增真实PG失败保护场景，未创建归档且源快照不变。当前配置模板head更新0124，历史模板实例/证据不做机械替换。
- 新增docs/document-object-versions.md；README、原Runbook、下载审计、S3保留和恢复/备份指南同步用途、GetObjectVersion/DeleteObjectVersion权限、历史空绑定、迁移/回退、备份范围及运维清理边界。探针仍固定business_download_version_verified=false，因为只访问S3，不直接调用业务API；不借代码支持版本绑定改成虚构已验收。

验证与真实证据：

- 恢复本阶段未完成会话58585：96 passed/3.75秒，覆盖新SQLite迁移、恢复probe及SDK；其报告为migration-unit.xml。先前局部API测试98539确实为2 failed/32 passed，原因是业务适配层把AWS的VersionId关键字传给内部version_id接口。现已修正，S3内部仍使用AWS参数；后续session72011覆盖API/SDK/SQLite迁移/恢复probe，**174 passed /13子场景，15.56秒**，api-migration-final.xml为187/failures0/errors0/skipped0。
- session44447：schema基线与原客户备份适配器/设置/CI默认回归 **100 passed /93子场景，11.81秒**，schema-backup-unit.xml为193/0失败/0错误/0跳过；前端npm run typecheck通过。
- session30059真实S3：**97 passed /66.78秒**，s3-first.xml为97/0失败/0错误/0跳过，含93离线和4实际服务场景：新普通资料版本API、原业务S3与失败回收、原保留CLI。新场景独立签名合成OIDC与真实JWKS、全新已迁移SQLite/API、全新锁定桶：API上传保存实际版本，给原版本加COMPLIANCE保留，同键新增损坏版本，按业务元数据调用保留probe成功，API仍返回原正文并完成核验，版本响应/审计一致；另一租户404且无成功审计。另一个未锁样本删除原版本后，同键最新版本即使正文相同，下载404、核验409，元数据和审计不变。根目录private，诊断/检查摘要不含对象标识且release_authorized=false；没有客户云服务/TLS/owner实跑。
- session2914原完整PG证据收集器：**61 passed /529子场景，76.76秒**，postgres-complete.xml为590/0失败/0错误/0跳过；postgres-execution.json实际collected61/passed61，其他失败/跳过/未运行/反选/收集错误均0，独立execution_error=None。原黄金路径、并发、下载审计、dump/restore及扩展后的迁移保护均执行。本次完整PG在承接最后的异常清理收紧前启动，正常路径不变；该新增异常分支由后述最终承接故障专项覆盖，不把旧PG输出描述为执行了新增故障场景。
- session74511真实备份入口：**4 passed /7.59秒**，backup-first.xml为4/0失败/0错误/0跳过。原源API采集—真实备份/恢复—恢复API及隔离用信回款仍通过，新增带S3绑定源拒绝保护通过。
- session34591最终相关业务回归：**173 passed /564子场景，42.94秒**，business-final.xml为737/0失败/0错误/0跳过。包括全部ApiTest、黄金路径、信用报告、资料预检/比较/补件SLA、租户隔离、验证附件、PG执行证据验证器和工件脱敏；覆盖提交后刷新失败保护。最后收紧失败清理不重试后session63191仅重跑受影响四项承接：**4 passed /77 deselected /2.16秒**，carryover-final.xml。早先三项承接专项session62021（3passed/77反选）保留carryover-first.xml，未用局部反选报告充当完整PG门禁。
- compileall与git diff --check通过；既有Starlette TestClient及Alembic path_separator弃用提示保留，未升级依赖。未无新变更重跑旧全量1535/1593项或商业OIDC浏览器。

证据根 `/private/tmp/fengkong-object-versions-256-YKBwe6/`（0700）保留migration-unit.xml、api-migration-final.xml、schema-backup-unit.xml、s3-first/与s3-first.xml、postgres-complete/与postgres-complete.xml、postgres-execution.json、backup-first/与backup-first.xml、business-final.xml、carryover-first.xml、carryover-final.xml和postgres.log。S3/API/备份子目录仍含合成凭据/日志/正文/数据库/私有归档，不可上传整个目录。沿用已核验SeaweedFS4.51二进制及hash，没有新增下载或系统安装。

本阶段新建source_gate_256/restore_gate_256/migration_gate_256以及source_256/restore_256/function_256/restore_business_256；最后一个未使用且保持空，所有新旧库均保留，不重复填充/清空恢复目标。PG正常fast stop且postmaster.pid不存在，受限环境pgrep读进程列表失败后通过已批准的只读升级重查，精确pgrep未见本轮weed；S3/API上下文正常退出，业务版本API31917、原API32018/32069/32075、备份源32464/恢复32482均有Finished日志。没有运行中测试，没有项目Git提交/推送，没有移动/删除用户或历史文件，没有使用子代理。用户所问截图7eda3703临时文件依然不存在，只确认项目本来位于Downloads/ai coding/fengkong，未猜测具体截图文件或整理下载目录。

方向反思：本阶段直接把客户资料的“上传—核验—实际下载—持久审计—恢复”关联到同一真实存储版本，解决只查保留声明仍可能下载错版本的业务缺口；顺带保护承接已提交文件，属于试点可用性和交付可信性，没有增加平行审批或治理页面。剩余限制必须继续明确：普通历史资料无绑定、其他对象类型尚未固化、S3版本不证明物理桶来源、本地目录备份不支持S3版本恢复、客户商业IdP/云S3/独立批准/RTO/RPO/SLA及远端Actions未真实验收。整体goal保持active。

256恢复上下文：本阶段已完成普通资料版本绑定与上述分层验证/文档。无需无新变更重跑174/100/真实S397/PG61/备份4/相关173或四项承接。下阶段优先核查报告PDF本体、模型验证附件等客户正式证据对象的存储读取和失败补偿，按实际缺口扩展同一版本绑定机制；不要新增平行schema或把本机结果转换成客户passed。S3版备份仍需实际对象版本恢复方案，不用清空字段/改hash来绕过；客户明确配置到位后沿用原接入摄取和门禁执行。若要重启PG并执行新恢复/迁移专项，另建全新源/空目标/输出，保留所有旧库/证据。持续不提交推送、不移动删除用户文件、不用子代理。

### 第257阶段：正式报告/验证附件版本绑定与三类文件真实恢复（2026-10-27）

- 核查所有backend的storage.put/get/delete实际调用，当前持久对象为普通documents、credit_reports PDF及supervised_validation_attachments。后两类原先仅按键读取，上传返回VersionId丢弃，附件扫描与签发没有固定存储版本。新增0125增量迁移，为报告/附件加可空object_version_id，无历史回填、无审计/签名重封；有任一非空绑定时，直接及跨多个revision降级均在DDL前拒绝。
- 复用原S3存储机制，仅提取read_stored_object统一内部version_id适配。报告本体上传、完整性/下载，附件上传、下载、扫描回写与可信签发均使用实际上传版本，并保留大小/正文hash检查。固定版本缺失不回退最新对象；报告/附件下载沿用409完整性冲突，权限/服务故障503。两类下载带实际X-Object-Version-Id、Cache-Control: private,no-store；附件中文文件名改为RFC5987 UTF-8头，避免原直接latin-1响应头导致下载异常。
- 报告封存事件及附件上传/扫描/下载事件含版本。新签发包的attachments条目仅在非空时冻结object_version_id；原v1包、历史hash/签名和无版本换发保持原内容，不自动增加字段。模型原提交/发布检查新增新包所冻结的附件版本、sha/size、active及passed状态一致性；签发仍实际读取正文，发布的新增检查仅核对元数据，不声称实时重查S3或执行了恶意软件扫描。
- 发现原报告按snapshot_hash使用同一对象键，并发上传失败可能删掉另一份已归档PDF。在S3未启用版本控制时也会发生。新尝试使用随机report_id独立对象键，既有快照幂等约束不变；竞争未胜出的尝试及元数据失败只清理自身对象/版本。进一步把报告响应元数据构造放在提交前，成功提交后不再refresh，避免后续读取失败被上层当成上传失败而误删已封存PDF。上传与数据库提交确认中断仍非分布式事务，需要人工核对，不宣称结果不确定性已完全解决。
- 验证附件落库失败原只处理IntegrityError；新增SQLAlchemyError回滚及明确503并精确清理本次版本。提交后的refresh失败不再进入清理（原位置就在handler外），测试确认资料/对象绑定保留。已锁定版本清理可被权限/保留策略拒绝，不绕过锁；不将失败响应等同对象肯定未写入。
- 核查备份发现真实遗漏：原PostgreSQL+本地附件入口只复制documents，信用报告/验证附件只有数据库元数据被恢复，正文未包含。新增local_object_entries，在同一数据库只读快照列出三类对象，包括已撤销附件的历史文件，按键核对重复引用一致性后逐个复制/验证；同键不同hash/size拒绝。三类任意非空S3绑定都在创建归档前拒绝，报告/附件缺失即backup_created失败，不以数据库指纹一致冒充完整恢复。checksums格式保持原三列，只扩展实际覆盖对象；原客户证据/摄取/签名/门禁schema不新增。当前备份模板head0125，历史实例/材料保留。
- README、对象版本说明、试点Runbook、PostgreSQL备份指南及恢复probe适用范围同步；frontend只补报告/附件的可选版本类型，无新页面或依赖。恢复业务probe仍只采集普通资料，不能凭其通过推断报告/验证附件均已核验；本轮真实备份测试另通过相应API实际读取两类文件。

验证及实际失败保留：

- session89017初轮默认：125 passed/13子场景/17.43秒，unit-first.xml。新迁移单独session73184：5 passed/4.04秒，migration-first.xml，实际从0124含旧报告/附件/审计升级，全部原字段与审计逐字保留、版本仍空，空绑定往返；分别两类绑定降级至0124和0114拒绝且schema与head不变。
- session96704局部新SDK/API：1 failed/22 passed/66反选；失败为补测试时把旧的response断言放入另一个新测试导致NameError，已移回原函数，未修改业务来绕过。session17521修复后67 passed/64反选/11子场景/5.89秒，storage-second.xml；storage-first.xml保留前次失败。SDK用Stubber精确断言源VersionId、签发包冻结及元数据漂移门禁、原版本缺失时下载/扫描/签发均失败且无成功审计，flush/commit失败仅删除所创建版本，提交后刷新失败保留记录。
- session78231首次真实S3：1 failed/26.45秒，s3-first/及s3-first.xml保留失败。实际报告上传/下载/覆盖后读取、附件上传/覆盖后读取和中文头均已执行，失败在扫描身份使用不存在的dev-scanner令牌导致401；未到达签发，不能算全部成功。改用原本已有models:scan权限的dev-model-admin，不扩展权限。session3385使用全新输出重跑新报告/附件与原普通资料版本专项：**2 passed/49.93秒**，s3-second.xml为2/0失败/0错误/0跳过。新专项实际生成PDF、真实S3上传与VersionId核对、同键损坏新版本后报告/附件仍读原正文、扫描回写和签发包固定原版本；删除原版本后，同字节最新版本仍不能替代，报告/附件下载409、报告完整性失败、签发422。应用使用TestClient及development/dev身份，不称为独立HTTP API或客户OIDC；扫描为合成结果回写，不是实际扫描服务。原普通资料专项继续使用独立签名合成OIDC和独立API，上传/保留探针/下载/审计及无回退场景仍通过。
- session23524最终新功能默认：**150 passed/106子场景/27.64秒**，unit-final.xml为256/0失败/0错误/0跳过；覆盖全部ApiTest、SDK/事务边界、0125迁移、原附件/签发、备份入口和schema基线。包含本地报告幂等竞争与失败竞争两种情况，均只删除本次未使用副本，已归档PDF仍可完整下载。最后移除报告postcommit refresh后session94768仅重跑相关7项信用报告用例：**7 passed/78反选/2.56秒**，report-final.xml，包含新“提交后不刷新元数据”故障注入且created_at有效/文件仍可下载。没有无故重跑已通过全量。
- session59491通过原完整PG证据入口：**61 passed/529子场景/85.37秒**，postgres-complete.xml为590/0失败/0错误/0跳过；postgres-execution.json实际collected61/passed61，其他失败/跳过/未运行/反选/收集错误0，独立execution_error=None。历史迁移场景扩展0125往返、两类非空绑定各自直接/跨多版本降级拒绝，核对public列/索引/约束/物理对象、全表行数/关键内容及显式绑定值和head保留。该完整PG在最后报告refresh移除前执行，其异常分支由后述report-final专项验证；不声称旧运行已覆盖新增故障注入。
- session68750原真实备份入口增强：**8 passed/10.99秒**，backup-first.xml为8/0失败/0错误/0跳过。独立源API生成实际信用报告、仓库上传合成验证附件，源三类文件均进入真实dump/restore与逐表完整指纹；恢复API实际下载报告及中文验证附件并核对大小/hash。分别三类S3绑定拒绝，报告/验证附件文件缺失失败且源库不变；原源采集/恢复probe、普通资料缺失损坏、隔离用信回款/新决策审批、已有函数目标和同库别名保护均保留。
- 首次相关命令误列不存在tests/test_model_governance.py，pytest exit4且未执行测试。核对实际文件后session71780：**193 passed/551子场景/35.70秒**，related-final.xml为744/0失败/0错误/0跳过。覆盖原模型比较、治理证据、模型风险政策、签发信任/签名、租户隔离、授信黄金路径、备份CI/设置、PG执行证据验证器及SDK存储。没有用失败收集或局部反选结果作为发布通过。
- 前端npm run typecheck、compileall、git diff --check通过；既有Starlette及Alembic弃用提示保留，未升级依赖或安装工具。

证据根 `/private/tmp/fengkong-evidence-versions-257-N2lrrl/`（0700）：unit-first.xml、migration-first.xml、storage-first.xml、storage-second.xml、unit-final.xml、report-final.xml、related-final.xml；s3-first/及s3-first.xml保留初次401失败，s3-second/及s3-second.xml保留两项实际通过；postgres-complete/、postgres-complete.xml、postgres-execution.json、backup-first/及backup-first.xml、postgres.log。各真实服务子目录含私有凭据/数据库/正文/日志/归档，不上传整个目录。新S3摘要evidence-version-checks.json八项passed，scope=local-synthetic-rehearsal、release_authorized=false，不是客户回执。沿用SeaweedFS4.51及固定SHA-256，没有新增下载。

本阶段新库source_gate_257/restore_gate_257/migration_gate_257、source_257/restore_257/function_257全部保留，与所有旧库分开。PG已正常fast stop，服务上下文退出；精确pgrep未发现本轮weed，备份生成API37812、源37824/恢复37843均有Finished日志。没有运行中的测试，没有修改真实业务数据库、移动/删除用户或历史文件，没有Git提交/推送，没有使用子代理。

方向反思：本阶段把客户正式交付用的报告/模型证据文件纳入实际版本和完整恢复，修复真实文件遗漏及并发删除风险，直接增强可用性和交付可信度，仍对齐评级/授信产品目标。没有通过堆叠治理页面或伪造通过扩张阶段。仍未证明客户云S3版本恢复、物理桶来源、真实IdP/扫描服务、客户批准、SLA/RTO/RPO或远端Actions；普通资料恢复probe也尚未覆盖两类报告附件。整体goal保持active。

257恢复上下文：上述代码/迁移/文档和分层验证已完成，无新变更不重复150/193/真实S3两项/PG61/备份8/报告7专项。恢复时先核查本阶段实际文件与结果，不把默认反选当完整执行，不复用或清理已填充目标/pytest输出。下一阶段优先围绕实际恢复验收剩余缺口：原restored_business_probe只核对普通资料，报告/验证附件需客户可执行的同版本下载核验；并检查签发后附件状态变化与下载审计的并发一致性，按实际复现决定修复，不新建平行证据/审批schema。S3复制会生成新VersionId，跨桶恢复方案必须有明确来源/映射与授权，不通过清空字段、重写历史hash或假定版本可复制来绕过。真实客户配置就绪时沿用原摄取/发布门禁实际执行；持续不提交推送、不移动删除用户文件、不用子代理。

### 第258阶段：报告与模型签发附件恢复验收、租户审计归属修复（2026-10-27）

- 延续257的实际缺口，扩展原 `scripts.restored_business_probe`，没有新建平行的客户证据/发布批准合同。capture可重复显式传入 `--credit-report-id` / `--validation-issuance-id`，各最多20个；verify只能沿用源选取及独立hash，不能覆盖。原普通资料范围继续使用私有v1；扩展范围使用私有v2，增加选取ID及两个聚合指纹，仍不保存原API响应、业务快照、文件名/正文、公钥或原VersionId。输出coverage明确选取数量，扩展未选项not_selected，零附件包明确数量0，不以旧v1通过冒充全部文件已恢复。
- 信用报告检查当前租户/审批/客商、快照内部hash、固定评级运行及input/result hash、快照资料hash/可空版本关联；实际流式读取PDF核对大小/hash、快照/PDF响应头和版本头。验证签发检查当前租户/变更、active/未撤销/未替换、监督报告绑定、package hash、冻结附件引用；独立重算签名正文并执行SHA-256一致性或Ed25519验签，不只信API flags。时间按原签名契约归一UTC。公钥来自同一包，只能证明加密一致性，始终institutional_key_trust_verified=false，不替代独立可信目录/密钥撤销和客户批准。
- 对签发包全部冻结附件核对当前归属、active/passed、名称/类型/大小/hash/可空版本，再实际读取正文及响应头。单包附件及当前清单、去重后总下载数分别最多100，保留单JSON4MiB、单文件20MiB及每请求1—30秒限制。下载后重读选中报告/包/附件元数据，观测到撤销、扫描回退或内容/版本漂移即失败；只是顺序GET区间检查，不是跨请求事务快照或检查完成后的状态保证。匿名401检查扩展到全部选中报告、附件与离线包。下载仍只追加原普通资料/验证附件审计，信用报告本体没有新增下载事件。
- 实际PG首次验收暴露原缺陷：DYNAMIC_TENANT声明虽然包含两类验证证据，却被更早的 `model_` 平台前缀截获，下载审计tenant_id错误落为tenant-platform-internal。修复 `AuditRepository` 将 model_validation_attachment / model_validation_report_issuance 映射至各自存储模型，在平台前缀前解析真实所有者，并拒绝payload租户冲突。没有数据迁移或重写历史审计；历史平台链保持原文/hash，新事件仅延续本租户已有链或建立新根，历史查询仍需授权平台身份。新增5项用例覆盖上传/扫描/签发/下载/撤销归属、存储归属推导、冲突拒绝、历史平台链不变。
- 原PG快照辅助新增报告/验证附件/签发/模型变更全行；精确审计断言现在可选验证附件ID，逐项核对事件类型/主体/租户/payload/版本/hash与线性链，原审计逐字保留，其他全表行数和已采集关键内容不变。不忽略整张审计表。备份专项源夹具实际生成PDF、为合成附件扫描回写/批准/Ed25519签发，再由同一扩展工具采集源及核验恢复。恢复副本逐项制造报告/附件缺失/损坏、撤销/扫描回退，后续失败只允许此前成功的普通资料下载事件；纠正后再完整通过。原隔离库用信/回款/幂等/旧版本/超额/角色/新决策与审批验证保留。合成批准/扫描并非客户授权或真实扫描服务。
- README、恢复API指南、备份指南、试点Runbook和对象版本说明同步用途、命令、显式范围、身份权限及历史审计边界。本阶段没有新页面、前端变动、数据库revision或依赖；业务样本/原客户证据schema与发布门禁不改写。

验证、发现与留存：

- 首轮新旧探针默认108场景中107 passed/1 failed；测试中snapshot-前缀误捕snapshot-header，导致在更早阶段失败。收窄测试分支后新旧探针专项 **108 passed/0.52秒**，probe-final.xml为108/0失败/0错误/0跳过。没有修改业务断言来绕过失败；初次失败仅在本轮工具输出保留，没有JUnit文件，不把它称为已有归档。
- 审计修复前session81466相关默认 **214 passed/4.79秒**，related-first.xml。加入租户完整回归时session30310在收集阶段因继承默认OIDC但未配置issuer/JWKS而error，未执行测试；related-final.xml保留该1个collection error。明确设置本地development/dev后session79004最终 **248 passed/22子场景/25.11秒**，related-second.xml为270/0失败/0错误/0跳过。覆盖新旧probe、新审计历史保持、SDK/存储事务、原签发/签名、完整租户域隔离/迁移及原客户备份入口/设置/CI。
- session62686首次真实备份 **4 failed/4 passed/7.00秒**，backup-first.xml。源扩展采集已成功，精确审计断言揭示验证附件事件落错平台租户；基准未推进，又引起后续三项保持断言失败，不能算恢复成功。修复实际路由后全新分配第二组三库及输出，不复用/清理第一次源或证据。session66735第二次 **8 passed/10.53秒**，backup-second.xml为8/0失败/0错误/0跳过；独立HTTP源/恢复API、实际dump/restore及三类正文、Ed25519签名、失败状态与精确下载审计全部通过，原S3绑定/缺源文件/已有函数/同物理库保护保留。
- 原完整PG证据入口session78499：**61 passed/529子场景/76.92秒**，postgres-complete.xml为590/0失败/0错误/0跳过。postgres-execution.json独立execution_error=None，collected/passed61，其余失败/跳过/未运行/反选/收集错误0；该进程在租户路由修复前已导入代码，验证的是增强后的原业务快照/并发/迁移回归，不声称覆盖后来新增的证据租户分支。新分支由最终默认248/22及第二轮真实备份8实际验证；没有无新变更重跑完整套件。
- 独立读取恢复诊断：source-capture/restored-api/attachments-corrected/evidence-corrected均passed，选取report1/issuance1/attachment1；两类文件缺失/损坏分别在report_downloads及validation_attachment_downloads失败，撤销/扫描回退在validation_issuances失败；错租户scope失败，合成用信后facility失败。实际源私有文件为v2及7个业务指纹；诊断仍release_authorized=false、机构公钥信任未验证。compileall及git diff --check通过，沿用既有Starlette/Alembic弃用提示，不安装或升级依赖。本轮未跑真实S3（沿用257已验证的存储实现），未启动客户环境或远端Actions。

证据根 `/private/tmp/fengkong-restored-evidence-258-LgdcAd/`（0700）：probe-final.xml、related-first.xml、related-final.xml（收集失败）、related-second.xml（最终通过）、postgres-complete/及postgres-complete.xml、postgres-execution.json、backup-first/及backup-first.xml（失败）、backup-second/及backup-second.xml（通过）、postgres.log。源/恢复诊断及v2私有基准在backup-second/test_real_snapshot_dump_restor0。根内含合成数据库/业务正文/归档/日志与私有引用，不能上传整个目录；工具私有文件仍0600。

本阶段新库source_258_lgdcad/restore_258_lgdcad/function_258_lgdcad、source_gate_258_lgdcad/restore_gate_258_lgdcad/migration_gate_258_lgdcad及第二组source_258_second_lgdcad/restore_258_second_lgdcad/function_258_second_lgdcad均保留。临时API42549/42558/43959/43968/44002全部Finished；精确ps未见这些进程，PG已正常fast stop且postmaster.pid缺失。没有运行中测试，没有移动/删除用户文件或旧证据，没有Git提交/推送，没有子代理。

方向反思：把数据库恢复的“表还在”推进为客户交付时可实际检查的报告/签发附件可读性，并由真实验收抓出跨租户审计归属错误，直接增强评级/授信产物的可交付性，没有堆叠治理页面或新增自证通过。仍未证明客户S3跨桶版本映射、正式IdP/扫描、独立机构密钥、客户批准、SLA/RTO/RPO和远端CI，因此整体goal保持active。

258恢复上下文：本阶段代码/文档及分层验证完成，无新变更不重复默认248/22或真实备份8。源/恢复诊断现在有显式v2报告及签发选取；不要改写旧v1或历史hash。下一阶段优先验证真实PG下验证附件下载与撤销/扫描回退的并发边界、审计链提交失败及签发包可用状态：本轮仅做工具下载前后可观测复查，尚未证明业务下载具备行锁/序列化保证，不能直接宣称并发问题已修复。先复现，再最小修复并验证，不放宽审计/租户约束；历史误入平台域的链原样保留，独立授权复核不能通过批量重写代替。客户真实配置就绪时沿用原OIDC/备份摄取与发布门禁执行，禁止把本机合成结果当客户证据。全部测试服务已停，新旧库/目录保留；继续不提交推送、不移动删除用户文件、不用子代理。

### 第259阶段：验证附件并发授权复核、审计事务与真实PG门禁（2026-10-27）

- 从258明确保留的并发边界开始，先新增原PostgreSQL套件中的10项实际复现，未先放宽断言。原实现10项全部失败：读取期间撤销已提交后旧下载仍200并返回合成PDF，扫描已回退后旧下载仍200；旧扫描与撤销/另一扫描竞争返回500；6路下载仅1项200、5项审计竞争500；下载准备提交时撤销/扫描等待的是审计INSERT唯一索引而不是附件行；下载/撤销提交前故障500，扫描将暂不可用误报409。失败均来自真实PG+本机TestClient/独立会话，不是用SQLite或mock代替行锁复现。
- 下载现在先读取固定版本/大小/hash，不持有附件行锁；随后在同租户记录上SELECT FOR UPDATE并populate_existing，重核status、row_version、对象键/版本、sha/size、名称/类型等稳定绑定。读取期间已撤销410，扫描/版本/绑定变化409，不追加本次成功下载审计、不返回正文。并发有效下载只串行化短的元数据/审计提交段，6次读取和下载均可成功，附件row_version不因下载增长。
- 扫描回写同样在实际正文核验后锁行刷新，复核读取绑定及expected_row_version；撤销使用相同行锁。下载审计先取得锁时，后来的撤销/扫描等待其事务结束；撤销/扫描先在文件读取期间提交时，旧下载/旧扫描必须失败。绑定比较不用可能跨SQLite时区表示变化的时间字段，仍检查row_version及关键实际绑定；另有SQL直接改变对象版本/hash但未增长row_version的失败保护测试。
- 下载、撤销、扫描以共享私有事务边界覆盖get/正文检查、审计提前flush和commit；IntegrityError/StaleDataError回滚并映射409，SQLAlchemy暂不可用回滚并脱敏503，存储/业务错误回滚后沿用原语义。旧扫描的audit.append不再位于try外。响应在审计flush更新版本后、commit前构造，成功提交后无refresh或查询，避免已提交操作又因响应读取失败报错；既有对象和历史审计不清理、不重写。实际测试注入的是提交前已知失败，commit确认丢失仍可能已经落库，不声称所有503都能证明未提交。
- 沿用原model_validation_attachment_downloaded载荷与租户归属，不新建事件/客户证据schema。签发/发布及恢复工具仍要求附件passed；人工检查active附件的既有下载范围保持，下载成功不表示扫描通过。本轮只证明下载/撤销/扫描事务，未证明签发、独立验证批准或模型发布与附件状态变化具有同一并发保证；签发包hash/签名有效仍不等于当前附件可用。
- 10项实际场景进入原scripts.postgres_business_evidence.REQUIRED_SCENARIOS：读取期间下载竞争2、扫描竞争2、6路下载1、下载持锁时撤销/扫描等待2、三类提交前故障3；当前完整套件71项。门禁单位测试额外6项分别删除任一族或全部新增场景，即使其他计数/布尔通过一致仍拒绝。旧61项材料保留但不能冒充当前部署覆盖；原schema/封套/签名/工作流调用保持，不另开平行门禁。
- 新增docs/model-validation-attachment-consistency.md，说明功能用途、顺序与HTTP结果、审计语义、扫描范围、PG/SQLite边界及提交结果不确定性。README、对象版本、恢复API及客户Runbook同步当前71项覆盖。没有新页面、依赖、数据库revision或用户业务配置变更。

验证与失败留存：

- session9546原实现复现：**10 failed /61反选/2.49秒**，reproduction.xml为10/10失败/0错误/0跳过；仅为缺陷复现，不能作为完整回归。session31936初步默认 **14 passed/4.34秒**，unit-first.xml。
- session55422相关最终默认 **273 passed/12.99秒**，related-final.xml为273/0失败/0错误/0跳过。覆盖新事务17项（审计flush/commit两处×Integrity/Operational×三种操作12、成功后无查询3、无版本增长绑定漂移2）、原附件/SDK/S3参数与失败清理、签发/签名、租户审计、恢复probe，以及PG执行证据/试点readiness/发布门禁。没有把默认测试当实际云S3或客户扫描；本轮未启动真实S3。
- session60045首次完整原入口：**69 passed/2 failed/529子场景/78.96秒**，postgres-final.xml虽文件名带final，仍明确失败；postgres-execution.json独立校验为postgres_execution_unsuccessful。两项失败为观测依赖pg_stat_activity.query末尾FOR UPDATE，但服务默认track_activity_query_size将长SELECT截断为1024字节；实际等待已经是附件SELECT。修正测试以pg_blocking_pids核对阻塞者确为下载事务，并捕获同一后端实际发出的完整FOR UPDATE，不增大服务配置、不放宽成仅观察任意Lock。
- 保留首组完整PG库/输出，再新建第二组三库。session47719第二轮完整入口 **71 passed/529子场景/76.75秒**，postgres-second.xml为600/0失败/0错误/0跳过。postgres-execution-second.json独立execution_error=None，collected/passed71，失败/跳过/反选/未运行/收集错误及失败子场景均0，新增10项逐一存在且passed；实际工件脱敏检查passed。该结果覆盖最终实现及修正后的锁观测，不依赖旧61项证据。
- session73793原真实备份/恢复入口 **8 passed/11.21秒**，backup-final.xml为8/0失败/0错误/0跳过。在另一组全新库，通过独立源/恢复API执行扩展v2报告/签发/附件核验、实际dump/restore及精确审计，原文件缺失/损坏/撤销/扫描回退、S3绑定拒绝、目标保护及隔离用信/回款/新决策审批仍通过。应用为development/dev；合成扫描回写/Ed25519签发不是客户扫描或批准。
- compileall及git diff --check通过；Starlette/Alembic弃用提示保留，不升级依赖。未运行客户云S3/正式OIDC/真实扫描、客户批准/SLA/RTO/RPO或远端Actions；不能把本地测试与门禁代码接入称为远端已通过。

证据根 `/private/tmp/fengkong-evidence-concurrency-259-OUbRwH/`（0700）：reproduction/及reproduction.xml、unit-first.xml、related-final.xml、postgres-final/及postgres-final.xml（首次完整失败）、postgres-execution.json（失败）、postgres-second/及postgres-second.xml（最终完整通过）、postgres-execution-second.json（最终独立校验通过）、backup-final/及backup-final.xml、postgres.log。pytest目录含合成正文/数据库归档/私有基准/日志，不上传整个目录；只有原脱敏执行JSON适合进入原封套流程，尚未冒充客户发布回执。

本轮10个新库全部保留：source_259_oubrwh；source_gate_259_oubrwh/restore_gate_259_oubrwh/migration_gate_259_oubrwh；backup_source_259_oubrwh/backup_restore_259_oubrwh/backup_function_259_oubrwh；source_gate_259_second_oubrwh/restore_gate_259_second_oubrwh/migration_gate_259_second_oubrwh。原失败尝试、旧库及全部历史证据没有复用或清理。备份API47630/47639/47661均有Finished，PG正常fast stop；没有运行中测试、Git提交/推送、子代理或移动/删除用户文件。

方向反思：本轮以真实PG发现“撤销后仍返回证据文件”和多人审计竞争500，修复后纳入既有发布门禁，直接保护客户评级/授信模型证据的可信使用；没有靠新增页面或自造批准扩张阶段。仍需正式客户依赖验收，整体goal保持active。

259恢复上下文：实现/文档及默认273、真实完整PG71/529、备份8均完成，无新改动不重复。10项复现失败和首次69/2完整失败均已保留；最终通过文件为postgres-execution-second.json及postgres-second.xml，不要误用命名为final的旧失败文件。下一阶段优先验证模型验证签发/独立验证批准/提交发布与附件撤销或扫描回退之间的实际并发；当前_package和发布元数据检查尚未证明在提交前锁定所有附件，不可把本轮单附件事务推断为整个模型治理流程已串行化。先真实复现再修复，保留冻结包/历史签名、租户和原门禁，不通过清空版本/重写hash绕过。客户配置就绪时继续原OIDC/备份摄取与发布验收，不把本机合成结果当外部通过；服务已停、全部新旧库和证据保留，持续不提交推送、不移动删除用户文件、不用子代理。

### 第260阶段：签发与模型发布的附件一致性、真实PG锁顺序门禁（2026-10-27）

- 承接259留下的签发/发布边界，先在真实PG复现：签发和换发读取正文期间，附件撤销或扫描回退已提交，原实现仍生成有效签发；无object_version_id的冻结附件被撤销或扫描回退后，原提交/发布检查直接跳过，仍能推进模型。最终原代码复现8项全部业务失败，无收集/夹具错误，保留原失败证据；未用SQLite替代真实并发。
- 新增内部model_evidence_locks，按“变更单—引用附件ID固定顺序”获取FOR UPDATE并populate_existing。签发/换发先实际读取全部正文及固定版本、核对大小/hash，再锁定刷新变更单，重核row_version、配置、制作者、状态、监督证据及binding hash；随后锁定全部引用附件，对比读取前的对象键/版本、hash/大小、名称/类型、active/passed和row_version。读取期间已经提交的失效或监督证据变化阻断本次签发，成功方登记及原审计在持锁事务内提交。六路同证据签发得到同一有效登记，只有一次原签发事件。
- 独立验证的附件检查从路由预检移入review_supervised_validation同一事务，先锁定变更单，再按当前租户及变更单锁定引用附件并检查active/hash，批准和原审计一起提交；路由显式传入当前租户，原缺失404、状态/hash冲突409保持。独立验证意见仍可在扫描完成前提交，其批准不代表扫描passed；后续正式签发/发布仍检查passed，不扩展或伪造扫描服务。
- 提交和评审发布先锁定刷新变更单，再锁定有效签发及全部冻结附件。去掉“历史包无版本字段就跳过附件”的分支，无版本记录也必须active/passed、hash/大小及文件元数据一致；仅原包有版本字段时比较实际版本，旧包/旧hash/旧签名不补写。发布仍核对当前元数据，不在锁内重读S3或声称重新执行扫描。原release_approval继续写入变更单当前监督证据，不倒改原签发冻结包。
- 签发撤销按变更单再签发记录的顺序锁定，和提交/发布串行化；即使草稿后来清除监督证据，原租户仍可撤销自己的历史签发。换发在正文复核后刷新源签发并检查expected_row_version及撤销状态。签发/撤销/换发响应在审计flush后、commit前构造，不再提交后refresh或查询响应；未声称数据库确认丢失的问题已消失。
- 原PostgreSQL执行证据REQUIRED_SCENARIOS加入23项：签发/换发读取期间附件失效4，无版本附件失效阻断提交/发布4，五种治理操作持锁时撤销/扫描等待10，提交/发布持锁时签发撤销等待2，签发/换发读取期间监督证据变化2，六路签发幂等1。完整套件从71增至94，门禁另有6项缺族拒绝测试；仍使用原执行JSON/schema/封套/发布入口，不新建审批或证据体系。
- docs/model-validation-attachment-consistency.md增加功能用途、实际竞争顺序和保证边界，README、对象版本说明、恢复业务核验及客户Runbook同步94项当前门禁。没有前端页面、依赖、数据库revision或客户配置变更。工作文件仍在项目内，临时证据仅在/private/tmp，不向Downloads根写测试产物。

验证与原始失败留存：

- session62305首次夹具运行8 errors：合成maker与dev-model-admin实际subject model-demo不符，被原权限检查403拒绝；不是业务复现成功。修正测试身份后session97469得到1业务失败及8错误：第一项确认撤销后仍签发，但夹具删除模型前未删其comparison引用，触发FK清理错误。该库和两次输出保留，不清空修补；增加仅删除该夹具精确comparison/release/issuance的清理，另建全新source_260_second库。session18372最终原实现复现为 **8 failed/71反选/2.54秒**，reproduction-third.xml为8/8失败/0错误/0跳过，是有效缺陷基线。
- 修复后session91942相关初轮 **22 passed/4.75秒**，unit-first.xml；session37091相同8项实际复现全部转为 **8 passed/71反选/1.96秒**，fixed-first.xml。
- session65493首轮新增15项锁/幂等验证 **11 passed/4 failed/79反选/42.86秒**，locking-first.xml。失败分别为把审计UUID当顺序号、读取不存在的顶层binding字段造成批准线程提前失败；已改用原响应supervised_validation_evidence.binding_hash及实际等待/阻塞关系，审计UUID不用于比较先后，不放宽行锁检查。session75183最终 **15 passed/79反选/2.69秒**，locking-second.xml，覆盖12项实际锁等待、2项变更期间证据失效及1项6路签发幂等。
- session90678新提交边界单测 **11 passed/4.09秒**，commit-unit-first.xml：签发/撤销/换发提交后无查询3，清除草稿证据仍可撤销历史签发1，row_version未增长时六类附件绑定漂移拒绝换发6，跨租户直接独立复核拒绝1。默认SQLite只用于绑定/响应/历史保留测试，不据此声称行锁成立。
- session32630最终相关回归 **299 passed/13子场景/29.36秒**，related-final.xml为312/0失败/0错误/0跳过；包含全部ApiTest、模型比较/风险政策/签发/SDK版本、附件事务/租户审计、恢复探针、原PG执行证据验证和试点/发布门禁。扫描和独立意见为合成回写，不是客户执行证据。
- session82231通过原完整PG入口 **94 passed/529子场景/81.73秒**，postgres-complete.xml为623/0失败/0错误/0跳过。postgres-execution.json独立execution_error=None，required94、collected/passed94，失败/跳过/反选/未运行/收集错误及失败子场景全部0；6个新增族计数4/4/10/2/2/1，共23项逐一存在且passed。实际脱敏工件检查passed。该库及恢复/迁移空目标为本阶段全新分配，不沿用旧目标。
- session15384原真实备份/恢复入口 **8 passed/9.76秒**，backup-final.xml为8/0失败/0错误/0跳过。另一组三个全新库，经独立源/恢复HTTP API、实际pg_dump/restore、三类文件/签发包及v2指纹核验；原文件缺失损坏、S3版本拒绝、目标保护、隔离用信回款/新决策审批仍通过。使用development/dev及合成签名/扫描，不能转换为客户正式OIDC/云S3/机构批准/SLA/RTO/RPO或远端Actions通过。
- compileall及git diff --check通过；既有Starlette/Alembic弃用提示保留，不安装升级依赖。本轮没有真实S3专项重跑，存储实现沿用257已验证版本路径；未启动客户依赖或远端CI。

证据根 `/private/tmp/fengkong-issuance-consistency-260-fUpd5b/`（0700）：reproduction.xml、reproduction-second.xml及相应目录（夹具错误）、reproduction-third.xml及目录（原缺陷8失败）、unit-first.xml、fixed-first.xml、locking-first.xml（4失败）、locking-second.xml（最终通过）、commit-unit-first.xml、related-final.xml、postgres-complete/及postgres-complete.xml、postgres-execution.json、backup-final/及backup-final.xml、postgres.log。原失败全部保留；pytest/备份目录含合成业务正文、私有基准、数据库/日志/归档，不上传整个根。只有原脱敏执行JSON适合按原封套流程摄取，本轮未冒充客户发布回执。

新建8库全部保留：source_260_fupd5b（夹具清理失败留存）；source_260_second_fupd5b；source_gate_260_fupd5b/restore_gate_260_fupd5b/migration_gate_260_fupd5b；backup_source_260_fupd5b/backup_restore_260_fupd5b/backup_function_260_fupd5b。临时API55258/55267/55287全部Finished并精确ps无进程，PG已正常fast stop、postmaster.pid不存在。没有运行中测试、Git提交/推送、子代理，没有移动/删除用户文件或历史证据。

方向反思：本阶段从实际发现的“失效验证证据仍进入可信签发和模型发布”修复到真实依赖门禁，直接增强客户评级/授信模型的可用发布链；没有新增平行治理页面、改写历史证据或用本机结果冒充客户批准，方向与证据驱动交付一致。仍需防止后续阶段长期只增加局部治理测试：客户配置到位时优先执行原OIDC/备份摄取和完整发布验收，实际阻断项应在原客户交付入口可见。政策/风险接受台账的并发、存储端直接删除、提交确认丢失以及客户正式依赖尚未由本阶段证明，整体goal保持active。

260恢复上下文：本阶段实现/说明及299默认+13子场景、完整真实PG94+529子场景、真实备份8均完成，无新改动不要重复。最终有效PG材料为postgres-execution.json和postgres-complete.xml；原缺陷证据为reproduction-third.xml，前两份reproduction是夹具错误，locking-first.xml为测试错误，不能混用。下一阶段优先核查新持锁的独立验证/提交/评审发布与签发路径的数据库失败事务边界：ModelGovernanceRepository._commit_change和review_change仍有postcommit refresh/响应读取，签发_commit主要只映射Integrity/Stale，尚未证明数据库暂不可用/审计提前flush/提交确认丢失时的业务响应和回滚；先复现实际问题再改，避免把本阶段锁等待通过扩大成全事务故障已覆盖。风险政策台账并发和客户云S3/IdP/真实扫描/机构批准、SLA/RTO/RPO、远端Actions均保留边界。客户配置就绪时沿用原摄取与门禁验收，不新增平行证据schema；若重启PG，另建需要的新库与全新恢复目标/输出，保留旧库和失败证据。继续不提交推送、不移动删除用户文件、不用子代理。

### 第261阶段：模型治理数据库故障边界、提交确认与客户核对提示（2026-10-28）

- 承接260明确的postcommit refresh/异常边界，先在真实PostgreSQL对六类操作（签发、撤销、换发、独立验证意见、提交审核、评审发布）注入读取、审计flush后、commit前、响应构造四类故障。原实现36项中33项失败：数据库异常在路由层变成未脱敏500，提交后的refresh/响应查询故障可把已成功写入的操作误报失败；3项已通过边界保留。没有用SQLite代替真实提交行为。
- 新增`backend/model_evidence_transactions.py`，为上述治理写入提供统一的异常边界：IntegrityError/StaleDataError沿用409并回滚；其他SQLAlchemyError回滚未提交部分并返回脱敏503及`reason_code=model_governance_unavailable`，提示“提交结果可能不确定，请先核对当前状态与审计”；业务/权限/对象存储错误保持原分类。没有自动重试、补发审计、删除已提交对象或修改历史签名。
- `ModelValidationIssuanceRepository.issue/revoke/reissue`及`ModelGovernanceRepository.review_supervised_validation/submit_change/review_change`接入该边界。签发登记和模型变更响应在原审计flush后、commit前构造，成功commit后不再refresh/查询；发布同时保留release_id。模型比较、评分卡、校准响应的数据库异常不再被当作“当前证据无效”吞掉，避免故障被伪装成业务阻断。失败操作的session会rollback，复用同一会话不会把已flush的登记/审计带入后续commit。
- 增加应用级脱敏503 handler；真实API故障响应不包含SQL、端点或注入异常详情。提交确认丢失场景采用“实际commit后再抛出异常”注入，返回503但保留已提交变更和唯一审计事件，明确不能把503当作未发布或直接重放。文档说明客户需要刷新原变更单/签发登记并核对审计，现有前端请求层不新增自动重试。
- 证据/对象锁、发布门禁、审计类型、租户隔离、历史包/签名、数据库schema和HTTP接口路径均保持原设计；没有新增数据库revision、平行审批schema或前端业务页面。新增故障码只用于明确操作结果不确定性和客户试点排障。
- `docs/model-validation-attachment-consistency.md`增加治理失败/冲突/提交确认语义、HTTP结果表和验证边界；README、对象版本说明、客户试点Runbook更新当前142项门禁与客户核对流程。明确本阶段没有证明所有租户政策写入、回滚动作本身、存储端直接修改、客户正式OIDC/云S3/扫描/机构批准、SLA/RTO/RPO或远端Actions。

验证与证据：

- session10361原实现事务故障复现：**36项中33失败、3通过**，reproduction.xml；失败包括读取/审计/提交/响应阶段500和提交后读取导致的错误，作为缺陷基线保留。
- session59632修复后真实PG同一36项：**36 passed/94反选**，fixed-first.xml；覆盖六类治理操作的四个故障阶段，验证rollback、脱敏503和不泄露内部异常。
- session75865真实PG冲突回归：**12 passed/130反选**，conflicts-first.xml；IntegrityError在审计/提交阶段返回409，数据库、release、审计和签发记录无部分变更。
- session31389相关本地/隔离测试：**94 passed**，unit-first.xml；覆盖提交边界、签发、附件事务、模型比较、风险政策、发布门禁及执行证据验证。该结果不替代真实PG行锁或客户依赖。
- session69306相关回归：**365 passed/0 failed/0 skipped**，related-final.xml，包含前端无关的后端治理、恢复探针、试点门禁和原有API回归。
- session25741原发布入口完整真实PG回归：**142 passed/529 subtests passed/0 skipped/0 failed**；`postgres-complete.xml`共671个pytest条目，`postgres-execution.json`独立摘要为`collected=142,passed=142,failed=0,skipped=0,collection_errors=0,subtests_failed=0`，`execution_error=None`。新增四个故障族实际覆盖24/12/6/6，共48项；原有附件签发/发布锁和授信回归一并通过。脱敏发布工件安全检查passed。
- `frontend`执行`npm run typecheck`通过；compileall与`git diff --check`通过。保留既有Starlette/Alembic弃用提示，不安装或升级依赖。
- 本阶段没有重新执行独立`tests/test_postgres_backup_adapter.py`的三库API备份验收：上一次260阶段真实备份8项仍保留并通过，261新增只改变治理事务处理；本轮尝试申请新备份库执行时被执行审批限流拒绝，未通过任何替代方式复用旧库。完整PG入口自身包含pg_dump/restore与迁移子场景并已通过，但不能把它扩写成独立备份适配器本轮重新验收。

证据根`/private/tmp/fengkong-governance-transactions-261-kE2rup/`（0700）：`reproduction.xml`（原实现失败）、`fixed-first.xml`、`conflicts-first.xml`、`unit-first.xml`、`related-final.xml`、`postgres-complete/`及XML、`postgres-execution.json`、`postgres.log`。目录含合成数据库正文、日志和私有测试材料，不上传整个根；只有脱敏执行JSON适合原封套摄取。原库/新库全部保留：`source_261_ke2rup`、`source_gate_261_ke2rup`/`restore_gate_261_ke2rup`/`migration_gate_261_ke2rup`；本轮未创建备份三库。PG已正常fast stop且postmaster.pid不存在，没有运行中的测试/API服务。

方向反思：本阶段把“数据库暂时不可用”从500和隐式重试风险推进为客户可核对的治理结果，直接支撑证据驱动发布和试点排障；没有新增页面堆叠、放宽发布门禁或伪造备份/客户依赖通过。下一阶段应优先把`model_governance_unavailable`的核对流程接入试点交付材料与运维演练，并在授权的客户OIDC/备份窗口执行真实依赖验收，而不是继续只增加本地故障注入。整体goal保持active。

261恢复上下文：本阶段实现、文档、36项缺陷修复、12项冲突、完整PG142/529及相关365均完成；最终真实PG材料为`postgres-execution.json`/`postgres-complete.xml`，原缺陷为`reproduction.xml`，独立备份适配器沿用260的通过证据，未在本轮冒充重验。下一阶段优先检查试点Runbook、客户证据摄取和发布回执是否展示503核对语义，并在获得明确外部依赖授权后执行OIDC/备份适配器验收；不要自动重试不确定提交，不修改旧签名/历史审计，不复用或清空旧数据库。持续不提交推送、不移动删除用户文件、不用子代理。

### 第262阶段：治理提交不确定结果进入发布事件链与独立复核绑定（2026-10-28）

- 承接第261阶段审计发现：`model_governance_unavailable`/“提交结果可能不确定”此前只存在于 API handler、模型治理事务测试和 Runbook，客户 handoff、release receipt、bundle、对账和续办没有结构化的核对事实。没有把本地 503 或合成数据库结果写成客户已验收。
- 复用既有 `release-event-log-v1`，新增 `model_governance_uncertain` 与 `model_governance_reconciled` 两类事件。前者必须使用固定 `reason_code=model_governance_unavailable` 并带 `change_ticket_ref`；后者必须引用同一变更单、使用 `governance_committed_confirmed` 或 `governance_not_committed_confirmed`，并带不含业务正文的 `resolution_ref`。每个不确定事件都必须在同一 hash 链中有后续核对事件；孤立、错配、错误原因或无审计/状态引用的事件保持 blocked。该日志仍只记录客户控制的引用，不能证明数据库状态本身。
- 独立复核回执新增可选 `release_event_log_hash`。当 bundle 带事件日志时，`verify_release_bundle`、`reconcile_release_evidence`、`pilot_release_gate` 和 `resume_customer_release` 均要求回执绑定同一 canonical hash；事件日志替换、回执漏绑、续办工件缺失或 hash 漂移均阻断。没有事件日志的旧 readiness-only 回执保持兼容，不把可选日志自动升级为 production 必需项。
- README 与客户试点 Runbook 补充 503 后动作：先刷新当前变更/签发状态和审计，再决定是否重试；不把 503 当作未发布，不自动重放、不删除已提交记录。独立复核命令增加 `--release-event-log` 示例。没有新增数据库迁移、审批表、客户 OIDC/备份证据类型或自动重试。

验证与边界：

- 新增治理事件顺序、原因码、对应核对和复核回执绑定测试；发布事件/回执/bundle/对账/续办相关回归共 **563 passed、6 skipped、1 warning**，JUnit 保存在 `/private/tmp/fengkong-governance-reconciliation-262-QWEfU2/related-final.xml`，输出在同目录 `related-final.log`。新增核心事件/回执/发布链专项为 **103 passed**（包含于上述回归）。
- `compileall`、前端 `npm run typecheck`、`git diff --check` 均通过；结果摘要保存在上述证据根。唯一警告为既有 Starlette/httpx 弃用提示，未升级依赖。
- 本阶段没有执行真实客户 OIDC、客户 PostgreSQL/RLS、客户备份恢复、云 S3、商业 IdP、真实扫描、客户批准、SLA/RTO/RPO 或远端 Actions；不能把本地事件日志/签名、合成回执或本轮契约测试称为外部依赖已通过。PostgreSQL 独立备份适配器仍沿用第260阶段通过证据，未在本阶段复用旧库冒充重验。

方向反思：本阶段把第261阶段的“核对再决定”从说明文字推进到现有发布事件链和独立复核 hash 绑定，减少 503 后误重放、漏核对和跨批次拼接的运营风险，仍围绕证据驱动发布而非新增孤立治理页面。事件日志与核对引用是客户控制的观察记录，尚不能替代客户数据库审计或批准；整体目标保持 active。下一阶段优先在客户授权窗口执行真实 OIDC/备份证据摄取，并验证含治理不确定事件的真实变更系统导出能否稳定满足该合同；若无授权，继续只做边界审计，不把本地演练升级为客户通过。

262恢复上下文：代码涉及 `scripts/release_event_log.py`、`release_review_receipt.py`、`verify_release_bundle.py`、`reconcile_release_evidence.py`、`pilot_release_gate.py`、`resume_customer_release.py` 及对应测试/README/Runbook。证据根为 `/private/tmp/fengkong-governance-reconciliation-262-QWEfU2/`，不上传、不提交、不推送；工作树历史改动、未跟踪材料和旧数据库均保留。下一阶段不要重复无新修改的563项默认回归，不要自动重试不确定治理提交，不要移动/删除用户文件，不使用子代理。

### 第263阶段：客户 runner 配置范围与摘要完整性绑定（2026-10-28）

- 复核 `customer_evidence_runner`、OIDC/备份 setup 诊断、intake manifest、execution receipt/chain、客户 preflight 和 GitHub artifact 接收边界。现有链路已拒绝 shell 命令、部分输出、旧 execution、错误 tenant/batch/commit、过期证据、未受信签名和危险归档；但 runner 的脱敏摘要此前没有指纹，接收端无法证明摘要对应哪份 adapter 配置，也没有验证摘要自身未被替换。
- 新增 `runner_config_hash`：对通过 `validate_config` 的完整 runner 配置做 canonical SHA-256，只在摘要中输出指纹，不输出 argv、环境变量、凭据、日志、原始 payload 或本机路径。新增 `summary_hash`：对摘要去掉自身 hash 后做 canonical SHA-256；摘要仍固定 `release_authorized=false`，不升级为批准或 execution receipt。
- 新增 `verify_runner_summary`，接收 GitHub 工件时若存在 `runner-summary.json`，严格复核版本、摘要 hash、target、tenant、release batch、commit、config hash 格式、manifest hash、全部 adapter completed、无 `not_run` 和无 release authorization。验证失败返回稳定 `runner_summary_invalid`，不发布目录、不覆盖既有输出。旧的 evidence-only 工件仍兼容接收，但不能被描述为经历了本 runner。
- Runbook 增加两个指纹的用途和边界：它们只证明摘要范围/完整性，不证明客户 OIDC、PostgreSQL/RLS、备份恢复、云对象存储、商业 IdP、真实扫描、客户批准、SLA/RTO/RPO 或远端 Actions 通过。没有新增数据库迁移、客户证据类型、自动重试或发布放行。

验证与边界：

- 客户证据专项回归 **222 passed**，覆盖 runner 新摘要指纹、摘要租户/哈希漂移阻断、GitHub artifact 接收端合法摘要绑定和非法摘要拒收；此前第262阶段相关 **563 passed/6 skipped/1 warning** 未因无关修改重复执行。
- `compileall`、前端 `npm run typecheck` 和 `git diff --check` 均通过；本阶段没有客户秘密、外部网络、真实 OIDC/备份或远端 Actions 条件，因此没有新增外部通过结论。
- 隔离证据目录 `/private/tmp/fengkong-runner-scope-263-obNmWR/`（`related-final.xml`、`related-final.log`、`verification-summary.txt`）已生成；不得把本地合成测试或摘要 hash 当作客户真实依赖验收。工作树既有修改、未跟踪素材和历史数据库继续保留，不提交、不推送、不移动或删除用户文件，不使用子代理。

方向反思：本阶段不是增加新的治理页面，而是把客户 runner 的“配置范围—摘要—接收工件”链条绑定起来，降低同一执行编号下拼接或替换配置摘要的风险，直接支撑证据驱动发布和试点排障。它仍是完整性证明，不是外部系统可用性证明；下一阶段优先在获得授权后把该摘要指纹与客户真实 execution receipt/变更系统导出一起验收，否则继续围绕现有发布门禁做合同审计，不伪造外部通过。

263恢复上下文：代码涉及 `scripts/customer_evidence_runner.py`、`scripts/receive_customer_artifact.py`、`tests/test_customer_evidence_runner.py`、`tests/test_receive_customer_artifact.py` 及客户试点 Runbook/本记录。证据根为 `/private/tmp/fengkong-runner-scope-263-obNmWR/`，不上传、不提交、不推送；工作树历史改动、未跟踪材料和旧数据库均保留。下一阶段不要重复无新修改的222项客户证据专项，不要把摘要指纹当作外部依赖通过，不要移动/删除用户文件，不使用子代理。

### 第264阶段：客户 CI 上传前 runner 摘要与配置范围复核（2026-10-28）

- 承接第263阶段审计发现：`customer_evidence_ci.run_ci` 原先在 runner 完成后只复核 intake manifest、envelope 和文件安全，未在 `safe_for_upload` 前重新校验 `runner-summary.json` 的自哈希、配置范围指纹或其与本次 checkout/manifest 的绑定。若摘要在 runner 完成后被替换，原流程可能仍形成上传候选。
- CI 现于文件集合和 artifact safety 通过后重新解析并调用 `verify_runner_summary`，强制核对 `summary_hash`、target、tenant、release batch、commit、intake manifest hash、全部 adapter completed、空 `not_run` 以及 `release_authorized=false`；随后比较 `config_hash == runner_config_hash(config)`。摘要漂移返回 `ci_runner_summary_invalid`，配置范围漂移返回 `ci_runner_config_scope_mismatch`，均阻断 `safe_for_upload`，不自动重试或覆盖旧目录。
- 新增两项上传后篡改测试，证明即使攻击者重新计算摘要 hash，也不能改变 tenant 或配置范围；原敏感字段、未知文件、符号链接、未签名 envelope 阻断路径保持原 reason。没有新增数据库迁移、客户证据类型、批准或发布放行逻辑。
- Runbook 补充上传前复核顺序和边界：指纹保护来源工件完整性，不等于客户 OIDC、PostgreSQL/RLS、备份恢复、云存储、商业 IdP、真实扫描、客户批准、SLA/RTO/RPO 或远端 Actions 已通过。

验证与边界：

- 客户 CI/runner/接收专项回归 **186 passed**，覆盖 pilot/production 合成执行、来源 checkout 绑定、上传前摘要和配置指纹篡改、GitHub 工件接收、OIDC/备份 CI 防护；没有访问外部 GitHub API、客户环境或客户秘密。
- 第263阶段的 **222 passed** 及其隔离证据未因无关代码重复执行；本阶段新增测试只针对 CI 上传前空档。
- `compileall`、前端 `npm run typecheck`、`git diff --check` 均通过；隔离证据目录 `/private/tmp/fengkong-ci-upload-264-y8iZVQ/`（`related-final.xml`、`related-final.log`、`verification-summary.txt`）已保存。不把本地合成工件或摘要指纹描述为真实客户验收。

方向反思：本阶段把第263阶段的摘要绑定从“接收端可验证”前移到“来源 CI 允许上传前必须验证”，覆盖了证据生成到运输之间的实际时间窗，仍然直接服务证据驱动发布而非新增孤立页面。下一阶段优先在授权客户窗口用真实变更系统导出、execution receipt 和该 CI 工件完成端到端联验；没有授权时继续只加强现有门禁合同，不伪造外部通过。

264恢复上下文：代码涉及 `scripts/customer_evidence_ci.py`、`scripts/customer_evidence_runner.py`、`scripts/receive_customer_artifact.py` 及对应 CI/接收测试和客户试点 Runbook/本记录。证据根为 `/private/tmp/fengkong-ci-upload-264-y8iZVQ/`，不上传、不提交、不推送；工作树历史改动、未跟踪材料和旧数据库均保留。下一阶段不要重复无新修改的186项专项，不要把 CI 指纹当作来源 workflow 或客户依赖通过，不要移动/删除用户文件，不使用子代理。

### 第265阶段：GitHub run/attempt 与客户 runner execution_id 绑定（2026-10-28）

- 承接第264阶段的上传前摘要校验，发现接收端虽然核对摘要内容和 manifest，但没有验证摘要里的 `execution_id` 是否属于当前 GitHub artifact 来源的 run/attempt，理论上仍可在同一批次中拼接另一轮执行摘要。
- `verify_runner_summary` 现在要求 `execution_id` 为安全引用；CI 上传前将其绑定为 `gha-<GITHUB_RUN_ID>-<GITHUB_RUN_ATTEMPT>`；GitHub artifact 接收端从固定 request 的 run/attempt 推导同一 execution ID 并再次复核。跨 attempt 的摘要即使重新计算 `summary_hash`，也会以 `ci_runner_summary_invalid` 或 `runner_summary_invalid` 阻断。
- 新增 CI 和接收端篡改测试，保留旧 evidence-only 工件兼容性；没有新增客户证据类型、execution receipt 字段、数据库迁移、自动重试或发布放行。
- Runbook 更新执行编号的生成和接收绑定边界，明确它只证明来源工件未跨执行拼接，不证明来源 workflow 成功、客户真实 OIDC/PostgreSQL/备份或发布批准。

验证与边界：

- 客户 CI/runner/接收专项回归 **187 passed**，覆盖 pilot/production 合成执行、checkout 绑定、摘要/配置指纹、execution ID 漂移、GitHub 工件接收及 OIDC/备份 CI 防护；没有访问外部 GitHub API、客户环境或客户秘密。
- `compileall`、前端 `npm run typecheck`、`git diff --check` 均通过；隔离证据目录 `/private/tmp/fengkong-execution-binding-265-AXpKjv/`（`related-final.xml`、`related-final.log`、`verification-summary.txt`）已保存。本阶段不把本地合成工件或 execution ID 绑定描述为真实客户验收。

方向反思：本阶段把证据绑定从配置和摘要完整性推进到“来源执行实例”边界，减少跨重试、跨 attempt 拼接材料的风险，仍围绕证据驱动发布和客户试点可用性。下一阶段优先在授权窗口验证真实客户变更系统导出的 execution receipt 与 `gha-*` 工件能否端到端满足发布门禁；没有授权时继续做合同级审计，不伪造外部通过。

265恢复上下文：代码涉及 `scripts/customer_evidence_runner.py`、`scripts/customer_evidence_ci.py`、`scripts/receive_customer_artifact.py`、`scripts/verify_release_bundle.py`、`scripts/release_review_receipt.py`、`scripts/customer_pilot_release.py`、`scripts/reconcile_release_evidence.py`、`scripts/customer_review_handoff.py`、`scripts/resume_customer_release.py` 及对应测试/Runbook。本阶段尚未收尾静态检查/隔离证据记录；不提交、不推送、不移动或删除用户文件，不使用子代理。

### 第266阶段：runner 摘要贯通 bundle、复核、对账与 resume（2026-10-28）

- 承接第265阶段审计发现：接收端已经验证 `runner-summary.json`，但发布 bundle、独立复核回执和 reconciliation 没有统一携带该摘要，resume handoff 也不会自动把它带入冻结发布链，造成“运输端验证过、发布侧看不到 runner 身份”的信息断层。
- `verify_release_bundle` 新增可选 `customer_runner_summary_path`：验证摘要 hash、target/tenant/batch/commit、manifest hash、adapter 完成状态和 `release_authorized=false`，并将摘要 hash、execution ID、config hash写入 bundle artifact projection。production/pilot 原有 gate 约束不放宽。
- `release_review_receipt` 支持 `customer_runner_summary_hash`，独立复核可精确绑定摘要；摘要存在而回执未绑定或摘要漂移时 bundle 阻断。`reconcile_release_evidence` 对账复核 bundle 声明的摘要 hash，避免只对账普通 evidence 文件。
- `customer_review_handoff` / `resume_customer_release` 将 `runner-summary.json` 纳入可选固定工件；resume 在 assemble、archive 和 reconciliation 阶段继续传递并校验该摘要。历史 handoff 未携带摘要仍兼容，但不能被描述为完成 runner 身份贯通。
- Runbook 增加 resume 场景的固定文件说明。摘要仍不是 execution receipt、客户批准、数据库探针或发布授权；没有新增数据库迁移、客户证据类型、自动重试或外部依赖结论。

验证与边界：

- 发布/对账/复核/归档/resume 相关回归 **129 passed**，覆盖摘要正常绑定、摘要租户漂移阻断、独立复核 hash 绑定及 handoff/resume 传递；前置客户 CI/runner/接收专项 187 项未因无关代码重复执行。
- `compileall`、前端 `npm run typecheck`、`git diff --check` 均通过；隔离证据目录 `/private/tmp/fengkong-release-runner-binding-266-GMI0d6/`（`related-final.xml`、`related-final.log`、`verification-summary.txt`）已保存。没有访问客户 GitHub API、OIDC、PostgreSQL、备份环境或远端 Actions。

方向反思：本阶段把来源执行摘要真正接入发布证据图，而不是停留在接收器排障文件，减少跨层信息丢失并提高客户试点可追溯性。下一阶段优先在授权窗口验证真实客户 execution receipt、变更系统导出和该摘要在 resume 全链路的联合门禁；没有授权时继续只做合同级联通性审计，不伪造外部通过。

266恢复上下文：代码涉及 `scripts/verify_release_bundle.py`、`release_review_receipt.py`、`customer_pilot_release.py`、`reconcile_release_evidence.py`、`customer_review_handoff.py`、`resume_customer_release.py` 及对应测试/Runbook。本阶段最终证据根为 `/private/tmp/fengkong-release-runner-binding-266-GMI0d6/`，不上传、不提交、不推送；工作树历史改动、未跟踪材料和旧数据库均保留。下一阶段不要重复无新修改的343项联合回归，不要把摘要哈希当作客户 execution receipt 或外部依赖通过，不要移动/删除用户文件，不使用子代理。

### 第267阶段：runner 摘要与客户 execution receipt/chain 精确绑定（2026-10-28）

- 承接第266阶段：bundle 已保存 runner 摘要 hash，但客户 execution receipt/chain 可以只绑定 intake envelope 和 deployment identity，未声明它们对应哪份 runner 摘要，存在跨材料拼接风险。
- `customer-execution-receipt-v1` 校验新增可选 `customer_runner_summary_hash`；当 bundle 提供 runner 摘要时，receipt 必须携带与该摘要 canonical JSON SHA-256 相同的值。`customer-execution-chain-v1` 同样声明顶层 hash，并要求链中每份 attempt receipt 都绑定同一 hash；execution scope hash 也包含该字段，避免复核范围遗漏。
- `verify_release_bundle`、`reconcile_release_evidence` 将摘要 hash传入 receipt/chain 校验；摘要存在而 receipt/chain 缺失、漂移或 attempt 未绑定时阻断。命令行增加 `--expected-runner-summary-hash` 和 `--runner-summary-hash`；模板、Runbook同步说明。没有新增数据库迁移、客户证据类型、自动重试或发布放行。

验证与边界：

- execution receipt、execution chain、发布 bundle、对账和复核专项 **86 passed**，覆盖摘要 hash 正确绑定、错 hash 拒绝、跨 attempt 链绑定及 scope hash 更新。
- 第266阶段联合 **343 passed** 已在无本阶段修改前完成；本阶段最终客户证据/发布联合回归 **370 passed**，隔离证据目录 `/private/tmp/fengkong-runner-receipt-binding-267-wINAhD/`（`related-final.xml`、`related-final.log`、`verification-summary.txt`）已保存。
- `compileall`、前端 `npm run typecheck`、`git diff --check` 均通过；没有访问客户 GitHub API、OIDC、PostgreSQL、备份环境、真实变更系统或远端 Actions；本地合成 hash 不能证明客户真实依赖或批准。
方向反思：本阶段将“来源摘要”和“客户声明的真实执行结果”绑定到同一不可变摘要，减少证据图中跨执行拼接的治理风险，继续服务证据驱动发布。下一阶段优先在授权客户窗口验证客户签名 receipt/chain 能否按该合同生成并通过 resume 全链路；无授权时继续做合同和错误路径审计，不伪造外部通过。

### 第268阶段：runner adapter 集合闭合与发布链复核（2026-10-28）

- 承接第267阶段的摘要绑定，审计发现摘要只证明“列出的 adapter 均 completed”，没有证明列表本身等于本次配置或 intake manifest 的执行集合；若有人删减 adapter 后重新计算 `summary_hash`，旧校验仍可能接受不完整摘要。
- `verify_runner_summary` 现在校验 adapter kind 是受支持且安全的引用、列表不重复、全部为 `completed`，并支持 `expected_adapter_kinds` 集合闭合约束。CI 以经 `validate_config` 的配置 adapter 集合为期望值；GitHub artifact 接收端和 release bundle 以 intake manifest 中 `accepted` 的 evidence kind 集合为期望值。pilot 合法地只要求 `oidc/workspace`，production 合法地要求 `oidc/backup/workspace`；legacy evidence-only 工件仍可不携带 runner 摘要。
- 新增 runner、CI、artifact receiver、release bundle 四类漂移测试：即使删减 adapter 后重新计算摘要自身 hash，也会分别以摘要不完整、`ci_runner_summary_invalid`、`runner_summary_invalid` 或 bundle failure 阻断。没有放宽 intake manifest 的必需 evidence、发布授权或历史回执约束。

验证与边界：

- 客户证据/CI/接收/发布联合回归 **374 passed**，隔离证据目录 `/private/tmp/fengkong-adapter-closure-268-Yp6JTv/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；首次在项目根目录执行 `npm run typecheck` 因根目录没有 `package.json` 返回 ENOENT，随后在 `frontend/` 正确执行通过，不修改依赖。
- 本阶段没有客户秘密、外部 GitHub API、真实 OIDC、客户 PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、真实扫描、客户批准、SLA/RTO/RPO 或远端 Actions 条件；本地合成回归和集合 hash 不能描述为客户依赖通过。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段把第267阶段的“摘要与 execution receipt 绑定”进一步收紧为“摘要中的 adapter 集合与实际配置/摄取清单闭合”，覆盖了证据生成、运输和发布验证之间的删减风险，仍直接服务证据驱动发布而非增加孤立页面。下一阶段优先在授权客户窗口用真实配置、execution receipt/chain 和发布 resume 做端到端验收；无授权时继续进行合同级审计，不把集合完整性当作外部系统可用性或客户批准。

268恢复上下文：代码涉及 `scripts/customer_evidence_runner.py`、`scripts/customer_evidence_ci.py`、`scripts/receive_customer_artifact.py`、`scripts/verify_release_bundle.py` 及对应四类测试。本阶段最终联合材料为 `/private/tmp/fengkong-adapter-closure-268-Yp6JTv/related-final.xml` 和 `related-final.log`；不要重复无新修改的374项默认回归，不要把本地摘要/集合校验升级为客户真实依赖验收，不要移动/删除用户文件，不使用子代理。

### 第269阶段：冻结复核 handoff 的 runner 摘要集合门禁（2026-10-28）

- 承接第268阶段：CI、GitHub artifact 接收和 release bundle 已验证 runner adapter 集合，但 `customer_review_handoff` 在冻结客户人工复核包时只校验文件 hash 和 intake manifest；一个自哈希正确但删减 adapter 的摘要仍可能先进入 frozen review，直到后续 bundle 才被发现。
- handoff 的 prepare/verify 现在在发现 `runner-summary.json` 时，按同一 intake manifest 的 `status=accepted` evidence kind 集合调用 `verify_runner_summary`，复核 target、tenant、release batch、commit、manifest hash、摘要完整性、adapter kind 唯一且集合闭合。历史不带 runner 摘要的 evidence-only handoff 保持兼容；携带摘要但缺失、重复或多出 adapter 的 handoff 在冻结和下载复核阶段阻断。resume 复用同一 `verify_handoff`，不新增平行证据格式或自动重试。
- 新增 handoff 正常闭合及“重新计算 summary hash 后删减 adapter”阻断测试，Runbook/README 补充冻结前集合校验用途和边界。摘要仍不是客户 execution receipt、批准、真实 OIDC/PostgreSQL/备份或发布授权。

验证与边界：

- 客户证据、CI、接收、handoff、resume、发布 bundle/归档/对账联合回归 **376 passed**，隔离证据目录 `/private/tmp/fengkong-handoff-runner-269-ZngCHo/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；前端检查在 `frontend/` 执行，项目根目录没有 package.json。没有安装或升级依赖。
- 本阶段没有客户秘密、外部 GitHub API、真实 OIDC、客户 PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、真实扫描、客户批准、SLA/RTO/RPO 或远端 Actions 条件；本地合成回归不能描述为客户外部依赖已通过。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段将 adapter 集合闭合从“发布最终验证”前移至“客户人工复核包冻结”，使客户看到的冻结材料与实际 intake 集合一致，减少晚发现和人工复核误用风险，仍围绕证据驱动发布而非增加孤立页面。下一阶段优先在授权客户窗口验证真实 runner 摘要、execution receipt/chain 与 handoff/resume 的端到端合同；无授权时继续做入口闭合和错误路径审计，不把本地集合校验当作客户依赖通过。

269恢复上下文：代码涉及 `scripts/customer_review_handoff.py`、`tests/test_customer_review_handoff.py`、客户 Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-handoff-runner-269-ZngCHo/related-final.xml` 和 `related-final.log`；不要重复无新修改的376项默认回归，不要把 handoff hash 或 adapter 集合完整性升级为客户真实验收，不要移动/删除用户文件，不使用子代理。

### 第270阶段：runner 摘要时间窗口与 intake 生成时刻绑定（2026-10-28）

- 承接第269阶段的 handoff 集合门禁，继续审计发现 `verify_runner_summary` 原先只检查摘要 hash 和字段相等性，没有强制 `started_at/finished_at` 存在、带时区、顺序正确，也没有把摘要时间与 intake manifest 的生成时间联系起来；自哈希正确的缺失/倒置/明显陈旧时间仍可能进入后续材料。
- runner 摘要现在必须有可解析的时区时间，`finished_at` 不得早于 `started_at`；CI、GitHub artifact 接收、handoff、release bundle 均把 manifest `generated_at` 传入校验，允许最多5分钟的受控时钟漂移，但拒绝 runner 开始晚于 manifest 或结束早于 manifest 的明显时间错配。旧 evidence-only 工件仍不携带摘要时保持原兼容路径。
- 新增缺失开始时间、结束早于开始、开始时间晚于 manifest 三类回归，并同步 Runbook/README 的运维说明。时间校验仍只证明材料的内部时序一致性，不证明客户 OIDC、PostgreSQL、备份恢复或审批实际发生。

验证与边界：

- 客户证据、CI、接收、handoff、resume、发布 bundle/归档/对账联合回归 **379 passed**，隔离证据目录 `/private/tmp/fengkong-summary-time-270-rGpByj/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；没有安装或升级依赖。
- 本阶段没有客户秘密、外部 GitHub API、真实 OIDC、客户 PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、真实扫描、客户批准、SLA/RTO/RPO 或远端 Actions 条件；本地时间和 hash 回归不能描述为客户外部依赖已通过。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段把 runner 摘要从“结构完整”推进到“结构与时间语义一致”，减少跨执行、旧摘要和时间倒置材料进入客户发布链的风险，仍服务证据驱动发布而不是堆叠界面。下一阶段优先在授权客户窗口验证真实 runner 时钟、execution receipt/chain、handoff/resume 和发布门禁的端到端时序；无授权时继续做合同级边界审计，不把本地时间校验升级为真实依赖验收。

270恢复上下文：代码涉及 `scripts/customer_evidence_runner.py`、`scripts/customer_evidence_ci.py`、`scripts/receive_customer_artifact.py`、`scripts/customer_review_handoff.py`、`scripts/verify_release_bundle.py` 及对应测试/Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-summary-time-270-rGpByj/related-final.xml` 和 `related-final.log`；不要重复无新修改的379项默认回归，不要把摘要时间窗口或 manifest hash 当作客户真实依赖验收，不要移动/删除用户文件，不使用子代理。

### 第271阶段：客户来源工作流的证据合同静态闭合审计（2026-10-28）

- 承接第270阶段，复核 `.github/workflows/customer-evidence.yml`、`customer-release-resume.yml` 与 `platform-quality.yml` 的真实入口，确认 runner 摘要的时间/集合校验已经由 CI、接收、handoff、bundle 和 resume 复用；没有发现可绕过 `customer_evidence_ci` 直接上传未验证目录的现有路径。
- 来源工作流仍只接受 `workflow_dispatch`，固定 checkout `github.sha`、`contents: read`、客户受保护 environment、租户并发锁、备份显式授权、上传条件 `safe_for_upload=true` 和固定 artifact。发布 resume 仍固定同仓库成功 workflow、run/attempt、artifact digest、原批次及独立 handoff hash；不自动 dispatch、不执行下载包代码、不自动重试。
- 本阶段没有新增代码，因为审计结果显示第270阶段的时间合同已覆盖当前工作流入口；补充了记录中的工作流边界结论，避免把静态 YAML 检查误称为远端 Actions 已通过。真实客户 workflow、OIDC、PostgreSQL/RLS、备份/云 S3、商业 IdP、扫描、批准、SLA/RTO/RPO 仍需授权窗口执行。

验证与边界：

- 运行第270阶段同一客户证据/发布联合回归 **379 passed**（证据仍为 `/private/tmp/fengkong-summary-time-270-rGpByj/related-final.xml` 与 `related-final.log`），本阶段无代码变更，不重复生成另一份等价测试证据。
- 只读审计覆盖来源工作流、resume 工作流和 release workflow 的权限、environment、固定来源、artifact 上传条件及调用脚本；`compileall`、`git diff --check`、前端 `npm run typecheck` 已在第270阶段通过。
- 没有访问外部 GitHub API 或执行远端 Actions；没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段避免在没有外部授权时继续堆叠本地功能，改为核对真实客户交付入口是否仍可绕过既有证据门禁；结果表明当前工作流与第270阶段合同一致，下一步应优先取得客户授权执行一次真实 OIDC/备份证据摄取及 handoff/resume，而不是再增加同义本地校验。整体目标保持 active。

271恢复上下文：本阶段为只读工作流审计，无新增代码；关键入口为 `.github/workflows/customer-evidence.yml`、`.github/workflows/customer-release-resume.yml`、`.github/workflows/platform-quality.yml`。沿用 `/private/tmp/fengkong-summary-time-270-rGpByj/` 的379项最终证据，不要重复无新修改的联合回归，不要把 YAML 静态审计或本地测试升级为客户真实依赖通过，不要移动/删除用户文件，不使用子代理。

### 第272阶段：客户验收事件时间线与责任人语义门禁（2026-10-28）

- 承接第271阶段工作流审计，复核 `customer-pilot-acceptance-v1` 发现其生成端只限制事件类型、时间格式和说明长度，验证端此前没有强制事件 `occurred_at` 有效、按顺序排列、不得晚于 `accepted_at`，也没有重新核对事件 `actor_id` 和 `note` 的安全合同；自哈希正确的异常事件仍可能进入客户验收链。
- `build_acceptance` 与 `verify_acceptance` 现在共同校验：事件必须有受支持类型、带时区时间、按非递减顺序排列、不得晚于验收时间；验证时拒绝未来事件，并要求 `actor_id` 为安全引用、`note` 为不超过240字符的字符串。该记录仍是 hash-only 索引，不复制客户 payload、token、数据库输出或对象存储路径。
- 新增乱序事件、晚于 `accepted_at`、未来事件和非法责任人回归；Runbook/README 补充事件时间线边界。production 的 accepted、独立责任人、批次/租户/release 和 artifact hash 门禁保持不变。

验证与边界：

- 客户证据、CI、接收、验收、handoff、resume、发布 bundle/归档/对账联合回归 **417 passed**，隔离证据目录 `/private/tmp/fengkong-acceptance-events-272-MXNC6k/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；项目根目录没有 `package.json`，根目录 npm 命令的 ENOENT 不代表前端失败，实际已在 `frontend/` 目录完成类型检查。没有安装或升级依赖。
- 本阶段没有客户秘密、外部 GitHub API、真实 OIDC、客户 PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、真实扫描、客户批准、SLA/RTO/RPO 或远端 Actions 条件；本地验收记录和事件时间线测试不能描述为客户外部依赖已通过。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段把“客户验收结论”从可哈希的结构记录推进为可审计的事件时间线和责任人语义，降低未来/乱序/伪责任人事件污染发布链的风险，仍直接服务证据驱动发布。下一阶段应优先在授权客户窗口验证真实客户事件导出、验收记录、execution chain 和 release gate 的时序联验；无授权时继续保持本地证据与外部通过的严格边界。

272恢复上下文：代码涉及 `scripts/customer_pilot_acceptance.py`、`tests/test_customer_pilot_acceptance.py`、客户 Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-acceptance-events-272-MXNC6k/related-final.xml` 和 `related-final.log`；不要重复无新修改的417项默认回归，不要把验收 hash 或事件顺序测试当作客户真实批准，不要移动/删除用户文件，不使用子代理。

### 第273阶段：客户验收 artifact 声明集合严格对账（2026-10-28）

- 承接第272阶段，审计发现 gate/reconciliation/resume 只校验验收记录中与当前流程同名的 artifact hash；验收记录可以额外声明当前流程未提供、未对账的文件，仍可能在部分 hash 匹配时通过，造成“验收覆盖范围”大于实际证据范围。
- `verify_acceptance` 新增可选严格模式 `reject_unexpected_artifacts`。最终发布 gate、reconciliation 和 resume 均启用该模式：验收记录声明的 artifact 集合必须完全属于当前流程已加载并核对的 artifact 集合，且每个 hash 与当前文件一致。reconciliation 对 `archive` 使用客户验收合同中的 canonical 名称 `release-archive`，保持既有材料兼容；直接调用的旧宽松验证仍可用于非发布诊断。
- 新增未对账 artifact 阻断测试，并更新 Runbook/README。该门禁不创建新批准身份、不替代签名或真实客户检查，只防止验收记录扩大其已核对范围。

验证与边界：

- 客户证据、CI、接收、验收、handoff、resume、发布 bundle/归档/对账联合回归 **418 passed**，隔离证据目录 `/private/tmp/fengkong-acceptance-artifact-273-guFV4b/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；没有安装或升级依赖。
- 本阶段没有客户秘密、外部 GitHub API、真实 OIDC、客户 PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、真实扫描、客户批准、SLA/RTO/RPO 或远端 Actions 条件；本地 artifact 集合对账不能描述为客户外部依赖已通过。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段将客户验收从“部分 artifact 能对上”推进为“声明集合与实际发布输入完全闭合”，减少未审材料借助顶层验收 hash 混入生产发布链的风险，直接增强证据驱动发布。下一阶段优先在授权客户窗口验证真实验收记录是否覆盖完整 bundle/archive/reconciliation 集合，并检查客户变更系统导出与该集合的映射；无授权时继续保持严格边界。

273恢复上下文：代码涉及 `scripts/customer_pilot_acceptance.py`、`scripts/pilot_release_gate.py`、`scripts/reconcile_release_evidence.py`、`scripts/resume_customer_release.py`、对应测试/Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-acceptance-artifact-273-guFV4b/related-final.xml` 和 `related-final.log`；不要重复无新修改的418项默认回归，不要把 acceptance hash 或 artifact 集合闭合当作客户真实批准，不要移动/删除用户文件，不使用子代理。

### 第274阶段：execution chain 每个 attempt 的 runner 摘要绑定（2026-10-28）

- 承接第273阶段，审计发现 customer execution chain 顶层已声明 `customer_runner_summary_hash`，但 execution entry 的摘要投影没有保留该字段，验证器也只核对顶层 hash；历史 attempt 被替换或漂移后重新计算 `chain_hash`，可能仍通过结构检查。
- chain 现在在每个 attempt entry 投影 `customer_runner_summary_hash`（仅当原 receipt 声明），并在验证时要求所有 entry 与顶层/当前 runner 摘要一致；未启用摘要时，entry 也不能单独声明该字段。最新 receipt 的原有 hash、签名、scope、部署身份和 intake evidence binding 约束保持不变。
- 新增“历史 attempt 摘要漂移但重新计算 chain hash”阻断测试，Runbook/README 补充顶层与每个 attempt 双重绑定说明。该改动不执行客户探针、不新增批准身份或数据库迁移。

验证与边界：

- 客户证据、CI、接收、execution receipt/chain、验收、handoff、resume、发布 bundle/归档/对账联合回归 **419 passed**，隔离证据目录 `/private/tmp/fengkong-chain-summary-binding-274-WsonWf/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；没有安装或升级依赖。
- 本阶段没有客户秘密、外部 GitHub API、真实 OIDC、客户 PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、真实扫描、客户批准、SLA/RTO/RPO 或远端 Actions 条件；本地 chain/hash 回归不能描述为客户外部依赖已通过。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段把 runner 摘要绑定从 chain 顶层收紧到每次历史 attempt，避免失败重试历史在链 hash 重算后被静默替换，继续增强证据驱动发布的可追溯性。下一阶段优先在授权客户窗口验证完整 receipt 历史、签名目录、runner 摘要和 release resume 的真实导出能否一起通过；无授权时继续保持本地证据与外部通过的边界。

274恢复上下文：代码涉及 `scripts/customer_execution_chain.py`、`tests/test_customer_execution_chain.py`、客户 Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-chain-summary-binding-274-WsonWf/related-final.xml` 和 `related-final.log`；不要重复无新修改的419项默认回归，不要把 chain hash 或 attempt 绑定当作客户真实签名/批准，不要移动/删除用户文件，不使用子代理。

### 第275阶段：execution chain attempt 的受信签名元数据闭合（2026-10-28）

- 承接第274阶段，审计发现 chain 顶层可声明 `signature_policy=trusted_directory`、`signatures_verified=true`，但 attempt entry 的签名元数据没有在验证端强制闭合；顶层声明与历史条目可能不一致。
- 当 chain 使用受信目录策略时，验证器现在要求每个 attempt entry 明确 `signature_present=true`、Ed25519 算法和安全 `signature_key_id`；仍由对应最新 receipt 的实际签名和受信目录完成密码学复核，entry 元数据只做索引一致性检查，不冒充历史 receipt 的重新签名验证。hash-only pilot chain 继续兼容不带签名元数据的历史形状。
- 新增历史 attempt 删除签名元数据但重算 chain hash 的阻断测试，并更新 Runbook/README。没有新增签名身份、数据库迁移或自动批准。

验证与边界：

- 客户证据、CI、接收、execution receipt/chain、验收、handoff、resume、发布 bundle/归档/对账联合回归 **420 passed**，隔离证据目录 `/private/tmp/fengkong-chain-signature-metadata-275-vbLLQg/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；没有安装或升级依赖。
- 本阶段没有客户秘密、外部 GitHub API、真实 OIDC、客户 PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、真实扫描、客户批准、SLA/RTO/RPO 或远端 Actions 条件；本地签名元数据和 hash 回归不能描述为客户外部依赖已通过。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段进一步收紧受信签名策略在历史 attempt 上的结构一致性，减少“顶层声称全链签名、历史条目却没有签名声明”的审计歧义；同时明确该索引检查不替代历史 receipt 的密码学复核。下一阶段优先在授权客户窗口交付完整历史 signed receipt、受信目录和 chain，验证真实导出能否通过发布 resume；无授权时保持外部结果边界。

275恢复上下文：代码涉及 `scripts/customer_execution_chain.py`、`tests/test_customer_execution_chain.py`、客户 Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-chain-signature-metadata-275-vbLLQg/related-final.xml` 和 `related-final.log`；不要重复无新修改的420项默认回归，不要把 entry 元数据校验当作历史 receipt 密码学验收，不要移动/删除用户文件，不使用子代理。

### 第276阶段：production custody artifact 集合完整性（2026-10-28）

- 承接第275阶段，审计 `customer_artifact_custody.verify_custody_manifest` 发现它只遍历清单中声明的 artifact；当前 release 流程实际提供了但 custody 未声明的额外文件不会被拒绝，部分 custody 可能被误解释为完整发布保管范围。
- 新增显式 `require_complete_artifacts` 校验模式。启用时必须传入当前流程的 artifact mapping，清单 kind 集合与该 mapping 严格相等：漏列当前文件或多列流程未提供的文件都会阻断；未提供 mapping 也会阻断。默认保持宽松，兼容历史 pilot/诊断记录。
- production bundle 和 production reconciliation 现在启用该模式，并共用 `RELEASE_CUSTODY_ARTIFACT_KINDS` 词汇（readiness、preflight、intake manifest 以及实际提供的运行时/复核/事件/客户执行/runner 摘要/联演/SLA 文件）。bundle、archive、custody 自身、受信目录和客户验收记录不纳入该集合，避免自引用或把独立合同混为 custody；bundle/reconciliation 原有各自 hash、批次、租户、部署身份门禁保持不变。
- pilot/直接诊断仍可使用部分 custody，但文档明确其不等于完整 production custody。完整清单应在最终 preflight 与复核材料确定后生成；resume 不代客户生成或修改 custody。集合闭合只证明当前文件范围与 hash 一致，不证明客户批准、真实 OIDC/PostgreSQL/备份/S3/扫描、SLA/RTO/RPO 或远端 Actions 已通过。

验证与边界：

- 新增 custody 严格集合、缺少当前文件、额外文件、缺少当前 mapping，以及 production bundle/reconciliation 调用路径回归。
- 客户证据、CI、接收、execution receipt/chain、验收、handoff、resume、发布 bundle/归档/对账联合回归 **422 passed**；隔离证据目录 `/private/tmp/fengkong-custody-complete-276-qydQ8i/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；未安装或升级依赖。
- 本阶段未访问外部 GitHub API，未执行真实客户 OIDC、PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、扫描、审批或远端 Actions；本地集合严格校验不能描述为客户真实环境验收。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段没有继续堆叠 UI，而是把 custody 从“声明了什么就核对什么”推进到 production release 输入集合闭合，减少未纳入复核的文件借助 hash-only 清单进入发布链的风险；同时保留 pilot/诊断兼容，避免历史证据被无意改写。整体目标仍保持证据驱动发布、真实依赖验收和客户试点可用性。下一阶段优先在有授权的客户窗口验证最终 preflight、review、execution chain 与完整 custody 的真实导出是否可同批通过；无授权时继续做入口一致性与错误路径审计，不把本地回归升级为外部通过。

276恢复上下文：代码涉及 `scripts/customer_artifact_custody.py`、`scripts/verify_release_bundle.py`、`scripts/reconcile_release_evidence.py`、`tests/test_customer_artifact_custody.py`、`tests/test_verify_release_bundle.py`、`tests/test_reconcile_release_evidence.py`、客户 Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-custody-complete-276-qydQ8i/related-final.xml` 和 `related-final.log`；不要重复无新修改的422项默认回归，不要把完整 custody 集合或 hash 当作客户真实批准/真实依赖验收，不要移动/删除用户文件，不使用子代理。

### 第277阶段：custody 文件名与当前路径绑定（2026-10-28）

- 承接第276阶段，继续审计 custody entry 的“kind → 当前文件”绑定。此前校验会按 kind 找到当前路径并重新计算 hash，但没有比较 manifest 声明的 `filename` 与实际路径 basename；攻击者或误操作可在 hash 不变时伪造接收文件名，降低交付对账的可读性和证据指向性。
- `verify_custody_manifest` 现在在每个 entry 有当前路径时要求 `filename == path.name`，文件内容 hash、批次、部署身份校验仍照常执行。该检查不改变部分 pilot/诊断的集合宽松语义，只阻断当前文件名漂移。
- Runbook/README 明确说明文件名绑定、production 完整集合和自引用排除边界；不把 filename/hash 一致性升级为客户批准或真实依赖验收。

验证与边界：

- 新增“同 hash 但 manifest filename 漂移”阻断测试，并保留第276阶段完整集合、bundle、reconciliation 回归。
- 客户证据、CI、接收、execution receipt/chain、验收、handoff、resume、发布 bundle/归档/对账联合回归 **422 passed**；隔离证据目录 `/private/tmp/fengkong-custody-filename-277-ry3NHa/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；未安装或升级依赖。
- 本阶段未访问外部 GitHub API，未执行真实客户 OIDC、PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、扫描、审批或远端 Actions；本地文件名/hash 回归不能描述为客户真实环境验收。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段继续沿证据指向性补强交付链，而不是增加页面功能；当前 custody 既能防内容替换，也能防 kind 对应文件名被静默改写。下一阶段优先审计 custody manifest 的 filename 唯一性与归档 artifact filename 合同是否在所有入口一致，再在授权客户窗口验证真实下载包重命名/替换能否被完整链路发现。整体目标仍保持证据驱动发布、真实依赖验收和客户试点可用性。

277恢复上下文：代码涉及 `scripts/customer_artifact_custody.py`、`tests/test_customer_artifact_custody.py`、客户 Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-custody-filename-277-ry3NHa/related-final.xml` 和 `related-final.log`；不要重复无新修改的422项默认回归，不要把 filename/hash 校验当作客户真实批准/真实依赖验收，不要移动/删除用户文件，不使用子代理。

### 第278阶段：archive artifact basename 唯一性（2026-10-28）

- 承接第277阶段，审计 `release_bundle_archive` 与 `verify_archive_manifest` 发现 archive 只要求 artifact kind 唯一，不要求 basename 唯一；来自不同目录的两个 JSON 可以以相同文件名进入 hash-only 归档，下载和人工复核时无法无歧义指向原文件。
- archive builder 现在拒绝重复或无效 basename；release gate 验证器也重新检查 filename 安全性和唯一性，因此手工篡改 archive 后重新计算 `archive_hash` 仍会被阻断。reconciliation 复用同一 gate，继续核对当前路径 basename、content hash 和 kind。
- Runbook/README 补充同名冲突、重命名和下载对账边界。该门禁只消除归档索引歧义，不证明客户来源、批准或真实 OIDC/PostgreSQL/备份/S3/扫描已执行。

验证与边界：

- 新增 archive builder 重复 basename 阻断、archive gate 重算 hash 后的重复 filename 阻断测试；保留 custody filename/集合及 reconciliation 回归。
- 客户证据、CI、接收、execution receipt/chain、验收、handoff、resume、发布 bundle/归档/对账联合回归 **424 passed**；隔离证据目录 `/private/tmp/fengkong-archive-filename-278-rUPJvY/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；未安装或升级依赖。
- 本阶段未访问外部 GitHub API，未执行真实客户 OIDC、PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、扫描、审批或远端 Actions；本地 archive filename 回归不能描述为客户真实环境验收。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段把文件指向性从 custody 扩展到 archive/gate，减少“kind 不重复但文件名相同”的人工交付歧义，仍围绕可审计发布主线而非孤立增强。下一阶段优先审计 archive 当前 artifact 集合是否与 bundle 声明集合闭合（不只检查已有条目），再在授权客户窗口验证真实下载包的目录结构和重命名防护。整体目标仍保持证据驱动发布、真实依赖验收和客户试点可用性。

278恢复上下文：代码涉及 `scripts/release_bundle_archive.py`、`scripts/pilot_release_gate.py`、`tests/test_release_bundle_archive.py`、客户 Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-archive-filename-278-rUPJvY/related-final.xml` 和 `related-final.log`；不要重复无新修改的424项默认回归，不要把 archive filename 唯一性或 hash 当作客户真实批准/真实依赖验收，不要移动/删除用户文件，不使用子代理。

### 第279阶段：production archive 与 bundle artifact 集合闭合（2026-10-28）

- 承接第278阶段，审计发现 archive 即使自身 hash、kind 和 filename 都有效，也可能漏登记 bundle 已声明的文件型 artifact hash；原 gate 只检查 archive 当前 entry，不反向检查 bundle 的声明集合，形成“bundle 有证据、archive 未索引”的闭合缺口。
- 新增 bundle→archive 文件型 hash 映射合同：`preflight`、`intake-manifest`、受信目录、复核回执、运行时身份、release event、customer execution receipt/chain、runner 摘要、联演、SLA 和 custody（若 bundle 声明）必须对应 archive entry。production 下 builder 和 gate 默认启用，缺少 entry 会阻断；pilot/诊断可通过显式 `require_bundle_artifacts` 选择严格模式，历史部分 archive 保持兼容。
- production assembly 会把同一调用已传入的上述文件自动登记到 archive，减少 CLI/workflow 只更新 bundle 参数而忘记 archive 参数的漂移；`custody` 输入统一投影为 canonical `custody-manifest`，reconciliation 同时兼容并规范该别名。客户验收记录仍可作为额外 archive artifact，不替代 bundle 已声明文件。
- Runbook/README 已同步闭合规则和边界。该合同只保证发布索引覆盖范围一致，不证明客户 OIDC、PostgreSQL/RLS、备份恢复、S3、商业 IdP、扫描、批准或 SLA/RTO/RPO 已真实通过。

验证与边界：

- 新增严格 builder/gate 漏登记阻断、production 默认严格模式和 archive custody canonical alias 回归；局部 archive/release/resume/reconciliation 回归 **120 passed**。
- 客户证据、CI、接收、execution receipt/chain、验收、handoff、resume、发布 bundle/归档/对账联合回归 **427 passed**；隔离证据目录 `/private/tmp/fengkong-archive-closure-279-sSs89u/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；未安装或升级依赖。
- 本阶段未访问外部 GitHub API，未执行真实客户 OIDC、PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、扫描、审批或远端 Actions；本地 archive 集合回归不能描述为客户真实环境验收。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段把证据闭合从 custody/archive 自身完整性推进到 bundle 声明集合反向覆盖，降低“最终摘要看似通过但归档漏项”的交付风险；同时保留 pilot 的显式宽松路径，避免历史材料被无意改写。下一阶段优先审计 archive artifact 的 canonical kind/别名在 workflow、resume、reconciliation 和客户验收之间是否完全一致，并在授权客户窗口验证最终下载包的集合闭合。整体目标仍保持证据驱动发布、真实依赖验收和客户试点可用性。

279恢复上下文：代码涉及 `scripts/pilot_release_gate.py`、`scripts/release_bundle_archive.py`、`scripts/customer_pilot_release.py`、`scripts/reconcile_release_evidence.py`、对应测试及客户 Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-archive-closure-279-sSs89u/related-final.xml` 和 `related-final.log`；不要重复无新修改的427项默认回归，不要把 archive/bundle 集合闭合或 hash 当作客户真实批准/真实依赖验收，不要移动/删除用户文件，不使用子代理。

### 第280阶段：artifact kind canonical 命名跨入口统一（2026-10-28）

- 承接第279阶段，盘点 bundle、archive、reconciliation、resume、客户验收和 workflow 的 artifact kind，发现 archive 使用公开 `custody-manifest`，reconciliation 内部使用 `custody`，客户验收/门禁没有从 archive entry 投影额外文件 hash；同一 custody 或 archive entry 在不同入口可能被当作不同 kind，或无法被验收记录绑定。
- 新增 canonical archive kind 辅助映射：`custody-manifest` 是公开名称，内部 `custody` 只在 reconciliation 归一化；`release-archive` 仅表示客户验收绑定 archive 本身。release gate 现在将 archive 中每个 file-backed entry 的 `content_hash` 投影为客户验收可绑定的 canonical kind，未知/未提供 kind 仍由严格验收门禁阻断。
- 新增 gate 对 archive entry 的客户验收绑定测试，以及 reconciliation 对 `custody-manifest` alias 的闭环测试；workflow 当前 archive 参数已使用 canonical `custody-manifest`，未修改其外部执行权限或来源策略。文档同步说明命名合同。
- 该改动只统一 hash-only 索引的命名和绑定，不证明客户 OIDC、PostgreSQL/RLS、备份恢复、S3、商业 IdP、扫描、批准或 SLA/RTO/RPO 已真实通过。

验证与边界：

- 客户证据、CI、接收、execution receipt/chain、验收、handoff、resume、发布 bundle/归档/对账联合回归 **429 passed**；隔离证据目录 `/private/tmp/fengkong-kind-canonical-280-XfG18Y/`（`related-final.xml`、`related-final.log`）已保存。
- `compileall`、`git diff --check`、前端 `npm run typecheck` 均通过；未安装或升级依赖。
- 本阶段未访问外部 GitHub API，未执行真实客户 OIDC、PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、扫描、审批或远端 Actions；本地 kind/hash 对账不能描述为客户真实环境验收。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段完成了发布索引在不同责任边界间的命名统一，减少“文件已在 archive 但验收记录无法正确绑定”的运维歧义，继续服务证据驱动发布。下一阶段优先审计 workflow 上传 artifact 的 ZIP 内部路径与 archive filename 是否也遵循同一 canonical 合同，并在授权客户窗口验证真实下载、解包和验收导出的一致性。整体目标仍保持证据驱动发布、真实依赖验收和客户试点可用性。

280恢复上下文：代码涉及 `scripts/pilot_release_gate.py`、`scripts/reconcile_release_evidence.py`、`tests/test_pilot_release_gate.py`、`tests/test_reconcile_release_evidence.py`、客户 Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-kind-canonical-280-XfG18Y/related-final.xml` 和 `related-final.log`；不要重复无新修改的429项默认回归，不要把 kind canonical/hash 绑定当作客户真实批准/真实依赖验收，不要移动/删除用户文件，不使用子代理。

### 第281阶段：客户证据 ZIP 路径与文件名合同闭合审计（2026-10-28）

- 承接第280阶段，逐项审计 `.github/workflows/customer-evidence.yml` 的上传路径、`scripts.customer_evidence_ci` 的输出目录、`scripts.receive_customer_artifact.extract_fixed_files` 的固定允许集合，以及 release workflow / resume 对接收后相对路径的使用。
- 当前来源 CI 生成的集合为 `runner-summary.json`、`evidence/intake-manifest.json` 和按 adapter 选择的 `evidence/*.json`；接收器额外允许既定可选交付文件，但不会接受未知路径。工作流选定目录 `supplier-risk-agent-demo/customer-evidence-run/` 仅作为上传根，ZIP 内必须从 `runner-summary.json` 或 `evidence/` 开始；接收后输出的 basename 直接用于 bundle/archive/custody 对账。
- 审计未发现可绕过现有固定路径合同的生产缺口：接收器已拒绝根目录前缀、绝对路径、目录穿越、反斜杠、重复 entry、符号链接、非普通文件、加密 ZIP、超大文件及未知条目；CI 上传前已重新核对相对文件集合、文件大小、摘要、安全扫描、manifest 与 runner summary。新增回归用例锁定 `customer-evidence-run/` 前缀必须在发布任何文件前阻断，防止未来 GitHub artifact 行为或工作流改动造成 basename 漂移。
- Runbook/README 已明确 GitHub artifact 根目录语义、固定 ZIP 结构、前缀/重命名/同名冲突处理及“运输校验不等于客户依赖验收”的边界。没有改变历史 evidence-only 接收兼容路径，也没有允许手工解包后改写原始交付含义。

验证与边界：

- 局部客户证据/接收/CI/workflow 合同回归 **141 passed**。
- 开发模式全量后端回归 **2138 passed、13 skipped、172 warnings、1828 subtests passed**；证据目录 `/private/tmp/fengkong-zip-layout-281-nBqLKl/`，包含 `related-final.xml` 与 `related-final.log`。
- `../.venv/bin/python -m compileall -q scripts backend rating tests`、`git diff --check`、`frontend/npm run typecheck` 均通过。直接在默认生产/OIDC环境运行 pytest 会因缺少 issuer/JWKS 在收集阶段安全阻断；按项目约定显式使用隔离 `APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false` 后通过，这不是客户环境结果。
- 本阶段未访问外部 GitHub API，未执行真实客户 OIDC、PostgreSQL/RLS、备份恢复、云 S3、商业 IdP、扫描、客户批准、SLA/RTO/RPO 或远端 Actions；本地 ZIP/路径回归不能描述为客户真实依赖验收。没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理。

方向反思：本阶段没有继续增加同义运行时校验，而是把来源 CI、GitHub artifact、接收器及后续发布对账之间的路径假设写成可执行回归和操作合同，降低“ZIP 可下载但解包后无法唯一对应 archive/custody 文件”的交付风险。整体目标仍保持证据驱动发布、真实依赖验收与客户试点可用性；下一阶段优先在获得客户授权的窗口执行一次真实 artifact 下载/解包/复核端到端演练，或继续审计 handoff/resume 的同一 ZIP 路径合同，不把本地通过升级为外部通过。

281恢复上下文：代码涉及 `tests/test_receive_customer_artifact.py`、`docs/customer-pilot-release-runbook.md`、`README.md`；生产接收逻辑本阶段未需修改，既有固定路径实现仍在 `scripts/receive_customer_artifact.py` 和 `scripts/customer_evidence_ci.py`。本阶段最终联合材料为 `/private/tmp/fengkong-zip-layout-281-nBqLKl/related-final.xml` 和 `related-final.log`；不要重复无新修改的2138项默认回归，不要把 ZIP 前缀阻断或路径集合一致当作客户真实批准/真实依赖验收，不要移动/删除用户文件，不使用子代理。

### 第282阶段：handoff/resume 双工件 ZIP 路径闭合（2026-10-28）

- 承接第281阶段，继续审计 `customer_review_handoff.prepare_handoff/verify_handoff`、`resume_customer_release._receive`、`customer-review-handoff` 上传路径和 `customer-release-resume` 输出路径。两类来源均复用 `receive_customer_artifact.extract_fixed_files` 的固定相对路径合同；handoff 另外以 `handoff-manifest.json` 固定实际文件集合和 SHA-256，resume 在重新执行探针前先完成两份 ZIP 的来源、路径、安全和 hash 校验。
- 新增 handoff ZIP 保留 `customer-review-handoff/` 前缀、复核 ZIP 保留 `customer-release-review/` 前缀的阻断回归；两者均在任何数据库/OIDC/runtime probe 前失败且不创建输出目录。新增 workflow 静态合同，锁定 Platform Quality 的 handoff 上传根和 Customer Release Resume 的输出根，防止后续修改把选择目录误写入 ZIP 内部。
- Runbook/README 明确 handoff、review、resume 三个上传根只作为 artifact root，ZIP 内必须直接出现固定根文件；重命名、目录前缀、额外目录、重复条目、符号链接和 hash 漂移继续阻断。复核回执仍不是数字签名批准，resume 仍不部署、不自动批准。

验证与边界：

- handoff/resume 定向回归 **68 passed**。
- 开发模式全量后端回归 **2141 passed、13 skipped、172 warnings、1828 subtests passed**；证据目录 `/private/tmp/fengkong-handoff-layout-282-AtWVMC/`，包含 `related-final.xml` 与 `related-final.log`。
- `../.venv/bin/python -m compileall -q scripts backend rating tests`、`git diff --check`、`frontend/npm run typecheck` 均通过。测试使用隔离 `APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false`；这只证明本地合同和回归，不代表客户 GitHub Actions、OIDC、PostgreSQL、备份恢复、商业 IdP、S3、审批或远端 runner 已通过。
- 本阶段没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理；未访问外部 GitHub API 或客户环境。

方向反思：本阶段把上一阶段的来源 artifact 路径合同延伸到人工复核 handoff 和 resume 双来源，确保“可下载”不会被误认为“可安全续办”。下一阶段应优先审计 handoff/resume 的可选 artifact（runner summary、execution chain、custody、验收）在 ZIP 文件名、manifest kind、archive canonical kind 之间的映射，或在获得授权后执行真实双 workflow 下载/解包/复核演练；继续保持本地证据与客户外部通过的严格边界。

282恢复上下文：代码涉及 `tests/test_resume_customer_release.py`、`docs/customer-pilot-release-runbook.md`、`README.md`；固定解包实现仍位于 `scripts/receive_customer_artifact.py`，handoff/resume 业务映射位于 `scripts/customer_review_handoff.py` 与 `scripts/resume_customer_release.py`。本阶段最终联合材料为 `/private/tmp/fengkong-handoff-layout-282-AtWVMC/related-final.xml` 和 `related-final.log`；不要重复无新修改的2141项默认回归，不要把 ZIP 路径阻断或 handoff hash 当作客户真实批准/真实依赖验收，不要移动/删除用户文件，不使用子代理。

### 第283阶段：可选 handoff artifact 的 canonical kind 映射闭合（2026-10-28）

- 承接第282阶段，盘点 `OPTIONAL_FILES`、`customer_review_handoff.ARTIFACT_FILES`、resume 的归档输入、bundle/archive 字段、reconciliation alias 和客户验收可绑定 kind。现有具体映射没有发现已存在的错配，但原先通过多个字典合并和多处手工登记维护，未来新增相同 basename 可能静默覆盖 kind，未来新增可选文件也可能漏进 archive。
- 新增 `ARTIFACT_ARCHIVE_KINDS` 单一映射：execution receipt/chain、custody、runner summary、runtime、联演、SLA 和客户验收分别映射到公开 canonical archive kind；handoff 准备/验证前强制检查 kind 集合、basename 唯一性、根路径安全性和 canonical kind 格式。重复 basename 或映射集合漂移在读取/写入文件前以固定错误码阻断。
- `resume_customer_release` 改为按该映射统一登记可选文件到 archive；原有 receipt/chain/SLA/rehearsal 的显式 assembly 参数继续做内容校验，release event log 仍由独立事件合同自动登记。新增 resume 归档 kind 回归，证明 runtime、customer execution receipt 和 customer acceptance 不会被解释成其他 artifact。
- Runbook/README 补充 kind→basename 一一映射和 canonical archive 说明；该阶段没有改变历史 pilot/diagnostic 宽松合同，也没有把 hash 或映射一致性当作客户批准。

验证与边界：

- handoff/resume、bundle/archive、reconciliation、release gate 定向回归 **151 passed**。
- 开发模式全量后端回归 **2143 passed、13 skipped、172 warnings、1828 subtests passed**；证据目录 `/private/tmp/fengkong-optional-mapping-283-7jbOHC/`，包含 `related-final.xml` 与 `related-final.log`。
- `../.venv/bin/python -m compileall -q scripts backend rating tests`、`git diff --check`、`frontend/npm run typecheck` 均通过。测试使用隔离 `APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false`；本地回归不代表客户真实 OIDC、PostgreSQL/RLS、备份恢复、S3、商业 IdP、审批、扫描、SLA/RTO/RPO 或远端 Actions 已通过。
- 本阶段没有提交、推送、移动、删除或覆盖用户文件，也未使用子代理；未访问外部 GitHub API 或客户环境。

方向反思：本阶段把“文件能被运输”进一步推进为“可选 kind、basename、archive canonical kind 和 resume 登记由同一合同驱动”，减少后续扩展时的静默漏归档和错误解释风险。下一阶段优先审计客户验收 artifact 对这些可选 canonical kind 的完整投影，或在获得授权后执行真实双 workflow 的可选材料下载、验签、归档和验收联验；继续保持外部结果不伪造。

283恢复上下文：代码涉及 `scripts/customer_review_handoff.py`、`scripts/resume_customer_release.py`、`tests/test_customer_review_handoff.py`、`tests/test_resume_customer_release.py`、客户 Runbook/README。本阶段最终联合材料为 `/private/tmp/fengkong-optional-mapping-283-7jbOHC/related-final.xml` 和 `related-final.log`；不要重复无新修改的2143项默认回归，不要把 canonical kind 或 basename 校验当作客户真实批准/真实依赖验收，不要移动/删除用户文件，不使用子代理。

### 第284阶段：验收时序审计与 canonical 映射唯一性（2026-10-28）

- 审计 production gate、reconciliation 和 resume：验收记录当前只需绑定其声明的已提供 artifact，不能由通过状态推断客户已签收最终全部文件。resume 的回传验收仅绑定冻结 readiness，复核回执绑定该验收，bundle 绑定回执，archive 绑定 bundle；要求同一验收记录反向绑定最终 archive 会形成循环依赖，不能直接增加完整集合门禁。初步试验已撤回，现有可运行合同未改动。
- 新增 handoff 可选 artifact 的 canonical archive kind 值唯一性检查，防止将两个不同文件映射到同一 archive kind 后在 resume 字典中静默覆盖；冲突在准备及验证前阻断。新增定向回归。
- Runbook/README 明确当前验收范围及最终完整包独立后置签收尚未自动验证；移除示例中不能由现有对账输入核对的 reconciliation 声明。后续应设计与准备验收分离的后置签收、独立来源及最终门禁，并解决同一批次时效、复核与工件传递，不能伪造客户签收或仅加自引用 hash。

验证与边界：最终代码的 handoff、验收、gate、对账和 resume 联合回归 **117 passed**；`compileall`、`git diff --check`、前端 `npm run typecheck` 均通过。曾对试验性实现运行全量回归 **2144 passed、13 skipped**，但其后已撤回该实现，故该全量结果不作为最终代码的全量验证。未访问客户环境、外部 GitHub 或远端 CI，未提交或推送。相关本地测试不证明 OIDC、PostgreSQL、备份、客户审批或最终签收真实通过。

方向反思：映射唯一性是交付稳定性的局部修复，真正影响客户可用性的主要缺口是最终包签收生命周期；下一阶段优先实现可独立审计的后置验收路径，避免继续堆叠无法证明最终客户确认的 hash 检查。

### 第285阶段：独立后置签收的本地验证入口（2026-10-28）

- 在归档与对账后使用独立的客户验收记录，固定 readiness、bundle、archive、reconciliation 的 canonical JSON hash，避免准备验收、复核回执、bundle 与 archive 循环依赖。新增 `scripts.final_release_acceptance` 校验范围、各文件 hash、对账摘要、accepted 决定、部署身份及时序；不把后置记录写回已冻结材料。
- 现有 `pilot_release_gate` 增加显式 `--require-final-acceptance`、`--final-acceptance`、`--reconciliation-report`。默认行为和历史 resume 不变；指定后置签收时缺文件、漏绑、额外声明或范围/时序不符会阻断。默认 gate 通过仍不等于最终客户签收。
- 后置校验消费已生成的对账报告，重新检查其摘要及 readiness/bundle/archive hash，但不重跑全部对账和客户探针；签收文件和报告均非身份认证，必须通过客户受保护来源独立核验。当前未自动接入 resume、GitHub workflow 或签名信任链，不生成客户批准或执行部署。
- 定向回归 **126 passed**；包含合成 pilot 成功路径、漏绑、重算 hash 后的对账漂移、跨租户、时间顺序和 gate 开关。`compileall`、`git diff --check`、前端 `npm run typecheck` 通过；本阶段未跑全量测试，也没有实际 production 客户材料。Runbook/README 已补充命令和限制。
- 未访问客户 OIDC、PostgreSQL、备份或远端 GitHub，未提交推送；本地结果不能证明真实签收人身份、客户授权或生产环境通过。下一阶段需在不伪造审批的前提下设计受保护后置工件来源、签名信任与 workflow 续办，并补充 production 端到端合成测试及客户授权窗口实测。

### 第286阶段：最终签收受信密钥校验（2026-10-28）

- 最终签收增加可选的 `evidence-envelope-v1` Ed25519 签名检查，绑定签收记录 canonical hash、租户、批次、readiness commit 与签署时间。校验公钥指纹、签名正文、当前受信目录和密钥撤销状态；启用时公钥目录必须由调用方提供独立期望 hash，不信任封套自带公钥。
- 本地校验工具及 `pilot_release_gate` 增加独立签收信任目录、锚点及强制签名参数；部分配置、空签名、错误锚点、撤销密钥和签署范围漂移均阻断。默认仍兼容未启用该策略的历史流程；签名检查不自动接入 resume 或远端 workflow。
- 发布手册说明客户受控签名、公钥目录与参数。受信密钥不自动证明记录中的自然人身份、客户批准权限或真实依赖执行；`identity_verified=false` 和 `release_authorized=false` 保持不变，客户仍须独立核验来源、授权与复核。
- 本地签收、门禁、验收、对账、resume 和信任目录定向回归 **105 passed**；覆盖合成 pilot 成功、签名正文/范围篡改、撤销、错误信任锚、空封套及漏材料。脚本编译、`git diff --check`、前端类型检查通过；未运行全量测试或真实 production 签收。未访问客户环境或远端 GitHub，未提交、推送。
- 方向反思：本阶段为后置签收增加密码学密钥信任，但仍不能替代受保护工件来源、人员授权和客户真实演练。下一阶段应在现有固定来源接收合同上建立后置签收工作流，并补 production 合成端到端测试；不要把本地签名样本当成客户签收。

### 第287阶段：固定来源后置签收接收（2026-10-28）

- 新增 `scripts.receive_final_signoff`，复用现有 GitHub 同仓库 workflow_dispatch 来源、批准 workflow ID、commit、run/attempt、artifact ID、原 ZIP SHA-256 和固定路径接收合同。只接受 `customer-final-signoff` 的两个固定根文件，校验验收范围、签名、独立锚定的公钥目录和文件安全；失败不发布接收目录，不执行下载代码、不覆盖已有输出。
- 接收摘要明确 `final_release_verified=false`、`identity_verified=false` 和 `release_authorized=false`。接收后仍需用同批次最终归档及对账报告执行后置验收和原发布门禁；受保护环境、签收人授权及 workflow ID 必须由客户独立配置与批准。当前未新增自动远端 workflow。
- 新增真实 ZIP、错误工作流/摘要/前缀/额外文件、无效签名和错误锚点回归；合成 production 场景覆盖原续办、签收封套、模拟 GitHub 接收、独立验签到强制签名的最终 gate。相关回归 **168 passed**；脚本编译、`git diff --check`、前端类型检查通过，未运行全量回归。
- 未访问外部 GitHub 或客户 OIDC/PostgreSQL/备份环境，未提交或推送。所有 production 证据和 GitHub 来源均为合成测试，不能说明客户真正签收或部署授权已完成。后续需设计受保护 workflow 连接固定的最终包和签收来源，并在获得客户授权时开展真实演练。

### 第288阶段：后置签收来源时间一致性（2026-10-28）

- 审计第287阶段合成 production 场景发现测试签名时间晚于模拟 GitHub 工件创建时间，而接收器未识别此矛盾。共享接收器增加返回同一次已验证来源 metadata 创建时间的入口，保留既有只返回 ZIP 的 API；不依赖工件内自报上传时间或额外不一致的 metadata 请求。
- 最终签收接收要求签名封套 `generated_at` 不晚于 GitHub artifact 的 `created_at`，并在接收摘要保留创建时间。时序倒置在发布接收目录前阻断；客户签名主机时钟漂移须核对并重新签署上传。该比较只证明时间声明之间不矛盾，不证明签名时间真实或签收人有授权。
- 修正第287阶段合成测试时序，新增晚签阻断测试，保留 ZIP 摘要、来源、签名、强制门禁的 production 合成链路。相关回归 **198 passed**；脚本编译、`git diff --check` 和前端类型检查通过。未跑全量回归，未访问客户环境或远端 GitHub，未提交或推送。
- 方向反思：避免不可能的交付时序进入签收链，但仍需要后续受保护 workflow 串接固定最终包和独立签收工件；客户实际身份、批准和真实 OIDC/PostgreSQL/备份验收不能从本地测试或时间一致推断。

### 第289阶段：双来源最终交付验证工作流（2026-10-28）

- 新增 `scripts.verify_final_delivery` 与 `Customer Final Delivery Verification` 手工工作流：使用独立批准的不同 workflow ID、不同 run，固定同仓库/commit/批次下的续办 ZIP 与后置签收 ZIP、各自摘要及独立 handoff hash，拒绝来源漂移。工作流要求独立的证据与签收公钥目录 hash，目录路径限制在检出仓库内；受保护 environment 必须由客户管理员实际配置，YAML 本身不提供批准。
- 入口按固定相对路径安全解包，重验原 handoff、受信签收和续办状态，重新执行交付对账，再以原固定对账报告、签收和受信密钥执行最终 gate。签名时间不得早于续办工件创建或晚于签收工件创建；此比较不证明真实签名时钟。新增对多级 ZIP 合法祖先目录的支持，仍拒绝非允许文件及目录。
- 输出只表示技术验证，固定 `identity_verified=false`、`release_authorized=false`、`deployment_performed=false`；不执行下载代码、客户探针或部署。受保护来源与签名不自动证明客户人员授权或真实依赖已通过。
- 合成 production 双工件链路及错误 workflow、相同 workflow、摘要、路径前缀、签名、handoff hash、preflight 篡改、签收时间等联合回归 **209 passed**。脚本编译、`git diff --check`、前端类型检查通过；未执行全量测试或真实远端 Actions。Runbook 说明十项 workflow 输入、管理员设置和边界。
- 未访问真实客户 OIDC、PostgreSQL、备份或远端 GitHub，未提交、推送。下一阶段应在客户授权和真实受保护环境可用后演练整个两来源工作流，核查审批配置、工件来源和结果；没有真实外部结果时继续保持明确未验收。

### 第290阶段：最终交付失败诊断与摘要留存（2026-10-28）

- 最终交付 CLI 对已审计的固定错误提供白名单原因码和固定操作建议，其余异常统一归类；失败摘要不回显原始异常、路径或输入数据，身份验证、发布授权和部署字段均为 false。输出继续使用独占创建，不覆盖已有文件；输出不可写时仍在标准输出返回安全摘要和非零状态。
- 工作流为每次运行创建独立临时摘要目录，验证失败后仍尝试上传摘要，不上传下载的原始工件，也不掩盖验证步骤失败。参数解析失败、进程中断、输出不可写等情况可能没有工件，仍需查看受控日志。
- 交付、签收、来源接收、验收、续办及门禁联合回归 **214 passed**，包括错误脱敏、输出不覆盖、写入失败和工作流静态检查；未运行真实 GitHub Actions 或客户依赖。未提交或推送。
- 方向反思：诊断改善客户试点排障，但不能替代真实 OIDC、数据库、备份恢复和授权验收。下一步优先在客户授权的受保护环境验证工作流、信任锚和真实依赖证据，并继续检查来源绑定与运行环境隔离。

### 第291阶段：最终交付受信目录提交绑定（2026-10-28）

- 最终交付 workflow 通过已有仓库根参数强制核对检出 HEAD 与指定 commit、受信文件的普通 Git blob 和工作区字节，拒绝未提交、被修改、路径越界及符号链接文件；独立 SHA-256 信任锚校验仍然必需。已核验内容复制到私有临时目录后供完整交付验证使用，避免验证过程中重新读取原工作区文件。CLI 未启用该参数时保留原调用方式。
- 使用临时 Git 仓库测试真实提交、篡改、未跟踪文件、符号链接、错误提交、越界及快照隔离，交付链与证据 CI 联合回归 **286 passed**。此提交绑定不证明提交审批或客户身份；客户须在受保护分支和环境中独立批准并配置信任锚。
- 未访问真实 GitHub Actions、客户 OIDC、数据库或备份环境，未提交或推送；下一阶段仍需推进真实客户授权环境的验收，不能将合成测试当成客户交付证据。

### 第292阶段：双来源失败的可操作诊断（2026-10-28）

- 最终交付对固定来源接收错误附加受控阶段 `resume_source`、`signoff_source` 或 `source_configuration`，并只开放经过核对的固定原因码和固定建议，覆盖常见请求、网络、来源、ZIP 摘要与签收签名失败。未知错误仍统一归类，不输出异常正文、URL、令牌或客户数据；校验与阻断条件不变。
- 合成交付链真实接收逻辑回归覆盖两个来源的工作流漂移、签名异常、未知错误脱敏，联合相关证据 CI、来源、门禁测试 **290 passed**。未运行真实远端 Actions 或客户环境；未提交、推送。
- 方向反思：改善可定位性但不增加真实环境证据。下一步应优先取得客户授权并运行受保护的 OIDC、数据库、备份和双来源交付演练，验证权限配置、诊断工件留存及客户接收流程；不能以合成异常或本地通过替代实际验收。

### 第293阶段：手动证据封套数据最小化（2026-10-28）

- 审查备份恢复流程确认已有独立空目标、内容/附件校验、迁移检查和冻结决策回放；它不等于完整 API 恢复或 RTO/RPO 验收。发现自动 runner 在签封前剔除额外字段，而手动验证工具会签封完整输入并覆盖现有输出。
- 手动工具与 runner 统一复用合同字段投影，先检查完整输入再剔除额外字段和额外检查项；手动输出改为独占创建，已存在文件及符号链接不会被覆盖。投影不保证允许字段内不含敏感值，也不改变其他入口或历史材料，仍需客户 DLP 审计。
- 客户证据、runner、CI、摄取、备份和门禁相关回归 **210 passed、1 skipped**；未执行真实客户数据库恢复、OIDC 或远端 Actions，也未提交或推送。
- 方向反思：这修复了客户试点证据手工与自动路径的数据处理差异，但并未完成真实依赖验收。应继续优先推进授权环境下恢复后 API、S3/托管备份及 RTO/RPO 的实测与独立复核。

### 第294阶段：批量证据摄取统一最小化（2026-10-28）

- 继续核查发现批量 `intake_customer_evidence` 仍对完整输入直接签封，不受第293阶段手动入口投影约束。现复用同一固定字段投影，完整输入仍先经过校验；input hash 保留对原输入字节的绑定，签名及 payload hash 绑定投影后的内容。
- 新增携带多层额外数据的签名封套和清单联验，以及投影前敏感键阻断测试。相关生成、接收、交接和门禁回归 **366 passed、1 skipped**。未访问客户环境或远端 GitHub，未提交、推送。
- 方向反思：修复三个主要生成入口的数据最小化不一致，但外部或历史签名封套不会被改写，也不能据此声称不存在敏感数据；仍需受控 DLP 审查和真实依赖验收，下一步应将精力放在客户授权的实测和可验证的交付链缺口。

### 第295阶段：批量证据输入大小与输出路径检查（2026-10-28）

- 批量摄取原始 payload 及清单重验的单份 envelope 改为最多读取 2 MiB 加一个检测字节，超限、深度异常或解析错误阻断，不把任意大文件读入内存。输出目录初始及发布前均拒绝已有路径和悬空符号链接。
- 输出目录检查与 `os.replace` 之间仍存在跨进程竞争窗口，不能声称实现原子防覆盖；当前要求每次运行使用其他进程不可写的私有父目录与唯一输出路径。后续应设计跨平台原子发布方案或明确受控运行平台后实施。
- 生成、签名、接收、交接和门禁回归 **379 passed**；测试覆盖超限输入/封套和悬空符号链接。未执行真实客户依赖或远端 Actions，未提交、推送。
- 方向反思：输入约束提高试点故障韧性，但仍不替代真实 OIDC、恢复和 RTO/RPO 演练，亦不能将目录检查当作并发隔离或客户授权。

### 第296阶段：批量摄取原子排他发布（2026-10-28）

- 修复第295阶段记录的输出竞争窗口：使用 macOS `renamex_np(RENAME_EXCL)` 或 Linux `renameat2(RENAME_NOREPLACE)` 原子发布暂存目录，目标存在时不替换，平台、库或文件系统不支持时失败而不降级覆盖。私有父目录仍是防范暂存内容被其他进程篡改的必要条件。
- 本地 macOS 测试覆盖空目录、文件、悬空符号链接、两个线程同时发布、目标在最终发布前出现和不支持平台拒绝；证据生成、接收、交接及门禁回归 **385 passed**。未在 Linux 或远端 Actions 实测，也未访问真实客户依赖、提交或推送。
- 方向反思：此变更解决可复现的客户交付数据覆盖风险，不能证明目标环境的系统调用/文件系统支持，部署前须实测；真实 OIDC、备份恢复、S3 和客户授权验收仍是主要未完成事项。

### 第297阶段：采集、接收与交接原子发布（2026-10-28）

- 审计发现自动采集器使用普通重命名，接收与交接目录则逐文件移动，可能覆盖竞争创建的空目录或暴露部分内容。采集器 handoff、客户证据接收、最终签收接收及复核 handoff 改为复用第296阶段的系统原子排他发布；不支持的平台或文件系统失败关闭，私有父目录要求不变。
- 四个入口分别增加发布失败注入，确认目标目录不会暴露半成品；相关证据采集、接收、交接、续办和门禁回归 **349 passed**。本地运行于 macOS，Linux 和远端 Actions 尚未实测。
- 续办目录会按阶段持续写入预检与诊断，未改造成整体原子交付；必须检查最终摘要和流程状态。真实客户身份、备份及发布授权仍需独立验收，本阶段未访问客户环境、提交或推送。

### 第298阶段：原子发布跨平台诊断（2026-10-28）

- 批量摄取和自动采集 CLI 将原子发布冲突、不支持和其他 I/O 问题映射为固定脱敏原因码与建议，不回退到覆盖式操作。已有早期路径检查仍可能返回常规输出错误。
- 增加 Linux `renameat2` 参数与 `EEXIST`、`ENOSYS`、权限错误模拟测试，以及 CLI 安全诊断回归；相关交付链 **367 passed**。当前机器没有 Docker，Linux 分支仅为调用接口模拟，不代表真实 Linux 内核、客户文件系统或远端 Actions 已验证；质量工作流已有 Ubuntu 全量测试配置，但未在本轮执行。
- 方向反思：提升跨平台排障不等同客户可交付验收。必须在获授权环境实测原子发布、OIDC、数据库、备份恢复和客户批准；本阶段未访问外部客户环境，未提交或推送。

### 第299阶段：证据拒绝信息脱敏（2026-10-28）

- 客户 payload 的敏感键检测不再将用户提供的字段名或路径写入错误，仍在投影前检查完整输入；只有原本允许的顶层 checks 标签豁免保持不变。批量摄取清单不再写入额外文件名，`unexpected_files` 用固定 `unrecognized_input` 标识存在额外文件，阻断逻辑不变。
- 新增字段名、嵌套敏感键、额外文件名和原始内容的回显测试；证据生成、接收、交接和门禁回归 **397 passed**。旧清单不会被修改；固定字段本身和其他材料仍需客户 DLP 审计。
- 方向反思：减少失败路径的信息外泄，但不代表完整安全审计或真实客户验收完成；需继续对客户授权环境运行 OIDC、数据库、备份和发布验证。本阶段未访问客户环境、提交或推送。

### 第300阶段：工作台只读验收合同强化（2026-10-28）

- 修复运行中工作台探针对畸形认证、scope、数据库和运行配置响应可能抛异常的问题；错误结构明确标为失败。模型和管线必须是非空对象列表并带有效标识，决策合同须有版本，客户记录须有 ID，避免非空字符串等无效返回被误判通过。
- HTTP 响应限制为 256 KiB，超过时阻断，即使截断后的字节恰好构成有效 JSON 也不视为通过；网络协议与 JSON 深度异常返回固定失败，不输出 token。新增响应形状、字段缺失和超限测试，工作台、摄取、CI 和门禁回归 **331 passed**。
- 本地合成响应不能证明实际客户环境可用，也不执行真实决策或授信；仍需客户授权的真实工作台、OIDC、数据库和恢复演练。本阶段未提交或推送。

### 第301阶段：恢复业务采集与比对语义（2026-10-28）

- 恢复业务诊断明确输出 `mode`、`comparison_passed` 和恒为 false 的 `database_identity_verified`；基线采集成功不再容易被误读为恢复比对成功，只有固定基线完整比对通过才标记 comparison passed。诊断仍非客户证据或发布授权，不推断 API 对应的物理数据库。
- 修复迁移 head 校验接受单字符字符串的问题，要求实际单项列表。新增采集、成功/失败比对、畸形 head 回归；恢复、备份、工作台、摄取和门禁测试 **255 passed、1 skipped**。
- 方向反思：澄清了业务可读性与恢复实例身份的区别，但不能完成两者的真实绑定；需客户独立确认部署/数据库身份并在获授权环境完成实测。本阶段未访问客户环境，未提交、推送。

### 第302阶段：客户工作台目标地址边界（2026-10-28）

- 工作台探针原先仅将少数固定地址视为本机，现统一识别全部回环/未指定 IP 字面量、IPv4 映射 IPv6、localhost 子域及歧义数字地址；pilot/production 在发送 token 前拒绝这些目标。自动采集器预检和工作台证据校验采用相同分类，本地开发使用不变。
- 新增地址族和歧义写法阻断及证据验证测试，相关工作台、摄取、恢复及门禁回归 **319 passed**。分类不做 DNS 解析，无法保证普通域名实际解析到受信地址，必须依赖客户受控 DNS、TLS 和网络策略。
- 本地合成测试不能证明客户工作台、OIDC 或网络配置已验收；未访问客户环境，未提交或推送。方向上继续以真实授权环境的依赖验收和实际客户决策流程为重点。

### 第303阶段：工作台响应读取截止检查（2026-10-29）

- 工作台 HTTP 探针按块读取响应，持续检查单调时钟截止和 256 KiB 上限，并按剩余时间更新可用连接 socket 超时；慢速响应体超过截止返回固定失败，不输出令牌。新增模拟慢速响应和超限回归，相关工作台、摄取、CI 与门禁测试 **264 passed**。
- 截止检查不是严格全流程墙钟保证：同步 DNS、连接与响应头处理受系统实现影响，单端点各用独立预算；客户仍须配置外层工作流超时。本地模拟不证明真实客户网络或 OIDC 可用。
- 方向反思：提高验收任务的失败韧性，但真实依赖、恢复实例身份及客户授权仍需实测。本阶段未访问客户环境，未提交或推送。

### 第304阶段：工作台响应完整性（2026-10-29）

- 修复固定 Content-Length 响应提前断开时，Python `read1` 返回 EOF 而合法 JSON 前缀可能被误判通过的问题；剩余长度非零时明确阻断。保持响应体大小、时间限制及固定脱敏诊断。
- 使用标准 HTTP 解析器构造完整及截断响应，工作台、摄取、CI 和门禁回归 **266 passed**；脚本编译及差异检查另行执行。无长度声明的连接关闭式响应不能仅凭 EOF 判定截断，仍依赖受控服务和网络。
- 本地合成测试不代表真实客户工作台、OIDC 或部署验收通过；未提交或推送。方向仍以客户授权环境的真实依赖与业务链验收为核心。

### 第305阶段：恢复业务响应完整性（2026-10-29）

- 恢复业务探针的 JSON 和二进制流在 EOF 时核对声明的 Content-Length，提前断开即阻断；避免合法 JSON 前缀或不完整下载被视为完整 HTTP 响应。文件仍独立比较大小、SHA-256 和响应头。
- 基于标准 HTTP 解析器的完整/截断 JSON 与文件回归，以及恢复、备份、工作台、摄取和门禁测试 **271 passed、1 skipped**。无长度声明的连接关闭式响应不能单凭 EOF 判定截断，真实恢复实例和客户环境仍未验收。
- 方向反思：此阶段提高真实恢复核验可靠性，但不能证明部署连接到指定恢复库或客户已授权发布；需在受控环境独立核验。本阶段未提交或推送。

### 第306阶段：固定来源传输长度校验（2026-10-29）

- GitHub 固定来源接收器对声明的 Content-Length 限定 ASCII 数字格式与长度，比较实际读取字节；超限、畸形和提前中断均阻断。最终交付诊断增加对应固定错误码；原来源、工件 digest、签名和 ZIP 校验不变。
- 模拟完整、截断、畸形和超限响应，接收、签收、续办、交付和门禁回归 **259 passed**。未访问远端 GitHub 或客户环境；无长度声明时仍需依靠已有内容和摘要校验，不证明客户批准。
- 方向反思：传输完整性是发布证据的基础，但真实依赖、恢复身份与授权仍需客户环境联验。本阶段未提交或推送。

### 第307阶段：指定工作流 attempt 来源核查（2026-10-29）

- 固定工件接收同时读取当前 run 和请求指定的 `runs/{id}/attempts/{attempt}`，二者均须满足同一 run/attempt、成功状态、仓库、提交和时间窗口；保留原先新重试出现后阻断旧 attempt 的约束。工件 digest 与签名检查不变。
- 增加指定 attempt 查询、当前 attempt 漂移及工件早于指定运行窗口阻断测试；接收、签收、续办、最终交付及门禁回归 **326 passed**。调用均为本地模拟，没有访问真实 GitHub。
- 工件 API 未提供独立签名的 attempt 归属，多次查询也非原子快照，时间窗口只是附加一致性检查，客户仍须保护来源和独立确认摘要；不能视为客户授权。未访问客户环境，未提交或推送。

### 第308阶段：跨阶段全量回归审计（2026-10-29）

- 在禁用外部 PostgreSQL、OIDC、S3 opt-in 测试及清除 `DATABASE_URL` 的开发环境下执行后端全量：**2267 passed、13 skipped、1828 subtests passed、172 warnings**。警告主要为 Alembic `path_separator` 兼容及 Starlette 测试客户端弃用提醒；跳过项不视为通过。
- 前端 `npm run typecheck`、Vitest **46 个文件 / 182 项通过**，`npm run build` 通过。构建生成本地 frontend/dist；此结果只证明本地构建与测试，不证明真实浏览器下的全流程可用性。
- 本阶段未改变业务行为，也未访问客户环境或远端 GitHub，未提交或推送。整体反思：本地自动回归覆盖了大量指标、模型和交付合同，但客户 OIDC、PostgreSQL/RLS、真实备份与恢复、S3、客户审批和受保护 Actions 仍需授权环境证据；不能用合成测试替代实际验收。后续应优先解决客户环境准备、执行与独立复核，而不是把局部技术检查当作产品最终完成。

### 第309阶段：客户输出目录原子发布预检（2026-10-29）

- 新增显式 `scripts.check_atomic_publication --parent`，只在指定私有父目录内创建并清理自己的临时目录，检查完整目录发布和已有空目录的排他保护；异常输出固定原因码，不回显路径，结果不构成客户环境验收或发布授权。
- 本机实际文件系统、模拟不支持、无权限、错误覆盖实现、非法路径及 CLI 脱敏测试，联合 OIDC/备份预检、证据生成接收与交付回归 **387 passed、1 skipped**。实际客户文件系统仍须在授权环境、使用任务相同身份和挂载显式运行；未访问客户环境或远端 Actions，未提交、推送。
- 方向反思：将潜在平台/文件系统不兼容前移到客户现场执行前检查，减少长时间演练后才发现无法发布结果的风险，但不检查 OIDC、数据库、备份或人员审批，不能替代真实依赖验收。

### 第310阶段：preflight 受信签名失败关闭（2026-10-29）

- 修复共享 preflight 验证器在要求受信签名但未提供受信目录时可能接受有效自签名的问题；强制受信签名现在必须提供目录并通过原有签名和信任校验，非强制模式保持原有兼容行为。
- 新增验证器及发布包自签名阻断回归；preflight、bundle、对账、复核 handoff 与发布门禁相关测试 **125 passed**。本地测试不证明客户信任目录、签署身份或环境真实有效；未访问客户环境、提交或推送。
- 方向反思：本阶段修复可影响试点发布信任的真实缺口，而非添加新的验收声明。后续仍需客户独立确认信任锚，并实际完成 OIDC、数据库、备份恢复和审批验证。

### 第311阶段：回执链签名状态口径（2026-10-29）

- 修复回执链生成器仅凭签名字段存在就可能声明 `signatures_verified=true` 的问题；仅在提供受信目录且整条链全部校验通过时声明 true。其他校验失败也保守地声明 false，详细原因仍以 failures 为准；发布门禁原有失败阻断不变。
- 覆盖有效签名和被篡改签名，回执、链、发布包、演练、对账及门禁相关测试 **104 passed**。本地结果不能证明真实客户签署身份、客户环境或审批；未访问客户环境、提交或推送。
- 方向反思：减少客户复核时对签名状态的误读，但摘要不是原始回执验证或客户授权。接下来仍以客户受控环境的真实依赖验收与业务流程为重点。

### 第312阶段：执行回执范围异常处理（2026-10-29）

- 执行链生成与校验在遇到非数组、嵌套数组或对象形式的 `required_checks` 时返回阻断诊断，不再因遍历或集合转换异常中断；原有合法 scope 和签名校验不变。
- 新增回执输入与链顶层/单次执行范围的畸形数据回归；回执、链、发布包、演练、对账及门禁相关测试 **114 passed**。未访问真实客户环境、提交或推送。
- 方向反思：改善客户验收材料不合规时的可诊断性，不代表真实 OIDC、备份恢复、数据质量或人员授权已验证；还需在客户授权环境完成业务链联验。

### 第313阶段：风险事件预警去重键隔离（2026-10-29）

- 修复来源与外部编号以冒号直接拼接可能碰撞的问题：新事件使用独立的内部事件 ID 和新前缀创建预警去重键；同来源与编号的重试仍由事件唯一约束和已关联预警实现幂等。不会自动修改历史事件或预警。
- API 测试覆盖两个旧拼接键相同但来源/编号不同的事件、独立预警及重复请求；风险事件、授信和续授信相关测试 **8 passed、77 deselected**。首次未设置开发环境变量时测试收集被默认生产 OIDC 配置阻断，按项目文档显式使用开发模式后通过。未验证真实 PostgreSQL 并发或客户数据，未提交、推送。
- 历史排查须由客户授权人员在受控数据库执行只读检查：按 `tenant_id, linked_alert_id` 对非空关联分组，筛选事件数大于 1 的组，并核实是否确为旧键碰撞及其处置影响。结果涉及客户信息，不应写入公开日志；任何历史修复须经客户审批、备份和单独设计，不能自动推断或改写处置结果。
- 方向反思：此修复直接保障贷后风险事件和预警一一对应，符合可用平台目标；它不替代外部数据接入、真实数据库并发测试和客户授权验收。

### 第314阶段：历史预警关联只读诊断（2026-10-29）

- 新增 `GET /api/v1/credit-facilities/risk-events/shared-alerts`，要求 `audit:view` 并按当前租户筛选，只返回多事件关联的预警 ID、事件数及 100 组上限/截断标识，不改变客户数据。结果为疑似异常，受数据库权限和租户可见范围限制；超过上限须在受控数据库继续核查。
- 风险事件、授信及续授信 API 测试 **8 passed、77 deselected**，覆盖权限拒绝、租户过滤、疑似异常和截断；运行于本地开发测试数据库，未验证真实 PostgreSQL/RLS 或客户历史数据。未提交或推送。
- 方向反思：为第313阶段发现的历史风险提供可执行排查入口，促进客户试点运维；不自动判断根因、修复历史处置或替代客户授权和真实环境验收。

### 第315阶段：历史预警核查工作台入口（2026-10-29）

- 在贷后风险事件台账后增加按需核查入口，仅向具备 `audit:view` 且不含 `client` 角色的身份展示；后端继续独立执行权限和租户检查。页面区分未检查、失败、空结果、疑似关联与截断，并标明结果仅覆盖当前可见范围。
- 前端静态组件测试 **2 passed**，生产构建（含 TypeScript 检查）通过；后端事件及权限专项 **1 passed**。未做真实浏览器交互或真实客户数据库验证，本地前端服务器没有配套运行的后端；未提交或推送。
- 方向反思：将上一阶段的只读 API 变为试点人员可发现的操作入口，但它不分析根因、不修复历史处置，不应等同于客户授权或历史数据全面验收。

### 第316阶段：隔离演示环境端到端核查（2026-10-29）

- 在新建系统临时目录中初始化独立 SQLite 演示库，迁移至 `20261027_0125`，初始化和内置演示业务校验通过；未迁移或修改现有业务库。以前端代理和开发身份运行只读工作台 smoke，健康、认证、租户、模型/管线合同及运行环境检查通过。
- 使用已安装 Chrome 无头浏览器实际进入贷后管理并执行历史预警关联检查，风控角色看到当前演示租户的空结果；客户经理及客商角色的入口隐藏，直接请求接口返回 403。浏览器和 API 均连接本地开发演示环境，不等同客户 OIDC、PostgreSQL/RLS、历史数据或备份验收。
- 方向反思：验证第315阶段入口从页面到 API 的实际可用性和本地权限边界；真实客户环境、部署及审批仍需授权后独立验收。本阶段未提交或推送。

### 第317阶段：历史预警关联分页（2026-10-29）

- 只读诊断接口提供租户内预警 ID 游标及每页上限，工作台支持继续查看；页面和手册明确各页为实时查询，不构成一致性快照，完整复核仍须客户使用受控快照。
- 本地授信及风险事件 API 测试 **8 passed、77 deselected**，覆盖游标跨页、租户过滤及非法参数；前端组件测试 **2 passed**、生产构建通过。Chrome 在隔离演示环境使用模拟两页接口响应验证翻页交互；未在真实客户 PostgreSQL、数据和并发流量下验证。未提交或推送。
- 方向反思：解除历史异常超过 100 组时无法通过平台继续查看的限制，服务于试点运维；不声称分页结果完整或替代根因分析、历史修复和客户验收。

### 第318阶段：客户证据采集深层输入异常（2026-10-29）

- 客户采集器读取适配器输出、投影失败诊断和验证 payload 时，遇到递归深度异常按固定脱敏原因阻断；适配器成功退出但输出无效时不执行后续适配器，仍发布 blocked 摘要而非验收证据。配置解析原有 RuntimeError 处理也覆盖递归异常。
- 用真实子进程覆盖深层无效输出及失败诊断，并通过故障注入覆盖解析器和校验器递归异常（本机 Python 3.14 可直接解析测试深度）；采集、CI、摄取、bundle 与门禁回归 **220 passed**。本地合成输出不代表真实 OIDC、备份恢复或客户环境成功，未提交或推送。
- 方向反思：回到客户验收主线，提高真实适配器出现异常时的失败可诊断性；真实客户依赖联调、信任根、授权审批与业务验收仍未完成，不能用本地测试替代。

### 第319阶段：客户适配器残留进程阻断（2026-10-29）

- POSIX 下采集器在适配器主进程退出后检查其独立进程组；组内仍有进程时发送终止信号并阻断，不读取该适配器输出或启动后续适配器。无法确认或终止时返回独立脱敏错误。超时清理失败也按此错误阻断。
- 真实子进程延迟写入测试、清理失败注入及证据采集/备份/摄取/门禁回归 **211 passed**。保护不能捕获脱离进程组的进程，也不证明终止信号已撤销外部副作用；客户仍需容器或任务级隔离、外层超时及人工核查。未访问真实客户依赖，未提交或推送。
- 方向反思：降低适配器提前退出造成不稳定证据或后续任务重叠的风险，但不能替代客户工具审核、真实恢复验收及发布授权。

### 第320阶段：客户备份 TCP 证书校验门禁（2026-10-29）

- pilot/production 的内置 PostgreSQL 备份适配器要求源和恢复 TCP URL 显式指定 `sslmode=verify-full`；SQLAlchemy 及 pg_dump/pg_restore 禁用 GSS 优先，避免绕开所配置的 TLS 校验。Unix socket 依赖客户主机访问控制，本地合成 rehearsal 保持原模式。离线预检新增脱敏传输配置检查；既有弱模式配置须调整后重试。
- 测试覆盖两端不同弱 TLS 模式拒绝、无连接预检、传递数据库工具/引擎参数及 Unix socket；采集、备份与 CI 相关回归 **220 passed、1 skipped**。真实 PostgreSQL 测试因未配置隔离依赖而跳过，未验证客户证书、TLS 握手或实际恢复；未提交或推送。
- 方向反思：阻止真实备份凭据和数据使用未校验 TCP 服务端身份的配置，支持客户试点安全；配置检查不是实际加密连接证明，也不替代客户证书管理、恢复和授权验收。

### 第321阶段：数据库预检有效主机锚定（2026-10-29）

- 修复数据库预检只比较 URL 主机、未考虑连接查询参数 `host` 覆盖的问题：连接前按实际配置优先级比较期望主机，拒绝 `hostaddr`、service、多主机及会影响路由的 libpq 环境覆盖。URL 无主机时也拒绝继承 `PGHOST`。预检错误保持脱敏，不连接被拒绝目标。
- 使用模拟引擎覆盖查询参数覆盖、重复/多主机、hostaddr、service 及环境路由；预检、交接、对账、bundle、门禁与续办回归 **176 passed**。未连接真实 PostgreSQL，主机名一致不证明 DNS、TLS 或物理数据库身份，客户仍需独立验证；未提交或推送。
- 方向反思：修复可能让发布预检检查错误目标的关键偏差，直接服务证据驱动交付；实际客户环境授权、数据库/RLS 与备份恢复验收仍未完成。

### 第322阶段：数据库探针类型前置约束（2026-10-29）

- 客户数据库预检现在在创建连接引擎前拒绝非 PostgreSQL URL；避免配置检查已失败时仍独立运行 SQLite 等探针，导致非预期连接或新建本地数据库文件。
- 覆盖单独探针及完整 preflight 对 SQLite 的阻断和不创建文件；预检、交接、对账、bundle、门禁与续办回归 **177 passed**。未连接真实客户数据库，未提交或推送。
- 方向反思：维持客户发布预检的只读和目标边界；不能用模拟测试代替客户 PostgreSQL、RLS、TLS、备份和审批实测。

### 第323阶段：OIDC 与运行时身份响应完整性（2026-10-29）

- OIDC discovery 和运行时身份探针读取至多 64 KiB 加检测字节，超限、声明 Content-Length 未收齐及 HTTP 协议错误均失败关闭；避免有效 JSON 前缀掩盖不完整响应。递归解析异常按脱敏失败处理。
- 使用 Python 标准 HTTP 解析器覆盖两个探针的完整、截断和超限响应；预检、交接、对账、bundle、门禁、续办及工作台相关回归 **209 passed**。无长度声明的连接关闭式响应不能凭 EOF 证明完整；socket 超时不保证全流程墙钟上限。未访问真实客户 OIDC 或运行时，未提交或推送。
- 方向反思：减少预检误报通过的风险，但 discovery 不等于真实登录、角色权限或客户审批，仍须在授权环境执行完整验收。

### 第324阶段：预检 HTTPS 主机头兼容（2026-10-29）

- OIDC discovery 和运行时身份探针不再手工填写 `Host`，由标准 HTTP 客户端按目标主机和端口生成，修复非默认端口缺失及 IPv6 缺少方括号可能造成的代理路由错误。
- 使用标准库请求序列化器核对域名非默认端口及 IPv6 默认/非默认端口；预检、交接、对账、bundle、门禁和续办回归 **189 passed**。没有连接真实客户身份服务、反向代理或运行时，未验证客户证书；未提交或推送。
- 方向反思：改善客户环境真实依赖联调兼容性，不改变登录、角色权限和客户发布授权仍需实测的边界。

### 第325阶段：客户验收探针一致性（2026-10-29）

- 工作台只读探针和独立运行时身份证据采集使用标准 HTTP 客户端生成 Host，支持非默认端口和 IPv6；身份采集与预检共用 64 KiB 响应读取限制，并阻断声明长度未收齐及 HTTP 协议错误。
- 标准 HTTP 响应解析器及请求序列化测试覆盖完整、截断、超限、非默认端口和 IPv6；身份采集、工作台、预检、采集器、bundle 与发布门禁回归 **186 passed**。无长度声明的关闭式响应仍无法仅凭 EOF 判断完整；网络请求的 socket 超时不保证严格全流程墙钟上限，客户需外层超时。未访问真实客户 OIDC、工作台、代理或运行时，未提交或推送。
- 方向反思：减少客户验收中的错误路由和不完整响应造成的误判，支撑真实依赖验收；本地模拟不替代客户身份认证、授权、业务操作、备份恢复和发布审批。后续应优先推进授权环境下的端到端试点与业务链验收，避免持续局限于局部探针加固。

### 第326阶段：恢复业务证据共享附件一致性（2026-10-29）

- 审查并运行决策、审批、评级、授信及恢复业务核验主链；修复多个模型验证签发引用同一附件时去重覆盖冲突元数据的问题。重复引用内容一致时只下载一次，不一致时在下载前阻断，避免漏核其中一份引用。
- 隔离 SQLite 业务主链、恢复核验、备份适配器等回归 **182 passed、1 skipped、529 subtests passed**；跳过的 PostgreSQL 测试依赖外部隔离环境。首次默认生产配置因缺少 OIDC issuer/JWKS 在收集时阻断，随后按约定使用开发认证及隔离数据库重跑。测试包含模拟签发引用，不是客户数据或真实恢复结果；未提交或推送。
- 方向反思：恢复核验覆盖业务资产的交叉引用，比单纯检查服务可用性更贴近试点交付；它仍不是原子快照，也不能证明恢复 API 指向批准的数据库、机构密钥可信或客户审批已完成。下一步优先在授权环境核对真实 PostgreSQL、对象存储及完整业务流程。

### 第327阶段：恢复业务核验期间变更检测（2026-10-29）

- 恢复业务探针在资料及选中扩展证据下载后，重新读取审批、评级、授信、决策和普通资料元数据，按首次采集的相同投影逐项比对；变化或复查请求失败时阻断，诊断只显示固定阶段码。
- 合成测试覆盖五类数据在下载期间分别变化；业务黄金路径及恢复、备份适配器回归 **185 passed、1 skipped、529 subtests passed**。本机 PATH 和 Homebrew 安装列表未发现 PostgreSQL 服务端及备份工具，未运行真实 PostgreSQL 恢复测试；未访问客户环境，未提交或推送。
- 方向反思：改进恢复验收对动态业务状态的检测，有助于发现多请求核验期间的不一致，但复查不是事务快照，不能识别变化后又恢复原值或复查之后的变化；仍需客户使用受控恢复环境、验证数据库身份及真实审批和业务流程。

### 第328阶段：恢复探针与业务 API 集成回归（2026-10-29）

- 使用隔离 SQLite 和真实 FastAPI 接口创建固定决策、评级、审批、授信和资料样本，再通过 TestClient 适配器执行恢复探针采集、业务复查及指纹比对，确认核心业务 API 的真实响应与探针合同衔接。
- 业务黄金路径、恢复核验、客户备份适配器和发布门禁回归 **207 passed、629 subtests passed**；存在 Starlette 和 Alembic 既有弃用提示。测试使用开发令牌，数据库健康响应中的 PostgreSQL 类型与迁移状态为测试替身，且不经过网络，未执行备份恢复或连接客户依赖；未提交或推送。
- 方向反思：这一验证连接了核心业务链和恢复工具，减少纯模拟合同偏差，但不能替代独立恢复库、真实 HTTP/TLS、OIDC、对象存储和客户审批验收。后续优先获取授权隔离环境执行真实依赖链路。

### 第329阶段：OIDC 本地浏览器回归与退出风险（2026-10-29）

- 增加退出失败的固定枚举阶段和页面状态诊断，以及会话存储条目存在与否的布尔值；不采集页面正文或令牌，客户摄取仍按合同投影。页面不可读时布尔值 false 不证明会话不存在。
- 使用本机 Chrome、真实前后端、合成 IdP 和临时 SQLite 执行浏览器专项：**6 passed、1 failed**；四个负向场景通过，正向场景在退出按钮点击前显示已登录出，但会话存储条目仍存在。正向失败多次复现，临时去掉等待刷新期间的页面重载仍失败，已恢复原行为；根因未确定，不可宣称修复或成功退出。沙箱内首次执行因无法绑定本机端口失败，获得权限后完成上述本地演练。
- 离线身份、runner 和门禁回归 **135 passed、6 skipped**（含未开启浏览器和依赖条件的测试）。未访问客户 IdP 或 PostgreSQL，未提交或推送。
- 方向反思：真实浏览器演练发现了静态合同测试未捕获的试点风险。下一阶段应定位前端会话变为 signed_out 的触发路径并修复，再重复正向及负向完整演练；在此之前不能将本地 OIDC 链路视为验收通过，更不能推断客户环境结果。

### 第330阶段：OIDC 演练前端 API 目标修正（2026-10-29）

- 定位第329阶段失败：本地演练配置了 Vite 代理目标却未设置 `VITE_API_BASE_URL`，页面因此使用默认的 `127.0.0.1:8000`，而浏览器探针直接调用同源代理；这两个路径可能指向不同后端。演练显式设为 `/api/v1`，并要求三个登录页面自身先成功调用同源 `/api/v1/auth/me`，才执行探针独立身份检查，防止页面配置错误时仍误报通过。
- 本机 Chrome、临时 SQLite 和合成 IdP 实际浏览器专项 **7 passed**，包含正常登录/刷新/退出及四个负向场景；离线身份、runner 和门禁回归 **135 passed、6 skipped**。修复前曾观察到页面会话过期事件，但这不证明其他环境的所有认证状态问题均由相同原因导致；未访问客户 IdP、客户网络或 PostgreSQL，未提交或推送。
- 方向反思：修正测试与用户实际页面连接不同后端的偏差，增强客户试点验收的可信度；本地合成演练不能替代客户环境的 HTTPS、真实 IdP、MFA、租户授权及审批验证。生产前端部署仍需明确同源 API 配置和受控出口。

### 第331阶段：前端 OIDC API 目标约束（2026-10-29）

- 前端默认 API 基地址由本机 8000 改为同源 `/api/v1`；OIDC 模式只允许该精确路径，其余配置在发起 API 请求前报错，防止误配置时向其他目标发送 bearer token。开发模式仍支持显式绝对地址。已有 OIDC 绝对地址部署须迁移到同源代理并重新构建；此约束不证明代理目标可信或代理不会发生重定向，客户仍需管理代理配置和出口。
- 前端 API 配置与认证专项 **12 passed**，包含错误目标不调用 fetch；生产构建通过。本地 Chrome、合成 IdP 和临时 SQLite 的 OIDC 浏览器正向与负向专项 **7 passed**。未验证真实客户代理、IdP 或生产部署；未提交或推送。
- 方向反思：将本地演练中发现的接线问题转化为产品默认安全约束，降低客户试点误接目标和令牌暴露的风险，但不能替代真实网络、服务端授权和客户环境验收。

### 第332阶段：登录前 API 配置检查（2026-10-29）

- 前端认证初始化及登录入口与 API 请求共用同源地址校验；错误配置在登录前进入现有配置错误状态，不发起 IdP 跳转。认证或退出回调先完成处理并清理地址栏，再报告 API 配置问题；开发模式继续允许显式其他 API 地址。
- 前端全量 **190 passed**，覆盖错误配置不跳转及回调清理，生产构建通过；本地 Chrome、合成 IdP、临时 SQLite 的正常浏览器登录/刷新/退出专项 **1 passed**。错误配置页面未做独立浏览器视觉验证；未访问客户 IdP 或代理，未提交或推送。
- 方向反思：让客户在实际登录前发现不兼容的接线，提高试点排障效率，同时保持原同源安全约束；页面提示和本地演练仍不能证明客户的代理目标、认证授权或正式交付已验收。

### 第333阶段：OIDC 错误配置浏览器负向演练（2026-10-29）

- 本地浏览器演练新增 `invalid-api` 场景；探针登录失败诊断仅输出固定页面状态枚举，合成 IdP 计数授权请求。检查错误配置页面显示预期提示、未发起授权，失败证据不得作为客户通过证据摄取。
- 本机 Chrome、真实前后端、合成 IdP 和临时 SQLite 浏览器专项 **8 passed**，包含正常流程及刷新、退出、租户、密码、API 配置五个负向场景。未保存页面正文或令牌，未访问客户 IdP/代理；未提交或推送。
- 方向反思：把第332阶段的代码级配置提示验证扩展至真实浏览器及身份提供方请求边界，改善客户试点排障可信度；该测试仍是本机合成身份和数据，不能证明客户网络、MFA 或生产发布已验收。

### 第334阶段：前端认证请求重定向阻断（2026-10-29）

- 前端业务 API 和文件下载统一使用 `redirect: error`，禁止浏览器自动跟随服务端 3xx；网络错误或重定向拒绝向用户提示检查 API/代理。该规则也适用于开发模式，代理须直接处理规范路径；写入操作不自动重试。
- 前端全量 **193 passed**，针对读取、写入和下载模拟重定向拒绝并验证请求选项及不重试；生产构建通过。本机 Chrome、合成 IdP 和临时 SQLite 正向登录/刷新/退出专项 **1 passed**；未使用真实 3xx 服务器做浏览器重定向验证，未访问客户代理或 IdP。未提交或推送。
- 方向反思：在同源初始地址之外约束认证请求的后续跳转，减少部署接线错误的影响；不能证明代理上游可信、请求已到目标服务或客户环境已通过验收，且依赖 3xx 的现有部署需调整。

### 第335阶段：浏览器真实 302 阻断演练（2026-10-29）

- 本地 OIDC 演练新增 `api-redirect` 场景：隔离的合成 API 对身份请求返回真实 302，目标只计数；浏览器身份验收失败，确认响应发生且跳转目标零请求，不记录请求头或令牌。
- 本机 Chrome、Vite、合成 IdP 和临时 SQLite 的真实 302 负向与正常正向场景 **2 passed**；身份、runner 和门禁离线回归 **135 passed、8 skipped**。只验证同源 302 的身份读取路径，写入/下载和其他重定向类型仍由第334阶段模拟测试覆盖；未访问客户代理或 IdP，未提交或推送。
- 方向反思：用浏览器与真实 HTTP 响应补强请求重定向保护的证据，但合成代理不代表客户网关接线、客户认证或完整业务验收，真实试点仍须授权环境验证。

### 第336阶段：贷后操作成功与刷新失败区分（2026-10-29）

- 贷后复评、扫描、预警确认/处置、风险事件、授信控制、控制条件及延期、续授信操作完成后，若工作台刷新失败，提示业务已提交但台账未刷新并提示勿重复提交；持续显示重新加载入口。续授信创建后打开审批失败时也不再报告创建失败。额度交易沿用既有专用恢复机制。
- 前端全量 **195 passed**，包含刷新结果提示单元测试；生产构建通过。未进行针对该故障的真实浏览器交互、客户数据库或并发验收；提示不阻止所有后续操作，实际版本冲突仍由服务端验证。未提交或推送。
- 方向反思：这直接改善业务人员对已提交结果和旧台账的辨识，避免错误提示诱发重复操作，回到授信产品可用性主线；仍需补充浏览器故障注入和客户实际业务流程验收。

### 第337阶段：贷后刷新失败浏览器演练（2026-10-29）

- 新增可选浏览器回归，使用临时 Vite 服务与 Playwright 拦截全部 API，模拟复评成功、后续台账刷新返回 503，再恢复读取。验证页面提示操作已完成但刷新失败、显示重新加载入口，恢复后警告消失，复评只提交一次；所有业务数据与响应均为合成。
- 本机 Chrome 浏览器专项 **1 passed**；前端全量 **195 passed**。该测试只覆盖复评场景，不连接真实后端、不验证服务器事务或客户并发；其他贷后动作仍需业务级交互验收。未提交或推送。
- 方向反思：从纯文案单元测试推进到浏览器中的提交、失败提示和恢复流程，改善试点可用性证据；它不证明所有错误或客户环境均已覆盖，也不替代客户的业务验收和授权发布。

### 第338阶段：贷后刷新失败后的操作暂停（2026-10-29）

- 贷后工作台刷新进行中或刷新失败时，通过原生 disabled fieldset 暂停工作区控件；失败警告外的重新加载按钮保持可用，成功刷新后恢复操作。避免用户仅看到警告但仍基于旧台账继续操作；此为页面交互保护，服务端权限、并发版本和交易幂等仍独立生效。
- 本机 Chrome 合成接口故障注入 **2 passed**，分别覆盖汇总和选中详情的刷新失败，验证复评输入/扫描按钮禁用、重载可用、恢复后重新启用且复评只提交一次。前端全量 **195 passed**，生产构建和 git diff --check 通过。未连接真实业务后端或客户环境，未提交或推送。
- 方向反思：将上一阶段提示进一步变为可执行的故障恢复边界，直接改善授信业务试点可用性；浏览器模拟响应不证明客户事务、并发和生产依赖验收已完成，后续仍需真实业务链与授权环境联验。

### 第339阶段：本地试点前后端及迁移数据库接通（2026-10-29）

- 核实 5173 是本项目 frontend 的 Vite 进程，8000 原先未监听。使用现有 bootstrap 创建隔离数据库 `/private/tmp/fengkong-demo.76yvuAtu/platform-demo.db`，完整迁移至 `20261027_0125`，未修改历史默认库。初始化验证 passed：3 个租户、42 条客商、201 个已发布指标、25 条规则、3 条管线；真实 FastAPI TestClient 的自动准入、人工复核、拒绝、幂等重放及跨租户读取隔离检查通过。
- 启动本机 8000 后端，显式 development/dev、关闭自动建表，上传目录隔离至同一临时目录的 uploads。经授权本机网络访问，通过 `http://127.0.0.1:5173/api/v1` 运行只读 workspace smoke：健康、认证、运行时、客商、决策契约全部 passed；主租户 14 条客商、7 个模型、3 条管线，迁移位于 head。沙箱内首次端口绑定和探针受限，权限外验证通过。
- 前端地址 `http://127.0.0.1:5173/`；后端启动 PID 11262、会话 55611。后续须重新核实进程；临时目录可能被系统清理，不作为持久客户部署。本轮未进行浏览器页面或客户环境验收，未提交或推送 Git。
- 方向反思：恢复真实本地 API、代理、租户数据和迁移库的接线，推进可演示性；演示数据、SQLite 和开发认证仍不能替代客户 PostgreSQL、OIDC、对象存储、备份恢复及审批证据。后续优先验证真实页面业务链，并继续以授权客户依赖验收作为发布前置条件。

### 第340阶段：真实页面只读联调与整体主线回顾（2026-10-29）

- 新增 `scripts/smoke_local_browser.cjs` 和 `docs/local-browser-smoke.md`，限定本机同源 GET/HEAD、独立浏览器上下文，拒绝写入及外部请求；不替换接口、不输出页面正文或令牌。用真实 Chrome 访问第339阶段的 Vite/业务后端，客商中心、贷后优先队列及身份、客商、授信和汇总接口检查 passed，API 错误、页面异常及被拦请求均为 0。未验证写入、视觉或完整授信流程，空台账也可能通过。
- 整体回顾：产品主线仍是指标配置 → 模型/规则决策 → 授信审批 → 额度/账期台账 → 贷后反馈，证据与门禁为交付服务。本轮补齐真实页面接线证据，不能把连续工具加固阶段等同于业务产品已完成，也不新增与主线无关的运营模块。
- 后续优先级：先用隔离演示数据核验审批完成到授信台账及额度/账期的完整业务交付；再推进客户授权环境的 PostgreSQL、OIDC、存储及恢复证据，按现有门禁摄取。客户依赖验收、正式审批与生产发布仍未完成；不得用本地浏览器成功替代。后续每阶段记录主线关联及缺口，定期复查整体进度。未提交或推送 Git。

### 第341阶段：审批交付与用信回款一致性回归（2026-10-29）

- 检查现有黄金路径，已包含固定模型/规则决策、资料核验、审批会签、批准额度/账期/评级生成授信台账，以及来源证据和数据库持久化断言。本轮增强同一真实 FastAPI 流程：用信后核对汇总已用/可用额度；回款释放后核对汇总；以旧版本重放同号同金额回款恢复原交易回执且所有核心业务表状态不变；同号修改金额返回 422 且状态不变。没有新增产品功能或改变交易合同。
- 执行 `env -u DATABASE_URL APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false ../.venv/bin/python -m pytest -q tests/test_golden_path.py`：**6 passed、635 subtests passed**，包含续授信余额承接、风险任务、额度降低及非活跃台账回款等现有场景。存在既有 Starlette/Alembic 弃用提示。使用临时 SQLite、TestClient 和合成资料，SQLite 测试通过 metadata 建表，未执行本轮 PostgreSQL 迁移/并发或真实网络业务验收；恢复探针测试的 PostgreSQL 健康字段仍为测试替身。
- 方向反思：直接核验评级决策到授信交付及资金使用闭环，防止仅看到页面可打开就误判可用。仍缺真实浏览器审批写入与客户依赖验收；后续应把这套核心断言连接到已具备的 PostgreSQL/恢复验收入口，在授权环境执行并摄取真实结果，而非用 SQLite 成功替代。上下文已保存，未提交或推送 Git。

### 第342阶段：核心授信验收与 PostgreSQL 门禁防遗漏（2026-10-29）

- 核实 `PostgresCorporateCreditGoldenPathTest` 继承共享黄金路径，包含第341阶段新增的汇总余额与回款重放断言；现有执行证据合同要求全部五个共享业务场景成功，不能以只跑并发或部分测试替代。新增不导入应用的 AST 检查，防止后续共享业务验收新增却未列入强制门禁；分别删除五个核心场景的合成执行记录，确认门禁拒绝缺失证据。
- PostgreSQL 证据专项 **64 passed**，`git diff --check` 通过。本机 PATH 未发现 psql/docker，Homebrew opt 中未见 PostgreSQL，因此没有执行真实 PostgreSQL、dump/restore 或客户验收；本轮测试使用合成证据，只证明验证器行为。
- 已向用户询问真实依赖验收采用本机隔离 PostgreSQL、客户隔离环境或暂继续本地业务流程，未在答复前安装依赖或连接未知数据库。整体主线继续为可配置评级与授信交付，当前门禁工作用于保证核心业务验收不会被遗漏；后续应优先执行完整业务浏览器流程和已获授权的真实数据库验收，而非继续无限增加离线门禁。未提交或推送 Git。

### 第343阶段：真实本机 PostgreSQL 全量业务与备份恢复验收（2026-10-29）

- 用户选择准备本机隔离 PostgreSQL 后，安装 Homebrew PostgreSQL 17.11_1。安装器创建了默认空集群 `/opt/homebrew/var/postgresql@17`，但未启动或使用；安装同时升级部分 Homebrew 依赖（含 OpenSSL 链接切换），未配置系统自启动。实际验收集群为 `/private/tmp/fengkong-pg.vXjPxqav/cluster`，仅在其父目录提供 Unix socket、逻辑端口 55432，禁用 TCP、host 认证 reject、本机私有目录 trust。沙箱无法初始化共享内存，获得权限后执行成功。
- 新建 `platform_local`、`platform_restore_local`、`platform_migration_local` 三个专用库。业务库完整 Alembic 升级至 `20261027_0125`；通过现有 `scripts.postgres_business_evidence` 运行真实 PostgreSQL 全套：**142 passed、534 subtests passed**，没有跳过、未执行或失败，包含共享授信业务路径、第341阶段余额/回款断言、真实数据库并发、实际 pg_dump/pg_restore 和历史迁移往返。用 execution_error 独立复核生成报告，返回 null；只读 schema 检查 passed、迁移 at_head、ORM 差异 0。存在既有 Starlette/Alembic 弃用提示。
- 原执行证据 `/private/tmp/fengkong-pg.vXjPxqav/business-execution.json` 已原样保存至 `output/local-postgres-20261029-343/business-execution.json`，SHA-256 `a062e7b9853353cae75eec4d1be83b47e3477c66b0ba1967e47bc50d04c88571`；同目录 schema-check.json 记录本轮只读命令结果。output 被既有 gitignore 忽略，不作为客户正式发布证据。新增 `docs/local-postgres-acceptance.md` 记录复现、限制与停止命令。集群留供后续本机联调，运行状态后续须重查；未切换当前 SQLite 演示后端。
- 整体主线回顾：真实数据库已验证评级/授信业务、额度交易一致性及恢复，补上过去仅靠 SQLite/合成报告的关键缺口。业务请求使用 TestClient 和开发角色、资料为合成，未证明真实浏览器审批、客户 IdP、HTTPS、客户存储或生产备份策略；客户签名摄取、审批和发布仍未完成。下一步优先真实浏览器业务交付与客户依赖接线，不将本机 142 项通过描述为产品整体或客户验收完成。未提交或推送 Git。

### 第344阶段：真实 PostgreSQL 浏览器占用与回款闭环（2026-10-29）

- 在第343阶段私有集群新建独立 `platform_browser_local`，完整迁移后用共享黄金路径真实 API 准备审批完成样本，资料保存在 `/private/tmp/fengkong-pg.vXjPxqav/browser-uploads`，fixture 位于同目录 browser-fixture.json。独立后端 8001、前端 5175，仅用于本轮浏览器演练，未切换现有 5173/8000 演示服务。
- 新增 `scripts/smoke_local_credit_transactions.cjs` 与复现说明 `docs/local-credit-browser.md`：显式确认、限定本机目标、检查开发模式/PostgreSQL/head 和审批交付 fixture；页面只放行指定台账两次一元交易，禁止其他写入及外部请求。通过真实 Chrome 提交占用、回款，验证实际 HTTP 回执、页面成功提示、页面重载后的显示余额及 API 持久余额、账期保持、每个交易号恰好一条流水。
- 最终脚本实际执行 passed：2 次 POST、页面异常 0、被拦请求 0，净已用余额恢复为 0。早期两次尝试在占用后等待成功提示超时，定位为脚本精确文本匹配包含图标/关闭按钮的通知，修正为成功通知容器匹配；两次失败均用独立 BROWSER-CLEANUP 回款复位，原流水保留，不宣称首次通过。修正后基础版和增强显示余额检查版分别通过。未修改产品交易实现。
- 方向反思：本轮从 TestClient 推进到浏览器、同源代理、真实后端及 PostgreSQL 写入链，直接服务额度产品可用性；审批前置仍由 API 完成，不能称浏览器全流程审批通过。OIDC/客户真实数据/客户存储及生产验收仍缺。后续优先补齐浏览器审批交付与客户实际依赖，控制工具工作比例。未提交或推送 Git。
- 验证结束已停止本轮专用 8001/5175 后端与前端进程（正常退出/中断退出），避免持续新增预览端口；保留隔离 PostgreSQL 集群及样本库供后续检查。

### 第345阶段：贷后台账金额精确到分（2026-10-29）

- 发现贷后页共用 CNY 格式器将金额四舍五入为整数元，而服务端支持两位小数交易；小额占用可能已记账但页面显示零。将贷后共用格式器统一为固定两位小数，覆盖批准/已用/可用额度、列表、期初余额、额度控制及流水金额等使用该格式器的位置。未改变后端金额计算或扩大到其他页面的格式调整。
- 将第344阶段真实浏览器演练改为一分钱占用与一分钱回款，独立 PostgreSQL 样本库、后端 8001、前端 5175。实际执行 passed：2 次 POST、页面异常 0、被拦请求 0；每步重载后页面已用和可用金额与 API 一致，回款后余额归零，账期与每号一笔流水断言通过。前端生产构建、git diff --check 通过；未另增格式器镜像单元测试。
- 方向反思：从联调中发现并修复财务展示与实际记账精度不一致，直接改善额度产品使用，避免不断增加验收工具却不处理实际问题。此证据仍限本机合成业务，审批由 API 预置；完整浏览器审批和客户 OIDC/存储/生产验收仍未完成。上下文已保存，未提交或推送 Git。

### 第346阶段：真实浏览器最终会签到授信交付（2026-10-29）

- 新增 `scripts/smoke_local_approval_delivery.cjs` 和 `docs/local-approval-browser.md`。通过真实 API 黄金路径准备到第一次会签之前，浏览器切换独立演示身份、逐席会签、填写最终额度和账期、完成最终策略，并点击交付入口进入贷后页。限定本机、development/dev、PostgreSQL/head、fixture 建议一致；仅放行该申请会签及最终提交写入。复核唯一签署人、恰好一笔授信、额度/账期和来源决策保持。
- 第一份样本在 `platform_approval_browser`：两席会签已完成后脚本因定位超时退出；诊断发现下拉框包含选项文本，精确标签匹配无法定位，以及身份切换后非限定导航匹配歧义。修正脚本为前缀标签和 sidebar 范围定位，等待身份切换加载；恢复执行最终提交与交付 passed，保留已完成会签与台账。未修改服务端审批逻辑。
- 为证明连续执行，另建并完整迁移 `platform_approval_browser_346`，按文档准备全新样本，位于 `/private/tmp/fengkong-pg.vXjPxqav/approval346`。最终脚本从未会签状态一次连续 passed：**本次两席会签、总两席、交付一笔授信**，页面异常和被拦请求均为 0。摘要保存在 `output/local-postgres-20261029-346/approval-browser.json`，仅本机合成范围，非客户正式证据。语法检查与 git diff --check 通过。
- 整体主线回顾：已连接模型/规则 API 评级建议、真实页面最终授权、授信交付及前阶段额度交易，增强客户路演与试点可用性；资料上传/独立核验/评级前置仍由 API 准备，不能称端到端全浏览器审批通过。客户 OIDC、HTTPS、存储、正式接受和生产发布仍缺。下一阶段优先完成客户可操作的整条业务流程及依赖接线，避免持续仅增加检查脚本。未提交或推送 Git。

### 第347阶段：审批额度输入与交付金额精度一致（2026-10-29）

- 修正 StageActionForm 的申请额度和批准额度 number 输入步长为 0.01；账期和有效期等数值字段显式步长 1，避免浏览器默认整数约束拦住后端支持的分位金额。App 共用 CNY 格式器固定两位小数，使申请、审批建议/调整预览、最终交付及共用格式器的其他金额展示与贷后精度一致。没有改变服务端金额或授信授权计算。
- 新建并迁移独立 `platform_approval_browser_347`，按文档准备未会签样本，目录 `/private/tmp/fengkong-pg.vXjPxqav/approval347`。增强真实浏览器验收：两席会签后将建议额度审慎下调一分钱，填写偏差原因，检查输入无 stepMismatch，实际提交成功，交付摘要精确显示该分位金额，台账批准额度/账期及来源决策正确。连续执行 passed，两席会签、一笔授信、页面异常及被拦请求均为 0；结果保存至 `output/local-postgres-20261029-347/approval-browser.json`。
- 前端全量 **195 passed**，生产构建通过。此次申请额度字段的步长更改经代码核对和构建，浏览器实际提交覆盖最终批准额度；未声称申请字段也已进行全流程浏览器验收。两位小数增加显示长度，本轮未完成全站各分辨率视觉检查。
- 方向反思：在真实审批演练中修复浏览器输入与财务金额合同不一致，直接增强额度调整功能可用性；合成开发身份仍不能替代客户认证与正式验收，前置资料和评级仍由 API 准备。继续以完整业务操作及客户真实依赖作为后续重点，未提交或推送 Git。

### 第348阶段：浏览器申请、评级、建议与授信交付贯通（2026-10-29）

- 扩展现有审批浏览器脚本，支持从 approval_submit 进入；在页面填写申请额度 123456.78 元、45 天账期，核对提交响应，再分别以风控、审批身份在页面选择 general 模型、运行可信评级、形成额度/账期建议。检查评级运行 ID 存在且建议引用同一 ID，随后沿已有两席独立会签、分位额度调整、最终提交及台账交付验证。此模式对指定申请额外放行 automate，最多八次写入，实际预期七次；其他写入与外部请求仍阻断。
- 新建并完整迁移 `platform_application_browser_348`，在 `/private/tmp/fengkong-pg.vXjPxqav/application348` 准备资料门禁通过、尚未发起审批的样本。真实 Chrome、Vite、FastAPI、PostgreSQL 连续执行 **passed**，本次两席会签、一笔授信，申请要素、模型/评级/建议流程、最终额度/账期及来源决策检查通过；页面异常和被拦请求为 0。结果保存 `output/local-postgres-20261029-348/approval-browser.json`。脚本语法与 git diff --check 通过。
- 更新复现文档的可选入口；此前第347阶段申请额度输入的浏览器提交缺口已由本轮分位申请实际补齐。未新增产品功能，未宣称资料上传或核验已在浏览器执行；本轮未对页面操作提示做额外修改，因为所测后半流程已有阶段指引且连续操作通过。
- 整体主线回顾：浏览器已覆盖发起授信申请 → 模型选择 → 评级 → 额度与账期建议 → 独立授权 → 审批交付，证据与产品业务链一致。剩余浏览器前置缺口是注册、资料上传和独立核验；真实客户 OIDC/存储、正式证据摄取及发布接受仍未完成。后续优先补齐这些可操作缺口，不以本机开发身份替代客户环境。未提交或推送 Git。

### 第349阶段：浏览器注册、资料上传与独立核验门禁（2026-10-30）

- 新增 `scripts/smoke_local_document_gate.cjs` 和 `docs/local-document-browser.md`，覆盖客户经理注册联系人、上传营业执照/近三年审计报告/征信授权书、未核验时门禁按钮禁用、切换风控经理逐份五项检查、切回客户经理连续执行两次资料门禁并进入发起审批。仅放行指定申请的 advance、automate、资料上传和对应 review 写入，阻断其他写入/外部请求；检查 PostgreSQL、development/dev、迁移 head 及上传人与核验人分离。
- 首次执行遇到两个脚本问题：上传 API 合法返回 201 而脚本只接受 200；核验意见 accessible name 包含默认文本而精确标签无法定位。修正为接受 200/201、前缀定位，并在失败后保留可复用状态；未将恢复执行伪装为连续通过。另一次全新样本在 `platform_documents_browser_349b` 中由注册阶段一次连续执行，真实 Chrome、Vite、FastAPI、PostgreSQL 全链 **passed**：`initial_stage=registration`、3 份资料 verified、未核验门禁阻断及两次门禁推进均通过。
- 结果摘要保存至 `output/local-postgres-20261030-349/document-browser.json`；前次修正后的 document_upload 恢复摘要和本次全新连续证据均不包含资料正文或凭据。临时后端与前端仍需停止，数据库仅为本机合成验收库；未执行客户 OIDC、真实文件真实性审核或生产存储验收。
- 整体主线回顾：浏览器操作链已覆盖注册 → 资料承接 → 独立核验 → 资料门禁 → 发起审批 → 模型/评级/授信交付，主线功能可在本机真实依赖上演示。剩余重点转向客户 OIDC、备份证据摄取、正式发布门禁和真实客户审批，而非继续扩展合成浏览器脚本。未提交或推送 Git。

### 第350阶段：客户证据就绪门禁现状审计（2026-10-30）

- 审查现有客户证据合同：OIDC 浏览器、workspace smoke、PostgreSQL/备份恢复、intake manifest、execution receipt/chain、artifact custody 和 pilot readiness 均已有 schema、租户/批次/提交绑定、敏感字段拒绝及目标环境门禁；本轮没有重复实现旁路逻辑。
- 在全新空证据目录运行 `scripts.pilot_readiness --strict`，严格退出码为 **1**，报告明确 `pilot_status=incomplete`，缺失 `postgres_schema`、`postgres_business`、`container_smoke`、`oidc_e2e`、`workspace_smoke`；production 另外缺失 `backup_restore`、`deployment_identity`。未提供证据不会被推断为通过，符合目标中的证据驱动发布要求。
- 执行客户证据专项离线回归：OIDC/runner/备份配置与 CI/intake/receipt/chain/custody/readiness **110 passed**。此前真实本机 PostgreSQL 业务证据和浏览器业务证据已分别记录，但其 evidence scope 是本机合成，不能摄取为客户通过证据。
- 整体主线回顾：平台主业务浏览器链已完成本机演示，发布门禁也能明确暴露客户依赖缺口；下一阶段应获得客户受控 CI、OIDC、备份恢复目标和签名信任目录后执行真实证据摄取。当前不能声称 pilot/production ready，也不能用本机证据填充客户文件。未提交或推送 Git。

### 第351阶段：发布门禁组合回归与安全默认核验（2026-10-30）

- 组合执行客户发布相关测试：pilot/preflight、release gate、readiness、bundle/archive、review receipt、resume、final signoff、evidence reconciliation、bundle verification 共 **239 passed、1 个既有 Starlette 弃用提示**。覆盖证据 intake、客户接受、签署、归档、续办和缺失/篡改阻断路径。
- 首次未设置 `APP_ENV/AUTH_MODE` 时，`tests/test_release_readiness.py` 在导入阶段因 OIDC 缺少 issuer/JWKS 直接失败；按项目测试契约显式设置 development/dev 后通过。该现象证明安全默认不会因为本机测试而自动降级，不能通过删除配置绕过。
- 整体主线回顾：发布门禁与主业务链的证据边界一致，缺失客户证据会保持 incomplete/blocked；本机业务和离线组合测试不能生成客户 OIDC、备份恢复或正式授权。下一步仍需客户受控 CI 实际执行并摄取证据，之后才能运行正式 release gate。未提交或推送 Git。

### 第352阶段：全后端回归与整体开发方向复核（2026-10-30）

- 使用项目约定的 `APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false` 执行完整 `tests`：**2351 passed、17 skipped、1934 subtests passed**，耗时约 202 秒；17 个 skip 为显式未启用的真实 PostgreSQL/浏览器或外部依赖场景，不作为通过证据。存在 172 条既有弃用提示（主要是 Starlette TestClient 与 Alembic `path_separator`），没有失败。
- 结合近期阶段复核：指标/模型/规则决策、资料门禁、审批会签、额度/账期台账、贷后交易、OIDC/备份证据合同和发布门禁均有测试覆盖；本机真实 PostgreSQL 与浏览器链已验证可用。客户 OIDC、客户受控备份恢复、正式签署/信任目录和 production 发布授权仍缺，不能以完整后端回归或本机联调替代。
- 方向判断：开发没有偏离供应商评级/授信主线，但后续工具加固应暂停扩张，转向客户受控依赖接入、发布证据摄取和真实试点反馈；同时安排技术债修复 Starlette/Alembic 弃用提示，避免正式升级时噪声掩盖问题。未提交或推送 Git。

### 第353阶段：Alembic 配置弃用提示清理（2026-10-30）

- 在 `alembic.ini` 的 `[alembic]` 段显式加入 `path_separator = os`，消除 Alembic 因旧式 `prepend_sys_path` 分隔符推断产生的弃用提示；不改变迁移路径、数据库 URL 或 schema 行为。
- 运行 schema baseline 与销售演示初始化回归：**13 passed、93 subtests passed**，迁移相关检查通过。Starlette/httpx 的既有 TestClient 弃用提示仍保留，当前 requirements 允许的依赖范围无法在未评估 FastAPI/Starlette 兼容矩阵前直接升级；不将其静默隐藏。
- 方向回顾：此项技术债修复服务发布日志可读性和迁移稳定性，未偏离业务主线；后续若处理 Starlette 提示，应先在独立依赖矩阵中验证 API/TestClient 兼容，再更新锁定版本。客户 OIDC、备份恢复和正式授权缺口仍是更高优先级。未提交或推送 Git。

### 第354阶段：上线配置与 CI 触发一致性审计（2026-10-30）

- 逐项核对 `.env.example`、`frontend/.env.example`、README、`compose.yaml`、Vite 代理及四个客户发布工作流。生产约束保持一致：`APP_ENV=production`、`AUTH_MODE=oidc`、`AUTO_CREATE_SCHEMA=false`，前端 OIDC 只能使用同源 `/api/v1`；本地开发通过显式 development/dev 和 Vite 代理运行。
- 修复主质量工作流触发遗漏：`.github/workflows/platform-quality.yml` 的 push/pull_request 路径现在包含 `customer-evidence.yml` 与 `customer-final-delivery.yml`。后续修改客户证据摄取或最终交付门禁会自动触发质量检查，避免关键发布流程变更绕过 CI。
- 补充 `frontend/.env.example` 和 README 对 `VITE_API_PROXY_TARGET` 的本地开发说明，明确该变量只用于 Vite 本地代理，生产静态构建仍固定同源 `/api/v1`。未改变 OIDC 安全边界或生产默认值。
- 验证结果：后端启动配置/客户 preflight **56 passed、23 subtests passed**；前端 **195 passed**；生产构建通过；`git diff --check` 通过。当前环境未安装 Docker，未执行 `docker compose config`，不能把本轮记录为容器运行验收。
- 方向反思：本阶段修复的是发布流程的可见性和本地接线文档，仍服务于“指标/模型/规则 → 资料门禁 → 审批 → 授信 → 贷后 → 证据发布”主线；没有借配置审计继续扩张旁路功能。客户真实 OIDC、受控备份恢复、签名信任目录和正式发布授权仍是未完成的最高优先级，下一阶段应在客户受控环境执行，而不是继续用本机证据替代。

### 第355阶段：客户证据摄取与发布门禁专项回归（2026-10-30）

- 重新执行客户证据相关完整回归，覆盖 OIDC/备份配置合同、runner setup、客户 evidence CI、intake manifest、receipt/chain/custody、preflight、readiness、release gate、review handoff、resume 和最终交付验证：**768 passed、9 skipped、1 个既有 Starlette/httpx 弃用提示**。跳过项均为显式要求客户真实浏览器、外部 IdP 或真实备份目标的场景，不计入通过。
- 使用 Ruby YAML 解析器逐份加载四个 GitHub Actions 工作流，均能成功解析；结合第354阶段触发路径修复，客户证据和最终交付工作流的修改现在会进入主质量工作流审计范围。
- 未执行客户真实 OIDC 登录、客户 PostgreSQL 备份/恢复或外部签名信任目录摄取；本轮只验证本地合同与失败边界，不能生成客户通过证据，也不能改变 pilot/production readiness 状态。
- 方向反思：发布门禁与主业务链的证据边界仍一致，当前最有价值的下一步是取得客户受控 runner 和批准配置，执行一次真实 `mode=check`，再由客户明确授权 `mode=execute`；继续增加离线门禁的收益已低于真实依赖接线。未提交或推送 Git。

### 第356阶段：本机 PostgreSQL 只读客户 preflight 演练（2026-10-30）

- 使用仍在运行的隔离 PostgreSQL Unix socket 和真实 `platform_local` 数据库执行 `scripts.customer_pilot_preflight --probe-database`。数据库配置、库身份、`public` schema、角色 `ocean` 和迁移 head `20261027_0125` 均通过；未执行迁移、业务写入、OIDC 登录或备份恢复。
- 非严格报告状态为 `incomplete`，`runtime_config`、`database_config`、`database_probe` 为 `passed`，OIDC 元数据、证据摄取、发布 readiness 等为 `not_run`；严格模式退出码为 **1**。这验证了真实本机数据库只读探针可用，同时确认缺少客户材料时不会被误判为 ready。
- 新增复现说明 [local-customer-preflight.md](local-customer-preflight.md)，明确本机结果不可摄取为客户证据，并列出客户环境必须替换的连接和身份配置。未提交或推送 Git。
- 方向反思：本阶段把已有真实数据库能力接入客户 preflight 入口，增强试点前诊断的可操作性，仍严格区分本机合成与客户验收。下一步应把同一入口带到客户受控 runner 做真实 `mode=check`，再依据客户批准执行真实 OIDC/备份适配器；不继续扩大本机模拟范围。

### 第357阶段：发布工作流触发契约固化（2026-10-30）

- 将第354阶段修复转为自动化回归约束：`tests/test_evidence_ci_contract.py` 现在明确断言 `customer-evidence.yml` 和 `customer-final-delivery.yml` 均属于主质量工作流的 push/pull_request 路径，防止后续维护再次删除关键触发项。
- 工作流/发布选项契约专项 **24 passed**，`git diff --check` 通过。该测试只验证仓库配置，不代表 GitHub runner 已执行，也不替代客户环境验收。
- 方向反思：这项改动把证据发布流程的“可审计触发”从人工检查变成持续回归，仍服务于真实依赖验收和发布门禁主线；下一步重点保持在客户受控 `mode=check` 与真实执行授权，不扩展无关自动化。未提交或推送 Git。

### 第358阶段：真实 PostgreSQL 备份恢复适配器回归（2026-10-30）

- 在本机私有 PostgreSQL 集群新建唯一源库 `platform_backup_358_source`，完整迁移至 `20261027_0125`；另建两个全新空目标库 `platform_backup_358_restore`、`platform_backup_358_function`，未对目标预迁移、清库或复用。使用 `/opt/homebrew/bin/pg_dump` 与 `pg_restore` 执行显式 opt-in 的 `tests/test_postgres_backup_adapter.py`。
- 首次运行因误把恢复库预迁移，适配器在 `backup_created` 前置检查阻断；第二次因源库已被上次尝试种入数据，fixture 的“源库不得复用/清空”保护阻断。两次均未清理目标或伪造通过。按契约重建唯一空源库、保持目标空白后重新执行，最终 **8 passed、1 个既有 Starlette/httpx 弃用提示**（含实际 dump/restore、对象 hash/正文校验、迁移 head、冻结决策回放、S3 绑定拒绝、缺失文件拒绝、空目标/同物理库拒绝）。
- 结果仅为 `local-synthetic-rehearsal`，测试输出保存在隔离临时目录 `/private/tmp/fengkong-pg.vXjPxqav/backup358-test.xml`；未摄取为客户 evidence，不代表客户备份服务、对象存储、RTO/RPO 或客户审批通过。阶段结束时 `git diff --check` 已通过。
- 方向反思：本阶段补齐并再次证明真实 PostgreSQL 备份适配器的“空目标、不可复用、失败即阻断”边界，直接服务证据驱动发布；下一步应将同一适配器带到客户受控 runner 做 `mode=check`，再由客户授权真实源/恢复目标执行，避免继续扩大本机重放范围。未提交或推送 Git。

### 第359阶段：备份恢复目标 schema 与业务快照复核（2026-10-30）

- 对第358阶段源库和恢复库执行只读 `scripts.check_schema --database-url`：两库均为 PostgreSQL、单一 head `20261027_0125`、`at_head=true`、ORM 差异 `0`，schema gate 均 `passed`。
- 业务快照复核显示源库与恢复库均保留 1 个授信台账、3 份普通资料、1 个验证附件；恢复库的决策执行数为 3（包含恢复后的回放/验证写入），符合专项测试对恢复后隔离 API 探针的预期。函数负向目标仍保持空库，未被误写入。
- 本轮只读复核没有执行迁移、修改数据或重新恢复；输出为本机合成验收，未转成客户 evidence。`git diff --check` 通过。
- 方向反思：确认备份回归不仅是命令退出码成功，而且恢复结构、迁移版本和关键授信资料可复核，增强发布门禁的证据质量。下一步仍是客户受控 runner 的真实配置检查和授权执行，不把本机恢复库作为客户生产证明。未提交或推送 Git。

### 第360阶段：本地合成 OIDC 浏览器回归（2026-10-30）

- 核对本机依赖：Node `v25.9.0`、预装 Playwright/Playwright Core `1.61.1` 及 Google Chrome 可用；未联网安装或修改项目依赖。静态 OIDC 依赖与配置检查 **57 passed**，未执行包导入、网络探针或证据写入。
- 使用本地合成 IdP、随机临时端口和独立临时目录执行真实 Chrome 浏览器回归：成功登录/PKCE/刷新/退出、刷新失败、退出失败、异租户、错误密码、API 配置错误、真实 302 重定向保护等 **9 passed**，耗时 169 秒。所有结果均明确为本地合成演练，发布授权保持 false。
- 本轮没有访问客户 IdP、客户 HTTPS 代理或客户业务数据；本地合成 OIDC 结果不能摄取为 `oidc-e2e-evidence-v1` 客户通过证据。阶段结束时 `git diff --check` 已通过。
- 方向反思：OIDC 适配器已经具备可在受控 runner 执行的真实浏览器路径，且失败/重定向边界有证据；下一步应将相同配置检查带到客户 runner，再执行客户批准的真实登录矩阵，不继续用本地合成身份替代客户验收。未提交或推送 Git。

### 第361阶段：当前工作树全后端回归与主线复盘（2026-11-01）

- 按项目约定执行 `env -u DATABASE_URL APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false ../.venv/bin/python -m pytest -q tests`：**2351 passed、17 skipped、1934 subtests passed**，耗时 283 秒；跳过项仍是显式要求真实 PostgreSQL/浏览器/外部依赖的场景，不计为通过。仅有既有 Starlette/httpx 弃用提示。
- 复核近期改动范围：工作流触发契约、客户 preflight 文档、真实 PostgreSQL 备份恢复、OIDC 本地浏览器回归均未破坏指标/模型/规则 → 资料门禁 → 审批 → 授信 → 贷后 → 证据发布主线；生产 OIDC、自动建表关闭、客户证据必须同批次/租户/版本绑定的约束仍保持。
- 本轮没有客户环境输入，因此未执行或伪造客户 OIDC、客户备份、客户签名信任目录和正式发布授权。下一阶段最高优先级仍是客户受控 runner 的真实 `mode=check`，然后再按批准执行 OIDC/备份适配器；离线测试和本机合成结果仅作为交付前诊断。`git diff --check` 需复核后结束，未提交或推送 Git。

### 第362阶段：Compose 数据库暴露与凭据配置加固（2026-11-01）

- 部署审计发现 Compose PostgreSQL 原先使用 `5432:5432` 绑定所有宿主网卡，并在拓扑中硬编码数据库名、用户和密码。已将端口收敛为 `127.0.0.1:5432:5432`，并改为支持 `POSTGRES_DB`、`POSTGRES_USER`、`POSTGRES_PASSWORD` 环境变量覆盖；默认值仅保留本地隔离演示兼容性。
- README 已明确正式环境必须通过 secret manager 注入这些变量，Compose 的 PostgreSQL 不应作为客户生产数据库暴露；API/migrate 的内部连接 URL 与同一组变量保持一致。未改变生产 OIDC、`AUTO_CREATE_SCHEMA=false` 或迁移容器顺序。
- 验证结果：Ruby YAML 解析和 Compose 配置契约检查通过；启动配置与证据工作流回归 **17 passed、23 subtests passed**；`git diff --check` 通过。当前 Docker 不可用，因此未宣称容器实际启动通过。
- 方向反思：本阶段修复了可直接影响试点安全边界的部署配置，而不是继续扩展旁路功能；仍需在客户受控环境验证 secret 注入、网络策略和容器健康链。客户真实 OIDC、备份恢复和发布授权仍未完成。未提交或推送 Git。

### 第363阶段：Compose 安全边界回归固化（2026-11-01）

- 新增 `tests/test_compose_contract.py`，固定断言 PostgreSQL 只能回环绑定、数据库凭据三项可覆盖、API 与迁移容器使用同一参数化连接 URL，并持续保持 `AUTO_CREATE_SCHEMA=false`。
- Compose/启动配置/证据工作流专项 **19 passed、23 subtests passed**，`git diff --check` 通过。测试只检查仓库配置，不代表 Docker daemon 或客户网络策略已运行。
- 方向反思：把部署安全修复转为自动化约束，避免配置回归再次削弱客户试点边界；下一步仍需在客户环境验证 secret manager 注入、网络隔离和健康链。未提交或推送 Git。

### 第364阶段：运行时依赖健康审计（2026-11-01）

- Python 运行环境执行 `pip check`：无断裂依赖。前端执行 `npm audit --omit=dev --audit-level=high`：**0 vulnerabilities**。
- 该检查只覆盖当前本机已解析的依赖树；`requirements.txt` 仍使用范围版本，生产镜像构建未采用完整 hash lock，依赖可重复性仍是后续技术债。没有因为扫描通过而放宽 OIDC、迁移或客户证据门禁。
- `git diff --check` 通过。方向反思：依赖健康是部署可用性的基础，但仍服务于主线发布验收，下一步可在独立矩阵中评估 Python lock/hash 构建，不在客户环境接线前引入未经验证的升级。未提交或推送 Git。

### 第365阶段：依赖健康检查接入 CI（2026-11-01）

- 在 `.github/workflows/platform-quality.yml` 中加入后端 `python -m pip check` 和前端 `npm audit --omit=dev --audit-level=high`，分别放在依赖安装后、测试/构建前；将第364阶段的本机检查变成持续质量门禁。
- 新增工作流契约测试，验证两个检查不会被后续维护删除；Compose、依赖工作流和证据契约专项 **12 passed**，`git diff --check` 通过。
- 尚未引入 Python hash lock：当前 requirements 使用范围版本，锁定需要独立评估 Python 3.12/3.14、macOS/Linux 和 psycopg 二进制矩阵。CI 依赖检查通过不等于依赖已完全可复现，也不替代客户环境验收。
- 方向反思：把基础依赖健康纳入发布前质量链，降低部署失败和已知高危依赖进入试点的风险；仍围绕证据驱动发布，不改变模型/规则/授信业务合同。未提交或推送 Git。

### 第366阶段：发布前构建产物一致性复核（2026-11-01）

- Python `compileall` 对 `backend`、`rating`、`rules`、`scripts`、`migrations`、`services` 全部通过。
- 前端 `npm run typecheck` 通过，Vitest **195 passed**，生产 `npm run build` 通过；四个 GitHub Actions 工作流 YAML 通过 Ruby YAML 解析，`git diff --check` 通过。
- 本阶段没有运行 Docker daemon、容器镜像或客户环境，因此构建成功只证明源码和前端静态产物可生成，不证明镜像运行、反向代理、secret manager 或客户 OIDC 已验收。
- 方向反思：构建一致性复核保证近期部署与证据门禁改动可交付，未偏离评级/授信主线；客户受控 runner 的真实 `mode=check` 和正式依赖验收仍是下一优先级。未提交或推送 Git。

### 第367阶段：生产默认启动拒绝与容器可用性复核（2026-11-01）

- 重新核对生产默认安全边界：在清除 `APP_ENV`、`AUTH_MODE`、OIDC 和数据库配置后导入 `backend.main`，进程以退出码 **1** 拒绝启动，原因是 OIDC issuer/JWKS 未配置；显式 production/oidc 且缺少同样配置也以退出码 **1** 拒绝。没有回退到 dev token 或自动建表。
- 当前环境仍无 Docker executable，因此未执行 `docker compose config`、镜像构建或容器健康链；不能把静态 Compose 契约当作容器通过证据。`git diff --check` 通过。
- 方向反思：再次确认生产安全默认优先于本机便利启动，部署风险已被明确暴露；下一步仍需在具备 Docker/客户网络和 secret manager 的受控 runner 执行真实容器、OIDC 和数据库健康验收。未提交或推送 Git。

### 第368阶段：Docker 构建上下文敏感材料隔离（2026-11-01）

- 审计发现 `.dockerignore` 原先只排除默认数据库，已补充排除 `*.db`、`*.sqlite*`、本地 `output/`、客户证据/交接目录及 `*.pem`/`*.key` 私钥扩展，避免构建上下文携带本机数据、发布材料或密钥。
- 新增 Docker 构建上下文契约测试；Docker ignore、Compose 和依赖工作流专项 **6 passed**，`git diff --check` 通过。当前未运行 Docker daemon，未声称镜像内容扫描或构建成功。
- 方向反思：减少构建上下文泄露面直接服务客户试点和证据安全，未改变 API/前端运行合同；下一步仍需在客户 runner 对最终镜像执行 provenance、secret scan 和容器健康验证。未提交或推送 Git。

### 第369阶段：客户证据链核心回归（2026-11-01）

- 针对近期 CI/部署改动执行客户证据核心专项：`customer_evidence_ci`、OIDC/备份 CI 配置快照、release bundle、最终交付和 evidence workflow 契约共 **159 passed**，耗时 12 秒。
- 覆盖 check 模式不执行外部适配器、受控文件字节绑定、备份授权绑定当前 execution、intake/签名/批次/租户交叉校验、bundle 篡改阻断和最终交付文件集合校验；所有输入均为本地合成夹具，未连接客户 IdP、客户数据库、GitHub API 或对象存储。
- `git diff --check` 通过。方向反思：证据链核心合同在部署上下文加固后仍保持闭合，下一步应把这套链路带入客户受控 runner 进行真实 `mode=check`，不继续把离线通过扩展为客户验收。未提交或推送 Git。

### 第370阶段：Readiness 与发布门禁回归（2026-11-01）

- 执行 `pilot_readiness`、pilot/production release gate、客户 preflight、release readiness、独立复核交接和客户验收相关专项：**171 passed、1 个既有 Starlette/httpx 弃用提示**。
- 覆盖缺失/过期/篡改证据保持 `incomplete` 或 `blocked`、pilot 与 production 必需检查差异、租户/批次/部署身份绑定、独立复核和客户验收约束；没有任何测试把本机合成证据推断为客户 ready。
- `git diff --check` 通过。方向反思：发布门禁行为与部署安全和证据链改动保持一致，下一步仍是客户受控 runner 的真实 `mode=check`，而不是继续扩大离线门禁。未提交或推送 Git。

### 第371阶段：空证据目录发布前基线（2026-11-01）

- 在全新临时证据目录执行 `scripts.pilot_readiness --strict`，退出码为 **1**，报告 `pilot_status=incomplete`。`postgres_schema`、`postgres_business`、`container_smoke`、`oidc_e2e`、`workspace_smoke` 均明确为 `not_run`；production 额外的备份恢复和部署身份也未被推断通过。
- 该结果再次确认本机 PostgreSQL、浏览器和离线合同测试不会自动填充客户发布目录，也不会把“没有文件”解释为通过。结果目录为临时路径，未摄取为任何发布证据。
- `git diff --check` 通过。方向反思：空目录基线适合作为发布前 sanity check，当前真实缺口清晰可见；下一步只有客户受控 runner 提供实际配置/证据后才能推进，不继续生成合成 readiness。未提交或推送 Git。

### 第372阶段：Readiness 缺口字段可运维查看（2026-11-01）

- 用空的临时 evidence 目录重新核对 `scripts.pilot_readiness --strict`：退出码为 **1**，`pilot_status=incomplete`，`pilot_missing` 为非空，`pilot_failures=[]`；报告没有名为 `missing` 或 `failed` 的顶层字段。该结果仍仅表示本机空目录基线，没有摄取为客户证据。
- 在 `docs/local-customer-preflight.md` 增加 readiness 字段速查，明确 `pilot_missing`、`pilot_failures`、`production_missing`、`production_failures`、`production_degradations` 与 `checks` 的运维用途，避免值班人员按错误字段排查。
- 新增严格 CLI 回归测试，固定空目录必须保持 `incomplete`、缺口非空且返回非零；`git diff --check` 通过。方向反思：本阶段只改善发布前诊断的可读性和可验证性，没有把本机缺口伪装成客户就绪；主线下一步仍是客户受控 runner 的真实 `mode=check`，再按授权执行客户 OIDC、备份恢复和部署身份验收。未提交或推送 Git。

### 第373阶段：客户受控 runner mode=check 合同回归（2026-11-01）

- 审查 `scripts/customer_evidence_ci.py` 与 `scripts/customer_evidence_runner.py` 的 check 路径：受控配置和信任目录必须来自当前批准 commit，配置/信任文件在执行前后按字节绑定，生产必须提供独立信任目录 hash；内置 OIDC/备份配置会生成临时快照；`mode=check` 在诊断完成后不会启动适配器、连接客户环境、创建 evidence 输出或授予发布授权。
- 执行客户证据 CI、runner、runner setup、OIDC CI 和 PostgreSQL 备份 CI 合同专项：**181 passed，15.59 秒**。其中 check-only、路径穿越/符号链接、配置漂移、信任篡改、备份授权外溢和敏感输出隔离均通过；全部是本机合成夹具，不代表客户环境验收。
- `git diff --check` 通过。方向反思：受控 runner 的离线防护已经具备可交付的合同证据，下一步仍需客户提供批准 commit、OIDC/备份配置、信任目录和受控 runner，才能执行真实 `mode=check`；不以本机 181 项通过替代客户试点结果。未提交或推送 Git。

### 第374阶段：首次 mode=check 客户操作指引（2026-11-01）

- 在 `docs/customer-pilot-release-runbook.md` 增加首次受控接入的操作结果判读：先保存 workflow URL、run/attempt、checkout commit 和 Job Summary；通过只表示 `status=configured`、`safe_for_upload=false`、`release_authorized=false`、`adapters_executed=false`，且不产生 `customer-evidence-run/`；失败只保留脱敏 reason code 和检查 key，修复后使用新 attempt 重跑。
- 本阶段没有把静态检查包装成客户依赖通过，也没有修改工作流、适配器或发布逻辑。该指引把“配置可检查”和“真实 OIDC/备份已执行”明确分开，降低客户首次试点误判风险。
- 复核现有客户 runner 合同专项仍为 **181 passed**；`git diff --check` 通过。真实客户 runner、批准配置、OIDC/备份连接和正式授权仍未执行，未提交或推送 Git。

### 第375阶段：Customer Evidence bridge 无上下文 fail-closed 演练（2026-11-01）

- 在没有 GitHub workflow 环境变量、客户配置或客户凭据的本机环境执行 `python -m scripts.customer_evidence_ci`，进程以退出码 **2** 结束，仅输出脱敏结果：`status=blocked`、`reason_code=manual_workflow_required`、`safe_for_upload=false`、`release_authorized=false`。
- 核对项目根目录没有生成 `customer-evidence-run/`，且 `git diff --check` 通过；这证明直接误运行入口不会回退到本机执行、上传或发布。
- 方向反思：入口的 fail-closed 行为符合客户试点边界，但本轮仍未接触客户 GitHub environment、OIDC、备份或对象存储；下一步只有在客户提供受控 workflow 上下文后执行真实 `mode=check`，不把本机阻断结果包装为客户验收。未提交或推送 Git。

### 第376阶段：客户证据进入发布门禁的后半段回归（2026-11-01）

- 执行客户 pilot release、review handoff、release bundle、最终交付、reconcile、resume、bundle archive 和 artifact custody 合同专项：**172 passed，2.60 秒**。
- 回归覆盖候选工件不能绕过来源 workflow 成功/attempt、独立复核、租户/批次/commit、签名信任、交付文件集合、保管与对账约束；失败或缺少材料仍保持阻断，不把 `safe_for_upload` 或本机合成工件提升为发布授权。
- `git diff --check` 需保持通过；本阶段没有客户远端执行、正式发布或 Git 提交/推送。方向反思：证据从 runner 到最终门禁的运输链保持闭合，下一步仍是客户受控环境提供真实来源执行材料后进行端到端接收复核。

### 第377阶段：客户验收与最终发布 QA 回归（2026-11-01）

- 按项目测试约定 `env -u DATABASE_URL APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false` 执行客户 QA、客户验收、执行回执/链、证据校验、证据 CI、pilot release gate、最终验收和 release readiness 专项：**147 passed，1 个既有 Starlette/httpx 弃用提示**。
- 覆盖执行回执 scope、证据签名/租户/批次/版本绑定、客户验收材料缺失、最终交付条件和发布授权边界；缺少独立复核或客户证据时仍阻断，不将本机合成材料升级为 ready。
- 生产安全边界在错误环境变量下仍拒绝导入，按开发测试约定重跑后全部通过；`git diff --check` 通过。方向反思：验收与发布 QA 合同保持闭合，真实客户 OIDC/备份/批准身份仍是外部缺口，未提交或推送 Git。

### 第378阶段：依赖可重复性基线审计（2026-11-01）

- 核对 Python requirements、前端 `package-lock.json` 和全部质量/客户工作流：CI 使用 Python 3.12；运行时 job 与测试 job 的依赖边界清晰；前端使用 `npm ci`；当前 Python requirements 仍是范围版本，尚无 hash lock。
- 新增 `docs/dependency-reproducibility.md`，明确安装、`pip check`、npm audit、构建和显式 opt-in 真实依赖回归的顺序，并记录暂不锁定 Python hash 的理由：需先验证 Python 3.12/3.14、Linux/macOS、psycopg binary、cryptography 和客户 runner 架构矩阵。
- 当前本机验证：`pip check` 输出 `No broken requirements found`，`npm audit --omit=dev --audit-level=high` 输出 `found 0 vulnerabilities`，`git diff --check` 通过；这些结果只代表当前解析环境和 lockfile，不代表客户 runner 或生产镜像已通过。
- 方向反思：把“依赖健康”与“字节级可重复构建”和“客户验收”分开，避免扫描通过后过度宣称；未升级依赖、未生成未经验证的锁文件，未提交或推送 Git。

### 第379阶段：依赖/构建质量链回归（2026-11-01）

- Compose、依赖工作流、Docker 构建上下文和证据工作流契约专项：**14 passed**。
- 前端 `npm run typecheck` 通过，Vitest **195 passed（49 个测试文件）**，生产 `npm run build` 通过；构建产物包含拆分后的模型、指标、规则、运营和贷后页面 chunk。
- 本轮未运行 Docker daemon、远端 Actions 或客户依赖；构建成功只证明当前源码和 lockfile 可生成前端产物。`git diff --check` 通过，未提交或推送 Git。方向反思：质量链仍服务指标/模型/规则→授信→证据发布主线，没有因依赖审计引入未经验证的升级。

### 第380阶段：Python 3.12/3.14 本机依赖矩阵采样（2026-11-01）

- 运行时核对：本机 macOS arm64 提供 Python 3.12.12 和 3.14.3、Node 25.9.0/npm 11.12.1；Docker 不可用，未宣称容器或 Linux 通过。
- 在隔离临时 venv `/tmp/fengkong-py312-matrix-sI6fik/` 使用 Python 3.12 安装当前 `requirements.txt`，`pip check` 通过，关键导入通过；解析版本示例为 FastAPI 0.162.0、psycopg 3.3.6、SQLAlchemy 2.1.6、cryptography 50.0.2。现有开发 venv Python 3.14 解析版本不同，证明范围 requirements 会随解释器/时间漂移。
- 该结果只增加一个本机 macOS 3.12 矩阵点，不能替代 Linux、客户 runner 或 Docker 验收；因此仍不生成 Python hash lock。临时 venv 和安装缓存不属于项目文件，`git diff --check` 通过，未提交或推送 Git。方向反思：依赖矩阵开始有可核查证据，下一步应在 CI/受控 runner 补齐 Linux 与实际架构点后再决定锁定策略。

### 第381阶段：Python 3.12 证据门禁运行时回归（2026-11-01）

- 在第380阶段隔离的 Python 3.12 venv 中安装 `requirements-dev.txt`，执行 readiness、客户证据 runner/CI、pilot release gate 关键专项：**160 passed，11.69 秒**；随后对 `backend`、`rating`、`rules`、`scripts`、`migrations`、`services` 执行 `compileall`，全部通过。
- 这证明当前代码和关键证据门禁可在 Python 3.12 macOS arm64 解析并运行；没有 Docker/Linux/客户 runner，因此不扩展为生产或客户环境结论。`git diff --check` 通过，未提交或推送 Git。方向反思：Python 3.12 运行时矩阵点已覆盖关键发布合同，仍需 Linux/客户架构验证后再考虑 hash lock。

### 第382阶段：Python 3.12 全后端业务与发布回归（2026-11-01）

- 按项目约定在 Python 3.12 隔离 venv 执行完整 `tests`：**2358 passed、17 skipped、1934 subtests passed，207.30 秒，1 个既有 Starlette/httpx 弃用提示**。
- 该回归覆盖指标/模型/规则、资料门禁、审批、授信、贷后、通知、租户隔离、证据摄取与发布门禁；17 个 skip 仍是显式要求真实 PostgreSQL、浏览器或外部依赖的场景，不计为通过，也没有用合成结果替代客户验收。
- 结果仅证明 Python 3.12 macOS arm64 的业务回归稳定；Docker、Linux、客户 OIDC/备份和正式发布仍未执行。`git diff --check` 通过，未提交或推送 Git。方向反思：依赖矩阵验证没有偏离业务主线，下一步应优先等待客户受控 runner 的真实 `mode=check`，而不是继续扩大本机合成测试。

### 第383阶段：空客户配置 preflight 缺口复核（2026-11-01）

- 在全新临时 evidence 目录执行 `scripts.customer_pilot_preflight --target pilot --strict`，退出码 **1**，报告 `status=blocked`、`release_authorized` 未置为通过；`runtime_config` 与 `database_config` 因未提供客户/目标环境配置失败，其余 `database_probe`、`oidc_metadata_probe`、`runtime_identity_probe`、`evidence_intake`、`trust_directory`、`release_readiness`、`deployment_identity`、`independent_review`、`docker_toolchain` 均明确 `not_run`。
- 该结果把“未配置”和“未执行”分开，没有生成或摄取任何 evidence；`git diff --check` 通过。方向反思：客户试点当前缺口仍可由 preflight 逐项定位，真实配置到位后再执行探针，不使用本机默认值填充客户结果。未提交或推送 Git。

### 第384阶段：客户 preflight 与适配器静态合同回归（2026-11-01）

- 执行 `test_customer_pilot_preflight.py`、OIDC setup 和 PostgreSQL backup setup 专项：**143 passed、1 skipped**。
- 覆盖生产身份锚定、迁移 head、数据库路由污染拒绝、OIDC/备份配置静态检查、签名信任、空配置阻断和外部探针默认不连接；跳过项是显式外部依赖场景，不计为通过。
- `git diff --check` 通过。方向反思：preflight 的实测缺口和单元合同一致，当前仍能安全地把客户输入缺失呈现为 blocked/not_run；不生成合成客户 evidence，未提交或推送 Git。

### 第385阶段：CI Python 3.12/3.14 runtime matrix（2026-11-01）

- 发现主质量工作流此前所有 Python job 都固定 3.12，而本机已验证 3.14 也可运行。新增 `python-runtime-matrix` job，使用 Python 3.12 与 3.14 分别执行依赖安装、`pip check`、运行时 `compileall` 和 readiness/客户证据/preflight/release gate 关键合同；不改变客户 OIDC/备份 workflow。
- 新增 workflow 契约测试并通过 YAML 解析：专项 **11 passed**。按矩阵实际命令在本机两个解释器分别执行关键测试：均为 **162 passed**（Python 3.14 用时 7.18 秒，Python 3.12 用时 7.59 秒）。
- 本机结果不能替代 GitHub Ubuntu runner、Docker 或客户受控环境；完整 3.12 回归已在第382阶段验证，3.14 关键发布合同已复核。`git diff --check` 通过，未提交或推送 Git。方向反思：把已验证的运行时差异纳入持续质量门禁，减少依赖漂移进入证据发布链的风险。

### 第386阶段：runtime matrix 变更边界审计（2026-11-01）

- 复核新增 job 只位于 `.github/workflows/platform-quality.yml`，客户证据、最终交付和 release resume workflow 仍固定 Python 3.12，`customer-evidence` / `customer-release` / `customer-final-delivery` environment、只读权限、备份授权和执行模式未改变。
- 平台 workflow、证据 workflow、发布选项契约及 YAML 解析专项：**27 passed**，四个 workflow 均可解析；`git diff --check` 通过。
- 方向反思：运行时矩阵扩大了主质量门禁的覆盖范围，但没有把客户真实执行切换到未批准的 Python 版本，也没有改变 OIDC/备份授权边界。未提交或推送 Git。

### 第387阶段：客户 workflow 执行前依赖健康门禁（2026-11-01）

- 在 `customer-evidence.yml`、`customer-release-resume.yml` 和 `customer-final-delivery.yml` 的运行时依赖安装后增加 `python -m pip check`，确保客户适配器、续办和最终交付验证不会在依赖树断裂时继续执行。
- 新增 workflow 顺序契约测试，并执行证据 CI、续办、最终交付和 workflow 合同专项：**146 passed，8.97 秒**；三个客户 workflow YAML 均可解析，检查位于安装之后、业务执行之前。
- 本阶段只增加依赖健康阻断，不改变 OIDC、备份授权、environment reviewers 或发布门禁逻辑；未运行远端 Actions/客户 runner，`git diff --check` 通过，未提交或推送 Git。方向反思：将依赖健康检查前移到真实客户入口，减少运行中才发现环境不完整的风险。

### 第388阶段：GitHub workflow 全量静态 QA（2026-11-01）

- 解析仓库当前 4 个 GitHub workflow YAML，全部通过；执行质量、证据、OIDC、备份、续办和最终交付相关契约专项：**187 passed，17.02 秒**。
- 复核新增依赖检查没有改变客户 workflow 的手动触发、environment、只读权限、OIDC/备份授权或发布门禁边界；本轮没有启动远端 Actions、Docker 或客户系统。
- `git diff --check` 通过。方向反思：主质量链与客户交付链的静态合同保持一致，下一步仍应把受控客户输入带入真实 workflow，而不是继续把静态 QA 扩展成客户验收。未提交或推送 Git。

### 第389阶段：本机隔离 PostgreSQL 只读 preflight 复核（2026-11-01）

- 第343阶段建立的本机 Unix socket PostgreSQL 仍可访问；使用 staging/oidc、`AUTO_CREATE_SCHEMA=false`、固定数据库身份锚点和 migration head 执行 `customer_pilot_preflight --probe-database --strict`。
- 只读结果：`runtime_config`、`database_config`、`database_probe` **passed**；`SELECT 1`、数据库身份和 migration head 探针通过。整体退出码为 **1**、状态 `incomplete`，因为 OIDC discovery、evidence intake、readiness、信任目录、部署身份、独立复核等材料未提供或未执行。
- 该结果严格标记为本机合成 preflight，不摄取为客户 evidence，不代表客户 PostgreSQL/OIDC 或正式发布通过；`git diff --check` 通过，未提交或推送 Git。方向反思：本机真实数据库链可作为部署前诊断，但发布门禁仍正确等待客户受控材料。

### 第390阶段：客户输入材料安全盘点（2026-11-01）

- 扫描工作区候选客户配置、OIDC/备份 JSON、证书私钥扩展和 evidence 目录：只发现 `docs/evidence-templates/` 下的 5 份公开模板，没有客户实例配置、私钥、客户 evidence 目录或发布交接目录。
- 当前进程没有 `CUSTOMER_*`、`EVIDENCE_*`、`OIDC_*`、`DATABASE_URL`、GitHub token 等客户执行变量；没有读取、移动或删除用户文件，`git diff --check` 通过。
- 方向反思：工作区没有可误执行的客户材料，符合“模板可读、凭据受控注入、客户证据不落本机”的边界；下一步必须由客户提供受控配置/runner，不能继续用模板推进真实验收。未提交或推送 Git。

### 第391阶段：客户受控接入 handoff 清单（2026-11-01）

- 新增 `docs/customer-evidence-handoff-checklist.md`，把当前外部缺口整理为客户可逐项交付的清单：批准 commit/environment、受控 runner、配置与信任目录、OIDC/备份依赖、独立空恢复目标、授权、复核和 execution receipt。
- 清单明确首次 `mode=check` 的可接受结果、`mode=execute` 的备份单独授权、attempt/commit/租户/批次复核和禁止交付的敏感材料；不包含任何客户值、凭据或合成通过证据。
- 方向反思：把“等待客户输入”转成可审计 handoff 入口，减少试点接入时的往返和误判；真实客户材料仍未提供，未提交或推送 Git。

### 第392阶段：客户适配器边界与敏感输出回归（2026-11-01）

- 执行 workspace smoke、OIDC 浏览器适配器、PostgreSQL backup adapter 及其 setup/schema 合同专项：**184 passed、8 skipped**。
- 覆盖 HTTPS/租户输入约束、OIDC 角色矩阵与失败状态、备份空目标和授权边界、敏感字段/原始响应不进入 evidence，以及 adapter 失败时不生成可上传部分材料；跳过项为显式外部浏览器或数据库依赖，不计为通过。
- 本轮未连接客户工作区、IdP、数据库或对象存储；`git diff --check` 通过，未提交或推送 Git。方向反思：适配器边界可在受控 runner 安全执行，但真实环境连通性和业务数据仍必须由客户授权验证。

### 第393阶段：主业务评级授信链回归（2026-11-01）

- 执行销售演示、API、决策、指标池/指标工厂、规则评估/规则发布包、模型配置/绑定/风险策略等主线专项：**225 passed、266 subtests passed，1 个既有 Starlette/httpx 弃用提示**，用时 45.28 秒。
- 复核证据发布和依赖 CI 改动没有破坏指标→模型→规则→审批/决策→授信主链；没有连接客户环境，也没有把演示或本机合成结果作为客户 evidence。
- `git diff --check` 需保持通过，未提交或推送 Git。方向反思：基础设施工作仍服务平台核心产品链，下一步继续围绕真实客户试点输入，而不是扩展脱离业务的测试面。

### 第394阶段：审批授信贷后运营链回归（2026-11-01）

- 执行审批会签、授信权限/额度、授信报告与校准、科创企业授信模型、贷后刷新、通知投递/租约、租户结果和决策任务专项：**96 passed、2 skipped、77 subtests passed，1 个既有 Starlette/httpx 弃用提示**，用时 10.59 秒。
- 复核评级结果到审批、额度/账期、贷后运营和通知链的核心行为保持稳定；跳过项是显式浏览器/外部依赖场景，不计为通过。
- 本轮未连接客户系统，`git diff --check` 通过，未提交或推送 Git。方向反思：证据与依赖工作仍未偏离可用授信产品主线，真实客户试点材料仍是发布链的唯一外部缺口。

### 第395阶段：工作区交付卫生审计（2026-11-01）

- 扫描项目目录（排除前端依赖/构建目录）未发现私钥、证书、原始 payload、runner summary、intake manifest、readiness 或容器/PG evidence 生成物；近期临时 Python 3.12 venv 位于 `/tmp`，不在项目树。
- Git 工作区仍包含历史用户改动与未跟踪材料（统计为 **124 modified/staged、355 untracked**），本阶段没有清理、移动、reset 或提交任何文件；`git diff --check` 通过。
- 方向反思：交付卫生边界保持安全，避免把本机运行产物误带入发布包；历史工作树仍按约束保留，客户真实材料也未被本机接管或伪造。未提交或推送 Git。

### 第396阶段：2026-11-02 每日发布前基线复核（2026-11-02）

- 在全新临时 evidence 目录运行 `pilot_readiness --strict`：退出码 **1**，`pilot_status=incomplete`，缺少 `postgres_schema`、`postgres_business`、`container_smoke`、`oidc_e2e`、`workspace_smoke`；未凭空填充客户证据。
- 无 GitHub workflow 上下文运行 `customer_evidence_ci`：退出码 **2**，`status=blocked`、`reason_code=manual_workflow_required`、`release_authorized=false`。
- readiness/客户 CI/preflight/dependency workflow 契约回归：**145 passed，10.16 秒**；`git diff --check` 通过。方向反思：跨日发布前基线保持一致，真实客户受控 runner 和证据仍未到位，未提交或推送 Git。

### 第397阶段：handoff 清单文档契约（2026-11-02）

- 新增 `tests/test_customer_evidence_handoff_checklist.py`，固定 handoff 清单必须包含批准 commit、配置/信任目录、`mode=check`/`mode=execute`、备份授权、execution receipt 和独立复核等交付项。
- 测试同时拒绝数据库 URL/私钥/密码赋值、PEM 内容和 evidence 输出目录进入清单；专项 **2 passed**，`git diff --check` 通过。
- 方向反思：客户接入说明现在有自动化防回归约束，仍不包含任何客户值或通过证据；未提交或推送 Git。

### 第398阶段：GitHub workflow 本机校验器可用性复核（2026-11-02）

- 检查本机工具链：`actionlint` 与 `yamllint` 均不可用，未安装新工具；使用现有 Ruby YAML parser 解析全部 4 个 workflow，结果 `yaml_parse=passed`。
- 这只证明 YAML 语法可解析，不替代 GitHub Actions 表达式/权限的远端执行；既有 workflow 契约测试仍是当前静态校验依据。`git diff --check` 通过，未提交或推送 Git。
- 方向反思：不为本机方便引入未经批准的工具或依赖，保持依赖边界稳定；客户 workflow 仍需在受控 GitHub runner 上完成最终验证。

### 第399阶段：Evidence 模板安全契约（2026-11-02）

- 审计 `docs/evidence-templates` 共 **17** 份 JSON 模板，并新增模板契约测试：全部可解析、没有 `evidence envelope` 顶层结构，不会被误当成已签名 evidence。
- 自动检查模板不包含 PEM 私钥、签名私钥赋值或带明文凭据的 PostgreSQL 连接串；专项 **2 passed**，`git diff --check` 通过。
- 模板中的示例状态、占位符和失败说明仍只用于 handoff，不代表客户执行事实；未提交或推送 Git。方向反思：模板可帮助客户准备材料，同时保持证据生成与模板填写的边界。

### 第400阶段：整体目标与交付方向审计（2026-11-02）

- **业务主链**：指标/模型/规则、资料门禁、审批会签、授信额度/账期、贷后和通知已有后端/前端实现，并以第393–394阶段的主线专项回归验证；方向未偏离供应商评级授信平台。
- **真实依赖**：Python 3.12/3.14 矩阵、`pip check`、npm audit、前端构建和 Compose/工作流契约已自动化；Docker daemon、Linux 客户 runner 和客户网络仍未在本机伪造。
- **OIDC/备份**：适配器、静态配置、空目标、授权和敏感输出边界已有合同测试；真实客户 IdP、PostgreSQL、对象存储、隔离恢复目标和 RTO/RPO 仍待客户批准执行。
- **证据发布/门禁**：envelope、签名信任、租户/批次/commit、execution receipt/chain、review、custody、reconcile 和 final delivery 已形成门禁链；空目录和无 workflow 上下文均保持 blocked/incomplete。
- **客户试点**：runbook、handoff 清单和模板契约已交付；当前没有客户配置、runner、凭据、trust directory 或真实 evidence，因此不能宣称 pilot/production ready。
- 审计结论：产品开发主线与交付基础设施一致，当前唯一决定性缺口是客户受控输入和授权窗口；下一阶段应优先接收并执行真实 `mode=check`，不继续无边界扩展本机合成测试。`git diff --check` 通过，未提交或推送 Git。

### 第401阶段：Production preflight 与 Docker 缺口复核（2026-11-02）

- 在没有客户材料的当前环境执行 `customer_pilot_preflight --target production --require-docker --strict`：退出码 **1**、状态 `blocked`；失败项为 `runtime_config`、`database_config`、`trust_directory`、`deployment_identity`、`independent_review` 和 `docker_toolchain`，未执行项为数据库/OIDC/evidence/readiness 探针。
- Docker 缺口被明确记录为 `未找到 docker 可执行文件`，`release_authorized` 未置为通过；没有使用本机 pilot 或 PostgreSQL 结果替代 production 证据。
- `git diff --check` 通过。方向反思：production 门禁的额外信任、部署身份、复核和容器条件仍然有效；下一步仍需客户受控 runner 和批准材料，未提交或推送 Git。

### 第402阶段：客户执行回执到最终验收本机 rehearsal（2026-11-02）

- 在用户确认“暂未准备客户材料，继续本机完善”后，重新执行客户 rehearsal fixture、双租户 rehearsal verification、execution chain/receipt、pilot acceptance、final acceptance 和 review receipt 专项：**84 passed，0.90 秒**。
- 验证回执生命周期、双租户 scope、失败/重试与 superseded attempt、签名/哈希、独立复核和最终验收条件仍然闭合；所有输入均为合成夹具，未产生客户 evidence 或发布授权。
- 方向反思：在外部输入仍缺失时继续加强本机交付链是安全且有价值的，但真实客户 `mode=check` 仍未执行；`git diff --check` 通过，未提交或推送 Git。

### 第403阶段：公开模板误执行阻断复核（2026-11-02）

- 对 `docs/evidence-templates/customer-evidence-runner-config-v1.json` 执行只读 `customer_evidence_runner --check-config`：退出码 **2**，`status=blocked`，失败项包括租户/批次/执行 ID、commit/deployment identity、签名材料、trust directory、OIDC/workspace/backup 依赖；`release_authorized=false`、`adapters_executed=false`。
- 未生成 `customer-evidence-run/`，未执行适配器或连接外部环境；`git diff --check` 通过。方向反思：公开模板不能被误用为客户配置，真实值仍只能从受控客户渠道注入；未提交或推送 Git。

### 第404阶段：模板执行校验器拒绝占位值（2026-11-02）

- 扩展 `tests/test_evidence_templates_contract.py`，直接调用生产 `validate_config` 校验 runner 模板，确认占位租户、批次、执行 ID、commit、部署身份和 adapter 路径会被拒绝；模板安全专项现为 **3 passed**。
- 该测试与 CLI `--check-config` 形成双层防护：文件层不含敏感材料，执行层不接受未替换占位值；`git diff --check` 通过，未提交或推送 Git。

### 第405阶段：模板安全契约接入 runtime matrix（2026-11-02）

- 将 `tests/test_evidence_templates_contract.py` 加入 Python 3.12/3.14 runtime matrix，使每次主质量 CI 都同时验证模板 JSON、敏感材料隔离和 `validate_config` 拒绝占位值。
- 更新 workflow 契约断言并通过 YAML/依赖 workflow 专项；未改变客户 workflow、适配器执行或发布授权逻辑。`git diff --check` 通过，未提交或推送 Git。

### 第407阶段：交付文档导航收口（2026-11-02）

- 在 README 顶部交付入口增加依赖可重复性基线、Customer Evidence handoff 清单和客户试点发布手册链接，降低客户/运维人员从代码目录寻找受控接入说明的成本。
- 仅增加文档导航，不改变运行逻辑、workflow、证据 schema 或发布门禁；`git diff --check` 通过，未提交或推送 Git。方向反思：把本阶段形成的材料接入项目首屏，保证“可验证、可交付、可解释”与产品主线一致。

### 第408阶段：Python 3.14 全后端回归（2026-11-02）

- 按项目约定在 Python 3.14 开发环境执行完整 `tests`：**2365 passed、17 skipped、1934 subtests passed，201.52 秒**，仅有 1 个既有 Starlette/httpx 弃用提示。
- 新增 handoff、evidence template 和 workflow 相关测试已纳入全量回归；显式 PostgreSQL、浏览器和其他外部依赖场景仍按 opt-in 规则跳过，不被计为通过。
- `git diff --check` 通过。结果只代表本机开发环境，未连接客户系统、未生成客户 evidence，未提交或推送 Git。方向反思：当前工作树全量回归稳定，后续本机改动应保持小范围并优先等待真实客户输入。

### 第409阶段：生产默认启动 fail-closed 复核（2026-11-02）

- 清除 `APP_ENV`、`AUTH_MODE`、`AUTO_CREATE_SCHEMA`、OIDC 和数据库配置后导入 `backend.main`，进程以退出码 **1** 拒绝启动，错误为“OIDC 模式必须配置 issuer 和 JWKS URL”。
- 没有回退到 dev token、SQLite 或自动建表；`git diff --check` 通过。该结果只验证本机生产安全默认，不代表客户部署可用或 OIDC 已验收，未提交或推送 Git。

### 第410阶段：Python 3.12 全量跨版本对照回归（2026-11-02）

- 在隔离 Python 3.12 环境执行完整 `tests`：**2365 passed、17 skipped、1934 subtests passed，194.96 秒**，仅有 1 个既有 Starlette/httpx 弃用提示；与第408阶段 Python 3.14 的 2365 passed 结果一致。
- 新增模板安全、handoff 和 workflow 契约在两个解释器全量回归中均通过；显式外部依赖仍保持 opt-in，不被本机结果替代。
- `git diff --check` 通过，未连接客户系统、未生成客户 evidence，未提交或推送 Git。方向反思：当前代码在两个受支持 Python 运行时保持一致，下一步仍应优先等待客户受控输入而非继续扩大本机矩阵。

### 第406阶段：runtime matrix 含模板契约实跑（2026-11-02）

- 按主质量 workflow 最新命令在 Python 3.14 与 3.12 本机环境分别执行 `pip check` 和 readiness、客户证据 CI、客户 preflight、pilot gate、evidence template 专项：两套均 **165 passed**（分别 7.38 秒、7.22 秒），依赖检查均输出 `No broken requirements found`。
- 本机实跑确认模板契约已进入两个运行时矩阵；仍不代表 GitHub Ubuntu、Docker 或客户 runner 通过。`git diff --check` 通过，未提交或推送 Git。方向反思：新增安全检查已被持续质量链实际覆盖，没有改变客户真实执行边界。

### 第411阶段：本机 PostgreSQL preflight 哈希边界修复（2026-11-02）

- 新增 `scripts/local_postgres_preflight.py` 的哈希回归：包装器追加的 `execution_scope` 与 `customer_evidence` 先进入报告，再计算 `report_hash`，避免下游 preflight verifier 将合法本机报告误判为篡改。
- 重新生成本机隔离 PostgreSQL 只读报告并用 `verify_preflight_report` 复核通过；篡改本机范围字段会失败。报告仍明确 `customer_evidence=false`，客户材料缺失时保持 `incomplete`，不转成 pilot/production 证据。
- 新增专项 3 passed，Python 编译和 `git diff --check` 通过；未连接客户 IdP、备份、对象存储或客户 runner，未提交或推送 Git。方向反思：修复增强了真实证据摄取前的完整性边界，主线仍应优先接收客户受控 `mode=check` 输入，而不是把本机报告升级为外部验收。

### 第412阶段：发布 bundle 拒绝本机诊断报告（2026-11-02）

- `verify_release_bundle` 现在显式拒绝带有 `customer_evidence=false` 的 preflight，即使调用方修改状态并重新计算哈希，也不能把本机 `local-postgresql-read-only` 诊断接入发布 bundle。
- 新增回归测试覆盖本机标记、ready 状态和重新计算哈希的组合，发布门禁仍保持 blocked；相关专项 **38 passed**，未连接客户环境。
- 方向反思：把“本机演练不等于客户证据”从文档约定提升为最终发布门禁约束，减少误操作风险；真实 OIDC、备份恢复和客户 runner 仍需受控输入，未提交或推送 Git。

### 第413阶段：运营发布投影拒绝本机诊断报告（2026-11-02）

- `backend.release_readiness` 的 preflight projection 同步识别 `customer_evidence=false`，将本机诊断标记为 `invalid`，并保留可解释失败原因；Operations/发布链不会把它展示为可用外部验收状态。
- 新增 API 投影回归并与 release bundle 门禁联合执行：**71 passed**（含既有 Starlette/httpx 弃用提示）。未连接客户 IdP、备份或 runner，未提交或推送 Git。
- 方向反思：最终发布门禁和运营读模型现在共享同一“本机演练不可升级”边界，避免页面显示与离线发布检查不一致；下一步继续围绕客户受控输入和真实 `mode=check`，不伪造外部通过。

### 第414阶段：发布对账拒绝本机诊断报告（2026-11-02）

- `reconcile_release_evidence` 补齐同一边界：preflight 带 `customer_evidence=false` 时，最终发布对账明确阻断，即使状态和哈希被重新计算，也不能完成交付闭环。
- 发布 bundle、运营投影和最终对账三条路径现已统一拒绝本机诊断；联合专项 **87 passed**，未连接客户环境，未提交或推送 Git。
- 方向反思：证据驱动发布的“本机演练不可升级”约束已经覆盖主要离线、运营和交付复核入口；下一步仍应优先接入客户受控 OIDC/备份 `mode=check`，不继续伪造外部事实。

### 第415阶段：运营界面标注本机诊断来源（2026-11-02）

- OperationsCenter 的 release chain 增加“证据来源”字段；当 preflight 为 `customer_evidence=false` 时明确显示“本机诊断 · 非客户证据”，并保留旧 API 缺省字段兼容。
- 新增前端回归测试，前端类型检查与 **49 个测试文件、196 个测试**通过；后端/发布门禁仍保持阻断边界。未连接客户环境，未提交或推送 Git。
- 方向反思：后端门禁与运营界面现在共同解释本机演练边界，减少试点人员误读；下一步仍以客户受控 OIDC/备份输入为主线。

### 第416阶段：统一本机证据边界判断（2026-11-02）

- 新增共享 `non_customer_evidence_reason` 领域函数，发布 bundle、运营投影和最终对账统一调用，避免三条路径对 `customer_evidence=false` 的判断再次漂移。
- 复跑联合专项 **87 passed**，Python 编译和 `git diff --check` 通过；未连接客户环境，未提交或推送 Git。
- 方向反思：把证据来源约束收敛到单一判断点，提升发布门禁可维护性；真实客户 OIDC/备份验收仍是外部输入，不用本机合成结果替代。

### 第417阶段：客户复核交接入口复用证据边界（2026-11-02）

- `customer_review_handoff` 现在复用共享判断，拒绝把 `customer_evidence=false` 的本机 preflight 冻结为独立复核材料；交接失败保持 `release_authorized=false`。
- 全部直接消费 preflight 的发布入口已完成检索：bundle、运营投影、最终对账和复核交接统一使用同一边界函数；未连接客户环境，未提交或推送 Git。
- 方向反思：证据边界覆盖了发布前、发布中和复核交接阶段，减少绕过门禁的路径；下一步仍需客户受控 runner 的真实 OIDC/备份 `mode=check`。

### 第418阶段：复核准备与 resume 入口复用证据边界（2026-11-02）

- `ready_for_independent_review` 和 `resume_customer_release` 同步复用共享判断；本机诊断不能被识别为“仅待独立复核”或继续进入 resume 发布链。
- 静态覆盖显示所有直接消费 preflight 的入口均已检查共享边界；相关交付专项保持 **117 passed**，未连接客户环境，未提交或推送 Git。
- 方向反思：从生成、复核准备、交接、resume 到最终对账的 preflight 生命周期已统一；下一步应把精力转向客户授权窗口，而不是继续扩展本机模拟。

### 第419阶段：客户证据 CI 明确 check/execute 摘要（2026-11-02）

- `customer_evidence_ci` 的结果新增稳定顶层字段 `mode` 与 `adapters_executed`：check 模式明确不执行适配器且不可上传，execute 模式只有完成并重新验证全部证据时才标记已执行/可上传。
- 该摘要不改变 `release_authorized=false`，也不替代来源 workflow 成功、客户批准或发布门禁；客户/运营脚本可直接消费而无需推断嵌套诊断。
- CI 适配器专项回归通过，未连接客户 IdP/备份环境，未提交或推送 Git。方向反思：提升试点操作可解释性，同时保持真实依赖和授权边界。
- CLI 配置/IO 失败输出也固定 `mode`（若可识别）和 `adapters_executed=false`，避免失败路径缺字段导致工作流误判；客户证据 CI 专项本轮 **65 passed**。

### 第420阶段：候选接收请求明确非执行状态（2026-11-02）

- `--upload-request` 输出现在固定 `mode=upload-request`、`adapters_executed=false`、`safe_for_upload=false`，明确它只是等待来源 workflow 成功后的候选接收请求，不是已执行证据或发布授权。
- 更新客户试点手册并补充 CLI 契约测试；客户证据 CI 专项保持通过，未连接客户环境，未提交或推送 Git。方向反思：check、execute、失败和候选接收四种状态均可直接区分，降低试点操作误判。

### 第421阶段：CI 异常保留执行事实与未知状态（2026-11-02）

- 修正第419阶段失败摘要中的过度断言：execute 异常可能发生在适配器或恢复操作之后，不能固定声称 adapters_executed=false。未取得返回摘要时输出 null；check/upload-request 当前调用不执行适配器，仍输出 false。已取得结果而写 GitHub output 失败时保留已知执行状态。
- 新增 CIError、IO 异常、check/execute 区分和执行后输出写入失败回归。第420阶段候选请求契约也完成实跑；CI、OIDC CI、PostgreSQL backup CI 联合 95 passed（11.57 秒）。
- 手册解释 null 不代表未执行，需先核对受控日志和恢复目标，不据此自动重试；所有异常仍 blocked、safe_for_upload=false、release_authorized=false。此前第419阶段固定 false 的说明由本条更正。
- 整体回顾：近期变更收敛在发布链可解释性和恢复执行事实，未增加业务模型、未证明客户真实依赖通过。客户配置尚缺，后续应优先客户受控 check/execute 及核心评级授信业务验收，避免继续把同一局部防护拆为重复阶段。未提交或推送 Git。

### 第422阶段：受信签名本机诊断的复核交接实测（2026-11-02）

- 为 pilot/production 两种目标增加真实签名的合成材料测试：从完整、仅待独立复核的准备报告出发，标记 customer_evidence=false 后重新计算哈希并使用夹具受信密钥签名。
- 先调用生产 verifier 证明哈希/签名/租户/批次均有效，再确认 ready_for_independent_review 返回 false，prepare_handoff 以 handoff_preflight_not_customer_evidence 拒绝，且不产生交接目录或遗留临时快照。防止测试因其他无效条件阻断而掩盖来源规则失效。
- 复核交接、preflight、resume 联合 121 passed（2.29秒）。既有合法交接用例同时通过；无客户网络请求、无真实客户密钥或材料，未提交或推送 Git。
- 方向回顾：此轮补足第417/418阶段未直接覆盖的新行为，不再将相同来源判断拆分新增入口。后续应优先实际客户配置接入与业务端到端验收；本机签名夹具只证明软件合同，不能证明客户批准或依赖验收。

### 第423阶段：适配器超时后进程清理与备份阻断实测（2026-11-02）

- 扩展真实合成子进程测试，同时覆盖父进程正常退出但后台子进程残留、父进程超时两种路径；读取 child-started 标记确认后代已启动，等待超过其预定写入时间后验证无迟到写入。
- 在同一 runner 配置中加入 backup：OIDC 失败后 workspace/backup 都列入 not_run，输出目录只有 runner-summary.json。分别保留 adapter_processes_remain / adapter_timeout 原因码，现有运行逻辑无需修改。
- runner 专项 46 passed（8.74秒），git diff --check 通过。测试仅操作本机 POSIX 同进程组子进程及临时文件，未接触客户系统、未执行真实数据库恢复，未提交或推送 Git。
- 方向反思：失败清理验证服务客户现场恢复排障。杀死本机进程组不证明远端事务已回滚，也不覆盖主动脱离进程组的外部工具；失败后仍需受控核对目标状态，不能自动重试恢复。客户受控配置和批准窗口仍是实际试点验收缺口。

### 第424阶段：无结构化备份失败文件时的恢复重试指引（2026-11-02）

- 发现通用 timeout/nonzero/cleanup 失败提示可能只要求换编号重试，但备份恢复已发生副作用时可能根本没有生成失败 payload。runner 对 backup 的所有失败现在统一追加目标状态核对、保留失败目标/归档、客户确认授权和新空目标要求，不清空或复用旧目标。
- 增加三种无 payload 失败回归，验证 action 写入实际 runner-summary、原因码保留、前序通过结果不封套化、发布状态仍 blocked/release_authorized=false。runner/CI 联合119 passed（16.63秒），编译及 diff 检查通过。
- 方向反思：改进客户现场异常恢复的可操作性，不把进程终止当作数据库回滚证明；无真实客户恢复、无外部授权或发布。未提交或推送 Git。

### 第425阶段：本机 PostgreSQL 预检尝试留存（2026-11-02）

- 修复 local_postgres_preflight 输出覆盖旧报告：已有文件/符号链接在探针前拒绝，写入以O_EXCL排他创建应对探针期间输出被占用，新文件POSIX权限0600。严格模式仍保留未完成报告，冲突不改写原尝试。
- LOCAL_PG_PORT 非数字时交由argparse报参数错误并退出2，不再在参数解析前抛ValueError traceback。
- 新增已有普通文件/符号链接、并发占位、strict未完成留存与权限、非法端口测试；本机包装器及客户preflight联合55 passed（0.72秒），diff检查通过。
- 方向反思：本机真实依赖排障报告须可追溯，不能因重试抹掉上次结果；本轮不增加客户证据类型，不连接客户系统、不改业务数据库，未提交或推送Git。

### 第426阶段：全量回归基线与后续方向收敛（2026-11-02）

- 用户确认客户受控接入材料暂未准备，继续本机完善；此前授权的本机隔离 PostgreSQL 方案继续有效。客户 OIDC、备份恢复与独立复核均不能用本机结果替代。
- 清除继承的 DATABASE_URL，以 development/dev、AUTO_CREATE_SCHEMA=false 执行后端全量测试：2387 passed、17 skipped、1934 subtests passed，耗时224.49秒。存在1条 Starlette TestClient/httpx 弃用警告；本轮未更换依赖。跳过项不算验收通过，本轮未重新执行显式启用的真实 PostgreSQL 专项。
- 前端类型检查、49个测试文件/196项测试、生产构建全部通过；pip check 无依赖冲突。pip缓存目录不可写提示不影响依赖检查结果。
- 整体反思：近期发布证据边界和失败恢复已获得充分局部覆盖，不应继续将同类小防护拆成大量阶段。下一阶段优先审视并完善“指标/权重与评分卡配置 → 企业评级 → 授信额度/账期 → 结果解释”的现有业务闭环，结合本机隔离数据库进行验收；客户材料具备后再恢复真实受控接入验收。
- 本轮保存上下文与回归结果，未连接客户系统，未提交或推送 Git；代码回归通过不等于生产发布或客户验收通过。

### 第427阶段：恢复探针纳入真实 PostgreSQL 必验闭环（2026-11-02～2026-11-03）

- 重新检查真实依赖验收覆盖，发现恢复探针的应用路由比较测试仅存在于 SQLite 测试类，原 PostgreSQL 全套不会收集该项；原测试还会替换数据库健康信息。将此测试移入共享业务场景，PostgreSQL 路径不替换 runtime，断言实际迁移 head 与采集基线一致；SQLite 继续使用明确的 runtime 夹具。
- postgres_business_evidence 将该场景列为必验项；现有共享场景清单检查和缺项阻断参数测试随之覆盖。缺少该项的旧执行报告不再满足当前清单，不修改旧报告来补造执行事实。
- 新建私有集群 /private/tmp/fengkong-phase427.Nw4P8Uze，仅 Unix socket、无 TCP。最初三库执行142 passed、534 subtests passed；只读结构检查为20261027_0125、ORM差异0。新增探针单项另获1 passed、101 subtests passed。上轮等待创建v2三库的工具句柄在跨轮后失效，已通过实际数据库列表、空库结构和活动连接重新确认状态，再开始新执行，无盲目重复恢复。
- 使用全新 platform_local_v2/platform_restore_v2/platform_migration_v2 完成迁移及完整验收：143 passed、635 subtests passed，90.07秒，无失败/跳过/未执行/收集错误。business-execution-v2.json 经独立 execution_error 校验返回None，SHA-256为8a50503f1808b303dc1ead2bb245310a29e464136d7cbf55b0c4d194b7be676f；与原business-execution.json均保留在该私有目录。原新项未被收集的单项命令曾退出4，修正共享场景位置后成功执行，不记为通过。
- SQLite业务与执行证据回归71 passed、635 subtests passed；试点readiness/发布门禁/最终验收相关回归63 passed。Python编译与diff检查通过；测试仍有既有Starlette/httpx弃用提示。验收结束已停止本轮集群，保留数据库和结果文件，无提交或推送Git。
- 更新本机验收说明：新探针测试使用进程内TestClient调用实际路由，覆盖同库采集/比较、资料下载和真实迁移状态，不等于HTTP/TLS/OIDC验收，也不等于跨实例恢复比较。独立dump/restore场景实际覆盖恢复库中的评级/授信/资料读取及恢复后用信、回款、新决策审批。客户物理实例映射、真实身份和客户独立批准仍未验收。
- 整体回顾：此轮将现有业务恢复工具接入真实依赖门禁，提升客户试点可用性和证据覆盖，未增加重复的来源防护入口。后续优先让现有恢复探针覆盖独立恢复库的源基线比较，并审视业务端评级/额度/账期解释体验；客户材料尚缺，不以本机合成执行替代客户接入。

### 第428阶段：源基线与独立恢复库业务指纹比较（2026-11-03）

- 扩展既有真实dump/restore必验场景：备份前用源库应用路由执行restored_business_probe capture，取得审批、评级、授信、决策及资料指纹和基线hash；数据库和对象恢复后，在连接独立恢复库的新解释器执行verify，核对完整源基线，再继续原有用信、回款和新决策审批。两端均使用实际数据库运行信息，不替换迁移状态。
- 新增测试传输桥仅将探针GET接入TestClient，实际应用路由、数据库、鉴权和资料读取仍执行。原对象缺失/损坏的负向场景、恢复目标必须为空、源库不受恢复写入影响的检查继续保留。源端采集产生的下载审计包含在备份快照内。
- 在既有私有集群新建platform_phase428/platform_restore428/platform_migration428三库并迁移至20261027_0125，保留第427阶段数据库和证据。完整143 passed、635 subtests passed（89.96秒），无失败/跳过/未执行；独立execution_error校验None。结果保存在/private/tmp/fengkong-phase427.Nw4P8Uze/business-execution-428.json。摘要仅记录固定场景/状态/计数，本轮与上轮全绿计数一致，文件hash也一致，不能据此推断测试代码或部署版本一致。
- 恢复探针与执行证据专项130 passed（1.86秒），编译及diff检查通过；既有Starlette/httpx弃用提示仍在。完成后已停止本轮集群，所有数据库与执行结果保留；未提交或推送Git。
- 整体回顾：补齐第427阶段指出的跨恢复库内容比较缺口，服务真实依赖验收和客户恢复可用性，不新增发布证据类型。测试为本机合成数据、TestClient进程内传输，不能证明客户TLS/OIDC、远程物理实例映射或客户审批；探针仍固定database_identity_verified=false、release_authorized=false。后续应继续推动核心配置与评级授信结果解释的试点体验，以及客户材料具备后的受控远程验收。

### 第429阶段：统一决策摘要与试点业务解释（2026-11-03）

- 检查客户试点结果阅读流程，发现单笔摘要将缺失额度/账期渲染为0、缺失准入结论落为人工复核，与批次证据展示不一致。新增共享DecisionOutcomeSummary供单笔决策与批次冻结详情使用，不改后端决策、审批或执行证据。
- 摘要区分真实0、未记录和记录异常；数字字符串、布尔值、负值、NaN/Infinity不作为合法结果显示，账期还要求整数。额度使用完整人民币金额，避免compact缩写丢失阅读精度。删除未经模型证据支持的固定“100分制”标签。
- 补充准入通过/拒绝/人工复核的下一步含义，以及复核标记、监控频率；明确准入通过不代表授信获批、拒绝结果中的建议数值不构成可用授信、账期不同于授信有效期。未知复核标记不推断无需复核，未记录准入不推断任何结论。保留既有输入质量、规则求值、冻结资产和完整Trace入口。
- 新增9项结果解释测试，覆盖零值拒绝、单笔/批次缺失、异常数字、明确人工复核标记与金额精度；与批次详情专项11 passed。前端类型检查、全量50文件205测试及生产构建通过，diff检查通过。
- 用当前组件和项目CSS生成合成预览，在本机Chrome检查1280px/390px无横向溢出并人工查看窄屏截图；发现双列金额小数换行后，520px以下改为单列，复查金额完整。预览为组件合成渲染，不是客户完整页面或业务端到端验收。HTML/截图及临时QA脚本保留于/private/tmp/fengkong-outcome-*，不进入发布证据。
- 整体回顾：本轮解决试点使用者可能误读建议值和历史缺失的问题，把近期真实依赖验收成果衔接到业务可解释性；并未声称新增模型能力或客户已验收。客户受控配置仍缺，真实OIDC/远程备份与独立批准继续待接入；未提交或推送Git。

### 第430阶段：单笔与批次决策的冻结解释面板（2026-11-03）

- 检查现有决策响应，评分卡逐指标执行、主要扣分和风险贷策前后变化已存储，但单笔/批次界面仍需展开完整JSON才能复核。新增共享DecisionExplanationPanel接入两处，直接展示本次模型版本和存储解释，不请求当前模型、不重算历史结果。
- 评分卡明细显示原始/归一化/刻度分、刻度方向、缺失数、指标版本、字段路径、实际输入、命中分箱、分箱分、权重及记录贡献值。明确离散枚举、区间与缺失分箱的用途，以及刻度分不等于违约概率、贡献值不能直接相加推导最终额度或评级。零值如实显示，异常分值不显示NaN。
- 主要扣分保留历史文本和结构化原因/证据，区分空列表与未记录；无评分卡明细或贷策对比不推断无风险/未命中。复用既有RiskPolicyResult展示冻结规则版本、动作和贷策调整前后结果，金额改为保留两位小数，防止额度分位被四舍五入隐藏。既有逐规则求值与完整Trace继续保留。
- 新增4项解释面板测试覆盖历史缺失、逐指标版本/分箱/原样贡献值、零值、异常分值、历史扣分、冻结贷策及金额精度；前端全量51文件209测试通过，类型检查和生产构建通过，diff检查通过。本轮未修改后端/数据库，未重复执行无关数据库验收。
- 本机Chrome合成组件预览在1280px/390px验证无页面横向溢出，窄屏指标表可聚焦并在内部横向滚动，人工查看窄屏截图后增加可见滚动提示；最终版本复查通过。文件/private/tmp/fengkong-explanation-qa.html、fengkong-explanation-1280.png、fengkong-explanation-390.png仅用于本机视觉QA，不代表完整客户端操作或客户验收。
- 整体回顾：本轮将已存储执行证据转化为客户可读复核路径，围绕前端指标权重配置到评级/额度解释的主线推进，没有新增平行发布门禁。完整客户OIDC/远程备份/批准仍未获得材料，不以组件或本机测试替代。后续应验证真实评分卡决策返回字段与该面板的联动及完整页面操作；未提交或推送Git。

### 第431阶段：修复固定模型的评分卡依赖漂移并验证解释联动（2026-11-03）

- 扩展实际API合成治理链验证，复现重要问题：模型已批准绑定旧评分卡，但评分卡发布新版本后，正常运行时会按活动目录替换该依赖；历史决策查询仍保持旧解释，而同一固定模型的新批次执行改用新评分卡。问题位于resolve_model和resolve_config_graph对评分卡依赖的解析，不是前端字段缺失。
- 统一通过_resolve_bound_scorecard解析模型明确绑定的版本，核对资产ID和配置哈希；解析仍先执行当前租户授权和目录停用检查。无版本、错误身份/哈希或无效配置均阻断，不回退至活动评分卡。模型配置中的依赖不能仅因新版评分卡发布而变化；启用新版需重新绑定与模型治理。新增docs/frozen-scorecard-runtime.md记录规则。
- 只读租户输入口径/消费者预览允许假设性替换候选，使用局部_CandidateRuntimeResolver保留此能力；候选目录先检查真实授权依赖，再在内存替换已验证草稿。正式运行时不接受该例外。完整回归曾发现配置非法错误分类被绑定错误抢先覆盖，已调整为先验证解析后的定义，保留SCORECARD_CONFIG_INVALID，再检查绑定身份/哈希。
- 扩展评分卡完整治理测试：发布新版不同分箱分值的评分卡后，核对历史查询、批次幂等复用和批次新执行的评分卡明细/主要扣分/贷策记录及结果哈希；另测候选配置依赖不漂移、错误ID/哈希和目录停用阻断。新增批次测试最初错误预期201，改正为实际既有202合同；候选依赖测试补齐真实种子管线后通过，未修改生产接口状态码或跳过依赖。
- 最终完整后端回归2389 passed、17 skipped、1936 subtests passed（217.80秒），进程退出0；配置验证/模型绑定/租户运行时专项43 passed、93 subtests passed。跳过项不算通过，本轮未执行显式启用的PostgreSQL全套或客户环境验收。既有Starlette/httpx弃用提示仍存在；Python编译和diff检查通过。
- 使用合成治理链实际API响应（不是手写前端fixture），渲染单笔摘要/解释与批次证据组件，确认实际“股东变更/无变更”冻结字段可读，无undefined/NaN/object字符串；本机Chrome在1280px/390px验证两处解释面板及无页面横向溢出，人工查看窄屏截图。文件/private/tmp/fengkong-431-api.json（0600）、fengkong-431-ui.html及fengkong-431-ui-*.png仅本机QA；API由隔离SQLite/TestClient执行，浏览器为静态组件桥接，不声称完整在线浏览器流程。
- 整体回顾：从业务解释联动发现并修复实际治理依赖漂移，直接支持固定版本、审批证据一致性和试点可用性；未新增平行发布门禁，不篡改已有决策或证据。本轮无数据库迁移、无客户OIDC/远程备份/独立批准材料，未提交或推送Git。后续优先将这一版本约束纳入真实PostgreSQL评分卡业务验收，并继续完整页面操作验证。


### 第432阶段：评分卡完整治理纳入真实 PostgreSQL 验收并修复兼容问题（2026-11-04）

- 用户确认客户受控接入材料暂未准备，继续本机完善；本机隔离 PostgreSQL 授权继续有效。新增必验项 test_postgres_scorecard_pins_keep_frozen_single_and_batch_explanations，复用完整评分卡验证复核、绑定模型发布、企业输入补件、单笔决策、新版评分卡发布及新旧批次解释场景；断言始终使用原 PostgreSQL 引擎，不运行共享类的 SQLite 初始化。执行证据门禁拒绝缺失该场景的报告。
- 真实执行发现并修复三项业务兼容问题：评分卡验证复核原将 UTC 时间去掉时区，PostgreSQL 按会话时区解释后导致复核哈希变化，现按带时区 UTC 写入；批次每日配额原以 date 与字符串比较导致 PostgreSQL 创建任务失败，现按 UTC 当日半开时间范围查询；批次成功项证据原未将读回的带时区时间归一至 UTC，导致同一时刻误报完整性失败，现规范化后核验。验收库实际会话时区为 Asia/Shanghai。
- 开发/测试重置还暴露评分卡定义、验证运行、模型变更间的外键依赖及比较运行引用问题：先删除比较例外与运行，再在重置事务内解除 nullable 验证运行引用，按依赖顺序删除验证、定义和变更。未关闭外键约束，未修改正常业务删除规则。共享场景企业标识改为每次唯一，统一信用代码使用大写合法字符；补充导入预检与复核完整性断言。中途小写信用代码夹具失败已修正，不记为产品通过。
- 首次全套 business-execution-432.json 为失败记录（1 failed、6 passed、138 errors，多数为重置外键错误级联），原样保留。后续定向诊断还分别复现日期类型错误及批次证据409；修复后单项真实 PostgreSQL 通过。完整重试使用全新 platform_phase432_v2/platform_restore432_v2/platform_migration432_v2，未复用失败尝试的恢复/迁移库。
- 最终 PostgreSQL 完整验收144 passed、635 subtests passed，94.93秒、退出0，无失败/跳过/未执行/收集错误。私有目录 /private/tmp/fengkong-phase427.Nw4P8Uze/business-execution-432-v2.json 经独立 execution_error 返回 None，SHA-256 cfc5506c602bc3196d390f055752505db5c662d913912f85cc4b5fd21a928d6d。真实迁移结构只读检查为20261027_0125、ORM差异0。报告仅记录固定测试名与状态，不是代码版本或客户来源证明。
- 最终后端全量2392 passed、17 skipped、1942 subtests passed（220.83秒），退出0；17项跳过不计通过。新增UTC日界起点包含/终点排除测试，以及等价时区证据通过、时间实际改变仍拒绝测试。Python编译与diff检查通过，既有Starlette/httpx弃用提示仍存在；本轮无前端修改，未重复前端回归。完整日志保留于 /private/tmp/fengkong-phase432-backend.log 与 /private/tmp/fengkong-phase432-postgres-v2.log。
- 更新本机验收和固定评分卡说明；验收结束已停止本轮私有集群，数据库及成功/失败报告全部保留。整体反思：本轮从配置、治理到批量解释的实际业务链发现真实数据库缺陷，直接改善可用性，未扩展平行门禁。下一阶段优先完整页面操作验证与现有业务流程易用性；客户OIDC、远程备份、物理实例身份及独立批准仍待材料，不以本机TestClient/合成样本替代客户验收。未提交或推送Git。


### 第433阶段：真实浏览器决策操作与幂等状态修复（2026-11-04）

- 上轮属于有效进展：真实 PostgreSQL 完整业务验收完成并发现修复生产兼容问题；本轮按后续方向转向完整页面实际操作，没有重复扩展发布证据入口。通过受约束 bootstrap_sales_demo 在 /private/tmp/fengkong-phase433.zwe5Uf1G/platform-demo.db 建立独立合成演示库，初始化验证 passed；启动本机8433 API、5433前端，浏览器通过同源代理访问实际API，无TestClient或手写响应替代。
- 浏览器复现：同请求原样重试实际返回 idempotent=true，但界面随后GET查询覆盖该字段，错误标成首次执行；更换客商继续用原ID触发正常409，旧结果仍显示且缺少便捷的新请求入口。保留后端幂等合同，前端补充查询时保留本次POST的幂等标记；独立历史查询明确标为历史查询，不推断是首次或重放。
- 新增生成新 request_id 按钮，包含随机UUID防止同秒重复，保留客商、输入、资产及修正来源，只清除先前预检、不执行决策。结果关联提交时的请求快照；修改表单后明确提示仍显示原冻结结果，历史查询注明不按当前表单重算。结果区授信操作明确针对展示中的决策与客商，查询、执行和授信入口增加互斥禁用，避免同时变更目标。历史查询成功通知注明未重新执行。
- 最终本机Chrome真实交互验证通过：单笔预检与执行、原样幂等重试及相同证据哈希、修改客商后旧结果提示、生成新ID保留载荷且无写请求、新客商独立执行、历史查询、查询处理中执行/新ID/授信入口禁用、从历史结果发起申请且来源为展示的原请求而非当前表单新请求、批量创建/执行与成功项证据读取。pageerror为0。等待中的查询仅通过路由延迟再放行真实请求，不伪造响应；本轮没有批准授信、执行客户接入或声称客户验收。
- 1440px/390px结果与批次证据页面无页面横向溢出；人工检查窄屏视口截图，长请求号正常换行。早期测试因可访问名称包含空格/选项、未等待明确查询响应而失败，调整定位与等待后通过；另在拒绝结果上查找不存在的授信按钮导致测试等待失败，改在明确可申请的历史结果上检查。全页截图有重复固定元素，不作为最终视觉凭证，改用滚动到结果区域的视口截图。脚本与截图保留于本轮私有目录的 verify.cjs、history-viewport-*.png、batch-viewport-*.png，仅本机QA。
- 最终前端51文件209测试通过，类型检查及生产构建通过，diff检查通过；本轮未修改后端或结构，不重复数据库全套。测试/构建日志为本轮目录 frontend-tests-final.log、frontend-build-final.log。新增 docs/decision-sandbox-workflow.md 解释操作顺序、幂等用途、冻结结果与授信关联。
- 整体反思：本轮围绕评级/额度决策到审批的实际用户操作修复可复现误导，直接改善试点可用性。尚未完成指标配置到模型发布的完整浏览器治理操作链，后续优先验证这一主线及跨页面流程，不把当前决策浏览器验证称作全产品端到端完成。客户材料仍缺，OIDC、远程备份和独立批准继续待验收；未提交或推送Git。本机5433/8433保留运行供复看，均指向独立合成开发库。


### 第434阶段：评分卡设计与独立发布的完整页面验证（2026-11-05）

- 上次暂停后用户重新启用目标，本轮继续主线，不变更目标状态。重新核对服务均已停止；尝试重启旧演示库时，实际 /private/tmp/fengkong-phase433.zwe5Uf1G/platform-demo.db 为0字节且无表，auth/me返回500。未推断文件变空原因，停止本轮错误目标API进程，未清理旧目录；另在 /private/tmp/fengkong-phase434.bbKez279/platform-demo.db 经 bootstrap_sales_demo 初始化新隔离库并确认 passed，再启动8433 API及5433前端。当前LOCAL_STORAGE_PATH也指向本轮独立对象目录，不改默认业务库。
- 实际浏览器复现：评分卡保存201、提交200后，设计页仍允许编辑并显示更新草稿，与后端仅draft可修改的合同冲突。治理动作现在同步当前编辑记录状态；设计区用fieldset禁用已提交/发布/驳回配置及处理中输入，目录添加、变更原因及保存入口同步锁定，仍可新建配置。保存采用服务端返回定义与原因，防止本地规范化差异形成假未保存状态。
- 新增ScorecardEditorStatus，区分新设计、未保存修改、已保存未送审、已提交只读、已发布及已驳回，并提供查看变更治理入口。当前设计有未保存修改时，治理列表禁止提交这份草稿，处理函数也防止误送旧保存内容。发布说明明确仍需开发验证、模型绑定和独立审批，不自动替换现有模型依赖。
- 修正相对权重显示语义：设计预览、指标编辑和治理摘要不再把相对数值标成百分比，也不因合计不等于100而标为异常。原计算与后端归一化规则不变。已发布资产补充编码及版本，避免同名资产难以区分；新增docs/scorecard-design-workflow.md说明操作与业务含义。
- 最终Chrome通过本机HTTP/真实API完成新增评分卡、权重合计4的正确显示、保存、未保存修改禁止提交、更新后提交、提交后字段与目录只读、创建人无批准入口、切换独立风控身份填写复核意见并发布、资产编码版本可见。pageerror为0；1440px/390px无页面横向溢出，人工查看最终窄屏视口截图。此链未伪造接口响应，也未绕过四眼复核或后端门禁。
- 前端最终52文件211测试通过（2.27秒），类型检查/生产构建通过，diff检查通过。新增两项状态说明测试，浏览器验证操作状态与真实写入；本轮无后端/结构变更，不重复PostgreSQL或后端全套。日志frontend-tests-final-v2.log、frontend-build-final-v2.log，浏览器脚本verify.cjs及submitted-*.png位于本轮私有目录，仅本机合成QA。早期浏览器定位包含空格或误将status当region导致超时，修正后通过；资产页面原未展示编码，补充后完成最终验证，早期失败不计通过。
- 整体反思：本轮直接补齐指标配置到评分卡发布的页面治理体验，修复实际可复现状态错误与权重语义误导，未新增平行发布门禁。当前证据仅证明合成评分卡设计和发布链；训练/验证/OOT样本准备、开发验证批准与模型绑定到发布的完整浏览器链仍待继续。客户OIDC、远程备份、物理实例身份和独立客户批准仍待材料，不能用本机结果替代。未提交或推送Git，当前5433/8433保留运行供复看。


### 第435阶段：固定样本身份可读与开发验证到模型绑定的页面联动（2026-11-05）

- 上轮为有效进展，已完成评分卡设计/独立发布页面链。本轮复核5433/8433仍在运行，继续使用第434阶段隔离库。通过实际HTTP API准备一张明确用于合成演练的股东变更评分卡，分别创建TRAIN/VALID/OOT三个数据集和固定快照；每组8条，主体ID互不交叉，事件/非事件各4，含观察时间和合成预测概率。资产创建/提交/独立发布与样本导入均为真实接口，不写客户库、不伪造响应。临时准备脚本首次导入路径错误未执行请求，修正后成功。
- 浏览器复现可用性问题：三个不同快照均显示 v1 · 2026-06-30 · 8条 · 标签100%，用户无法按界面识别集合。新增ScorecardSnapshotIdentity及统一选项标签，显示数据集名称/编码、快照版本/截面/样本数/完整ID，目录不可用时回退到实际数据集ID。三组已选快照显示完整哈希、标签与观察时间字段，以及合成/脱敏边界；缺失与当前不可见分别提示，不补造来源或就绪结论。
- 实际Chrome页面选择三套快照及对应评分卡，设置观察窗口、成熟期、概率字段和明确的合成演练最低8条/事件4/非事件4门槛，执行真实预检、固化监督验证，验证门禁passed且integrity_valid。运行090e636e-4576-477b-83b1-1512bd9528b9经切换独立风控角色在页面填写意见批准，review_integrity_valid=true；切回模型管理员，在模型治理明确选择同评分卡和该批准运行，创建模型候选草稿201，响应固定scorecard_asset_id与validation_run_id一致、current_valid=true。模型仍为draft，未提交/发布模型，也未审批实际授信。
- 最终前端53文件213测试通过（2.60秒），类型检查和生产构建通过，diff检查通过。新增选项唯一身份、目录回退、合成范围与缺失提示测试。Chrome pageerror为0，1440px/390px无页面横向溢出，人工查看窄屏快照身份卡截图。前端日志 /private/tmp/fengkong-phase435-tests.log、fengkong-phase435-build.log；准备/检查/验证脚本为 fengkong-phase435-prepare.py、fengkong-phase435-inspect.cjs、fengkong-phase435-verify.cjs，输入配置fengkong-phase435-input.json权限0600，截图fengkong-phase435-samples-*.png，均仅本机合成QA。本轮无后端/结构变更，不重复无关数据库全套。
- 更新评分卡操作说明。整体反思：本轮解决固定样本选择的实际辨认障碍，并将已发布评分卡衔接至批准开发证据与模型绑定，直接推进配置平台可用性，没有扩展平行门禁。合成三个集合使用同一截面/观察日期，仅证明操作与现有门禁计算可执行，不证明真实时间外独立性、客户标签真实性或生产统计充分性。后续继续核查时间外检验的时间约束，并完成模型候选比较/独立审核到发布的实际页面链。客户OIDC、远程备份和独立客户批准仍待材料；未提交或推送Git，目标继续active。


### 第436阶段：时间外样本入组日期顺序门禁（2026-11-05）

- 上轮网页复看为有效进展：本机页面与客商/贷后实际API只读检查通过，确认当前服务可用。本轮继续第435阶段发现的时间独立性缺口：原门禁可在主体不同但日期相同的三个集合上通过，没有检查入组日期先后。新增显式 cohort_date_field，不推断标签 observed_at 或快照截面是入组时间。
- 新增 scorecard_temporal.py，读取进入验证的成熟有标签样本原始日期，要求严格 YYYY-MM-DD、有效且不晚于所属快照截面；已有OOT时，其最早入组日须严格晚于训练与已配置验证集的最晚入组日。任何相关集合日期缺失/无效/空集合、重叠或不够晚均阻断，并将监督证据降级；OOT非强制也不能跳过已经提供的OOT日期检查。未提供OOT仍由原 require_oot_snapshot 策略决定，不产生时间外通过结论。
- 开发验证与持续监控请求、前端配置加入字段；预检与冻结报告展示各组有效/无效数量、日期范围、比较基准及边界说明。仅核验声明的日历排序，不证明来源真实性、标签真实性或特征在决策时已可获得。报告版本升至v9；v8补充快照字段继续纳入历史哈希，新批准/新模型候选绑定拒绝旧报告，既有冻结模型不重写。
- 补充正序、同日/重叠/倒序、各组缺失/无效/未来/日期时间值、空集合、可选验证/OOT、嵌套路径、输入不变、真实批准阻断、v8历史哈希与复核保留/新绑定拒绝测试。合法PASS夹具显式添加2025-10/11/12入组日期，未放宽原门槛；完整治理共享夹具同时供PostgreSQL执行。专项早期仅一项错误文案断言过旧失败，修正断言后完整后端2400 passed、17 skipped、1970 subtests passed（214.21秒）；跳过不计通过。前端54文件215测试通过，类型检查/生产构建通过，diff检查通过。日志/private/tmp/fengkong-phase436-{backend,frontend,build-final}.log。
- 重启本机8433 API加载本轮代码，仍使用第434阶段隔离SQLite与对象目录；5433前端保留运行。通过实际HTTP创建三组合成样本、固定快照与评分卡，在Chrome真实页面验证未填写日期字段时预检阻断，明确填写后通过，预检/正式日期证据一致，独立风控批准且复核哈希有效，再创建固定该运行与评分卡的模型草稿。运行0c1efd96-fe27-46e0-803c-df4ec5d46bb3；模型仍draft，未发布。1440px/390px无页面横向溢出，人工查看两张日期证据视口截图，pageerror=0。临时脚本/private/tmp/fengkong-phase436-{prepare.py,verify.cjs}、browser.log与temporal-*.png仅本机合成QA；准备脚本首次因未指定dev环境在发请求前失败，补齐显式环境后成功，不算产品缺陷或通过。
- 旧第427阶段PostgreSQL临时目录实际已不存在，未复用或假定存活。新建/private/tmp/fengkong-phase436.dU4doP66私有集群，禁用TCP，三个空业务/恢复/迁移库；initdb首次受沙箱共享内存限制失败，经系统授权后初始化并启动。数据库升级成功，最终完整真实PostgreSQL验收144 passed、635 subtests passed（86.81秒），退出0、无跳过/失败/未执行/收集错误；execution_error独立校验返回None。报告business-execution.json的SHA-256为cfc5506c602bc3196d390f055752505db5c662d913912f85cc4b5fd21a928d6d；该报告只包含固定场景与执行状态，所以与第432阶段状态相同时摘要相同，不能据此证明代码版本身份。只读结构检查为20261027_0125、ORM差异0；日志/private/tmp/fengkong-phase436-{postgres,schema,migration}.log。验收后已停止本轮集群，数据库与报告保留。
- 整体反思：本轮修复能直接影响评分卡批准真实性的门禁缺口，围绕指标配置—开发验证—独立审批—模型绑定主线推进，未新增平行发布体系。日期排序不是客户统计充分性或生产效果证明；客户受控OIDC、远程备份、物理身份及独立客户批准仍缺材料，不能用本机结果替代。未提交或推送Git，目标保持active。本阶段验收与上下文已落盘。后续继续模型候选比较到独立发布的实际页面链，仍须匹配实际发布门禁及合成范围，不以本阶段草稿创建声称模型发布完成。


### 第437阶段：候选比较配置、标签要求与阻断诊断可用性（2026-11-05）

- 上轮为有效进展：时间外入组门禁完成后端、前端、HTTP页面与真实PostgreSQL验收。本轮继续检查第436阶段已绑定验证证据的模型草稿975c305f-d7a1-4403-8ea8-1c0c6d905d70（QA436-1793863990213）；实际GET确认模型验证passed、评分卡验证current_valid=true、比较证据尚为空。本轮沿用第434阶段隔离演示库和5433/8433服务，不连接客户环境。
- 代码检查发现模型比较快照下拉仍仅显示版本/日期/数量，且Number(event.target.value)把清空动作转换为0；比较摘要还用当前gate显示“原始门禁”、将单项passed标作“可发布”，缺少明确的逐项阻断和证据等级缺失语义。前端复用真实数据集/快照身份标签并展示完整哈希、标签字段和合成边界；新增modelComparisonDraft与ModelComparisonParameters校验空白、有限数、后端既有范围及有效期整数，界面和调用函数双重阻断，保留显式0与合法小数。不改变后端阈值或默认门槛。
- 增加“要求有标签监督证据”明确选择；不要求标签时仍保留无标签降级。配置说明比例单位、固定执行失败率0、分群counterparty_type、样本上限500、默认沿用固定管线，以及修改表单不改变历史证据。新增ModelComparisonEvidenceSummary区分原始门禁/当前状态，展示真实违规项实际值和门槛、未知证据等级、完整快照/运行身份；比较通过仅说明比较环节，不代表整个模型可发布。失败通知改为保留诊断并核对样本与差异，不直接引导例外。
- 经实际HTTP导入8条完整合成决策输入，无标签，来源synthetic://phase437；不是客户样本，也不是监督性能证明。Chrome真实页面验证同日同版本选项可辨认，清空PSI仍为空且运行禁用，显式0可运行，有效期1.5和变化率1.1阻断，恢复合法默认值并勾选标签要求后向实际接口提交，返回200并固化比较38a957d7-d442-4faa-b95f-aaec8eafc01b。模型仍为draft，提交审核禁用。
- 实际比较为blocked：PSI=6.907742（上限0.25）、评级变化率0.5（0.25）、准入变化率0.5（0.15）、平均分绝对差42.75（10）、最大分群分差42.75（15），并因无有效标签违反明确勾选的监督要求；全部6项在页面直接可读。未放宽门槛、未使用例外、未提交/批准模型发布。结果反映简化合成评分卡与完整基线差异较大及无标签条件，不能当作生产模型效果或产品缺陷。
- 另用只读浏览器复查固定快照哈希一致，实际运行双方均为PIPELINE-GENERAL v1、score_comparison_basis=standardized_0_100；并确认绑定目标变更单一致。只读复查看过rating_trace实现，仅放行GET/HEAD与不持久化的POST /ratings/trace，阻止其他API写入，无手写响应替代。最终1440px/390px页面无横向溢出，pageerror=0；人工查看无浮动通知遮挡的窄屏配置与证据截图。
- 验证中首次脚本使用精确下拉名称未匹配含选项的可访问名，第二次假定存在测试夹具LEGACY-SCORECARD而实际演示库没有；改为实际“沿用固定管线”后通过。首次只读脚本误拦截模型页所需的POST /ratings/trace，按生产实现确认无持久化后放行并通过；这些失败保留在独立日志，不算产品通过。数值字段补充独立aria-label供辅助技术识别，不把说明正文混入字段名称。
- 最终前端56文件220测试通过（1.91秒），类型检查/生产构建通过，diff检查通过。新增5项测试覆盖空白与零、数值边界/类型/整数、原始与当前门禁差异、未知/无标签语义、快照身份和比例说明。日志/private/tmp/fengkong-phase437-frontend-final-v2.log与build-final-v3.log；浏览器browser-v3.log、readonly-v2.log及临时prepare.py/verify.cjs/readonly.cjs、input.json/result.json（0600）、*-final-*.png均在/private/tmp/fengkong-phase437-*，仅本机QA。本轮未改后端/数据库结构，不重复无关后端及PostgreSQL全套。
- 新增docs/model-candidate-comparison-workflow.md，说明评分卡验证与完整决策比较的差别、样本选择、数值/标签要求及发布边界。整体反思：本轮把上一阶段的批准评分卡证据推进到完整候选比较与可解释阻断，改善实际用户配置与复核体验，没有新增平行门禁。模型尚未发布，不能将“页面流程验证通过”与“模型比较通过”混淆。后续优先核对候选编辑与已保存草稿的一致性，并在符合实际门禁的合成场景验证独立发布链；客户OIDC、远程备份、物理身份和独立客户批准仍待材料。上下文已保存，未提交或推送Git，目标继续active。


### 第438阶段：模型候选编辑一致性与本机独立发布链（2026-11-05）

- 上轮为有效进展：已完成真实候选比较与6项门禁阻断诊断。本轮确认5433前端可用，继续沿用第434阶段隔离SQLite与对象目录。代码审查发现模型编辑后比较/送审仍可针对旧保存配置，保存后清空editingId却保留原版本与内容，容易再次创建同名候选；编辑保存还把当前model.strategy_mapping传给旧草稿，可能隐式覆盖该草稿自身映射。
- 新增modelCandidateEditor的纯函数口径，比较版本、原因、权重、门槛、强规则、指标选择、风险贷策、评分卡及批准验证绑定；忽略对象键序与指标选择映射顺序，不忽略显式0或空白差异。保存后继续关联服务端返回草稿，并从返回值同步表单；无变化禁用重复保存，避免清空已有证据。保存使用选择/保存时固定的row_version，不自动把刷新后的版本套到本地旧修改上。
- 新增ModelCandidateEditorStatus，明确新设计、保存未送审、未保存修改、版本已更新与送审/结束只读状态。当前草稿有未保存修改或版本冲突时，比较与送审按钮及处理函数均阻断；版本冲突锁定字段。新建与重新载入有明确丢弃本地修改的说明。送审返回后立即同步状态并锁定配置。编辑保存保留草稿本身strategy_mapping，配置区显示实际固定基线版本。
- Chrome通过真实API创建原生配置一致的合成候选，使用第437阶段完整无标签合成快照与原默认比较门槛，比较通过且保留非监督提示；修改原因后比较/送审禁用，PUT保存清除旧比较，再生成新的比较。另一个真实PUT请求在本地编辑中更新同记录，通过工作台责任范围切换触发真实GET刷新，验证版本冲突提示、字段和操作锁定；显式重新载入后恢复当前记录，再运行比较、送审。
- 实际送审后字段与保存禁用，创建人无审核发布入口。切换独立dev-risk身份填写本机合成复核意见，实际review返回200、status=published，GET模型详情和发布历史均确认活动版本QA438-1793865951489；变更2fe1bc4f-3b0d-46fc-a45c-87fac6f5bbc7，发布2a4dfc9b-098e-4356-9f84-5297582acd14，比较9ec43bbe-aeae-410c-be68-5ebf064c8450。此候选没有改变原生评分配置，不是评分卡预测效果或客户发布证明；没有放宽门槛或采用治理例外。第437阶段被阻断的评分卡候选仍未发布。
- 单独在本轮未发布的合成草稿中将已有AAA账期映射改为与活动模型不同的合法值，再通过页面仅修改原因并保存；核对实际PUT请求与响应中的strategy_mapping均保留草稿值，模型仍draft，未影响活动模型。这一检查覆盖了草稿映射确实不同的情况，而不只比较相同映射。
- 最终前端57文件223测试通过（2.75秒），类型检查/生产构建通过，diff检查通过。新增3项测试覆盖字段差异、顺序不敏感/输入不变、空白与0，以及保存/未保存/冲突/结束状态说明。真实浏览器流程14项检查通过，pageerror=0；另有只读发布记录与响应式复查、映射保留实际API检查通过。1440px/390px无页面横向溢出。首次窄屏人工查看发现新增按钮被挤成竖排，调整操作组在窄屏整行排列，最终只读复查与人工截图检查通过。
- 早期类型检查发现create分支对已窄化为空的editing使用可选访问，修正为直接使用活动模型映射；一次修正命令工作目录错误未修改文件，后正确执行。首次浏览器脚本用isDisabled判断fieldset本身不适用，改为检查disabled属性及子输入实际禁用，之后完整链通过；失败日志保留，不算通过。最终日志/private/tmp/fengkong-phase438-frontend-final.log、build-final-v2.log、browser-v2.log、readonly.log、mapping.log，结果result.json（0600）、临时verify/readOnly/mapping脚本与editor-final/published-*.png均仅本机QA。本轮未改后端或数据库结构，不重复无关PostgreSQL与后端全套；后端实际发布链仍由真实HTTP调用验证，没有伪造响应。
- 更新docs/model-candidate-comparison-workflow.md。整体反思：本轮修复从配置编辑到证据重跑、独立发布的实际状态一致性问题，防止客户以为提交了未保存配置或误覆盖草稿映射；本机原生候选发布不等于被阻断评分卡已达到发布标准。近期本地业务页面与治理操作已积累证据，后续应回到真实依赖验收报告与当前待发布工件的绑定/时效核查，避免持续停留在页面修补。客户受控OIDC、远程备份、物理实例身份与独立客户批准仍待材料，不用本地演练替代。上下文已保存，未提交或推送Git，目标继续active。


### 第439阶段：PostgreSQL 执行时间、源码观测与现有发布证据绑定（2026-11-05）

- 上轮打开5433首页，真实Chrome检查1440px/390px无横向溢出、pageerror=0、请求无HTTP错误；首次短暂显示loading-evidence，15秒观察后场景和固定回放证据加载完成。此为现有界面观测，不是新增功能验收。本轮回到第438阶段反思确定的执行证据主线，不继续扩展路演页面。
- 复查原有CI封套已绑定GITHUB_SHA和workflow来源，但原始PostgreSQL v1报告只保存固定场景及通过计数，重复成功执行摘要可能相同，无法证明实际执行时间或源码身份。新增postgres_execution_context，升级原始报告至v2；保存唯一运行ID、带时区开始/结束时间、前后固定输入范围摘要、文件计数、实际Git HEAD及干净状态，不保存源码、文件清单、机器路径或凭据。
- 输入策略显式覆盖应用、评级、迁移、脚本、测试、前端、部署、数据源码/配置及依赖和仓库质量workflow，排除上传、报告、缓存、构建产物；拒绝范围内符号链接。Git status之外还核对摘要文件在索引内，阻断被.gitignore隐藏的新源码借用干净提交身份；无法读取Git时保留未知，不推断干净。严格校验字段集合、UUID、时间先后/时区、哈希、计数类型及前后观测一致，异常不触发readiness索引崩溃或向observed投影附带私有字段。
- 在原有pilot_readiness中校验实际执行结束时间有效期/未来时间、输入干净、实际HEAD与封套commit相同。保留原封套时效、哈希和受信签名机制，不新增发布门禁。脏工作区可产生真实执行证据，但不能满足基于提交的发布要求；自报摘要不能替代受控CI、签名或独立客户批准。旧v1报告保留历史，不能补写上下文后用作新验收。
- 新增35项上下文测试，使用实际临时Git仓库检查干净HEAD、源码增删改名、workflow变化、被忽略源码、运行产物排除和符号链接；检查缺字段/多字段、恶意类型、UUID、无时区/倒序/未来时间、源码/提交变化、未知Git、过期报告重新封装及换提交封装。专项162 passed（3.46秒）。首次161 passed、1 failed因无效UUID被共用异常处理标成time_invalid，拆分UUID诊断后全通过；失败日志保留。日志/private/tmp/fengkong-phase439-targeted{,-final}.log。
- 确认第436阶段私有PostgreSQL集群已停止后重新启动，禁用TCP并为第439阶段新建独立business/restore/migration三个空库；不复用已填充恢复目标。升级成功，完整真实PostgreSQL144 passed、635 subtests passed（83.65秒），退出0，无跳过/未执行/失败。schema只读核验head=20261027_0125、ORM差异0。原始报告/private/tmp/fengkong-phase436.dU4doP66/phase439-business-execution.json；SHA-256 fe7f1dfc0e2e516de5cc3cecd75823e225f0e60317fe02e1ef94164218a6c937。
- 原始报告执行上下文run_id=0f8f4e1f-13f0-4995-b9a1-75c08c85bf45，实际UTC执行08:24:28.065451至08:25:52.744380，前后741文件摘要一致cf866e5fa90c9a1b6e876231acaace38f364a44763cb7f9cc94aafd392c319c8；观测HEAD=db30f6dc8b175d29fd973636afcf0a374ca35f64，tracked_inputs_clean=false。execution_error和context_error均为None；以local-postgres-regression来源创建新封套，现有readiness正确返回postgres_execution_source_not_clean，未将执行成功冒充发布放行。原始/封套/readiness/schema的发布工件安全检查通过。验收后停止私有集群，保留数据库、旧报告及新报告；未改写第436阶段报告。
- 实际摘要核验/private/tmp/fengkong-phase439-verification.json；封套与readiness在/private/tmp/fengkong-phase439-evidence；迁移、PostgreSQL、schema日志均/private/tmp/fengkong-phase439-*。完整后端2435 passed、17 skipped、1970 subtests passed（212.44秒），退出0；17项显式隔离PostgreSQL场景跳过不计通过，该部分已由本轮真实PostgreSQL独立执行验证。日志/private/tmp/fengkong-phase439-backend.log。完整回归后再次观测源码，与真实PostgreSQL报告的前后摘要完全一致；diff检查通过。更新docs/local-postgres-acceptance.md和customer-pilot-release-runbook.md。当前未改前端/数据库结构，不重复前端构建。
- 整体反思：本轮让测试计数、实际源码观测和提交级发布要求区分清楚，推进真实依赖验收自动化，避免通过重封套刷新旧证据。源码观测采用执行前后采样，不能证明执行中未发生后又撤销的变更，也不能证明CI执行者或依赖环境可信；Git状态和索引检查不等于独立供应链审计。客户受控OIDC、远程恢复、物理实例身份和独立客户批准仍待材料，不能以本机结果替代。未提交或推送Git，目标保持active；后续继续检查这些原始证据在受控交付中的固定与复核入口，保持现有发布链，不扩展无关运营模块。


### 第440阶段：复核与交付时重新检查 PostgreSQL 实际执行期限（2026-11-05）

- 上轮为有效进展：v2原始报告完成源码/实际时间观测、真实PostgreSQL和完整后端验证。本轮检查原有下游路径发现pilot_release_gate.evaluate_report只检查readiness生成时间和状态，没有再次验证第439阶段已投影的execution_context；因此执行6天后生成的有效readiness，再过2天复核时可能以“readiness仅2天”为由继续放行已8天的执行证据。
- 抽出既有上下文的release_context_error，readiness摄取与release gate共用前后输入、实际执行期限/未来时间、干净状态和实际HEAD/封套commit校验。release gate要求postgres_business恰有一项、pilot_required=true且严格status=passed；缺失、重复、改为可选或降级通过都阻断。报告声明expected_commit_sha时，还须与该项来源commit相同。旧readiness缺少上下文不能直接继续发布，应重新执行并生成新报告，保留原历史工件。
- 现有客户preflight、review handoff和bundle构建均调用相同evaluate_report，因此复用新校验，没有新建发布入口或回执类型。人工复核回执仍记录精确报告与人的决定，不能代替最终门禁或延长原始执行期限。此检查验证报告观测与既有信任声明，不证明执行者可信或从摘要反推源码。
- 新增33项下游合同测试：pilot/production两目标下实际执行6天可用、2天后执行8天过期但报告仍2天；报告输入不变；缺项/重复/可选/降级、缺observed/context、旧版本、脏/未知源码、缺来源/换提交、期望提交不符、未来/前后摘要变化；CLI/preflight、bundle、handoff实际入口阻断过期执行。handoff失败前不产生快照目录。均为明确合成夹具，无客户探针或外部验收声明。
- 更新已有gate/bundle合成夹具，提供完整执行上下文；签名夹具保留原来源提交，冻结时间测试同步显式合成执行时间。首次专项298 passed、3 failed：两项旧签名夹具覆盖掉整个provenance而丢失commit，另一项只把报告时间改到10月但仍使用11月的合成执行时间。修正夹具后包含新增测试的最终专项334 passed（3.89秒），未放宽产品门槛。日志/private/tmp/fengkong-phase440-targeted{,-final}.log。完整后端2468 passed、17 skipped、1970 subtests passed（227.37秒），退出0；显式跳过不计通过，真实PostgreSQL另行执行。日志/private/tmp/fengkong-phase440-backend.log。
- 确认自有私有集群后重启，仍禁用TCP，新建platform440_business/restore/migration三个专用空库；升级成功。与默认后端回归并行执行完整真实PostgreSQL144 passed、635 subtests passed（98.36秒），退出0，无跳过、失败或未执行。schema只读校验迁移head=20261027_0125、ORM差异0。新原始报告/private/tmp/fengkong-phase436.dU4doP66/phase440-business-execution.json，SHA-256 c755ff32a5a0c0cd21abb2c3350fd1fda2e4971b2d20bbd13d188a391e21d207；保留第436/439阶段旧工件。
- 真实上下文run_id=a430610b-2d11-4d8a-a14b-af8529b5ca76，UTC08:37:11.588897至08:38:51.270120；前后742文件摘要相同a8c0ff23db0de940106801f714ac519b57270a02dda148fe0f771606816bf092，实际HEAD仍db30f6dc8b175d29fd973636afcf0a374ca35f64，clean=false。execution_error=None，完整后端回归结束再观测源码仍与报告一致。以local-postgres-regression来源封套，readiness正确标记source_not_clean；真实CLI返回1且release_gate=blocked，未补齐任何客户证据。该readiness因invalid未投影通过上下文，最终gate同时给出context_missing/invalid及其他缺失项，这是阻断结果，不是执行失败。
- 原始/封套/readiness/gate/schema的发布工件敏感字段和绝对路径检查通过；结果/private/tmp/fengkong-phase440-verification.json，封套/readiness/gate在/private/tmp/fengkong-phase440-evidence，迁移/schema/PostgreSQL日志均/private/tmp/fengkong-phase440-*。验收后停止自有私有集群，保留数据与证据。更新local-postgres-acceptance.md与customer-pilot-release-runbook.md；diff检查通过。本轮未改业务API、前端或数据库结构，不重复前端构建或重启演示服务。
- 整体反思：第439阶段解决摄取时核验，本轮补上“摄取时有效不代表复核时有效”的生命周期缺口，直接服务证据驱动发布与客户试点交付；没有扩展平行流程。前后采样/自报Git状态仍不是独立供应链认证，签名与客户独立复核仍必要。客户受控OIDC、远程备份、物理实例身份及独立批准材料未准备，不以本机和合成数据替代；未提交或推送Git，目标保持active。后续应继续核对冻结交付材料与原始CI证据的关联及复核诊断可用性，并适时回到评分卡/授信业务闭环，不长期堆叠独立文档或无关运营功能。


### 第441阶段：原始 PostgreSQL 封套随客户复核快照、归档与对账固定（2026-11-05至06）

- 上轮为有效进展：第440阶段已在最终门禁重新检查实际执行期限。本轮核查customer_review_handoff与bundle发现，原快照只带readiness中的CI投影和客户intake，缺少原始PostgreSQL封套；下游无法重新验证原始CI签名与完整逐项执行。因此沿用现有发布链补齐原件关联，没有创建新审批体系。
- 新增postgres_release_binding，复用原有_load_envelope与_status_for验证原始封套哈希、受信签名/目录、租户/批次、全部必验场景、实际执行时间及源码/提交条件，再与readiness的observed和provenance严格比较。2MiB限额、拒绝符号链接/无效编码；诊断只返回固定码。_load_envelope支持传入一次读取的encoded字节，使验证与canonical envelope hash针对同一份内容；比较校验前后原文件，变更即阻断，不把另一时刻的文件算成已验证原件。
- handoff固定包含evidence/postgres-business-regression.json，逐字节复制、既有index固定hash，准备和下载复核均重验原始证据。bundle新增必需postgres_business_envelope_hash；assembly自动把原件加入postgres-business归档种类，归档构建及复核均校验与bundle一致，不因重新计算archive_hash而接受漂移。完整生产custody集合和reconciliation都包含该原件；对账重新验签和比对readiness，不仅比较报告状态。
- 检查真实主workflow发现CI与客户证据原本分目录，而早期实现只假设同目录。本轮增加--postgres-evidence到handoff准备、bundle复核、assembly、reconciliation；缺省仍取evidence-dir固定文件。主workflow的release gate job下载原始PostgreSQL artifact至release-evidence，handoff及assembly显式传CI路径；冻结后resume继续使用固定副本。不写回客户下载目录、不重封套或重新签名CI材料。原始工件缺失的旧快照/无raw hash的旧bundle只能保留历史，不能按当前合同直接放行。
- 新增26项合成合同测试，使用真实Ed25519签名机制但明确不是客户执行：原件冻结及下载校验、丢失/链接/目录/无效JSON/编码/超限、无签名/改签名/自签不受信、改payload/换commit、缺场景、同计数换run、伪造摘要/来源/信任声明、读取时文件变化、归档缺项/换hash/原件漂移、对账缺原件及重新验证、CI/客户分目录全过程及客户输入字节不变。实际preflight网络探针仍为合成测试替身，不据此声明客户OIDC或数据库探针通过。
- 更新既有静态gate/identity/archive测试夹具，补齐原件hash与实际文件；签名preflight对账夹具现在同时生成真实签名的合成CI和客户intake，不能只依赖preflight签名。最终专项300 passed（3.26秒），/private/tmp/fengkong-phase441-targeted-final-v7.log。早期19项失败为新增合同下旧夹具缺raw/hash，随后两项无效JSON/UTF8诊断预期从file_invalid改为实际envelope_invalid；3项对账夹具补齐显式缺目录测试、custody原件及原始签名；分目录测试再因pilot归档缺已有preflight/intake项失败，补齐实际archive_artifacts后通过。各次失败日志related.log、targeted-final.log、targeted-v3.log、targeted-final-v6.log均保留，不计通过。
- 对账与后置签收原有调用同步传入原件；单独后置签收/custody18项通过。首次完整后端2492 passed、17 skipped、1970 subtests passed（212.34秒），但其运行中又发现分目录workflow问题，因此不作为最终源码验收；最终完整后端2494 passed、17 skipped、1970 subtests passed（216.46秒），退出0；17项显式隔离测试跳过不计通过，真实PostgreSQL另行验证。最终日志/private/tmp/fengkong-phase441-backend-final.log，完整回归后再观测源码仍与PostgreSQL原始报告一致，diff检查通过。GitHub workflow本地yaml.safe_load解析通过，两个新增参数步骤的bash -n检查通过，确认原件artifact下载步骤存在；没有触发或声称远程GitHub运行成功。
- 第436阶段私有集群确认已停后重启，仍禁用TCP；新建platform441_business/restore/migration三个专用空库，迁移成功。最终源码真实PostgreSQL144 passed、635 subtests passed（91.86秒），退出0，无跳过/失败/未执行。只读schema校验head=20261027_0125、ORM差异0。新原始报告/private/tmp/fengkong-phase436.dU4doP66/phase441-business-execution.json，SHA-256 9aa84cc7c8f603ac4ef128d56d88dbc3c4c3fc06a329a5779078dd58c5bd9a78；旧阶段原件保留。
- 真实上下文run_id=0e359e86-3b18-4001-8df9-a3675090e77b，UTC2026-11-06 01:36:49.969759至01:38:22.733224；前后744文件摘要一致9fc53789aca3a13ebb216fe7b4aeaac3913634b88479c345b60f020aae401170，HEAD仍db30f6dc8b175d29fd973636afcf0a374ca35f64，clean=false。execution_error=None，当前源码观测与实际报告一致。以local-postgres-regression来源生成新封套，readiness与新原始绑定器都如实阻断source_not_clean，最终gate也blocked；没有伪造干净提交或客户通过材料。
- 原始/封套/readiness/schema工件安全检查通过。摘要核验/private/tmp/fengkong-phase441-verification.json；封套与readiness在/private/tmp/fengkong-phase441-evidence；迁移、PostgreSQL、schema、完整后端和各次专项日志均/private/tmp/fengkong-phase441-*。验收后停止自有私有集群并保留数据与证据。更新local-postgres-acceptance.md和customer-pilot-release-runbook.md。本轮没有改评分算法、前端或数据库结构，不重复前端构建。
- 整体反思：本轮把CI投影提升为客户可离线复验的原始签名工件，贯通现有冻结、归档、保管和下载后对账；通过实际workflow核查修正了“测试共目录、真实流程分目录”的偏差。只补齐PostgreSQL业务原件，不声称所有CI证据都已具备相同原件复核；摘要和签名也不替代独立受控环境真实性。客户受控OIDC、远程恢复、物理身份和独立批准仍待材料，本机结果不替代；未提交或推送Git，目标保持active。后续应在原有试点页面上让这些阻断和修复入口可理解，并回顾业务配置到授信闭环，避免继续堆叠平行证据流程。


### 第442阶段：发布证据当前复核与实际执行诊断页面（2026-11-06）

- 上轮为有效进展：原始 PostgreSQL 封套已贯通既有交付链。本轮沿用现有运营页和门禁，不创建平行发布入口。新增 release_postgres_projection，检查唯一 postgres_business、执行上下文、实际执行期限、来源提交及期望提交；只投影通过严格结构验证的执行标识、时间和源码观测，诊断原因限固定码，未知原文不进入新投影。release_authorized 始终 false。
- release_readiness 读取时复用 evaluate_report 分别检查 pilot/production，返回 current_gate 的通过与失败数量，不暴露门禁原始失败正文；保留 pilot_status/production_status 历史结论。原报告 ready 而当前 pilot gate 失败时，有效 status 改为 blocked。新增可注入 now，load_release_operations 共用当前时钟。未配置/无效报告原有返回形式保持不变。
- pilot_readiness 不再因发布源码条件失败而丢弃完整执行观测：仅 postgres_execution_error 独立校验通过才保留 observed，发布校验仍阻断。新增 ReleasePostgresEvidence 展示实际起止时间、干净/脏/未知源码、文件数、执行标识、提交及完整摘要，提供过期、脏源码、换提交、缺上下文等原因及行动说明。页面区分“当前检查”和“原报告”，去掉单报告通过即“可交付”的暗示，明确原始签名、受控预检和独立批准仍必要。
- 新增后端8项测试，覆盖新报告不能刷新旧执行、原报告ready但当前blocked、未知Git、上下文多余/无效字段、秘密原文不进入新投影、缺项/重复/换提交、摄取保留真实脏执行但仍无效、输入文件不变；新增前端3项测试覆盖指导语、未知原因/缺元数据和原报告与当前状态区分。已有 readiness 夹具补齐明确合成执行上下文，不放宽生产门槛。最终专项132 passed（2.28秒）；完整后端2502 passed、17 skipped、1970 subtests passed（217.65秒），1项警告；跳过不计通过。前端58文件226测试通过，tsc及生产构建通过。日志 /private/tmp/fengkong-phase442-targeted-final.log、fengkong-phase442-backend-final.log、fengkong-phase442-frontend.log、fengkong-phase442-build.log。
- 原服务实际已停，本轮重新启动8433 API与5433前端，沿用第434阶段隔离SQLite与对象目录，不初始化或清理其他数据。以第441阶段原件通过当前摄取生成新 /private/tmp/fengkong-phase442-readiness.json，旧工件不改写。真实HTTP与Chrome只读检查确认status=blocked、根及PG release_authorized=false、脏源码修复说明可见、实际起止与摘要匹配第441阶段原件；1440/390px无页面横向溢出，pageerror/失败HTTP/写请求均0。人工查看桌面及窄屏截图。脚本与日志 /private/tmp/fengkong-phase442-browser.cjs、fengkong-phase442-browser.log，截图fengkong-phase442-execution-{1440,390}.png。
- 用户随后要求打开网页，已用系统浏览器打开 http://127.0.0.1:5433/，并实看首页、指标配置、模型实验室、决策规则。首页真实演示数据为201指标、3场景、42笔固定回放；规则页25规则、4规则集、3管线。只读浏览无横向溢出，模型与规则浏览pageerror=0。截图 /private/tmp/fengkong-current-{overview,indicators,models,rules}.png。浏览辅助脚本首次因页面含两个main定位不唯一终止，改用首个main完成剩余检查；不算产品异常。发现模型页导航重复/局部截字、说明字偏小偏淡、首页较长，已告知用户，未在本阶段未经验证地更改样式。
- 更新local-postgres-acceptance与客户runbook，说明历史/当前状态、诊断含义、重跑要求与不授予发布权限；runbook去掉滞后的142项总数，改以当前执行器逐项清单为准。本轮修改只读投影、诊断与摄取观测保留，无业务持久化或数据库结构变更，未重复PostgreSQL验收。第441阶段真实执行只作为本阶段UI诊断输入，不声称其证明第442阶段源码验收。最终diff检查通过，未提交或推送Git。
- 整体反思：本轮将前三阶段发布链的阻断原因呈现给操作者，直接服务试点可用性，没有追加平行证据流程。客户OIDC、远程恢复、物理实例身份与独立批准仍缺真实材料，本机结果不能替代，目标保持active。下一阶段优先回到已发现的业务操作问题：精简模型页重复导航、让当前只读角色及配置入口更清楚，围绕评分卡配置—模型比较—授信解释优化实际操作；继续保留原治理与发布门禁，不以视觉完善替代业务或客户验收。


### 第443阶段：模型工作台单一导航、权限说明与标题遮挡修复（2026-11-06）

- 上轮为有效进展：第442阶段完成验证、文档与上下文落盘。本轮回到用户实看发现的模型页操作问题。模型页移除重复的通用分区卡，保留模型工作台原有五个真实锚点导航；其他页面继续原分区卡。没有改动路由、后端权限或发布门禁。
- 新增ModelWorkspaceAccess，根据当前实际canSimulate/canManage/canReview分别显示影响模拟、草稿编辑及独立复核能力，不以角色名称推断权限。只读用户获得如何申请配置调整的说明；可管理用户明确保存/模拟不替换发布模型；复核用户明确不能批准自己的变更且仍受状态/证据门禁约束。现有按钮与服务端权限继续决定实际操作，不提供演示身份自动切换或越权动作。
- 模型说明文字提高到14px并加深颜色，导航文字13px且可换行、增加键盘聚焦边界。桌面保持单一固定导航并为目标标题预留滚动空间；900px及以下改为两列非固定导航，避免占据窄屏主要区域。人工查看中发现通用.panel的position:relative覆盖较早的sticky，配合后来的top:100px把导航整体相对下移并盖住概览标题；明确在最终导航规则恢复sticky，修正初始布局遮挡，并重做最终构建/浏览器验证。
- 前端58文件226测试通过（1.68秒）；最终tsc与生产构建通过，diff检查通过。日志 /private/tmp/fengkong-phase443-frontend.log、fengkong-phase443-build-final.log。本轮为低影响可逆界面调整，使用既有完整前端回归及实际浏览器验证，不新增仅复述文案的测试，不重复后端或PostgreSQL套件。
- 真实Chrome/HTTP检查1440、900、390px，逐一点击5分区共15次，验证目标标题位于顶部栏及固定导航下方；各宽度无页面横向溢出。审计、模型管理员、风控身份下分别确认配置只读、可保存草稿、独立复核提示。最终pageerror=0、失败HTTP=0、业务写请求=0。仅允许GET/HEAD和已检查实现的只读POST /api/v1/ratings/trace，其余写方法阻止，不保存模型或审批。早期脚本误阻止全部POST而令trace无法加载，改为仅允许该只读计算路由后完成验证；不将该脚本超时算作产品失败或通过。样式修正前结果仅作为中间检查，不作为最终显示验收。
- 最终脚本 /private/tmp/fengkong-phase443-browser.cjs、日志fengkong-phase443-browser-final-v2.log；截图fengkong-phase443-model-{1440,900,390}.png、fengkong-phase443-governance-{1440,900,390}.png、fengkong-phase443-model-admin.png。人工查看最终桌面初始页、治理锚点与窄屏图；API8433/前端5433沿用既有本机隔离库，保留运行。初次CSS编辑脚本目录错误未写入，修正路径后完成，未影响其他文件。
- 整体反思：本轮解决模型分析与治理之间的真实导航障碍及权限困惑，直接服务客户试点操作，没有堆叠新流程或放宽门禁。未据此声明模型性能、客户收益或外部环境验收。后续应继续核对客商资料准备、评分卡候选比较及授信解释之间的业务衔接，避免长期只做视觉修补；真实客户OIDC/远程备份/物理身份与独立批准仍待材料，继续本机可验证工作。未提交或推送Git，目标保持active。


### 第444阶段：模型分析承接固定版本的决策请求与授信申请（2026-11-06）

- 上轮为有效进展：第443阶段修复导航与权限说明。本轮检查资料准备—分析—业务执行路径，发现模型实验室的建议结果没有直接承接至原Decision单笔请求的入口，用户需要重新选择客商和资产，容易用错版本。沿用现有接入沙箱、预检、执行与申请接口，新增只准备请求的页面承接，没有增加决策/审批API或平行发布流程。
- RatingTrace类型补齐后端已返回的asset_resolution。新增modelDecisionHandoff：准备时要求同租户、当前模型与运行上下文版本/解析摘要一致，复制实际资产图而不传分数、额度或输入；新建唯一MODEL请求号。进入沙箱重新读授权目录和完整客商目录，校验身份/租户、客商可见且未归档、明确模型/管线版本、配套关系与模型runtime_config_hash/管线config_hash；失败不回退active/latest。承接规则集和规则明确版本，缺少编码/版本或重复编码拒绝；后端仍在预检和执行重新核验版本与依赖。此功能不证明两个时点输入或整张解析图相同。
- 实际浏览首次发现sandbox.samples只覆盖演示子集，初版以该列表校验使合法cp_pharma_watch_001错误阻断；改为刷新api.counterparties并检查当前租户/状态，不放宽服务端权限。内置样本以外来源客商使用原有来源选项显示。原分析客商与模型不需重复录入，输入仍使用当前平台客商，不带旧补数/质量凭据。
- ModelLab结果概览新增办理说明和“为此客商准备决策请求”，仅有客商查看、决策查看/执行权限时传入动作。缺完整资产则说明不能承接。App限定当前租户/subject及客商状态，切换身份、会话失效或工作区失败时清除待承接来源。DecisionSandbox继续原单笔构建器，显示来源与可编辑边界；载入失败时预检/执行禁用且buildPayload拒绝，失败草稿不会用默认版本执行。目录网络失败明确不显示载入成功。查询历史存储决策仍可使用；显式进入既有失败恢复时清除承接错误并改用恢复来源。
- 增加9项纯逻辑测试：新active存在时仍固定原明确版本；租户/身份/目录租户冲突；客商缺失、归档、跨租户；模型/管线缺失、摘要漂移和配套不一致；规则版本缺失/重复；缺失/不一致运行上下文、复制隔离及输入不变。最终前端59文件235测试通过（2.52秒），tsc与生产构建通过，diff检查通过。日志 /private/tmp/fengkong-phase444-frontend-final-v3.log、fengkong-phase444-build-final-v4.log。早期构建命令工作目录错误未运行构建，改至frontend完成；初版测试与构建通过不代替后续修改的最终验证。
- 真实Chrome和HTTP在第434阶段隔离本机SQLite完成客户经理操作：模型分析→准备请求（无自动预检/执行/审批写入）→核对客商及模型/管线/2规则集/8规则版本→只读预检200且ready_for_execution_inputs=true→用户按钮显式执行200并读取冻结结果。决策MODEL-9a670c16-6254-47e5-b659-d55cc4e9467d，trace3ae6c499-ac34-4e69-9ecb-23fcde95b507，evidence_hash22670afc0857e02abe842660f9390f064faee53c9567579af8f92bb33b1d7e86；模型QA438-1793865951489、PIPELINE-GENERAL v1。结果AA/91.2、建议225万元/30天且人工复核，不能作为批准授信。
- 后续真实页面读取该存储决策并“发起授信申请”，创建CR-20261106-48F2E92CA1，停在registration/处理中，未推进会签或批准。另一个新待执行表单同时存在时，断言申请请求decision_request_id仍等于结果区旧存储决策，不串绑到当前表单。切换审计身份后，实验室无办理按钮且沙箱无原来源。1440/390px无横向页面溢出，pageerror/失败HTTP均0；人工查看最终桌面、窄屏和登记申请截图。初版因samples误判的浏览超时保留，不计通过。
- 最终补充只读UI检查：实际本机目录可载入且预检按钮可用；另在浏览器明确模拟contract管线摘要变化，确认报错、预检/执行禁用、请求预览无效，业务写入0/pageerror0。模拟场景仅验证前端失败处理，不声称真实目录变化或客户环境结果。脚本 /private/tmp/fengkong-phase444-browser.cjs、fengkong-phase444-final-browser.cjs、fengkong-phase444-ui-safety.cjs；日志browser-final.log、final-browser.log、ui-safety.log；验证摘要verification.json与final-verification.json，均对应fengkong-phase444-前缀。最终截图final-handoff-{1440,390}.png、approval.png。所有业务操作仅本机合成演练。
- 更新scorecard-design-workflow说明如何从分析继续业务、版本失效处理、实时资料重新核验及申请独立审批边界。本轮仅前端承接既有后端接口，无数据库结构/评分引擎/发布门禁变化，未重复后端和PostgreSQL套件，也未声称旧PG执行证明当前前端源码。未提交或推送Git，8433/5433仍保留供查看，目标active。
- 整体反思：本轮从视觉整理推进到分析—可追溯决策—授信登记的实际业务衔接，减少错选版本与重复录入，沿用原治理和证据能力，没有用分析建议代替审批。当前仍不是完整客户试点验收：真实OIDC、远程恢复、物理实例身份和独立客户批准待材料；合成数据也不证明统计充分性或生产收益。后续优先沿本次登记申请核查资料承接、责任人和后续评分授权流程能否顺畅闭环，并保持质量门禁，不围绕辅助运营继续扩张。


### 第445阶段：审批资料门禁按申请范围失效、重试与窄屏办理修复（2026-11-06）

- 上轮为有效进展：分析到请求、存储决策与授信登记已真实连通。本轮读取第444阶段申请CR-20261106-48F2E92CA1，确认仍registration/row_version1，来源决策未漂移。继续检查后续资料承接，发现StageActionForm保存一份不带范围的documentGate：切换申请/版本至新读取返回前仍可能沿用旧清单，读取失败只toast而门禁仍看似读取中或保留旧结果。
- 提取原DocumentStageGate与diagnoseDocumentGate至ApprovalDocumentGate，原必需资料、类型等价、待复核和驳回规则不变。清单状态明确区分loading/failed/loaded并绑定租户、subject、角色、申请ID、客商、环节、row_version、模板与重试序号；渲染时scope不匹配立即视为loading，不等useEffect清理。异步结果带原scope且卸载/切换后不更新当前结果；加载中/失败均无可用诊断，不用旧ready启用推进按钮。
- 门禁区增加读取失败说明、“重试读取资料门禁”和“刷新当前资料门禁”；失败不暴露原始网络正文。刷新/重试只读，立刻使前次结果失效，不上传、不核验、不推进申请；提交仍由原后端重新检查归属、核验状态和对象指纹。资料中心定位和独立复核规则沿用现有实现，未改审批权限或后端门禁。
- 新增5项测试覆盖已通过清单在申请/版本/身份/重试范围变化时即时失效、失败与加载区分、初始缺失与待独立核验、补件额外要求/类型等价/驳回状态、加载失败不显示旧通过诊断。最终前端60文件240测试通过（2.05秒），tsc与生产构建通过，diff检查通过。初次构建发现新测试不完整类型断言，补齐真实清单字段并将纯诊断参数收窄为实际使用的Pick字段后通过，未放宽业务规则。日志 /private/tmp/fengkong-phase445-frontend-final.log、fengkong-phase445-build-final-v2.log。
- 实际Chrome/HTTP以客户经理在既有本机隔离库填写“本机合成验收联系人”，完成原申请registration，进入document_upload/row_version2，来源MODEL-9a670c16-6254-47e5-b659-d55cc4e9467d仍保持。真实清单为0上传/0核验，页面明确缺营业执照及至少一项业务/财务/授权资料，推进按钮禁用。前往资料中心保留原客商定位。仅一次真实登记推进，未上传或伪造资料，未核验文件、未推进补件/评分/授信批准。最终复验无额外写入、pageerror和失败HTTP均0。
- 浏览器另外明确模拟第一次清单通过、刷新时503、重试延迟，再返回真实缺失清单：刷新即失效、失败明确可重试、重试加载无旧通过且推进禁用、实际缺口返回后仍禁用，全程无业务写入。最初按请求次数分配模拟响应忽略React StrictMode的两次初始读取，导致测试等不到通过；检查main.tsx确认StrictMode后改为按测试阶段分配响应，最终4次读取验证通过。不将模拟“通过”声明为真实资料核验，不将脚本超时计通过。
- 人工看初版390px截图发现审批固定双栏将办理区域挤出视口，虽然html/body的overflow-x:hidden使document.scrollWidth检查表面通过。补充实际gate及办理按钮的boundingBox范围断言，修复1100px以下审批队列/详情单列、1200px以下办理/时间线单列、680px以下表单/缺口说明单列和统计两列；子项允许收缩与来源说明换行。最终1440/390px元素完整在视口内，人工查看最终窄屏图确认可读和可操作，既有八阶段进度保持原横向浏览方式。
- 脚本 /private/tmp/fengkong-phase445-browser.cjs；最终日志fengkong-phase445-browser-final-v2.log；验证fengkong-phase445-verification.json；截图fengkong-phase445-actual-{1440,390}.png。早期browser.log/browser-v2.log保留失败诊断，browser-final.log为窄屏修复前的中间结果，不作为最终布局验收。更新已有操作说明。本轮仅前端状态与布局，无数据库或后端业务变更，不重复PostgreSQL/后端套件，不以旧PG报告证明当前前端。服务8433/5433保留，未提交或推送Git，目标active。
- 整体反思：本轮通过实际申请推进定位证据清单陈旧与故障不可恢复问题，修复了会直接影响试点办理判断的状态语义，并用元素范围验证纠正仅看页面溢出的不足。未将无材料的申请强行跑完；下一步继续按当前真实资料缺口核查资料关联、独立核验与补件返回链，本机合成演练应明确标注，客户OIDC、远程恢复、物理实例身份和独立批准仍待客户材料，不以本机模拟替代。


### 第446阶段：资料中心返回准确关联申请与过期导航抑制（2026-11-06）

- 上轮为有效进展：登记进入document_upload，当前资料缺口阻断和重试状态已验证。本轮核查往返路径发现资料中心仅能看到关联选择，没有直接返回该申请的入口，核验人/客户经理需回审批队列重新定位。沿用现有申请读取与页面状态，新增“当前关联的授信申请”与“返回此申请检查资料门禁”，不新建审批/核验流程。
- 新增DocumentApprovalReturnPanel及documentApprovalTarget。操作时并行重新读取auth/me、精确申请详情与可见申请列表，要求同tenant/subject、仍有approvals:view或*、详情与列表均匹配目标申请和客商且携带相同租户。缺失、越权、变更归属均停留原页；不回退列表第一笔，不以模板或清单状态推断审批可用。ApprovalCase类型补齐后端已有tenant_id可选字段，但当前返回校验缺tenant即拒绝。
- 面板按租户、subject、客商及申请key重建，卸载后递增请求代次阻止旧响应触发导航。App增加工作区代次，在重新载入身份/工作区和会话失效时失效旧回调，返回后设置准确case及最新详情/列表，审批页再走原资料门禁读取。未关联申请、不可见申请及无查看权限分别说明，不显示不可办理入口。文案提示离页前处理未上传文件/未提交核验意见，返回不替代独立复核或自动推进。900px及以下资料中心外层单列，衔接面板及按钮允许换行。
- 新增12项合同测试：只读审批查看者可返回且输入不变；tenant/subject/permission变化拒绝；列表缺申请、列表tenant/客商不符、详情ID/tenant/客商不符和缺tenant拒绝；已完成申请和*权限可只读查看，不声称可推进。最终前端61文件252测试通过（1.94秒）、tsc与生产构建通过、diff检查通过。日志 /private/tmp/fengkong-phase446-frontend-final.log、fengkong-phase446-build-final-v2.log。初版helper与组件仅大小写不同，在macOS大小写不敏感环境使模块解析命中.ts并缺默认导出；改为documentApprovalTarget和DocumentApprovalReturnPanel唯一文件名后通过。开发服务器曾缓存旧.ts导入导致初次浏览无法加载，最终唯一组件路径消除此缓存歧义，未重启或删除原业务服务。
- 真实Chrome/HTTP：第445阶段CR-20261106-48F2E92CA1从审批资料门禁进入资料中心，显示准确客商/申请；点击返回后仍定位该申请，重新读取真实资料缺口，推进仍禁用。1440/390px面板与返回按钮实际boundingBox均在视口内，人工查看最终桌面/窄屏截图。实际往返pageerror0、失败HTTP0、业务写入0。
- 单独明确模拟一次申请详情503，验证留在资料中心显示错误且按钮可重试；重试读取真实服务后回准确申请。另延迟真实详情响应，在等待中切换风控身份，释放旧响应后仍停资料中心，未被旧请求跳转。最终真实GET确认document_upload/row_version2，未上传资料、未新增登记/审批或推进。模拟故障只验证前端恢复，不声称客户网络故障验收。
- 脚本 /private/tmp/fengkong-phase446-browser.cjs；最终日志fengkong-phase446-browser-final.log；验证fengkong-phase446-verification.json；截图fengkong-phase446-handoff-{1440,390}.png。旧browser.log保留开发缓存导入失败，不计通过。更新既有操作说明。本阶段仅前端导航、归属合同和响应式布局，无后端/数据库变更，不重复PostgreSQL/后端全套；不将旧PG证据当成本阶段源码验收。8433/5433保留运行，未提交或推送Git，目标active。
- 整体反思：本轮补齐资料处理后回到原申请的明确动作，并防止身份变化后的旧导航抢走页面，直接推进客户试点业务闭环，没有堆叠运营模块。检查还发现DocumentCenter原有checklist/prechecks/corrections/renewalCarryover异步读取未统一按选择范围失效，切换企业/申请时存在旧响应覆盖新显示的风险；本轮返回组件已独立隔离，但未声称整个资料中心异步状态已修复。下一阶段优先处理这项证据展示与核验上下文一致性，再继续用明确本机合成资料检查独立核验/补件回路。真实客户OIDC、远程恢复、物理身份及独立客户批准依然待材料，不能用本机往返和模拟故障代替。

### 第447阶段：资料工作区范围隔离、失败恢复与窄屏清单修复（2026-11-06）

- 上轮为有效进展：实际打开并检查首页、指标、模型和审批页面，取得当前界面证据。重新读取第446阶段记录及当前实现后，按已记录的优先级处理DocumentCenter异步资料串上下文风险，没有转向新的运营模块或发布入口。
- DocumentCenter分为身份/定位范围、当前选择和实际工作区三层。租户、subject、角色、权限、企业身份或入口定位变化时重建选择；客商、申请、模板、重试次数或所选申请row_version变化时重建工作区。文件、补件、核验选择、意见及全部读取状态同步隔离，不依靠延后的effect清理旧可操作内容。入口focus不再因客商目录刷新反复覆盖用户手动选择。
- 清单、预检、补件/版本差异、续授信承接读取均加入存活及同类请求序号检查；StrictMode清理使旧序号失效，避免首次双读取复用相同序号。读取开始清空对应结果，旧范围/旧次序结果不能更新当前状态；补件loading、失败、真实空列表明确区分。失败区列出具体缺失证据并提供重试，重试重建当前工作区且说明会丢弃未提交编辑。已有上传/核验/关联/承接完成后检查工作区存活，不再以旧回调修改新范围的表单、提示或发起后续资料读取。未更改服务端权限、独立复核与审批门禁。
- 真实Chrome使用8433/5433既有本机隔离环境，读取CR-20261106-48F2E92CA1资料；浏览器明确注入延迟旧模板清单及旧身份清单，返回后均不覆盖新页面。明确注入清单503后界面不保留旧清单，重试恢复真实服务；预检及补件503时明确报错，不显示“当前申请没有补件任务”，恢复真实GET后才显示实际空列表。选择合成文件但不提交，切换模板/申请清空文件选择；切换客商清除原申请，切换风控身份无上传控件。真实浏览检查pageerror=0、业务写请求=0；清单故障验证记录的两次503来自StrictMode下明确模拟，不计真实服务失败或通过。
- 窄屏截图发现原资料导航固定205px挤压正文，造成逐字换行及操作裁切。1100px以下改为单列清单，导航两列并限制自身高度，正文恢复完整宽度、取消内层限高，核验表单单列及按钮可换行。最终1440/390px清单面板与首项正文边界都在视口内，390px正文宽度大于250px，人工查看最终窄屏图。没有以document.scrollWidth单项代替实际可用性检查。
- 完整前端61文件252测试通过（2.22秒），最终tsc与生产构建通过，git diff --check通过。日志 /private/tmp/fengkong-phase447-frontend.log、fengkong-phase447-build-final-v2.log；浏览脚本fengkong-phase447-browser.cjs、fengkong-phase447-errors.cjs，最终日志fengkong-phase447-browser-final.log、fengkong-phase447-errors.log，摘要fengkong-phase447-verification.json，截图fengkong-phase447-documents-{1440,390}.png。早期browser.log因脚本错误要求只读风控身份仍有上传input而超时，改为验证控件不存在后通过；不将该超时算产品故障，也不将早期截图算最终布局验收。
- 更新既有操作说明并保存本轮上下文。本阶段仅前端状态与响应式布局，无后端或数据库结构变化，不重复后端/PG全套验收，不以第441阶段旧报告证明当前源码已通过PG发布门禁。未提交或推送Git，保留8433/5433供查看。
- 整体反思：本轮消除资料读取和未提交编辑跨业务范围串用的真实风险，直接服务客户试点办理，未降低资料与发布门槛。当前本机样本没有资料上传/独立核验/补件完成证据，不能声称完整授信闭环验收；续授信承接与版本比较本轮仅实现同等请求隔离，未进行新的真实续授信业务验收。下一步优先在明确标注的本机合成资料上验证上传—他人核验—要求补充—替换复核—返回门禁，检查默认通过的核验表单是否会诱导误操作。真实客户OIDC、远程恢复、物理实例身份和独立批准仍待材料，整体目标保持active。

### 第448阶段：显式独立核验与本机合成资料退补闭环（2026-11-06）

- 上轮为有效进展：第447阶段完成资料范围隔离与失败恢复，测试和上下文已保存。本轮重新检查现有核验表单与后端规则，确认前端将未检查项默认pass并预填“已逐项核对”意见，容易诱导未经本次检查便提交。服务端原本已要求五项完整、上传人与核验人分离、verify全部pass及对象指纹匹配，本轮沿用这些规则。
- 新增documentReviewDraft纯逻辑与5项测试，检查定义完整且不重复、所有项显式选择、意见5至1000字、verify全部pass及正整数资料版本；生成独立payload且不修改调用方。核验表单每次打开均清空选择及意见，不沿用历史结论；未完成禁用全部提交，有fail/not_applicable仅可退补或驳回。真正提交前再次构建校验，避免仅靠按钮禁用。补件替换版本也须重新逐项确认。修复开始核验滚动目标不存在的问题，在资料关联文件处增加实际目标ID。补齐清单读取失败时正文不再继续宣称“正在生成”。无后端/数据库结构或权限改动。
- 在现有第434阶段本机隔离SQLite与对象目录，沿真实Chrome、HTTP和UI完成一次明确合成资料闭环，没有模拟业务接口成功：客户经理dev-manager上传SYNTHETIC-phase448-financial-V1.txt（最近一期财务报表，正文明确非真实财务/授信证据），上传者无核验按钮；风控dev-risk打开时五项及意见均空，显式选择最后一项fail并填写合成验收意见，verify禁用，实际“要求补充”产生任务；客户经理从任务“重新上传”提交V2；风控从“复核新版本”重新逐项确认并填写新的合成意见，实际核验关闭任务。
- 实际申请CR-20261106-48F2E92CA1；V1为0dc2e207-1e4a-4ac5-9f78-6c643d9eab39，V2为f2098366-3c7e-4946-abb2-fdf032a6d306；任务48c1c3aa-7446-4b6b-ac4a-9b3f4b53d88f已closed，版本链严格为上述两份，文件hash不同，上传者与核验者不同，V1 needs_supplement/V2 verified。申请仍document_upload/处理中，来源MODEL-9a670c16-6254-47e5-b659-d55cc4e9467d不变。row_version由2变4，对应原后端资料退补暂停与补件关闭恢复两次实际更新，不是审批推进；active_document_correction_ids为空且真实暂停/恢复时间均已记录。返回准确申请后仍因缺营业执照阻断，未上传模拟营业执照、未运行后续评分、授权或批准授信。
- 前端62文件257测试通过（最终1.81秒），最终tsc及生产构建通过，diff检查通过。日志 /private/tmp/fengkong-phase448-frontend-final.log、fengkong-phase448-build-final-v2.log。实操脚本fengkong-phase448-browser.cjs及browser-v2.log记录真实上传、退补、替换与复核；最终只读复验脚本fengkong-phase448-final.cjs、final-v2.log，摘要fengkong-phase448-verification.json。最终复验pageerror/失败HTTP/业务写入均0，检查持久化记录、版本链、独立身份、原申请环节与来源、资料门禁。最终截图fengkong-phase448-review-{1440,390}.png及closed-{1440,390}.png，人工查看窄屏核验表单和关闭任务。合成文本的自动预检仍有资料分类提醒，未伪装为真实客户财报或宣称预检全部通过。
- 早期browser.log因脚本exact资料类型标签不匹配而超时，未写入；修正后browser-v2完成四次真实业务写入，但最后错用客户经理按钮文案寻找风控身份禁用按钮而超时，未重跑写入。改为客户经理最终只读复验。第一份final.log误断言row_version仍2；检查真实仓储暂停/恢复逻辑与timeline后明确应为4，修正并通过最终复验。不把以上脚本错误计为产品失败或未经验证的通过。
- 操作说明与本轮上下文已落盘。仅前端变更，以真实运行后端完成本机合成业务验证，不重复后端全套或PG验收，不以旧PG工件证明当前源码。未提交或推送Git，8433/5433保留供查看。
- 整体反思：从资料读取一致性推进到实际上传—独立退补—替换—复核—返回门禁，直接补足客户试点可用性，未扩张辅助运营模块或放松发布条件。这只证明本机合成流程，不证明真实客户资料有效性、模型性能或生产交付。发现现有暂停timeline使用本地无时区字符串、恢复timeline使用UTC无时区字符串，造成同一次退补显示约八小时时差；下一阶段优先检查业务时间线/资料SLA展示的时区一致性与补件回归，然后继续可解释评分/授权办理。真实客户OIDC、远程恢复、物理实例身份及独立批准仍待材料，目标保持active。

### 第449阶段：审批/资料时间明确UTC与历史时间线保真（2026-11-06）

- 上轮为有效进展：第448阶段真实本机合成资料闭环及前端核验修复已落盘。本轮按实际发现追踪时间来源：资料退补pause使用服务器本地strftime，resume使用UTC的无时区strftime；SQLite DateTime(timezone=True)往返会丢失tzinfo，API直接isoformat导致浏览器把UTC列当本地时间。未将旧JSON时间线默认为UTC或本地后批量改写。
- 新增business_time.utc_storage_timestamp，仅用于语义已确定的系统UTC数据库列，恢复SQLite丢失的UTC标记并将有偏移时间归一UTC。审批case、Document及DocumentCorrection序列化的系统日期改用它，保留None，不改数据库结构或已有列值。审批办理/续授信、意见、会签、风控复核和退补暂停/恢复新事件均使用明确UTC ISO时间。调用方显式提供的历史occurred_at仍保留，不擅自赋予时区。
- 新增workflowTime前端格式化：明确偏移的时间线按Asia/Shanghai展示且标明北京时间UTC+8；无时区或旧格式原文保留并标“历史记录，时区未记录”，无效值不令页面崩溃。审批时间线与结束事件使用同一函数；App已有日期格式化固定Asia/Shanghai，补件SLA截止标签注明北京时间。范围限本轮审批/资料页面及相应输出，不声称所有其他模块日期契约均已审计。
- 新增后端UTC工具2项测试、审批工作流1项测试（新UTC事件、旧事件内容及调用方不变）；已有资料退补版本链测试新增实际SQLite往返日期明确UTC及pause/resume事件偏移断言。新增前端3项测试覆盖同一时刻不同偏移、未知历史原文保留、空值/无效时间。专项3 passed、84 deselected（1.97秒，未选择不计通过）；完整前端63文件260测试通过（2.00秒），tsc与生产构建通过。日志 /private/tmp/fengkong-phase449-targeted.log、fengkong-phase449-frontend.log、fengkong-phase449-build.log。
- 确认8433旧进程为本线程uvicorn后正常终止并用原第434阶段隔离SQLite/对象目录及同一readiness输入重启，当前API进程18034/session83387，前端5433沿用。未重建或清理数据库。真实Chrome/HTTP在申请CR-20261106-48F2E92CA1添加一次明确“仅本机合成时区验收”的意见，新事件2026-11-06T02:53:34.513125+00:00，页面北京时间10:53:34。原3条历史时间线逐项深比较保持不变；申请仍document_upload，row_version从4到5仅对应新增意见，未推进/批准。补件closed及资料日期输出明确+00:00，风控已核验时间从错误的02:46显示为10:46。
- 真实浏览器America/New_York与Asia/Tokyo两个上下文读取同一申请，时间线完整文本相同；1440/390px时间线边界在视口内，人工查看窄屏时间线和桌面补件截图。pageerror/失败HTTP均0；仅一次实际意见写入，无新资料核验、模型更改或审批推进。脚本 /private/tmp/fengkong-phase449-browser.cjs，日志fengkong-phase449-browser.log，摘要fengkong-phase449-verification.json，截图fengkong-phase449-timeline-{1440,390}.png及fengkong-phase449-correction.png。真实pause/resume的新格式通过自动化临时SQLite退补测试验证，没有再改第448阶段旧业务事件以制造效果。
- 整体反思：本轮解决业务证据跨服务器/浏览器时区误读，沿现有审批与资料链修复可追溯性，没有追加平行运营或交付模块。旧历史记录确实缺少时区，不能证明其精确跨事件耗时；界面明确保留此局限。下一步回到评分卡—模型—授信主线，核对资料完整度、审批最低门禁与模型输入就绪之间的说明和实际约束，避免客户把“部分资料已核验”理解为可直接批准。本机合成样本继续因缺资料阻断，真实客户OIDC、远程恢复、实例身份与独立批准仍待材料，目标active。未提交或推送Git；本轮后端输出有变，不以旧PG报告证明当前源码的真实PG发布验收。
- 最终完整后端回归：2505 passed、17 skipped、1项既有Starlette/httpx弃用警告，221.93秒；跳过不计验收通过。日志 /private/tmp/fengkong-phase449-backend.log。最终diff检查通过，操作说明及本轮上下文已保存。没有本轮新的PostgreSQL真实依赖执行，不声称SQLite回归覆盖了生产PG验收。

### 第450阶段：服务端同源资料诊断与未关闭补件阻断（实施2026-11-06，2026-11-08恢复核实并归档）

- 上轮有效进展：第449阶段已保存时区修复。本轮复核发现审批页从模板清单自行计算资料门禁，实际提交却从申请关联的所有资料判断，资料别名与历史版本可能形成不一致。新增approval_document_diagnosis供服务端只读预览与实际提交共用，保留初始/补件类型及等价政策，不把模板必需项数量当作当前审批最低要求。
- 新增GET /approval-cases/{case_id}/document-gate，要求approvals:view和documents:view，检查同租户、企业范围、资料环节和资料归属；返回清单及绑定tenant/case/party/stage/row_version的诊断，明确object_integrity_checked=false、authorization_granted=false。预览不读取对象、不更新申请或审计。提交继续逐份检查实际对象和sha256，再用同源诊断判断状态条件；未替代原角色、版本、归属、任务责任及最终授权。
- 发现旧已核验版本可能让未完成的新补件任务被忽略，新增active_document_correction_ids非空阻断；前端及实际提交均显示“未完成的补件任务”。新增真实API回归：旧营业执照与财务报表齐备并核验，新财务版本要求补件时，预览false、automate422，申请原样保持。原服务器所有关联记录的类型等价政策保留，不在本轮另行实现最新版本撤销政策。
- 前端改读服务端预览，不再保留一套类型推算规则；缺证据、换租户/申请/客商/环节/版本或不符预览标记均失败关闭。保留请求范围及旧身份响应抑制。页面区分模板完整度、当前环节资料条件、模型计算输入和最终授权，明确预览未检查存储对象；申请被他人更新时提示刷新网页取得当前版本。读取失败不保留旧通过状态。
- 新增后端4项纯规则测试及2项API测试（只读与401/403/404/409范围，旧版齐备仍被开放补件阻断），前端5项原门禁测试改为服务端证据范围、失败恢复和口径边界。专项6 passed、85 deselected（1.58秒）。最终前端63文件260测试通过（2.24秒），tsc及生产构建通过。最终完整后端2511 passed、17 skipped、1项既有Starlette/httpx弃用警告，224.17秒；恢复时确认原回归日志完整终态，未因跨天重新运行。中间完整2510测试结果早于最终开放补件阻断，不作为最终版本验收。
- 实际Chrome/HTTP读取本机CR-20261106-48F2E92CA1：服务端资料类型缺口仅营业执照，模板必需项缺口8，两种数量与解释都展示。明确模拟ready、503、版本不符及延迟旧身份响应，刷新失败和不符时均禁用推进，真实重试恢复缺营业执照阻断；延迟响应不覆盖新身份。全程pageerror=0、业务写请求=0，原申请仍document_upload/row_version5。1440/390px面板边界在视口内，人工查看最终窄屏。早期browser.log在unroute时已经处理挂起请求，再fulfill报“Route already handled”，改为只挂起一次、后续请求放行，最终脚本通过；不把测试脚本错误计为产品故障或通过。
- 最终日志 /private/tmp/fengkong-phase450-backend-final.log、fengkong-phase450-frontend-final-v2.log、fengkong-phase450-build-final-v2.log、fengkong-phase450-safety.log；浏览脚本fengkong-phase450-browser.cjs、最终日志fengkong-phase450-browser-final-v2.log、摘要fengkong-phase450-verification.json、截图fengkong-phase450-gate-{1440,390}.png。第434阶段隔离库和对象目录保留，API最终重启进程24708/session67734（此为当时状态，后续使用前需重查），前端5433。操作说明更新，diff检查通过，未提交或推送Git。
- 整体反思：本轮从界面口径追到后端绕过风险，直接加强资料—审批主链，未扩张辅助模块或用文案代替门禁。模型输入、评分、额度及授权仍独立执行，未声称资料已齐或授信可批。后端新增行为尚无本轮真实PostgreSQL执行证据，下一阶段优先将资料预览权限/只读、开放补件阻断及时间序列化纳入现有真实PG验收入口，并在本机隔离PG执行；保持脏源码/缺客户证据等发布阻断。真实客户OIDC、远程恢复、实例身份及独立批准仍缺材料，目标active。

### 第451阶段：资料门禁与时间契约纳入真实PostgreSQL必需验收（2026-11-08）

- 上轮为有效进展：恢复后先核实第450阶段原完整回归已终态2511 passed/17 skipped，补齐其阶段归档，没有重启一个已完成的测试。第450阶段业务风险修复不能仅由SQLite和浏览器替代PG证明，本轮把三个资料场景接入既有固定PG套件与必需证据列表，继续真实依赖/发布证据主线，不创建平行验收器。
- 新增test_postgres_document_gate_preview_scope_and_read_only、test_postgres_document_correction_blocks_old_verified_versions、test_postgres_document_replacement_closes_with_explicit_utc，分别复用真实API场景。借用TestCase.run仅运行setUp/tearDown，明确不调用类级SQLite初始化器，并在场景内部和结束后检查实际database.engine身份及postgresql方言，避免“标记为PG、实际SQLite”的误验收。验证权限范围、只读、旧已核验版本不能绕过开放补件、替换版本及UTC往返。REQUIRED_SCENARIOS将三者分别列为必需；新增三项合成证据测试，删除任一场景就必须拒绝。
- 确认已有私有PG集群停止，启动原授权隔离集群 /private/tmp/fengkong-phase436.dU4doP66/cluster，Unix socket位于其父目录、端口55432、TCP禁用。通过实际SHOW data_directory确认归属后，新建platform451_business_8f52d3c8、platform451_restore_8f52d3c8、platform451_migration_8f52d3c8，业务库迁移到head，恢复/迁移目标保持空库供原套件执行。没有复用或覆盖第441阶段已填充的恢复目标。
- 固定执行器真实完整PG回归147 passed、635 subtests passed、0 failed/skip/deselected/not_run，89.32秒，1项既有Starlette/httpx弃用警告；包括新三项、既有并发/恢复/迁移等全部必需场景。原始脱敏执行报告 /private/tmp/fengkong-phase451-business-execution.json，SHA256 86de1d324d7702d3169f60460946618ecac824f85eaed87ad598ddf5aa0dffc6，run_id c9ce049d-febf-4ace-b0f7-ec8fc559a827，实际UTC起止2026-11-08T07:32:14.765516+00:00至07:33:45.165170+00:00。source_before/after均763文件，hash b469c3b5c5b4d5c04cfff64040e0cb8df57bf18a0e808c31f5e13e340e9c1a0c，观测HEAD db30f6dc8b175d29fd973636afcf0a374ca35f64，tracked_inputs_clean=false；执行期间未编辑来源文件。
- 完成后独立校验原件execution_error=null，三项新场景均有setup/call/teardown通过；实际只读schema检查为head20261027_0125、difference_count0。release_context_error仍为postgres_execution_source_not_clean，未将实际测试通过包装成可发布。第441阶段旧原件按当前清单返回postgres_execution_required_scenario_missing，旧工件不改写。报告与当前源之间的脏状态明确保留，没有Git提交或推送。
- 执行器/上下文/原件绑定/发布复核专项163 passed（3.80秒）；扩大到readiness、交付包、客户材料交接/保管、对账及最终交付链回归343 passed（6.02秒），1项既有警告。日志 /private/tmp/fengkong-phase451-evidence-tests.log、fengkong-phase451-release-regression.log；真实PG日志fengkong-phase451-postgres-run.log，受控本机启动日志位于原集群父目录phase451-postgres.log。启动脚本fengkong-phase451-run.py，数据库清单fengkong-phase451-databases.json，验证摘要fengkong-phase451-verification.json，均位于/private/tmp。未再次运行整个默认后端或前端套件：本轮只变更PG测试接入与证据必需清单，已实际执行完整PG及相关证据消费者回归；第450阶段业务/前端最终回归另行记录，不混作本轮结果。
- 结束后正常fast停止本轮私有PG集群，pg_ctl status确认no server running；数据库和全部工件保留，不删除旧资料。恢复时实际发现8433/5433均已不监听，未把两天前进程记录当作服务仍在运行，也未为本轮PG验收擅自重建网页环境。本轮无演示SQLite业务写入。更新local-postgres-acceptance与上下文，diff检查通过。
- 整体反思：已将前几阶段客户办理修复带回真实PG、恢复/迁移和证据门禁，避免长期停留在UI修补或将SQLite结果代替生产数据库。当前PG结果是真实本机执行，外部客户OIDC、远程恢复、物理实例身份和独立批准仍缺材料；工作区未提交也必须继续阻断发布，目标保持active。下一阶段可把本次真实原件通过既有签名/摄取链更新本机只读诊断，检查旧报告失效和新报告仍被源码门槛阻断的显示，继续保留原件、执行时间、来源绑定与不授权发布的边界；不伪造远程CI或客户证据。

### 第452阶段：真实新旧PG原件摄取、必需场景缺失诊断与不授权展示（2026-11-08）

- 上轮有效进展：第451阶段真实147项PG验收与证据消费者回归已完成。本轮读取当前摄取和投影代码，发现验收器正确拒绝旧套件postgres_execution_required_scenario_missing，但安全投影白名单未保留该固定原因，页面只显示缺完整上下文/通用重验，未能说明应补跑当前必需场景。补入唯一固定码及前端行动说明；未知原因仍不透传，预览不增加发布权限。
- 新增后端集成测试：明确合成执行报告删除一个新必需场景，重新封套摄取仍invalid，保留对应原因、不保留observed、不展示无效执行上下文；原件字节不变、根及PG release_authorized=false。新增前端测试说明更新报告/签名时间不能补足未执行场景。相关后端202 passed（2.84秒，1项既有Starlette/httpx警告），完整前端63文件261测试通过（1.77秒），tsc/生产构建通过，diff检查通过。日志 /private/tmp/fengkong-phase452-backend.log、fengkong-phase452-frontend.log、fengkong-phase452-build.log。
- 使用实际第451和第441阶段原件，分别标source=local-postgres-phase451/local-postgres-phase441、workflow_run为其真实run_id；未声称远程CI。生成新的本机Ed25519密钥并仅保留内存，原始载荷不改写，分别签名至独立current/historical目录；本机公钥目录通过固定hash校验后传入既有build_report。该目录仅本机流程验证，不是生产或客户独立信任根。新原件摄取后保留147通过记录与真实上下文、仍source_not_clean；旧原件因required_scenario_missing拒绝、不保留observed；两份原件前后SHA256一致。另在独立explicit-tamper-test目录改动已签载荷的passed计数，摄取invalid且不产生observed，没有改写两份正式封套。
- 实际摄取目录 /private/tmp/fengkong-phase452.fjwge2zd，含local-public-key-directory.json、current与historical的postgres-business-regression.json/readiness.json、verification.json；总清单 /private/tmp/fengkong-phase452-artifacts.json。脚本fengkong-phase452-intake.py和日志fengkong-phase452-intake.log位于/private/tmp。未保留私钥，不输出秘密。当前实际执行原件仍SHA256 86de1d324d7702d3169f60460946618ecac824f85eaed87ad598ddf5aa0dffc6，run_id c9ce049d-febf-4ace-b0f7-ec8fc559a827；包装时间不修改原2026-11-08T07:32:14.765516至07:33:45.165170+00:00的执行时钟。
- 原网页服务已停，启动8433 API（进程70351/session63563）挂载current报告，另启动8434临时API（70350/session69810）挂载historical，均使用原第434阶段隔离SQLite与对象目录、AUTO_CREATE_SCHEMA=false；5433前端session15088代理8433。真实Chrome以dev-admin只读查看运营诊断，新报告显示真实执行ID、时间、763文件摘要和脏源码阻断；旧报告明确“缺少当前必需验收场景”，不显示新报告执行ID或伪造旧报告有效上下文。旧页面检查仅将release-readiness GET转发至实际8434返回，不编造接口数据；其他业务请求仍真实当前API。
- 1440/390px当前与历史诊断面板边界在视口内，人工查看最终两份窄屏截图；pageerror=0、失败HTTP=0、业务写请求=0，两个真实HTTP根及PG release_authorized均false，status均blocked。脚本 /private/tmp/fengkong-phase452-browser.cjs、日志fengkong-phase452-browser.log、摘要fengkong-phase452-browser-verification.json；截图fengkong-phase452-{current,historical}-{1440,390}.png。核实8434进程归属后正常终止，仅保留8433/5433供查看。既有发布链其他所需材料仍未挂载，不能将PG本机签名目录误作整个发布包已完成签名/保管验证。
- 操作说明与上下文已保存。仅安全诊断投影、前端指导与相关测试变更，无数据库或业务门禁变化，未重复真实PG/全后端套件；第451阶段工件仅作为本阶段摄取/UI验证输入，不声称它证明第452阶段新源码的PG验收。未提交或推送Git，整体目标active。
- 整体反思：本轮把真实执行、签名摄取和操作者修复说明连通，并证明新报告不能凭签名刷新旧执行覆盖度，没有增加平行发布入口。源码脏状态、缺客户OIDC/远程恢复/实例身份/独立批准等事实继续阻断。后续应检查现有交付材料摄取入口能否向客户清晰列出待补材料及其实际证据格式/责任边界，优先复用已有客户接入清单和诊断，避免围绕单个PG面板无休止扩展；真实材料未准备前继续可验证的本机路径，不伪造外部结果。

### 2026-11-08 网页整体预览与运行阻塞修复

- 按用户“打开网页，看看整体的效果”打开现有本机网址 http://127.0.0.1:5433/；API 8433 未更换，也未执行数据库或业务写入。
- Chrome 实际浏览风险总览、指标配置、模型实验室、决策规则、授信审批、运营监控，并查看 390px 窄屏总览。上述页面根元素均未横向溢出；浏览检查无 pageerror、HTTP >=400 或业务写入。记录：/private/tmp/fengkong-overall-preview.json，截图 /private/tmp/fengkong-preview-*.png。
- 发现第 453 阶段未验收代码中的大小写近似模块名造成 Vite 优先解析 ReleaseEvidencePreparation.ts，运营监控触发工作区恢复提示。将纯逻辑文件改名 evidencePreparationGuide.ts，并更新组件引用，重启原有 5433 前端服务清除解析缓存后实际页面恢复。
- 材料准备清单未取得后端规范时，摘要明确显示“未取得验收规范”，避免误显示 0 项。当前 API 尚未重启以载入第 453 阶段后端目录；本次没有将 453 阶段标记完成，后续仍需专门测试目录、导出和后端接入。
- 验证：前端 63 文件、261 测试通过，生产构建通过。未提交或推送 Git。
- 整体反思：视觉风格已统一，主要工作区可访问；后续产品体验应聚焦首页场景加载、配置页长表单分层和辅助文字可读性。本轮仅验证页面显示与入口，不能据此宣称业务流程或客户发布验收全部通过。

### 第 453 阶段：客户接入材料准备与可导出交接清单（2026-11-08 完成）

- 目标：将既有发布证据面板中的缺失/无效状态转换成客户可执行的材料准备指引，沿用受控 runner、adapter、摄取和独立复核流程。
- 后端只读投影从 `scripts/pilot_readiness.py:EVIDENCE_SPECS` 提供 `evidence_requirements`，即使报告未配置、损坏或过期也返回当前规范；不信任原报告伪造的 catalog 或 required flags，不修改原件。现有试点必需 5 项，生产含试点共 7 项，双可选运行时观察不算必需。
- 前端新增可折叠准备清单、试点/生产切换和真实 Markdown 下载，展示建议负责方、材料内容、既有入口及封套文件名。纯逻辑模块使用 evidencePreparationGuide.ts，避免大小写近似文件影响解析。
- 状态边界：缺行保持待补；重复报告行或规范项不判通过；过期/不可用/无效报告不继承历史通过状态；降级与 passed=false 保持复核；未知新增规范项保留通用交接指引。无规范不显示 0 项完成且禁用导出。通过仅描述“报告记录通过，仍需发布复核”。
- 导出不带原始 check reason/provenance 或私密路径，不生成证据/批准、无网络写入。明确静态 check 与真实 execute、单独备份授权、secret store 和独立接受回执的边界。
- 自动验证：`APP_ENV=development AUTH_MODE=dev ../.venv/bin/python -m pytest tests/test_release_readiness.py tests/test_pilot_readiness.py tests/test_pilot_release_gate.py tests/test_postgres_business_evidence.py -q`，157 passed、1 个既有 Starlette 弃用告警，2.51s。最初默认 OIDC 及 APP_ENV=test/dev 配置导致测试收集失败，改用显式允许的 development/dev 后完成验证；未放宽认证策略。
- 前端 64 文件、269 测试通过，2.19s；生产构建通过。新增测试覆盖规范变更、缺行、失效报告、降级、重复、脱敏、缺失规范和未来新项。
- 实际 Chrome 验证当前 API8433/前端5433：试点5/生产7项，生产 Markdown 文件下载成功，1440/390px无横向溢出；无 pageerror、HTTP失败或业务写入。另用明确合成 GET 响应验证 unavailable/stale 不复用 passed，非客户验收结果。
- 日志 `/private/tmp/fengkong-phase453-{backend,frontend,build,browser}.log`；浏览证据 `/private/tmp/fengkong-phase453-browser-verification.json`；截图 `/private/tmp/fengkong-phase453-preparation-{1440,390}.png`；真实下载 `/private/tmp/fengkong-phase453-preparation-production.md`。截图已人工查看，Markdown已读取。
- 已重启本机 API8433（进程73710，session52930）载入新投影，继续使用既有隔离SQLite和452签名报告；前端5433继续运行（session24280）。未启动PG、未写入客户环境、未提交/推送Git。451实际PG结果仅作历史执行/摄取输入，不证明453源码已执行完整PG回归。
- 整体反思：本阶段完成从缺失提示到实施交接的一步，服务于试点可用性；没有再增加独立运行台。外部OIDC/备份、受控runner和独立批准仍未提供，清单不能解除门禁。下一步核对首页客户演示场景及核心业务入口的实际加载瓶颈，优先修复阻碍试点使用的事实问题，避免继续堆积治理面板。
- 下一阶段排查补充：实际并发只读请求首页四个API均200，overview0.432s、value-dashboard1.745s、champion-challenger1.419s、post-credit-alert0.257s（本机单轮观测，非性能SLA）。记录 `/private/tmp/fengkong-phase453-home-probe.json`。当前首页 `Promise.all` 将四个独立区块捆绑更新，一个慢/失败请求会阻止其他成功区块展示；没有证据证明后端不可用。下一步应优先隔离各展示区块加载与错误、保留真实缺失状态，再用延迟/失败浏览测试验证，避免凭截图加载中就推断系统故障。

### 第 454 阶段：首页独立加载、局部恢复与身份范围校验（2026-11-08 完成）

- 上轮分类：第453阶段属于已完成并验证的进展，当前继续推进客户试点可用性；外部客户材料缺失没有阻止本地修复实际可用性问题。
- 事实输入：453实测首页四个API均200、耗时不同；SalesDemoHome使用Promise.all一起更新四区块，其中任一慢/失败会阻塞全部内容。此次未修改后端计算、评级规则、证据口径或发布门禁。
- 实现：首页场景、固定回放看板、双模型比较、贷后预警使用独立只读加载状态；成功先展示，失败局部说明且可单独重试，20秒超时进入可恢复状态并取消请求。两类治理示例不再互相等待。场景证据未取得时保留占位并禁用开始演示，不伪造零值/通过结论。
- 请求生命周期：四个既有GET及审批详情读取接受AbortSignal；卸载、重试、身份变更取消旧读取，忽略已失效响应。API通用fetch在主动取消时保留取消错误而不派发断开事件，真实连接失败仍派发connected=false。新增5项测试覆盖四入口信号透传与取消/连接失败区别。
- 浏览验证发现真实缺陷：风控角色切企业客户时旧审批编号导致GET CR-20261106-48F2E92CA1返回403，后端正确阻断。修复切换时清空审批选择及资料/贷后/指标导航焦点；审批详情只读取当前列表存在项，在工作区加载中停读，并检查请求epoch及取消。工作区初始加载在me、列表、失败和finally阶段均检查epoch，防止较旧请求覆盖新身份或错误解除新请求busy；refreshCases也检查调用所属epoch及当前列表成员。首页按tenant/subject/client scope重新挂载。
- 正常及异常浏览验证：真实本机API8433/前端5433四区块可显示；人为延迟看板时其他区块先显示；合成503只影响所在区块，重试只重新请求对应API；实等20秒验证超时恢复。合成旧/新scope标记验证旧响应不会覆盖新身份，切企业客户隐藏跨企业样本。1440/390px根元素无横向溢出，截图人工检查。
- 独立快速切换验证：真实admin/risk/client角色切换时，分别延迟旧me、旧申请列表及注入旧me错误；当前身份/展示不被覆盖、无旧错误notice，最终不再出现403。上述注入均仅用于本机UI回归，不是客户环境结果。
- 自动验证：前端65文件、274测试通过（2.04s），生产构建通过（148ms）。最终完整浏览回归无pageerror、无业务写入；正常基线无HTTP失败，完整回归只有明确注入的两个503；独立scope回归只有注入旧me的一个503。中间回归捕获的403促成实际修复，另一次看板等待超时未作为通过证据；最终固定源码重新完整验证通过。
- 证据：`/private/tmp/fengkong-phase454-{frontend,build,browser,scope}.log`；`/private/tmp/fengkong-phase454-browser-verification.json`、`/private/tmp/fengkong-phase454-scope-verification.json`；脚本`/private/tmp/fengkong-phase454-{browser,scope}.cjs`；截图`/private/tmp/fengkong-phase454-{home-ready,independent-loading,home-1440,home-390}.png`。运行服务端口未变化，未启动PG、未修改业务库数据、未提交或推送Git。本阶段前端改动没有重跑完整真实PG，不将451历史结果冒充当前源码执行验收。
- 整体反思：回到客户进入平台的主路径，以真实故障和异步范围问题为依据改善体验，没有继续扩建运营面板。第453的材料清单及发布门禁保持原边界；客户OIDC/备份、受控runner、独立批准仍未提供，不能声称全目标完成。
- 下一步：核对客户试点从固定样本演示到实际租户数据准备、模型配置、评级解释及授信申请的衔接是否清晰；先验证既有入口与状态隔离，再补实际缺口，避免只扩展展示或治理功能。

### 第 455 阶段：固定路演到当前客商分析的明确衔接（2026-11-08 完成）

- 上轮分类：454已修复并验证首页独立加载及身份范围，属于有证据的进展。本轮回到客户试点主路径，检查从演示到实际租户资料、模型分析和申请准备的衔接。
- 事实缺口：首页决策路径按钮只有onNavigate(target_page)，没有客商/模型上下文；直接打开模块容易使用默认企业或默认模型，也容易混淆固定样本结论与当前租户业务。
- 实现：演示剧场增加“使用当前客商验证”，客商和模型均需主动选择，初始为空；仅列当前租户有效客商，排除归档及其他租户行。模型目录通过既有GET /models读取，支持超时/错误重试和空目录说明；目录元数据不当作租户运行版本，选项不展示易混淆的基线版本。
- 传递边界：新入口只传counterpartyId/modelKey，根组件再次检查工作区epoch、权限及客商成员关系，清除旧资产/供数/决策草稿定位，然后进入现有模型分析。没有传演示输入、结果、评分、建议额度、账期、哈希或版本。分析仍由现有后端读取当前资料、解析当前租户运行资产并计算，资料或版本不可用继续阻断。
- 权限：需要counterparties:view、models:view、ratings:view、indicator_data:view四权限。只有models:view等演示权限的身份仍可查看固定演示，但新入口显示缺少权限说明，不显示选择器或动作。没有放宽后端权限与发布门禁。
- 新文件：SalesDemoTrialHandoff.tsx、salesDemoTrialTarget.ts及其8项测试；api.models追加可选AbortSignal，既有调用不变，取消测试新增该入口。
- 自动验证：前端66文件、283测试通过（2.38s），生产构建通过（134ms）。本轮未改后端，未重复完整后端/PG执行，也未用451历史PG证明455源码通过实际依赖验收。
- 实际本机Chrome端到端：dev-risk先运行固定制造业演示（cp_manufacturing_supplier_001），主动选择不同的当前客商cp_pharma_watch_001和general；POST /ratings/trace仅含counterparty_id/template_key，得到当前租户QA438-1793865951489运行模型分析（91.2/AA，225万/30天仅模型建议）。再进入该客商资料准备、返回同客商重新分析、进入既有沙箱准备决策请求。未执行决策或创建申请，未改变当前资料门禁与审批阶段。此为既有本机合成业务夹具，不是客户生产结果。
- 权限/错误浏览：真实dev-integration可看演示但不显示新办理动作；合成/models 503及空目录均不可办理，不回退到演示版本，不影响固定演示展示；真实risk切manager后选择清空且需重新核对。1440/390px无横向溢出，截图已人工查看。
- 最终完整端到端无pageerror、HTTP失败或业务写入；目录错误回归只有明确注入的/models 503，无业务写入。记录 `/private/tmp/fengkong-phase455-{frontend,build,browser,directory}.log`，验证JSON `/private/tmp/fengkong-phase455-{browser,directory}-verification.json`，脚本同名前缀`.cjs`；截图`/private/tmp/fengkong-phase455-{handoff-1440,handoff-390,actual-analysis,request-prepared,empty-directory}.png`。
- 文档：已将入口目的、权限、传递范围和后续办理顺序补充到customer-pilot-release-runbook.md。未提交/推送Git；本机API8433、前端5433继续运行，PG未启动。
- 整体反思：此阶段补齐固定展示到真实工作区选择的关键一步，复用现有资料准备、分析、决策及审批入口，没有再建一套评分/授信流程。试点可用性继续改善，但客户受控OIDC/备份、签名材料和独立批准仍未提供，总目标未完成。
- 下一步：核对新入口所依赖的“可见模型目录”与实际租户运行可用模型之间的差异，验证不可用版本/模型、输入缺失时既有分析与供数提示是否可恢复；同时检查受控验收文档是否能复用完整业务路径，不将本机浏览成功升级为发布依据。

### 第 456 阶段：租户分析目录、运行元数据与治理基线隔离（2026-11-08 完成）

- 上轮分类：455已实现并验证固定路演到当前客商分析的明确衔接，属于进展。本轮核对模型实际可用性，继续服务客户试点主路径及证据口径一致性。
- 事实问题：旧GET /models仅列DemoRepository模板并返回平台治理配置，而评级按TenantRuntimeAssetResolver解析租户覆盖、固定版本及依赖。仅用旧目录容易提供当前租户不可用模型，也漏掉固定的非模板模型；ModelLab原来同时依赖平台元数据和租户计算链，无平台基线时会因平台404阻断可用分析。
- 后端：新增只读GET /ratings/models及/ratings/models/{template_key}。目录复用resolve_rating，对依赖暂停/授权排除/版本缺失保持unavailable，旧路径降级明确标识；仅返回稳定错误code，不复制异常详情。返回input_checked=false，不检查客商输入、不执行评级、不授权发布。候选key收集方法由决策契约复用，当前租户私有绑定不流入其他租户目录。
- 元数据：提取model_metadata共享既有公开字段，保持旧平台接口语义。新分析元数据返回租户模型配置、完整解析快照和可选平台治理基线；只有models:view+ratings:view可读取，仍执行模型/依赖及在役风险门禁。
- 前端：试点入口及ModelLab使用新分析目录，目录租户错配时不显示/使用模型项；不可用模型不能选择且给出修复说明。ModelLab使用租户运行元数据解释计算，单独保留baselineModel给平台治理候选；无基线时不生成平台候选、不冒用租户配置。元数据与trace的租户、模型key、模型版本及graph哈希不一致时整组结果保持不可用并支持重新加载；无静默切换到其他模型。
- 界面检查发现窄屏原结果区仍固定4列，虽无页面横向溢出但分数被裁切。新增1100px两列/600px单列布局及内容换行，实际390px重新检查卡片scrollWidth/clientWidth及截图，99.9等分数、额度完整显示。
- 后端验证：runtime-assets+decision-api 43 passed、13 subtests（7.66s）；tenant-assets+model-weight+threshold+impact 31 passed、95 subtests（5.93s）；既有平台元数据/计算链/治理发布/固定审批版本API回归5 passed（2.85s）。合计79测试、108子测试，各有1个既有Starlette弃用告警。新增4项后端测试覆盖租户覆盖/无写入、依赖暂停与异常脱敏、固定非模板模型无治理基线、跨租户绑定隔离及权限。首轮一项夹具漏填updated_by失败，补齐后全通过，未放宽数据库约束。
- 前端验证：67文件、292测试通过（2.28s），生产构建通过（132ms），相关diff --check通过。新增元数据匹配、缺失观测、租户/图/版本冲突、可选治理基线和分析目录选择测试；取消测试覆盖新目录入口。
- 实际业务浏览：API8433既有本机合成业务库，完成固定演示→主动选南京康泽/general→实际计算链→资料准备→返回分析→只准备决策请求；权限边界仍生效。最终独立证据使用`/private/tmp/fengkong-phase456-business-browser.cjs`及`/private/tmp/fengkong-phase456-business-browser-verification.json`。初次复用455脚本导致其未签名预览图/验证JSON被重新生成，不能将这些预览视为不可变历史执行原件；本轮随后改用456独立前缀保存最终证据，未改PG原件或签名封套。
- 异常浏览：明确合成只读响应覆盖不可用模型、错租户目录、元数据graph冲突、缺失平台基线；不可用项不出现于选择器、外租户名字不展示、冲突不显示结果、无基线不显示平台候选。恢复实际API后分析及平台基线显示正常。此注入不是外部验收。
- 额外真实本机隔离验证：通过既有测试夹具及maker/checker API建立general租户覆盖，复制独立SQLite至`/var/folders/s_/_pl0x4154q30sn2w67_39z900000gn/T/fengkong-phase456.1cce10vy/isolated-runtime.db`；fixture `/private/tmp/fengkong-phase456-fixture.json`，override c8d6c723-9363-4fe0-80b7-5e350f82e678。实际第二API8434与真实浏览转发证明目录/分析为tenant-v1、overdue_rate=0.07，治理基线MCR-20260711-001未混用。没有虚构JSON替代这组结果，也未改当前8433业务库。浏览脚本一次在已输出断言成功后因关闭context时仍有转发请求产生TargetClosed错误，已改为等待route清理后重新完整运行，最终进程exit0。
- 浏览证据：`/private/tmp/fengkong-phase456-{browser,business-browser,override-browser}-verification.json`；日志`/private/tmp/fengkong-phase456-{backend,model-regression,api-regression,frontend,build,browser,business-browser,override-browser,fixture}.log`；截图同前缀`unavailable-catalog`、`metadata-mismatch`、`no-baseline-{1440,390}`、`actual-override-{1440,390}`、`actual-override-summary-390`、`business-*`，关键图已人工查看。最终三组浏览均无pageerror、HTTP失败或业务写入。
- 临时API8434（PID83737）已停止并保留隔离夹具；当前API8433重启为PID82823/session79153，前端5433不变。PG仍停止；这些SQLite/浏览结果不证明456源码已通过真实PG或客户OIDC/备份验收。未提交或推送Git。
- 整体反思：此次用同一租户运行解析器贯通目录、分析和后续执行，收敛了平台模板与租户运行配置的语义差异；没有新增平行决策引擎。456的目录成功仍不等于客户资料达标或允许发布，客户受控材料和独立批准尚缺，目标继续有效。
- 下一阶段：将新增目录/元数据的只读、版本隔离和不可用依赖场景纳入固定真实PostgreSQL业务套件并执行，保存当前源码观测和原件；不能只累积前端/SQLite验证而弱化真实依赖验收主线。

### 第457阶段：租户模型场景纳入固定真实PostgreSQL验收（2026-11-08完成）

- 上轮分类：网页检查产生实际Chrome截图及请求/错误观测，属于验证进展。已按用户要求打开http://127.0.0.1:5433/；1440px首页、指标配置、模型实验室、规则页和390px首页未发现根元素横向溢出、pageerror或HTTP失败。只读浏览，没有改业务数据。证据`/private/tmp/fengkong-ui-overview.json`及`fengkong-ui-{overview,indicators,models,rules,mobile}.png`，关键图已查看。视觉上指标表单仍有原生输入框、模型说明较长，保留为后续可用性事项，本轮回归真实依赖验收主线。
- 固定套件新增4个具名PG桥接场景：租户覆盖/只读及计算链一致、暂停依赖/异常脱敏、无平台基线的固定自定义模型、跨租户目录隔离/权限。复用456共享业务测试，手动TestCase.run避免setUpClass切换SQLite；实际TestClient及setUp前后/结束PG引擎身份断言。外层PG夹具负责清理，不替换数据库约束或计算实现。
- REQUIRED_SCENARIOS新增四项各1次；新增逐项移除的合成门禁测试，明确缺失即拒绝，不将单元夹具作为实际验收。readiness/release gate回归161 passed（2.73s、1个既有Starlette警告）；上下文、复核交接、保管、归档、对账及bundle验证135 passed（2.05s）。相关diff --check通过。
- 真实依赖：启动既有本项目私有PG17.11集群前确认未运行，启动后核对data_directory及listen_addresses为空。为457新建business/restore/migration三个数据库，后缀400f3535；从零迁移business，不复用已填充恢复目标。实际执行固定CLI，无执行中源码修改，151 passed、635 subtests、零失败/跳过/未运行/漏选，89.65s；四项新增场景setup/call/teardown均通过。源码前后774文件、hash c653315b6729bcbbc91b3d9ece2beb982b118f25ecbc002c5199996ccd22ae36相同，且独立核验时仍相同。
- 实际run_id b41cce8e-966f-4c9c-9221-f0e725fa11e8，UTC2026-11-08 08:30:07.823594→08:31:38.502433；HEAD db30f6dc8b175d29fd973636afcf0a374ca35f64、tracked_inputs_clean=false。execution_error=null，但release_context_error明确source_not_clean，未提交/推送Git、不放宽门禁、不宣称客户受控验收。迁移检查20261027_0125、ORM差异0。
- 原件`/private/tmp/fengkong-phase457-business-execution.json` SHA256 2b8903b905b31ea6399f78ba2586b6f5733ac005434e0b30582c71eedd6c7093；核验`/private/tmp/fengkong-phase457-verification.json`；独立执行/核验脚本`/private/tmp/fengkong-phase457-{run,verify}.py`；数据库清单`/private/tmp/fengkong-phase457-databases.json`；日志`/private/tmp/fengkong-phase457-{gates,custody,postgres-suite,verification,postgres}.log`。451原件SHA仍86de1d324d7702d3169f60460946618ecac824f85eaed87ad598ddf5aa0dffc6，当前校验正确返回required_scenario_missing，没有回写旧报告。457原件核验前后字节一致。
- 已停止PG并保留隔离数据。API8433/前端5433及原业务SQLite未更换；当前挂载的452 readiness仍关联451历史执行，不冒充457新结果。文档更新不属于运行源码输入，不能改写已观测摘要。
- 整体反思：本阶段把客户从路演进入真实模型分析时依赖的租户版本与权限不变量，接回原有真实数据库验收和统一发布门禁，没有新增平行评分/发布路径。测试通过证明本机实现可运行，仍未证明客户OIDC、远程备份及独立受控执行可用；目标继续有效。
- 下一阶段：通过既有证据摄取流程接入457新原件，验证旧证据缺场景与新证据源码不干净的不同阻断在当前API/运营界面准确呈现；保持原始封套、报告与独立信任链语义，不用本机临时签名冒充客户批准。随后围绕客户试点关键任务继续收敛界面信息和表单一致性，避免只增加治理说明。

### 第458阶段：新PG原件摄取、实际运营诊断与缺场景误报修复（2026-11-08完成）

- 上轮分类：457在全新隔离PG数据库执行151项/635子检查并保留不可变原件，属于进展。本轮将其接回既有摄取和运营流程，核验客户试点人员看到的原因是否与实际证据一致，没有新增发布路径。
- 摄取：复用evidence_envelope.build_envelope、pilot_readiness.build_report及release_readiness.load_release_readiness，将457原件作为current、451原件作为historical。仅用本机内存临时Ed25519私钥和明确标注local-isolated-validation-not-customer的公钥目录，不落私钥、不冒充客户/CI签名。新目录`/private/tmp/fengkong-phase458._n0yjus6`，两份原始业务执行字节/hash保持不变；明确篡改封套计数被拒绝，未生成可发布结论。
- current摄取结果source_not_clean，保留run_id b41cce8e-966f-4c9c-9221-f0e725fa11e8及真实执行观测；historical结果required_scenario_missing，拒绝保留未经当前清单采纳的执行观测。两者release_authorized=false、blocked。已有其余客户证据仍缺，不生成占位通过材料。
- 实际浏览捕获误导：历史报告原件含上下文，但缺必验场景会使摄取不提供observed；投影对None再次判断，把context_missing和required_scenario_missing同时展示。修改backend/release_postgres_projection.py：仅在非passed、保留缺场景诊断且context为None的情况下，不再推断原件缺上下文。真正缺上下文/无效/变更/过期及passed项的检查保持；缺场景仍阻断、没有授予发布权限。
- tests/test_release_execution_projection.py将旧报告场景参数化覆盖原资料场景及四项新增租户场景，逐一要求只保留缺场景诊断并保证原封套不变。最终readiness/签名信任/PG绑定与复核/执行投影143 passed（1.51s，1个既有Starlette弃用告警）；PG原件校验和发布门禁94 passed（2.13s）；前端67文件292测试通过（1.86s）。修复前139项通过但实际截图仍发现误导，故不能用通过测试代替产品语义核验。
- 实际API8433挂载current，临时API8434挂载historical，均使用既有本机业务SQLite和只读运营接口。Chrome真实GET对照并非合成JSON：1440/390px面板边界正常、无pageerror/HTTP失败/业务写入；旧报告只有缺场景提示，不混入新run_id，current真实run_id及阻断正确。修复后重新完整运行，exit0，转发请求关闭前等待unrouteAll。关键截图已人工查看。
- 原始摄取脚本`/private/tmp/fengkong-phase458-intake.py`与日志同前缀-intake.log；映射`/private/tmp/fengkong-phase458-artifacts.json`；目录内verification.json及current/historical原始封套、readiness，明确篡改目录单独保留。初次浏览及截图保留phase458前缀，最终修复后证据另用`/private/tmp/fengkong-phase458-final-browser.cjs`、-browser.log、-browser-verification.json、-current-{1440,390}.png、-historical-{1440,390}.png，不覆盖初次观测。
- 独立HTTP核验`/private/tmp/fengkong-phase458-final-verify.py`及-final-verification.log；目录内final-verification.json和current/historical/actual-api-projection.json保存最终响应及原件hash一致检查。相关diff --check通过。当前源码774文件hash287a01c1b7e56b034d50d3bb99b5ea0f5be424562895c451d7a2e3e999e470c8，已不同于457运行源码；457结果只证明其原始固定输入的执行，不宣称本轮投影改动完成了全PG回归。
- API8433最终PID88713/session28730继续服务current新报告；临时8434最终PID88712/session37577已停止。前端5433继续运行；PG未启动、业务SQLite未变更，未提交/推送Git。
- 整体反思：本轮把真实数据库证据接回原有产品入口并通过实际截图纠正诊断语义，增强客户可理解性而未降低门禁。尚缺客户受控OIDC/备份/独立批准及干净提交执行；这些不能靠本机签名或不断重生报告完成。目标继续有效。
- 下一阶段：回到客户试点核心配置任务，优先统一指标评分卡表单与规则页面的控件/字体及布局，核查真实选择指标、分箱、权重填写时的信息层级与可恢复操作；先解决实际使用障碍，避免仅累积验收说明。继续保持证据驱动发布主线和阶段上下文记录。

### 第459阶段：指标评分卡表单与窄屏分箱配置体验（2026-11-08完成）

- 上轮分类：458已摄取真实PG原件、修复缺场景误报并完成实际运营页验证，属于进展。本轮回到客户试点的核心配置工作，不新增治理面板或替代评分路径。
- 实际基线：Chrome选择现金短债比后，1440px分箱816/816px；390px分箱可见342px、内容660px，填写标签/分数/WOE需横拖。基础输入框clientHeight仅24px。证据`/private/tmp/fengkong-phase459-before.cjs`、-before.log、-before-{1440,390}.png。
- 表单：在现有scorecard-workbench范围统一input/select/textarea字体、14px字号、40px最小高度、圆角边框、焦点、禁用及只读样式；不全局覆盖其他模块。基础字段允许收缩，指标权重区加宽，窄容器summary分两行显示指标身份及权重，移除按钮独立保留。目录按钮统一字体，选中项明确“已添加”；搜索增加可访问名称，无匹配时有实际空状态；空设计指引改为“从指标目录选择指标”，适用手机纵向布局。
- 分箱：binding-editor使用容器查询；宽度<=700px将连续区间/离散枚举/缺失箱变为卡片，显式标注边界或枚举、标签、分数及可选WOE。宽屏保留表格。输入aria-label继续关联指标/箱号，评分和权重数据结构、API及独立复核/发布流程未修改。
- 真实编辑回归发现：必填分数清空时保存按钮原来仍启用，点击后save内部才拦截。现直接复用既有assessScorecardDraft的结果禁用保存，并通过title和aria-describedby关联现有填写说明；原保存函数和服务端校验保持。明确0仍是有效分数，WOE和边界空白保留可选/无界语义，未自动填零或调整权重。
- 实际Chrome主流程：真实8433目录、现金短债比与经营异常布尔指标，仅在浏览器编辑；验证空分数阻止保存、0合法、权重2.5保持、WOE空白、false/true实际枚举与说明、重复添加禁用、无搜索结果提示。1440/1024/390px两类分箱均scrollWidth<=clientWidth，根元素无横向溢出，输入宽>=50px、高>=38px（含边框后40px）。无pageerror、HTTP失败或业务写入。脚本`/private/tmp/fengkong-phase459-browser.cjs`，最终日志-browser-final.log，结果-browser-verification.json；初次浏览捕获保存按钮问题的-browser.log/-failure.png/-failure.txt保留。
- 键盘/权限：真实Tab可从分数进入WOE；dev-auditor可搜索，但指标添加、名称编辑和保存均禁用。首轮脚本reload时initScript将角色重置admin，导致断言失败；修复测试初始化只在token缺失时设置admin后重新执行，最终exit0。脚本`/private/tmp/fengkong-phase459-access-final.cjs`、-access-final.log、-access-verification.json；原失败脚本/日志保留，不将其当系统权限漏洞。全程无业务写入。
- 截图`/private/tmp/fengkong-phase459-{numeric,boolean}-{1440,1024,390}.png`及-mobile-weight.png；1440与390图、手机权重图已人工查看，字段/分数完整。前端最终67文件292测试通过（2.10s）、生产构建通过（137ms），相关diff --check通过。未为纯样式新增镜像单元测试，使用实际交互与尺寸观测验证。首次build误在项目根而非frontend执行失败，改正确目录后构建通过；日志-build.log与-build-verified.log分开保留。
- 当前API8433/前端5433不变，PG和临时8434未启动，未修改业务SQLite、证据原件或签名材料，未提交/推送Git。本轮前端改动未执行完整PG验收，不将457历史结果冒充本轮源码验收。
- 整体反思：本阶段改进客户实际配置指标、分箱和权重的主任务，与最终可用的评级/授信产品目标一致；布局变化不代表评分政策有效、客户输入达标或允许发布。客户受控OIDC/备份、干净提交验收和独立批准仍缺，目标继续有效。
- 下一阶段：在独立本机业务夹具验证评分卡从保存草稿、独立复核到绑定模型及结果解释的界面衔接，优先修复流程中真实阻断或丢失配置问题；不能仅以本轮“未点击保存”的浏览编辑验证宣称完整业务闭环。

### 第460阶段：评分卡实际保存/复核衔接、未保存配置保护与验证入口（2026-11-08完成）

- 上轮分类：459通过真实浏览完成分箱/权重编辑及宽窄屏修复，属于进展，但尚未点击保存。本轮使用全新隔离本机SQLite和真实业务API验证保存、复核、发布及后续绑定衔接，继续服务核心配置主路径。
- 隔离夹具：`/private/tmp/fengkong-phase460._j_n8iw4/isolated-business.db`，全新IsolatedTestDatabase建立表结构并seed租户/客商/指标/规则后复制，非客户/非PG/非迁移验收。fixture脚本`/private/tmp/fengkong-phase460-fixture.py`，清单-fixture.json及日志-fixture.log。临时真实API8434（PID91930/session32048）只指向该库与同目录objects。Chrome将所有/api/v1请求转发到8434，保留真实请求/响应，非合成JSON；未向当前8433业务库执行写入。
- 实际发现配置丢失：首次创建LOCAL_UI_460，分数75；编辑改70后转变更治理，提交按钮正确因未保存禁用，但再点击同一草稿“编辑”会loadDraft重新载入服务端75，静默丢掉本地70，最终独立发布仍为75，实际断言失败。失败业务数据、日志和截图保留，没有改写为成功或删除演练记录。
- 修复IndicatorCenter.loadDraft：有已保存草稿的未保存修改时，回同一记录只切回设计、不重载定义和原因；尝试打开其他草稿时保留当前编辑、回设计并提示先保存或显式新建清空。无未保存修改的加载行为不变；保存/复核API和行版本门禁未改。
- 修复后使用新编码LOCAL_UI_460_R2完整重跑：UI保存75/权重2.5、编辑改70、切变更治理确认未保存不能提交、回编辑保留70、更新保存、提交复核；创建者没有自审批准按钮，切换另一dev-risk身份填写意见后批准发布。实际已发布资产358c36d3-3f12-477e-a46e-a42343ef0bdd，config_hash 9f198412524288434016736e68c35a1a5cced08036a76bd0a8e3fcd1828ee27b，分数70/权重2.5正确保留。两份评分卡均仅本机合成演练，不作成熟政策声明。
- 产品衔接：已发布资产卡新增下一步说明和具备manage权限时的“配置开发验证”按钮，固定所选asset.id进入开发验证的运行与证据视图，清空前一个评分卡的显式validation_policy_id，沿用原有匹配/默认策略解析；不自动运行、不生成批准、不替换模型。说明须先固定样本并独立批准，再绑定模型及通过比较等门禁。只读角色只看说明，不显示运行入口。
- 真实衔接验证：点击R2资产进入开发验证，实际选择值就是其asset.id，缺样本时运行仍禁用；1440/390px无根溢出。转模型实验室选R2评分卡，界面明确没有可绑定批准证据；创建LOCAL460-BOUND-DRAFT-R3成功，固定资产id及完整配置hash与实际发布一致；缺验证/比较证据时提交审核禁用，GET平台在用模型仍为原generic_weighted，未发布模型、未冒充端到端界面上线成功。
- 无障碍细节：浏览自动化发现select隐式label包含动态option文案，精确名称不可稳定定位。为开发验证的已发布评分卡选择器和模型治理的评分卡资产选择器添加稳定aria-label。两次前期handoff等待失败的日志/截图保留；最终verified-handoff脚本在修复后完整exit0。首次还发现脚本使用.model-change-list而实际类为.change-list，修正最终选择器，未把测试定位错误当产品缺陷。
- 自动验证：后端评分卡治理、输入口径及模型绑定40 passed、2 subtests（9.62s，1个既有Starlette告警），包含完整API自定义供数、评分卡验证独立批准、模型比较/发布、执行及后续新版评分卡不替换冻结单笔/批次解释链。此完整正向链使用独立测试夹具，不能冒称本轮R2界面模型已经发布。前端最终67文件292测试（2.14s）、生产构建（139ms）通过，相关diff --check通过。
- 实际浏览证据：`/private/tmp/fengkong-phase460-final-publish.cjs`、-final-publish.log、-final-publish-verification.json；衔接`/private/tmp/fengkong-phase460-verified-handoff.cjs`、-verified-handoff.log、-verified-handoff-verification.json。最终两组无pageerror/HTTP失败；业务写入仅为隔离库明确保存/更新/提交/复核/创建模型草稿，绝不描述为“无业务写入”。截图-final-published-before.png、-validation-handoff-{1440,390}.png、-binding-blocked.png已查看；首次失败-publish-failure.*和-handoff-failure.*等保留。
- 最终模型草稿ee016fb5-9a1c-45aa-859b-f3c6e5b5ca64，状态draft。临时8434已停止，隔离库保留；当前API8433/前端5433与458报告不变。PG未启动、未更改原始执行报告、未提交/推送Git。当前前端改动没有执行完整PG，不扩大457历史验证的适用源码范围。
- 整体反思：本轮从实际保存及复核路径发现并修复真实丢配置问题，明确评分卡发布与模型上线间的验证边界，并复用原治理流程；没有为演示方便绕过监督验证、比较或独立批准。客户受控OIDC/备份和干净提交验收仍缺，不能靠本机演练解除，目标继续有效。
- 下一阶段：在同类隔离合成夹具推进界面开发验证的训练/验证/OOT快照选择、预检、证据固化与独立批准，再核对模型绑定对证据版本的实际选择；验证字段/控件一致性与缺材料引导，保留原门禁，不用降低比较政策来强行获得发布成功。

### 第461阶段：实际界面三集合验证、独立批准与模型证据绑定（2026-11-08完成）

- 上轮分类：460通过隔离实际写入修复未保存草稿丢失，并验证评分卡发布与缺证据模型阻断，属于进展。本轮补齐界面训练/验证/OOT预检、固化、独立批准及绑定链，不将配置草稿视为上线成功。
- 隔离环境：用sqlite只读backup复制460夹具至`/private/tmp/fengkong-phase461.b1wr41bk/isolated-business.db`，460数据库不回写。脚本`/private/tmp/fengkong-phase461-prepare.py`，清单-fixture.json。临时API8434 PID94614/session97764指向461库/objects；所有浏览/api/v1请求真实转发该API，无合成响应。该库来自测试表结构，不作Alembic迁移/客户运行环境验收，页脚环境阻断不被解除。
- 固定合成样本：通过既有RuleCenterReplayDatasetRepository创建三套200条不可变快照，各100事件/100非事件，主体ID分离，TRAIN/VALID/OOT入组日分别2025-10-01/11-01/12-01，标签观察日2026-01、快照2026-06-30。字段为既有R2评分卡cash_to_short_debt，样本值与标签仅为数学流程测试构造，不代表真实经济风险关系、客户统计或评分政策有效性。data_classification=synthetic、来源local-synthetic://phase461/...。脚本-snapshots.py、清单-snapshots.json、日志-snapshots.log。
- 实际初轮UI完成：已发布R2资产→开发验证→选择三快照→声明cohort_date、predicted_pd及观察窗口→预检→修改成熟期90到91后旧预检立即失效→恢复90再次预检→固化验证→创建者不能自审→切dev-risk填写意见并批准→模型管理员显式选择该固定评分卡/已批准运行→创建模型草稿。所有默认样本/门禁阈值保持，未降低到小样本或放宽比较政策。模型仍缺比较而不能提交。
- 可用性修改：开发验证表单沿用评分卡工作台的统一14px字体、最小40px控件、焦点/禁用/只读样式；共享选择器明确排除checkbox/radio，保留门槛开关的原生语义。批准记录补充下一步说明：在模型治理中显式选择固定评分卡与本次批准证据，批准验证不自动更新模型，候选比较等门禁仍适用。
- 复验发现幂等事实：同配置再次固化返回先前已批准运行，脚本原先假设必为pending_review而失败。这不是审批绕过或系统缺陷：同内容复用现有不可变证据，原批准仍有效。本轮保留日志/原运行；最终新运行增加真实声明的counterparty_type分群参数，仍不放宽阈值，再完整验证待复核→独立批准。未删除旧记录，也未将旧记录人工改成待复核。
- 最终真实运行9e4958da-502c-4068-9bf2-a0424f617092，R2资产358c36d3-3f12-477e-a46e-a42343ef0bdd；训练200个实际计分样本、事件/非事件100/100，无排除/未成熟/未标注。40项验证门禁全部通过，三集合各200条、分群覆盖100%；这是合成流程数据，不作泛化效果声明。preflight hash5a07472ba6217733a6d5239d905de77857757349cd379de02afd1dd121c4e3f4，修改后失效，恢复同配置再预检hash一致符合内容固定语义。
- 最终独立复核hash c6e58a465173578f7a8a26789904e879e5414f2afc4f3dca311759f97a6fbb37，review_integrity_valid=true。模型草稿78d299fb-ed91-450a-abf5-0af52599be8c（LOCAL461-VALIDATED-DRAFT-R3）绑定该run_id且current_valid=true；提交仍因候选比较未完成而禁用，不发布模型或覆盖在用版本。
- 浏览验证：1440/390px表单、批准记录无根横向溢出；实际表单非checkbox控件clientHeight>=38px（外部含边框40px），预检/运行/审批按钮、身份切换和选择运行均由真实页面操作。最终无pageerror/HTTP失败；POST含只读预检与隔离库证据固化/独立批准/模型草稿，不描述为无写入。
- 最终脚本`/private/tmp/fengkong-phase461-verified-browser.cjs`、日志-verified-browser.log、结果-verified-browser-verification.json、原运行JSON-verified-run.json，截图-verified-form-{1440,390}.png与-verified-approved-{1440,390}.png。390表单及1440批准图已人工查看。初轮-browser.*与幂等复验-final-browser.log/-final-run.json/-final-failure.*保留，不覆盖最终证据。中间一次编辑脚本工作目录误为frontend导致找不到frontend/src路径，未修改源码；随后在项目根正确执行。
- 自动验证：开发预检、开发验证、参数、概率证据、阈值和模型绑定68 passed、296 subtests（14.46s，1个既有Starlette告警）；前端最终67文件292测试（2.04s），生产构建313ms，相关diff --check通过。没有把SQLite/浏览结果作为全PG或客户环境成功。
- 临时8434已停止，461隔离库及固定快照/批准记录保留。当前API8433/前端5433及458挂载报告不变，PG未启动，未写当前业务库、未修改PG原件、未提交/推送Git。
- 整体反思：本轮把“评分卡已发布”接到“实际计分样本、当前门禁、独立批准与固定模型绑定”，而非停在配置页或绕过证据；对客户试点核心任务有直接价值。正式客户样本、OIDC/备份、受控runner/干净提交及独立上线批准仍未具备，本地流程演练不能补造这些事实，目标继续有效。
- 下一阶段：核验无标签、错评分卡版本、未成熟等失败场景在实际界面的阻断与恢复指引，避免只验合成正向路径；之后回到统一发布证据核验，保持主流程配置与真实依赖验收之间的闭环。

### 第462阶段：失败验证恢复指引及无标签/未成熟/错版本实际阻断（2026-11-09归档）

- 上轮分类：461完成三集合、预检失效、独立批准及模型绑定实际流程，属于进展。462在11月8日执行修改/验证，11月9日续接核验进程与结果后归档；不把跨日恢复误认为必须重新执行已终结任务。原exec句柄93550已不存在，直接检查原日志、最终验证JSON和服务监听确认执行exit成功、临时服务已停止，而非因观察超时重跑。
- 隔离：sqlite只读backup从461库复制到`/private/tmp/fengkong-phase462.pks9xah_/isolated-business.db`，不回写461/当前8433业务库。prepare脚本`/private/tmp/fengkong-phase462-prepare.py`、fixture清单-fixture.json。经既有仓库创建UNLABELED/IMMATURE各三快照，每集合200条合成数据，入组日期仍TRAIN/VALID/OOT顺序分离；无标签组不提供outcome，未成熟组实际观察2026-06-25、快照2026-06-30。来源local-synthetic://，不虚构客户资料。快照脚本-snapshots.py、清单-snapshots.json及日志-snapshots.log。临时真实API8434 PID96867/session79262专用462库，Chrome真实转发请求，不使用合成响应。
- 可用性实现：新增ScorecardValidationRecovery，从当前report.validation_gate及sample_selection_evidence/performance中的正整数观测生成恢复建议；区分时间不可核验、窗口外、未成熟、无标签和未计分输入，逐集合展示实际数量。通过/缺少门禁时不显示恢复，缺/无效统计不推断数量。预检和固化报告复用同一组件，沿用现有门禁结果，不改变样本、标签、阈值、证据哈希或批准状态。
- 恢复指引要求核对实际表现标签/时间/类型与分箱，修复后另建固定快照、重新预检固化并由另一人复核。明确评分/评级/预测概率不能替代标签，不为过关缩短成熟期、扩大窗口或排除计分失败样本；不把“保留诊断证据”当允许批准或绑定。
- 实际失败路径：两组每集合分别unlabeled_count=200或immature_count=200、eligible=0，预检阻断且对应指引可见，未成熟组不被说成无标签。两项诊断证据固化后pending_review；切独立复核人填写意见，批准按钮仍禁用，直接API批准返回422。失败运行不出现在模型已批准证据选择器。切换评分卡清空旧验证选择；直接绑定另一评分卡的已批准证据返回422且不创建候选。
- 实际恢复路径：最终独立脚本换回461三套已成熟/带标签快照、声明原观察窗口，预检validation_gate.passed=true，当前预检不再展示恢复指引，原失败运行依旧pending_review保留。没有修改/批准失败证据，没有降低门槛。最终无pageerror或页面HTTP失败；直接API的三项预期422单独断言，不误记为意外失败。
- 最终失败运行：无标签c3d0dff6-b8fa-472b-9ac5-ad0e92b39355，未成熟52d3a490-5a86-4f0c-9c50-6b282c31f123。第一次脚本完成失败链后再次运行最终脚本，复用同配置既有pending_review诊断符合内容幂等语义，未删旧证据。最终JSON同时确认recovered_preflight_passed、original_failed_runs_preserved、wrong_binding_creates_no_draft。
- 浏览脚本`/private/tmp/fengkong-phase462-browser.cjs`及初轮-browser.log/-browser-verification.json；最终另存-final-browser.cjs、-final-browser.log、-final-browser-verification.json及-final-{unlabeled,immature}-{1440,390}.png，不覆盖初轮证据。初轮1440无标签及390未成熟截图已人工查看，根无横向溢出、恢复步骤完整。11月9日只读PRAGMA integrity_check=ok。
- 自动验证：前端68文件297测试（2.02s），其中新增5项验证恢复按原因/逐集合计数、未成熟不冒称无标签、时间与计分缺口区分、无效观测未知、成功/无门禁不显示。生产构建323ms；后端预检/计分覆盖/模型绑定28 passed、8 subtests（9.23s，1个既有Starlette告警）。相关diff --check通过。首次build在根目录失败，随后使用npm --prefix frontend完成，原-build-initial.log保留。全PG未执行，不扩大457原件适用范围。
- 11月9日核验临时PID96867及8434监听均不存在，不发送可能误伤复用PID的终止信号；PG控制目录报告no server running。当前8433服务可用性不由上次状态推断，后续使用前重新探测。未提交/推送Git，未改PG原始报告。
- 整体反思：此次补足了客户真实使用必然遇到的失败与恢复路径，并证明模型/批准门禁不会被UI提示绕过。连续459–462已覆盖编辑、保存/复核、三集合验证及失败恢复；下一步应回到证据驱动发布主线，核验现有OIDC/备份摄取和客户实施交接的实际缺口，避免继续增加配置说明或把本机合成成功当客户交付。
- 下一阶段：审查现有受控证据摄取入口对缺失/过期OIDC与备份材料的错误恢复、版本绑定和交接可执行性，选实际缺陷实施；客户材料仍未提供，继续可验证本机改进，不生成外部成功结果、不提交Git。

### 第463阶段：单份客户证据命令的受限读取与可恢复失败（2026-11-09完成）

- 上轮分类：462已完成失败证据恢复路径并归档，属于进展。连续配置可用性阶段后，本轮按计划回到OIDC/备份/workspace摄取与实施交接，未新增评分功能或平行发布流程。
- 代码事实：批量intake_customer_evidence已有2MiB受限读取与编码/JSON失败处理，而单份validate_customer_evidence.main直接Path.read_text，无大小限制，只捕获OSError/JSONDecodeError。非法UTF-8会抛出异常，FIFO可阻塞，且单份入口会读取符号链接；与受控交接入口行为不一致。
- 实现仅限单份CLI读取：新增_read_payload，以O_RDONLY|O_NONBLOCK|O_NOFOLLOW打开，fstat核对实际描述符为普通文件，读取前检查size并限制最多2MiB+1字节；UTF-8解码及JSON解析后迭代检查容器嵌套最多64层。非法编码、格式、过深、非普通文件、缺失及符号链接返回退出码2和固定不含原文/路径的中文恢复说明；不写输出、不改原件。正常validate_customer_payload、合同投影、签名、独占输出及后续发布验证不变。没有声称禁止父目录符号链接或证明受控目录不可变；仍需既有私有目录和来源校验。
- 新增真实命令子进程测试：oidc/backup/workspace三类分别对编码错误、2MiB超限、深JSON、符号链接、目录、FIFO、缺失输入共21项检查；每项timeout10秒，确认退出2、stderr无traceback、不泄露哨兵文件名、不生成封套，普通原文件字节及链接目标不变。额外验证恰2MiB合法JSON可读取，以及64层可读取/65层拒绝。已有三类正常投影和输出文件/符号链接不可覆盖测试继续通过。
- 首轮76项通过/3项失败：Python3.14当前环境可解析2000层顶层列表并正确按非对象拒绝，测试原假设解析一定RecursionError不成立。随后明确加入64层迭代结构限制，避免后续递归敏感字段检查接收异常深度；不是依赖解释器默认递归阈值。首次失败日志`/private/tmp/fengkong-phase463-intake.log`保留。
- 最终摄取/单份校验/客户runner/readiness联合157 passed（19.47s），日志`/private/tmp/fengkong-phase463-final.log`；新增精确深度边界2 passed（0.53s），日志`/private/tmp/fengkong-phase463-depth.log`。相关diff --check通过。新增测试均为明确合成输入/本机CLI，不能充当真实OIDC登录或远端备份恢复结果。
- 文档customer-pilot-release-runbook补充单份输入格式/大小/深度、退出码、特殊文件拒绝及保留原件/另选新输出重试方法；指出刷新时间不消除失败/过期，文件检查不能替代受信来源、时效、租户/批次/提交验证。
- 本轮未启动API/PG、未写业务库、未更改既有原始执行或签名封套，未提交/推送Git。未运行前端或全PG，因本轮仅CLI读取及其验证；不扩大历史PG证据范围。
- 整体反思：本轮解决实施人员处理真实材料时可遇到的挂起和异常输出问题，收敛单份/批量入口的读取边界，属于证据驱动交付主线。没有生成外部成功材料，也未解除缺少客户OIDC/备份、干净提交验收及独立批准的事实阻断；目标继续有效。
- 下一阶段：继续核对单份与批量摄取的时效/部署提交绑定，以及客户runner失败后恢复时是否重用旧证据而误显示成功；仅基于实际代码与可复现结果选择修复，避免新增无依据流程。


### 第464阶段：workspace实际观察时效与重新封装边界（2026-11-09完成）

- 上轮分类：用户要求打开网页，实际恢复API8433/前端5433并打开http://127.0.0.1:5433/，属于进展。使用原phase434本机演示SQLite及objects，APP_ENV=development、AUTH_MODE=dev、AUTO_CREATE_SCHEMA=false；没有重建业务数据。浏览脚本`/private/tmp/fengkong-visual-review-1109.cjs`及JSON证明首页/指标配置/模型实验室1440px、模型实验室390px无根横向溢出、pageerror或HTTP失败，截图已人工查看；该检查不等于全部业务验收。浏览任务中未挂载458报告，不把当前服务误称为仍投影该报告。
- 续接464已有变更及原测试句柄：直接读取`/private/tmp/fengkong-phase464-tests.log`确认160 passed（10.41s，1个既有Starlette告警），没有因上下文恢复重复启动测试。联合范围为test_pilot_readiness、test_release_readiness、test_intake_customer_evidence、test_customer_evidence_runner。
- 代码事实：workspace payload有observed_at，而原build_report只从封套generated_at判定时效。旧payload重新生成新封套可能通过当次readiness。现_status_for在调用方传入now时检查实际观察不能超过当前时间5分钟，不能老于max_age（默认168小时），不能晚于封套生成时间5分钟。实际观察不因签名或封套更新时间获得续期。
- 新增6组固定UTC测试，经真实build_envelope/build_report覆盖169小时过期、未来1小时、晚于封套1小时、自定义24小时期限、恰168小时边界及有效新观察；拒绝时workspace invalid/非ready，所有情况输入原字节不变。一般workspace fixture使用当前时间，避免2026-10-05固定日期随真实日期误过期；边界测试仍明确固定时间。
- 文档补充当前build_report规则、保留原记录并重新执行的方法，以及结构摄取与当前时效验收的区别。单份validate_customer_payload未传now，不声称它执行当前时效验收。OIDC/备份既有合同无同类实际时间，不伪造字段或外部测试成功。
- 进一步审查确认：backend._load_release_readiness会调用pilot_release_gate.evaluate_report，后者重验报告时间及PG执行上下文，但尚未重验workspace实际观察。故本轮证明的是生成新readiness时拒绝旧观察，不是整个静态报告后续读取链都已修复；下一阶段需将最少观察摘要带入readiness并由统一gate重验，验证报告尚新但实际观察已过期的时间推进路径。旧报告缺少摘要如何失败关闭也需明确测试，不默默刷新历史报告。
- 源文件均为既有未跟踪工作内容，git diff不能代表这两份文件的变更覆盖；额外检查两文件无行尾空格，文档diff --check通过。没有提交/推送Git，没有改PG原件、签名封套、客户材料或历史业务记录；未执行前端构建/完整PG，因为本阶段修复readiness Python校验，历史PG通过不扩大到当前源码。
- 整体反思：修复可复现的旧证据续期缺口，直接服务证据驱动发布；同时明确新建报告与静态报告读取之间仍有缺口，避免把160项通过当全链路交付完成。客户真实OIDC/备份、受控环境、干净提交及独立上线批准仍未具备，目标继续有效。
- 下一阶段：补齐已生成readiness在CLI门禁/后端投影读取时的workspace实际观察时效复验，包含缺失摘要、过期/未来和边界测试，保持同一门禁来源、原件不变及实际客户材料缺失状态。


### 第465阶段：已有readiness的workspace观察时效复验（2026-11-09完成）

- 上轮分类：464完成生成时实际观察时效检查、160项联合验证和上下文记录，属于进展。按已识别缺口继续同一发布门禁，不新增平行验收入口。
- 实现：提取scripts/workspace_observation.observation_time_error供readiness生成与pilot_release_gate统一调用，保留带时区、当前时间5分钟容差、实际观察max_age及不晚于封套时间5分钟的规则。now未传入时仍仅做结构时间检查，单份摄取不被误称为当前时效验收。readiness仅对通过workspace保存observed.observed_at，不复制完整runtime、业务响应或额外字段。
- evaluate_report要求workspace_smoke恰好一项、pilot_required=true、status=passed、passed=true；无摘要、无时区、无封套生成时间、重复或删项、试图改为可选均失败关闭。CLI、customer_pilot_preflight、verify_release_bundle、customer_review_handoff及backend.release_readiness已有共同调用点直接获得复验，不在各处复制规则。旧readiness不自动补写摘要或更新时间；runbook明确保留原件、实际重跑并重新复核。
- 新增tests/test_workspace_release_freshness.py 30项：实际build_envelope/build_report生成全套本机合成试点报告；167小时旧观察初次通过，报告再过2小时仍新但观察过期，evaluate_report/CLI退出1/backend当前status blocked且历史pilot_status ready、release_authorized false。文件逐字节不变。逐pilot/production覆盖11类缺失/重复/失败/未来/顺序异常，覆盖默认168小时和自定义24小时精确边界及刚越界。另证明preflight初次通过/时间推进后failed；bundle正向通过后换成过期观察被拒绝；旧摘要缺失时handoff不生成冻结目录。
- 既有测试夹具增加明确synthetic的passing_workspace_check，按各测试自己的固定时间生成，而不是给实际证据添加默认通过或放宽门禁。初轮174 passed/1 failed：一个2026-10-05固定时钟CLI夹具沿用当前workspace时间而被正确判未来。随后将该组固定时钟fixture的workspace与原测试时间一致；初轮日志`/private/tmp/fengkong-phase465-initial.log`保留，未改实际封套。
- 验证：核心7文件202 passed（1.56s，gates.log）；关联预检/复核交接/对账/恢复/摄取/runner/清单8文件272 passed（11.08s，chain.log）。新增下游分支后专门30 passed（0.54s，downstream.log），最终15文件完整477 passed（12.02s，1个既有Starlette告警），最终日志`/private/tmp/fengkong-phase465-final.log`。这些为本机合成/单元及集成验证，不证明客户OIDC/备份实际通过。
- 未启动或写入PG；未改既有原始执行报告、签名材料或当前业务库，未提交/推送Git。API8433/前端5433沿用前轮本机演示进程，本轮未重启为新门禁代码；因此不声称浏览器当前已运行465版本。后端投影由真实Python调用验证，未做新UI视觉验收、前端构建或全PG重跑。
- 整体反思：实际观察会先于报告过期，本轮将这一失效传播到同一发布链，补足464明确留下的读取缺口，与证据驱动发布主线一致。前端目前能显示current_gate阻断，但没有workspace专属当前原因和恢复卡片；应补齐这项客户可操作性，而不是只增加后台规则。客户材料、干净受控提交、全PG对应当前源码和独立上线批准仍缺失，整体目标未完成。
- 下一阶段：把当前workspace观察状态和固定安全诊断投影到运营发布面板，解释历史ready与当前blocked，提供重新执行/复核恢复步骤；验证脱敏、权限和实际页面显示，不改历史证据，不将本机演练当作客户交付。


### 第466阶段：工作区当前证据诊断与运营恢复说明（2026-11-09完成）

- 上轮分类：465补齐已有readiness读取时的实际观察复验、477项测试及记录，属于进展。本轮继续发布可用性，将既有阻断原因呈现给实施/审计人员，不新增批准入口。
- 统一规则：scripts/workspace_observation新增固定reason code及report_observation_errors，CLI gate和后端workspace_observation_projection共同使用；原中文错误通过兼容wrapper保留，465边界与CLI检查继续通过。有效时间必须字符串且带时区，诊断只使用固定code，不回传任意原reason、observed附加字段、runtime、路径或业务响应。
- 后端：readiness新增workspace_observation，含status、release_authorized=false、evaluated_at、reason_codes和可解析的observed_at。无时间不推断已执行；有效但过期时间仍可展示帮助定位；缺失/重复项不任选一个时间。backend.readiness保留历史pilot_status和当前current_gate，未改历史文件或授予发布权限。既有audit:view依赖不变。
- 前端：ReleaseWorkspaceEvidence嵌入运营发布面板，分别解释过期、来自未来、缺少观察时间/封套时间、顺序异常、缺失/重复及未通过的恢复方法；要求原受控环境实际重跑、生成新批证据、独立复核，明确刷新报告/签名不续期。未知code只显示固定兜底说明，不回显原code；使用Map避免constructor等原型键导致渲染异常。缺少观察时间明确不能推断已执行。
- 实际截图审查又发现顶部“阻断/降级”沿用原报告0项，虽当前已blocked仍显示0。修复为“当前门禁问题”，显示试点/生产failure_count分别计数；无current_gate时明确标为原报告历史计数，不推断0为当前通过。原检查列表增加“原报告检查记录”标题，避免将历史passed标记当作当前有效。计数是按目标的诊断数，非唯一证据项数，runbook已说明。
- 自动验证：新增后端16项，覆盖固定诊断与gate一致、过期/未来/缺时区/封套顺序、缺失/重复/可选/未通过、非法时间和任意额外原始字段不进入诊断、有效带偏移时间、实际API审计200/客户经理403且无原始哨兵。最终16文件493 passed（12.54s，1个既有Starlette告警），日志`/private/tmp/fengkong-phase466-backend-final.log`。前端新增10项；最终69文件307 passed（2.24s），生产构建150ms，日志-frontend-final.log/-build-final.log。核心初测205 passed，后端未因纯前端计数修复重复执行。
- 浏览隔离：prepare脚本`/private/tmp/fengkong-phase466-prepare.py`经SQLite只读backup复制phase434业务库至`/private/tmp/fengkong-phase466.v5qimi37/isolated-business.db`，源库未写。单独合成readiness仅用于复现历史ready/实际观察8天旧，标记local_synthetic_only，清单`/private/tmp/fengkong-phase466-fixture.json`；不是客户/PG执行或受信封套，不摄取为正式证据。首次运行prepare缺PYTHONPATH而在import前失败，补PYTHONPATH=.后成功，无重复业务初始化。
- 临时真实API8434读取上述隔离库及合成报告，Playwright将/api/v1请求实际转发，未伪造JSON响应。初轮脚本-browser.cjs/JSON/截图发现历史计数；修复后独立-final-browser.cjs及-final-browser-verification.json确认历史ready、当前blocked、expired唯一诊断、试点/生产1/2计数、manager直连403、不泄露原始哨兵、无pageerror/HTTP失败/业务写入，合成报告字节不变。1440与390px根无横向溢出，卡片在屏内，最终两张截图已人工查看；日志`/private/tmp/fengkong-phase466-final-browser.log`。
- 临时API初轮PID96700和最终PID97301均经原exec句柄Ctrl-C正常退出；8434应无监听。主API8433/前端5433未更换，主API没有挂载本轮合成报告，不把临时演示状态当主业务或客户结果。PG未启动、未执行全PG；未修改历史PG原件、签名材料或客户数据，未提交/推送Git。
- 整体反思：464–466形成实际观察生成校验→静态报告复验→客户可理解恢复的闭环，解决的是发布可用性实际缺陷。连续CLI/UI小阶段之后，应回到真实依赖验收，核验当前源码的真实PG执行、迁移与证据绑定，避免长期停留在诊断面板。客户OIDC/备份与干净受控提交/独立批准仍缺失，493+307本机测试不能代替这些事实。
- 下一阶段：重新检查本机隔离PG当前状态，使用当前固定套件及新的独立数据库执行真实依赖验收，记录执行前后源码摘要与提交/脏状态，原始结果独立保存；即使业务通过，脏源码和客户材料不足仍须保持发布阻断，不改写457历史结果。


### 第467阶段：当前源码真实PostgreSQL完整回归及证据阻断（2026-11-09完成）

- 上轮分类：466完成当前workspace诊断、493后端/307前端及真实页面验证，属于进展。按反思回到真实依赖验收，不继续叠加运营面板或将历史457结果应用于变化后的源码。
- 先验证pg_ctl status为no server running，再以原本机隔离集群`/private/tmp/fengkong-phase436.dU4doP66/cluster`启动PG17，端口55432、私有Unix socket，listen_addresses为空。运行脚本先通过实际SQL核对data_directory及禁用TCP，才创建三个全新UUID后缀数据库；未连接客户或当前演示SQLite，不重用451/457数据库。
- 本轮新库：platform467_business_96da20a6、platform467_restore_96da20a6、platform467_migration_96da20a6。清单`/private/tmp/fengkong-phase467-databases.json`，编排脚本`/private/tmp/fengkong-phase467-run.py`沿用既有alembic upgrade head与scripts.postgres_business_evidence固定执行器，不定制过滤、跳过或另造通过结果。APP_ENV=development、AUTH_MODE=dev、AUTO_CREATE_SCHEMA=false、RUN_POSTGRES_TESTS=1；恢复/迁移分别显式分配独立空库。
- 实际固定套件：151 passed、635 subtests passed、0 skipped/not_run/deselected/failed/collection_errors，99.04s，1个既有Starlette告警。46类必需场景全部满足，包含真实pg_dump/pg_restore、缺失/损坏对象阻断和恢复业务API探针、历史迁移边界与版本化对象降级保护，以及评分卡固定版本、授信审批/余额/并发竞态、租户隔离等既有套件场景；不是新增客户样本效果验证。原日志`/private/tmp/fengkong-phase467-run.log`。
- 原始执行`/private/tmp/fengkong-phase467-business-execution.json`，SHA-256 7adb32a887f8fd061f21e407ec876ef03908f6ec7f4fa011be0427f0597cc8b5；run_id 9d7528d9-0b92-4a00-bec9-86c71bbe1a1d；UTC 2026-11-09T08:15:15.263312+00:00 → 2026-11-09T08:16:55.568499+00:00。执行前后783输入文件、source_tree_hash 40b1fd94d0486b7ccea0c716850e00d38ae20e242f5a47a8c55e558babc58c06 完全一致，且执行后再次observe_source一致。HEAD db30f6dc8b175d29fd973636afcf0a374ca35f64，tracked_inputs_clean=false，不尝试提交或伪造干净状态。
- 独立验证脚本`/private/tmp/fengkong-phase467-verify.py`核验execution_error=None、全部必需场景、三个数据库只读check_database均passed/ORM difference_count=0、current/expected head=20261027_0125。验证结果`/private/tmp/fengkong-phase467-verification.json`及-verify.log；原始执行字节不变。
- 对照451原始SHA86de1d324d7702d3169f60460946618ecac824f85eaed87ad598ddf5aa0dffc6、457原始SHA2b8903b905b31ea6399f78ba2586b6f5733ac005434e0b30582c71eedd6c7093，前后均保持不变；本轮源码摘要与457不同，不改写历史报告。历史哈希记录`/private/tmp/fengkong-phase467-historical-hashes.json`。
- 证据摄取演练：`/private/tmp/fengkong-phase467-ingest.py`把本次原payload放入新建本机诊断目录`/private/tmp/fengkong-phase467-local-diagnostics`，仅生成明确local-development来源的未签名封套与readiness，不使用客户密钥或声称受信。当前readiness和真实backend.load_release_readiness均blocked，PG原因仅postgres_execution_source_not_clean，保留本轮真实run_id/起止/源码摘要；pilot/production门禁均false、release_authorized=false。OIDC/workspace/container等缺失保持缺失，未用本机PG恢复通过补造客户备份验收。结果`/private/tmp/fengkong-phase467-ingestion-verification.json`及-ingest.log；原raw字节不变，未挂载到主API。
- PG经pg_ctl fast stop正常停止，之后status=no server running；保留隔离库和证据供复查。主API8433/前端5433未改，未写演示业务库、客户资料或历史封套，未提交/推送Git。本阶段未改运行源码，未重复前端/SQLite测试；真实PG证据覆盖执行时实际源码，不扩大为客户OIDC、生产S3或远端灾备验收。
- 整体反思：本轮用真实依赖填补457之后源码变更的验证缺口，说明核心企业评级—决策—授信及证据/迁移相关固定回归在当前PG可运行；同时门禁继续拒绝脏提交，业务通过与发布批准没有混用。当前本机编排仍靠private/tmp脚本和人工启动/创建数据库，下一步应沉淀可重复、隔离身份明确的本机真实依赖入口，减少实施操作差异；客户材料和干净受控提交仍不能由本机测试替代。
- 下一阶段：审查并复用现有postgres_business_evidence/local_postgres_preflight入口，补足本机隔离PG全流程的可重复编排，重点核对数据库隔离/服务身份、独占输出和失败保留、资源生命周期，避免复制验收规则或自动触碰任意已有数据库。持续保留未提交及客户材料缺失的真实阻断。


### 第468阶段：专属本机PG验收编排、编码连接串与生命周期（2026-11-09完成）

- 上轮分类：467用当前实际源码完成151/635真实PG并证明脏源码继续阻断，属于进展；但编排仅在private/tmp。本轮将重复操作沉淀为项目入口，不复制固定套件、执行证据validator或发布门禁。
- 新scripts.local_postgres_acceptance：只接收已安装bin绝对目录、尚不存在且位于源码目录外的短绝对输出路径及socket端口；不接受已有集群/数据库URL。独占创建0700私有目录、全新cluster和socket，initdb固定开发角色platform_local_runner、本机trust/host reject、UTF8/C locale，pg_ctl关闭TCP。真实SQL核对data_directory、listen_addresses为空、角色和端口后，才创建business/restore/migration三个库；同名库位于各次专属集群，不复用已有服务器。
- 子进程环境替换三份数据库URL及对象路径，固定development/dev/AUTO_CREATE_SCHEMA=false/本机storage，清除libpq PG*、pytest附加过滤和POSTGRES_TEST_CONTAINER，避免继承外部目标或切到Docker备份工具。pg_ctl选项中的socket路径使用shlex.quote，测试含空格及命令替换字符路径确保作为一个参数；不经shell执行传入命令列表。
- 依次复用alembic upgrade head、scripts.postgres_business_evidence固定151项、scripts.check_schema分别核对三个库。每次产物使用新目录/独占文件，摘要及命令日志0600；summary绑定实际逐项执行SHA-256、源码上下文和自身canonical hash。始终customer_evidence=false/release_authorized=false，本机pass不抹除release_context_error。失败保留日志、原raw和已产出诊断，不删库或覆盖旧尝试。
- 生命周期：start_attempted在pg_ctl前置位，启动超时仍检查实际status；成功、迁移/回归/结构失败和可处理的中断均finally仅关闭本次私有cluster，未确认停止则status failed/local_pg_shutdown_unconfirmed。每个命令单独进程组，超时/KeyboardInterrupt先TERM再按需KILL并回收，包含pytest派生探针；CLI将SIGTERM导向该清理路径并恢复原handler。SIGKILL/断电不可保证finally，文档明确核查本次cluster而非猜测已停。
- 首轮单元93 passed/1 failed：合成passing_payload默认干净，但测试期望dirty，修正夹具明确false，不改变验收规则。首轮真实命令在`/private/tmp/fengkong-phase468-acceptance`启动/身份通过后，alembic因URL中的%2F被ConfigParser作为插值拒绝，摘要migration_failed、集群正常停止。原失败目录、command.log及execution.log保留，不在其上重跑；真实再次指定该目录返回2且原文件字节不变（-retry-verification.json）。
- 修复现有migrations/env.py的环境URL设置：交给ConfigParser前将%转为%%，取回时仍为原URL，不双重修改SQLAlchemy连接串。新增真实SQLite包含百分号文件名的完整迁移/head结构检查，以及含编码凭据/socket的PostgreSQL离线base SQL测试，均通过且不输出合成凭据；既有checked_migration_plan降级保护保留，非本轮新写。
- 独立新目录`/private/tmp/fengkong-phase468-final`首次完整自动运行151 passed/635 subtests、92.70s，三个schema head正确/差异0，自动停止；本机摘要/原raw绑定通过。最终代码审查发现继承POSTGRES_TEST_CONTAINER仍可能进入既有套件Docker分支，补清除及测试后再用全新-final-v3目录重跑，不把中间版本结果冒充最终源码。
- 最终单元/编码迁移/证据/只读preflight四文件102 passed（5.69s，`/private/tmp/fengkong-phase468-tests-v3.log`），其中新入口19项覆盖正常、各失败、身份不符不建库、停止失败、不覆盖、继承环境、超时、非法证据、SIGTERM handler和真实子孙进程超时终止。迁移兼容8文件25 passed、93 subtests（31.45s，-migrations.log）。初轮及v2日志保留。未运行前端，因没有前端改动。
- 最终真实自动命令显式继承无效PGSERVICE、PGHOSTADDR、DATABASE_URL及not-a-container的POSTGRES_TEST_CONTAINER，以确认均不改变本机目标。输出`/private/tmp/fengkong-phase468-final-v3`；151 passed、635 subtests、零跳过/失败/未执行，91.16s，1个既有Starlette告警；三个schema均20261027_0125、ORM差异0，summary status passed/cluster_stopped true，CLI退出0。日志-final-v3-command.log及目录execution.log。
- 最终run_id 680cb122-f0bb-4765-964c-a13e817a9183；UTC 2026-11-09T08:33:32.846338+00:00 → 2026-11-09T08:35:05.052927+00:00；786输入文件、source_tree_hash 65b3fbb050f82581d2e7f65f590f8630994ebd34322d14b746f13e4c4c78bb36，执行前后及独立后验一致。HEAD db30f6dc8b175d29fd973636afcf0a374ca35f64、tracked_inputs_clean=false，release_context_error仍postgres_execution_source_not_clean。原raw SHA256 93e4e76c3677e2b5cc9ae7e0cdc2aedd685992736dd61121c1e65f08b9957dcf；summary canonical hash 6ebdf962a07fd8feb892c242fef0aa87b8d06241ae6eb9804db61e2a7b3b4849。
- 独立`/private/tmp/fengkong-phase468-verify-v3.py`核验摘要/hash/raw/源码绑定、三个schema、重复命令返回2且文件不变、467原SHA不变，以及436旧集群/本轮失败集群/中间集群/最终集群均pg_ctl status=3；结果`/private/tmp/fengkong-phase468-verification-v3.json`及-verify-v3.log。中间版本验证也保留，不覆盖旧结果。所有原始证据仍私有本机保存，不自动签名/上传/挂载到主API，不表示客户备份或OIDC通过。
- README及docs/local-postgres-acceptance.md补自动命令、目录/权限/退出码、重试、正常和中断清理、保留材料和本机/客户边界；原手动及只读preflight入口保留用于排查。无PG服务留运行，未改主API8433/前端5433、客户数据或演示业务库；未提交或推送Git。
- 整体反思：本轮把实际验收从临时人工命令变为可重复全流程，且在真实执行中暴露并修复百分号URL迁移缺陷；这是直接减少试点实施操作差异。当前本机编排已具备生命周期、原件和失败证据，下一步应接回客户受控OIDC/备份和发布交接，不继续扩展本机便利工具。客户材料、干净受控提交与独立上线批准仍缺失，本机通过不满足整体交付目标。
- 下一阶段：审查受控runner及OIDC/备份证据接入的实际失败恢复和租户/批次/提交绑定，结合已完成真实PG能力核对客户交接可执行性；选可复现缺陷推进，保持客户材料未准备的真实状态，不伪造成功和Git操作。


### 第469阶段：客户受控runner中断、备份恢复和可重试边界（2026-11-09完成）

- 上轮分类：468完成项目内本机PG专属编排、真实回归151/635和失败保留，属于进展；本轮回到客户受控OIDC/备份接入，选择可复现的runner信号中断缺口，不生成客户成功材料。
- 代码：scripts/customer_evidence_runner的_run_adapter现在将TimeoutExpired与KeyboardInterrupt统一进入进程组清理；POSIX先TERM/KILL并wait，清理失败只返回固定adapter_process_cleanup_failed，不泄露OS异常。新增adapter_interrupted固定恢复说明。main在实际run期间安装临时SIGTERM→KeyboardInterrupt处理器，finally恢复原handler；run_customer_evidence原有独占输出、stop-on-first-failure、summary hash、租户/批次/commit/execution绑定不变。
- 中断后当前adapter被标记failed，后续adapter进入not_run；仅发布blocked runner-summary，不发布evidence目录，不把适配程序退出或进程停止当作证据通过。backup中断的action明确“不能证明远端事务回滚”，必须由客户确认恢复目标状态、保留失败目标并用新的空目标/执行编号/目录重试。没有替换或清理历史输出。
- 新增真实subprocess测试：OIDC Ctrl-C、OIDC SIGTERM、backup SIGTERM三条链均启动真实父子进程并发送信号，验证父/子进程组不残留、摘要status blocked/release_authorized=false、tenant/release_batch/commit/execution_id保留且summary_hash有效、OIDC后backup不启动，backup诊断包含远端回滚限制；原目录拒绝覆盖，新execution_id与全新目录成功重试。另测中断清理失败不带私有异常、CLI恢复SIGTERM handler、已有测试进程组超时/正常退出路径。
- 联合运行：`tests/test_customer_evidence_runner.py`及OIDC/backup setup、adapter/CI、intake、pilot readiness/gate、preflight、review handoff、bundle、reconcile、resume共18组，最终547 passed、8 skipped（非POSIX进程组测试；不是失败或未经检查的客户依赖），19.81s；日志`/private/tmp/fengkong-phase469-final-tests.log`。无客户OIDC、远端备份或受控身份接入，测试adapter仅合成JSON与真实本机子进程，不能证明外部结果。
- 未启动或写PG，未改客户/历史封套、主业务库或本机演示库，未提交/推送Git；前端未改，未重复构建。未更改现有runner输入合同或成功路径的证据字段。测试源码仍处于未提交状态，发布门禁继续拒绝脏提交。
- 整体反思：现在客户runner遇到中断不会静默留下子进程或把部分成功误交付，提升试点实施可恢复性；但这是执行器本地生命周期保障，不能代替客户确认备份目标是否回滚、OIDC真实登录、独立信任根或人工审批。下一步应审查runner summary与intake manifest在“失败后重新使用同一execution_id/批次”时的拒绝证据，确保重试绑定不会被旧摘要污染。
- 下一阶段：构造失败后复用旧execution_id、release_batch_id、commit及输出目录的边界验证，检查摄取、readiness和release gate均拒绝旧/混用摘要；确认新执行编号和新目录是唯一恢复路径。


### 第470阶段：runner执行编号与摄取清单交叉绑定（2026-11-10完成）

- 上轮分类：469完成信号中断清理及实际子进程验证，属于进展。本轮继续核对重试身份与旧摘要混用，未生成客户OIDC/备份成功记录。
- 事实：runner summary已有execution_id及hash，CI/接收器按来源run/attempt检查summary；但intake manifest原无execution_id，交接/bundle只检查summary关联manifest hash、时间和范围，未交叉比对清单执行编号。本轮为intake API增加可选execution_id与expected_execution_id，合法引用纳入manifest hash；runner传当前编号并验证。review handoff/bundle在manifest声明编号时调用统一summary verifier校验一致，不重复造规则。
- 边界：旧evidence-only manifest不要求新增字段，无预期execution_id时保留原兼容合同；不声称删除字段或全包自重算可替代受信签名/来源。CI及receiver原有run/attempt检查仍保留，本轮未改它们的执行逻辑。本机runner没有全局执行ID注册表，换目录重用ID不会被全局查重，不能声称新编号是技术强制的唯一恢复路径。唯一目录不可覆盖仍由既有独占发布保证；客户尝试唯一性由受控CI及执行回执链约束。
- 新测试：实际运行两组本机合成adapter、不同执行编号且相同批次/提交，确认manifest分别保存ID；将旧summary改绑定新manifest hash并重算summary hash，仍因ID不同被拒绝。另验证旧manifest去掉ID后，当调用方要求本次ID则失败，无预期时按既有合同通过。原目录及产物保留。首轮两项新测试断言漏写错误前缀导致失败，修正为完整固定消息，不放宽validator；日志phase470-final.log保留。
- 验证：初始关联308 passed（19.31s，binding.log）；修正新测试后六文件308 passed（21.42s，final-v2.log）；最终18文件619 passed、8 skipped（28.75s，`/private/tmp/fengkong-phase470-full.log`）。跳过涉及显式opt-in外部/浏览器依赖场景；469记录声称均为非POSIX跳过缺乏依据，本轮纠正，不将这些skip当作客户环境已验收。没有执行外部OIDC/远端恢复或全PG，未修改前端，未重复构建。
- 文档补充manifest与summary编号绑定、旧合同兼容及无全局ID查重的限制。py_compile与相关diff --check通过。未提交/推送Git，未修改历史PG原件、主业务数据、客户资料或封套。468真实PG源码摘要不扩大到本轮变化。
- 整体反思：此改进收紧重试材料在交接时的关联，直接服务证据驱动发布，但目前仍有“旧清单无编号”的兼容边界；不能宣称整个发布链强制具有当前attempt身份。下一步应在明确启用受控runner的客户交接场景要求manifest声明来源attempt，并在CI/接收器复验，同时保留手工evidence-only通道的清晰身份，避免全局新增注册表偏离主线。
- 下一阶段：为受控CI/接收器要求的来源execution_id增加manifest级预期核验，并验证缺失/替换及跨attempt混用在实际接收前失败；不从待验证包自取预期ID，不伪造客户材料或提交Git。


### 第471阶段：CI上传与工件接收的来源attempt清单核验（2026-11-10完成）

- 上轮分类：470把execution_id纳入intake manifest并在交接/bundle对比摘要，完成619项联合验证，属于进展。本轮按明确缺口将预期编号锚定到CI上下文和已校验的GitHub run/attempt，不从清单自己取预期。
- scripts/customer_evidence_ci上传前的validate_intake_manifest现传expected_execution_id=execution_id（由现有_context取得gha-run-attempt），声明缺失、null、上一attempt及另一run均在ci_intake_verification_failed拒绝。原runner summary独立run/attempt检查、config_hash、签名和文件集合校验不变。
- scripts/receive_customer_artifact在fetch_pinned_archive实际执行既有来源/workflow/commit/attempt/摘要核验后，对有runner-summary.json或清单已声明execution_id的包，传独立请求run/attempt生成的expected_execution_id。无summary但声明错误编号也不能绕过；有summary而清单缺失/空编号拒绝。拒绝发生在原子发布输出目录之前。历史无summary且未声明编号的evidence-only包继续原合同，不声称它经历当前runner；未引入全局编号注册表。
- 新增10项：4种清单漂移在CI原runner真实合成子进程执行后注入，并重新算manifest_hash及summary_hash，验证CI拒绝且产物原字节保留；另4种相同漂移经本机受信合成封套和ZIP、刷新工件摘要、固定来源客户端夹具进入receiver，验证接收失败、输出与临时stage目录不存在、源产物不变。另2项无summary但声明上一attempt/另一run也拒绝。正向pilot/production CI→receiver链继续通过；历史evidence-only正向测试仍通过。
- 现有3项带summary的receiver夹具补上已知gha-223-2编号并刷新清单hash，保留各自摘要漂移断言，不给实现增加缺省通过。不是对真实旧封套改写。
- 验证：来源CI/receiver两文件首轮155 passed（11.04s，`/private/tmp/fengkong-phase471-origin.log`）；补无summary两项后，最终13文件504 passed（27.33s，`/private/tmp/fengkong-phase471-final.log`），涵盖runner/intake/review/bundle/reconcile/resume/OIDC及backup CI/readiness/gate/preflight。相关diff --check及源码检查通过。无前端更改，未做无关构建或PG重跑；468真实PG证据不扩大到本轮源码。
- 验证均本机合成adapter、临时测试Git对象、实际签名与ZIP字节、FakeClient来源响应，不证明真实GitHub Actions执行/客户身份提供商/远端备份已通过。客户材料未准备，发布仍不能放行。未提交/推送项目Git，未修改客户数据、主业务库、历史原始证据或签名封套。
- 整体反思：470–471把重试执行身份从runner清单关联推进到来源验证，属于证据驱动发布主线。但manifest本身的self-hash不是独立信任根，本轮不能宣称只凭清单编号就证明OIDC在当前attempt执行。现有OIDC受信payload已有test_run_id，应审查与当前期望编号的复验是否覆盖单独重用旧签名payload；不能依靠清单重封替代原始执行来源。
- 下一阶段：核对已签OIDC payload.test_run_id与当前runner/manifest来源execution_id在摄取重验时的绑定，构造旧有效封套在同租户/批次/提交不同attempt下混用，若可复现则补统一validator并验证。保留evidence-only边界及客户材料缺失事实，避免只叠加摘要字段。


### 第472阶段：已签OIDC载荷与来源执行编号绑定（2026-11-10完成）

- 上轮分类：471完成CI/receiver对manifest来源attempt的核验及504项联合验证，属于进展。本轮按已识别边界检查旧的有效签名OIDC载荷，而不是只给摘要增加字段。
- 复现先于修复：新增两组本机真实合成adapter及Ed25519签名测试，旧执行完整摄取后保留所有原件；仅在内存把清单execution_id改新并重算manifest_hash，原validator会接受旧test_run_id。调用方直接给新expected_execution_id时已有清单编号不匹配阻断，但没有载荷编号诊断。两项预期断言失败，日志`/private/tmp/fengkong-phase472-reproduction.log`保留，不能将第二项描述为原先全通过。
- 修复scripts/intake_customer_evidence.validate_intake_manifest：在逐项payload合同重验后，对oidc比较payload.test_run_id与expected_execution_id（有预期时优先）否则manifest.execution_id。差异给固定“intake manifest OIDC test_run_id 与执行编号不一致”，不回显原编号或任意载荷内容。仍执行原payload hash、签名、受信目录、批次/租户/提交/时间检查；没有改写、重签或修复旧封套。
- 无当前执行预期、且旧evidence-only清单未声明execution_id时保留原合同，不猜测当次身份。备份合同没有OIDC test_run_id，本规则不用于补造其实际时间或尝试编号。签名证明已签内容，不能单独证明本次新attempt已执行；实际OIDC程序及受控来源仍是要求。
- 新增4项：runner层2组保留旧完整签名产物，验证清单声明新ID或调用方预期新ID时载荷拒绝；manifest组在独立copy构造mixed-evidence，经build_report实际重验显示intake invalid，evaluate_report(require_intake_manifest=true)阻断，所有原件字节不变。CI/receiver层2组先后实际运行本机合成新旧adapter并签名，复用旧封套原字节、旧entry hash，保持外层manifest和summary当前gha-223-2，重新计算清单/摘要/ZIP摘要，payload仍gha-223-1。CI拒绝上传、receiver不发布输出/清理临时stage，旧签名原件逐字节不变。
- 既有receiver fixture在签名前将合成OIDC test_run_id设为其明确来源gha-223-2，避免新规则将它正确判为不匹配而遮蔽原有summary漂移测试；没有修改真实旧客户材料。正向pilot/production CI→receiver及历史evidence-only兼容继续通过。
- 验证：初步7文件355 passed（22.67s，phase472-binding.log）；新来源边界2 passed（1.28s，-origin.log）；最后13文件508 passed（26.50s，`/private/tmp/fengkong-phase472-final.log`），包含runner/intake/CI/receiver/交接/bundle/reconcile/resume/readiness/preflight/gate。相关diff --check通过。测试仅本机合成adapter、测试信任目录和GitHub FakeClient，未调用真实客户GitHub/OIDC/恢复环境。未改前端、未构建或重跑完整PG；468证据不扩大到本轮源码。
- 文档补充旧有效签名载荷不能被新清单复用、保留原件并实际重跑的恢复方式。未提交/推送Git、未改客户资料/主业务库/历史PG或签名原件，目标继续有效。
- 整体反思：470–472把清单、摘要、来源attempt及已签OIDC载荷连为同一校验链，堵住实际可复现的重试材料混用；没有把self-hash当独立信任或将本机签名当客户验收。连续身份修补后，应整体核对客户接入主流程的必需材料、尚缺依赖、操作入口和失败恢复，避免继续围绕一个字段无限扩展测试。客户材料和独立上线批准仍缺，不能宣称平台可正式上线。
- 下一阶段：基于现有客户runner配置检查、OIDC/备份setup、preflight及交接清单，做一次端到端试点准备度核对；列出真实可执行入口与仍需客户提供的材料，优先修复阻碍完整操作的明确缺口，保持对企业指标/模型/规则平台交付目标的整体回顾。

### 第473阶段：客户试点实施路线图与离线入口核对（2026-11-10完成）

- 上轮页面查看为实际进展：打开本机5433，检查首页、指标、规则和授信审批，未观察到运行错误、HTTP错误或1440宽度横向溢出；只读查看，不代表业务验收。此前472的508项仅证明当时对应测试范围，不扩大为当前客户环境通过。
- 本轮核对runner/config、OIDC/backup setup、preflight、接入清单和实际工作流，确认执行/接收/复核/续办已有入口。明确可用性缺口是首次实施说明分散，默认模板又使用自定义适配器占位路径；没有证据证明需要新造另一套编排器。
- 新docs/customer-pilot-implementation-map.md：按8步列业务验收、固定范围、静态预检、真实执行、来源接收、准备复核、独立续办及最终核验，注明负责人与前置条件；链接内置OIDC/backup、隔离PG及发布手册。README和handoff清单加入入口。强调runner不补齐全部readiness项，准备复核不批准发布，历史本机结果不证明当前源码/客户环境。
- 本机实际通过子进程最小环境运行11个CLI --help，均退出0；原始runner模板--check-config退出2/status blocked，12个失败key，adapters_executed=false/external_checks_performed=false。未配置客户参数的pilot preflight --strict退出1/status blocked，runtime/database config失败，3个外部探针及intake/readiness/review均not_run。未启用任何probe开关，未读取客户凭据或生成成功材料。
- 私有离线记录/private/tmp/fengkong-phase473-mbhd00j1/包含11份help、template-check.json、preflight.json和summary.json；observed_at 2026-11-10T01:54:57.610496+00:00。记录仅用于排障，不是可摄取客户证据，不承诺临时目录永久保留。
- 验证：既有handoff清单测试2 passed（0.03s），新路线图本地链接及逐行空白检查通过；README/清单diff --check通过。纯文档交付，未重复前端构建、PG完整回归或声称新运行的真实客户验收。主业务数据、旧签名/PG证据未改，未提交或推送Git。
- 整体反思：470–472解决来源身份链，本轮将其放回可执行的完整实施顺序；客户材料、干净受控提交及独立批准仍缺，整体目标未完成。继续堆叠摘要字段或便利脚本不能替代企业指标/评分卡/规则/审批产品的实际可用性。
- 下一阶段：盘点现有黄金路径和只读业务验收入口，围绕固定样本/版本的自动准入、人工补件/复核、拒绝、额度与账期约束做业务验收覆盖核对；修复可复现的办理/解释缺口。客户材料到位后沿路线图接回受控真实验收，保留未完成事实。

### 第474阶段：审批数值空白与零值区分及业务路径复验（2026-11-10完成）

- 上轮分类：473新增实施路线图并实际核对11个CLI及缺材料阻断，属于进展。本轮按路线图回到企业评级/授信业务，检查已有bootstrap_sales_demo、test_sales_demo、test_golden_path及资料门禁浏览器入口；既有黄金路径已包含固定模型/管线、幂等决策、拒绝来源不建申请、独立资料核验、会签、最终额度/账期约束和授信台账，无需再建重复验收框架。
- 发现明确前端缺口：StageActionForm使用Number(values[field.key])，没有numeric required；空字符串转0。最终偏差预览也使用values.approved_limit || 0等，将未填写显示为零，零建议下可能显示一致。后端已有严格类型/范围等校验，但无法分辨前端将空白转成的合法零值。
- 新frontend/src/approvalNumericInput.ts：空白/未定义及非有限值拒绝，并提供对应字段提示；显式0、金额小数及天数原数值保留。StageActionForm数值转换移入既有try/catch，使用此helper；全部numeric input标记required，浏览器先阻止空值。未扩大前端为另一套业务政策校验器，金额/天数/授权仍由服务端确认。
- 最终额度/账期未完整有效时，DecisionVariancePreview显示未完成提示，不输出对比零值或一致结论；isDecisionAdjusted暂停偏差判断，补全后继续原规则。授信有效期仍作为提交必填独立字段校验。用户手册补填写与零值说明；未修改后台审批政策或已有业务记录。
- 新helper三项测试涵盖申请/批准额度、账期及有效期空白，显式零/金额/天数和非有限值。App预览新增一项测试：空白/Infinity不显示一致，明确零仍能比较。最终前端70文件311 passed（3.07s，/private/tmp/fengkong-phase474-frontend.log），tsc+vite build通过（267ms，-build.log）。首次310项及中间构建先通过，后补预览变更已完成最终重跑。
- 既有业务黄金路径与销售演示两文件19 passed、635 subtests passed（19.98s，-business.log），含1个既有Starlette弃用告警；资料诊断/补件SLA两文件6 passed（0.05s，-documents.log）。采用既有隔离SQLite及本机合成资料，不能称当前PostgreSQL或客户验收通过。
- 实际Chrome/Playwright检查使用5433前端，只在浏览器将GET列表与详情响应临时设为approval_submit；所有非GET/HEAD API请求均拦截计数。清空申请金额和账期逐项验证required/valueMissing及requestSubmit无写请求；填写0验证原生validity有效，再恢复原值。最终write_requests=0，记录/private/tmp/fengkong-phase474-browser-v2.log。前两次定位失败分别是导航正则未计空格、仅替换列表但详情刷新回原环节；均测试夹具问题，非产品失败，不据此变更业务代码。最终同时覆盖列表/详情；不是实际提交成功或真实环境验收证据。
- 相关diff --check及新源码逐行空白检查通过；未改演示申请、资料、旧PG/签名原件，未运行客户OIDC/备份、未提交或推送Git。上下文已记录。
- 整体反思：本轮修复直接影响申请办理和决策解释，回到指标/模型/规则平台的实际使用目标；已有黄金路径覆盖较深，但本轮SQLite和响应夹具不能替代客户依赖及完整真实浏览器闭环。473列出的客户材料与独立批准仍缺，目标未完成。
- 下一阶段：审查当前工作区业务验收与固定演示的区别，核对面向客户的验收入口是否清楚呈现测试范围、未执行项及下一步责任人；优先修复影响客户执行完整业务流程的实际缺口。保持材料未提供、未获上线批准事实，不再扩张重复验收工具。

### 第475阶段：当前工作区预检的办理建议与验收范围说明（2026-11-10完成）

- 上轮分类：474修复审批空白数值误转零、通过311项前端测试及隔离业务复验，属于进展。本轮检查SalesDemoTrialHandoff、当前工作区模型供数和DecisionPreparationDiagnostics：已有固定演示/当前客商边界及四类诊断，但办理人还需自行从明细判断后续协作事项。
- 新DecisionPreparationFollowup.tsx接入现有资料检查结果，用五行汇总评分资料、来源门禁、规则依赖、筛查、正式决策与审批，明确本次状态、建议负责角色及下一步。空缺/阻断要求补齐再预检；来源观察模式不显示已验证；规则派生量保留待运行；筛查缺证不推断无筛查或无风险。完整结果也要求正式执行后复核，不把静态依赖齐全当作已执行。
- 正式决策/审批行固定限定“本次预检未执行”；末尾提示客户OIDC、数据库恢复及发布验收也未由本次检查执行，已有记录须单独查看。角色为协作建议，未创建真实任务或指定处理人；规则/筛查诊断不新增政策阻断，不修改服务端门禁或批准权限。
- 新4项渲染行为测试覆盖允许执行但诊断有缺口、评分/来源阻断、派生量待运行及来源质量通过不代替独立核验、缺筛查与管线无筛查的区别；检查输入报告未被修改。最终前端70文件315 passed（3.50s，/private/tmp/fengkong-phase475-frontend.log），tsc+vite build通过（376ms，-build.log）。没有后端改动，未重复完整PG或宣称客户结果。
- 实际Chrome通过5433客商中心→模型供数→cp_supplier_low_001，使用现有当前模型/管线调用真实POST /decisions/input-readiness（既有只读合同），没有响应夹具；所有其他非GET/HEAD API请求拦截计数。验证新说明5行、未执行文案，1440/390宽度无页面横向溢出，page_errors=0/preflights=1/blocked_write_requests=0。结果/private/tmp/fengkong-phase475-browser-v2.log，桌面局部截图-phase475-followup.png已实际查看，表格显示完整。首轮getByLabel exact未匹配包含option文本的select，定位诊断后改前缀匹配，不修改产品处理该测试问题；原失败日志保留。
- 用户手册新增3.4操作与协作边界；相关diff --check及新文件逐行空白检查通过。未执行正式评分写入、决策、申请、客户恢复或远端CI；未改主业务记录、旧PG/签名原件，未提交或推送Git。
- 整体反思：将已有诊断转为可执行的协作说明，有助于客户试点人员从资料准备继续到正式业务操作，符合评级/指标/规则/授信主线；本表是当前输入预检摘要，不能替代真实业务闭环或发布证据。客户受控材料、当前干净批准提交和独立上线批准仍缺，目标保持未完成。
- 下一阶段：检查模型分析→固定资产决策准备→授信申请之间的版本变化、失败恢复和办理责任展示，优先解决实操中可复现的缺口；客户材料到位时依473路线图恢复真实验收，而非继续增加重复工具。

### 第476阶段：模型分析请求的目录重试与原客商返回（2026-11-10完成）

- 上轮分类：475将现有输入诊断整理为协作建议并在真实只读预检检查，属于进展。本轮审查modelDecisionHandoff、DecisionSandbox与App导航：版本/hash、租户/身份及客商可用性已有校验，错误会阻断执行；实际缺口是“返回重新分析”仅为文字、没有直接返回入口，目录初始读取失败也无就地重试。
- 新ModelDecisionHandoffPanel承接原来源说明，错误时提供“重新读取目录并核对原分析”；DecisionSandbox通过directoryAttempt重新走既有目录/样本/当前客商读取及resolveModelDecisionHandoff，仍使用原分析固定版本，不替换最新版本。加载期隐藏请求表单，错误继续阻断预检/执行；成功重试用明确未执行决策的提示替换旧读取失败通知。
- “返回原客商和模型重新分析”复用App已有openTrialModelAnalysis：仅在具备客商/模型/评级/指标数据查看权限且source租户/subject仍匹配时提供，根处理器复核当前可用客商及导航epoch；清除旧草稿，只传客商ID和模型key定位重新分析，不复制分数/额度/账期或旧输入，不创建申请。提示先保存需要的请求JSON，操作进行中禁用恢复按钮。没有权限时提供角色说明。
- 新4项组件渲染测试覆盖错误重试及固定版本说明、成功准备仍可返回、无权限引导、执行中禁用；既有modelDecisionHandoff版本/hash漂移、租户身份及不复制结果测试继续通过。最终前端71文件319 passed（2.24s，/private/tmp/fengkong-phase476-frontend-final.log），tsc+vite build通过（286ms，-build-final.log）；中间319项/构建亦通过，最终成功通知变更已再次验证。
- 实际Chrome通过5433模型实验室选择cp_supplier_low_001/general，生成真实只读分析。浏览器只将GET /decisions/contract的模型runtime_config_hash暂改为模拟无效值，其余读取原服务；版本漂移阻断执行，保持漂移重试仍阻断，恢复原GET响应后重试成功，再返回原客商/模型重新分析。contract_reads=4、write_requests=0、page_errors=0，记录/private/tmp/fengkong-phase476-browser-v2.log。允许的POST仅既有只读/ratings/trace，未执行正式/decisions、评级持久化或申请。
- 首轮浏览器把所有POST阻断，因而误拦只读ratings/trace、未出现准备按钮；查明合同后限定允许该只读入口，原失败日志保留。最终漂移测试是本机浏览器响应夹具，不证明客户真实版本发布或外部环境验收；本轮没有单独模拟HTTP读取失败，不将已有组件测试扩大成网络故障端到端证明。
- 用户手册补3.5操作、重试及编辑丢弃边界；相关diff --check、新文件逐行空白通过。未修改服务端政策、业务数据、旧PG/签名材料，未运行客户OIDC/恢复或提交/推送Git。
- 整体反思：补齐正确阻断后的可操作恢复，直接改善客户从模型解释走向正式决策的路径。现有版本校验继续由既有解析与服务端执行约束承担，没有为便利性绕过旧版本检查。客户材料、干净受控提交、真实依赖结果和独立批准仍缺，目标未完成。
- 下一阶段：核对正式决策成功/失败后发起或关联授信申请的幂等与恢复体验，重点避免成功响应丢失后重复建单、未批准结论混用及无法定位已有申请；先检查现有实现和测试，再选择可复现缺口。继续保持本机/客户证据边界与阶段整体回顾。

### 第477阶段：申请已关联后页面读取失败的恢复（2026-11-10完成）

- 上轮分类：476补齐固定版本核验失败后的目录重试/原客商返回，并实际验证不替换新版本，属于进展。本轮检查DecisionSandbox.createApproval、查看申请按钮、App.refreshCases以及后端来源决策建单幂等：已有服务端幂等及已关联状态，缺口位于创建成功后的导航异常。
- 原createApproval把成功POST及onOpenApproval放在同一个catch，后者读取失败时可能只显示底层读取错误，让用户误认为创建失败；查看申请按钮直接void调用异步onOpenApproval，拒绝没有捕获，且读取期间没有busy防重复。
- DecisionSandbox新增内部navigateToApproval统一捕获打开失败，固定明确“已关联申请…页面读取失败…查看申请重试…无需重新创建”。createApproval保留成功响应中的case_id后调用该导航，不将读取失败抛回创建catch。openLinkedApproval仅调用已有申请导航，用creatingApproval统一禁用并显示正在打开，finally恢复可重试；不再次调用POST建单，不改变服务端权限/审批结论。
- 实际Chrome通过5433沙箱查询现有DEMO-SMOKE-AUTOMATIC-7aefd4526112，只在浏览器GET副本移除approval_case_id以测试首次显示。拦截POST /approval-cases返回本机合成成功响应及现有CR-20261106-48F2E92CA1编号，不将POST发送后端；随后GET申请列表连续两次注入503，验证编号保留、创建按钮消失、查看可重试且无未捕获异常。恢复真实GET后打开已有申请。simulated_creation_requests=1、simulated_failed_reads=2、other_write_requests=0、page_errors=0，日志/private/tmp/fengkong-phase477-browser.log。现有申请数据未修改。
- 前端71文件319 passed（2.63s，-frontend.log），tsc+vite build通过（338ms，-build.log）；既有业务黄金路径6 passed、635 subtests passed（12.93s，-business.log），1个既有Starlette弃用告警，含原来源拒绝/幂等、资料、会签、额度和账期校验。浏览器定向恢复测试为实际事件操作及响应夹具；未新增只镜像导航实现的单元测试。相关diff --check通过。
- 用户手册补已知申请编号时的查看重试和未知建单响应边界。本轮仅处理已收到成功建单响应后的导航失败；不声称解决全部网络中断/建单响应丢失情形，不能从没有响应推定没有服务端副作用。后端既有幂等实现未更改。
- 整体反思：476–477打通正确阻断后的返回和已成功办理后的只读恢复，提升模型→决策→申请主路径可用性；并没有把关联申请等同批准授信。客户材料、受控提交、真实依赖与独立上线批准仍缺，本机验证不能放行发布。未改业务库/历史证据，未提交或推送Git。
- 下一阶段：审查未知决策/建单响应时现有request_id查询、同请求重试和服务端幂等提示是否足够，优先基于实际调用验证恢复边界；同时回顾473路线图的真实依赖缺项，不让前端恢复优化替代客户试点准备。

### 第478阶段：同步决策未取得响应时的旧结果隔离与只读核对（2026-11-10完成）

- 上轮分类：477区分已创建申请与打开失败，实际浏览器证明查看重试不再次POST，属于进展。本轮检查DecisionSandbox.submit/lookup和后端幂等测试，发现新请求执行失败会遗留上一条result及申请操作；用户可能把旧证据误作本次结果。
- 提交前先独立buildPayload，本地校验失败不发请求；真正派发新请求时清除result/resultRequestKey，避免旧结果继续显示为当前执行。请求未取得成功响应时保存本次payload.request_id并带入查询输入，提示本次未取得成功结果；网络/服务端异常可能已经执行，不宣称事务失败或没有副作用。
- 新只读核对面板调用既有GET decisionExecution，不重发POST。lookupRequest复用原查询逻辑；查询失败/404不清除待核对编号，查到其他请求也保留，只有读取到对应request_id时清除提示，结果按历史查询展示。查询/执行/申请操作繁忙时禁用核对按钮。
- 本轮不自动重试、不强制替换编号；说明原样重试保留原编号/载荷，修改输入或资产才使用新编号，明确校验错误仍需修正。提示仅当前组件内存保留，不实现跨刷新可靠队列；界面与用户手册均要求离开前保存原请求JSON及编号。不能把404解释为从未执行，未知建单响应的服务端幂等也未在本轮改写。
- 实际Chrome通过5433查询已有automatic演示决策，再将请求号设为现有review演示编号并拦截POST /decisions为网络中断（未发送后端），验证旧结果及发起申请入口消失、待核对编号出现。GET本次编号注入404后提示保留；查原automatic记录仍保留；恢复GET并查本次review编号后提示清除、对应原始历史证据展示。aborted_dispatches=1/page_errors=0，/private/tmp/fengkong-phase478-browser-v2.log。仅使用浏览器网络夹具及现有GET记录，不证明真实服务端提交后响应丢失，也未执行新决策。
- 首轮测试等待错误notice完整精确文本失败，因notice还包含图标/关闭按钮；改为notice内包含文本定位后通过，原-browser.log保留，不作为产品缺陷。最终定向测试覆盖实际React状态与事件，不新增只镜像实现的测试。
- 决策API现有17 passed（5.60s，-api.log），包括幂等重复、同编号不同载荷拒绝、租户隔离等，1个既有Starlette告警；本机隔离SQLite，不替代当前PG或客户环境。最终前端71文件319 passed（2.73s，-frontend-final.log），tsc+vite build通过（332ms，-build-final.log）；提示文案更新后已重跑。相关diff --check通过。
- 整体反思：476–478完善模型→决策→申请主路径中的恢复及证据归属，未把旧结果或关联申请当作新执行/授信批准；这是试点可用性提升，仍不完成真实依赖验收。473路线图的客户材料、受控干净提交、真实OIDC/备份、独立批准仍缺。本轮不运行外部探针/客户恢复，未改业务记录、历史证据或提交/推送Git。
- 下一阶段：综合复核本轮恢复路径与当前业务验收入口，选择尚未覆盖的完整流程故障恢复进行隔离验证，优先确认资料→模型→固定决策→申请的证据关联在重试后仍一致；同时盘点真实依赖输入缺项，避免继续只优化局部文案。

### 第479阶段：已提交决策/申请丢弃响应后的共享业务验收与真实PG复验（2026-11-10完成）

- 上轮分类：478移除新执行失败时遗留的旧结果，并验证只读查询与待核对编号，属于进展。本轮从浏览器响应夹具回到真实API/数据库事务：目标是证明已成功提交后客户端未保留响应，恢复仍保持原决策和申请证据，而非继续扩展提示文案。
- tests/test_golden_path.py的共享CorporateCreditGoldenPathScenario新增test_committed_decision_and_application_recover_after_discarded_responses。真实POST固定模型/管线/规则决策，收到成功响应后仅在测试客户端抛ConnectionError丢弃；重新GET读取真实提交记录并原样POST重试，核对idempotent、同trace/证据/资产。同编号修改scenario返回409。再真实POST来源决策申请并同样丢弃，按原决策GET找到approval_case_id，GET申请后原样重试只关联同一case/row_version；重试前后整个credit_state（含审计、台账等）相等。
- 核对来源decision_origin trace/evidence/status=reference_only，当前registration、非完成状态；实际数据库只有1条决策和1个申请、0条CreditFacility及RatingRun，没有自动批准或附加评级。API和提交没有mock；“丢弃成功响应”是本机客户端故障注入，不等于真实网络断连/客户环境验收。
- 新场景纳入scripts.postgres_business_evidence.REQUIRED_SCENARIOS，必验数由151增152；共享场景覆盖强制检查和缺场景门禁参数测试自动包含本项。三文件SQLite业务/证据验证器/本机编排单元100 passed、635 subtests passed（15.06s，/private/tmp/fengkong-phase479-unit.log），1个既有Starlette告警。旧151项报告保留原样，不能满足新增完整范围；docs/local-postgres-acceptance.md补充此要求。
- 使用既有scripts.local_postgres_acceptance及/opt/homebrew/opt/postgresql@17/bin在新/private/tmp/fengkong-phase479-pg目录真实新建私有集群，TCP关闭，核实身份后创建business/restore/migration三库，迁移并完整执行当前固定套件。CLI status passed/failures=[]/cluster_stopped=true；152 passed、635 subtests、零失败/跳过/未执行/过滤。三个schema head均20261027_0125、ORM差异0。独立pg_ctl status=3确认专属集群停止，未改既有业务库或其他集群。
- 真实run_id 20f627ae-59c4-412e-a671-86b3a8a27b99，UTC 2026-11-10T02:31:39.830470+00:00 → 02:33:14.541302+00:00；791输入文件，执行前后及独立后验source_tree_hash均fd52d5edd4b00fd7b4f47ea6ca061d77434195d0fce6cba834df732cf686bfc8。HEAD仍db30f6dc8b175d29fd973636afcf0a374ca35f64、tracked_inputs_clean=false；release_context_error仍postgres_execution_source_not_clean，不满足受控提交发布条件。
- 原raw SHA256 6d8ae80c67491fb72052f81dbd82bbbc6f9ca471c4ea1e765c9e98868c7ce2a2；本机summary canonical hash 5ae018747f6ce0764632d9173e13119be1e09b3d1108fb540a0cfe6a2c4a5f5e。独立验证summary/hash/raw/源码绑定、当前新增场景setup/call/teardown全部passed及三库结构，通过；内存移除新场景并调整计数后validator返回postgres_execution_required_scenario_missing，原raw不变。结果/private/tmp/fengkong-phase479-verification.json；命令日志-phase479-pg-command.log，私有目录保留执行日志、数据库与原件。
- 468原raw仍SHA256 93e4e76c3677e2b5cc9ae7e0cdc2aedd685992736dd61121c1e65f08b9957dcf，未改写旧证据。新增测试/必验范围/说明diff --check通过；无前端变更，不重复无关构建。未签名/上传/挂载本次结果，不伪造客户OIDC/备份或独立批准，未提交/推送Git。
- 整体反思：本轮把476–478的恢复讨论落到两种数据库共用的真实事务与可重复强制验收中，并更新当前源码完整PG证明；这比继续增加局部文案更贴近客户试点可靠性。实际客户材料、干净批准提交、外部身份与灾备验收仍缺，整体目标未完成。本机数据库通过不会清除发布阻断。
- 下一阶段：回顾客户受控交接链是否接受当前新增必验范围并能明确诊断历史不完整证据，检查运营工作台显示与真实门禁是否一致；优先修复实际缺口，同时保持业务闭环与外部验收边界，不修改旧报告来补场景。

### 第480阶段：历史readiness的当前场景范围复核与原件绑定（2026-11-10完成）

- 上轮分类：479新增真实提交后丢弃响应的共享场景并完成当前152项/635子断言PG验收，属于进展。本轮沿完整发布链检查历史报告，发现build_report检查原始场景，但readiness只保留summary及execution_context，evaluate_report复核时仅检查上下文/时效/状态，无法确认历史ready覆盖后来新增场景。不能只凭通过总数证明范围一致。
- scripts/postgres_business_evidence新增scenario_coverage：只在execution_error完整通过后，从真实case nodeid提取当前已知场景通过次数，不接受调用者直接提供的成功计数。observed_scope_error在复核时按当前REQUIRED_SCENARIOS检查覆盖缺失/非法/最低次数；bool及未知键拒绝，仅返回固定code。build_report保存最小scenario_coverage，无原始payload/日志/业务数据。
- pilot_release_gate每次复核加入scope检查；backend.release_postgres_projection在有效上下文下同样检查并投影固定诊断；ReleasePostgresEvidence补缺少覆盖/非法覆盖的说明与重跑建议，保持不授予发布权限。历史缺覆盖报告即使status ready、summary通过、时间/干净上下文有效仍阻断。不是修改原报告或默认为通过。
- 原始封套绑定scripts.postgres_release_binding同步从已通过签名/合同/上下文的原payload重新提取scope，加入原observed完整比对。初轮18文件之前的联合检查因遗漏该期望投影更新，出现56 failed/31 errors，主要为postgres_binding_observed_mismatch；修复生产绑定后小范围135 passed。没有通过削弱fixture或跳过断言解决。新增两项scope_claim（人为增计数）/scope_missing夹具，均原签名封套不变而绑定拒绝。
- 新tests/test_postgres_readiness_scope 7项：当前范围正向、旧报告缺scope、新增场景缺行、次数不足、bool计数、私密未知键、从真实逐项结构提取/非法输入拒绝。pilot/production门禁与load_release_readiness current_gate及投影一致，输入报告字节不变，私密标记不投影。前端新增1项双原因说明测试。既有build_report测试补实际scenario_coverage断言。
- 初始核心5文件156 passed（3.22s，/private/tmp/fengkong-phase480-core.log）；原件绑定4文件135 passed（2.55s，-binding.log）；最终18文件671 passed（30.18s，-final.log），覆盖runner、intake、CI/receiver、review/bundle/reconcile/resume、OIDC/backup CI、readiness/preflight/gate及scope/原件绑定/工作区投影，1个既有Starlette告警。前端71文件320 passed（2.15s，-frontend.log），tsc+vite build通过（278ms，-build.log）。最终增加的build_report断言单独复验通过，见-scope-assertion.log。
- 实际Chrome5433以dev-auditor查看运营监控，仅将release-readiness GET替换为当前load_release_readiness实际产生的本机合成历史ready投影；缺scope原因及发布条件未满足展示正常，write_requests=0/page_errors=0。-browser.log、-scope.png（已实际查看）。这是合成报告展示检查，不是客户真实报告；未挂载到主API或修改业务数据。
- 独立只读核对479原raw可提取当前全部152范围；468原raw返回postgres_execution_required_scenario_missing。479原SHA仍6d8ae80c67491fb72052f81dbd82bbbc6f9ca471c4ea1e765c9e98868c7ce2a2，468仍93e4e76c3677e2b5cc9ae7e0cdc2aedd685992736dd61121c1e65f08b9957dcf。未补写/重签旧证据；本轮源代码已变化，不将479源码摘要扩大为本轮完整PG证明，未无关重跑数据库套件。
- 文档补当前范围复核、原件比对和旧报告恢复方式；相关diff --check、新测试文件空白检查通过。未执行客户OIDC/恢复、未伪造外部执行或独立批准，未提交/推送Git。
- 整体反思：本轮堵住新增必验范围在历史ready复核中的缺口，把原始验证、readiness、门禁、原件交接及运营提示连在一起，属于证据驱动发布主线；范围计数本身不是信任根，正式链仍核验签名/来源/租户/提交/独立批准。客户材料与干净受控提交仍缺，目标未完成。
- 下一阶段：综合审查当前业务闭环和客户发布交接的剩余明确缺项，优先验证一项真正阻碍试点交付的完整操作或恢复路径，避免只追加字段/摘要。保持历史原件和客户材料未提供的事实。

### 第481阶段：最终交付对验收范围扩大后的历史签收复核（2026-11-10完成）

- 上轮网页检查实际打开5433，并读取首页/指标配置/模型实验室/授信审批；页面运行无异常，审批页390宽无横向溢出，属于验证进展。未据此宣称所有页面或完整业务验收通过。本轮恢复480留下的最终交付链核验，先读取实际代码与当前工作树。
- 审查verify_final_delivery→verify_handoff→evaluate_report/verify_postgres_binding，以及最终reconcile_release_evidence和pilot_release_gate。最终交付确实重新复核当前范围及原始PG封套，既有签收/归档不替代当前验收；未发现需要再新增字段的缺口。
- 先执行customer_pilot_release、release_bundle_archive、final_release_acceptance、receive_final_signoff、verify_final_delivery、release_workflow_options六文件，86 passed（2.35s，/private/tmp/fengkong-phase481-final-chain.log）。覆盖现有打包/归档/签收/最终交付及流程选项；来源为本机合成材料和FakeClient，不是远端GitHub或客户执行证明。
- tests/test_verify_final_delivery新增两个完整链路回归：先以实际resume_release生成的合成生产交接及独立来源签收验证通过，再仅在测试进程暂时扩大REQUIRED_SCENARIOS（新增必需场景/现有场景最低次数+1）。两个固定ZIP、签名及请求摘要均保持原样，最终交付在handoff_readiness_invalid阻断；恢复原范围后同一材料再次通过。断言ZIP字节和两个固定请求原样，未重签/重哈希来配合通过。
- 最终上述六文件加postgres_readiness_scope共七文件95 passed（2.87s，/private/tmp/fengkong-phase481-final-chain-final.log）。本轮仅增加回归与阶段记录，不改运行逻辑、业务数据、原始PG或签名证据，不将479源码快照当作481证明；没有无关重跑前端/PG、客户OIDC或灾备。未提交/推送Git。
- 整体反思：480的历史范围复核已在最终交付操作中实际覆盖，避免继续重复增加摘要或门禁。这轮提供的是完整本机交付链的回归保证，不解决客户材料、干净受控提交或独立上线批准缺失。整体目标保持未完成。路演可读性观察保留为后续可用性输入，不以视觉优化替代业务及真实依赖验收。
- 下一阶段：按473实施路线图核对本机可完成的客户试点准备操作与缺项输出，优先解决会让实施人员无法继续的明确缺口；客户尚无接入材料时不调用外部探针、不编造验收成功，也不无限扩展重复证据工具。

### 第482阶段：材料准备清单纳入当前证据复核阻断（2026-11-10完成）

- 上轮分类：481补完整最终交付范围扩大回归，95项通过，属于进展。本轮先核对473实施路线图、实际ReleaseEvidencePreparation/evidencePreparationGuide和后端投影，发现准备清单仅依原报告check.status/passed计算待补证；当前PG范围/源码/时间或workspace观察已阻断时，历史passed仍可能让该项不计待补证。虽然旁边的诊断面板正确阻断，导出交接清单会遗漏重新验收任务。
- evidencePreparation保留recordedPass历史语义，新增needsFollowup；只将已有postgres_execution和workspace_observation固定status=blocked对应项目纳入待补证，显示“原报告记录通过，当前复核已阻断，需重新验收”。不把一个项目失败扩大为其他项目失败，不自行解析原始reason或重建后端门禁。重复/缺项/无有效报告仍沿原诊断；投影缺失不推断通过或失败，原记录通过继续明确仍需发布复核。
- ReleaseEvidencePreparation摘要改用needsFollowup计数，导出Markdown复用同一状态。新增两项参数化回归覆盖PG与workspace：原报告通过但当前阻断、其他OIDC项不受牵连、摘要计数及导出状态一致、私密reason不进入导出、输入不变、当前投影恢复通过后取消该项待补证。未改变验收要求、发布权限或服务端政策。
- 最终前端71文件322 passed（2.63s，/private/tmp/fengkong-phase482-frontend.log），tsc+vite build通过（226ms，-build.log）。本轮无后端运行逻辑或测试范围变更，不重复无关PG验收。
- 实际Chrome5433以dev-auditor打开运营监控，仅替换release-readiness GET为480保留的本机合成历史ready当前阻断投影。展开清单显示5项材料/4项待补证及PG历史通过当前阻断，点击导出读取实际下载Markdown，文字一致；write_requests=0、page_errors=[]。日志/private/tmp/fengkong-phase482-browser.log，下载-phase482-preparation.md，截图-phase482-preparation.png已实际查看。这是浏览器夹具验证，不是主API挂载或真实客户证据；未修改旧投影、业务记录、PG原件或签名材料。
- 实施路线图补清单当前复核与历史状态边界；相关diff --check及涉及未跟踪文件逐行空白检查通过。未提交/推送Git、执行客户OIDC或备份。
- 整体反思：修复的是实际试点材料交接遗漏，与480–481的当前范围复核一致，直接帮助实施人员继续已有验收流程，没有新增重复证据格式或门禁。真实客户材料、干净受控提交和独立批准仍缺，整体目标未完成。不能因待补证减少或清单导出成功就认定客户验收完成。
- 下一阶段：继续从客户业务办理与实施交接的实际阻断出发，核对固定版本业务验收入口、失败恢复及责任指引，优先处理明确可复现缺口；客户材料到位后按473路线恢复真实依赖，不以本机结果代替。

### 第483阶段：建单未取得响应后的原决策关联核对（2026-11-10完成）

- 上轮分类：482修复材料准备清单遗漏当前阻断并实测导出，属于进展。本轮按整体业务主线检查DecisionSandbox.createApproval与后端create_case：后端按租户/来源决策幂等建单，479已实际验证提交后丢弃响应恢复；但前端POST异常只通知底层错误，未保存待核对来源编号，缺少就地只读恢复入口。
- DecisionSandbox新增pendingApprovalRequestId，只在未取得成功建单响应时保存原result.request_id并带入查询输入。新面板明确可能已创建、申请关联非授信批准，提供“只读核对申请关联”，复用既有GET decisionExecution，不自动POST；缺关联/读取失败/查询其他决策都保留提示，仅同一来源决策查到approval_case_id或原决策建单成功时清除。现有成功响应后页面读取失败仍走477查看申请恢复，不误报未知建单。
- 原决策结果中的发起入口保留后端幂等重试，面板说明先核对、不要换另一条决策重复申请；明确校验/权限错误仍须修正。仅组件内存状态，不声称跨刷新恢复或解决所有未知建单；界面与用户手册要求离开前保存原来源编号。未改变后端政策、唯一约束、权限或审批门禁。
- 前端71文件322 passed（2.56s，/private/tmp/fengkong-phase483-frontend.log），tsc+vite build通过（273ms，-build.log）。黄金路径及Decision API两文件24 passed、635 subtests passed（14.66s，-business.log），1个既有Starlette弃用告警；包含真实事务丢弃响应后的来源幂等和证据关联，测试数据库隔离，不替代本轮PG或客户环境。
- 实际Chrome5433/dev-manager查询现有automatic演示记录，拦截建单POST为网络中断（不转发），验证来源编号及核对面板；GET原决策无关联后提示保留，GET503后保留，查询另一真实review决策后保留，最后仅浏览器GET合成CR-SYNTHETIC-483关联，提示消失并显示查看申请。aborted_creation_requests=1、other_writes=0、page_errors=[]，/private/tmp/fengkong-phase483-browser-v2.log；-pending.png保留待核对状态。本机响应夹具不证明真实网络中断后的服务端创建，真实事务层由479及本轮隔离测试覆盖。
- 初轮浏览器误假设automatic演示记录已有申请，检查发现没有，因此测试断言失败；未为迎合测试修改业务库。改为明确标记的合成GET关联，仅验证页面恢复，原-browser.log保留。未点击合成申请导航或真实创建申请。
- 用户手册3.5补来源决策核对、同决策重试与内存边界；相关diff --check及日志新增空白检查通过。未改旧PG/签名原件、客户接入配置或业务记录，未执行客户OIDC/备份，未提交/推送Git。
- 整体反思：476–479的模型→决策→申请恢复与真实事务验证在本轮补齐建单未知响应的可操作入口，改善试点办理而非继续堆叠发布摘要。当前客户材料、干净受控提交及独立上线批准仍缺，整体目标未完成；本机恢复验证不是客户验收成功。
- 下一阶段：回顾业务主链已有恢复能力与实施路线图，优先核对真实依赖配置静态检查能否指出可修复输入问题，以及批准材料到位后的执行入口，不扩展重复恢复工具或把本机结果包装为客户证明。

### 第484阶段：内置工作区适配命令的静态结构校验（2026-11-10完成）

- 上轮分类：483补未知建单响应的原来源只读关联恢复，实际浏览器及业务测试通过，属于进展。本轮回到真实依赖验收准备，检查runner静态配置与OIDC/backup/workspace内置入口，避免只继续前端局部恢复。
- 实际复现：workspace argv为[python,-c,pass,-m,scripts.customer_workspace_adapter]时，Python执行-c而不会执行模块；旧inspect_runner_setup仅查命令任意位置的-m/module，仍返回configured/failed=[]。后续真实执行已有输出合同阻断，不是能凭此绕过验收，但静态配置误导会浪费客户执行窗口。
- customer_evidence_runner的内置workspace识别扩展为模块名或脚本名，并新增固定workspace_invocation检查：必须恰为[解释器,-m,scripts.customer_workspace_adapter]，拒绝前置-c、附加参数或脚本直接调用，与既有OIDC/备份规范调用诊断一致。自定义不同名称适配器保持既有合同；不执行命令探测，不替换或导出原argv/路径/凭据。
- 新四项静态回归覆盖前置-c、额外参数、绝对脚本直调和规范模块调用；Popen/socket均设为禁止，断言对应失败、未执行标志及命令/路径不泄露。七文件runner setup/execution/CI、OIDC setup/CI、PG backup setup/CI最终309 passed、1 skipped（27.10s，/private/tmp/fengkong-phase484-setup.log）。跳过的是需RUN_OIDC_DEPENDENCY_CHECK显式开启的operator-installed依赖检查，不描述为真实OIDC通过；本轮未启动浏览器登录或恢复数据库。
- 实际CLI在清除继承客户secret的子进程环境运行两次--check-config：错误命令退出2/status blocked/failed=[workspace_invocation]，规范命令退出0/configured/failed=[]；adapters_executed和external_checks_performed均false。/private/tmp/fengkong-phase484-cli.log保留诊断目录与摘要；目录只含配置及诊断，不是客户证据。该pilot合成本机配置允许无签名排障，不能推断CI受信摄取或发布就绪。
- 发布手册补完整argv及静态边界；相关diff --check与未跟踪脚本/测试/日志空白检查通过。本轮无前端或业务运行逻辑变更，不无关重复构建/PG验收；未改主服务、业务数据、历史原件、客户材料或提交/推送Git。
- 整体反思：修复可复现的执行前误判，帮助客户从静态准备走向真实工作区验收，沿证据驱动交付主线推进。静态配置不证明实际依赖可用，真正客户OIDC/backup/workspace、干净受控提交和独立批准仍待提供，整体目标未完成。
- 下一阶段：结合473路线图审查现有真实依赖执行失败后的诊断与保留原件要求，优先处理明确的准备/恢复障碍；避免新增重复验收格式，也不将本机configured当作外部执行结果。

### 第485阶段：OIDC失败的本次执行诊断与后续适配停止（2026-11-10完成）

- 上轮分类：484修复内置workspace静态调用误判并实测CLI，属于进展。本轮检查runner失败保留/停止与备份恢复边界：workspace和backup已有固定检查项诊断，backup已有保留目标和远端未确认提示；OIDC失败只显示adapter_nonzero_exit/通用action，即使适配输出已标记login/refresh/logout等失败，摘要也不提供对应阶段，临时输出清理后交付人员难以定位。
- customer_evidence_runner复用既有diagnostics结构，新增六个OIDC合同检查项的固定修复建议：login、pkce_callback、token_refresh、logout、role_matrix、tenant_isolation。_failure_checks支持check_execution，本次OIDC诊断要求客户schema、passed=false、同租户、test_run_id等于当前execution_id及安全普通文件；仅保留已知failed/not_run名称，不复制原始错误、账号、会话、机器路径或响应。不建立新的证据格式，不将失败诊断当作成功执行。
- 新12项真实子进程参数测试（六阶段×退出0/9）写入合成失败payload并返回：验证blocked、固定诊断、原始私密标记不泄露、后续workspace/backup not_run，唯一交接文件runner-summary.json且安全检查通过。另8项范围/文件防护测试拒绝异租户、旧/缺执行编号、rehearsal schema、success输出、未知检查状态、符号链接、超大文件。
- 七文件runner setup/execution/CI、OIDC setup/CI/browser adapter合同、固定来源receiver共356 passed、8 skipped（25.46s，/private/tmp/fengkong-phase485-oidc-failure.log）。跳过1项显式operator-installed依赖检查及7项RUN_OIDC_BROWSER_TESTS浏览器演练；Node合同测试实际运行通过。此轮没有开启真实浏览器登录演练或客户外部验收，不把这些跳过项算作通过。
- OIDC指南补本次执行诊断、原始日志边界、后续适配停止和新编号/目录重试。相关diff --check及涉及未跟踪文件空白检查通过；无前端或业务逻辑变更，不重复无关构建或PG。未改主业务库/历史PG/签名材料，未触发客户OIDC/backup、远端工作流或提交/推送Git。
- 整体反思：本轮让真实依赖验收失败可定位并保留安全摘要，直接服务客户试点交付；既有备份进程停止不等于远端回滚的要求继续保留，没有扩大成功声明。客户材料、干净受控提交及独立批准仍缺，整体目标未完成。继续优先执行/恢复可用性，避免只围绕摘要字段发展。
- 下一阶段：综合回顾473实施路线与当前业务/证据入口，选择尚未验证的跨入口一致性或真实本机演练验证；客户材料缺失继续如实保留，不生成客户成功证据或追加重复工具。

### 第486阶段：当前源码的七场景真实浏览器OIDC本机演练（2026-11-10完成）

- 上轮分类：485补本次OIDC失败检查项和固定修复建议、356项测试通过，属于进展。此前7项真实浏览器演练显式跳过。本轮不继续新增字段，实际运行现有隔离演练验证当前前端/OIDC API/合成IdP/浏览器适配器的完整交互，回到真实依赖自动化的可执行性。
- 命令开启RUN_OIDC_BROWSER_TESTS=1，使用本机Chrome和已有NODE_PATH，在全新/private/tmp/fengkong-phase486-browser-tests运行tests/test_customer_oidc_browser_adapter.py；9 passed（147.12s，无跳过），/private/tmp/fengkong-phase486-browser-tests.log。包括Node合同、rehearsal摄取拒绝以及7场景浏览器交互。每个场景由既有rehearse建立独立SQLite、迁移/种子、API、前端和本机合成IdP，过滤继承的客户数据库/凭据配置，managed_process/ExitStack按原生命周期清理；未连接客户环境或更改5433主业务库。
- success：3次登录、3次PKCE交换、1次实际刷新、1次退出，六检查全部passed、适配器退出0。deny-refresh：1次登录/PKCE、0次刷新/退出，token_refresh失败，其后检查not_run。deny-logout：前三类身份检查通过，实际登录/PKCE各3次、刷新5次、退出0次，logout按预期失败；刷新次数为本次实际计数，不强求一次。
- wrong-tenant、wrong-password均在login检查阻断；错误密码没有PKCE交换。invalid-api显示预期api_configuration_error且授权/登录/PKCE/刷新/退出均0。api-redirect实际返回302但跳转目标访问计数0，login阻断。所有负向场景适配器退出1，测试断言将它们识别为预期拒绝；不是把失败输出改为成功。
- 独立读取7个实际输出目录（排除pytest current符号链接重复项），核对场景集合、退出码/通过状态、raw schema以及原始文件SHA256。每份实际rehearsal payload均被客户摄取合同拒绝；以匹配租户及执行编号调用485失败投影也因演练schema被拒绝，未为验证修改原payload。独立汇总/private/tmp/fengkong-phase486-verification.json及-verification.log保留checks、实际计数和每份raw/summary哈希。
- 全部产物明确local-synthetic-rehearsal、release_authorized=false，不包装/签名/摄取为客户结果。真实客户HTTPS issuer、账号权限、网络与备份恢复仍未验证；本机Chrome/SQLite/合成IdP也不能替代真实PG或客户IdP。本轮没有新实现缺口，未为增加阶段而修改业务代码或追加测试格式。
- 阶段记录空白检查通过；未改主业务数据、旧PG/签名原件或提交/推送Git。无新的前端实现改动，不重复485已通过的无关单元套件或再次构建。
- 整体反思：把此前跳过的完整浏览器链实际执行，验证了现有可用性及负向保护，符合真实依赖验收自动化方向。交付仍卡在客户材料、干净批准提交及独立上线批准，而非本机演练绿色；目标保持未完成。后续不以重复本机演练冒充外部进展。
- 下一阶段：核对客户执行/接收/运营展示是否对当前OIDC诊断和本机演练边界一致；优先实际可复现的跨入口问题。客户材料尚未到位时继续可交付本机工作，不编造客户证据或反复请求已明确暂缺的材料。

### 第487阶段：禁止摄取投影静默移除本机演练范围标记（2026-11-10完成）

- 上轮分类：486实际完成七场景浏览器OIDC演练及独立原件核对，属于进展。本轮核对执行/摄取/展示的本机证据边界，发现validate_customer_payload只依客户schema及检查值等判定；project_customer_payload随后会丢弃非合同字段。用486实际success原件仅在内存将schema改为oidc-e2e-evidence-v1，保留evidence_scope=local-synthetic-rehearsal，原校验返回errors=[]。这会让已显式标明演练的材料在投影后丢失范围，属于可复现缺口。
- scripts.pilot_readiness._status_for在OIDC/backup/workspace三个客户结构合同的共享入口，拒绝任何根evidence_scope字段，固定返回customer_evidence_scope_not_supported，不回显值。不扩展其他deployment/runtime合同。客户合同本就没有scope覆盖字段，不发明可自行声明的customer值；null、false或对象也不能当作未提供。摄取前验证与readiness直接读取封套均用同一规则，避免仅修投影前单一路径。
- runner既有_failure_checks同时拒绝带范围标记的材料，防止改schema的本机失败被投影为本次客户失败诊断。仍保留租户/执行编号、文件和检查名限制；不把不支持的标记识别成成功，不修改原件或降低签名/来源/独立复核要求。
- 新18项校验回归（三类×六种scope值）、3项真实batch摄取前拒绝且原件不变/无对应封套、3项直接readiness读取已封装材料拒绝且不泄露范围值/原件不变；OIDC诊断增加scope_override拒绝。初10文件485 passed（44.71s，/private/tmp/fengkong-phase487-scope.log），完善直接readiness及限定三类合同后最终10文件488 passed（51.03s，-scope-final.log），覆盖validator/intake/readiness/runner setup及execution/CI/receiver/bundle/OIDC CI/backup CI，无跳过。
- 独立再次读取486七份真实本机演练raw/summary，逐一比对此前保存SHA256全部不变；仅内存改schema，七份均含固定scope拒绝。/private/tmp/fengkong-phase487-original-verification.log记录场景及原件不变/改schema拒绝，不把负向payload当正向，也未签名/摄取改写副本。
- OIDC指南补三类客户合同不接受范围覆盖、保留原件并在批准环境重跑及检查能力边界。明确它无法识别所有伪造，删除标记或全面篡改仍须真实来源、签名、受控执行及独立复核，不宣称仅一个字段实现总防伪。相关diff --check及未跟踪文件空白检查通过。
- 本轮无前端实现或数据库业务变更，不重复无关构建/PG；未改客户材料、原签名/PG证据、主业务记录，未执行客户OIDC/备份或提交/推送Git。
- 整体反思：486实际演练为487提供真实原件对照，修复了跨摄取投影的来源语义丢失，比继续新增摘要更贴近证据驱动发布。客户接入材料、干净受控提交和独立批准仍缺，整体目标未完成；本机验收不能替代外部证据。
- 下一阶段：回顾当前验收准备、失败恢复与交接路径，对真实客户资料/授权缺项保持明确；优先解决真实使用中可复现的业务或跨入口问题，不继续为假想材料无限扩展字段规则。

### 第488阶段：批量决策已完成后列表刷新失败的结果保留（2026-11-10完成）

- 上轮分类：487修复本机范围标记在客户证据投影中丢失、488项相关测试通过，属于进展。本轮回到试点业务主链，审查DecisionBatchPanel.createAndRun/loadJobs及后端批量任务状态，发现完成响应没有写入jobs，只依赖随后列表刷新；刷新失败时仍显示先前created的queued状态，loadJobs错误通知又被随后成功通知覆盖，用户可能误判需要重新执行。
- loadJobs返回读取成功与否，可由调用方避免重复通知；createAndRun收到run完成响应后立即按原job ID保存完整结果，再刷新列表。刷新失败保留该次完成状态、成功/失败计数及失败项修正入口，并以单条通知同时说明实际结果和只读刷新方式，不把执行成功说成失败，也不把列表读取异常隐藏。刷新失败不清空jobs，不再次POST；后端权限、幂等和证据合同不变。
- 刷新按钮增加明确aria-label=刷新任务列表，执行期间disabled，便于无障碍操作并避免用户在创建/执行中交叉刷新。首轮浏览器已验证完成结果保留，但按名称定位刷新按钮失败，查明原按钮只有符号与title；补名称后完整重验。保留/private/tmp/fengkong-phase488-browser.log，不把测试定位失败当成后端故障。
- 实际Chrome5433/dev-manager分别验证全部成功/部分成功两种浏览器响应夹具：拦截create/run各1次，首次及再次列表GET返回503，页面仍显示完成/部分成功，queued消失，部分成功的失败项修正入口可见；恢复GET后只读刷新成功。每种creates=1/runs=1/list reads=5/other writes=0/page errors=[]，/private/tmp/fengkong-phase488-browser-v2.log。所有create/run均未转发后端；数据为明确合成批次，不声称真实服务器完成该批任务，未改现有业务库。
- 最终前端71文件322 passed（3.66s，/private/tmp/fengkong-phase488-frontend-final.log），tsc+vite build通过（295ms，-build-final.log）。后端现有批量任务23 passed、16 subtests passed（4.42s，-jobs.log），1个既有Starlette告警；不将隔离测试扩大为真实PG或客户环境验收。首轮前端/构建也通过，补按钮语义后已最终重跑。
- 用户手册3.5补已收到完成响应后的只读恢复及未收到响应边界；相关diff --check及阶段日志空白检查通过。没有实现跨刷新持久恢复、不声称解决未知批次创建或执行响应全部场景；未改PG/签名历史原件、客户配置或提交/推送Git。
- 整体反思：补齐批量业务执行→台账→失败项修正的可用性，避免因读故障误导重复执行，符合模型/规则/授信平台主线；未再扩展发布摘要。真实客户接入、干净受控提交与独立批准仍缺，整体目标未完成。
- 下一阶段：综合回顾已完成的单笔/批量恢复与客户实施路径，优先核对已知任务与来源编号能否稳定定位及保留固定资产，避免重复新增相同恢复机制；客户材料到位时按既有路线推进真实验收。

### 第489阶段：历史批量任务按ID只读定位与新批次号去重（2026-11-10完成）

- 上轮分类：488修复完成结果在列表读取失败时遗失，实际浏览器及后端测试通过，属于进展。本轮核对任务长期定位：后端list默认50条且已有受租户权限保护的GET /decision-jobs/{id}，前端只有最近列表入口，历史任务不能按已知ID找回；nextJobKey仅秒级时间戳，同秒新建会撞已有job_key。
- api补decisionJob对既有GET的编码调用；任务台账提供“按任务ID查询”（明确非job_key），将读取到的原任务按ID合并并定位，结果标题展示任务ID。仅GET，不以当前表单/模型/管线重新计算，也不自动运行queued任务。失败明确下方仍为先前读取结果，不将原结果当成本次查询成功；只读角色可用，后端租户边界不变。
- 最近列表说明默认50条并提醒保存历史ID；刷新最近列表仍按现有语义可能不含原历史任务，不宣称查询结果跨刷新持久保存。列表/定向读取共用读请求epoch及busy，忽略过时/卸载响应，读取中禁用交叉刷新/创建，避免晚返回覆盖当前读取结果。
- 自动新job_key在既有时间戳后加入crypto.randomUUID，仍符合4–119位合同；不替换既有任务或改写用户手动填写的原样重试编号。没有削弱同号不同内容409或允许通过换号掩盖未知旧执行。
- 最终前端71文件322 passed（2.72s，/private/tmp/fengkong-phase489-frontend.log），tsc+vite build通过（291ms，-build.log）。真实服务端既有跨租户单任务GET/同key隔离测试1 passed、22 deselected（3.10s，-tenant-isolation.log），1个既有Starlette告警；有意只运行相关隔离场景，不称全量后端测试。
- 实际Chrome5433/dev-auditor两次独立页面，将浏览器Date固定同一秒：新key具有相同时间戳、UUID不同且满足合同。最近列表GET为空，按ID读取本机合成历史任务成功，结果展示原任务ID/完成状态；查询合成不存在ID返回404后明确保留先前结果。每页定向查询成功1次、writes=0/page_errors=[]，/private/tmp/fengkong-phase489-browser.log。这是响应夹具及固定时间验证，不是客户真实历史任务或新增业务记录。
- 用户手册补任务ID/job_key区别、最近50条/历史查询、查询失败及重试编号边界；相关diff --check及阶段日志空白检查通过。未改主业务数据、PG/签名原件、客户配置，未执行外部验收或提交/推送Git。
- 整体反思：补齐批量任务长期查找和明确定位，衔接固定资产证据及失败修正入口，直接提升试点可用性；本轮未新建服务端查询合同或重复证据工具。真实客户材料、干净受控提交及独立批准仍缺，整体目标未完成。
- 下一阶段：整体回顾单笔/批量恢复、材料准备、真实依赖及最终交付入口，按实际证据选择剩余明确缺口；避免继续同类小功能堆叠，不把本机UI与演练通过扩大为客户上线就绪。

### 第490阶段：当前工作区完整PG业务与最终交付链集成复验（2026-11-10完成）

- 上轮分类：489补历史任务只读定位与新批次号去重并实际验证，属于进展。480–489分别改变当前范围复核、材料准备、单笔/批量恢复及客户证据边界；本轮不追加局部字段，以完整本机PG和最终交付链复验作为集成检查，保持整体方向。
- 使用既有scripts.local_postgres_acceptance、/opt/homebrew/opt/postgresql@17/bin，在确认不存在的新/private/tmp/fengkong-phase490-pg建立专属0700集群、Unix socket且TCP关闭，核对服务身份后创建business/restore/migration三库，执行迁移及完整固定业务套件。CLI status=passed/failures=[]/cluster_stopped=true，/private/tmp/fengkong-phase490-pg-command.log；执行日志在私有目录execution.log。
- 实际152 passed、635 subtests passed、零failed/skipped/not_run/deselected，153.70s，1个既有Starlette告警。三库current/expected head均20261027_0125、difference_count=0/differences=[]且结构检查read_only=true。包含479的提交决策/申请丢弃响应恢复及既有并发、冻结版本、资料、审批、授信台账/交易等当前固定场景。不能从PG套件推断未包含的所有前端场景通过。
- 原始执行run_id 4500029a-a438-49d0-a63c-0a2f4c4bc013，UTC 2026-11-10T03:33:07.304061+00:00 → 03:35:42.651606+00:00。792输入文件，执行前/后及独立后验source_tree_hash均d8330549268967d63d9aeb0f966a895490497d3511e1e98a5f7128894a6957e8，HEAD仍db30f6dc8b175d29fd973636afcf0a374ca35f64、tracked_inputs_clean=false；执行期间未修改源码。
- 原raw SHA256 881dd26fbc081193c279dca2686001b11deabc6b4cac67b63d0a4300493c58fa；本机summary canonical hash 06a7e110efe67010bae54559d543f2dcd8d8dfbdaf5463dcddb0e177c92f8742。独立核对execution_error=null、当前152范围完整、源码观测三次相等、原始哈希及summary hash、三库结构一致，pg_ctl status=3确认专属集群已停止。/private/tmp/fengkong-phase490-verification.json和-verification.log保留结果；原raw/summary保留私有目录，未改旧479原件。
- 另执行11文件最终交付集成链（customer_pilot_release、archive、final acceptance、signoff reception、final delivery、workflow options、PG当前scope/binding、handoff、reconcile、resume），213 passed（8.79s，无跳过，/private/tmp/fengkong-phase490-release-chain.log）。这些来源是本机合成签名/材料及FakeClient，不是远端GitHub/客户回执。487–489之前已完成各自相关前端和摄取回归，本轮无新实现不无关重复构建。
- 当前真实release_context_error仍postgres_execution_source_not_clean；本机通过并未放行发布，customer_evidence=false/release_authorized=false。未签名/摄取/挂载本轮PG为客户证据，没有独立客户批准；客户OIDC、客户恢复及受控源码提交仍待准备。未改主业务库、历史证据或提交/推送Git。
- 阶段记录空白检查通过。docs不属于既有源码观测输入范围，本轮记录更新不改变上面的792项摘要；后续源码变化仍须按其真实快照判断，不能把本轮结果扩大为未来版本证明。
- 整体反思：本轮以真实隔离数据库和完整最终交接链检验近期变更的协作，恢复集成节奏，避免持续只做局部文案。当前业务与本机验收能力可继续完善，但正式客户试点交付的缺项是客户材料、干净受控提交和独立批准，不能靠多次本机绿色补足，整体目标仍未完成。
- 下一阶段：依据当前完整基线审查剩余实际使用障碍，优先围绕企业资料/模型/规则/授信主路径或实施恢复的可复现问题推进；不重复执行同一套件冒充新进展，客户材料到位后恢复真实环境验收路线。

### 第491阶段：批量任务领取版本冲突的409响应与PG强制回归（2026-11-10完成）

- 上轮分类：490完整PG及最终交接链复验并保留绑定原件，属于进展。本轮审查批量执行服务端并发，DecisionJobRecord已有ORM row_version防止两个旧版本都领取成功，但领取commit的StaleDataError被路由通用异常转换为500，未明确表示另一个请求已更新任务。不是声称既有机制允许重复执行。
- 新共享DecisionJobApiTest真实API回归，用before_flush仅控制交错：外层请求读取queued/version1后，在实际领取flush前由另一真实TestClient请求领取、执行并完成；不替换SQL、execute_decision或业务提交。修复前实际返回500 DECISION_JOB_EXECUTION_FAILED，/private/tmp/fengkong-phase491-reproduction.log保留失败。测试期望409并核对胜出任务status/results/failures/evidence/row_version保持一致。
- backend.decision_jobs仅在领取running的首次commit捕获StaleDataError，rollback后返回409 DECISION_JOB_STATE_CONFLICT，提示只读查询原任务。沿用现有行版本，未移除锁/冲突、未自动重试或替换job_id；完成任务仍按原幂等语义返回。其他不可预期异常仍不冒充版本冲突。
- 测试核对数据库仅1个DecisionExecutionRecord、1个DecisionWebhookDeliveryRecord、1条decision_job_completed审计；旧请求没有覆写胜出结果或重复生成回调。业务/API两文件41 passed、16 subtests passed（7.35s，/private/tmp/fengkong-phase491-business.log），最终新增审计唯一断言单独1 passed/23 deselected（2.58s，-audit.log），1个既有Starlette告警。
- PostgreSQL新增test_postgres_stale_batch_run_claim_preserves_winner_evidence，复用相同共享场景，TestCase.run不调用SQLite setUpClass，setUp前后及结束核对PG原引擎。纳入REQUIRED_SCENARIOS，当前固定范围152→153。证据/当前scope/本机编排三文件100 passed（3.60s，-evidence.log）。用户手册补领取409后的原任务只读核对，PG指南补新必验场景及旧报告边界。
- 实际使用既有本机入口在全新/private/tmp/fengkong-phase491-pg创建专属Unix socket/TCP关闭集群与business/restore/migration三库，完整153 passed、635 subtests passed，零failed/skipped/not_run/deselected，126.07s，1个既有Starlette告警。三库head均20261027_0125、ORM差异0；CLI status=passed/failures=[]/cluster_stopped=true，-pg-command.log及私有execution.log保留结果。
- run_id aaf367ba-254f-4f41-b2d4-17bf2a0e6a23，UTC 2026-11-10T03:42:23.206514+00:00 → 03:44:30.987116+00:00；792输入文件，执行前后及独立后验source_tree_hash均12438e42ea5c6955134de6d2f1f67768850966ad02e3a4a0f55618a73800fa22，HEAD仍db30f6dc8b175d29fd973636afcf0a374ca35f64、tracked_inputs_clean=false。本轮执行期间无源码变化。
- 原raw SHA256 d4199359870e0aa505864bc2a00780b284046ec8230f3972c306d0fe489166c3，summary canonical hash 1741d2b8ea6074d5128615a9b733e9d6188547912ac7f5b2669d8b687f735dbb；独立验证原件/hash/summary、153项范围、源码相等、三库结构及pg_ctl status=3。/private/tmp/fengkong-phase491-verification.json及-verification.log保留结果。490原raw SHA仍881dd26fbc081193c279dca2686001b11deabc6b4cac67b63d0a4300493c58fa，当前execution_error=postgres_execution_required_scenario_missing，不改写旧报告。
- 当前release_context_error仍postgres_execution_source_not_clean、customer_evidence=false/release_authorized=false。无新前端实现，不无关重复构建；未改主业务数据/旧签名、执行客户OIDC/恢复或提交/推送Git。相关diff --check及未跟踪证据脚本/测试/阶段记录空白检查通过。
- 整体反思：本轮把489历史任务只读查询衔接到服务端真实并发冲突，完整覆盖共享SQLite与PG实际API/事务，而非只增加错误文案。检查范围是领取阶段过时行版本的确定性交错，不宣称覆盖所有进程崩溃/队列恢复或多实例故障。客户材料、干净受控提交和独立批准仍缺，整体目标未完成。
- 下一阶段：回顾批量执行在进程中断后的既有状态与人工恢复能力，先核实实际实现/已有测试再选可交付缺口；不绕过正在执行状态、不把当前本机153项绿色当客户放行。

### 第492阶段：全部失败批次的终态幂等与失败证据保留（2026-11-10完成）

- 上轮分类：491修复领取并发冲突并以153项完整PG复验，属于进展。本轮检查进程中断/恢复实现，确认running没有可据时间自动接管的租约/心跳机制，现有服务仍阻断running；没有为了恢复便利将其直接改状态。另发现明确缺口：run只对completed/completed_with_errors幂等，所有条目失败后的failed却允许重新执行，改写完成时间/结果证据并生成新回调，违反原失败保留语义。
- 新共享test_all_failed_job_replay_keeps_original_failure_evidence_and_callback使用真实API创建仅含无效客商的任务，实际执行到failed，再重复run。修复前idempotent=false的断言实际失败（/private/tmp/fengkong-phase492-reproduction.log）。backend.decision_jobs将failed纳入终态幂等集合，重复请求返回原结果，不更新原任务；running保护和491冲突处理保持。
- 回归比较整个原任务响应（除本次idempotent标记）、原失败详情/完成时间/行版本/哈希，回调列表和完成/排队审计ID/hash逐项相同，数据库无新增DecisionExecutionRecord。修正仍沿既有失败项新请求流程，不恢复原failed重算，不绕过未知running。用户手册及PG指南补终态与中断边界。
- 业务/API、PG证据/范围/本机编排五文件142 passed、16 subtests passed（16.50s，/private/tmp/fengkong-phase492-business.log），1个既有Starlette告警。PG桥接复用共享场景并核对原PG引擎，不调用SQLite setUpClass；原491桥接提取为共享调用器，原场景保持。新增test_postgres_all_failed_batch_replay_preserves_evidence_and_callback纳入必验，153→154项。
- 新/private/tmp/fengkong-phase492-pg由既有local_postgres_acceptance创建专属集群及三库，TCP关闭、核对身份、完整迁移及套件：154 passed、635 subtests passed，零失败/跳过/未执行/过滤，140.63s。三库head 20261027_0125、ORM差异0；CLI passed/failures=[]/cluster_stopped=true（-pg-command.log，私有execution.log）。独立pg_ctl status=3确认停止。
- 实际run_id 1c2cd8d1-70ea-4981-a971-31e7ee8c88c3，UTC 2026-11-10T03:48:52.588283+00:00 → 03:51:14.883806+00:00；792输入，执行前后及独立后验源码摘要5e21a52d3886b0d92b1ddec0a43a8b4cbffbe001b36271fec91fb4f11103d79e，HEAD仍db30f6dc8b175d29fd973636afcf0a374ca35f64、tracked_inputs_clean=false。原raw SHA256 fe7279c7a469f8675e964ac4265d87258af4cc348c89e8f95616de907e0ad127，summary hash 7e8b117822068f1ef2436bcd6dd03e19f3c2b3d606db6689b6a382cf02369a1c；独立核对scope/raw/summary/源码/三库及停库，-verification.json/-verification.log留存。491原raw哈希仍d4199359870e0aa505864bc2a00780b284046ec8230f3972c306d0fe489166c3，现因缺新增场景拒绝，未补写旧原件。
- release_context_error仍postgres_execution_source_not_clean、customer_evidence=false/release_authorized=false。无前端实现改动，不重复无关构建；未改主业务记录、旧签名或客户材料，未执行客户OIDC/恢复、提交或推送Git。相关diff --check及未跟踪文件空白检查通过。
- 整体反思：本轮修复实际失败证据可被覆盖的缺口，与固定版本、历史失败保留和新请求修正主线一致。真实running进程中断的可恢复性仍是明确架构缺项，不能把终态幂等修复称为全部中断恢复。客户材料、干净受控提交及独立批准仍缺，整体目标未完成。
- 下一阶段：针对running中断恢复，先梳理现有事务/逐笔幂等/回调边界，形成可验证的执行所有权与恢复方案；不得用时间超时直接重跑，也不为暂缺客户材料伪造外部结果。

## 第493阶段：批量完成与沙箱回调原子保存，并明确中断恢复设计（2026-11-10）

- 上轮按用户要求实际打开5433页面并以Chrome检查首页，确认API连接、无页面异常和横向溢出，取得页面证据；属于只读验证进展。本轮继续主线，复核492遗留running恢复问题，没有按等待时长直接重置或重跑任务。
- 发现并修复收尾事务缺口：原run先提交任务终态/完成审计，再创建并提交沙箱回调。现在收尾同一事务保存终态、完成审计、沙箱回调及首次模拟投递审计；_attempt_delivery新增显式commit参数，首次模拟不自行提交，独立重试/人工补发维持原提交行为。该路径没有外部网络I/O，不冒充生产HTTP投递或完整outbox能力。
- 共享新增test_callback_failure_rolls_back_completion_and_callback_but_keeps_committed_items：真实API首次模拟尝试后注入异常，修复前实际失败（任务completed而非预期running），原日志/private/tmp/fengkong-phase493-reproduction.log。修复后返回500，独立查询确认running、无完成时间/聚合结果/结果及证据哈希、无回调/投递审计/完成审计，已提交单笔仍恰一份；随后run返回409 DECISION_JOB_ALREADY_RUNNING。没有删除先前决策来伪装全部回滚。
- 测试覆盖批量API、PG执行证据/readiness范围/本机编排共4文件，126 passed、16 subtests，6.89s，只有既有Starlette依赖警告；日志/private/tmp/fengkong-phase493-business.log。PG桥接复用共享断言，不调用SQLite初始化，新增test_postgres_batch_callback_failure_keeps_completion_atomic并纳入必验，完整范围154增155。
- 执行现有local_postgres_acceptance CLI，独占全新/private/tmp/fengkong-phase493-pg，PG17私有socket/TCP关闭，实际核对服务身份。155 passed、635 subtests，93.23s，零失败/跳过/未运行/漏选。business/restore/migration三库均20261027_0125，ORM差异0。专属集群正常停止，独立pg_ctl status退出3。
- 本轮run_id ef20ada2-8c78-461e-ac64-b558df744a68，UTC 03:57:46.276195至03:59:20.630967。源码执行前后及独立复核一致：792文件，hash c7c8a020514f5fef1443e5ac48b740c74c51c016a09502c0be7a93f5bf500aef。原件SHA256 33f54af459526342c6ec13c923602e8951e0c85031a6a71e2b6576cefd76b1e8；summary规范哈希ddc52ee355e25ea077632e166b3c99c095eea9fbc1b15835b6eb3baa23049552。执行passed、release_context_error=postgres_execution_source_not_clean，不代表发布授权。
- 独立核验/private/tmp/fengkong-phase493-verification.json及.log，原始执行/摘要哈希、源码、三个schema、场景三阶段及集群停止均核对。初次临时核验脚本因canonical_json返回字符串及release_context_error所需commit_sha参数调用不符而报错，修正脚本后重新核验通过；未改运行源码或执行原件。492原件SHA仍fe7279c7a469f8675e964ac4265d87258af4cc348c89e8f95616de907e0ad127，当前缺新必验场景；保留历史原件，不补写旧报告。
- 新增docs/decision-job-interruption-recovery-design.md，按实际逐笔内部commit、内存失败数组、仅资产冻结而非输入冻结的事实列出崩溃位置和后续要求：逐项持久化、固定输入/质量证据、代际所有权与租约、同事务写入隔离旧执行器、恢复对账、唯一完成事件与外部分发。明确不允许只在单笔调用前后检查租约；需要先消除内部commit对旧执行器隔离的破坏，再开放恢复API和界面。更新用户手册与PG指南。
- 整体反思：本轮直接减少客户批量授信集成中“任务完成却缺回调”的证据不一致，未新增偏离评级/额度/账期决策主线的外围模块。running中断接管、持久化失败项、固定数据输入仍未实现，不能把沙箱收尾修复称为完整恢复。客户OIDC/远程备份材料、干净受控提交和独立批准仍缺；本机通过不替代这些证据。未提交/推送Git，未改主演示业务库，未重复前端构建（无前端变更）。
- 下一阶段：依据恢复设计先改造逐笔事务边界及持久化条目，验证原子结果/失败保存和冻结输入；通过真实PG隔离/崩溃场景后，继续执行所有权及受控恢复入口。

## 第494阶段：批量逐项持久化、外层事务与只读进度（2026-11-10）

- 上轮493已修复并真实PG验证沙箱收尾原子性，属于进展。本轮按恢复设计先实现逐项日志与事务边界；不把日志表当作已经具备输入冻结、所有权或自动恢复。
- 新增DecisionJobItemRecord及迁移20261110_0126，主键(job_id,item_index)，保存租户/原请求与排队资产哈希、pending/succeeded/failed、原结果或失败、结算时间与内容哈希。新任务的pending条目和queued审计同事务；历史数据不补造执行结果，旧queued实际领取时才初始化pending，旧running/终态维持阻断/幂等。存在日志时直接或跨多版本降级均在DDL前拒绝。
- execute_decision和DecisionExecutionRepository.save新增默认开启的commit开关，单笔原API行为保持。批量显式commit=False，由条目结算提交单笔及日志；保存点隔离唯一请求竞争。针对SQLite旧事务模式，在首个保存点前建立真实外层BEGIN，避免释放保存点意外提交。三处既有失败路由观测提交路径改为非提交模式下flush并标注preserve_transaction，批量与失败日志一起提交；其他失败rollback后持久化通用/明确失败。日志保存/提交异常不进入执行异常重试路径。
- 批次收尾改从持久化条目聚合。新增GET /decision-jobs/{id}/progress，要求decision_api:view和任务租户权限；校验原请求/资产、索引、条目哈希，终态同时核对原聚合结果与数量。响应no-store，无业务写入，历史无日志明确不可据此认定未执行。内容哈希不等同独立客户来源或外部签章。
- 新共享测试证明日志保存前异常会回滚已flush的单笔及其审计；失败条目提交后中断会保留failed/pending及原诊断；读取无SQL写入、审计角色可查、外租户404/无认证401、篡改409。493收尾故障测试追加核对成功日志保留。原幂等资产测试的人工新快照fixture同时保持排队日志资产一致，原执行证据仍不变；新增迁移测试确认旧running不回填并阻断有损降级。时区单测覆盖同一时刻的UTC/东八区/SQLite无时区表示。
- 首轮本地测试发现新表需要更新基线表集合，以及人工新快照fixture需同步其排队日志，修正后通过。一次扩展命令误写不存在的test_tenant_rollout.py导致零测试，保留-final.log，按实际test_tenant_rollouts.py重新执行；未把该失败当通过。最终7文件162 passed、109 subtests，19.46s，日志/private/tmp/fengkong-phase494-business-final3.log，仅既有Starlette警告。
- 前端新增DecisionBatchProgressPanel及只读入口，任务切换/版本变化清理旧日志、请求epoch隔离旧响应、读取失败不展示旧进度。分别说明running的原汇总零值、持久化结算记录及尚未形成批次完成结论；pending表述为尚无结算记录。历史无日志不补造，异常不引导重跑。修正已开启sandbox却暂无回调时错误显示未配置回调的文案。72文件325前端测试、tsc+vite构建通过（-frontend.log、-build.log）。
- 实际Chrome1440宽检查：审计身份进入批量页，GET合成running任务与逐项响应，成功/失败/pending、0分、读取失败清除旧证据均验证；2次progress GET，无POST/业务写入、无pageerror/横向溢出。日志/private/tmp/fengkong-phase494-browser.log，图-progress-preview.png。该浏览器验证使用明确合成响应，不是主API已部署新迁移或客户依赖证据；主8433/5433未重启或迁移，使用新后端前须先迁移至0126并重启。
- 首轮真实PG/private/tmp/fengkong-phase494-pg实际3 failed、155 passed、635 subtests（89.22s），原件SHA790586ca1fc179e2cff5b75106f52a95598e09b39a61d7f4ce527666b26c8f27原样保留。失败均为读取已结算日志时哈希不一致；两轮cluster配置timezone=Asia/Shanghai，定位为有时区时间被replace而非转换。修复为有时区astimezone(UTC)、SQLite无时区按UTC解释，未放宽哈希比较，旧失败原件不修写。
- 修复后新建专属/private/tmp/fengkong-phase494-pg-fixed并完整重验：158 passed、635 subtests，89.69s，零失败/跳过/漏选/未运行。三个新增必验场景将范围155增158；既有历史迁移场景新增PG条目日志直接及跨多步降级保护，检查结构与数据完全不变。business/restore/migration三库均20261110_0126、ORM差异0，私有socket/TCP关闭并核验服务身份，两轮集群均已正常停止，独立pg_ctl status均退出3。
- 最终run_id b5dad050-acfb-451e-9c99-c526340bafe2，UTC04:14:11.029742至04:15:41.754583。795源码文件执行前后及独立复核一致，hash62e9dfcf7aefecdf7674da83a17f4108667cac74a46484ea7acd8f8346458dbb；原件SHA97eab6a67bfc618b47aa6c2887401c550f489aeede6d51d2acc60f44e2c15eb6，summary规范哈希9823b3d1a8e2792bd7a931318cd7c7f38d6227964fe343a768458bc2e6449515。execution_error=null，但release_error=postgres_execution_source_not_clean。独立核验/private/tmp/fengkong-phase494-verification.json及.log，核对5项关键场景完整三阶段、原始/摘要哈希、源码、schema和停止状态；493原件SHA仍33f54af459526342c6ec13c923602e8951e0c85031a6a71e2b6576cefd76b1e8，当前缺必验场景，不补写历史报告。
- 更新恢复设计、手册及PG指南。整体反思：本轮针对批量评级/授信接入的实际中断不确定性，减少结果丢失与人工核对成本，并用真实PG暴露时区差异；未扩展无关外围业务。逐项日志尚不保证待执行输入固定，也不授予接管旧执行器的能力；仅冻结资产和保存已执行结果，不得称为完整可恢复任务。客户OIDC/远程恢复、干净受控提交及独立批准仍缺，整体目标继续。未提交/推送Git、未改主演示业务数据或旧验收原件。
- 下一阶段：捕获批量条目的固定规范化输入及质量证据，并处理同request_id历史结果与当前排队资产不一致的受控对账边界；之后推进所有权/generation隔离及真实PG竞争/崩溃验证，再开放恢复入口。需安排本机预览服务受控迁移/重启后验证真实查询链路，不能用本轮合成界面图替代部署验收。

## 第495阶段：批量排队输入与质量证据固定及既有执行对账（2026-11-10）

- 上轮494实现逐项事务、日志及真实PG验证，属于进展。本轮沿恢复设计补齐固定输入前提，没有增加自动恢复、租约或运行中重跑入口。先复核现状：原排队仅冻结模型图，逐笔执行仍动态读取客商与质量证据；同request_id的已有结果仅按请求载荷哈希命中，不能证明它消费了本批次固定数据。
- 新增backend/decision_input_snapshot.py，捕获服务器内部decision-job-input-snapshot-v1信封：租户、request_id/请求哈希、捕获时刻、规范化输入、来源、有效质量策略及质量证据。信封存于原job.asset_snapshot_json.items[].input_snapshot，不增加DDL；独立快照哈希、原任务整体assets_hash和排队审计中的哈希列表共同绑定。图自身的逐项assets_hash保持模型图语义。
- 捕获分ready/blocked/reused_execution。ready运行时消费原数据及质量证据，仍重新解析当前有效质量策略，内容或版本变化明确DECISION_JOB_INPUT_POLICY_CHANGED，防止旧快照绕过新门禁。blocked保留排队时明确错误，后来补齐/放宽不消除原阻断。排队前已有同请求结果固定其ID与输入/资产/evidence哈希，不冒充按新批次重算；排队后才出现的同号结果只有输入、质量与图资产一致才复用，否则DECISION_JOB_EXECUTION_BINDING_CONFLICT并保留原单笔结果。
- execute_decision增加仅服务器传入的frozen_input参数；外部请求契约未开放该字段。原单笔API默认路径保持。新增执行trace的batch_input_capture摘要并由trace/evidence哈希覆盖；唯一请求竞争后命中既有记录也检查绑定。successful_item_evidence扩展捕获与实际执行的输入/质量/资产关联校验，旧终态无捕获仍保留原只读语义。
- 原running继续409、原三类终态继续幂等；历史queued没有输入捕获版本时明确DECISION_JOB_INPUT_SNAPSHOT_MISSING且不领取，不在首次运行时伪造排队历史。缺失/篡改信封都不进入running，无新决策。要消费新资料须先确认原queued再明确新建任务，不对running盲算；未修改任何历史任务数据来补造快照。
- 6项新增共享场景：排队后客商缺必填字段仍使用排队原画像；质量策略收紧阻断及原required阻断在放宽后仍保留；排队后同号不同数据结果拒绝且原证据不变；历史缺失/篡改输入不领取任务；实际合成客商导入并提交后质量verified固定，随后画像/哈希变化仍使用原输入和已捕获质量证据；相同输入迟到执行仅复用原单笔。原排队前幂等执行证据测试继续通过。导入helper支持指定独立合成信用代码，避免污染其他测试fixture。
- 最终7文件168 passed、113 subtests，20.99s（/private/tmp/fengkong-phase495-business-final.log），仅既有Starlette警告。中间3文件51/55 passed分别保留-initial.log/-business.log。本轮没有伪造客户资料，verified仅指测试内实际走过的数据合同导入链，不是客户实测来源。
- 前端逐项进度增加排队固定、原输入/质量阻断、关联既有执行与历史缺失的说明及输入快照摘要；不展示输入全文，不把既有结果称为重算。72文件326测试与tsc+vite构建通过（-frontend.log、-build.log）。实际Chrome1440宽使用明确合成GET响应验证新标签、0分、旧证据读取失败后清除；2次progress GET、写请求0、pageerror0、横向溢出false。日志/private/tmp/fengkong-phase495-browser.log，截图-progress-preview.png；该图不证明主API已部署，主8433/5433仍未迁移重启，须另做真实预览切换验收。
- PG新增6个强制共享桥接场景，完整范围158增164。使用全新/private/tmp/fengkong-phase495-pg专属PG17，私有socket/TCP关闭、真实服务身份核验。164 passed、635 subtests，89.83s，零失败/跳过/未运行/漏选。business/restore/migration三库20261110_0126、ORM差异0，集群正常停止，独立pg_ctl status退出3。
- run_id c94b0ae2-f778-45e5-aa7e-f4f4222f80a2，UTC04:25:37.014691至04:27:07.877405。796源码文件执行前后及独立复核一致，hash34dfd7f32cab97dba7ab4219ec004faf5e3d15b8198201f9d8ae54f123113e6c。原件SHA706d78603a2f4d3af3098779e8ce67fc8fa599ac8b62f19df2a155f487697fba；summary规范哈希47d73147de9fc14a84d1aebdb04c15cab058b195c7a4337ab5ff4fd99446c6c3。execution_error=null，但release_error=postgres_execution_source_not_clean；没有受控干净提交，不能发布。独立核验/private/tmp/fengkong-phase495-verification.json及.log，6项新场景完整三阶段、原始/摘要哈希、源码、三库schema与集群停止均已检查。494原件SHA仍97eab6a67bfc618b47aa6c2887401c550f489aeede6d51d2acc60f44e2c15eb6，当前缺新必验场景，不修改历史原件或补写场景。
- 更新恢复设计、PG指南与用户手册。整体反思：本轮解决企业批量评级/授信中排队到执行期间资料漂移、旧质量策略旁路和同号结果错配，直接服务固定版本、可解释与可复验主线。固定的质量证据反映捕获时点，非当前资料仍一致的承诺，更非外部客户真实性/标签有效性证明。逐项日志和输入固定不等于安全恢复，执行所有权及旧代际隔离仍未完成。客户OIDC/远程备份、独立批准和受控干净提交仍缺；未提交/推送Git，未改主演示业务数据或历史证据。
- 下一阶段：先推进本机预览服务的受控迁移/重启及真实查询验证，解决前后端运行版本未同步；随后按既定恢复设计增加执行所有权与代际隔离，在真实PG验证旧执行器无法写入后再开放恢复入口，不以时间超时直接重跑。

## 第496阶段：本机预览受控迁移重启与真实页面链路验收（2026-11-10）

- 上轮495完成排队输入/质量固定及164项PG验收，属于进展。本轮解决已明确存在的运行版本差距：前端读取新源码，但原8433后端仍为PID91608旧进程、SQLite头20261027_0125，最近功能尚未真实上线到本机预览。没有把上一阶段合成GET界面图当部署验证。
- 先核对8433/5433实际监听及API进程参数，使用macOS进程接口读取其原环境并仅在内存保留，未输出/写入令牌或完整环境。确认development/dev、原SQLite绝对路径及AUTO_CREATE_SCHEMA=false，原对象目录不变。重启使用同一工作区虚拟环境及原应用参数/环境；未猜测或覆盖原密钥/策略配置。
- 实际工作区/private/tmp/fengkong-phase434.bbKez279/platform-demo.db：正常停止原API，确认进程与监听结束；使用SQLite backup创建/private/tmp/fengkong-phase496-preview/before-migration.db并校验完整性、头和全部原业务表摘要一致。备份SHA c285192f4212ba53f5a0cdafa473477102547cfac2ce6bc2eeb6520deb1498a3。随后alembic upgrade head到20261110_0126，仅新增空decision_job_items；全部原业务表摘要与迁移前一致。迁移日志和before/after/backup元数据保留。
- 启动新API PID19673，保持原8433/5433端口、数据库和对象目录；实测workspace ready、当前/预期头均0126。既有smoke_running_workspace分别直连API及前端同源代理，health/auth/runtime/counterparties/decision_contract与transport六检查全通过。14户客商、7个模型、3条管线，范围development/local_http，不能改标客户试点或生产验证。
- 使用真实Chrome，从前端选择内置3户演示客商，填写LOCAL-PREVIEW-ACCEPTANCE来源，关闭模拟回调，实际预检、创建、执行一笔明确标记的本机验收任务。job_key LOCAL-PREVIEW-496-1794285180114、job_id 42a19433-8624-45fb-8157-7dae0b043d0c，3笔执行完成、3/3日志结算，输入质量not_bound，不能称为客户数据质量已验证或授信审批通过。没有拦截/替换响应，只有预检POST、创建POST、运行POST；不创建审批或额度。
- 在真实页面查询逐项进度和首笔成功项证据；审计身份另开会话按原ID查询、读取进度，创建执行按钮禁用，审计写请求0、pageerror0、横向溢出false。再独立通过真实代理读取全部3笔成功项证据，均verified且输入捕获哈希与progress一致；外租户404、无认证401，附加GET前后全库无变化。保留任务供复查，没有为清理测试痕迹删除已完成证据。
- 首次真实截图发现逐项进度直接展示31.200000000000003浮点尾数；仅修复展示为最多一位小数并保持零值，原存储和哈希不变。新增有意义的浮点显示回归。最终72文件327前端测试、tsc+vite build通过（/private/tmp/fengkong-phase496-frontend.log、-build.log）。审计只读复查原任务确认显示31.2，原API结果全字段与首次完成响应相同且原值仍31.200000000000003，未重新创建任务或改变评分。
- 本轮实际新增数据已在独立核验中完整交代：与迁移前备份逐行多重集比较，所有原数据行均保留；仅decision_jobs+1、decision_job_items+3、decision_executions+3、audit_events+5。客商、审批、额度、用信及其他原始记录未改。材料/private/tmp/fengkong-phase496-preview/independent-verification.json、final-verification.json；原真实截图real-progress.png、修复后区域图real-progress-final.png、browser-verification.json、readonly-browser-final.json及对应日志。后者只发GET，无响应替换。
- 因浮点展示修复改变源码绑定，未把495原件直接称为当前源码验收；在全新/private/tmp/fengkong-phase496-pg完整重跑现有范围。164 passed、635 subtests，88.02s，零失败/跳过/未运行/漏选。business/restore/migration三库头0126、ORM差异0；专属私有socket/TCP关闭且核验服务身份，结束正常停止，独立pg_ctl status退出3。该集群停止不影响继续运行的主8433/5433预览。
- run_id f0221dab-bd92-486a-ac94-f4912439bfb9，UTC04:35:40.636573至04:37:09.885228。796源码文件执行前后及独立复核hash2c15c03faddc354abeb55efecf651c8164c995f8ae832045bf59fd227e69eae9相同。原件SHA437eb931e8c2f9935ddaee9d1e5c3fa3bc57b3cd737050ed90a609846b50ab74；summary规范哈希0e60722fb04a22c3b7558360980ad9600a20d0ee498b8df580a0db9a6792af93。独立核验/private/tmp/fengkong-phase496-final-verification.log及preview/final-verification.json，核对原件/摘要哈希、源码、schema、服务、备份、原数据保留和真实页面值。495原件SHA仍706d78603a2f4d3af3098779e8ce67fc8fa599ac8b62f19df2a155f487697fba，保留其原执行源码范围，不改历史原件。
- 新增docs/local-preview-workspace.md说明当前入口/真实本机任务/备份范围/只读复查方法，更新手册已部署状态，避免继续提示未同步。当前备份为本机迁移前SQLite副本，不是客户远程灾备或对象存储恢复验收。控制脚本/private/tmp/fengkong-phase496-control.py与日志保留，不纳入通用客户工具，不把临时PID当后续运行事实。
- 整体反思：本轮把“源码和隔离测试通过”推进到用户当前预览的真实端到端可用性，修复了实际展示缺陷，并证明原业务数据保留；没有新增偏离评级/授信主线的外围模块。任务完成、质量来源与授信批准三个结论仍严格区分。发布仍被postgres_execution_source_not_clean阻断，客户OIDC/远程备份、干净受控提交和独立批准仍缺。本轮没有提交或推送Git，整体目标继续；主预览保持运行，专属验收PG已停止。
- 下一阶段：依据恢复设计推进执行所有权、generation和旧执行器写入隔离，先验证事务边界与过期代际不能保存结果/失败/收尾，再考虑受控恢复入口。保留新旧证据和原任务，不按时间超时直接重置running，不把本机启动成功当生产发布许可。

## 第497阶段：批量执行所有权与失效执行器事务隔离（2026-11-10）

- 承接496后的内部基础实施，不开放恢复接口。迁移0127增加任务generation、随机token、owner、数据库租约及条目结算代际；历史记录保留0/null，不补造所有者。任意所有权证据（包括单独条目正代际）都阻断直接0126及跨版本有损降级。
- queued领取仍按版本乐观竞争。初测2失败：历史0125测试误用当前ORM，改为只插入原字段的SQL；领取审计在版本更新前flush导致审计链唯一约束冲突，最终先flush版本化任务再追加同事务审计，旧领取正确409且胜出结果完整保留。数据库时钟查询移到任务变脏之前，防止隐式flush逃离冲突处理。失败日志phase497-initial.log和-recheck.log保留，不弱化原竞争断言。
- 新增backend/decision_job_ownership.py。逐笔执行及结算前锁任务实际列、校验租户/token/generation/数据库时间；保存前再验并续租，与单笔决策、路由观测、日志和审计共享事务。普通错误rollback后重新持锁校验才能写失败；所有权失效明确409，不转普通业务失败。收尾校验阻断旧完成/回调写入。PG clock_timestamp/FOR UPDATE，SQLite BEGIN IMMEDIATE；token不外传。日志pending必须代际0，结算代际不得超出任务，历史0代际哈希保持原口径。
- 内部claim_expired_execution仅领取、不执行：有原租户execute权限、固定输入、完整日志且租约实际过期才允许递增代际并原子写接管审计；PG NOWAIT遇锁返回409执行忙。run仍拒绝running，没有自动重跑或HTTP恢复入口。所有权过期不等于旧事务已停止，持锁期间不得接管。
- 共享实际API/DB场景新增4项：首项前接管后旧执行器不得调用execute；执行普通错误rollback后接管，旧失败不得落库；成功条目已提交后接管，原条目/决策保留但旧收尾/回调禁止；受控数据库截止时间注入使提交前失效，决策/日志/审计一起rollback。最后一项明确是受控expiry注入，不冒称实际等待300秒。
- 本地5文件161 passed、117 subtests（19.15s，phase497-final-tests.log），租户rollout及PG范围2文件11 passed（3.31s，-scope.log）；既有Starlette警告。此前68 passed、113 subtests（-business.log）。git diff --check通过。本轮无前端实现变更，不重复运行前端测试。
- 新增真实PG并发：Event挂起旧worker于guard前，独立会话真实过期并接管，恢复线程后409；另一独立线程获得旧代际行锁，使用实际数据库时钟等待短测试租约到期，竞争NOWAIT明确busy，释放锁后同一接管成功。所有等待有界且finally释放锁。四项共享+两项并发纳入固定必验，164增170；历史PG迁移增加代际证据降级保护。
- 全新/private/tmp/fengkong-phase497-pg完整执行170 passed、635 subtests，94.07s，零失败/跳过/未运行/漏选。business/restore/migration头0127、ORM差异0，专属PG私有socket/TCP关闭、身份核验，结束正常停止；独立pg_ctl status退出3。run_id 5102754b-fa5a-4559-9029-c5348533b73f，UTC04:54:47.742615至04:56:22.822003。798源码文件执行前后及独立当前复核hash d4aedd3b894c2e77bd64d417ffc0829bcd45611f843bb66800406e832748d3a7相同；原件SHA dd6166c0107f655032129568acfc018157e8fdf4adaf9381f06ef5fcc7f3762a；summary canonical hash ddafe17ec99034ef1c8f905be0748733509db935bf5073a9f83090d286194434。独立材料/private/tmp/fengkong-phase497-independent.json。496原件保留，未改成当前源码证据。
- 上一轮实际网页检查1440桌面覆盖首页/指标/模型/规则/沙箱，无脚本异常、失败请求或横向溢出；截图与报告/private/tmp/fengkong-ui-review-20261110。发现辅助文字偏小/淡、首页介绍占空间、配置页默认新建优先等后续易用性事项。该检查未写业务数据；当前主5433/8433继续第496阶段/0126，不重启旧库运行新ORM，不声称本阶段已部署网页。
- 方向反思：本轮解决批量评级/授信在中断恢复时的历史证据保护与并发正确性，是客户试点可用性的必要基础，未扩展外围模块。下一阶段应接入受控恢复（只消费pending、保持原结果、重新校验输入策略）及明确只读/恢复权限与审计；随后真实预览部署验收。不能长期只增加内部防线而缺少用户可用流程。
- 正式发布仍被postgres_execution_source_not_clean阻断；客户OIDC、远端备份、受信环境与独立批准尚缺。本机通过不代替这些材料；本轮未提交/推送Git。整体目标继续。

## 第498阶段：中断批量任务受控恢复、真实页面验收与主预览同步（2026-11-10）

- 上轮497已完成所有权基础及真实PG验收，属于实际进展。本轮沿主线接通可使用的恢复流程，未增加外围治理模块。新增GET /decision-jobs/{id}/recovery-readiness（view、no-store、只读）和POST /recover（execute+独立recover权限），严格expected_generation整数≥1及10–500字原因/禁止额外字段。默认仅integration_admin授予新权限；原有execute不隐含接管。跨租户404，审计只读，平台身份不能跨租户接管。
- 接管时在原任务NOWAIT行锁内比较预期代际、数据库截止时间、固定输入和日志，并对所有pending项重新检查当前质量策略。策略变化在领取前阻断，不留下接管审计或把pending写失败。领取审计保留操作者、原因及前后代际；token仍不外传。检查报告只是观察，不承诺锁已空闲。
- 提取run/recover共用_execute_claimed，仅执行pending，保留原成功/失败/代际/outcome_hash及原单笔输入/资产/执行证据；全部已结算只收尾，不调用execute。原收尾、完成审计和沙箱模拟回调仍同事务。恢复再中断时保留已提交条目，下一代际可以只收尾；终态重复recover409且无新审计/回调，普通run终态幂等不变。没有自动重试、没有生产网络回调。
- 前端新增DecisionBatchRecoveryPanel/API类型与调用：running详情先只读检查；显示计数、代际、时间与中文阻断原因；可恢复且有权限才显示原因和证据确认。提交前明确保留原条目；同步ref阻止双提交，切换/重新读/提交清除旧检查，过期异步响应不展示。未知响应提示先查询原任务，不能推断回滚或另起批次。首次截图发现原生默认表单控件，后续补齐网格、字号、文本域、确认布局及primary-button样式；保留早期截图及源码时点报告，不改写历史证据。
- 新增6个共享API/独立数据库断言：mixed只执行1个pending并逐行保留原成功+失败；全部结算只收尾；active/stale/非法请求无写入；无认证/无独立权限/跨租户阻断及auditor只读；质量策略变化不领取；恢复提交后再中断，下一代际不重算。另有PG真实线程公共recover并发：第一请求领取后挂起，第二相同expected_generation明确409，释放后只有1份接管审计和回调。
- 7文件178 passed、125 subtests（21.43s，/private/tmp/fengkong-phase498-final-tests.log）；最终security/jobs/API 72 passed、49 subtests（8.90s，-security-final.log），两组有重复不相加。最终前端72文件327测试及tsc+vite构建通过（-frontend-ready.log/-build-ready.log）。git diff --check通过，仅既有Starlette警告。最初业务57及新增恢复45测试日志分别-initial.log/-recovery-tests.log保留。
- 隔离真实Chrome通过前端代理→API→独立迁移SQLite，未拦截响应。auditor检查无恢复控制；集成管理员原因及checkbox不全时按钮禁用，确认后仅1个POST recover（expected_generation1），最终2成功+1原失败；逐项3/3。独立核对原两条日志、原单笔执行、原快照逐行保持，代际[1,1,2]，仅1份接管审计/回调；脚本异常0/无横向溢出。最终材料/private/tmp/fengkong-phase498-ready-preview（before/after、browser-verification、independent-verification及截图），故障全为本机受控合成。
- 首次独立前端忘记显式VITE_AUTH_MODE=dev，未显示sidebar；保留/private/tmp/fengkong-phase498-preview/browser.log，重新以dev启动后真实流程通过，未放宽默认OIDC模式。早期phase498-preview、-ui-preview及PG phase498-pg、-final-pg均保留其实际时点；最终界面微调后使用全新-ready-pg，不挪用旧源码报告。独立测试库最后的截图仅验证页面样式/交互，数据库不是主预览原库。
- 最终/private/tmp/fengkong-phase498-ready-pg完整177 passed、635 subtests，98.55s，零失败/跳过/未运行/漏选。三库0127、ORM差异0，专属私有socket/TCP关闭、服务身份已核验，结束正常停止，独立pg_ctl status退出3。run_id d9c47794-8b5c-4b36-85d3-4be74e912abe，UTC05:11:52.580519至05:13:32.251285；799文件执行前后及当前独立核对hash5e9b991429e1ac63d936ff516efca712b75671cc1989ca0ac3b4df31b915745a一致。原件SHA cb0fc08c6f17d8398ca09bbee8ab282e71b38a51b4ec239840f97e74f4870fd0；summary canonical hash bc2afb4e1e6de10ef0643ae8dfbc204c3359643dbb8e90f52486ed2f551fb361。独立核验/private/tmp/fengkong-phase498-main-preview/independent-verification.json、phase498-verify-recheck.log。
- 主预览原API19673经实时身份核对后正常停止；适配-m uvicorn参数形态的初次保护性拒绝发生在任何变更前，保留-control.log。控制脚本/private/tmp/fengkong-phase498-control.py及-recheck.log保留环境与原数据库/对象目录，以一致性SQLite backup后0126→0127迁移，逐表按原字段投影比较全部原行多重集保持相同。备份/private/tmp/fengkong-phase498-main-preview/before-migration.db，SHA4ee9ea4328e4073d2e39ebbad76940defbdc1148211ea8d42cff644e2e2717dd。原jobs/items新代际全0，token/owner/expiry全null，未伪造历史身份。新API核验PID32407/8433，前端原91643/5433；后续仍须重新探测PID。
- 当前主http://127.0.0.1:5433/已加载本阶段接口与前端。真实浏览器audit只读复查原496任务42a19433-8624-45fb-8157-7dae0b043d0c、3/3日志及31.2展示，3份原成功证据GET均200；新readiness对原终态/历史身份明确不允许恢复。主库本轮业务写入0，脚本错误0、溢出false；workspace头0127。没有在主库制造故障或恢复任务。主材料-main-preview含browser-verification/original-job截图/独立核验；临时8434/5434在验收后关闭，主5433/8433继续运行。
- 更新恢复设计、本机PG指南、预览状态与用户手册。整体反思：497基础本轮已接到用户可操作流程，解决批量评级/授信试点的中断可恢复性和历史结果保护；没有把恢复当授信批准，也没有改变质量门禁。后续应回顾完整客户试点路径及发布剩余条件，优先验证评分卡配置→评级/授信→证据交付的业务闭环和已有OIDC/备份摄取入口，避免继续围绕内部恢复无限增加旁支。
- 正式发布仍为postgres_execution_source_not_clean；客户OIDC/远端备份、受控干净源码和独立批准尚缺。本地备份与合成恢复演示不能替代客户材料。本轮未提交/推送Git，整体目标未完成，继续推进。

## 第499阶段：客户证据摄取 CLI 生产合同回归（2026-11-11完成）

- 上轮498完成批量任务受控恢复并在隔离PG及主预览完成真实链路验收，属于进展。本轮回到客户试点交付主线，复核 OIDC/backup/workspace evidence 摄取的实际命令行路径；没有把既有 Python helper 通过当成可交付 CLI 成功。
- 真实 subprocess 回归首先发现 `scripts.intake_customer_evidence` 的 `main()` 已向 `intake_customer_evidence()` 传递 `args.execution_id`，但 argparse 漏注册 `--execution-id`，导致生产交付命令无法执行。新增 `--execution-id`，默认读取 `CUSTOMER_EXECUTION_ID`，并明确帮助文本；不改变已有 execution_id 格式、OIDC `test_run_id` 绑定或签名校验。
- 新增/修正生产夹具使 tenant 与 OIDC execution id 与命令行参数一致。此前测试夹具使用 `oidc-run-001`、未带 tenant，而命令声明 `execution-499`、`tenant-a`；摄取器正确将其拒绝。修正夹具后仍保留严格绑定，避免通过放宽校验掩盖素材错误。
- `tests/test_intake_customer_evidence.py`、`tests/test_customer_evidence_runner.py`、`tests/test_customer_runner_setup.py` 定向回归 **172 passed**；加入 `tests/test_customer_pilot_preflight.py`、`tests/test_pilot_release_gate.py` 的组合回归 **240 passed**。覆盖生产 subprocess accepted、Ed25519 封套/manifest 重新验证、strict 缺失 backup 非零退出且只发布 manifest、runner/preflight/release gate 既有约束。`git diff --check` 通过。
- 本轮没有修改数据库、ORM、API 路由、前端或迁移；没有重新执行PG完整套件，也不能把此前0127的PG证据扩大到本轮脚本快照。现有PG证据仍作为其原源码时点材料保留，当前源码尚需按发布证据入口重新采集才能用于发布。
- 该回归证明的是本机 synthetic payload 的 CLI 原子摄取和校验链，不是客户真实 OIDC、远程 backup/restore、客户租户批准或生产网络验收。客户材料仍缺；正式发布继续受 `postgres_execution_source_not_clean`、无客户证据、无独立批准和无受控干净提交阻断。未提交/推送Git。
- 整体反思：本轮修复的是客户试点交接中“代码路径存在但命令参数缺失”的真实可执行性问题，并通过上层门禁回归确认没有偏离证据驱动发布主线。下一阶段继续做客户依赖材料的可复现 preflight/验收准备，优先保持 CLI、manifest、签名、租户和执行编号在同一发布批次内一致；不得将本机合成结果写成外部通过。

## 第500阶段：preflight / intake / runner 执行编号闭环（2026-11-11完成）

- 上轮499修复了 intake CLI 的 `--execution-id` 缺失并完成240项门禁回归，属于进展。本轮复查发现 preflight 仍只能绑定租户和 `release_batch_id`，即使 intake manifest 已带执行编号，也可能生成一个未声明同一执行上下文的 preflight 报告；这会削弱客户 OIDC、manifest、preflight、runner 之间的证据串联。
- `scripts/customer_pilot_preflight.py` 新增 `execution_id` 参数与 `--execution-id` CLI 选项，默认读取 `CUSTOMER_EXECUTION_ID`；报告会保留该字段，验证器可用 `expected_execution_id` 强制比对，intake check 同时向 `validate_intake_manifest` 传递该期望值。格式仍使用既有 opaque reference 规则，不接受任意路径或空值。
- `scripts/verify_release_bundle.py` 在 customer runner summary 存在时增加跨工件检查：若 preflight 声明执行编号，必须与 runner summary 和 intake manifest 相同；旧的未声明 execution_id 材料仍按兼容路径保留，但不会把新声明的漂移当作通过。
- 新增/更新回归覆盖：preflight 生成与签名哈希、intake check 成功及 execution_id 漂移、release bundle preflight/runner/manifest 漂移阻断。相关 intake、runner、preflight、review handoff、bundle 测试合计 **216 passed**；`git diff --check` 通过。
- 本轮只修改证据编排脚本与测试，没有数据库、ORM、前端或客户环境写入；没有重新执行PG完整套件。现有PG材料仍保持原源码时点，不扩大为本轮当前源码的发布证据。
- 方向反思：本轮把“同一批次”从租户/发布批次继续收紧到客户执行编号，直接服务证据驱动发布和客户试点重试隔离，没有偏离评级、授信及模型规则交付主线。客户真实 OIDC、远程备份/恢复、独立批准和受控干净提交仍缺，正式发布继续阻断；未提交/推送Git。
- 下一阶段：继续审查接收/归档链对 execution_id 与 superseded retry 的处理，确保重试不会混入旧证据；客户材料到位后可直接使用新的 preflight `--execution-id` 入口完成闭环验收。

## 第501阶段：GitHub 工件接收强制执行编号隔离（2026-11-11完成）

- 上轮500已把 execution_id 串入 preflight 和 bundle 校验，属于进展。本轮继续检查客户重试/归档边界，发现 `receive_customer_artifact` 在“只有 evidence manifest、没有 runner-summary”时，若 manifest 缺少 execution_id，会进入 legacy 兼容路径；GitHub 请求本身已有 `run_id/run_attempt`，因此该旁路可能把旧尝试送入当前归档目录。
- 接收边界现在始终从固定 GitHub 工件请求派生 `gha-{run_id}-{run_attempt}`，传给 `validate_intake_manifest(expected_execution_id=...)`；manifest 缺失或声明旧执行编号均拒绝，输出目录保持不存在，远端工件字节和请求状态不被修改。底层 intake helper 仍保留历史兼容能力，兼容性只停留在未绑定外部接收边界。
- 测试夹具改为在生成 production intake manifest 时显式写入 `gha-223-2`，新增“无 runner summary 但缺 execution_id 必须拒绝”回归；接收、intake、runner、execution chain、custody 组合 **212 passed**。第500阶段相关 preflight/bundle 组合仍 **216 passed**；未发现回归。`git diff --check` 与 Python 编译检查通过。
- 本轮没有数据库、ORM、前端或客户环境写入，没有重新执行PG完整套件；既有PG材料仍保持其原源码时点。该改动只影响客户工件接收防串批边界，正式发布仍需客户真实 OIDC/远程备份、独立批准和受控干净提交，未提交/推送Git。
- 整体反思：本轮把执行编号隔离从“材料内部自声明”推进到“外部固定工件请求强制绑定”，直接减少客户重试污染当前发布证据的风险，仍服务证据驱动发布主线。下一阶段继续核对归档 reconciliation 是否同样拒绝缺失/漂移 execution_id，并保持失败归档可追溯但不可发布。

## 第502阶段：归档 reconciliation 继承执行编号隔离（2026-11-11完成）

- 上轮501收紧了 GitHub 工件接收入口。本轮发现 reconciliation 在重新验证 intake manifest 时没有把 bundle 中的 customer runner execution id 传给 manifest/preflight 校验，因此接收时已绑定的材料在离线归档对账阶段可能失去同一执行上下文约束。
- `scripts/reconcile_release_evidence.py` 新增可选 `expected_execution_id` / `--execution-id`；若 bundle 声明 `customer_runner_execution_id`，会自动作为有效期望值。intake manifest 必须与该编号一致；preflight 若声明 execution_id 也必须一致。对未声明 execution_id 的历史 preflight 保留兼容，但不会绕过已声明的 manifest/runner 绑定。
- reconciliation 输出现在显式记录 `execution_id`，纳入自身 hash，便于后续 archive/custody 只读审计识别当前执行上下文。新增缺失/期望编号阻断测试，以及既有接收、bundle、preflight 回归；相关组合 **180 passed**，`git diff --check` 与 Python 编译检查通过。
- 本轮仅修改证据对账脚本与测试，没有数据库、ORM、前端或客户环境写入，没有重新执行PG完整套件。客户真实 OIDC、远程备份/恢复、独立批准和受控干净提交仍缺，正式发布继续阻断；未提交/推送Git。
- 整体反思：证据链现在从客户 runner、GitHub 工件接收、preflight、bundle 到 reconciliation 连续传递执行编号，减少旧重试进入最终归档的空间，仍直接服务发布门禁主线。下一阶段继续复核 custody/archive manifest 是否把 execution_id 纳入可审计元数据，避免最后一层归档只看文件 hash 而丢失执行语义。

## 第503阶段：custody/archive 执行语义与哈希归档绑定（2026-11-12完成）

- 上轮502已让 reconciliation 校验 execution_id，但 custody/archive manifest 仍主要记录文件 hash 和 release batch，最终归档可能看得见文件替换，却无法直接回答这些文件属于哪次客户执行。
- `customer_artifact_custody` 增加可选 execution_id、`--execution-id`、期望值校验及 artifact 中可读 execution_id 的一致性检查；`release_bundle_archive` 从 bundle 的 `customer_runner_execution_id` 自动继承或接受显式执行编号，并把它写入 archive hash。历史未声明执行编号的 pilot 材料继续兼容。
- `verify_archive_manifest`、reconciliation 对 archive/custody 传递有效执行编号，缺失或漂移会阻断对账；reconciliation 输出延续显式 execution_id。新增 custody/archive 正常绑定与漂移阻断测试。
- 相关 custody、archive、reconciliation、接收、bundle 回归 **151 passed**；Python 编译检查通过。一次首轮回归发现 archive verifier 参数遗漏及 NameError，已修复后重新运行，未把首轮失败计为通过。
- 本轮没有数据库、ORM、前端或客户环境写入，也没有重新执行PG完整套件。客户真实 OIDC、远程备份/恢复、独立批准和受控干净提交仍缺；未提交/推送Git。
- 整体反思：现在归档层同时保留文件完整性和执行语义，能更早发现“文件没变但批次变了”或“批次一致但执行重试混入”的错误，仍围绕证据驱动发布主线。下一阶段应完成一次从 intake→runner→bundle→archive→custody→reconciliation 的合成全链路演练，验证所有新字段在真实 CLI 参数路径中一致传递。

## 第504阶段：客户证据 CLI 全链路演练与归档复验（2026-11-25完成）

- 通过真实模块 CLI 执行 runner 和 intake，再生成 custody、bundle、archive 与 reconciliation。三个适配器和 PostgreSQL、readiness、preflight 材料均使用本机合成测试夹具。同一次执行贯穿四份交付工件，严格对账通过。显式传入旧执行编号时严格模式退出 1。
- 首次手工演练发现 reconciliation 调用 `re.fullmatch` 时缺少导入，已修复。演练确认 bundle 和 archive 需要绑定租户，custody 先于 bundle 生成，bundle 才能记录其哈希。
- 对账复用 runner 摘要验证器，复核目标、租户、发布批次、提交、执行编号、配置哈希、摄取清单哈希及时间、已完成适配器集合。pilot 即使仅提供清单，也会核对已绑定的执行编号。回归使用重新计算过哈希的摘要及 bundle，确认摘要文件哈希匹配时，错误执行编号、清单引用和适配器集合仍被拒绝。畸形适配器类型返回诊断，严格模式正常退出。
- 证据摄取、接收、归档和门禁组合 274 项通过，恢复交付、独立复核 handoff 和最终交付组合 123 项通过。更新试点手册中的摘要与执行编号参数说明。
- 整体回顾：发布对账现在可回答交付文件具体来自哪次客户执行，同时可以区分文件哈希错误与内容不一致。工作继续围绕评级和授信平台的客户交付。正式发布仍需实际客户 OIDC、远端备份恢复、独立批准和受控干净提交。既有 PostgreSQL 验收对应原源码快照，本轮使用合成材料，无新增客户验收证据，未提交或推送 Git。

## 第505阶段：独立复核续办与最终签收复验（2026-11-25完成）

- 第504阶段的 CLI 演练与复验已完成。本轮沿客户交付入口继续检查，补齐两处执行链断点。冻结交接包会拦截已签名但与 intake manifest 执行编号不一致的 preflight。续办从冻结清单读取编号并写入最终签名 preflight。历史清单缺少执行编号时沿用原流程。
- 最终交付验证重新对账后，会核对后置签收绑定的原报告。比对字段包括租户、发布批次、发布编号、执行编号和工件绑定。复验时间可以不同。发现差异时返回 `final_delivery_reconciliation_mismatch`，提示检查原报告和本次复验。
- 独立运行最终签收门禁时，归档已声明执行编号的，对账报告也必须声明相同编号。合成回归覆盖签名有效但编号错误、续办保留编号、签收绑定的原报告发生执行编号或工件哈希漂移，以及延后复验通过。相关 10 个测试文件共 324 项通过。交付手册已同步。
- 项目仍沿评级和授信平台的客户试点主线推进。这一阶段减少了交接、续办和签收间的人工核对成本，同时保留独立复核。正式交付仍依赖客户提供的受控 OIDC、远端备份恢复、独立批准和干净提交。本轮仅运行本机合成回归，未提交或推送 Git。

## 第506阶段：修复发布工作流接收后的材料交接（2026-11-25完成）

- 第505阶段已补齐独立复核续办与签收复验。本轮核对实际 GitHub 工作流，发现接收器验证了 runner 摘要，后续步骤却没有收到文件路径。接收器现在输出已经验证的执行编号和摘要的固定相对路径。工作流将编号传给 preflight，并将摘要原文件传给独立复核交接、发布包组装、工件安全检查与对账。直接组装路径通过安全检查后单独上传摘要，供交付人员下载复验。没有摘要的历史证据包继续走已有路径。
- 对账显式读取单独下载的原始 PostgreSQL 证据。此前指定客户摄取目录时会从该目录推导 PostgreSQL 文件路径，造成两类文件分目录时找不到 CI 工件。
- 本机验证包含固定接收输出和实际工作流 Bash 命令的参数回归，覆盖有摘要和无摘要两条路径。首轮发现上传步骤需显式带上既有选项校验，以及测试替换 Actions 表达式时需处理表达式内的 JSON 字面量，修正后相关 312 项通过。
- 整体回顾：现在受控 GitHub 接收后的证据可沿既有流程进入客户独立复核和发布对账，减少人工补传材料。实际 GitHub Actions 执行、客户 OIDC、远端备份恢复、独立批准与受控干净提交仍待真实验收。本轮未提交或推送 Git。

## 第507阶段：续办前核对独立复核回执与真实 PostgreSQL 验收（2026-11-25完成）

- 第506阶段已将 runner 摘要带入受控发布工作流。本轮发现续办会在组装时检查回执与摘要的绑定，但现场探针已经运行。续办现在在接收复核回执时检查冻结摘要的哈希。回执漏绑、哈希错误或声明了包内不存在的摘要时，续办直接阻断，不启动探针、不创建续办输出。正确绑定通过续办、组装和对账，执行编号保持一致。五个相关测试文件共 163 项通过，交付手册已更新。
- 当前源码在全新隔离 PostgreSQL 17 集群执行完整验收，177 项通过、635 个子测试通过，零失败、跳过或漏选。业务库、恢复库和迁移库均达到 `20261110_0127`，ORM 差异均为零。独立核对执行前后与当前源码观测一致，原始文件和摘要哈希一致，专用集群已停止。
- 本机材料保存在 `/private/tmp/fengkong-phase507-pg`，运行编号 `fa6cb997-cf8b-4f1d-b323-2d75b0e45c02`。覆盖 800 个输入文件，源码摘要 `4d5d271af098e9ca3adc363c6262ff88d464135e505644146437f6f18604da24`。报告明确记录 `postgres_execution_source_not_clean`，发布门禁仍阻断。
- 整体回顾：客户试点续办减少了因复核材料不完整而发起的现场探针。评级、授信、迁移和备份恢复已通过当前源码的本机数据库验收，正式交付仍需干净的受控提交、客户 OIDC、远端备份恢复和独立批准。本轮未提交或推送 Git。

## 第508阶段：客户续办失败摘要与补正提示（2026-11-25完成）

- 第507阶段把 runner 摘要绑定检查提前到了探针启动之前。此类失败尚未生成续办目录，因此现场人员原先只能查看 CI 日志。本轮给续办命令增加独立失败摘要，记录阶段、固定原因码和补正动作。未知异常给出通用提示。已有诊断文件保留原样。
- GitHub 工作流只在本次确实生成摘要时上传 `customer-release-resume-diagnostic`。完整续办工件仍由既有安全检查决定是否可上传，续办失败保持非零退出。
- 相关 213 项本机回归通过。使用实际模块 CLI 验证无有效输入时退出 1、生成固定原因码、未创建续办包，终端未回显输入或本机路径。另核对工作流的摘要路径和上传条件。
- 本轮推进客户试点补正流程。第507阶段 PostgreSQL 结果对应当时的源码快照。正式发布仍需要客户环境的 OIDC 验收、远端备份恢复、独立批准、受控干净提交及实际工作流验证。本轮未提交或推送 Git。

## 第509阶段：集中诊断 OIDC 与备份配置来源（2026-11-25完成）

- 第508阶段让续办失败时可下载补正提示。本轮检查更早的客户证据入口，修复了离线 `check` 遇到第一个内置适配器配置来源错误就结束的问题。主配置和受信目录核验通过后，同一报告可指出 OIDC 和备份各自的配置路径或提交来源问题，并继续报告能够独立完成的工作台、签名和工具依赖检查。
- 检查只使用已核验的配置路径。回归覆盖同一轮中 OIDC 路径越界与备份文件缺失、已有环境路径不会被用作替代、没有调用适配程序，以及执行模式遇到来源错误仍直接阻断。
- 相关 355 项回归全部通过。首次未启用的浏览器依赖检查已用临时目录中的 Playwright 1.58.2 和本机 Chrome 补跑。该项检查确认实际依赖文件可用，且没有启动浏览器或打开网络连接。
- 本轮减少客户验收准备期的重复运行。真实 OIDC 登录、远端备份恢复、受控 GitHub Actions 运行和独立批准仍依赖客户环境。第507阶段的 PostgreSQL 证据对应当时的源码快照。本轮未提交或推送 Git。

## 第510阶段：客户证据检查接入 Actions 运行摘要（2026-11-25完成）

- 第509阶段已集中诊断内置 OIDC 和备份配置。本轮把检查结果接到 GitHub Actions 运行摘要，交付人员可直接看到各失败项、固定原因码和补正动作。常见签名、信任目录、提交版本及恢复授权阻断也提供提示。无法确认适配器是否执行时，提醒先核对原运行和恢复目标。
- 324 项本机回归通过。通过同一个命令入口检查两种配置同时出错的场景，确认摘要展示两项原因、不记录配置路径，命令返回失败且禁止上传证据。候选接收请求仍使用上传步骤的实际输出生成。
- 使用本机 Chrome、Playwright、实际 API 和前端执行 OIDC 浏览器演练，身份提供方为本机合成服务。正常场景完成三次登录、三次 PKCE 交换、一次刷新和一次退出，CLI 退出 0。拒绝刷新场景 CLI 退出 1，摘要保留失败，两份原始材料分别位于 `/private/tmp/fengkong-phase510-oidc` 和 `/private/tmp/fengkong-phase510-oidc-refresh`。
- 本轮推进客户试点验收准备。本机未配置受控客户 runner 配置、OIDC 配置、备份配置或受信目录。正式交付仍依赖受控 GitHub Actions 实跑、客户 OIDC 登录、远端备份恢复和独立批准。第507阶段 PostgreSQL 报告对应当时的源码快照。本轮未提交或推送 Git。

## 第511阶段：当前迁移版本的备份恢复专项验收（2026-11-25完成）

- 备份专项原先固定第0125版迁移。测试现从仓库读取 Alembic 的当前唯一 head，并用实际隔离库名称标记恢复目标。适配器仍核对配置中的迁移版本与源库、恢复库的实际版本。
- PostgreSQL 17 专项 8 项通过，使用新建源库及两个空目标库。恢复验证达到 `20261110_0127`，覆盖实际备份和恢复、附件校验及恢复后授信决策回放。专用集群使用私有 Unix socket，验收后已停止。
- 把这次产生的原始演练报告交给严格 production 摄取命令，返回退出码 1，备份条目标记 `customer_evidence_scope_not_supported`，落地诊断清单。相关备份配置、runner 和摄取回归另有 224 项通过。材料保存在 `/private/tmp/fengkong-phase511-backup`。
- 整体回顾：专项现在随仓库迁移版本更新，可重复验证客户备份适配器和授信恢复路径。真实客户备份、OIDC、受控 CI 及独立批准仍待客户环境验收。本轮未提交或推送 Git。

## 第512阶段：将备份恢复报告绑定到当前客户执行（2026-11-25完成）

- 内置 PostgreSQL 备份适配器在原始报告中写入当前 `CUSTOMER_EXECUTION_ID`。runner 要求内置和自定义备份适配器输出同一个 `execution_id`，并将其保留在签名载荷中。直接摄取在签名前检查原始报告，接收、发布门禁与对账使用的清单复验重新核对签名载荷。历史归档未绑定执行编号时可按旧合同读取，进入指定执行编号的交付时须重新采集缺字段或编号不匹配的报告。已更新模板和运行手册。
- 671 项证据采集、接收、续办、归档和发布门禁回归通过。测试覆盖未绑定或过期的原始备份报告，以及签名仍然有效的旧报告与新执行编号不匹配的情况。首次组合回归有 6 个合成夹具缺少新合同字段，补齐后全部通过。
- 隔离 PostgreSQL 17 在当前迁移版本完成 8 项备份恢复专项。首次本机运行的连接 URL 遗漏显式用户名，修正后使用全新隔离集群通过，数据库已停止。实际恢复演练报告带有本次编号，严格生产摄取返回退出码 1，备份条目仅记录 `customer_evidence_scope_not_supported`，未签发备份封套。材料位于 `/private/tmp/fengkong-phase512.6HWtiR`。
- 整体回顾：备份证据的执行编号与 OIDC 一样进入签名范围，减少旧恢复结果被误用于当前评级与授信平台交付的风险。正式交付仍需客户受控 Actions、真实客户 OIDC 和远端备份恢复、独立批准及受控干净提交。本阶段未提交或推送 Git。

## 第513阶段：预检与发布包核对同一批客户证据（2026-11-25完成）

- 第512阶段把备份执行编号纳入签名载荷。本轮检查后续发布入口发现，直接组装时若没有 runner 摘要，预检的编号不会与清单比较，预检所观测的清单哈希也未独立核对。
- 预检成功核验清单后自动继承清单已声明的执行编号。显式编号仍须与清单相符。独立复核交接、发布包组装和归档对账共同核对预检所记录的执行编号和摄取清单哈希。两份材料均无编号的历史记录保留原合同。已有执行编号但预检缺失编号或引用其他清单时，应基于同一套材料重新预检。
- 467 项本机回归通过。覆盖有效签名预检的编号缺失或漂移、无 runner 摘要直接组装、以及归档所记预检文件哈希匹配但预检引用了另一份摄取清单。已同步试点手册。
- 本轮维持从客户证据采集到独立复核、续办和归档的交付主线。正式交付仍需受控 GitHub Actions、真实客户 OIDC 和远端备份恢复、独立批准以及受控干净提交。本轮未提交或推送 Git。

## 第514阶段：发布归档沿用已核验的摄取执行编号（2026-11-25完成）

- 直接组装发布包时允许省略 runner 摘要。此前归档仅从 runner 摘要推导执行编号，缺少摘要时无法自动保留清单中的编号。现在发布包记录经复验的摄取编号，归档和对账继承该编号，保留历史发布包从 runner 字段取值的兼容路径。两个编号同时存在时必须一致。
- 发布包在组装时核对随附的工件保管清单编号，组装和下载对账使用同一口径。显式指定了执行编号时，归档及对账会核对它和已绑定的编号。
- 401 项本机回归通过。覆盖无 runner 摘要的组装至归档链路、归档编号变化、外部期望编号不一致，以及验证哈希正确但发布包内摄取与 runner 编号冲突。更新试点手册。
- 本轮推进交付证据的可追溯性，正式交付仍依赖客户受控 Actions 执行、真实客户 OIDC 与远端备份恢复、独立批准和受控干净提交。本轮无 Git 提交或推送。

## 第515阶段：最终发布门禁核对独立取得的执行编号（2026-11-25完成）

- 最终发布门禁新增 `--execution-id`。提供编号时必须同时提供发布包。门禁会将编号与发布包和随附归档核对。客户续办使用冻结交接清单的编号，受控 GitHub 工作流从已验证的客户工件接收输出把编号传给对账和使用发布包的最终门禁。
- 429 项相关本机回归通过，包含正确和错误编号下的门禁退出结果，以及从实际工作流片段提取执行的 Bash 参数测试。保留未选择发布包的诊断路径。已同步试点手册。
- 整体回顾：最终发布判断以同一次客户执行为准，覆盖评级和授信平台的证据交付链。当前本机没有客户受控配置或受信目录，真实客户 OIDC、远端备份、受控 GitHub Actions 和独立批准仍待验收。工作区仍需受控干净提交。本轮无 Git 提交或推送。

## 第516阶段：最终签收沿用冻结验收清单的执行编号（2026-11-25完成）

- 最终交付复验从已经核验的交接清单提取执行编号，把它传给重新对账和最终发布门禁，并在验证成功摘要中记录。独立签收 CLI 支持 `--execution-id`。对账报告与归档必须同时具有相同编号，或都按旧合同不带编号，只有对账报告单方面声明编号时阻断。
- 760 项本机回归通过，包含两个固定来源的签收交付演练。回归验证了带有编号且无 runner 摘要的成功路径，以及哈希已更新但编号范围不一致的阻断路径。
- 新建隔离 SQLite 演示库到 `20261110_0127`，42 笔固定回放验证自动准入、人工复核和禁入。实际前端同源代理的六项只读检查全部通过。首次启动发现迁移目录后 Uvicorn 入口仍指向旧路径，使用当前虚拟环境的 Python 模块入口重跑成功，并同步 README。报告位于 `/private/tmp/fengkong-phase516.oz7rDs`，本轮服务已停止。
- 整体回顾：本轮补齐从冻结验收到最后签收的执行口径，并重新验证本机评级演示和工作台接线。正式交付仍需客户受控 Actions、真实 OIDC、远端备份恢复、独立批准和受控干净提交。本轮无 Git 提交或推送。

## 第517阶段：当前版本的 PostgreSQL 和浏览器交付复验（2026-11-25完成）

- 全新隔离 PostgreSQL 17 集群完成 177 项业务验收和 635 个子测试，零失败、跳过或漏选。业务库、恢复库、迁移库均达到 `20261110_0127`，三份 ORM 对照报告均为零差异。原始报告、运行摘要的哈希及执行前后 800 个检查输入核对一致。运行编号 `75d37b97-b091-4142-b886-a9df2d652c51`，证据位于 `/private/tmp/fengkong-phase517-1795593344`。
- 用实际生成的报告构建本机封套并运行 readiness 和 production gate。readiness 判退 `postgres_execution_source_not_clean`，两条严格命令均退出 1。当前工作区包括未提交的源码，后续应以获准的干净提交重新运行。
- 另用独立 PostgreSQL 17 集群、Chrome 和真实前后端验证从填写授信申请到贷后交付。应用从申请提交、模型选择、评级和额度建议进入最终策略，两笔会签后生成唯一一笔授信。10 项检查覆盖分位金额、实际批准条款及来源决策。浏览器报告位于 `/private/tmp/fengkong-517-ui.VlR9PF/browser.json`。两套隔离集群及测试前后端均已停止。
- 前端 327 项测试和生产构建通过。客户 runner 模板的实际离线检查退出 2，状态为 `blocked`，适配程序和外部探针均未执行。本机只发现配置模板，客户批准的配置、受信目录和恢复授权尚未到位。
- 整体回顾。当前版本已复验业务审批、实库恢复及发布阻断，客户试点正式验收仍卡在接入条件。客户材料齐备后，可按交接清单从受控工作流的 `mode=check` 开始，再验证真实 OIDC、远端备份恢复和独立批准。本轮无 Git 提交或推送。

## 第518阶段：发布门禁明确提示工作区证据尚未采集（2026-11-25完成）

- 第517阶段实际门禁输出将未采集的工作区证据报为观察时间无效。现在 CLI 和运营看板共用明确的未采集原因，提示在本次客户环境执行只读验收。已有观察但时间无效、过期或不一致时，仍按各自原因阻断。
- 78 项后端相关回归和 328 项前端测试通过，生产构建通过。使用第517阶段原始 readiness 报告再次运行生产门禁，确认仍退出 1，其中工作区原因已准确显示为未采集。第517阶段 PostgreSQL 证据对应诊断变更之前的输入快照。
- 客户材料和受信目录仍未配置到本机。受控 GitHub Actions、客户 OIDC、远端备份恢复和独立批准继续待现场验收。本轮无 Git 提交或推送。

## 第519阶段：页面与导出清单统一工作区待采集状态（2026-11-25完成）

- 运营看板的工作区观察区块已能识别尚未采集，但接入材料清单原先会把它写成需要重新验收。现在清单和 Markdown 导出读取同一诊断，显示「尚未采集工作区验收证据」并保留待补证计数。有历史通过记录但当前复核阻断时，清单继续提示重新验收。
- 329 项前端测试及生产构建通过。Chrome 通过实际前后端载入第517阶段原始 readiness，以审计员视角核对运营看板、接入清单和试点、生产两份下载文件。浏览器下载保存在 `/private/tmp/fengkong-519.UGVtAq`，本轮前后端已停止。
- 本轮改善客户试点的材料交接。真实客户环境的受控配置、证据签名和恢复授权仍待提供。本轮无 Git 提交或推送。

## 第520阶段：首次客户接入一次报告工作流配置缺项（2026-11-25完成）

- 受控工作流的 `mode=check` 核验选定提交后，一次报告 runner 配置文件、受信目录文件、独立批准的目录哈希以及证据签名配置的问题。文件相关检查按批准提交验证来源。缺项时不进入对适配器配置的解释，execute 仍按既有顺序逐项阻断。
- 311 项本机回归通过，覆盖同时缺项、配置值脱敏、禁止上传，以及原有受控执行、备份配置和接收验证。用本机 CLI 演练实际生成四条 Job Summary 提示，退出 1，`safe_for_upload=false`，适配器和外部探针均未执行。演练输出保存在 `/private/tmp/fengkong-520.Z3M6Bu`。
- 整体回顾。本轮减少客户接入首次排障的反复检查，沿既有工作流交付。客户批准的提交、运行配置、受信目录和恢复授权仍待提供。未触发远端工作流或提交、推送 Git。

## 第521阶段：客户备份模板按实际部署填写迁移版本（2026-11-25完成）

- 当前仓库的唯一 Alembic head 为 `20261110_0127`。备份配置模板原来固定为 `20261027_0125`，会与使用现行版本的 runner 部署声明冲突。模板改用与 runner 模板一致的 `<migration-head>` 占位符。指南说明从批准部署记录和源库只读查询核对版本，填写两份配置，恢复后由适配器核对目标库。保留第0125版引入的 S3 对象版本限制说明。
- 区分直接调用 runner 填写具体执行编号及提交 SHA，以及受控 GitHub 工作流绑定 `workflow-execution` 和 `workflow-commit`。离线预检的迁移版本修复提示现在指明备份配置和 runner 的对应字段。
- 324 项备份适配器、离线配置和受控 CI 回归通过。另解析两份模板确认占位值一致，并验证备份配置校验器拒绝未替换的值。
- 整体回顾。本阶段减少客户试点从模板接入时的版本误配。现场仍需客户批准的提交、运行配置、受信目录和恢复授权，随后才能核验受控 GitHub Actions、真实 OIDC、远端备份恢复和独立批准。本阶段未提交或推送 Git。

## 第522阶段：客户预检提前核对部署提交和迁移版本（2026-11-25完成）

- 第521阶段修正了客户备份模板。继续核对发现预检此前允许在线数据库、备份恢复和批准部署分别使用不同的迁移版本锚点，备份与部署不一致要到发布包组装才暴露。预检现在核对已声明的迁移版本锚点，也核对摄取清单及证据封套中的提交与批准部署提交。冲突会阻断复核材料准备。
- 试点未设置单独备份版本锚点时，使用已声明的部署版本校验随附的备份证据。生产仍须提供独立的备份版本配置。已同步客户试点操作手册。
- 309 项本机回归通过，涵盖受信签名材料的预检、复核交接、续办、组包、归档和最终门禁。新增回归验证在线数据库版本冲突、备份版本冲突、摄取提交冲突和试点备份版本继承。测试使用合成材料及探针替身。
- 整体回顾。本轮把版本错配移到独立复核之前处理，仍沿用同一证据发布链。真实客户验收依赖批准的提交、运行配置、受信目录和恢复授权。本轮未发起远端操作或提交、推送 Git。

## 第523阶段：试点复核和对账沿用已声明的部署身份（2026-11-25完成）

- 独立复核交接和发布组包原先仅用 readiness 的部署身份核对摄取材料。历史试点允许 readiness 不含部署身份，此时会遗漏签名预检中已经声明的提交和迁移版本。现在两处均使用已通过检查的身份，优先用 readiness，并与预检声明交叉核对。
- 发布包和归档保留该身份。对账使用绑定的提交核对摄取清单，有原始证据目录时复验封套及备份恢复迁移版本。生产仍要求 readiness 和预检各自声明一致的部署身份。
- 303 项本机回归通过，覆盖只有预检声明身份时的合法试点交接、提交或版本冲突导致的拒绝、归档继承，以及重算发布包哈希后对账仍拦截提交冲突。同步更新试点操作手册。
- 整体回顾。本阶段将部署身份核对延伸到独立复核和交付对账。客户批准的提交、运行配置、受信目录和恢复授权仍为真实试点的外部依赖。本阶段未提交或推送 Git。

## 第524阶段：试点签收核对发布包和归档的部署身份（2026-11-25完成）

- 第523阶段让旧试点的发布包和归档保留从预检取得的部署身份。最终发布门禁原先仅从 readiness 为客户联演验收取部署身份，独立后置签收也有同样缺口。两处现在沿用 readiness、发布包和归档已绑定的版本，对账也用就绪报告与发布包绑定的身份核对联演验收。
- 历史试点验收可以沿用未声明部署身份的记录。已声明部署身份的验收必须核对镜像摘要、提交和迁移版本。生产继续要求部署身份。同步更新试点手册。
- 274 项本机回归通过，覆盖实际门禁 CLI、独立后置签收、客户对账、发布包和归档。加入回归覆盖同版本通过、历史试点兼容，以及验收记录其余工件哈希正确时仍能阻断错版签收。
- 整体回顾。本阶段将部署版本贯穿试点独立复核、交付和客户签收。客户受控提交、运行配置、受信目录和恢复授权仍是现场验收的必要输入。未执行远端工作流，未提交或推送 Git。

## 第525阶段：交付复验核对运行时观察的部署身份（2026-11-25完成）

- 历史试点的 readiness 可能没有部署身份，但预检和发布包已声明该身份。组包现在用已绑定的部署身份核对运行时观察的镜像摘要、提交和迁移版本，同时核对封套来源的提交。下载对账使用发布包与就绪报告绑定的身份复验受信运行时观察。
- 271 项本机回归通过。新增覆盖同版本通过、封套来源提交不符，以及观察报告签名有效且工件哈希匹配时仍能识别迁移版本差异。最终的小幅代码整理后，对账相关 23 项再次通过。同步更新客户试点手册。
- 整体回顾。本阶段减少同批次混入另一部署运行时证据的可能。现场验证客户 OIDC、实际远端 PostgreSQL 恢复及独立批准仍依赖客户批准的运行配置、受信目录和恢复授权。本阶段没有 Git 提交或推送。

## 第526阶段：执行回执和执行链核对交付部署版本（2026-11-25完成）

- 试点 readiness 缺少部署身份时，执行回执和执行链曾跳过与签名预检版本的比对。组包现在使用 readiness 与预检绑定的部署身份核验二者。下载对账使用已核验的发布包部署身份重做同一检查。
- 试点历史回执及执行链仍可省略部署身份。已声明时须核对镜像摘要、提交和迁移版本。生产维持部署身份必填要求。同步更新试点手册。
- 270 项本机回归通过，覆盖历史材料兼容、同版本交付，以及回执、执行链和包内哈希彼此匹配时仍拦截跨版本交付。
- 整体回顾。本阶段落实同一部署下的证据交付约束。真实客户试点仍待客户批准的提交、运行配置、受信目录和恢复授权。本轮无 Git 提交或推送。

## 第527阶段 文件保管清单和预检在下载对账时核对交付版本（2026-11-25完成）

- 发布组包使用 readiness 和预检绑定的部署身份核验保管清单，对账使用发布包和原报告共同确认的部署身份。旧试点仍支持只列部分工件或未声明部署身份的保管清单。已声明的镜像摘要、提交和迁移版本必须一致。
- 下载对账同时复验随附预检的部署身份。发布包及预检文件哈希一致但部署版本冲突时，对账会拦截。
- 597 项本机回归通过，覆盖客户证据采集和摄取、工作流合同、试点交接、保管清单、归档对账和最终门禁。已同步试点手册。
- 整体回顾。本阶段把原始预检的部署声明带入下载复验，并补齐文件保管清单的版本对照。客户现场验收仍依赖批准的提交、运行配置、受信目录和恢复授权。目前本机未配置客户运行材料。未提交或推送 Git。

## 第528阶段 组包与下载对账共用运行时观察校验（2026-11-25完成）

- 直接组包现在与下载对账使用同一个运行时观察校验入口。随附观察须通过受信签名、时效、租户、发布批次、探针结果及部署版本核验。用于发布的文件哈希须与本次校验的内容一致。
- 355 项本机回归通过，覆盖直接组包、自动续办、下载对账和最终门禁。新增用例验证同版本的受信观察通过，以及无受信目录、无签名、过期、探针失败、部署不一致或哈希与实读内容不一致时阻断。已同步试点手册。
- 实际运行本机客户 CI 的 check 模式，退出码 1，报告显示缺少 runner 配置、受信目录、独立批准的目录哈希及签名配置。适配器未执行且无可上传工件。只读诊断保存于 /tmp/fengkong-528.ijpgnmF5/check.json。
- 整体回顾。本轮补齐客户试点从证据采集到发布的签名和时效核验。真实客户 OIDC、远端 PostgreSQL 恢复与独立批准仍依赖客户批准的提交、运行配置、受信目录和恢复授权。

## 第529阶段 客户工作流预检说明已提供配置中的错误（2026-11-25完成）

- 客户工作流的检查模式现在为 runner JSON、工作流目标或批次等范围不一致提供固定诊断，并复用已有的模板字段和受信目录内容检查。实施人员可在机器报告和 GitHub Job Summary 定位配置问题。执行模式继续在启动适配器前校验配置和信任锚点。
- 253 项本机回归通过，覆盖检查模式、运行器、OIDC、备份 CI 和工作流合同。新增用例通过实际 CLI 入口验证格式、范围、字段和信任锚点错误均退出 1，且保密字段值不出现在摘要，输出标记 safe_for_upload=false。已更新客户交接清单。
- 本机检查结果仍缺 runner 配置、受信目录、独立批准的目录哈希和签名配置。只读诊断位于 /tmp/fengkong-529.HDokc79z/check.json。工作区核验只发现占位模板。未启动客户适配器。
- 整体回顾。本阶段补齐从准备材料到客户受控执行的排障反馈。客户批准的提交、运行配置、受信目录和恢复授权仍是实际 OIDC、远端备份恢复和独立批准的输入。

## 第530阶段 本机实库复验与平台演示（2026-11-26完成）

- 隔离的 PostgreSQL 业务验收通过：177 项测试和 635 个子测试通过，未跳过；业务、恢复和迁移库均到达 `20261110_0127`，零结构差异。工作区输入前后一致但含未提交改动，未生成可用于发布的执行上下文。
- 独立 PostgreSQL 备份适配器专项 8 项通过；原样提交本机备份演练结果到生产摄取入口，备份因 `customer_evidence_scope_not_supported` 被拒绝且没有生成证据封套。两套隔离集群均已停止。另有 289 项客户 CI、证据接收、独立复核和签收回归通过，使用测试材料。
- 启动新的隔离 SQLite 演示库及网页，固定回放的自动准入、人工复核、禁入三条路径初始化验证通过。浏览器检查 9 个业务页面，无捕获的页面异常或 API HTTP 错误。留存目录：`/private/tmp/fengkong-530.vhxiO5ie/`，详见[客户试点实施路线图](customer-pilot-implementation-map.md)。
- 整体回顾。当前能力仍围绕企业资料、模型和规则决策、审批与贷后主线。路演优先补一笔可追踪的审批样例，展示责任角色、额度和账期；真实客户试点继续等待批准提交、受控配置、信任锚、真实 OIDC、远端恢复授权和独立批准。本阶段未执行远端工作流，未提交或推送 Git。

## 第531阶段 路演可办的授信审批样例（2026-11-26完成）

- 隔离演示初始化已接上真实业务 API：创建并关联来源决策，使用不同开发身份上传及核验 3 份有合成标记的资料，完成补件、模型选择、可信评分与建议生成。初始化停在待会签，不发放额度；附件目录与数据库配套隔离，拒绝使用远端存储。
- 审批界面并列展示申请和模型建议，明确最终条款仍由审批确定。本机 Chromium 验证由首页进入、来源决策、前七步处理记录、金额与账期显示及三份附件下载。独立 SQLite 验收副本中，经两次独立会签完成审批，按分位提交并核对批准条款及唯一授信台账。对已完成副本重跑初始化，确认保留原申请和授信结果。预览库保留待会签样例。
- 24 项 Python 测试和 635 个子测试通过，前端类型检查通过。验收文件位于 `/private/tmp/fengkong-531.xMhSNst8/`，含 `browser.json`、`delivery-browser.json`、`delivery-repeat-final.json` 及 `pytest-verified.log`。
- 整体回顾：本阶段将前端的指标/模型/规则资产与实际授信办理和台账交付连接起来。后续可收集客户对样例流程、资料口径及额度策略的反馈；正式试点仍需受控客户材料、真实环境验收和独立批准。本轮无 Git 提交或推送。

## 第532阶段 接入清单联动当前复核与目标摄取（2026-11-26完成）

- 在运营监控与导出清单中按目标显示报告检查结果、将待补项前置，并复用 PostgreSQL 执行和工作区观察的处理指引。旧记录即便通过，本目标 OIDC、工作区或备份摄取无效或缺失时仍标记待补；其他目标不会沿用本条摄取结果。清单不导出原始失败正文，也不授予发布权限。总览分别显示试点和生产的原报告缺失数。
- 前端类型检查通过，72 个测试文件、330 项测试通过。将第530阶段确实被生产摄取拒绝的本机备份原件诊断用于生成当前未齐报告。通过实际 FastAPI、Vite 和 Chromium 验证两类目标切换、生产备份拒绝、缺失摄取和 Markdown 下载。证据位于 `/private/tmp/fengkong-532.sHUHmoAH/`，包括 `operations-projection.json`、`browser.json` 和下载清单。
- 整体回顾：上一阶段验证了业务主链，本阶段让实施人员能据证据安排下一步，未新增审批口径。真实客户受控配置、OIDC、远端备份及独立批准仍待现场验收；未执行客户工作流，未提交或推送 Git。

## 第533阶段 客户依赖预检区分配置阻断与执行授权（2026-11-26完成）

- 客户证据工作流的 Job Summary 分开展示阻断项和执行前待确认项。备份配置通过静态检查而本次恢复尚未授权时，会明确提醒另行批准；执行和上传条件保持不变。
- OIDC、备份和受信目录 JSON 的解析深度异常纳入各自的配置诊断；读取内置适配器配置时的文件错误也按对应适配器归类。通过 CLI 回归确认 OIDC、备份两个配置同批无法解析时同时报告，且原值不出现在诊断、不会执行适配器或允许上传。更新客户交接清单。
- 248 项本机回归通过；1 项要求显式启用的 OIDC 工具依赖检查未执行。本机无客户配置的 check 实际退出 1，报告列出 runner、受信目录、独立目录哈希和签名材料四项阻断，`safe_for_upload=false`。记录位于 `/private/tmp/fengkong-533.QhwOTBkY/`。
- 整体回顾：本阶段让客户实施人员在受控恢复前能分清配置修复与执行授权，属于从证据准备到依赖验收的交接。客户现场 OIDC、远端恢复和独立批准仍待真实材料，未触发远端工作流，未提交或推送 Git。

## 第534阶段 本机 OIDC 浏览器验收与摄取边界（2026-11-26完成）

- 显式启用工具依赖检查和全部 7 个真实浏览器演练，使用本机预装 Node、Playwright 与 Chromium，连接隔离的合成身份提供方、FastAPI 和 Vite。两文件合计 66 项通过、无跳过。成功场景观测到 3 次登录、3 次 PKCE 交换、1 次刷新和 1 次退出；拒绝刷新、拒绝退出、错租户、错密码、错误 API 配置与 API 重定向均按预期阻断。
- 保留成功演练的原始字节，分别通过试点和生产严格摄取 CLI。两者均以退出码 1 拒绝，OIDC 条目为 `customer_evidence_scope_not_supported`，仅保留诊断清单，没有客户封套。将这个断言纳入浏览器成功场景的自动化回归；修改后单独重验成功场景通过。已更新 OIDC 验收手册。
- 验证文件位于 `/private/tmp/fengkong-534.6bEceAv9/`，包括各场景脱敏摘要、两项目标摄取清单与测试日志。整体回顾：本机可复现的身份验收与正式证据门禁已连通，真实客户 IdP、账号矩阵、HTTPS 与受控 CI 仍须在客户环境验收。未提交或推送 Git。

## 第535阶段 备份失败摘要绑定当前恢复尝试（2026-11-26完成）

- 客户 runner 以前只按租户与 schema 投影备份失败阶段，而成功摄取已核对执行编号。现在失败摘要也使用备份合同的 `execution_id`，只展示属于本次尝试的恢复失败和未执行步骤。旧编号或缺少编号时保留通用阻断和核查恢复目标的提示，不会将上一轮的进度算入本轮。
- 333 项本机回归通过、无跳过。覆盖适配器实际子进程返回成功或失败退出码时的当前、旧及缺失执行编号，均不发布失败证据；仅当前编号可进入脱敏阶段说明。结果见 `/private/tmp/fengkong-535.w4qloig3/pytest.log`。同步更新备份验收手册。
- 整体回顾：本阶段让交付人员能依当前尝试排查恢复问题，并明确失败不代表远端事务已回滚；没有变动恢复或发布的批准条件。客户真实恢复目标与独立批准仍待受控材料。本轮没有运行远端工作流、提交或推送 Git。

## 第536阶段 发布包、摄取清单和归档对齐执行编号（2026-11-26完成）

- 下载对账核对摄取清单与发布包的执行编号，包括编号只出现在一方的情况。归档只能继承发布包已经绑定的编号；提供独立期望编号时，发布包必须已绑定同一值。最终门禁和独立签收复用归档校验。均未声明编号的历史材料继续按原合同复验。
- 279 项本机回归通过、无跳过，覆盖组包、归档、对账、门禁、续办和最终签收。复验覆盖重算哈希后移除发布包编号，以及只给历史归档补写编号，均阻断；正常的历史链和已绑定的链仍通过。测试日志在 `/private/tmp/fengkong-536.cBRfnFoW/`，已更新发布手册。
- 整体回顾：本阶段补齐从客户证据摄取到最终签收的尝试身份约束。没有进行远端依赖验收或上线批准，真实客户材料和独立签收仍待现场。未提交或推送 Git。

## 第537阶段 路演包随附业务验收记录（2026-11-26完成）

- 路演与试点 ZIP 新增 `pilot-business-uat.md`，从包内 README 可进入。按六项业务操作明确负责人、入口、通过条件及留存证据；需要客户填写的记录保留为空。技术交付通过同一执行编号关联摄取清单、发布包和归档。
- 24 项本机测试及 635 个子测试通过。使用本机 FastAPI、Vite 与 Chromium 打开「风险总览」，1440 px 桌面视口无横向溢出，字体加载完成，未捕获页面异常；从首页实际下载 ZIP，验收文件可按 UTF-8 读取，SHA-256 与包内清单一致。截图、实际下载包与日志位于 `/private/tmp/fengkong-537.DjmAPJ9P/`。
- 整体回顾：本阶段把客户试点从演示讲解推进到可执行、可留证的业务验收，仍围绕评级、决策、授信和贷后主线。未执行客户受控依赖验收或独立签收，未提交或推送 Git。

## 第538阶段 路演首页区分合成样本与客户验收（2026-11-26完成）

- 首页不再展示固定的「证据覆盖 100%」，改为使用总览接口提供的内置演示样本数，并明确客户试点另行验收。全量固定回放的图表标题使用实际回放条数；场景总览指纹移入可展开的证据详情并说明适用范围。
- 前端类型检查和 330 项测试通过。Chromium 在 1440 px 和 390 px 下核对首页 9 个演示样本、42 笔固定回放与接口一致，展开时可见完整场景指纹，五分钟演示可运行到建议账期，无贯穿页面的横向溢出或运行异常。截图在 `/private/tmp/fengkong-538.Y8kMnT/`。
- 整体回顾：首屏展示可核对的演示规模，技术身份仍可查看，适合向客户讲清业务覆盖范围和验收边界。客户环境 OIDC、远端恢复、受控材料和独立发布批准仍待实证；未提交或推送 Git。

## 第539阶段 客户证据预检逐项定位工作流绑定错误（2026-11-26完成）

- 工作流静态检查在受控文件校验后，一次列出目标、租户、批次、检出提交、执行编号和部署身份提交的全部绑定错误。Job Summary 仅显示字段及修复指引；绑定不符时不进入适配器检查，不执行外部探针，不允许上传。正式执行仍拒绝不匹配配置，原有错误码保持不变。
- 客户 CI、runner、接收及摄取相关 275 项本机测试通过。多项同时填错时，验证六项均可在诊断和 Job Summary 中定位；原值未泄露，未创建执行产物。测试日志：`/private/tmp/fengkong-539.rx12I3/pytest.log`。
- 整体回顾：减少客户实施人员启动真实验收前的反复试错，保持真实依赖结果与发布批准的边界。客户受控配置、真实 OIDC、远端恢复和独立批准仍待现场证据。本阶段未触发远端工作流，未提交或推送 Git。

## 第540阶段 备份预检在连接前识别同库恢复（2026-11-26完成）

- 内置 PostgreSQL 恢复入口比较 URL 实际配置的主机或 socket、端口和数据库；同一地址即使使用不同角色、连接参数、显式默认端口或 URL 查询覆盖，也会在连接数据库之前拒绝。静态预检提供脱敏阻断 `backup_restore_database_overlap`。运行时仍独立核对真实集群/数据库身份和空目标。
- 备份适配器及静态检查、客户 CI、OIDC 预检与证据摄取回归 288 项通过；默认跳过的本机 Playwright/Chromium 文件检查显式开启后单独通过。新增用例验证未连接数据库、未创建归档或附件目录、不暴露密码；同一服务的不同数据库仍可通过配置检查。日志目录：`/private/tmp/fengkong-540.sG7AKS/`。
- 整体回顾：把确定的恢复目标配置错误提前到预检，减少客户执行窗口的返工，保留独立批准和实际隔离验证。未执行真实客户 OIDC、远端恢复或发布工作流，未提交或推送 Git；正式材料和独立批准仍待现场。

## 第541阶段 真实本机备份恢复与两层同库保护（2026-11-26完成）

- 将真实 PostgreSQL 回归拆成两个场景：只改变连接超时的同一库配置在连接前拒绝；使用不同 socket 路径写法访问同一物理库时，由运行时身份校验拒绝。两条路径均保留源库快照，不创建归档或恢复文件。
- 在仅使用私有 Unix socket 的全新 PostgreSQL 17 集群创建三个专用库，核对服务身份后迁移至 `20261110_0127`。实际备份与恢复、三类附件、固定决策回放和恢复后业务 API 验证通过；专项 JUnit 9 项通过，0 失败、0 跳过。随后确认隔离集群已停止。
- 将原样保留的成功演练材料分别交给 pilot 和 production 严格摄取；两次均实际退出 1，备份条目为 `customer_evidence_scope_not_supported`，只生成诊断清单。JUnit、真实演练输出及摄取日志位于 `/private/tmp/fk541.BjcF3L/`。
- 整体回顾：本阶段同时验证合法恢复、同库保护和发布证据边界，推进真实依赖验收自动化。未执行客户 OIDC、远端恢复或客户批准流程，未提交或推送 Git。

## 第542阶段 一键执行本机业务验收与真实备份专项（2026-11-26完成）

- 本机 PostgreSQL 验收入口新增 `--include-backup`。基础验收通过后，自动在已核实的私有集群创建三个专用库，迁移源库并运行内置备份适配器专项。专项失败、缺失关键用例或出现跳过会使整次验收失败；通过时摘要绑定 JUnit 原件 SHA-256，保留独立日志和演练结果。
- 实际运行新入口退出 0：基础业务 177 项及 635 个子测试、真实备份专项 9 项，均无跳过；摘要哈希绑定已核对，专属集群已停止。另有 23 项入口回归通过，验证缺报告、跳过、专项失败及继承数据库配置不会导致误判。原始输出：`/private/tmp/fk542.YozmHt/`。本次真实运行后才写入入口回归测试文件；被线上发布检查使用的受控源码身份仍未满足。
- 整体回顾：把真实依赖演练从手工三库配置变为可重复验收入口，继续围绕恢复后业务完整性和证据可追溯。摘要明确不代表客户证据或发布批准，脏源码仍触发发布上下文阻断。真实客户 OIDC、远端恢复和独立批准仍待现场；未提交或推送 Git。

## 第543阶段 本机备份一键验收自动验证试点和生产摄取边界（2026-11-26完成）

- 真实备份专项将同轮成功恢复报告的原始字节分别送入试点和生产严格摄取。两边都必须因 `customer_evidence_scope_not_supported` 拒绝备份，诊断清单中的输入 SHA-256 必须与原件一致，且不得生成封套。任一断言失败会使备份专项失败。
- 实际运行 `--include-backup` 退出 0：真实 PostgreSQL 业务 177 项、635 个子测试、备份专项 9 项通过；另有 68 项入口和摄取回归通过。独立检查两份落盘诊断的摘要和文件列表，确认拒绝原因及只有诊断清单。隔离集群停止。原始输出位于 `/private/tmp/fk543.6KtNI1/`。
- 整体回顾：把原本需要人工核对的证据边界并入可复验入口。真实客户 OIDC、远端恢复、受控源码和独立发布批准仍须现场验证。本轮未提交或推送 Git。

## 第544阶段 独立 OIDC 演练命令验证客户摄取边界（2026-11-26完成）

- 过去只有启用 pytest 浏览器专项才会核对正式摄取边界。现在直接运行 OIDC 演练也会将成功输出的原始字节送入试点和生产两套严格摄取，核对演练范围拒绝原因、SHA-256 及只落诊断清单；失败时总体不通过，保留原始浏览器结果。两份清单绑定本次浏览器执行编号。
- 实际运行独立命令退出 0，观察到 3 次登录、3 次 PKCE 交换、1 次刷新、1 次退出。独立核对两份落盘清单均按演练范围拒绝，摘要与原件吻合；54 项回归通过，含全部 7 项真实 Chromium 场景，无跳过。日志和产物位于 `/private/tmp/fk544.BTcMrU/`。
- 整体回顾：OIDC 和备份现均可在本机同时复验真实工具和正式摄取边界，减少现场前的排障成本。本机 IdP 仍为合成服务；客户批准配置、真实 OIDC、远端恢复及独立批准继续走受控验收。本轮未提交或推送 Git。

## 第545阶段 发布接收时复核摄取清单的完整性（2026-11-26完成）

- 接收与下游门禁共用的清单校验器按固定证据条目重算接受、缺失、无效及必需缺口，核对输入、输出名和状态；拒绝诊断状态、未知输入及汇总矛盾。必需项齐备而可选项缺失的既有非严格试点结果仍可接收。
- 396 项本机回归通过，覆盖摄取、CI、接收、readiness、发布对账与组包。针对签名证据完整但清单状态、汇总或条目不符的测试，接收均失败且不发布目标目录。日志位于 `/private/tmp/fk545.pqEXHR/pytest.log`。
- 整体回顾：本阶段加强从实际依赖结果进入发布复核的判断，保留试点与生产原有必需项差异。未执行客户 OIDC、远端恢复或独立批准流程；未提交或推送 Git。

## 第546阶段 在运营监控区分整批摄取失败与缺材料（2026-11-26完成）

- 运营监控及准备清单显示未附摄取清单、清单目标不明、仅有另一目标清单、整批校验失败四种情况。当前目标批次无效时，即使原报告和原清单都标为接受，也会将相关项放入待复核；单项缺件和单项拒绝仍有各自处理建议。摘要不把整批校验问题计成无效证据条目。
- 前端类型检查及 331 项测试通过。Chromium 使用本机页面和明确标识的合成 API 响应，验证试点批次阻断提示、切换生产目标、Markdown 实际下载及过滤诊断原文。样例导出位于 `/private/tmp/fk546.bBtB6c/pilot.md`。
- 整体回顾：把上一阶段门禁的整批结论落实到实施人员每天使用的页面，避免将缺材料、需重验和清单对账问题混为一谈。真实客户依赖、部署与批准状态未发生变化；未提交或推送 Git。

## 第547阶段 运营接口在摄取摘要损坏时保留其他诊断（2026-11-26完成）

- 验收报告的摄取摘要包含错误字段类型、未知证据项或重复分类时，运营接口将该摘要标记为无效并提示核对原始清单。保留合法证据类型及报告中的其他检查；不向页面传递未知字段值或嵌套对象。运营投影仍不授予发布权限。
- 139 项本机测试通过，覆盖发布报告投影、工作区观察、readiness 与摄取。FastAPI 接口回归使用合成报告，证明摘要同时含错误状态、非数组计数、嵌套字段和跨分类重复时，审计角色仍得到 HTTP 200、现有检查及脱敏提示。日志：`/private/tmp/fk547.E1OLuI/pytest.log`。
- 整体回顾：故障时仍能看到可用的发布诊断，有利于客户试点交接。客户批准配置、真实 OIDC、远端恢复和独立批准仍未现场验收；未提交或推送 Git。

## 第548阶段 运营与发布门禁统一处理本目标摄取失败（2026-11-26完成）

- 命令行门禁即使未显式要求摄取清单，也会阻断报告中明确失败且属于本目标的摄取；无明确目标的失败不能放行任一目标。严格门禁还拒绝使用已声明为另一目标的通过记录。运营页使用同一判断，并把上一阶段识别出的异常摘要作为无效输入。
- 241 项本机回归通过，覆盖门禁、运营接口、预检、发布包、独立复核交接和最终交付。已验证本目标失败、另一目标失败、无明确目标失败以及严格模式选错通过清单；日志位于 `/private/tmp/fk548.a46WQl/pytest.log`。
- 整体回顾：本阶段消除了已知摄取失败与报告仍可放行之间的冲突。实际客户 OIDC、远端恢复和独立批准仍待现场验证，未提交或推送 Git。

## 第549阶段 独立复核交接索引固定执行编号（2026-11-26完成）

- 交接索引从已完成验证、已冻结的摄取清单继承执行编号，并纳入交接摘要。下载验证和续办复查索引与冻结清单一致；原始材料无编号的历史交接仍支持，已有编号但未固化在索引的旧交接须重新生成。
- 178 项本机回归通过，覆盖交接、续办、组包和最终交付；重算索引摘要后删除、改写或给历史材料凭空添加编号均被拒绝。日志：`/private/tmp/fk549.DNYRYx/pytest.log`。
- 整体回顾：让独立复核人在打开交接索引时即可核对执行尝试，维持客户证据范围和批准权限。真实客户 OIDC、远端恢复和独立批准未现场执行；未提交或推送 Git。

## 第550阶段 发布续办与最终交付核对同一执行尝试（2026-11-26完成）

- 独立回执已通过交接摘要绑定冻结材料，无需新增人工填写项。续办改为从已验证的交接索引取得执行编号，写入接收记录和续办摘要，同时用于最终预检。最终交付在读取签收前核对两个摘要与交接索引一致。
- 128 项本机交接、续办及最终交付回归通过。覆盖续办摘要删除编号、接收记录改用上一轮编号，以及无编号历史材料被补写编号。日志：`/private/tmp/fk550.4V9vHw/pytest.log`。
- 整体回顾：现场可用同一执行编号追查从独立批准到最终交付的材料，不能靠摘要内的另一编号切换尝试。仍需实际客户 OIDC、远端恢复及独立签收；未提交或推送 Git。

## 第551阶段 最终交付复核续办实际接收的回执（2026-11-26完成）

- 续办在验证独立回执后记录其摘要；最终交付在读取独立签收前核对来源仓库、冻结交接摘要和本次回执摘要。已绑定执行编号的结果必须携带回执摘要。历史无执行编号的结果仍支持原规则，已有摘要时必须一致。
- 132 项本机交接、续办与最终交付回归通过。重打包后删改回执摘要、改换来源仓库或交接摘要均被拒绝。日志：`/private/tmp/fk551.2hrgTc/pytest.log`。
- 整体回顾：交付人员能明确核对续办时验证的复核回执，延续证据驱动门禁。真实客户 OIDC、远端恢复及独立签收仍待现场验收；未提交或推送 Git。

## 第552阶段 将客户业务验收记录接到交付流程（2026-11-26完成）

- 路演 ZIP 的业务验收模板补齐六项可填写的执行记录，默认均为未执行。另列接入准备、实际依赖验收、独立复核与续办、最终交付四个交接节点，明确负责人及应留存的受控记录。
- 24 项本机测试及 635 个子测试通过。通过 FastAPI 测试客户端下载实际生成的 ZIP，验证六项状态、交接说明及模板 SHA-256 与清单一致。日志：`/private/tmp/fk552.lIcuOE/final-pytest.log`。
- 整体回顾：把近期发布证据能力接回评级、授信和贷后的业务试点，便于分别记录业务验收、依赖验收和独立发布批准。未连接真实客户 OIDC、未执行远端恢复或签收；未提交或推送 Git。

## 第553阶段 试点演示结果可核对样本、版本和摘要（2026-11-26完成）

- 固定演示结果可展开查看样本编号、模型版本以及输入快照、模型配置、决策结果和整套证据摘要；明确其仅用于演示核对。进入当前客商分析前，模型选项同时展示目录中的版本，实际运行仍读取当前工作区资产并执行既有检查。
- 前端类型检查及 331 项测试通过。Chromium 在 1440 和 390 像素视口下通过真实本机 API 运行演示，核对六项引用与返回值一致、模型选项有版本，页面无横向溢出。截图保存在 `/private/tmp/fk553.6cXe8l/`。
- 整体回顾：把业务验收表要求的引用落实到可操作的产品入口。演示样本不替代客户真实样本和执行；真实客户 OIDC、远端恢复与独立签收仍待现场。本轮未提交或推送 Git。

## 第554阶段 在客商分析页显示实际运行引用（2026-11-26完成）

- 模型实验室的选择器标明目录版本。结果可展开查看客商编号、实际模型、实际管线、有效输入和解析资产摘要；旧评分路径不标成完整管线，未提供的输入摘要明确提示。只读分析与接入沙箱正式执行各自保留证据边界。
- 前端类型检查及 331 项测试通过。Chromium 切换为演示风控身份，通过本机 API 运行实际客商分析，确认客商编号、模型和管线版本、输入及资产摘要均与接口一致。截图：`/private/tmp/fk554.o8Dt78/analysis.png`。
- 整体回顾：把试点验收所需的版本和输入引用落实到当前工作区分析，未把模型建议标记为已批准决策。客户真实 OIDC、远端恢复和独立签收仍待现场验收；未提交或推送 Git。

### 第554阶段后续：整站本机预览（2026-11-26）

- 打开本机预览，使用默认客户经理身份在 Chromium 中检查风险总览、客商中心、模型实验室及接入沙箱。1440 像素视口下均无页面级横向溢出；首页“开始 5 分钟演示”在 1440 和 390 像素视口下均可加载“制造业供应商准入”结果，未运行正式审批。截图：`/private/tmp/fengkong-preview.hA6hCR/`。
- 整体回顾：路演可从首页进入固定演示，再到当前客商分析；模型与沙箱的信息密度仍较高，建议把可供试点交接的执行引用集中展示。此轮仅检查本机开发预览，未完成外部验收，未提交或推送 Git。

## 第555阶段 接入沙箱支持下载冻结决策引用（2026-11-26完成）

- 在接入沙箱结果区集中展示实际模型和管线版本，可下载包含请求编号、追踪编号和四项证据摘要的 JSON 引用。导出取自当前展示的冻结执行，不包含客商名称、原始输入、完整响应或审批结论。
- 前端类型检查及 331 项测试通过。Chromium 在新建隔离 SQLite 演示库执行同步决策，逐字段比对真实本机 API 与下载：首次执行、编辑未执行表单后、只读历史查询三次得到同一份引用。验证脚本与截图在 `/private/tmp/fk555.0VIC91/`。
- 整体回顾：补齐业务试点从客商分析到执行留证的交接。下载件用于定位和核对执行，不能替代客户验收、独立复核或授信批复。客户 OIDC、远端恢复和独立签收仍待现场；未提交或推送 Git。

## 第556阶段 试点验收模板接入可复核的决策引用（2026-11-26完成）

- 路演 ZIP 的业务验收模板明确 UAT-01 和 UAT-03 的下载入口、受控留档位置、编号填写和历史查询复核方法。固定输入独立重跑须使用新请求编号；拒绝场景须取得已完成的拒绝决策，并另外核对规则命中和零台账。六项验收状态仍默认未执行。
- 路演 API 专项 13 项通过，覆盖实际下载 ZIP 的重复生成及验收模板清单哈希。使用 Chromium 和第555阶段隔离 SQLite 演示库验证两次固定输入独立运行：请求编号、追踪编号和整体证据摘要各自独立，输入、资产与结果摘要一致。
- 整体回顾：补齐从配置、执行到客户复核的业务交接；业务引用、技术验收和独立发布批准仍分别留档。未把本机结果计为客户验收。真实客户 OIDC、远端恢复与独立签收仍待现场；未提交或推送 Git。

## 第557阶段 验证规则拒绝可留档且不生成授信（2026-11-26完成）

- 接入沙箱在拒绝结果下指向逐规则命中记录与决策引用下载；直接 JSON 决策提示使用平台客商重新执行后才能衔接。拒绝结果不再显示会进入审批核验的通用说明。
- SQLite 黄金路径 7 项及 635 个子测试通过。扩展拒绝场景核对：决策已完成并保留命中规则，历史查询的追踪编号和证据一致，使用有创建权限的客户经理提交关联申请被拒绝（422），客商无新增审批和额度台账。复用场景未在 PostgreSQL 重跑。
- Chromium 用隔离演示库和客户经理身份执行拒绝样本，界面可展开命中记录、可下载与 API 匹配的引用，没有授信申请按钮。前端类型检查通过。
- 整体回顾：落实 UAT-03 的业务负向证据，区分拒绝结果、技术失败与正式授信。真实客户 OIDC、远端恢复、独立签收仍待现场；未提交或推送 Git。

## 第558阶段 从授信台账追溯来源审批与决策（2026-11-26完成）

- 贷后详情显示来源审批编号，有审批查看权限的人员可以直接打开对应申请。目标不在权限范围时停留在台账并提示，避免跳到无关审批。审批详情明确区分来源决策的准入结论和最终批准条款。
- 使用 SQLite 黄金路径生成确经测试角色会签的合成台账。Chromium 经本机 API 从该台账打开对应审批并确认来源决策编号；模拟审批列表缺少来源时，页面留在台账，移除模拟后可以打开原审批。验证脚本和截图：`/private/tmp/fk558.O85xze/`。前端类型检查及 331 项测试通过。
- 整体回顾：补齐 UAT-04 从最终条款反查会签审批和来源决策的入口。此轮未连接客户 OIDC、执行远端恢复或取得独立签收；未提交或推送 Git。

## 第559阶段 在审批详情核对冻结决策引用（2026-11-26完成）

- 审批详情新增「核对来源决策」。在已有决策查看权限下只读查询，核对租户、客商、关联审批、请求和追踪编号、实际资产版本、准入结论与四项摘要。一致时展开摘要，不一致或不可读取时分别提示。不重新运行决策、不写入审批。
- Chromium 使用第558阶段合成会签台账的本机 API，验证来源一致可核对四项摘要、单次模拟结果摘要不符时不显示核对成果、无决策查看权限的审批人不显示核对入口。验证脚本和截图位于 `/private/tmp/fk559/`。前端类型检查及 331 项测试通过。
- 整体回顾：UAT-04 可沿台账、审批到冻结来源完成追溯，来源一致不等于授信批复或发布验收。真实客户 OIDC、远端恢复、独立签收仍待现场；未提交或推送 Git。

## 第560阶段 在已完成审批核对会签和台账条款（2026-11-26完成）

- 审批交付区可展开已记录的会签席位、签署人和时间，按对应申请编号核对当前台账与最终额度、账期。台账状态按实际记录展示，不再把冻结、已到期或关闭统一显示为生效。路演 ZIP 补齐 UAT-04 复核和留档步骤。
- 前端类型检查通过，路演包 API 13 项测试通过。Chromium 使用第558阶段本机 SQLite 合成会签记录验证两席位及一致条款，并单独模拟已冻结且额度调低的 API 响应，确认显示冻结状态及差异提示。脚本及截图：`/private/tmp/fk560/`。
- 整体回顾：客户可在业务验收中分别核对会签、审批条款和台账，并沿审批回查来源决策。本机和模拟验证不作为真实客户验收；客户 OIDC、远端恢复和独立签收仍待现场。本轮未提交或推送 Git。

## 第561阶段 资料门禁通过后保留核验快照

- 初始资料和补件通过服务端门禁时，保存申请版本、检查时间及已核验资料的版本、文件指纹、核验人和核验时间。通过事件记录快照摘要；审批详情可展开通过时的记录，旧申请无快照时明确提示。未改变既有门禁或权限。
- 隔离 SQLite 黄金路径 7 项及 647 个子测试通过：缺少征信授权书及上传后待核验时均阻断且未修改审批；风控独立核验后才继续，重查可读到同一快照，并与审计事件中的摘要一致。路演包 API 13 项、前端类型检查及 331 项测试通过。
- 整体回顾：补齐 UAT-02 从阻断到复核通过的证据链；资料通过仍须独立评分及授信审批。真实客户 OIDC、远端恢复与独立签收仍待现场；未提交或推送 Git。

## 第562阶段 从贷后预警追溯台账和处置记录

- 预警列表提供「查看关联台账」，详情加载后将焦点移到对应台账。可展开查看预警、台账和申请编号，以及实际确认人、闭环人、时间、动作和结论。控制条件类预警指向台账截止时间；不把责任角色说明当作实际指派。
- Chromium 用第558阶段隔离 SQLite 库创建合成风险事件，由风控身份从预警打开关联台账、确认接收并选择持续监控闭环。重新读取接口确认处置状态、台账关联、人员及时间均已保存。前端类型检查及 331 项测试通过，验证脚本与截图见 `/private/tmp/fk562/`。
- 整体回顾：补齐 UAT-06 从风险提示到台账、处置和人员留痕的链路。该证据属于本机合成试点演练；真实客户 OIDC、远端恢复与独立签收仍待现场。本轮未提交或推送 Git。

## 第563阶段 按编号复核历史双模型比较证据

- 决策规则支持在已有比较记录中选择历史证据或跟随最新记录。切换记录时重置例外表单，避免把上一笔的内容带到另一笔。详情展示比较编号、共享样本快照及摘要、资产和比较证据摘要，无有效标签时明确限定为稳定性比较。
- Chromium 在隔离 SQLite 中通过实际 API 分别生成两份无标签比较记录，验证可切换历史记录、快照和证据摘要与对应响应一致，且显示证据用途限制。脚本与截图见 `/private/tmp/fk563/`。前端类型检查和 331 项测试通过。
- 整体回顾：补齐 UAT-05 的历史证据复核，试点可分别核对业务场景、发布证据和独立批准。本机合成回放不承担客户验收；真实客户 OIDC、远端恢复及独立签收仍待现场。未提交或推送 Git。

## 第564阶段 接入清单按目标确认实际摄取

- 修正材料准备页及 Markdown 导出：OIDC、工作区和备份即使原报告记录通过，也须由当前目标的摄取清单明确标为接收，才从待补证移出。没有清单、仅有另一目标的清单或条目未明确接收时，提示先查本目标、同批次的明细，避免盲目重跑；原报告状态继续保留。
- 前端类型检查与 332 项测试通过。覆盖缺清单、跨目标、批次无效、清单声称通过但缺少条目、同目标明确接收等情况；明确接收后仍需发布复核。
- 整体回顾：在六项业务验收入口之后回到真实依赖与发布门禁主线。此次修正准备清单判断，不改变正式门禁。真实客户 OIDC、远端恢复和独立签收仍待现场；未提交或推送 Git。

## 第565阶段 发布准备和门禁校验摄取批次

- Readiness 保留原摄取清单的发布批次，运营接口只投影格式有效的批次编号。接入准备页及导出按同目标、同批次确认接收；同目标的旧批次不得消除待补证。
- 正式门禁发现报告或摄取摘要已经绑定批次时，拒绝缺失或不匹配的关联；严格摄取模式也拒绝不明目标。保留无批次的历史报告兼容，但接入准备页不把它当成可确认的当批摄取。
- 本机验证门禁、readiness 及 API、发布包、预检与复核交接 250 项；前端类型检查和 333 项测试通过。覆盖同目标跨批次、批次缺失、正确绑定以及严格目标缺失。
- 整体回顾：让接入交接和正式门禁按同一批次确认 OIDC、工作区与备份证据。客户真实 OIDC、远端恢复和独立签收仍待现场。未提交或推送 Git。

## 第566阶段 严格发布门禁逐项确认摄取结果

- 严格摄取模式从摄取器共用的目标规范读取必需项。试点需要 OIDC 与工作区，生产另需备份恢复。即使摘要标为通过，缺项、接收列表重复或异常、存在缺失或无效条目仍阻断。保留原清单验证、签名检查和独立批准。
- 本机 readiness、门禁、预检、发布包与复核交接等 284 项测试通过。新增覆盖试点与生产的要求差异、缺失或错误的逐项记录、完整匹配时通过。
- 整体回顾：准备页与严格门禁均按目标和批次区分材料，并核对实际接收条目。未把本机结果替代真实客户 OIDC、远端恢复或独立签收；未提交或推送 Git。

## 第567阶段 交付时核对预检实际观察的摄取执行编号

- 发布包、独立复核交接和归档对账共用的校验，除核对预检顶部执行编号与摄取清单摘要，还核对预检摄取检查实际观察到的执行编号。有执行编号的清单遇到观测缺失或不一致时阻断，并保留可识别的原因。
- 预检、发布包、独立复核交接、归档对账和最终验收共 189 项本机测试通过。新增覆盖顶部编号与清单摘要都正确、但观测编号不同或缺失的情况。
- 整体回顾：保留从实际摄取到发布交付的执行绑定；不把本机验证当作真实客户 OIDC、远端恢复或独立签收。未提交或推送 Git。

## 第568阶段 预检绑定实际核验的 readiness 报告

- 预检通过后记录其实际读取的 readiness 报告摘要。发布包、独立复核交接及归档对账复算并比对；同批次更新报告后须重新预检。历史无执行编号且无 readiness 检查项的摘要保留兼容。
- 预检、交接、发布包、归档对账、续办及最终验收共 238 项本机测试通过。新增验证只改变同批次报告生成时间，也能阻断使用旧签名预检的交接及发布包。
- 整体回顾：摄取清单和 readiness 均有明确的预检绑定，继续按实际证据推进发布。客户 OIDC、远端恢复和独立签收仍待现场；未提交或推送 Git。

## 第569阶段 生产发布包要求批次与实际执行编号

- 生产包验证要求 readiness 与预检声明相同且格式有效的发布批次，并要求摄取清单声明执行编号；已有校验继续核对该执行在预检与其他受控材料中的一致性。保留未绑定的历史试点兼容路径。
- 发布包、独立交接、归档对账、最终验收及续办共 190 项本机测试通过。覆盖缺少生产批次和执行编号时的阻断，并在使用合成签名材料的续办测试中验证完整编号可衔接至最终验收。
- 整体回顾：生产发布包必须能定位实际执行，仍需真实客户 OIDC、远端恢复与独立签收；本机测试不构成这些结果。未提交或推送 Git。

## 第570阶段 在生产预检和独立复核交接前发现缺失的执行编号

- 生产预检要求已经接收的摄取清单声明执行编号，否则标记摄取检查失败，不进入独立复核；交接生成和下载复验也独立执行这项要求，避免旧预检绕过。试点保留无编号历史材料的兼容路径。
- 本机预检、复核交接、发布包、归档对账、续办、最终验收、readiness 及摄取共 323 项测试通过。新增回归确认其余材料齐备时，缺少执行编号仍会阻断生产预检，且不会发布部分交接目录；已有试点用例覆盖无执行编号的交接。
- 整体回顾：生产发布的执行绑定提前到复核前，减少复核完成后返工。真实客户 OIDC、远端备份恢复和独立签收仍待客户环境提供；本轮未执行外部验收，未提交或推送 Git。

## 第571阶段 在接入准备清单提示生产执行编号缺失

- Readiness 从实际校验的摄取清单生成执行绑定状态；运营接口只提供布尔标记，不返回原始执行编号。旧报告没有标记时视为尚未确认。
- 生产准备页和导出清单按目标、批次核对执行绑定。同批次即使已接收 OIDC、工作区及备份恢复，无法确认执行编号时仍提示待补；历史试点不增加这项要求。
- 本机发布相关 Python 测试 350 项、前端测试 335 项及 TypeScript 类型检查通过。回归覆盖完整摄取、编号缺失、批次漂移、原编号不进入接口投影，以及生产和试点的展示差异。
- 整体回顾：把生产门禁的补证要求提前到实施人员准备材料时，运营摘要仍不能替代原始证据或独立批准。真实客户 OIDC、远端恢复与独立签收继续等待受控环境；未提交或推送 Git。

## 第572阶段 对齐生产报告门禁与接入准备状态

- 生产发布命令默认执行严格摄取检查，运营监控的当前生产报告检查沿用同一规则：必须取得本目标已接收的摄取清单、同一有效批次和明确验证的执行绑定。即使原报告写为 ready，缺项也会显示当前检查阻断。
- 严格生产检查要求执行绑定为 JSON 布尔 true，缺失、字符串和数字均不能代替。试点沿用此前的兼容规则；发布包、复核交接及预检继续核验实际清单，不以摘要替代原件。
- 本机门禁、readiness、运营投影、预检、交接、发布包、归档对账、续办及最终验收共 356 项测试通过；覆盖不传严格参数仍阻断未声明生产批次，以及原报告为 ready 但运营当前检查阻断。
- 整体回顾：准备、预检和当前报告门禁使用一致的生产执行绑定要求，避免旧报告给出错误的继续信号。真实客户 OIDC、远端恢复和独立签收仍待受控环境，未提交或推送 Git。

## 第573阶段 在指标配置入口演示评分卡的完整计分过程

- “评分卡设计”新增可展开的合成示例，用偿债覆盖和履约状态分别说明区间分箱与离散枚举。切换命中项会展示分箱分值、归一化权重、加权原分以及 300–900 分映射；不向业务系统写入。
- 335 项前端测试、TypeScript 类型检查通过。本地 Chrome 在 1512 和 390 像素宽度逐次得到 792、648、396 分；示例区无横向溢出，草稿编码保持空白，未产生写请求、API 错误或浏览器脚本错误。
- 整体回顾：改善客户进入指标配置后面对空表单的引导，讲清如何从指标得到评分，保持示例与实际审批、发布证据和客户验收的区分。真实客户 OIDC、远端备份恢复和独立签收仍待受控环境。未提交或推送 Git。

## 第574阶段 在运营监控解释摄取门禁阻断及补证路径

- 运营监控按试点、生产分别显示当前摄取阻断原因和处理建议，包括目标或批次不匹配、必需项未接收、执行编号未确认。页面与命令行从同一摄取校验生成结果，运营接口只返回固定原因码。
- 本机发布相关 Python 测试 356 项、前端测试 336 项、TypeScript 类型检查及 git diff --check 通过。覆盖生产需补执行编号而试点仍可检查通过，以及前端不回显未知诊断内容。
- 整体回顾：让实施人员可以从发布门禁的实际结果追到补证动作，减少对原报告计数的误读。真实客户 OIDC、远端恢复和独立签收仍待受控环境。本轮未执行外部验收，未提交或推送 Git。

## 第575阶段 在预检阻断同批次混用不同执行的摄取材料

- 预检除了分别验证 readiness 和摄取清单，还核对 readiness 记录的清单摘要是否等于本次实际验证的摘要。即使两个输入分别通过且发布批次相同，只要属于不同次执行，就不能进入独立复核。
- 本机 358 项发布相关测试通过。试点、生产均用同批次两个分别签名的合成摄取批次验证：原组合可进入复核准备，混用新清单和原 readiness 时仅 readiness 检查阻断，摄取检查保留真实通过状态。
- 整体回顾：将同批次重跑后的混用问题从交接阶段提前到预检，给实施人员明确的补救动作。真实客户 OIDC、远端恢复和独立签收仍待受控环境。未提交或推送 Git。

## 第576阶段 生产手工摄取前确认发布批次和执行编号

- 生产手工摄取命令在读取和发布材料前要求有效的批次及实际执行编号；缺少或只填写空白时返回固定原因码和缺失字段，不生成输出目录。客户 runner 已在配置阶段要求两字段；试点未增加必填条件。
- 本机摄取、runner、预检、交接、发布门禁、发布包及续办共 342 项测试通过。覆盖同时缺失、批次缺失、执行编号空白、正确编号的签名发布，以及缺备份时保留失败清单且不发布封套。git diff --check 通过。
- 整体回顾：把生产范围要求移到手工入口，减少摄取后返工，同时保留实际执行和独立批准的证据边界。真实客户 OIDC、远端恢复和独立签收仍待受控环境。未提交或推送 Git。

## 第577阶段 生产证据摄取失败时仅保留诊断清单

- 生产摄取在命令行和共享函数中始终启用严格模式，缺件、无效证据或额外文件都会使整批失败。失败时只保留摄取清单供排查，不发布任何证据封套。试点仍可选择严格模式。
- 本机摄取、runner、预检、交接、门禁、发布包、续办及 readiness 共 384 项测试通过。新增生产命令回归确认不传 --strict 时，缺备份、无效备份和存在额外文件三种情况均非零退出，输出目录仅有诊断清单。git diff --check 通过。
- 整体回顾：手工生产摄取和受控 runner 使用相同的整批发布原则，避免不完整证据留在交付目录。真实客户 OIDC、远端备份恢复和独立签收仍待现场；本轮未执行外部验收，未提交或推送 Git。

## 第578阶段 在手工摄取命令中区分失败原因和补救动作

- 手工摄取命令的 JSON 输出增加固定诊断码与处理建议，区分缺件、无效材料和额外输入，可同时报告多类问题；不会输出额外文件名或内容。生产失败仍只保留诊断清单。
- 本机摄取、runner、预检、交接、门禁、发布包、续办及 readiness 共 385 项测试通过。实际调用 CLI 覆盖单一和组合失败、缺件/无效项的类型，以及额外文件信息不进入诊断输出。git diff --check 通过。
- 整体回顾：实施人员可从命令输出直接决定补材料、复核原件或整理输入目录，不必反复尝试摄取。真实客户 OIDC、远端备份恢复和独立签收仍待现场。未提交或推送 Git。

## 第579阶段 在客户 runner 中保留脱敏摄取诊断

- 客户 runner 和手工摄取命令共用诊断提取。适配器均完成、摄取却阻断时，runner 摘要可显示缺件、无效项或额外输入的固定原因码与建议。失败目录仍只保留摘要，不发布证据封套、原件或原始异常。
- 摄取、runner、预检、交接、发布包及续办共 312 项本机测试通过。新增回归通过合成适配器与受控签名故障，确认备份封套生成失败后只保留脱敏摘要。git diff --check 通过。
- 整体回顾：将同一套补证提示带入客户自动化流程，缩短从失败报告到定位材料的路径。真实客户 OIDC、远端恢复和独立签收仍待现场；未提交或推送 Git。

## 第580阶段 在客户证据工作流摘要中展示摄取补救建议

- Customer Evidence 的失败运行摘要会显示认可的摄取原因码、证据类别及处理建议；只显示固定提示，不从 runner 复制原始异常、路径或任意文字。失败运行仍不能上传或生成接收请求。
- 本机 CI、runner、摄取和接收共 287 项测试通过。合成适配器均完成后模拟 OIDC 封套生成失败，确认 GitHub 步骤摘要指向 OIDC 补证、上传资格为 false、无证据目录，原始异常未回显。git diff --check 通过。
- 整体回顾：实施人员可从客户 CI 运行摘要开始处理失败，保留证据接收与独立批准界限。未运行远端工作流；真实客户 OIDC、远端备份恢复和独立签收仍待现场，未提交或推送 Git。

## 第581阶段 将三种供应商准入结论加入浏览器验收

- 在现有本机只读浏览器验收中加入制造业供应商路演。依次核对自动准入、人工复核及禁入的页面与接口结果，再次打开稳健供应商并核对同一证据摘要。三种样例各有独立摘要。
- 新建隔离 SQLite 演示库，迁移到 20261110_0127。Chrome 通过本机前端和真实 API 验证全部环节，API 错误、页面异常及被拦请求均为零。另有 13 项路演 API 测试通过。临时记录位于 /private/tmp/fengkong-581.wWwVy1/browser-check.json。
- 整体回顾显示本机已有可重复的业务路演验收入口，覆盖三种准入路径的展示与证据定位。客户环境 OIDC、远端备份恢复与独立签收仍待现场验收。仓库提交未变更。

## 第582阶段 在路演浏览器验收中核对授信条款和双模型证据

- 在已有只读验收基础上核对每个制造业样例的页面建议额度、账期与接口值，明确校验禁入样例的额度和账期均为零。双模型对照同时核对非监督标记、比较摘要和接口中的监督指标缺失状态。
- 复用第581阶段的隔离 SQLite 演示库，重新启动本机 API 和前端。Chrome 通过全部七项检查，API 错误、页面异常及被拦请求均为零。记录位于 /private/tmp/fengkong-581.wWwVy1/browser-check-582.json。git diff --check 通过。
- 整体回顾：业务路演现在可以重复核对建议条款与模型证据口径。客户 OIDC、远端备份恢复和独立签收仍需在受控环境验收。仓库提交未变更。

## 第583阶段 核对浏览器下载的客户试点资料包

- 本机只读验收通过实际页面下载 ZIP，核对响应头与下载文件的 SHA-256，复算清单及全部文件摘要，并确认包内关联的双模型比较摘要与页面一致。业务验收模板的六项结果均保留待填写和未执行。
- 在隔离 SQLite 演示库与本机前后端完成 Chrome 验收。8 项检查通过，接口错误、页面异常及被拦请求均为零。结果保存在 /private/tmp/fengkong-581.wWwVy1/browser-check-583.json。git diff --check 通过。
- 整体回顾：把路演页面和交付资料包纳入同一条可重复核对的路径，保留合成数据和非监督证据标记。真实客户 OIDC、远端备份恢复和独立签收仍待现场验收。

## 第584阶段 提供试点资料包离线复核命令

- 实施人员可离线核对 ZIP 内的清单、各文件摘要、业务验收模板和比较引用，提供下载时保存的摘要时还可核对原始引用。浏览器实测改用同一个检查器。
- 14 项路演接口与校验测试通过，覆盖文件修改和比较引用不匹配。隔离 SQLite 演示环境的 Chrome 8 项检查通过，接口错误、页面异常和被拦请求均为零。结果见 /private/tmp/fengkong-581.wWwVy1/browser-check-584.json。 另从本地接口下载原 ZIP，独立命令离线验证 12 个清单文件通过。
- 整体回顾显示从路演下载到客户实施接收已有可复验的交付路径。资料包使用合成演示数据，真实客户 OIDC、远端恢复和独立签收仍待受控环境。

## 第585阶段 在资料包下载页面展示交接复核摘要

- 风险总览在启动资料包下载后显示文件名、ZIP SHA-256 和清单 SHA-256。摘要来自本次下载响应。响应未提供有效摘要时，界面显示「未取得」。重新发起下载时清除上一份摘要。
- 前端 336 项测试和 TypeScript 类型检查通过。在本机隔离环境通过 Chrome 的 8 项只读检查，实际核对了下载文件、响应摘要、页面摘要和离线复核结果。另验证本机跨域响应允许读取对应响应头。浏览器记录位于 /private/tmp/fengkong-581.wWwVy1/browser-check-585.json。
- 整体回顾显示资料包交接双方可用同一组摘要核对版本。客户 OIDC、远端备份恢复和独立签收仍待现场验收。

## 第586阶段 用可下载的摘要文件串联资料包交接和离线复核

- 风险总览取得 ZIP 和清单的有效 SHA-256 后提供「下载校验摘要」。离线命令可直接读取该 JSON，省去手工抄录。若手工参数与摘要文件冲突，命令明确失败。
- Chrome 在本机隔离环境实际下载 ZIP 和摘要 JSON，并与响应摘要及离线校验结果核对。8 项只读检查通过。15 项路演 API 和离线校验测试、336 项前端测试与 TypeScript 类型检查通过。
- 整体回顾确认路演包下载、摘要留存和交付版本核对可由实施人员独立完成。真实客户 OIDC、远端恢复和独立签收仍待受控验收。

## 第587阶段 复验隔离 PostgreSQL 业务、备份恢复和证据摄取

- 2026-11-27 使用本机 PostgreSQL 17.11 新建私有集群，运行 `scripts.local_postgres_acceptance --include-backup`。业务回归 177 项、子测试 647 项全部通过，无跳过。业务库、恢复库、迁移库均到达 Alembic 单一版本 `20261110_0127`，结构差异均为零。
- 三库隔离的备份专项 9 项通过，覆盖实际备份、附件恢复、固定决策回放、恢复后的业务校验，以及同库和非空目标拒绝。试点与生产的严格摄取均以 `customer_evidence_scope_not_supported` 拒绝同一份原始本机恢复结果，只保留诊断清单。复算原始业务报告、备份 JUnit 和摄取输入的 SHA-256，结果均与对应记录一致。另用 `pg_ctl status` 确认本次集群已停止。
- 本机原始报告保存在 `/private/tmp/fengkong-587.t22pU6/run/`，汇总入口为 `summary.json`。本机验收通过，报告仍保留 `customer_evidence=false` 和 `release_authorized=false`。未提交的工作区仍触发 `postgres_execution_source_not_clean`。
- 整体回顾：本机业务与恢复检验已补到当前工作区，路演资料包仍可用于固定样例和验收准备。客户材料尚未准备，真实 OIDC、远端恢复、受信签名和独立复核与签收仍需客户受控执行。未提交或推送 Git。

## 第588阶段 用同一笔申请串联资料门禁、会签和贷后交付

- 首次 Chrome 演练在切换风控身份后超时。页面切换身份会清空申请定位，旧脚本仍等待此前申请的核验按钮。脚本改为在当前身份下按编号重开申请，更新核验意见字段定位，并额外检查缺件时的门禁。
- 新建专用 PostgreSQL 库复验。同一笔合成申请依次完成注册、三份资料上传、缺件与待核验阻断、独立核验、两道门禁、申请提交、模型选择、评级、额度建议、两人会签及交付。浏览器前后两段共 16 项检查通过。独立读取 API 核对两份资料门禁快照属于该申请，关联台账唯一，最终条款与台账一致。原始结果在 `/private/tmp/fengkong-588.MMpw5g/`，本轮服务和数据库已停止。
- 演练发现申请单填写 123,456.78 元和 45 天，模型建议为 640,000 元和 60 天，最终台账为 639,999.99 元和 60 天。已验证各环节的数据一致性，申请口径与建议约束的差异需追踪到策略计算来源。客户 OIDC、远端恢复与独立签收仍待受控验收。未提交或推送 Git。

## 第589阶段 按本次申请金额约束授信建议

- 审批从已验证的评级运行结果生成授信建议时，按分取评级建议额和本次申请额中的较低值，保留原评级运行结果和引用。会签及台账沿用实际进入审批的建议金额。账期在当前业务流程中由模型提出并交会签和最终审批确认。本轮样例仍观察到申请 45 天、模型建议 60 天。
- 在新的隔离 PostgreSQL 样本库用 Chrome 复验同一笔申请。从申请 123,456.78 元到建议 123,456.78 元，再按会签结果批准 123,456.77 元，只有一笔关联台账。资料和审批浏览器脚本合计 17 项检查通过，环境已停止。结果保存在 `/private/tmp/fengkong-588.MMpw5g/` 的 `document-cap.json`、`approval-cap.json` 和 `cap-readback.json`。
- 首次自动回归共用带分位的低额度样本，导致依赖恰好 90% 使用率的贷后场景未达到阈值。保留原贷后样本，并为低申请额度增加独立回归。最终相关 SQLite 套件 104 项及 830 个子测试通过。新隔离 PostgreSQL 全量业务验收 177 项、647 个子测试与 9 项备份专项通过。失败原件与成功报告分别保留于 `/private/tmp/fengkong-589.7yoaio/run/` 和 `/private/tmp/fengkong-589.0T0Dh5/run/`。
- 整体回顾确认试点已能从资料门禁逐笔验证评级、审批额度和贷后台账。客户实际 OIDC、远端恢复及独立签收仍需受控材料，正式发布门禁继续阻断。未提交或推送 Git。

## 第590阶段 在台账发放时校验本次申请额度

- 最终生成台账前再次核对本次申请额度，覆盖历史建议大于申请金额但尚未发放的记录。超额提交返回明确原因，审批状态、偏差记录和审计记录随事务回滚。按申请额度下调并填写偏差原因后可按正常流程发放。缺少有效申请额度的记录须先补齐申请依据。
- 将历史建议场景列为 PostgreSQL 发布验收必需项。新的隔离运行通过 178 项业务测试、750 个子测试和 9 项备份测试。原始报告记录此场景通过，集群已停止。报告保存在 `/private/tmp/fengkong-590.OD74B4/run/`。
- 审批 API、黄金路径、证据范围和发布门禁共 221 项回归及 933 个子测试通过。生产看板的发布门禁仍要求严格摄取，旧报告缺少新增必需场景时会显示对应阻断原因。
- 整体回顾确认新建议和历史在途申请均受额度约束，发布门禁根据当前覆盖范围复核历史报告。客户 OIDC、远端恢复及独立签收仍需受控材料。Git 提交与远端引用维持现有状态。

## 第591阶段 在最终策略页面提示可发放额度

- 最终策略按本次申请额和审批建议额的较低值提示可发放上限。历史建议超额时，页面保留原建议作为调整依据，要求审批人下调批准额度并填写调整原因。额度依据缺失时暂停发放，拒绝结论可继续办理。
- 前端 337 项测试与生产构建通过。Chrome 使用本机合成申请及真实开发 API 验证四项交互。历史建议默认超额、手工超出一分钱均被阻断，输入恰好等于上限后可继续填写调整原因。浏览器验证期间没有写入业务记录，临时服务已停止。
- 整体回顾确认最终审批页面与第590阶段的发放校验采用同一额度边界。客户环境 OIDC、远端恢复与独立签收仍待受控验收。

## 第592阶段 对齐 PostgreSQL 验收的发布门禁与运营清单

- 同一份报告若把 PostgreSQL 业务验收标为可选，命令行门禁、运营证据面板和客户接入清单都会显示阻断原因。若只有必需项标记有误，清单指向使用当前发布配置重新生成就绪报告。通过状态与结果标记矛盾时同样阻断。
- 发布门禁、证据范围、就绪报告与预检共 249 项回归通过。前端 338 项测试和生产构建通过。使用合成报告核对试点和生产两个目标，并验证导出的清单显示对应处理建议。
- 整体回顾确认运营页面与发布门禁对 PostgreSQL 必需证据的判断一致。客户 OIDC、远端恢复和独立签收仍需客户环境的实际证据。
- 实际复验仓库模板的客户 runner 静态预检，结果为 `blocked`，退出码为 2。适配器和外部检查均未执行。

## 第593阶段 区分客户 runner 静态预检的文件与解析错误

- 本地 `--check-config` 使用统一诊断结构报告文件读取错误、JSON 语法或 UTF-8 编码错误，以及后续配置检查结果。文件读取和解析失败提供不同处理说明，输出仅包含固定诊断字段。
- 客户 runner、静态配置、CI 和备份配置共 270 项回归通过。用实际 CLI 分别检查不存在的配置、损坏的 JSON 与仓库模板，退出码均为 2，适配器与外部检查均未执行。结果位于 `/private/tmp/fengkong-593.W6sMZw/`。
- 整体回顾确认客户实施人员可从预检结果定位配置失败的首个环节。真实客户验收仍依赖批准的运行配置、信任锚和客户环境。

## 第594阶段 在客户证据执行摘要中定位启动前配置错误

- Customer Evidence 工作流进入 execute 后，若 runner JSON 无法解析、配置字段无效或信任目录无法验证，步骤摘要会列出具体检查项和处理提示。流程在启动适配器前返回阻断，并将上传资格标为 false。源文件、提交、信任锚与签名仍按原有入口核验。
- 本机 358 项客户 runner、CI、备份配置及接收回归通过。使用隔离的合成工作流输入验证 check 和 execute 均能输出配置诊断。测试同时核对摘要脱敏、输出目录未创建和错误信任锚继续阻断。
- 整体回顾确认客户受控执行和发布接收之间仍有明确的校验边界。实际客户 OIDC、远端恢复及独立签收依赖客户现场执行。

## 第595阶段 统一客户证据工作流的启动前诊断

- check 与 execute 采用同一套配置来源和范围检查。缺少已批准的 runner、信任目录、独立摘要或签名配置时，摘要一次列出缺项。租户、目标、批次或执行身份不符，以及内置 OIDC 或备份配置来源无效时，摘要也会列明阻断项。已识别的预检失败标明适配器未启动，并禁止上传。
- 本机 361 项回归通过。另用实际命令行入口和隔离的工作流变量复验 execute 缺少全部四项受控材料时的行为，确认退出码为 1，上传开关为 false，摘要明确标明适配器和客户环境探针未运行。结果保存在 `/tmp/fengkong-595.QhVhTA/`。
- 整体回顾确认这一步改善了客户实施人员排查启动前失败的体验，保留提交内容、独立信任锚、恢复授权和上传前复核。未返回执行结果的意外异常继续显示状态未知。真实客户 OIDC、远端恢复和独立签收仍依赖客户受控材料和现场执行。

## 第596阶段 明确备份授权和已有输出造成的启动阻断

- Customer Evidence 执行遇到备份未独立授权或输出位置已被占用时，步骤摘要说明本次调用在启动适配器前阻断，上传资格关闭。已有目录及其文件保持原样，悬空符号链接也会阻断。保留既有输出便于核对历史运行，重新执行需使用干净工作区。
- 本机 362 项回归通过。测试从命令行入口核对试点和生产的备份授权阻断、步骤摘要及上传开关，并覆盖已有目录及悬空链接。改用与当前执行编号一致的继承变量后，4 项相关测试再次通过，确认其无法代替工作流的显式恢复授权。
- 整体回顾确认客户试点前的操作说明可以区分本次启动前阻断和历史运行状态，有助于保留验收原始材料。客户 OIDC、远端备份恢复及独立签收仍需要现场环境和受控配置。

## 第597阶段 复验本机 OIDC 浏览器流程和发布摄取边界

- 在当前工作区使用 Chrome、实际前后端和本机合成 IdP 完成 3 次登录、3 次 PKCE 交换、1 次令牌刷新和 1 次退出。演练命令退出 0。
- 将同一份原始演练材料交给试点和生产的严格摄取。两份清单均将 OIDC 标为无效，仅保留诊断结果。独立计算的浏览器原件 SHA-256 与演练记录一致。文件保存在 `/tmp/fengkong-597.7bqY7j/run/`。
- 整体回顾确认本机可以复验登录链路，试点和生产均保留客户证据的来源边界。真实客户验收需要批准的 runner、独立信任锚及客户实际环境。

## 第598阶段 将证据范围拒绝原因带入客户接入清单

- 同一目标、同一批次的摄取清单若因范围不适用拒绝材料，运营监控和导出的接入清单会标明「证据范围不适用，待客户环境验收」。交接说明要求保留原件，由客户负责方在受控环境实际执行并重新摄取。摘要传递固定材料类型。
- 170 项后端测试、339 项前端测试和前端生产构建通过。使用第597阶段实际浏览器演练留下的两份清单生成 readiness，核对运营报告在试点、生产两个目标均保留 OIDC 范围拒绝，当前门禁均阻断。
- 整体回顾确认交接人员可据此定位客户试点依赖。真实客户 OIDC、远端恢复与独立签收仍需要客户现场执行及受控材料。

## 第599阶段 通过浏览器验证客户接入清单交接

- 运营监控和导出的 Markdown 增加原报告发布批次。交接人员可用目标、批次和报告时间定位对应验收。没有批次的旧报告显示「未提供」。
- 使用隔离演示库、实际 FastAPI 和 Vite，在浏览器中分别加载试点和生产的本机诊断报告。两个目标的页面和下载文件均显示对应目标、原报告批次、OIDC 范围拒绝和门禁阻断。切换到另一目标时会提示需要该目标的摄取清单。339 项前端测试与生产构建通过。两份浏览器下载保存在 `/tmp/fengkong-599.4U5ZuQ/`，临时服务已停止。
- 整体回顾确认客户试点的补证交接可从运营页面完成。客户实际 OIDC、远端备份恢复和独立签收仍待现场核验。

## 第600阶段 在客户证据接收摘要中说明阻断原因

- 固定来源接收入口在 GitHub Actions 步骤摘要中提供处理建议，覆盖来源运行、工件摘要、信任目录、摄取核验与输出位置。来源尚在运行时提示等待完成，已经失败时提示修复后使用成功尝试生成的新请求。接收完成后提示进入发布复核。
- 本机 281 项固定来源接收、独立复核交接、续办、最终交付、证据对账和发布门禁回归通过。合成来源运行失败时不会生成接收目录或工作流输出，切换到成功后才发布接收目录。最终文案调整后相关 2 项用例再次通过。
- 整体回顾确认实施人员可从现有发布工作流定位接收阻断。固定来源核验、真实客户 OIDC、远端备份恢复和独立签收仍需客户现场执行。

## 第601阶段 在就绪报告阶段核对备份恢复的迁移版本

- 就绪报告使用同一批次中通过校验的部署身份，复核摄取清单里的备份恢复迁移版本。如与部署目标版本不一致，该批摄取标为无效，生产发布门禁阻断。实施人员可在准备复核材料前定位版本冲突。
- 更新 OIDC 与备份专项中 13 项旧断言，逐项验证结构化阻断原因、适配器未启动及上传资格关闭。客户证据链路回归 576 项通过、1 项跳过。就绪报告、运营投影、摄取和门禁回归 172 项通过，覆盖备份迁移版本相同和不一致两种情况。
- 整体回顾确认备份版本在就绪阶段即可核对，证据继续受目标批次约束。客户实际 OIDC、远端恢复及独立签收仍待受控配置与现场验收。

## 第602阶段 在门禁和接入清单中显示备份迁移版本冲突

- 同目标、同批次的备份恢复迁移版本与部署身份冲突时，命令行门禁、运营监控和导出清单指出具体原因。备份材料保持待补证，并提示依据实际验收结果重新摄取。
- 220 项后端测试、340 项前端测试和生产构建通过。后端测试从摄取、就绪报告走到运营接口投影，确认版本冲突只在对应目标显示。前端测试覆盖导出内容及批次切换。实际运行生产门禁命令，核对到迁移版本冲突时输出具体原因并以状态码 1 退出。
- 整体回顾确认客户实施人员可在准备独立复核前区分迁移版本冲突与普通摄取失败。远端恢复验证、客户 OIDC 和独立签收仍需受控环境材料。
- 补齐就绪报告命令的严格检查。显式选择生产时检查生产就绪状态和生产摄取，默认仍检查试点。即使单项记录均通过，摄取阻断时仍生成报告并以状态码 1 退出。更新后的联合后端回归共 223 项通过。另通过实际生产严格命令核对报告落盘、冲突诊断和退出码。

## 第603阶段 把目标就绪检查接入手工发布工作流

- 勾选发布门禁的手工运行会先严格检查所选目标。生产要求本批次摄取通过，试点可通过现有选项要求摄取。就绪任务成功后才启动客户环境预检和独立复核准备。严格检查失败时报告仍可留存，上传需通过工件安全检查。日常报告模式继续生成缺件报告。
- 247 项工作流、报告、门禁、复核和续办测试通过。解析了工作流 YAML，并在本机执行工作流中的实际 shell 步骤与 Python 命令。空证据目录下，普通报告模式退出 0，试点和生产的严格模式均退出 1，三种模式均生成报告。
- 整体回顾确认当前目标的证据不足会在客户环境预检前阻断，并保留排查入口。客户受控 GitHub Actions、真实 OIDC、远端备份恢复和独立签收仍待现场验收。

## 第604阶段 在手工发布摘要中显示缺证与处理入口

- 严格就绪检查在 GitHub Actions 摘要中列出所选目标的缺少、失败或降级项，并提供摄取处理提示。摘要使用固定文案，诊断报告通过工件检查并上传后，可从同一次运行下载。签名目录配置无效时，摘要提示核对受信目录及独立摘要。
- 247 项本机工作流和发布链路回归通过。在隔离目录执行了手工生产发布的实际 shell 步骤，确认缺少材料时退出 1，摘要显示 OIDC 和备份缺项，生成的报告通过工件安全检查。
- 整体回顾确认实施人员可在客户环境探针启动前定位证据缺口。正式交付还需客户受控配置、真实 OIDC 和备份验收、独立复核与签收。

## 第605阶段 统一严格就绪检查与发布门禁的报告校验

- 严格就绪检查复用发布门禁的报告校验，对所选目标复核工作区观察时效、PostgreSQL 执行资料和摄取要求。提供受信目录时，也会校验必需证据的签名来源。诊断摘要继续使用固定说明。
- 249 项本机发布回归通过。使用带签名的合成证据验证生产严格就绪命令及独立复核交接均成功，交接依然处于待批准阶段。删除 PostgreSQL 执行资料后，即使汇总仍显示就绪，命令也返回阻断。
- 整体回顾确认客户复核准备与正式门禁使用相同的就绪报告要求。客户 OIDC、远端恢复和独立签收仍依赖受控环境的实际执行。
- 首次全量后端回归发现六项失败。已更新 PostgreSQL 门禁诊断码断言，补齐工作区时效测试的摄取状态，以及归档演练中预检对就绪报告与本次摄取的绑定。复验 64 项相关测试通过。再次运行全量后端回归，通过 2,900 项测试和 2,204 项子测试。17 项需要显式启用独立环境的测试跳过。JUnit 报告位于 `/tmp/fengkong-605.XyPLwR/backend.xml`。

## 第606阶段 对齐试点预检的证据摄取前置条件

- 手工发布启用客户环境预检、独立复核准备、发布包验证或归档验证时，就绪阶段会检查试点摄取清单。缺少本次摄取结果时会在启动客户环境预检前阻断。
- 更新后 126 项工作流、报告和预检测试通过，并复核了 YAML 和工作区差异。交付手册已说明触发条件。
- 整体回顾确认试点入口与客户预检采用同一摄取前置条件。当前环境缺少客户受控配置和实际工件，正式 OIDC、远端备份恢复及独立签收仍需现场验证。

### 本机界面巡检（2026-11-27）

- 在本机开发演示环境打开风险总览，实点授信审批、指标配置、模型实验室及决策规则。前端同源 API 的六项只读检查通过。首页显示 14 户演示客商与 42 笔固定回放，授信样例停在风控会签。规则页显示 25 条规则、4 个规则集和 3 条管线。
- 1440 像素桌面视口下，授信审批第八步需要横向滚动才能看全。指标页有 201 项可用指标，但当前演示租户显示 0 张生效评分卡。用已发布示例连接指标、评分卡、模型与决策追溯，能让路演更完整。
- 本次结果限本机演示。客户环境的 OIDC、远端备份恢复及独立签收仍待现场验证。

## 第607阶段 客户预检先核对发布材料再连接在线依赖

- 预检先核对运行及数据库配置、信任目录、同批就绪报告与摄取清单、部署身份和适用的独立复核回执。前置项未通过时，已请求的数据库、OIDC discovery 和运行时身份探针统一记录为 `not_run`，并标明需处理的检查项。准备独立复核时可以在其余条件通过后执行探针。
- 355 项发布链路专项通过。使用合成材料覆盖错批、无效 JSON 结构、摄取摘要不符、镜像身份漂移和生产缺少回执，确认三个探针均未调用。本机执行试点严格预检，缺件时实际退出 1 并生成报告。
- 整体回顾确认门禁拦截从最终发布提前到连接客户依赖之前。客户 OIDC、远端恢复和独立签收仍需在客户受控环境执行。

## 第608阶段 保留经过安全检查的独立预检报告

- Platform Quality 的单独预检、复核准备和发布包流程统一保留实际生成的预检报告。预检失败时也可下载通过工件安全检查的报告，用来区分材料问题与真实探针失败。
- 36 项工作流和工件安全专项通过。用本机执行工作流中的安全检查 shell，验证常规阻断报告通过，含敏感字段的合成报告被拦截，日志只显示固定错误说明。工作流 YAML 解析通过。
- 整体回顾确认现场人员可从同一运行定位前置条件，无需重跑发布包来获取预检诊断。当前无客户受控配置或工件请求，未触发客户工作流。
- 按 CI 的开发认证与数据库设置运行全量后端回归，2,905 项测试和 2,204 项子测试通过，17 项按配置跳过。结果保存在 `/tmp/fengkong-607-ci.lWRhm9/backend.xml`。第608阶段新增的工作流专项在最终修改后另行验证。

## 第609阶段 连接 PostgreSQL 前核对数据库名称

- 客户预检把数据库名称与主机一起纳入连接前的配置检查。配置了期望库名时，连接地址必须显式带上同名数据库。查询参数中的数据库名称覆盖会被拒绝。在线探针继续查询实际库名与 schema，校验服务端返回的身份。
- 374 项预检、发布门禁、独立复核和工作流专项通过。在仅启用私有 Unix socket 的本机 PostgreSQL 17 集群验证两个数据库。指定正确库时实际只读查询通过，指定另一库时连接器没有被调用。集群已停止。验证结果保存在 `/tmp/fengkong-609.khhLjA/validation.json`。
- 整体回顾确认本阶段补足真实依赖验收的连接目标检查。客户受控配置和工件仍缺失，远端数据库恢复、OIDC 登录和独立签收继续依赖现场执行。

## 第610阶段 按配置原文核对 OIDC discovery

- OIDC 预检在发出 HTTPS 请求前验证 issuer 与 JWKS 地址，拒绝无效地址、内嵌凭据和片段。对 discovery 返回的 issuer 与 JWKS 地址按配置原文逐项比较。仅拼接 discovery 请求路径时处理末尾斜杠，比较身份时保留斜杠。
- 预检、启动配置与发布链路专项通过 304 项及 23 项子测试。OIDC 适配器、客户工作流与证据 runner 专项通过 131 项，8 项按配置跳过。真实本机 HTTPS 验证了完全一致通过、末尾斜杠不一致被拒绝、无效 JWKS 配置不发请求。结果保存在 `/tmp/fengkong-610.rn3jqF/validation.json`。
- 另运行本机真实 Chrome 和合成 IdP 的浏览器演练，完成三次登录、一次令牌刷新和一次退出。试点和生产严格摄取均按演练范围拒绝原始报告。浏览器结果保存在 `/tmp/fengkong-610-browser.5Sux9F/result/summary.json`。
- 整体回顾确认 OIDC 预检与实际令牌校验采用一致的 issuer 比较口径。当前仅发现模板。客户受控配置、正式执行工件、真实 IdP 登录、远端恢复和独立签收仍待实际验收。

## 第611阶段 将生产就绪、客户预检与发布包绑定到独立信任摘要

- 生产严格就绪检查、预检和发布包均要求传入独立确认的公钥目录 SHA-256，与原有客户证据接收及独立复核要求对齐。预检在目录摘要缺失或不匹配时保持在线探针未执行。生产发布包会核对预检记录的目录摘要。最终门禁收到独立摘要时，会核对发布包归属同一目录。
- 625 项发布链路专项通过，覆盖签名材料完整但缺独立摘要、目录摘要不符和生产续办成功等场景。最终门禁改动后另运行 149 项门禁、续办和签收相关测试。测试使用合成证据和独立密钥。
- 整体回顾确认同一发布批次可在预检之前发现信任配置问题，并在复核和组包后继续使用同一受信目录。工作区仅发现模板，客户审批后的目录摘要、OIDC、远端恢复工件及独立签收仍需客户现场提供。

## 第612阶段 下载后对账复查预检信任目录

- 生产归档对账要求独立确认的受信目录 SHA-256，按组包时相同的规则复核原始预检中的目录摘要。最终签收复验调用同一对账入口。
- 289 项归档、预检、发布包、续办和签收专项通过。测试中即使下载的发布包记录了正确目录摘要，生产对账也会拦截缺少独立摘要或原始预检记录了不同目录的情况。
- 整体回顾确认同一目录从客户摄取一直绑定到最终复验。工作区仍只有接入模板，正式客户材料及现场执行尚待完成。
- 完整后端回归通过 2,922 项测试及 2,204 项子测试，17 项按配置跳过。JUnit 报告保存在 `/tmp/fengkong-612-ci.3nbrzK/backend.xml`。

## 第613阶段 生产门禁默认要求完整交付资料

- 生产门禁不再依赖可选开关来要求签名、独立确认的目录摘要、独立批准回执、发布包、归档和客户联演验收。生产手工工作流自动预检、组包并对账，最终门禁固定使用本次运行的发布包及归档。独立复核准备模式仍在门禁前结束。
- 315 项门禁、工作流、客户预检、归档及签收专项通过。覆盖就绪报告通过但缺少交付资料时阻断、生产续办通过，以及生产工作流即使提供历史发布包也使用本次发布包。
- 整体回顾确认生产必需输入不会因未勾选手工工作流选项而降级。工作区仅有客户接入模板，没有客户受控配置或正式工件。后置签收仍按独立验收链执行。

## 第614阶段 在生产发布任务开始时提示缺少的必需参数

- 生产发布任务验证 PostgreSQL 与 OIDC 探针的显式开关。正式门禁还需配置独立复核回执路径；复核准备模式无需回执。缺参时在该任务下载工件和连接客户依赖前退出，任务摘要只列固定字段名。
- 277 项工作流、预检、续办、发布门禁和最终签收专项通过。以空参数执行实际命令，退出 1，产出 JSON 诊断和可读摘要，保存在 `/tmp/fengkong-614.01GMbW/`。工作流 YAML 校验通过。
- 整体回顾确认生产工作流会区分参数缺失、尚未独立复核及真实预检失败。当前仅有模板，客户受控配置、实际 OIDC、远端恢复和签收仍未获得验证。

## 第615阶段 生产组包强制复验最终预检签名

- 生产组包默认验证最终预检报告的受信签名，并要求独立批准回执。调用者省略开关或显式关闭独立复核均不能降低生产要求。试点可显式启用相同要求。
- 264 项发布包、对账、续办、门禁和签收测试通过。使用合成材料验证：报告显示 ready、正文摘要正确但缺少签名时，生产组包和对账都能独立报错；带受信签名和独立批准的生产续办仍通过。
- 整体回顾确认直接组包与发布门禁采用一致的生产要求。客户配置、实际 OIDC、远端恢复工件及独立签收仍缺失，本轮没有触发远端工作流。

## 第616阶段 生产预检联网前核对签名配置

- 生产预检先验证密钥格式、公钥与独立受信目录的匹配及有效状态，再运行已请求的在线探针。签名配置缺失、无效或不受信时，报告标记 `preflight_signing` 失败，并保留不含密钥材料的诊断。有效密钥用于封印最终报告。已冻结的历史复核材料仍由现有受信签名校验约束。
- 354 项预检、复核、发布、归档和签收专项通过。用合成材料验证缺少、无效和不受信签名配置时三个探针均未调用，并验证材料齐全的生产续办和最终交付复验仍通过。
- 整体回顾确认生产预检可以在接触客户依赖前发现无法进入组包的签名配置。工作区未发现客户受控配置或正式工件，真实 OIDC 登录、远端恢复和独立签收继续等待现场验收。

## 第617阶段 将生产预检固定到实际校验的独立复核回执

- 最终预检在独立批准回执校验通过后，将该回执的内容 SHA-256 写入签名报告。生产组包和下载后对账都核对原始预检与当前回执是否一致；生产门禁另核对回执与发布包中的摘要。生产旧预检未记录回执摘要时需依据真实回执重跑。
- 371 项预检、组包、续办、对账、最终交付及工作流专项通过。使用合成生产续办先验证整套材料通过，再替换为同批次、完整性摘要有效但内容不同的回执，组包、对账和门禁均报告回执不匹配。
- 整体回顾确认本阶段补齐从独立批准到最终门禁的证据绑定。工作区仅有接入模板，客户受控配置、正式 OIDC 和备份工件及独立签收仍待现场验收。

## 第618阶段 对账与门禁统一校验发布包摘要

- 下载后对账与最终门禁共用发布包摘要校验。除内容摘要和状态外，对账现在核对发布包格式版本、目标环境、生成时间与有效期，并拒绝标记通过但仍带失败项的报告。这些检查不依赖归档索引是否提供。
- 272 项对账、发布包、门禁、客户续办与最终交付专项通过。测试覆盖内容摘要有效但目标不匹配、版本不支持、报告过期或状态与失败项矛盾。
- 整体回顾确认客户可在独立下载对账时提前发现门禁会拒绝的发布包。当前仅发现接入模板，客户现场 OIDC、远端恢复及独立签收尚未验证。

## 第619阶段 最终交付复验先检查两个工件请求和信任目录

- 下载前先核对目标、租户、批次、提交和交接摘要格式，确认续办与签收请求属于同一批次且工件名正确，并分别验证发布证据与签收的受信目录及独立摘要。
- 256 项最终交付、签收接收、客户续办、对账和发布门禁测试通过。缺少独立摘要、摘要不匹配、交接摘要无效、签收批次不符及工件名错误均未触发下载；合成生产交付复验仍通过。
- 整体回顾确认客户在下载工件前即可定位输入配置问题。工作区仍只有接入模板，真实客户 OIDC、远端备份恢复和独立签收尚未验收。

## 第620阶段 双来源最终复验核对客户验收声明时间

- 双来源最终交付复验要求客户验收记录的 `accepted_at` 不早于 GitHub 续办工件的 `created_at`。保留验收不晚于封套签署、封套签署不晚于签收工件创建的现有约束。验收声明早于续办工件但签名在其后时，返回固定诊断 `final_delivery_acceptance_before_resume_artifact`。
- 189 项最终交付、签收接收、后置签收、续办、对账和发布门禁专项通过。使用合成签名覆盖提前声明被拦截、验收与续办工件创建同一时刻且随后签署上传通过的情况。
- 整体回顾：最终复验可以拒绝时间顺序与已上传证据不符的签收；这一检查不能证明客户签署人身份或现场依赖已验收。工作区仍仅有接入模板，真实 OIDC、远端备份恢复及独立签收继续等待客户受控材料。

## 第621阶段 最终交付摘要记录两份已复验工件的来源

- 通过的复验摘要保留发布 ID、仓库、提交、交接摘要和两个受信目录摘要，并为续办与签收分别记录工作流、运行、尝试次数、工件 ID、名称、ZIP SHA-256 和 GitHub 创建时间。另记录验收声明、封套签署与本次复验时间，保留已有顶层工件 ID 字段。
- 190 项最终交付、签收接收、后置签收、续办、对账与发布门禁测试通过。合成生产复验核对两个来源及时间仍可区分，并确认摘要不含签收人标识、说明与签名值。
- 整体回顾：摘要支持客户从一次成功验证定位原始来源，复验仍需独立信任锚与原始工件。未发现正式接入配置或工件；真实 OIDC、远端备份恢复和独立签收仍待客户环境验收。

## 第622阶段 用当前工作区复验真实 PostgreSQL 与备份恢复

- PostgreSQL 17.11 在新建的本机私有 Unix socket 集群通过完整验收：178 项业务测试、750 个子测试和 9 项备份专项，无跳过。业务、恢复与迁移三库均到达 `20261110_0127`，结构差异为零；另有 31 项本机验收入口与只读预检测试通过。
- 独立复算业务原件、备份 JUnit 和汇总摘要，核对执行前后与当前源码观测一致，并确认集群已停止。试点与生产严格摄取都以 `customer_evidence_scope_not_supported` 拒绝同一份本机恢复报告，只保留诊断清单。原件在 `/private/tmp/fk622-49298B55/`，独立复核在同目录的 `independent-check.json`。
- README 明确一键备份专项选项及只读预检的运行前提。整体回顾：当前业务与恢复代码已经过真实本机数据库验证；未提交工作区仍触发 `postgres_execution_source_not_clean`，本机材料不能替代客户真实 OIDC、远端备份恢复与独立签收。未提交或推送 Git。

## 第623阶段 客户配置预检提示工作区残留证据

- 客户 CI 的 `mode=check` 现在识别既有 `customer-evidence-run` 输出占位，和同轮适配器配置检查一起报告 `fresh_output_directory_required`。保留执行前的再次检查；两种模式均不会覆盖旧目录或使用悬空符号链接。
- 335 项客户 CI、采集器、配置检查及 OIDC/备份入口测试通过，1 项按环境跳过。覆盖只读与执行模式阻断、保留旧输出以及摘要不回显实际路径。
- 整体回顾：自托管 runner 可在申请执行窗口前发现旧工作区问题；源库与恢复库的真实隔离、客户 OIDC、远端恢复和最终签收仍须现场核验。本轮只使用本机测试，未提交或推送 Git。

## 第624阶段 客户备份预检分别报告三类目录问题

- 离线预检分别定位源附件、恢复附件、归档目录和有效路径重叠问题；数据库 URL 未配置时仍能报告目录问题，不回显路径。适配器在连接数据库前按同一规则复验，恢复和归档父目录缺失时不进入数据库操作。
- 277 项预检、备份与客户 CI 回归通过，另有 57 项备份预检及其 CI 集成复验通过（部分重叠）。本机隔离 PostgreSQL 再次通过 178 项业务测试、750 项子测试和 9 项真实备份专项。试点与生产摄取拒绝本机恢复报告，集群已停止；原件见 `/private/tmp/fk624-A8B071CB/summary.json`。
- 整体回顾：客户可在执行窗口前单独解决目录问题。本机真实恢复补足当前代码回归证据，客户 OIDC、远端恢复和独立签收仍须现场验证。未提交或推送 Git。

## 第625阶段 OIDC 登录凭据与证据链令牌分离

- 离线预检与实际浏览器入口均拒绝用证据签名私钥、工作区探针令牌或 GitHub 令牌作为登录账号材料。预检单列每个账号的引用诊断，便于区分引用无效与未注入登录凭据；实际入口在读取保留变量和启动浏览器之前拒绝。
- 300 项 Python 相关回归通过，1 项未启用可选依赖检查；86 项 Node 配置校验通过。本机 Chromium 另通过合成 OIDC 全链演练，验证正常账号配置仍可登录、经 PKCE 回调、刷新、退出及校验角色和租户隔离。
- 整体回顾：修复适用于客户采集前的配置审查和实际入口。本机演练不替代客户 IdP、远端备份恢复和独立签收；工作区仅发现接入模板。未提交或推送 Git。

## 第626阶段 OIDC 摄取与就绪检查核对脱敏引用格式

- OIDC 的 `environment` 和 `test_run_id` 必须是最长 128 字符的安全引用。共享校验覆盖摄取和发布就绪检查，拒绝地址、路径、对象、超长或带空白的值，诊断只标出字段名。已配置执行编号时继续要求完全匹配。
- 378 项发布就绪、验证、摄取、来源接收、采集器和预检测试通过；覆盖严格摄取对错误输入只保留诊断清单。未提交或推送 Git。
- 整体回顾：自定义 OIDC 适配器与内置入口在交付时使用相同引用要求。当前仅发现接入模板，真实客户 IdP、远端恢复和独立签收仍须客户现场验收。

## 第627阶段 备份报告顶层引用统一校验

- 采集器、严格摄取和发布就绪共用备份报告顶层引用校验。环境、备份、恢复及已声明的执行编号只接受最长 128 字符的安全引用；拒绝路径、URL、对象及带空白的值，只报告字段名。移除采集器和单独验证器中已由共享校验覆盖的重复检查。
- 376 项发布就绪、报告验证、严格摄取、采集器、来源接收及发布门禁测试通过。无效备份不会生成封套；试点仍按原策略允许不交备份，生产缺少有效备份时只保留诊断清单。
- 整体回顾：直接摄取与采集器不再采用不同的顶层引用规则。客户实际 OIDC、远端备份恢复和独立签收仍待受控验收。本阶段无 Git 提交或推送。

## 第628阶段 试点交接明确提示可选备份未被接收

- 运营监控的客户接入材料清单和 Markdown 导出提示同一试点批次拒绝了可选备份。提示说明不可将该报告视为恢复验收；备份不计入试点必需项，切换生产或批次后不复用该提示。
- 前端类型检查、21 项材料清单测试与 134 项后端摄取和发布就绪测试通过。验证非严格试点接收合规 OIDC 与工作区证据，同时不为无效备份生成封套；生产和严格模式规则保持不变。
- 整体回顾：提示把试点可继续准备与备份实际验收分开，仍需客户受控执行提供真实 OIDC、远端恢复及独立签收。未提交或推送 Git。

## 第629阶段 客户交接区分报告检查、独立复核和最终签收

- 运营监控明确报告检查的范围；接入清单和 Markdown 导出共用交接顺序：依赖验收、独立复核、最终交付。仅在本次交付要求后置签收时引导双来源复验，明确准备阶段验收记录不能替代后置签收。不改变门禁条件。
- 前端类型检查和全部 342 项测试通过，其中覆盖报告检查通过时页面与导出仍提示独立复核和按需签收。
- 整体回顾：接入交接从状态描述推进到可执行顺序，未把界面结果当作发布授权。真实客户 OIDC、远端备份恢复和独立签收仍待客户受控执行。未提交或推送 Git。

## 第630阶段 最终复验细分续办与签收的来源失败

- 将已知的 GitHub 元数据、工件归属、下载约束、ZIP 大小和签收文件错误纳入双来源复验的固定诊断。摘要区分续办和签收来源，给出对应处理提示，不复制元数据值、下载地址或异常正文；未知错误仍归为通用原因。
- 202 项最终交付、签收接收、来源接收和续办回归通过。对两个来源分别验证触发事件、所属运行、工件大小和时间无效时的诊断。
- 整体回顾：客户可据摘要定位哪份工件需要处理；工件来源要求保持不变。测试使用本机合成工件，客户 OIDC、远端恢复和独立签收仍待现场验收。未提交或推送 Git。

## 第631阶段 最终交付复验区分交接、对账和发布门禁

- 双来源最终复验对已知失败标出 handoff、reconciliation 或 release_gate 阶段。冻结文件摘要、批次和部署交接、执行编号、现行验收范围以及最终对账漂移等问题可按固定提示排查；未知异常仍使用通用原因。
- 234 项最终交付、客户交接、对账、续办和发布门禁测试通过。覆盖当前必验范围变化、原对账与重新计算结果不符，以及门禁失败摘要的阶段与脱敏行为。
- 整体回顾：从固定工件接收到最后门禁的主要故障阶段均可定位，验收要求未变。客户真实 OIDC、远端恢复和独立签收仍待现场验证。未提交或推送 Git。

## 第632阶段 最终交付复验核对原始对账时间

- 双来源复验要求发布归档生成时间 ≤ 签收引用的原始对账报告生成时间 ≤ GitHub 续办工件创建时间。时间无效或顺序倒置在对账阶段阻断；复验实际执行时间不受此历史窗口约束。
- 189 项最终交付、后置签收、对账、续办和门禁测试通过。重算摘要并生成有效合成客户签名后，提前和滞后的原始对账报告仍被拦截；正常材料继续支持稍后复验。
- 整体回顾：本阶段补齐原始归档、对账、上传与签收的时序证据；没有把声明时间当作可信时间戳。客户现场 OIDC、远端恢复与独立签收尚待实际验收。未提交或推送 Git。

## 第633阶段 独立签收和门禁拒绝早于归档的对账报告

- 独立后置签收校验要求原始对账时间不早于发布归档。启用后置签收的发布门禁共用此校验；双来源复验仍额外核对原始对账不晚于 GitHub 续办工件创建。
- 190 项最终交付、后置签收、对账、续办及门禁测试通过。回归测试重算了报告摘要并生成有效合成签名，确认独立校验和门禁都因时序倒置而拒绝。
- 整体回顾：直接校验不再接受双来源交付因同一归档时序会拒绝的记录。客户现场 OIDC、远端备份恢复及独立签收仍待验收。未提交或推送 Git。

## 第634阶段 对账生成时阻断时间倒置

- 对账入口直接拒绝生成时间晚于本次对账的发布归档，并保留对账时间的亚秒精度，避免对同一秒内已生成的归档误判或生成时序倒置的通过报告。
- 191 项对账、续办、独立签收、最终复验和发布门禁测试通过。回归验证同一秒内早于归档时阻断，时间相同时通过且精度保留。
- 整体回顾：时序检查提前到可修正的对账环节；客户真实 OIDC、远端备份恢复和独立签收仍待客户环境验收。未提交或推送 Git。

## 第635阶段 最终交付摘要记录签收绑定的四份内容摘要

- 最终复验通过后，摘要列出已通过门禁核验的就绪报告、发布包验证报告、归档清单和原始对账报告的 JSON 内容摘要，并保留归档与原始对账的生成时间。客户可在不暴露正文的情况下将签收与本批材料对照。
- 191 项最终复验、独立签收、对账、续办和发布门禁测试通过；用合成正式流程验证四项摘要分别匹配原件和签收声明，且原始对账时间与稍后的复验时间保持独立。
- 整体回顾：交付摘要补足了从签收回查原件的索引，不能替代原始工件或授权。客户 OIDC、远端恢复与独立签收仍待现场验收。未提交或推送 Git。

## 第636阶段 提供可按批次留档的客户实施记录

- 在既有受控接入清单增加可复制到客户工单的六项实施记录。每项明确建议负责人、需要保留的引用和进入下一环节的条件，区分未提供、未执行、试点可选备份及按交付要求的后置签收。
- 按当前三条工作流及发布手册核对字段。以清空客户配置的本机环境实际执行模板离线检查，退出 2，确认 `blocked` 且未执行适配器、未连接外部依赖、未授予发布权限。保留脱敏结果 `/private/tmp/fk636-check-1A1271B9.json`；`git diff --check` 通过。
- 整体回顾：实施记录让客户可从首次检查追溯到签收，不复用本机演练作为客户结果。现场 OIDC、远端恢复及独立签收仍缺实证。未提交或推送 Git。

## 第637阶段 客户交接清单导出本批实施留档

- 运营监控的 Markdown 导出新增可复制到客户受控工单的实施留档，覆盖批准范围、静态预检、真实依赖和摄取、独立复核、续办对账及按需签收。保留原报告的批次信息，所有待补引用默认未提供，不把报告检查自动填作客户结果。
- 前端类型检查和全部 343 项测试通过。回归覆盖报告检查通过时，导出仍将真实执行、独立复核和后置签收引用留空待补。
- 整体回顾：把第636阶段的实施记录接入平台实际交接入口；客户现场 OIDC、远端备份恢复及独立签收仍待实际验收。未提交或推送 Git。

## 第638阶段 客户接入清单按目标和批次附摄取引用

- 运营监控与 Markdown 导出仅在摄取已通过或带提示、目标和批次匹配且摘要格式有效时，显示摄取清单 SHA-256；生产还须确认执行编号。引用只用于查找原件，实施记录仍由客户据原件填写。
- 前端类型检查和全部 344 项测试通过。验证目标切换、批次不一致、摄取无效、生产执行编号未确认及报告过期时均不显示该引用。
- 整体回顾：把客户试点交接与实际摄取材料关联，避免复用另一目标或批次的摘要；不改变门禁或授权。客户真实 OIDC、远端备份恢复与独立签收仍待受控验收。未提交或推送 Git。

## 第639阶段 区分试点可选备份与生产必验备份

- 客户接入页和 Markdown 为试点单列可选恢复状态，区分本批摄取未记录、未接收、已接收及无法确认。过期、无效或不匹配批次不沿用状态；试点可选备份不计入必需项，生产备份仍列为必验。导出新增备份授权和恢复报告留档位置，仍默认未提供。
- 前端类型检查和全部 344 项测试通过；实际使用本机 Chromium 以风控经理打开运营监控，通过同源 readiness API 核对未挂载证据时的试点提示、Markdown 下载和生产必需项切换。本次仅走查本地页面，没有执行备份。
- 整体回顾：客户实施者能在同一入口区分恢复约定、证据接收和验收结论；业务主线及发布门禁未变。真实 OIDC、客户远端恢复和独立签收仍待客户材料及受控执行。未提交或推送 Git。

## 第640阶段 在启动浏览器前拦截 OIDC 测试凭据误配

- 客户静态预检按实际注入值检查三组登录凭据。两个角色收到完全相同的一对用户名和密码时，按受影响身份输出固定诊断；不输出凭据。工作流的 check 和 execute 都在实际执行前阻断，直接调用内置浏览器适配器也会在启动前拒绝。
- OIDC 与客户 runner 相关 Python 回归 251 项通过、1 项可选依赖检查未启用；Node 配置验证 87 项通过。本机实际 Chromium 连接合成 IdP，三次登录和 PKCE、刷新、退出通过；未修改的演练输出被试点和生产摄取按预期拒绝。脱敏本机演练目录为 `/private/tmp/fk640.hpINnU/rehearsal/`。
- 整体回顾：在客户首次验收前减少账号误配导致的无效执行，保持实际登录、租户与角色验证和签名发布链。未取得客户真实 OIDC、远端恢复或独立签收实证；未提交或推送 Git。

## 第641阶段 核对内置 OIDC 与工作区的部署入口

- 启用两种内置适配器时，工作区探针必须指向浏览器 `app_url` 同一 HTTPS 主机和端口的 `/api/v1`。预检和直接执行均拒绝不一致配置，只报固定原因，不输出地址或凭据；实际执行将已核对的浏览器配置保存在本次临时目录中，结束后清理。
- 321 项 OIDC、工作区与客户 runner 回归通过，1 项可选依赖检查未启用。覆盖错主机、错端口、错路径、正常同源配置，以及源配置在执行期间变化时浏览器仍使用已核对的副本。均为本机测试，未连接客户环境。
- 整体回顾：防止把两个不同入口的验收拼成同一批；配置匹配不能证明代理实际路由或部署身份。客户真实 OIDC、远端恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第642阶段 补齐客户业务验收资料包的现场核对步骤

- 资料包内的业务验收表补齐三条现场操作路径：用同一申请核对缺件、待核验与通过快照；用同一固定快照核对两侧模型和管线；用预警编号关联台账、申请及处置记录。新增「待复核」用于已运行但未核实或证据不完整的情况；模板仍有六项，均默认未执行。
- 以开发模式运行路演 API 和交付包专项共 17 项测试通过。核对 ZIP 中的新步骤、六项默认状态、清单 SHA-256 和离线复验；对照前端当前显示的菜单和记录名称。未运行客户数据，未代填验收结论。
- 整体回顾：把已经具备的产品能力接到客户可照做的评分、补件、规则和贷后验收流程，业务与技术验收仍分别留档。真实 OIDC、远端恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第643阶段 双模型固化记录支持下载验收引用

- 决策规则的双模型并行验证新增「下载比较引用」。JSON 中仅保留所选记录的比较编号、共享快照及摘要、实际两侧模型和管线版本、资产与证据摘要、证据类别；样本、分群明细、门禁和例外记录不随下载件导出。试点验收包同步更新 UAT-05 操作。
- 前端类型检查及 345 项测试通过，路演 API 15 项测试通过。Chromium 使用两条合成比较响应切换历史记录并实际下载，逐份核对记录、版本、快照及比较摘要；本机演示库没有固化比较，因此该浏览器验证不计作后端比较运行或客户验收。
- 整体回顾：减少客户和复核人手抄长摘要的差错，保留按比较编号打开原记录的复核方式。原发布门禁不变，真实 OIDC、远端恢复和独立签收仍待客户受控执行。未提交或推送 Git。

## 第644阶段 贷后预警支持下载当前验收引用

- 审计角色可下载当前预警的编号、状态、记录版本、时间及台账关联。有匹配的台账才写入来源审批编号；不导出人员、企业资料和自由文本。UAT-06 同步说明如何留档及回查重开历史。
- 前端类型检查、346 项前端测试和 15 项路演 API 测试通过。Chromium 通过合成预警响应实际下载 JSON，核对当前状态及缺失关联审批应为空；测试另覆盖匹配台账和重开后版本。未执行客户处置。
- 整体回顾：为客户补齐审批到贷后预警的只读追溯入口，当前引用不替代历史审计、签收或门禁。客户真实 OIDC、远端恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第645阶段 验证资料门禁阶段并下载原快照引用

- 授信申请的初始资料、补件门禁各自支持下载通过记录的 JSON 引用。仅在快照所属申请和阶段匹配、版本、时间及摘要可读时显示。下载包括通过时的申请版本、时间和快照摘要，不附原始资料或人员明细；UAT-02 操作已更新。
- 本机新建仅 Unix socket 的隔离 PostgreSQL，迁移到当前头。Chromium 从注册开始核对缺件和已上传待核验时均被阻断；另一身份独立核验三份合成资料后通过两道门禁。两份实际下载与审批 API 重新读出的持久化快照完全一致。运行摘要：`/private/tmp/fk645.106u2G/browser.json`；347 项前端、15 项路演 API 测试通过。
- 整体回顾：把业务验收的缺件、补件、独立核验和持久化留档串到一笔申请，门禁规则和后续授信授权不变。客户真实 OIDC、远端恢复和独立签收仍待受控验收。本轮未提交或推送 Git。

## 第646阶段 同一笔申请连续复验至贷后台账

- 审批交付浏览器脚本明确选择指定申请，检查待会签时页面未显示最终提交入口、全部会签后仍无台账、最终提交后只有一笔台账。分别回读审批和台账核对批准额、账期和独立会签，并核对两道资料门禁的持久化快照没有被覆盖。
- 先续跑第645阶段申请，实际提交完成后发现回读断言错误：审批详情不内嵌台账；已改为比较审批的持久化批准条款与台账接口数据。未复用已完成申请来重跑。随后新建隔离 PostgreSQL，在同一新申请顺序运行两段 Chromium 验收，三份资料独立核验、两席会签、分位额度及一笔台账全部通过。两段摘要在 `/private/tmp/fk646.T080Am/`，隔离服务停机。
- 整体回顾：本机真实依赖涵盖从注册、缺件与补件、选模评分、额度建议、会签到贷后台账。仍用合成样本和开发认证，不能替代客户 OIDC、远端恢复和独立签收。未提交或推送 Git。

## 第647阶段 一条命令复验本机授信全流程

- 新增 `smoke_local_credit_journey.cjs`，复用已有两段验收并固定同一份申请配置，只接受从注册开始的新样本。资料验收通过后才继续评分、会签和台账检查；失败只给出相应阶段，保留已写入记录。成功摘要始终标记本机合成演练、无发布授权。
- 新建仅 Unix socket 的隔离 PostgreSQL，使用真实 Chromium 从注册跑通三份资料核验、两席独立会签及一笔台账。用同一已完成样本再调用，资料预检立即阻断且未进入审批。摘要在 `/private/tmp/fk647.p2gsDR/`；Node 语法及差异检查通过，隔离服务已停止。
- 整体回顾：把已验证的业务闭环转为实施团队可重复执行的检查，仍需先准备本机栈和合成样本。客户 OIDC、远端恢复和独立签收仍须受控验收。未提交或推送 Git。

## 第648阶段 自动准备全流程注册样本

- 新增本机样本准备命令，限定开发认证、同一私有根下的 Unix socket PostgreSQL 及当前迁移版本。通过平台决策和审批入口新建唯一注册申请，生成权限为 0600 的浏览器 fixture，不运行原黄金路径的清表逻辑。操作指南改用该命令。
- 实际在第647阶段专属隔离库内验证：拒绝 TCP 地址且未创建文件，拒绝覆盖已有 fixture；另建一笔申请后用 Chromium 完成三份资料核验、两席会签及该笔唯一台账。通过 API 确认前一笔的台账仍在。脱敏检查及合并摘要在 `/private/tmp/fk647.p2gsDR/` 的 `fk648-*.json` 文件；隔离服务已停止。
- 整体回顾：实施人员可以在保留上次本机记录的情况下准备新样本，降低重复验收的操作成本。客户真实 OIDC、远端恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第649阶段 自动启动并清理本机授信验收环境

- 新增 `scripts.local_credit_journey`，一条命令创建 Unix socket 专用 PostgreSQL、核对实例、迁移、生成注册样本、启动仅回环的前后端并运行浏览器全流程。结束后关闭所启动的服务，保留私有日志及本机摘要。
- 新目录实际跑通三份资料独立核验、两席独立会签及一笔台账。用无法启动 Chromium 的可执行文件验证失败时也停止集群；再次指定原目录会拒绝，原摘要 SHA-256 未变。首次 PostgreSQL 启动遇到 macOS locale 问题，显式设置本机运行 locale 后通过。实测目录：`/private/tmp/fk649.KPNZZM/`。
- 整体回顾：业务链现在可从空隔离环境复验，不依赖手工作业准备。摘要明确不是客户证据或发布批准；客户真实 OIDC、远端恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第650阶段 客户摄取拒绝混入本机验收产物

- 摄取目录含非约定名称的文件、子目录或链接时，两种模式均判整批无效，只保留脱敏诊断清单。非严格模式此前可能在同一无效目录发布其他已校验条目的证据封套；现在不再输出。仅缺已知可选备份的正常非严格试点处理不变。
- 摄取、预检和客户 CI 相关回归共 219 项通过。另把第649阶段原始本机浏览器摘要混入合成试点输入，实际执行非严格摄取并确认退出 1，只有 `intake-manifest.json`，诊断为 `intake_unrecognized_input`。本机诊断存于 `/private/tmp/fk650.YgniQ8/`。
- 整体回顾：本机可重复验收与客户交付在输出环节保持分离，不改变正式发布授权。客户真实 OIDC、远端恢复与独立签收仍待受控验收。未提交或推送 Git。

## 第651阶段 拒绝批次的诊断贯通门禁与交接

- 识别摘要一致、携带约定「未知输入」标记的拒绝清单，使用固定原因码。门禁仅向相同发布目标与批次给出专门的重摄取指引，运行监控、客户接入清单和下载 Markdown 均使用脱敏说明。拒绝或格式错误的清单不再对外确认条目已接收，旧报告也适用；原始清单仍保留单项检查结果供排查。
- 后端 280 项、前端 348 项及类型检查通过。实际用混入本机浏览器摘要的合成试点输入运行摄取和就绪 CLI，两者均退出 1，摄取目录仅有诊断清单；加载报告复核到试点原因码、空接收列表和生产范围隔离。留档：`/private/tmp/fk651.37tjoK/`。
- 整体回顾：把本机演练与客户证据的隔离从输出目录延伸到审阅和交接，避免把单项预检误作发布材料。客户真实 OIDC、远端恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第652阶段 客户预检提示同批摄取阻断并跳过在线探针

- 客户预检识别摄取清单的固定「未知输入」诊断，仅在明确指定发布批次且清单摘要、时效与本次目标和已指定范围一致时，提示只用约定目录重新摄取。运营监控仅从通过完整性与范围校验的阻断预检中显示固定指引；不传出输入文件名或任意清单状态值。
- 后端 282 项、前端 348 项及类型检查通过。实际运行两次严格预检，复用第651阶段被拒的合成清单；同批和异批均退出 1，只有同批给出专门指引。同批请求的数据库、OIDC 元数据和运行时身份三项在线探针全部标为未运行，且无复核放行。输出在 `/private/tmp/fk652.JN03wi/`。
- 整体回顾：客户实施可以从预检直接判断是目录准备问题，先修复材料再安排受控连接。未执行客户 OIDC、远端恢复或独立签收；这些仍须实际验收。未提交或推送 Git。

## 第653阶段 独立复核按发布目标重新核对预检必需项

- 复核准备校验不再仅依赖预检自身的「必需」标记。试点和生产都必须通过运行配置、数据库配置、数据库在线只读探针、OIDC 元数据探针、证据摄取及就绪检查；生产额外核对受信目录与部署身份。可选项未运行仍允许进入复核准备，已有失败或缺失状态均阻断。
- 216 项相关回归通过。用合成材料和测试密钥生成通过签名、目标、租户及批次校验的预检报告，验证七类检查状态异常均无法冻结复核包；正常准备报告仍可冻结，且准备本身不授权发布。
- 整体回顾：避免把未执行的真实依赖检查包装成可交给客户批准的材料，签名证明完整性，门禁另外核对业务条件。本轮未调用客户 OIDC、未执行远端恢复或实际签收；未提交或推送 Git。

## 第654阶段 最终组包和对账复核预检明细

- 最终组包与发布对账共用逐项检查规则，分别按试点与生产核对必需行、执行结果、重复或缺行。已执行但失败的可选检查也阻断；复核准备报告不能通过改为 ready 进入最终链路。历史仅含摘要的材料需要在受控环境重新执行预检，完整旧报告仍可按现有签名政策核验。
- 相关后端与工作流合同共 287 项通过。合成回归让预检签名有效、对账摘要匹配，分别验证缺行、必需探针未运行、可选检查失败及误用复核准备报告，组包和对账均阻断。正常材料的既有组包和对账测试通过。
- 整体回顾：复核准备、最终组包与对账现在同样依赖实际执行检查，不能用就绪摘要代替验收。真实客户 OIDC、远端恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第655阶段 运营监控同步最终预检的逐项判定

- 控制台使用最终组包与对账的逐项规则。若报告声称 ready 且签名完整，但不满足最终预检，发布链路显示阻断及重新执行指引，签名状态仍按实际核验结果展示。报告时效使用本轮运营监控检查时间。
- 后端 304 项、前端 349 项及类型检查通过。后端合成签名回归覆盖仅含旧摘要、数据库探针显示未运行、复核准备报告被误标 ready；三者均显示阻断且原始检查内容未透出。前端验证阻断原因与签名状态同时可见。
- 整体回顾：客户实施人员可以从界面得到与组包和对账一致的最终预检结论。真实客户 OIDC、远端备份恢复、独立签收仍待受控验收；未提交或推送 Git。

## 第656阶段 运营监控校验最终预检绑定的就绪报告

- 运营监控从同一次读取取得就绪报告与对外投影，复用组包和对账已有的摘要核对。同批次重新生成报告、当前报告不可用或预检仅绑定旧报告时，最终预检显示阻断及重新执行指引。报告原件和内部绑定摘要不返回前端。
- 305 项相关后端测试通过。签名合成回归验证：原报告匹配时通过显示；同批更新报告后旧预检阻断；按新报告重新生成预检后恢复通过；移走报告后再次阻断。全过程没有产生发布授权。
- 整体回顾：交付人员可以用控制台识别本次就绪报告与旧预检不一致，减少误把同批旧检查作为当前证据。客户真实 OIDC、远端恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第657阶段 生产发布链路采用当前生产门禁

- 运营监控中的试点状态和生产门禁分别计算。生产链路在本轮生产门禁未通过时显示阻断，即使最终预检为通过；页面指向当前待补项和生产摄取检查。
- 177 项相关后端测试、350 项前端测试及类型检查通过。隔离回归覆盖同批最终预检通过、生产摄取缺实际执行绑定时链路阻断；补齐绑定后的对照不产生该阻断。独立执行链的通过状态仅在测试中隔离注入。
- 整体回顾：消除试点可用被误作生产就绪的界面歧义。真实客户 OIDC、远端恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第658阶段 生产运营监控核对独立受信目录

- 生产链路须挂载受信签名目录，并配置从独立渠道确认的 SHA-256。最终预检须通过该目录的签名校验，同时其受信目录检查须绑定当前目录摘要。配置未通过时控制台显示修复提示；试点签名配置策略未变。
- 219 项后端、350 项前端及类型检查通过。签名合成回归验证缺目录、缺独立摘要、摘要错误、无签名以及签名有效但预检绑定不一致均阻断；签名、当前目录与预检绑定一致的对照通过此项检查。测试隔离了客户执行链。
- 整体回顾：控制台对生产预检签名的判断与正式组包对齐，减少实施方把自签名或未独立确认的材料误作就绪证据。真实客户 OIDC、远端恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第659阶段 生产运营监控要求客户联演验收记录

- 生产控制台在联演验收记录缺失、不可读、过期、批次不符或未获接受时显示阻断。若记录声明绑定就绪报告，控制台核对当前报告摘要；这里核对的是联演验收，独立后置签收仍由正式发布流程单独验证。
- 111 项相关后端测试、350 项前端测试及类型检查通过。合成记录覆盖缺失、不可读、有条件接受、跨批、报告摘要不符、过期和当前有效七种情况；独立执行链在该测试中隔离，未执行客户验收。
- 整体回顾：生产链路不把技术预检通过误作客户接受。真实客户 OIDC、远端恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第660阶段 生产运营监控核对交付归档与联演验收绑定

- 生产控制台要求挂载交付归档，并核对归档所引用的当前发布批次和就绪报告。联演验收记录若声明了归档摘要，则对照当前有效归档的完整内容复核；归档缺失、跨批或摘要不匹配时，生产链路阻断并显示补件指引。
- 151 项相关后端测试、350 项前端测试及类型检查通过。合成回归验证缺归档、归档跨批、就绪报告变更和联演验收引用旧归档均阻断；当前材料匹配的对照通过，未授予发布权限。
- 整体回顾：技术判断、交付归档和联演验收在控制台对应到同一批次及材料版本。真实客户 OIDC、远端恢复和独立后置签收仍待受控验收。未提交或推送 Git。

## 第661阶段 生产发布链路识别撤销和回滚状态

- 运营监控从已核验的发布事件日志取最后一条生命周期事件；后续模型治理核对记录不会覆盖撤销或回滚状态。生产发布已撤销时提示停止；回滚待复核、已执行未恢复或失败时转人工核对，不自动操作。恢复事件只解除这项阻断，其余门禁仍独立判断。
- 120 项相关后端测试、350 项前端测试及类型检查通过。合成签名日志覆盖正常发布、撤销、待复核、回滚执行、回滚失败及恢复，并验证追加治理记录后状态保持。
- 整体回顾：历史预检、归档和联演验收不会让已撤销或待处理的生产发布继续显示为就绪。真实客户 OIDC、远端恢复和后置签收仍待受控验收。未提交或推送 Git。

## 第662阶段 运营监控独立展示后置签收核验

- 控制台可挂载后置签收记录、发布包和对账报告，与当前就绪报告及交付归档一起通过既有正式签收验证器。已配置独立签名材料时，同时核对签名封套、受信目录和独立确认的 SHA-256。界面分别显示材料绑定、受信签名、缺件或阻断，不显示原件及路径。
- 100 项相关后端测试、350 项前端测试及类型检查通过。合成回归覆盖绑定匹配、独立签名、签名配置不全、跨租户、缺件和记录变动。
- 整体回顾：实施人员能独立辨认联演验收、技术就绪和交付签收；新增状态不会授予发布权限，正式门禁仍按交付要求复验。未执行真实客户 OIDC、远端恢复或后置签收，未提交或推送 Git。

## 第663阶段 后置签收按交付策略列出待补材料

- 运营监控支持 `optional`、`required`、`signed` 三种签收展示策略。选择 `signed` 后，没有签名封套、受信目录或独立确认的目录摘要时显示具体待补项，不会把材料绑定显示为已满足签名要求。配置无效或核验失败时仅展示固定提示。
- 142 项相关后端测试、351 项前端测试及类型检查通过。合成回归覆盖无材料、绑定验证、签名缺件、签名通过及不匹配的独立目录摘要；界面不返回文件路径。签收状态与技术就绪分别展示，实际发布仍由正式门禁判断。
- 整体回顾：客户交付的签收条件可以明确配置，实施人员可按缺件行动。真实客户 OIDC、远端恢复和独立后置签收仍待受控验收。未提交或推送 Git。

## 第664阶段 正式发布门禁逐项报告后置签收缺件

- 单独启用 `--require-final-acceptance-signature` 即要求整套后置签收及受信签名。门禁分别报告缺失的签收记录、对账、发布包、归档、租户及签名材料；显式传入空目录摘要也阻断，目录校验失败与原件读取失败分别提示。
- 153 项后置签收、发布门禁、双来源交付核验及工作流参数测试通过。合成 CLI 回归验证签名策略不能降级为仅核对材料；显式要求材料绑定时仍可正常通过。
- 整体回顾：正式门禁和控制台对签收缺件的说明更一致，便于实施人员补齐材料。真实客户 OIDC、远端恢复和后置签收仍待受控验收。未提交或推送 Git。

## 第665阶段 后置签收校验整条交付时间链

- 后置签收验证器核对就绪报告、发布包、归档、对账与签收的时间顺序，并拒绝无时区、来自未来或已过期的对账时间。正式门禁将同一个证据有效期传入后置签收验证，覆盖交付材料和受信签名封套。
- 208 项相关测试通过。合成回归重新绑定变更后的材料摘要，验证缺失时间、无时区、未来时间、逆序及有效期边界，不把摘要匹配当作时间有效。
- 整体回顾：确保独立签收针对已完成且仍在有效期内的交付。真实客户 OIDC、远端备份恢复及后置签收仍待受控验收；未提交或推送 Git。

## 第666阶段 统一最终交付与独立签收的证据有效期

- 独立签收和双来源最终交付支持 `--max-age-hours`，默认 168 小时，可按客户要求缩短至 1 小时。双来源复验将同一值传给冻结交接检查、重新对账和最终门禁；通过摘要记录实际值。受保护工作流可配置该值，非法配置在读取来源前阻断并生成固定诊断。冻结材料、签署顺序、签名以及 GitHub 来源工件的原接收限制保留。
- 314 项相关测试通过。合成回归覆盖同批证据在默认有效期仍有效、缩短后被拒绝，以及独立签收超过边界后被拒绝。扩大验证时发现原 CLI 串联用例丢弃了预检必填检查；修复合成夹具，使测试继续验证从执行编号到归档的实际命令链。
- 整体回顾：这一阶段解决客户自定义时限下各发布入口的判断分歧，服务于证据驱动发布。仍需客户受控环境提供真实 OIDC、远端备份恢复与独立签收记录；本地验证不证明客户环境已通过。未提交或推送 Git。

## 第667阶段 运营监控按客户证据时限复核发布链路

- 运营服务支持配置 1 至 168 小时的证据有效期，默认 168 小时。同一时限用于当前就绪诊断、预检、保管清单、客户执行链、当前归档、事件日志、联演验收和后置签收；历史归档仍按保留期展示。配置非法时当前门禁与后置签收均不得显示通过，页面提示修正配置并不回显原值。
- 264 项相关后端测试、352 项前端测试及类型检查通过。验证通过实际运营 API 读取环境配置、在两种时限下复验同一组合成材料、拒绝非法值，并核对报告过期时的页面提示。
- 整体回顾：实施人员可按客户试点约定查看当前证据是否仍有效；受保护工作流和正式门禁仍须由部署方采用同一时限。真实客户 OIDC、远端恢复和独立签收尚未验收。未提交或推送 Git。

## 第668阶段 逐项识别过期发布证据并给出补采路径

- 正式门禁按核验时限检查所需记录已声明的原证据封套时间，报告更新时间不会重置原证据时限。运营监控保留历史检查结果，并在材料准备页面和导出中单列已过期、时间无效和仅报告过期的处置路径。
- 325 项相关后端测试、353 项前端测试及类型检查通过。合成回归验证就绪报告仍有效时过期 OIDC 会阻断、无时区的证据时间不通过，并验证页面和导出采用同一复验指引。
- 整体回顾：试点团队能定位具体补采项，不必从头重跑全部验收。历史报告未声明封套时间时仍须核对原件；客户现场 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第669阶段 签名试点和生产必须保留原证据时间

- 生产及要求签名或受信来源的试点，对必需且原报告标为通过的记录校验原封套生成时间；缺少时间时以 `evidence_missing_timestamp` 阻断。未要求签名的试点保持历史报告兼容，已声明的过期或无效时间仍须阻断。
- 运营监控和导出清单区分缺少时间、时间无效和已过期，指导实施方取回带时区的原封套并复验；原件无法核验时重新采集。829 项相关后端测试、354 项前端测试及类型检查通过。
- 整体回顾：交付检查可追溯到原始依赖验收时间，避免把历史通过记录直接用于严格发布。客户 OIDC、远端备份恢复及独立签收仍需受控验收；本轮没有执行客户环境，也未提交或推送 Git。

## 第670阶段 客户预检在启动探针前按约定时限复核证据

- 客户预检支持 1 至 168 小时的证据有效期，并将同一时限用于就绪报告、客户摄取清单及其封套、独立复核回执。无效配置在读证据前被拒绝；过期材料使数据库、OIDC 元数据及运行版本等只读探针保持未执行。报告记录所用时限，平台质量工作流的客户预检步骤可读部署方配置。
- 424 项相关测试通过。使用同一组合成材料验证一小时规则下三个探针均未调用，两小时规则下进入探针步骤；另验证非法配置不会启动预检或回显配置原值。没有连接客户环境。
- 整体回顾：客户实施可以在发起只读联调前发现证据年龄与约定不符。受控续办仍需检查其完整链路能否统一采用客户时限；真实 OIDC 浏览器、远端备份恢复和独立签收仍待客户受控验收。未提交或推送 Git。

## 第671阶段 受控续办至最终复验采用同一证据有效期

- 续办在复查冻结交接、独立复核回执和运行身份时即执行客户配置的证据有效期，并传给最终预检、组装归档、对账和正式门禁。续办不能放宽冻结预检记录的时限；双来源复验核对续办摘要与受信预检所载时限，不能放宽续办时限。
- 406 项相关测试通过。合成回归验证过期证据在运行探针和创建输出包前被拒绝、同一配置可贯穿整个续办，以及有效的匹配交付在复验尝试放宽时限时仍会被拒绝。客户工作流未运行。
- 整体回顾：从客户预检到最终发布复验，实施人员可以按同一时限交付，且不能在后置阶段放宽已有要求。真实客户 OIDC、远端备份恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第672阶段 独立复核采用冻结交接时限

- 生成交接包时按签名预检及本次配置中的较短时限复核证据，且把实际时限写入交接索引并纳入摘要。独立复核再次按较短时限检查；即使复核端沿用默认配置，也不会放宽已冻结的时限。续办与双来源最终复验同样不能放宽交接索引记录的要求。
- 351 项相关测试通过。合成回归验证继承签名预检时限、过期时不生成交接包，以及独立复核在未配置较短时限时仍会按交接索引拒绝过期证据。
- 整体回顾：证据过期可以在申请独立复核前被发现，减少客户无效复核。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收；未运行客户工作流，未提交或推送 Git。

## 第673阶段 客户证据接收按试点时限复验

- 固定客户工件接收支持配置 1 至 168 小时的证据有效期；平台质量工作流的两个接收入口可与客户预检采用同一配置。接收时分别检查来源工件期限及内部清单、签名封套的时限，证据过期使用固定诊断并且不发布输出目录。无效时限在联系来源前拒绝，成功摘要记录实际用值。
- 507 项相关测试通过。用合成签名材料验证同一仍可下载的工件在 1 小时规则下阻断、在 2 小时规则下接收，并验证拒绝时无发布目录或临时解包残留。
- 整体回顾：OIDC 和备份材料在进入客户预检前即可发现过期，避免把可下载当作证据可用。未连接客户环境；真实 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第674阶段 Platform Quality 各发布入口采用同一证据有效期

- 就绪报告、组装归档、证据对账和正式门禁均从 `PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS` 取值，与现有接收、预检及独立复核交接对齐。四个 CLI 使用同一校验规则，留空按 168 小时处理；显式给出非法值时在读取材料前拒绝。就绪报告生成和严格复核采用同一时限。
- 592 项相关测试通过。合成测试验证 61 分钟前的 OIDC 证据在 1 小时规则下过期，在 2 小时规则下有效；新生成的就绪报告不能刷新原证据时间。本机执行四个工作流步骤的 Bash 片段，确认自定义及默认值均传入相应命令。未执行远程 GitHub 工作流。
- 整体回顾：这解决了客户按较短时限验收时，前后步骤可能给出不同结论的问题，仍围绕证据驱动发布。下一阶段检查下载归档后的独立对账是否重新判断原始就绪证据的年龄。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收；未提交或推送 Git。

## 第675阶段 下载后对账重新判断原始就绪证据是否有效

- 对账复用发布包验证与门禁的就绪检查，按当前核验时间和指定时限复查报告、必需证据及受信签名目录。即使原报告标为就绪、归档仍有效且所有文件摘要匹配，只要必需证据已过期，对账也会阻断并指出证据项。
- 476 项相关测试通过。合成归档在 1 小时有效期的边界通过，1 分钟后仅因 PostgreSQL 结构证据过期而阻断；延长至 2 小时时同一份归档通过。另使用实际生成的测试签名封套覆盖受信目录路径。上述验证未连接客户环境。
- 整体回顾：下载后对账现在可以发现组装到签收期间发生的证据过期，防止客户把文件完整当作当前可发布。下一步核对独立调用组装和对账时能否继承已签名预检记录的较短时限。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收；未提交或推送 Git。

## 第676阶段 手工发布沿用预检承诺的证据有效期

- 发布包验证和手工组装采用命令配置与预检声明中的较短时限，并将实际时限纳入发布包摘要。下载后对账比较命令配置、预检及发布包，最终门禁读取同一份发布包并采用其中的上限。输出记录实际有效期；缺少字段的历史材料保留兼容，非法声明阻断。
- 790 项相关测试通过，另有一条 Starlette 测试依赖弃用提示。使用带签名的合成预检和 CI 封套，验证配置默认 168 小时仍按预检中的 1 小时要求判断；在同一份证据达到 61 分钟后，手工组装不生成归档，独立对账及最终门禁均按原时限阻断。扩大验证时修正了 PostgreSQL 复核测试夹具，使其区分实际执行时间和证据封套时间。
- 整体回顾：受控工作流外的手工发布也能保留既定客户时限。下一步核对直接执行后置签收校验及运营监控时，是否同样沿用发布包和原对账上限。真实客户 OIDC、远端备份恢复和独立签收尚未验收；未提交或推送 Git。

## 第677阶段 独立后置签收按冻结时限重查原始证据

- 独立签收比较当前命令、发布包和原始对账中的证据有效期，采用最短值，重新检查就绪报告和必需原始证据，并按同一时限检查归档、对账及签名封套。非法的对账时限声明阻断；未声明时限的历史工件仍按其余约束核验。运营看板在独立签收区显示实际采用的时限，与面板顶部配置值区分。
- 344 项相关后端测试、355 项前端测试以及类型检查通过。合成签名回归覆盖发布包或对账将时限收紧至 1 小时，而本地仍配置 168 小时的场景；证据满 60 分钟通过，第 61 分钟时，独立签收和运营投影同时阻断，归档与签收文件本身仍有效。
- 整体回顾：完成从预检、组装、对账到签收的时效复验，下一步回到试点可用性，检查实施人员能否用现有本地验收入口跑完并定位客户交付阻断项。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收；未提交或推送 Git。

## 第678阶段 实跑本机试点验收，修复只读数据库预检

- 使用 PostgreSQL 17 专属集群完成完整本机验收：178 项业务、恢复及迁移测试，750 个子检查，9 项客户备份适配器本机专项均通过；业务、恢复、迁移三库结构差异均为 0，确认本次集群停止。原件保存在 `/private/tmp/fk678-143942/summary.json` 及同目录；源码检查仍为 `postgres_execution_source_not_clean`，未生成客户证据或发布授权。
- 原本机预检被客户证据门禁拦在数据库探针之前，实跑记录为 `database_probe=not_run`。修复后复用只读查询与身份校验，仅对当前用户的私有 PostgreSQL socket 执行；连接目标受环境变量影响时在探针前阻断。用同一隔离库复验：库名、schema、角色与迁移头通过，本机报告仍显示客户 OIDC、摄取及发布就绪未执行；关闭该库后再跑报告明确指出 `database_probe` 阻断。354 项相关回归通过。
- 整体回顾：实施人员现在能区分数据库自身故障和客户材料待补，正式客户预检仍须先通过离线材料门禁。下一步把本机验收结果和客户待补项映射到实施交接入口，减少手工查阅多份报告。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收；未提交或推送 Git。

## 第679阶段 本机验收和客户待办汇总为实施简报

- 增加离线 Markdown 简报命令，从本机 PostgreSQL 验收摘要与只读预检报告提取有限状态、计数和下一步。校验报告类型、范围及内容摘要；拒绝覆盖旧输出，不复制路径、原始诊断或私密字段。客户清单按试点／生产区分备份要求，列出责任方及下一步，不自动填写客户验收。
- 使用第678阶段实际保留的本机报告生成试点和生产两份简报。其中试点显示 178 项测试与 9 项本机备份专项通过、只读探针通过；生产简报使用集群停止后的报告，明确显示本机探针失败，远端备份仍待客户验收。99 项相关测试通过。
- 整体回顾：实施人员可用一页简报安排下一步，并继续沿用运营监控与受控发布流程核对客户原件。真实客户 OIDC、远端备份和独立签收仍待受控验收；未提交或推送 Git。

## 第680阶段 平台交接清单补齐本批预检和签收提示

- 在运营监控「准备客户接入材料」及同一 Markdown 导出中增加交付复核提示。仅在目标、批次与当前报告匹配时显示预检与后置签收提示；区分未通过、仅材料绑定与受信签名，并显示签收采用的证据有效期。客户留档仍由实施人员依据受控原件逐项填写。
- 356 项前端测试及类型检查通过。新回归覆盖同批签收阻断和实际时限、跨目标或批次不引用、原始诊断不导出。
- 整体回顾：离线简报帮助准备实施，平台清单帮助从受控报告跟踪当前交付，二者均不替代客户验收和独立批准。真实客户 OIDC、远端备份恢复与独立签收仍待受控验收；未提交或推送 Git。

## 第681阶段 实施简报增加 Runner 静态排障分工

- 实施简报可选读取 `--check-config` 的 JSON 输出，将阻断按配置与执行范围、签名信任、OIDC 与工作区、备份恢复及其他配置分类；报告只展示计数和负责方，不复制键值或原始原因。不接收已执行适配器或外部检查的结果，不据此确认当前目标或批次。
- 用清除客户配置后的本机进程执行仓库模板，按预期退出 2；实际诊断共 13 项阻断（5、3、4、1），转成简报并与本机 PostgreSQL 资料同页呈现。未执行客户适配器。145 项相关测试通过。
- 整体回顾：首次接入的阻断现在可直接分派，正式试点仍须在客户批准环境重新静态检查、执行真实 OIDC 和远端恢复，并取得独立签收。未提交或推送 Git。

## 第682阶段 Runner 静态检查提前提示备份执行授权

- 客户证据 CI 在 `mode=check` 下，如果配置包含备份而未提供工作流 `authorize_backup`，会将其列为执行前待确认项，并提示先确认独立空恢复目标和批准窗口。内置与自定义适配器均适用；适配器自己的授权检查仍独立保留。静态检查不上传证据；实际执行未授权仍会阻断。
- 295 项相关测试通过，覆盖试点和生产、有无工作流授权选项、未授权执行不启动适配器且无法上传。未运行远程客户工作流。
- 整体回顾：实施人员可在首轮离线检查时发现执行授权缺口，避免进到执行窗口后才发现遗漏。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收；未提交或推送 Git。

## 本机网页巡检（第682阶段后）

- 用户要求打开网页看整体效果。复用项目本机 5193 前端和 8193 API，浏览器打开首页；经同源代理验证 API 健康。以客户经理和模型管理员在 1440×1000 桌面视口查看风险总览、授信审批、指标配置、模型实验室、决策规则和接入沙箱；主页面无横向溢出，巡检未发起业务写入。
- 演示库显示 201 项可用指标、25 条规则、4 个规则集、3 条决策管线及 7 个模型模板。指标配置的生效评分卡显示为 0。建议用受控演示数据补齐一张已通过独立复核的评分卡，再串联模型、规则命中以及授信审批，便于客户理解从配置到决策的完整流程。
- 本次为本机 DEV / SQLite 界面巡检。真实客户 OIDC、远端备份恢复及独立签收仍待受控验收；第683阶段仍待实施。未提交或推送 Git。

## 第683阶段 实施简报区分静态阻断和备份执行授权

- 实施简报的 `--runner-check` 兼容本机 Runner 原始诊断及 Customer Evidence 工作流的 `mode=check` JSON。核对内外层状态和安全标志，拒绝执行报告；只以固定说明列出已知的工作流备份授权、恢复目标与本次执行授权待确认项。待办不计入静态阻断，且没有待办不代表已授权。
- 235 项相关测试通过。CI 回归以测试配置实际生成试点及生产的静态诊断，并验证简报在有无工作流开关时的投影；没有运行远程工作流。另用此前的本机 PostgreSQL 摘要、只读预检及原始 Runner 诊断重新生成简报，仍显示 178 项测试通过、9 项本机备份专项通过及 13 项静态阻断；这些是已有本机结果，没有重跑客户依赖。
- 整体回顾：交付人员可从同一简报分派配置整改和执行前审批，不会因静态配置通过而把恢复视为获批。下一步应减少受控检查到交付复核之间的人工材料转录，并保留目标、批次及验收边界。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收；未提交或推送 Git。

## 第684阶段 工作流运行摘要直接提供试点排障分工

- 客户证据工作流的静态检查在运行摘要中直接显示与实施简报一致的阻断分类、建议负责方和备份授权待办。成功和阻断的静态配置诊断都可显示；执行模式仍显示自身诊断。项目工单可链接原运行，目标、租户和批次仍按受控配置及批准记录核对。
- 217 项相关测试通过。测试覆盖静态检查失败时摘要仍同时显示阻断和授权提醒、执行阻断不显示静态视图，以及 `safe_for_upload=false` 保持不变。在清除客户配置和凭据的本机环境运行同一 CLI，按预期退出 1，摘要列出 4 项配置和签名信任阻断；没有触发远程运行。
- 整体回顾：交付团队可在运行页面直接分派工作，少一次日志到工单的人工转录；没有新增证据上传入口、放宽发布门禁或变更真实执行授权。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收，继续以本机业务闭环和隔离依赖验证推进。未提交或推送 Git。

## 第685阶段 隔离试点演示加入经双人复核的供应商评分卡

- 开发演示初始化通过现有业务 API 发布 `DEMO-SUPPLIER-SCORECARD` v1，模型管理员建卡和提交，风控经理独立批准。固定交付达成率、应收逾期率及注册年限三个指标的版本，配置连续分箱、缺失分和 45/35/20 权重。用已发布配置试算两笔合成样本，分别为 900 和 446.67 分。重复初始化沿用同一评分卡，不增加版本；保留原黄金路径和授信申请。
- 指标配置的发布资产页区分创建人和独立复核人，并可展开固定指标版本、实际边界、分箱分值和权重。在新的隔离 SQLite 上以真实 Chromium 查看并展开评分卡，未发现该路径的页面异常或 API 错误；临时服务已停止。15 项相关后端测试及前端类型检查通过。
- 整体回顾：填补本机演示有指标、无生效评分卡的缺口。此次只发布评分卡资产，未绑定模型或改写评级与授信结果。下一步沿现有开发验证、模型对比和审批门禁验证完整链路；客户 OIDC、远端备份恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第686阶段 本机演示接通评分卡候选与逐笔双模型回放

- 隔离演示初始化使用现有 API 创建候选草稿和三笔无标签合成样本的固定快照，用同一管线 `PIPELINE-GENERAL` v1 回放现行模型与评分卡候选。重复初始化沿用同一份证据，不发布候选、不改动生效模型。无标签、评分分布和评级及准入差异超阈值均保留为门禁阻断。
- 比较证据新增实际命中分箱和权重、决策建议额度与账期。决策规则页可查看逐笔对比；实际合成样本中一笔从 BB／人工复核变为 D／禁入，候选评分卡 446.67 分，建议额度和账期为 0。两笔样本的候选分数和分箱与评分卡试算一致。
- 25 项相关后端测试、2 项子测试及前端类型检查通过。用新隔离 SQLite 和 Chromium 实际查看该样本的分箱、准入差异、额度和账期，临时服务已停止。
- 整体回顾：客户可以现场追溯配置与决策差异，合成数据只证明本机链路。下一步将固定样本与审批办理衔接，客户真实标签、OIDC、远端备份恢复及独立签收仍须受控验证。未提交或推送 Git。

## 第687阶段 固定回放样本衔接授信审批与来源核对

- 新的隔离演示库使用双模型回放中「现行模型人工复核、候选模型禁入」的同一供应商。审批只绑定现行模型的存档执行及四项摘要；候选仍在草稿与比较证据中。旧版演示申请已绑定的来源保持不变。
- 授信审批人可在申请内进行只读核对，不需要通用 Decision API 权限。服务按租户、申请、客商及存档关系比较请求、版本、准入和四项摘要，只返回核对状态。测试验证摘要不一致、无权限及其他租户的处理。
- 13 项后端测试、853 项子测试及前端类型检查通过。在隔离 SQLite 和 Chromium 用授信审批人身份实际看到核对通过。合成申请停在最终策略，仍有两个待会签席位，未生成授信台账；建议额度 123456.78 元、账期 15 天是审批环节建议，不是已批准条款。
- 整体回顾：本机可连续讲解评分卡、模型回放、人工复核和授信办理。下一步核对该路径在隔离 PostgreSQL 的表现，并继续区分本机证明与客户受控证据。真实客户 OIDC、远端备份恢复和独立签收仍待验收。未提交或推送 Git。

## 第688阶段 评分卡回放到审批来源纳入 PostgreSQL 必验

- 在真实隔离 PostgreSQL 上用实际 API 重跑已复核评分卡、三笔无标签双模型回放、现行模型人工复核存档、待会签申请及审批人来源核对。重跑保留同一份比较记录和同一笔申请；候选仍是草稿，未发布或授信。此场景已纳入固定发布验收覆盖清单，旧原件缺该场景时明确返回 `postgres_execution_required_scenario_missing`。
- 首次完整运行因前序用例留下合成客商，触发新建演示库的固定数量检查。现将固定数量检查保留在新建演示初始化，验收场景核对租户和固定业务样本。首次失败原件保留；随后用新建集群重跑通过。
- 完整验收 179 项、750 个子检查、9 项备份专项通过，零跳过；业务、恢复、迁移三个库在迁移头 `20261110_0127` 且结构差异为零。另有 103 项本机验收入口及报告校验测试通过。摘要和原始报告 SHA-256 已核对，新增场景的 setup/call/teardown 均通过。原件位于 `/private/tmp/fk688.OJCrR0/pg/`；已确认集群停止。
- 整体回顾：将前一阶段的演示体验升级为持续可复验的数据库验收场景。此轮是本机合成数据验收，源码未提交，发布上下文仍显示 `postgres_execution_source_not_clean`。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第689阶段 实施简报区分本机历史通过与当前场景覆盖

- 实施简报先校验本机摘要，再读取同目录原始逐项执行报告（分开保存时可用 `--local-execution`）。原件字节哈希、执行上下文和计数须与摘要相符，随后复用 PostgreSQL 发布验收现有的逐项检查。没有匹配原件时只报告摘要记录及「覆盖待核验」；历史原件缺少当前必验场景时明确提示重跑。
- 199 项相关测试通过。用第688阶段本机验收原件实际生成简报，显示 179 项并确认当前范围；用第678阶段原件显示历史报告缺少场景；单独用第688阶段摘要显示覆盖待核验。简报保存在 `/private/tmp/fk689.3uUaAJ/`，未修改原件，未重跑数据库或客户工作流。
- 整体回顾：交付人可在接入前发现历史覆盖缺口，客户验收和发布门禁仍由受控证据流程判断。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

### 本机界面巡览（第689阶段后）

- 从默认浏览器打开 `http://127.0.0.1:5193/`，用 Chromium 检查风险总览、指标配置与评分卡设计、决策规则。当前演示库显示 201 个可用指标、25 条规则、4 个规则集、3 条决策管线，指标页显示 0 张生效评分卡；此前隔离验收的评分卡资产不在当前演示库。
- 只读浏览器冒烟通过：客商中心、贷后管理、路演三种准入结果、固定证据回放、建议额度和账期、无标签降级说明及资料包下载。运行期间未发现页面运行时错误、API 错误或写入请求。
- 路演前优先准备一张可直接打开、试算和解释的演示评分卡，并检查投屏时辅助说明的可读性；与客户受控证据摄取和发布门禁并行保留为试点可用性事项。此次巡览只验证本机演示，没有改动业务数据或发布状态，未提交或推送 Git。

## 第690阶段 客户证据摄取失败的补件交接

- 实施简报可选读取摄取生成的 `intake-manifest.json`，先核对清单摘要、固定材料项及状态一致性，再复用摄取的脱敏诊断。缺失、无效、范围不适用及额外目录输入按负责方显示；普通试点备份可选，严格试点及生产须补齐。报告不输出范围值、路径、原始错误或凭据。
- 四个范围参数（租户、批次、执行编号、提交）一起与清单比对；目标或范围不符时不列补件，无完整范围或超过 7 天只作历史排查。摘要及范围一致只说明清单自身记录，未签收、未验证可信来源、签名或封套，且没有恢复与发布授权。
- 345 项相关测试通过，覆盖实施简报、摄取、Runner、CI 和接收器；另外用实际本机 CLI 摄取带额外文件的合成目录，退出 1，仅产出诊断清单、没有任何证据封套。根据匹配范围生成的简报把 OIDC 和同源工作区列为必需、备份列为试点可选、额外输入列为阻断。私有输出在 `/private/tmp/fk690.lu4NE3/`。实施地图已更新。
- 整体回顾：接入团队可以将失败结果直接用于分派补件，减少接收和发布之间的手工转述；门禁仍走已验证来源和独立复核。真实客户 OIDC、远端备份恢复和独立签收仍待受控材料；路演隔离环境的评分卡准备也待处理。未触发远程执行，未提交或推送 Git。

## 第691阶段 已发布评分卡试算与合成路演验收

- 已发布资产新增「试算此版本」。可填已加工的指标值、选择枚举或布尔值，也可显式指定缺失。同一指标的不同绑定版本分别按固定顺序输入。服务端验证资产配置摘要，复用运行时分箱与计分，返回实际值、命中分箱、归一化权重、原分贡献和总分。试算只读取评分卡资产，评分卡和审批继续按原治理流程办理。
- 用全新隔离 SQLite 演示库启动真实 API 和前端。Chromium 实跑稳健供应商 900 分、关注供应商 446.67 分，核对交付达成率 45% 权重、实际分箱及双模型回放中的同一得分。再切换授信审批人，在待会签申请中核对现行模型存档与冻结引用一致。预览在本机 5194 端口，截图和初始化结果在 `/private/tmp/fk691.NHEH63/`。
- 22 项测试、27 项子检查和前端类型检查通过，覆盖分箱边界、显式缺失、错误类型和固定版本摘要。整体回顾：试点可从指标配置追溯到候选回放与现行决策审批。客户 OIDC、远端恢复和独立签收仍需受控验收。本轮未提交或推送 Git。

## 第692阶段 固化评分卡到审批来源的浏览器验收

- 新增 `scripts/smoke_local_scorecard_journey.cjs`。它读取隔离演示库的初始化报告，核对实际运行的环境、评分卡版本摘要、固定回放摘要及待会签申请，再通过浏览器跑完两笔试算、候选回放和审批来源核对。
- 两笔分数及分箱与候选回放逐项一致。关注供应商在现行模型中进入人工复核，在候选模型中禁入。无标签回放门禁仍阻断。审批人核对现行模型的四项摘要通过，申请行版本和待会签数保持一致，授信台账中没有该申请。
- 在本机 5194 端口用实际 API 和 Chromium 验证。四项新检查通过，替换初始化摘要后在预检阶段退出 1。原有八项页面只读检查通过。报告保存在 `/private/tmp/fk692.mrbiwu/`。README、浏览器验收手册及客户试点实施地图已补充调用方式。
- 整体回顾：演示验收可以重跑并绑定同批次的评分卡、回放和审批来源。客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第693阶段 发布门禁提示重新采集过期的客户摄取证据

- 工件接收器、就绪检查和预检复用摄取校验的 `intake_evidence_expired` 原因。只有符合已指定身份范围的清单才产生过期诊断。封套还须通过其余校验。发布门禁及预检投影按目标与批次显示原因，运营监控和交接导出提示在受控环境重新取得证据，再摄取和生成报告。
- 工件摄取、接收、预检、就绪及运营投影回归通过 380 项。另有 2 项端到端诊断测试，分别从过期清单和过期封套生成就绪及预检，核对同批提示、错租户和错批次处理。前端相关 30 项测试和类型检查通过。测试输入均为本机合成材料。
- 整体回顾。客户试点从报告就绪检查即可定位摄取时效问题，补救路径与受控接收一致。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。

## 第694阶段 就绪报告保留原始证据时限

- 就绪报告记录采用的有效期与已验证摄取清单的原始生成时间。预检、组包、对账、后置签收及门禁采用适用时限中的最短值。已声明时限的新报告缺少有效摄取时间时阻断。旧报告沿用既有校验路径。
- 473 项后端测试、30 项前端测试和类型检查通过。覆盖较严时限优先、等于时限、超时一秒、OIDC 封套过期、时间缺失及非法配置。运营交接导出会提示重新采集，并取消对已过期摄取清单的可用引用。
- 整体回顾。证据时效随发布链条传递，更新报告日期不会延长原证据有效期。本次验证使用本机合成输入。真实客户 OIDC、远端恢复及独立签收仍待受控验收。

## 第695阶段 预检报告复验执行较短有效期

- 客户预检报告在后续读取时，按报告声明的时限和当前配置中的较短值复验。过期后，运营监控的预检核验提示重新执行客户预检。旧报告未声明时沿用当前配置。
- 350 项相关后端测试通过。新增验证同时覆盖报告时限较短和当前配置较短的情形，确认恰好到期边界仍可核验，超出一秒则拒绝，并在运营投影显示原因。
- 整体回顾。本轮补齐了就绪报告与独立预检报告在有效期上的一致性。实际客户 OIDC、远端备份恢复和独立签收仍待受控验收。

## 第696阶段 在固定工件接收结果中显示验收材料

- 固定来源接收通过后，接收摘要及工作流页面列出本次通过摄取校验的材料类别，并显示执行摘要是否随工件提供并与本次摄取匹配。执行摘要核验复用原有的目标、租户、批次、提交、执行编号、清单摘要及适配器集合检查。
- 251 项接收器、客户 Runner 和来源 CI 测试通过。覆盖附执行摘要、未附摘要、范围漂移和失败状态。测试在本机通过替身验证接收流程，实际客户 OIDC、远端备份恢复和独立签收仍待受控验收。
- 本阶段将固定来源接收结果用于客户交接，独立复核继续在后续发布流程核验。

## 第697阶段 客户证据执行中断后的交接

- 受控工作流在上传阻断时显示 OIDC、同源工作区和备份恢复的实际适配器状态。摄取失败时提示先核对已有原件及签名配置。备份适配器失败时提示核对恢复进程和原目标状态，并在再次执行前确认空目标和授权。
- 252 项来源 CI、Runner 和工件接收测试通过。本机用合成适配器覆盖 OIDC 失败后后续未运行、备份失败后人工核对、适配器完成但摄取失败，以及摘要字段脱敏。三类阻断均未生成可供上传的证据目录。
- 整体回顾。本轮补齐了客户受控执行失败与交付接收之间的状态说明。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。

## 第698阶段 独立复核交接提供处置指引

- 交接命令及工作流摘要为文件摘要不匹配、批次不一致、预检未就绪及摄取校验失败提供固定处置指引。工作流摘要只写处置提示。独立复核人员可据此确定应重新下载原包、核对来源，还是重新执行预检。
- 254 项本机测试通过，覆盖交接、工件接收、组包和对账。命令实测覆盖正确交接摘要通过和错误摘要阻断，核对工作流摘要仅显示固定指引。
- 本轮改进交付到独立复核的衔接。客户 OIDC、远端备份恢复和独立签收仍待受控验收。

### 本机预览复核

- 按用户要求打开本机 5194 演示首页。Chromium 使用实际同源 API，通过 8 项只读浏览器检查，覆盖客商、贷后、制造业场景三种准入结果、建议额度与账期、双模型回放和试点资料包。错误响应、页面异常、被拦截请求均为 0。
- 另行复跑已发布评分卡试算。两笔合成样本分别为 900 分和 446.67 分，并核对候选回放及审批冻结来源。首页在 1440 和 390 像素视口均无水平溢出。
- 当前预览可用于演示评分、规则和授信审批的业务链路。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收，第 699 阶段的逐项证据绑定仍在开发。

## 第699阶段 逐项绑定就绪检查使用的客户证据封套

- 新生成的就绪报告记录实际解析的 OIDC、同源工作区和备份恢复封套的规范 JSON SHA-256。与当前已校验摄取清单的已接受条目逐项核对。预检在启动在线探针前检查，独立复核交接、发布包验证和对账分别复核。发布门禁提供重新生成报告的指引。
- 保留无逐项摘要的历史报告兼容路径。试点未提供可选备份时，逐项绑定本身不会要求补交备份。若就绪报告将备份标为通过，则须来自本次摄取接受的封套。
- 423 项本机回归通过，前端生产构建与文档差异检查通过。新增用例使用同租户、同批次的另一份有效签名 OIDC 封套，验证就绪门禁在摘要不一致时阻断。对三类封套分别验证预检不执行在线探针、交接不发布目录、发布包验证失败。
- 整体回顾。本阶段确保从客户摄取、就绪检查到独立复核与交付使用同一份材料。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。

## 第700阶段 最终发布和签收复核客户证据绑定

- 发布包消费端直接核对就绪报告与发布包声明的摄取清单摘要和逐项封套摘要，适用于归档、发布门禁和独立对账。后置签收进一步要求对账报告已匹配本次摄取清单。历史无逐项摘要的报告保留旧核验路径。
- 346 项本机发布、归档、交接、接收、对账和签收回归通过。新增签名回归覆盖一致材料通过、发布包封套摘要不同、签收所引用的对账缺少摄取清单；后两种即使外层摘要与测试签名都有效仍拒绝。
- 整体回顾。客户证据来源一致性现已从就绪检查延伸到最终签收。本机测试签名不构成客户签收；真实客户 OIDC、远端恢复及独立签收仍待受控执行。未提交或推送 Git。

## 第701阶段 在运营监控和实施留档中区分签收阻断原因

- 签收复核从最终校验返回固定诊断码，区分发布包与就绪报告客户证据不一致，以及对账未确认本次摄取清单。运营监控和同目标同批次实施留档给出不同处理建议；未知原因显示通用说明，不回显原始错误和客户材料。
- 228 项本机后端与发布链路回归、40 项前端测试、前端生产构建均通过。用本机签名样本验证正确材料、两类阻断和运营响应；前端验证固定文案、未知原因不回显、留档不跨目标展示。
- 整体回顾。本阶段把第700阶段的门禁结果传到实施人员的页面和留档，减少因错误定位不清而重跑无关步骤。真实客户 OIDC、远端备份恢复、独立签收仍待受控验收。未提交或推送 Git。

## 第702阶段 对齐最终签收实际采用的证据有效期

- 独立签收命令、运营监控和正式发布门禁共用同一套时限计算：取交付配置、就绪报告、发布包和原始对账的最短有效期。正式门禁和双来源交付复验摘要单列签收时限，避免将常规门禁窗口误认为签收窗口。
- 230 项本机签收、发布门禁、双来源交付、运营与 CLI 链路回归通过。覆盖仅就绪报告声明较短窗口、仅对账声明较短窗口、到期边界及其后阻断，以及双来源交付摘要报告的时限。存在一项既有 Starlette 测试客户端弃用提示。
- 整体回顾。当前改进提高了证据发布与最终签收的可核对性。真实客户 OIDC、远端备份恢复和独立签收仍待受控环境验收。未提交或推送 Git。

## 第703阶段 核对生产签收的实际摄取执行

- 对带逐项封套绑定的生产就绪报告，独立签收要求严格摄取检查通过。发布门禁、归档和签收共用发布包核验，要求发布包明确记录格式有效的摄取执行编号；即使同一编号已出现在 Runner 字段，仍不能替代摄取绑定。运营监控和同批实施留档给出固定处理指引。历史无逐项绑定报告保留原有兼容路径。
- 294 项本机后端与交付链测试、41 项前端测试通过。新用例使用本机生产交付夹具验证正向签收，再用同号 Runner 替代摄取执行字段并重算各层摘要，依然明确阻断。双来源的正常生产签收回归继续通过。
- 整体回顾。当前阶段对齐了生产交付和独立签收的证据要求。真实客户 OIDC、远端备份恢复和独立签收仍需受控环境验收。未提交或推送 Git。

## 第704阶段 必需签收未满足时阻断运营发布链

- 运营监控区分当前技术门禁与整体发布链。配置必需签收或受信签名后，材料缺失、核验失败都会阻断整体链路，无效策略同样阻断。页面建议暂停启用并补齐签收材料。可选签收保持独立展示。准备验收的失败确认范围不因后置签收而改变。
- 236 项本机后端回归、41 项相关前端测试通过。覆盖技术门禁与预检均通过但最终签收缺失、不可读或策略无效，以及可选签收不阻断；同时确认状态不会泄露输入文件内容或无效策略原值。
- 整体回顾。本阶段让实施和运营人员看到客户试点的实际交付阻断状态。真实客户 OIDC、远端备份恢复和独立签收仍待受控环境验收。未提交或推送 Git。

## 第705阶段 在执行前统一检查全部客户证据适配器

- 直接执行客户 Runner 和受控 CI 的实际执行路径复用离线适配器检查。任一已配置适配器缺少必需工具、参数或凭据时，在创建输出目录和启动第一个适配器前停止；诊断只返回固定检查项，不回显客户路径和凭据。通过静态检查后发生的实际启动或运行失败仍按既有方式记录。
- 348 项本机 Runner、来源 CI、OIDC 和 PostgreSQL 备份配置回归全部通过，包括显式开启的本机浏览器依赖文件检查。新增 CLI 测试覆盖工作区凭据缺失与后续备份程序缺失，验证无适配器执行、无外部检查、无输出目录；未连接客户环境。
- 整体回顾。本阶段减少真实依赖验收中因后续适配器缺件导致的重复运行。真实客户 OIDC、远端备份恢复和独立签收仍待受控环境验收。未提交或推送 Git。

## 第706阶段 固定备份适配器实际使用的已核验配置

- 内置备份执行前要求当前 execution_id 的明确授权；缺失时，整批在第一个适配器启动前停止。离线检查仍可在无授权时说明待确认项。
- Runner 将同一次预检成功读取的备份配置字节保存在内存，仅在启动备份时写入权限为 0600 的临时副本。OIDC 和工作区适配器不接收备份配置路径；临时副本不进入交付目录。
- 287 项本机 Runner、备份配置、工作流回归通过。新增测试验证未授权不启动适配器，以及在 OIDC 执行期间改写来源文件后，备份适配器仍接收已核验字节并在运行结束后清理副本。该测试拦截真实备份命令，未连接客户数据库。
- 整体回顾。本阶段对齐受控 CI 与直接执行在备份授权和配置交接上的行为。真实客户 OIDC、远端备份恢复与独立签收仍待受控环境验收。未提交或推送 Git。

## 第707阶段 固定 OIDC 浏览器执行的已核验配置

- 内置浏览器适配器的 UTF-8 配置每次只读取一次。预检、与内置工作区的同源核对及实际执行使用同一份内容；工作区适配器为自定义入口时也一样。仅浏览器适配器收到权限为 0600 的临时配置路径，副本在运行结束后清理，不进入交付目录。
- 368 项本机 OIDC、备份、Runner 和受控 CI 回归通过。新增用例在唯一一次读取后立即改写原文件，分别核对内置及自定义工作区两种场景：预检继续使用原快照，浏览器入口接收原字节，工作区不接收配置路径。本机依赖文件检查通过，新增快照用例未登录客户 OIDC。
- 整体回顾。OIDC 和备份现在都执行本次预检认可的配置；真实客户 OIDC、远端备份恢复与独立签收仍待受控环境验收。未提交或推送 Git。

## 第708阶段 限制客户证据适配器收到的凭据

- Runner 只把标准工作流的 OIDC、工作区和备份凭据分别传给所属适配器。按内置 OIDC 和备份配置声明的自定义凭据引用也按用途分配；若两类配置复用同一个凭据变量，实际执行前阻断。签名私钥与 GitHub 令牌不传给任何适配器。
- 226 项本机 Runner、CI、OIDC 和备份回归通过；增加动态凭据引用和跨用途阻断断言后的 5 项定向复验通过。覆盖实际合成子进程的环境边界、原始配置临时副本清理和凭据不进入诊断。未连接客户环境。
- 整体回顾。本阶段缩小真实依赖验收时标准凭据的暴露范围。自定义的其他环境变量仍依赖客户受控任务隔离。真实客户 OIDC、远端备份恢复和独立签收仍待受控环境验收。未提交或推送 Git。

## 第709阶段 预检识别跨适配器凭据和执行上下文冲突

- 离线检查与实际执行共用凭据归属检查。发现跨适配器复用变量，或把 Runner 执行编号、部署身份、工作流令牌等保留字段当作凭据时，在启动适配器前阻断。运行时直接使用本轮检查得出的凭据分配，不重新解析备份配置。
- 308 项本机 OIDC、备份、Runner 与 CI 回归通过。新增场景确认预检和直接执行对跨适配器引用及冒用执行编号采取相同判断，且未创建输出目录、未启动适配器、未回显环境变量值。
- 整体回顾。本阶段让客户能在静态检查时修正会阻断实际验收的配置。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第710阶段 将实际适配器配置与上传材料绑定

- Runner 摘要记录内置 OIDC 和 PostgreSQL 备份实际交给适配器的配置字节 SHA-256，不记录配置正文、绝对路径或凭据。来源 CI 在允许上传前逐项与当前批准提交中的配置文件比对。接收和后续交接核验新字段的格式及类别；历史未记录该字段的材料仍按既有合同读取。
- 307 项本机 Runner、CI、OIDC、备份及独立复核回归通过。新增测试覆盖正常摘要允许上传，以及在重算摘要自哈希后仍拒绝缺少或不一致的 OIDC 配置摘要；另核对备份摘要与实际临时副本字节一致。测试使用合成适配器材料。
- 整体回顾。本阶段使批准配置、验收执行和来源工件之间可对账。真实客户 OIDC、远端备份恢复和独立签收仍需在受控环境验收。未提交或推送 Git。

### 第710阶段后 本机页面巡检

- 在当前工作区的本地开发站打开首页，浏览器确认风险总览、指标配置与评分卡设计、模型实验室、决策规则（含统一发布包）、运营监控和授信审批均能显示。桌面首屏与窄屏首页已抽查，390 像素视口未出现整页横向溢出。
- 本机只读浏览器验收通过：客商／贷后页面、路演准入／复核／禁入、固定样本证据可复现、无标签对比降级、试点资料包与下载摘要校验。该脚本未报告 API 或页面错误，无写入或外部请求。
- 整体回顾。建议把客户路演入口和日常工作台分开，路演从“选企业、看评级与额度账期、看规则依据和证据”开始。此轮仅为本机开发演示（SQLite），不代表客户 OIDC、远端备份恢复或独立签收已验证；第711阶段仍待推进。未提交或推送 Git。

## 第711阶段 接收方独立核对客户适配器配置摘要

- 固定 GitHub 工件接收可分别使用独立批准的 OIDC、备份配置原始字节 SHA-256。期望值格式有误时不访问来源，已指定摘要缺失或不一致时不发布目录；兼容未设置期望值的旧工件。接收 JSON 明确区分来源报告的摘要与已匹配独立批准值的类别，工作流摘要只显示核对状态。
- Platform Quality 在 readiness 接收后固定期望值，最终发布任务对同一工件重验。固定值丢失时停止，有意不选配置期望值时使用空映射。操作方法已写入客户试点发布手册。
- 本机 440 项接收、Runner、来源 CI、工作流配置及客户交接回归通过。另解析 workflow YAML 核实期望值只在 readiness 从仓库变量读取、最终接收只使用固定值；`git diff --check` 通过。测试使用模拟客户工件与本机工具，未运行真实客户工作流。
- 整体回顾。本阶段把来源侧配置绑定延伸到接收端和最终发布任务。后续应评估如何将独立核对状态纳入最终复核材料，并保持自定义适配器和旧工件的差异可见。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第712阶段 将配置核对状态带入独立复核交接

- 复核交接清单和下载复验输出分别列出 OIDC、备份配置的状态：与独立批准值一致、仅来源报告或未提供摘要。固定 GitHub 工件路径把最终接收步骤重新核对过的期望值传入交接；期望值丢失、所需摘要缺失或不一致时阻断。交接摘要同时固定期望值、核对状态和原始执行摘要。下载复验按固定期望重新计算，旧交接包保留读取能力，但不声称记录了配置核对状态。
- 本机 444 项接收、执行、CI、交接、续办及工作流回归通过。覆盖完整交接、旧材料兼容、缺失摘要、配置不一致，以及重算交接哈希后仍拒绝与执行材料不一致的复核状态。工作流 YAML 和参数传递、`git diff --check` 通过。未运行真实客户环境。
- 整体回顾。配置核对现可由复核人直接查看，并由独立交接摘要固定；下一步检查发布续办和最终签收的运营视图是否需要投影这个已复验的状态。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第713阶段 在发布续办和最终交付显示配置核对结果

- 续办接收记录和摘要沿用已复验交接中的 OIDC、备份配置核对状态。最终交付重新核验独立固定的交接包，并在读取客户签收前检查两份续办记录与交接状态完全一致。状态遗漏、擅自加入或改写时阻断；历史交接没有字段时不补写推定结果。
- 最终验证 JSON 和 GitHub 工作流摘要显示配置核对结果，页面仅显示状态。212 项本机回归通过，涵盖生产流程模拟中的混合状态、缺失或新增字段、历史交接、签收读取顺序与摘要渲染。`git diff --check` 通过。
- 整体回顾。来源、交接、续办到最终交付现可追踪同一配置核对状态；它不代替真实客户依赖验证或发布批准。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第714阶段 本机真实 PostgreSQL 复验与试点实施简报

- 用 PostgreSQL 17.11 新建专属 Unix socket 集群，在当前工作区实际跑通 179 项业务、并发、恢复和迁移测试、750 个子检查及 9 项本机备份专项，零跳过。业务、恢复、迁移三库均在 `20261110_0127`，结构差异为零。已独立核对摘要、原始执行报告和备份 JUnit 摘要，并用 `pg_ctl status` 确认集群停止。
- 在清除客户配置且保留本机虚拟环境的进程执行 Runner 静态检查：仓库示例有 13 项未满足，未执行任何外部检查。由本次原件重新生成试点和生产实施简报，按负责人列待补项。原件位于 `/private/tmp/fk714.179q8O/run/`，简报位于其上一级目录。
- 整体回顾。本轮重新验证了业务和本机恢复主线，并将最新结果交给试点实施流程。源码仍未满足干净提交要求，试点和生产严格摄取不接受本机恢复结果；实际客户 OIDC、远端恢复和独立签收未执行。未提交或推送 Git。

## 第715阶段 客户接入静态阻断可直接分派

- 实施简报与 Customer Evidence 工作流的静态摘要共用「阻断处理清单」。已知检查按事项、负责方、检查数和下一步汇总，区分客户需提供的地址、账号与信任材料，以及 Runner 安装配置。未知项仍计数，由 Runner 管理员在受控环境查看原始报告；公开清单不复制原始键、路径、凭据或诊断文本。
- 196 项本机简报、Runner 和来源 CI 测试通过；用第714阶段真实本机静态诊断生成两份新简报，核对 13 个阻断完整归入 8 个事项，没有复制原始检查键。输出仅在 `/private/tmp/fk715.DCHIrY/`。未启动客户适配器或远程工作流。
- 整体回顾。本阶段把静态预检结果转为试点实施待办；不影响证据接收或发布门禁。客户材料、实际客户 OIDC、远端恢复与独立签收仍待受控验收。未提交或推送 Git。

## 第716阶段 静态接入简报可核对本批目标与执行范围

- Customer Evidence 工作流仅在配置已通过来源和范围绑定后为静态报告记录范围摘要，绑定目标、租户、发布批次、实际 run/attempt 和获批提交，不写出这些字段的原始值。绑定失败时仍保留原运行诊断，但不签出匹配范围。
- 实施简报可从独立记录传入预期范围。任一项不匹配，或输入为没有范围绑定的历史／本机报告时，不把此报告的待办归入本批；无范围参数仍可作一般静态排查。
- 204 项本机简报、Runner 与 CI 回归通过。另用明确标记为合成的工作流格式运行实际 CLI：匹配尝试展示待办，切换尝试后不展示。差异检查通过。
- 整体回顾。本阶段降低实施人员在不同客户、批次及重试间错用待办的风险；摘要比对不证明来源真实性，不改变客户摄取、发布门禁或审批状态。真实客户 OIDC、远端恢复与独立签收尚待受控验收。未提交或推送 Git。

## 第717阶段 静态预检报告交付给实施简报

- Customer Evidence 的 check 模式把脱敏 JSON 单独保留为 `customer-evidence-static-check`。结构化阻断仍失败，但可下载报告排查。报告只写入新文件，安全检查通过后才允许上传；执行模式及证据上传不复用该标记或文件。
- 文件保留已知检查和授权提醒、未识别阻断数及可用的范围摘要，不带原始动作文字、路径或配置值。实施简报可直接读取并核对范围；产生结构化结果前中止时仍看原运行诊断。
- 207 项本机回归通过；覆盖通过与阻断输出、禁止覆盖、执行模式拒绝以及简报消费。验证了工作流 YAML、shell 语法和 Git 差异；未运行远程工作流。
- 整体回顾。本阶段补齐客户接入静态诊断从 CI 到交接的交付路径。真实客户 OIDC、远端恢复与独立签收仍待受控验收。未提交或推送 Git。

## 第718阶段 试点简报以退出码区分本批报告与排障参考

- 用预期目标、租户、发布批次、运行尝试和提交生成简报时，输入匹配才返回 0 并采用静态待办。错批次、旧尝试、无范围或不可读时返回 1，仍生成带原因的简报供处理。原先的一般排查用法保持兼容；该返回码不代表静态配置本身通过。
- 本机 148 项简报及来源 CI 回归通过。另用明确标注为合成的静态工件执行实际 CLI，核对当前尝试退出 0、旧尝试退出 1、两份简报均可读且只在当前尝试展示待办。差异检查通过。
- 整体回顾。自动分派不再只依赖 Markdown 内容识别错用的报告；不改变客户证据摄取及发布资格。真实客户 OIDC、远端恢复和独立签收尚未执行。未提交或推送 Git。

## 第719阶段 运营页串起客户依赖验收入口

- 「运营监控 → 试点发布证据 → 准备客户接入材料」新增三步指引：在受控工作流做静态检查、下载对应静态报告分派待办、获批后执行真实依赖验收。切换试点和生产时，备份提示分别按约定范围和生产必需显示。页面与 Markdown 导出共用指引，明确正式摄取使用独立的 customer-evidence 工件。
- 前端类型检查与 361 项测试通过。用本机 Chromium 在现有开发站打开运营页，切换两个目标，真实下载生产清单并核对内容；390 像素视口下指引未横向溢出，页面无运行时异常。
- 整体回顾。运营人员看到阻断后可以定位实际工作流和文件，页面不执行客户探针。真实客户 OIDC、远端恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第720阶段 静态预检文件误入摄取时给出补件指引

- 摄取遇到固定名称 `runner-static-check.json` 时，只按文件名归类，不读取该条目；按原门禁阻断整批，仅保存诊断清单。实施简报提示把它移回静态排查，改用获批实际执行的原件。运营页通用提示也区分静态预检与正式摄取。其他未知名称仍不写入输出。
- 292 项本机摄取、简报、CI 与交接测试通过；覆盖混入正常材料、同时存在其他未知文件和悬空软链接。361 项前端测试和类型检查通过，差异检查通过。
- 整体回顾。减少静态检查到正式交付之间的误用，未改变签名、范围或批准条件。真实客户 OIDC、远端恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第721阶段 将静态报告误投原因带到发布门禁和运营页

- 摄取为误投静态预检报告提供专用诊断；发布就绪、客户预检和运营页在已有范围约束内显示明确处理建议。仅对同目标、同批次的拒绝材料报告该原因，不将无效清单误作已接受的客户证据。其他未知输入沿用原有提示。
- 454 项本机后端测试、361 项前端测试及类型检查通过，覆盖同批诊断、跨目标和批次不串用、损坏清单不采用以及错误输入不运行客户探针。差异检查通过。
- 整体回顾。摄取、门禁与运营排障现在能使用同一原因定位误投，证据接收和正式批准条件保持不变。真实客户 OIDC、远端恢复与独立签收仍待受控验收。未提交或推送 Git。

## 第722阶段 运营页本地查看静态预检待办

- 「准备客户接入材料」新增浏览器本地预览。实施人员选择脱敏静态报告并按独立批准记录填写范围；目标、租户、批次、运行尝试及提交匹配后，才显示分类阻断数量、建议负责方和备份授权提醒。切换目标或修改输入会清除旧结果。文件不发送到后端，不进入证据摄取，也不更新发布状态。
- 361 项前端测试及类型检查通过。用 Python 生成合成的工作流格式报告，在本机 Chromium 验证匹配后显示、旧尝试不显示、切换目标清空，未发生写请求或外部请求。差异检查通过。
- 整体回顾。静态排障可直接在运营页查看，命令行简报仍用于留档；范围比对不证明来源真实性。真实客户 OIDC、远端恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第723阶段 在运营清单导出本地核对的静态待办

- 浏览器范围核对成功后，可将静态阻断分类、数量、建议负责方和备份授权提醒附到 Markdown 导出；保留静态预检批次和执行编号，不导出原始报告、租户输入或提交输入。挂载报告有不同批次时只允许预览，不混入导出。更换文件、范围或目标会清除附录。
- 362 项前端测试及类型检查通过。用合成报告在本机 Chromium 实际下载，检查匹配范围、修改范围后不再导出旧待办、无外部或写入请求。差异检查通过。
- 整体回顾。实施人员可在运营页完成查看和留档，本机预览仍不替代受控来源核验或正式摄取。真实客户 OIDC、远端恢复与独立签收仍待受控验收。未提交或推送 Git。

## 第724阶段 保持客户静态预检的分派动作一致

- 运营页的本地预览与 Markdown 导出增加「阻断处理清单」，按待办事项显示负责人、检查数和下一步，区分 OIDC 验收账号、浏览器环境、同源工作区地址和凭据、备份配置等待办。浏览器和命令行简报共用仓库内固定动作目录；未映射的阻断只计数，并指向受控运行原件，不复制诊断字段或自由文本。预览仍要求范围匹配，导出仍受目标及挂载批次约束。
- 前端类型检查、生产构建和 362 项测试通过，命令行简报及证据 CI 148 项回归通过。Chromium 实际加载合成报告并下载清单，确认已知动作、未知项脱敏、旧尝试拒绝，无写入、外部请求或页面异常。Git 差异检查通过。已更新 API 镜像的文件复制路径；本机没有 Docker 命令，未构建 API 镜像。
- 整体回顾。两条交接路径现在给出一致的整改动作，推进的是客户试点实施，而非放宽门禁。后续仍需受控执行实际客户 OIDC、远端备份恢复和独立签收；本轮没有运行这些外部验收，也未提交或推送 Git。

## 第725阶段 按运行尝试交付静态预检工件

- Customer Evidence 的静态预检原先在同一个 GitHub Actions run 内使用固定工件名。同一 run 重试时，旧工件难以区分，若旧工件仍占用名称也可能冲突。新静态工件名包含 run ID 和 attempt，内部仍为 `runner-static-check.json`。只在本次静态上传成功后，把上传动作返回的工件链接写到本次摘要；没有本次工件时，界面和实施手册引导查看本次日志。正式 `customer-evidence` 工件及其接收门禁保持原样。
- 148 项命令行及证据 CI 测试、362 项前端测试与类型检查通过。本机解析 workflow YAML、检查 shell 语法，并用合成的同一 run 两次 attempt 验证工件名不同、摘要分别引用各次工件 URL。差异检查通过。未触发远程 GitHub 工作流，未验证真实托管工件上传。
- 整体回顾。按尝试标识工件，补齐了此前已有的报告范围核对，使实施人员能先准确取得材料，再判断是否属于本批。静态报告仍仅供排障；真实客户 OIDC、远端备份恢复和独立签收尚待受控验收。未提交或推送 Git。

## 第726阶段 正式客户证据工件与实际验收尝试绑定

- 将受控 execute 模式的正式工件改名为 `customer-evidence-gha-<run_id>-<run_attempt>`，避免同一 GitHub run 重跑时与上次上传争用一个名称。来源 CI 的候选接收请求使用同一命名约定；接收器在联系 GitHub 前拒绝运行编号或尝试次数不匹配的名称，以及静态预检工件。保留历史固定名 `customer-evidence` 的读取能力，仍核对最新及指定尝试、工件 ID、时间、ZIP 摘要和签名清单。更新运营提示、手册和请求模板。
- 327 项本机来源 CI、接收、续办与最终交付回归通过，涵盖合成正式工件接收、旧尝试和静态工件拒绝，以及历史固定名兼容。前端 362 项测试和类型检查通过。工作流 YAML、shell 及两次尝试名称与接收命名约定一致检查通过。`git diff --check` 通过。未触发远程 GitHub 工作流。
- 整体回顾。重试现在能生成独立命名的正式验收工件，接收端仍要求匹配执行和独立核对的证据，发布权限不由工件命名决定。真实客户 OIDC、远端备份恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第727阶段 在接收摘要保留正式工件的来源坐标

- 正式客户证据接收成功后，`reception-summary.json` 与 GitHub 步骤摘要记录匹配签名清单的执行编号、已核对的工件名和 ID，以及取自同一份 GitHub 元数据的工件创建时间（UTC）。步骤摘要不展示 ZIP 摘要或本机路径。工件名属于旧尝试或静态预检、工件 ID 或名称与 GitHub 元数据不符时，失败摘要给出对应的取回指引。
- 327 项本机来源 CI、正式接收、续办与最终交付回归通过。覆盖历史固定名、同次尝试工件、成功摘要的来源和失败摘要不声明来源；`git diff --check` 通过。未运行远程 GitHub 工作流。
- 整体回顾。来源坐标便于交接复核人员定位实际上传，并不改变证据有效期或发布权限。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第728阶段 拒绝在工件创建后才生成的客户证据

- 正式证据接收器以验证来源时取得的同一份 GitHub 工件创建时间为上限，核对摄取清单、已接收签名封套的生成时间，以及存在时的执行摘要完成时间。各项允许落在 GitHub 记录的同一秒内；晚于该秒则阻断且不发布输出目录。原有签名、证据有效期和范围检查照常执行。阻断时提示校对受控 Runner 时钟，再重新采集、签名和上传。
- 395 项本机来源 CI、摄取、接收、续办及最终交付回归通过，覆盖清单、签名封套和执行摘要各自发生时间倒置、同秒精度、以及正常历史工件。核对的是合成工件和元数据，未触发远程 GitHub 工作流。`git diff --check` 通过。
- 整体回顾。本阶段把前一阶段用于追溯的创建时间变成正式证据的一致性门禁；只证明所记录时间不矛盾，不证明客户验收已执行。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第729阶段 核对冻结交接、独立复核与客户验收的顺序

- Customer Release Resume 从验证工件来源时取得的 GitHub 元数据核对时间：冻结预检须在交接工件创建秒结束前生成；复核回执须在交接工件创建秒起至复核工件创建秒结束前形成。若回执绑定复核包中新提交的客户验收，验收时间不得晚于复核时间。失败会给出相应处置指引，不发布续办输出，也不运行数据库、OIDC 或运行身份探针。
- 312 项本机正式接收、交接、续办和最终交付回归通过，覆盖四种倒置及正常续办，并确认时间不符时未执行探针。使用合成来源元数据，未运行 GitHub 工作流。`git diff --check` 通过。
- 整体回顾。正式证据的时间一致性校验延伸到了独立复核；仍需核验受控来源和实际人工作出的决定。真实客户 OIDC、远端备份恢复和独立签收尚未取得证据。未提交或推送 Git。

## 第730阶段 最终交付复验承接独立复核的时间门禁

- 续办接收记录保留从已验证 GitHub 来源取得的交接和复核工件创建时间，续办摘要标明已保存。最终交付在读取签收前，用固定续办包中的记录、原预检、复核回执和包内验收重新核对时间顺序，并要求复核工件不晚于续办工件的创建秒。记录缺失或矛盾时阻断；两个字段均未记录的历史包明确标为未记录。
- 317 项本机正式接收、交接、续办和最终交付回归通过，覆盖当前包、历史包、缺项及时间倒置，并确认错误时未读取签收来源。`git diff --check` 通过。复验使用固定续办工件内的已记录时间，不重新访问交接、复核来源。本轮未触发远程流程。
- 整体回顾。复核时间校验现在能随续办工件进入最终复验，记录与复验结论都不等同于真实客户批准。真实客户 OIDC、远端备份恢复及独立签收尚待受控验收。未提交或推送 Git。

## 第731阶段 统一后置签收与对账的时间精度

- 最终签收接收摘要保存已核对的验收时间、封套签名时间与 GitHub 工件创建时间。最终交付从同一次接收的摘要读取前两者。比较 GitHub 创建时间时按秒计算，允许同秒内的亚秒差异；原始对账必须在归档后且不晚于续办工件创建秒，签收和签名不得早于续办工件创建秒，签名不能晚于签收工件创建秒。验收与签名之间仍按记录的实际精度比较。
- 187 项本机续办、最终签收和最终交付回归通过。使用带真实测试签名的合成包验证同秒亚秒差异，以及跨秒倒置仍受阻断。`git diff --check` 通过。未运行远程工作流。
- 整体回顾。本阶段降低了 GitHub 时间精度导致合法交付被误拒的概率，同时保留证据时间顺序门禁。真实客户 OIDC、远端备份恢复与独立签收仍待受控验收。未提交或推送 Git。

## 第732阶段 运营页可按目标下载客户 Runner 起草配置

- 「准备客户接入材料」提供试点、含备份试点及生产三种 JSON。模板包含内置 OIDC 和同源工作区入口；备份按试点约定选择、生产总是包含。设置 GitHub 工作流支持的提交与执行标记，保留客户及部署信息占位符，不读取会话、挂载报告或凭据。界面和实施手册说明配套配置、受控密钥注入和离线预检。
- 前端 362 项测试、类型检查和生产构建通过。在本机 Chromium 实际下载三种文件，确认未触发写入或外部请求；原始占位文件未通过审批范围比对，填入合成限定值后，三种文件通过实际 CI 范围绑定和 Runner 配置合同验证，且适配器识别符合预期。未运行适配器或远程工作流。`git diff --check` 通过。
- 整体回顾。本阶段回到客户试点准备，减少从通用 CLI 示例改写工作流配置的步骤。起草文件不代表配置检查、备份授权或验收通过。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第733阶段 在运营页交付配套 OIDC 与备份配置模板

- Runner 起草入口同时提供 OIDC 浏览器配置和 PostgreSQL 备份恢复配置。使用仓库手册中的同一份 JSON，避免界面和手册模板错版；试点仅在选中备份时显示备份文件，生产始终显示。下载区标明三个工作流路径变量、配套文件的填写重点、凭据注入方式及独立恢复授权。
- 362 项前端测试、类型检查和生产构建通过。Chromium 实际下载后逐项比较两类文件与仓库模板，验证试点选择、生产显示与切回试点清空；下载动作未发出请求。已更新前端镜像的模板复制路径；本机无 Docker，未重新构建镜像。`git diff --check` 通过。
- 整体回顾。本阶段补齐内置适配器的配置材料，减少试点实施时查找和转写。未运行远程工作流或实际客户依赖；真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第734阶段 在浏览器核对客户接入配置草稿

- 「准备客户接入材料」新增本地核对。选择 Runner 主配置及内置适配器的配套 JSON 后，可检查试点/生产与备份范围、工作流及部署声明、OIDC 的租户和角色分配、备份迁移版本和超时。自定义适配器提示回受控 Runner 核验；文件不上传或保存，结果不展示文件内容、凭据或原始解析错误。切换范围或文件会清除旧结果。
- 363 项前端测试、类型检查和生产构建通过。Chromium 实际选择合成文件，验证差异提示、清除旧结果、生产显示备份字段，且核对未发出请求。差异检查通过。
- 整体回顾。本阶段让实施人员在提交受控配置前发现跨文件错配。实际路径、凭据、依赖连接和备份授权仍由受控流程核验，客户 OIDC、远端备份恢复和独立签收尚未执行。未提交或推送 Git。

## 第735阶段 本地核对 OIDC 和工作区的同源配置

- 浏览器草稿核对新增 OIDC 平台根地址、独立身份服务地址、客户端和环境引用、表单选择器及凭据变量名检查。内置工作区适配器可选填工作区 API 地址，核对 HTTPS、同源及 `/api/v1` 路径；未填时明确标为未检查。只显示固定提示，不在结果中复制输入值，不请求这些地址。
- 363 项前端测试、类型检查和生产构建通过。Chromium 验证合成跨源地址触发提示，修正后提示消失，核对过程没有请求。`git diff --check` 通过。
- 整体回顾。把常见接入配置错误提前到客户提交前处理。浏览器核对不验证凭据、部署、依赖连接或批准；真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第736阶段 提前发现备份恢复草稿中的隔离配置错误

- 本地配置核对增加备份声明检查：识别同一集群同一数据库，即使操作角色不同或集群编号有前导零；要求源库、恢复库各自引用连接变量；核对恢复目标的 `public` schema，以及源附件、恢复附件和归档的绝对路径是否同名或互相嵌套。结果只显示固定提示，不复制路径或连接信息。
- 363 项前端测试、类型检查和生产构建通过。回归验证同集群下不同数据库可用、同库换角色仍提示、重复连接变量及含 `..` 的路径嵌套会被发现。`git diff --check` 通过。
- 整体回顾。本阶段减少备份恢复验收前的配置返工。浏览器只比较声明，实际数据库身份、空库状态、目录权限和符号链接仍须由受控 Runner 核验。未执行真实客户 OIDC、远端备份恢复或独立签收；未提交或推送 Git。

## 第737阶段 支持交接本地配置草稿的整改事项

- 本地配置核对后可单独下载 Markdown，分开列出需修正和仍须核对的事项，保留所选试点、生产及备份范围。记录不复制租户、批次、文件名、地址、路径或凭据，也不混入正式静态报告或证据清单。改动输入或切换范围后，必须重新核对才能下载。
- 363 项前端测试、类型检查和生产构建通过。Chromium 用合成草稿完成核对和下载，验证固定提示、未复制输入值、修改后撤掉旧下载入口，且核对和下载未发出请求。`git diff --check` 通过。
- 整体回顾。本阶段支持客户与实施团队分派草稿修订，同时区分本地备注和受控 Runner 的真实预检。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第738阶段 将受控预检的早期阻断分派给对应负责人

- Customer Evidence 预检把获批 Runner 主配置、目标/租户/批次/执行范围、签名、公钥目录与独立摘要、OIDC 配置来源及输出目录等早期阻断列为可分派事项。GitHub 摘要、命令行简报与浏览器共用动作目录；可下载诊断只保留已知检查标识，未知项仍只计数。未绑定批准范围的摘要明确提示仅供本次运行排障，不计入发布批次；范围门禁不变。
- 148 项本机来源 CI 与实施简报回归、363 项前端测试及类型检查通过。覆盖同时缺少主配置、信任材料和签名的合成运行，保留固定处理建议、不复制原输入且不产生范围摘要。`git diff --check` 通过。
- 整体回顾。本阶段缩短从配置提交到受控预检整改的路径。未运行远程工作流或真实客户依赖；客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第739阶段 为缺少静态预检工件的运行提供排障入口

- Customer Evidence 静态检查没有可用工件链接时，本次 GitHub 运行摘要区分预检尚未启动、当前未确认报告可上传、报告已生成但未取得上传链接。分别指向检出和依赖准备、预检诊断、或本次上传步骤及工件列表。提示仅用于 check 模式，取消时不写入，不用旧工件替代，也不改变执行或发布门禁。
- 148 项本机来源 CI 和实施简报回归通过。解析 workflow YAML，检查 shell 语法，并以本机 Bash 验证四种步骤输出组合。差异检查通过。未触发远程 GitHub 工作流。
- 整体回顾。补齐客户预检在正常工件交接之前中止时的排障指引。真实客户 OIDC、远端备份恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第740阶段 明确正式验收执行缺少接收请求时的处置路径

- execute 模式的正式上传步骤成功后，必须验证本次上传的工件 ID 和 ZIP 摘要并生成候选接收请求；缺字段或内容无效时，不再静默跳过请求步骤。未生成请求时，运行摘要区分验收未启动、未通过上传前检查、上传未确认及已上传但请求失败，指向对应的本次运行步骤。取消时不补写，不使用历史请求，也不自动重试备份。
- 212 项本机来源 CI 与接收回归通过，包含空工件 ID、空摘要和原有来源约束；本机解析 YAML、检查 shell 语法并运行四种合成步骤状态，核对会生成相应提示。差异检查通过，未触发远程工作流。
- 整体回顾。本阶段让真实依赖验收的来源工作流只有在可交接的正式工件和候选请求齐备后才呈成功，后续固定来源核验和独立批准仍必须照常执行。真实客户 OIDC、远端备份恢复和独立签收待受控验收。未提交或推送 Git。

### 第740阶段后：本机产品预览复核

- 按用户要求打开本机 5194 演示首页。Chromium 的 8 项只读浏览器检查通过，覆盖客商、贷后、制造业三种准入结果、建议额度和账期、双模型回放及试点资料包；API 错误、页面异常及拦截请求均为 0。首页 390 像素视口无水平溢出。
- 以演示模型管理员查看指标评分卡、决策规则和模型实验室，仅为生成评分链放行不落库的评分追溯 POST；接口返回 200，并成功跳转治理发布分区。截图在 `/private/tmp/fengkong-preview.dUCr9L/`。未编辑配置、提交审批或执行发布。
- 产品回顾：首页已有明确的“开始 5 分钟演示”入口。后台规则和治理页面的次要说明偏小偏淡，低位侧栏入口需要滚动；可在路演可用性阶段改善。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。本轮未改产品代码，未提交或推送 Git。

## 第741阶段 提供可下载的候选接收请求

- Customer Evidence 的 execute 工作流在正式工件上传后，根据本次 ID、摘要、run/attempt 和批次生成裸 `customer-artifact-request.json`。文件仅在独立临时目录新建，按 run/attempt 作为单独工件上传。摘要提供下载链接；链接缺失时给出本次工件名称。正式证据 ZIP 与 check 模式不变。
- 请求工件上传失败会使来源运行失败；摘要区分已生成但未上传与请求生成失败。来源工作流成功结束后，独立接收器通过 `--request-file` 读取解压出的 JSON，继续验证来源、版本、正式 ZIP 摘要和签名。候选请求本身不代表验收或发布批准。
- 本机 222 项回归通过，包括试点和生产目标下生成文件并交给现有接收器的合成签名链路、非法摘要、已有文件和符号链接、check 模式隔离。解析 YAML、检查 Bash 语法，并执行五种失败状态和两种下载提示。未运行远程 GitHub 工作流。
- 整体回顾：本阶段减少真实依赖验收后的手工抄录，不放宽摄取、发布或复核要求。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第742阶段 让独立接收器阻断并说明交错的请求文件

- 延续第741阶段的下载交接。接收 CLI 在查询 GitHub 前检查请求：显式文件必须是解压出的普通 UTF-8 JSON，最大 4 KiB，不跟随符号链接，不因 FIFO 等待；仓库变量与文件都拒绝重复字段。显式文件失效不回退仓库变量。收到 ZIP、日志外层摘要或静态预检报告时，用固定诊断指导操作人员取回正确文件；摘要不复制路径和字段内容。
- 本机 231 项接收、来源 CI 与保管回归通过。覆盖普通文件成功交接到合成签名证据接收、显式文件优先于环境值、来源运行失败阻断，以及错误输入不查询远端、不生成接收目录。差异检查通过。
- 整体回顾：本轮补齐下载后进入独立接收的失败路径；来源、工件摘要、签名及发布门禁保持原核验范围。客户 OIDC、远端备份恢复和独立签收仍待受控验收。未运行远程流程，未提交或推送 Git。

## 第743阶段 按发布运行固定客户工件请求与批次

- Platform Quality 支持将下载的候选请求对象放入本次 dispatch 的 `release_options.customer_artifact_request`，无需为本次发布改写仓库变量。显式请求无效时阻断，不回退；未提供或为 null 时兼容旧变量，非手动运行不读取客户请求。对重复 JSON 字段和错误工件名提前给出固定诊断。
- 在 CI 签发证据前解析并固定请求与批次，由 schema、PostgreSQL、容器和 readiness 作业使用同一批次。最终门禁仍只复用 readiness 已核验的请求，重新下载验证。保留原来源工作流独立批准、签名核验和发布门禁；本次不改变同分支工作流调度策略。
- 本机 388 项工作流、证据交接和发布恢复回归通过。解析 YAML 并检查全部 Bash 步骤；在不加载第三方包的 Python 下实跑上下文入口，确认合法当次请求优先于失效的仓库默认值并写出正确批次。差异检查通过，未运行远程 GitHub 工作流。
- 整体回顾：本轮让不同试点批次各自携带明确的请求，减少发错批次以及签发和接收所用批次不同的风险。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第744阶段 让发布人员明确选择工件或文件证据

- 新增 `release_options.customer_evidence_source`：auto 兼容旧流程；artifact 缺请求即阻断；files 忽略仓库默认工件请求并沿用受控文件路径。files 同时收到当次候选请求时显式报错。
- 在签发 CI 证据前阻断工件与可从工件接收的客户证据路径混用；独立复核回执和 SLA 策略仍可由发布侧路径独立提供。接收器保留原混用检查，与发布上下文共用字段集合，最终门禁照常核验。
- 本机 350 项发布上下文、来源 CI、接收和门禁回归通过。另用标准库 Python 实跑 files 模式，在默认请求无效时仍生成空工件请求与本次默认批次。差异检查通过。
- 整体回顾：客户试点在共用仓库中可以按次选择交接方式，无需为其他批次改动默认变量。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未运行远程流程，未提交或推送 Git。

## 第745阶段 为文件交接固定预先批准的发布批次

- Platform Quality 允许本次 dispatch 通过 `release_options.release_batch_id` 指定预先分配的批次。文件模式用该批次签发 CI 证据，并传给 readiness、客户预检和最终门禁；未指定时保留 run ID 默认值。工件模式指定批准批次时须与候选请求完全一致。
- 最终门禁从 readiness 的输出取得批次，无论采用何种证据来源。两处在批次输出缺失时直接失败，不另起新批次。签名、租户、提交、来源、客户验收及独立批准要求不变。
- 本机 457 项发布上下文、接收、预检、恢复与门禁回归通过。另验证 YAML/Bash、本机 CLI 固定文件批次，以及 readiness 和最终门禁的缺批次阻断。差异检查通过。
- 整体回顾：文件交接和工件交接现在可复用事先批准的同一批次，复核准备和最终发布不必为 GitHub 新 run ID 重签客户材料。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未运行远程流程，未提交或推送 Git。

## 第746阶段 提前固定客户工件获准来源

- 工件模式在签发 CI 证据前读取并固定独立批准的来源工作流编号，与请求和批次一起传给 readiness。编号缺失或格式错误立即阻断。最终门禁沿用 readiness 验证过的编号，重新核对 GitHub 来源。
- readiness 和最终门禁在已选工件模式但请求或编号缺失时阻断，不回退到文件模式。文件模式不依赖来源工作流编号。格式校验不证明已获客户批准，仍须按原流程完成签名验证与独立签收。
- 本机 448 项回归通过；验证了工作流 YAML、Bash、CLI 输出，以及两个阶段对工件交接缺字段的阻断。差异检查通过。未运行远程工作流，未提交或推送 Git。
- 整体回顾：早期检查将审批配置问题提前到证据签发之前。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。

## 第747阶段 提前固定 OIDC 与备份配置的独立核验摘要

- 工件模式在签发 CI 证据前读取并验证独立批准的 OIDC 与备份配置 SHA-256；已填写项格式非法时直接停止。就绪接收使用本次固定映射，最终门禁沿用接收复核后的映射重新验证，不再读取可能变化的仓库配置。已选择工件模式但映射丢失时阻断；有意未配置用空映射表示，文件模式不使用这些变量。
- 本机 384 项工作流、来源、接收和恢复回归通过，包括无配置、部分配置、完整配置和无效配置；验证 YAML、Bash、就绪和最终门禁的映射缺失阻断。未运行远程工作流。
- 整体回顾：早期校验补齐配置审批到独立接收的交接。配置摘要匹配仍不能证明客户真实执行；客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第748阶段 固定一次发布运行的证据有效期

- Platform Quality 在签发 CI 证据前校验并固定证据有效期（1–168 小时，未配置时 168 小时）。工件接收、就绪检查、预检、独立复核交接、组包、对账及门禁使用同一值；交接缺失时停止。运行中修改仓库变量不会放宽本次时限。
- 本机 393 项发布上下文、接收、预检、续办和门禁回归通过；YAML、Bash 语法和两处缺失时限阻断均已验证。
- 整体回顾：避免同一发布在不同阶段采用不同有效期；客户证据仍按实际生成时间复验，真实客户 OIDC、远端备份恢复及独立签收仍待受控验收。未运行远程工作流，未提交或推送 Git。

## 第749阶段 在真实隔离 PostgreSQL 上复验业务和恢复证据

- 2026-12-03 使用本机 PostgreSQL 17 创建新的专属集群，通过私有 Unix socket 运行完整验收。179 项业务测试、750 个子测试和 9 项备份专项全部通过，无失败、跳过或漏选。业务、恢复及迁移三库均到达 `20261110_0127`，结构差异均为零。
- 复核原始业务报告和备份 JUnit 的 SHA-256 与运行摘要一致。试点和生产严格摄取均以 `customer_evidence_scope_not_supported` 拒绝本机恢复报告。执行编号 `220b684e-8550-423d-914c-cc9aa8356346`，原件位于 `/private/tmp/fengkong-749.rji94B/acceptance/`。命令退出 0，另以 pg_ctl 独立确认专属集群已停止。
- 整体回顾：以上验证补足业务数据库与实际恢复能力。当前工作树非干净提交，摘要仍标记 `postgres_execution_source_not_clean`、`customer_evidence=false` 和 `release_authorized=false`。真实客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第750阶段 在客户准备清单明确工件和文件的交接责任

- 运营监控的客户准备清单及 Markdown 导出使用同一份分步说明。客户执行人员等待来源工作流成功，下载本次尝试的候选请求并解压；发布负责人选择工件或文件交接，分别核对获准来源编号或已批准批次及原始签名文件。失败尝试、旧请求和静态预检报告不能补作本次正式证据。
- 前端类型检查、363 项测试和生产构建通过。未变更证据入口或发布批准逻辑；未运行远程流程，未提交或推送 Git。
- 整体回顾：阶段 741–748 的交付能力现在与操作说明一致；阶段 749 已实测本机业务和恢复。客户真实 OIDC、远端备份恢复及独立签收仍缺受控环境验收材料。

## 第751阶段 用浏览器验证客户准备清单的双目标导出

- 新建隔离 SQLite 演示库并启动本机 API 和 Vite。Chromium 切换运营值班，进入运营监控，确认就绪接口 HTTP 200；因没有挂载正式报告，实际状态为 unavailable。页面仍提供材料准备指引。
- 实际下载试点与生产两份 Markdown，核对本次请求 JSON、工件/文件模式、先确认成功运行和独立复核说明，以及仅生产强制备份恢复。零页面异常，零拦截请求。文件在 `/private/tmp/fk751.kEQLtA/`；临时前后端已停止。
- 整体回顾：现有试点入口已验证能在客户正式材料缺失时指导交接。本次不证明真实客户 OIDC、远端备份恢复或独立签收。未修改产品代码，未提交或推送 Git。

## 第752阶段 在材料清单区分预检就绪与生产信任已确认

- 页面与 Markdown 共用的交付复核说明要求预检自身明确绑定当前目标及批次；仅外层交付链对齐、预检显示 ready 不足以提示本批已就绪。生产预检还须有受信签名及信任目录核验状态，否则提示发布负责人核对原件及独立批准摘要。就绪提示仍不表示发布批准。
- 同目标、同批次时显示交付链实际复核时限；不把其他目标或批次的时限带入清单。前端类型检查、364 项测试和生产构建通过。
- 整体回顾：补齐试点准备交接与生产复核之间的提示差异，未改变正式门禁。真实客户 OIDC、远端备份恢复及独立签收仍待受控验收。未运行远程流程，未提交或推送 Git。

## 第753阶段 在材料清单导出当前目标的摄取阻断

- 运营监控材料清单与 Markdown 共用门禁的固定处置建议。当前门禁阻断但还没有摄取清单时，也能显示对应目标的下一步；已有清单若与目标或批次不符，仍只提示范围不一致，不复用该清单的具体问题。重复建议合并，未知原因仅显示固定通用提示。
- 前端类型检查、365 项测试和生产构建通过。回归验证无清单时的阻断、试点和生产隔离、旧批次与过期报告，以及未知原因不原样导出。差异检查通过。
- 整体回顾：本轮让试点实施人员能把当前门禁待办带入交接清单，不改变正式摄取和发布门禁。真实客户 OIDC、远端备份恢复及独立签收仍待受控验收。未运行远程流程，未提交或推送 Git。

## 第754阶段 让工件接收失败指向具体处理动作

- 客户证据接收摘要为来源事件、仓库与提交不一致、工件归属、网络传输、清单缺失和执行摘要不一致提供固定处理建议，不回显原始响应、地址、凭据或提交值。网络故障提示重试同一固定请求；来源或内容不匹配提示重新核对原件。
- 231 项本机接收、来源 CI 和保管回归通过。CLI 回归验证来源提交不匹配时，摘要给出对应处理动作，不下载 ZIP，也不生成接收目录或后续输出。差异检查通过。
- 整体回顾：补齐客户证据从交付到发布复核的失败处理，保留现有核验条件。客户 OIDC、远端备份恢复及独立签收仍待受控验收。未运行远程工作流，未提交或推送 Git。

## 第755阶段 先检查发布工件安全，再执行对账和归档

- 发布工件通过严格安全检查后才执行对账或上传发布包与归档。对账成功或失败后均单独严格检查对账报告；检查合格的阻断报告可留档，缺失或不合格的报告不得上传。相关步骤在取消后跳过。
- 141 项定向测试通过，覆盖安全的阻断报告可留档、含有绝对路径的阻断报告被拒；工作流 YAML 可解析、内嵌 Bash 脚本通过 `bash -n`，差异检查通过。
- 整体回顾：让发布留档保留可用的阻断证据，并防止绕过发布工件安全检查。客户 OIDC、远端备份恢复及独立签收仍待受控验收。未运行远程工作流，未提交或推送 Git。

## 第756阶段 本机浏览器预览平台整体效果

- 使用新建的隔离 SQLite 合成演示库启动本机前后端。数据库迁移与演示初始化通过，首页显示 API 已连接。桌面预览确认风险总览、演示入口、经营指标及固定回放同屏呈现；1440×960 下最底部的贷后导航在首屏只露出顶部，需滚动侧栏。
- 只读 Chromium smoke 通过：客商中心、贷后页、准入/复核/拒绝三条演示路径、回放可复现、额度/账期、无标签对比降级和试点包下载校验通过，页面异常、API 错误和拦截请求均为 0。
- 整体回顾：从业务入口到决策证据的演示闭环可运行。预览只使用合成数据，客户 OIDC、远端备份恢复及独立签收仍待受控验收。未修改产品代码，未提交或推送 Git。

## 第757阶段 让首页路演与业务导航更易使用

- 风险总览强化「开始 5 分钟演示」，优先进入制造业供应商准入，并在入口直接说明使用合成样本以及将看到的准入、额度和账期。键盘打开时将焦点移到场景标题；在场景内切换样本时不主动移动焦点。现有角色业务入口继续可用。
- 较矮的桌面窗口使用更紧凑的侧栏，并用语义标记当前页面。Chromium 实测 1440×960 的贷后管理完整可见，390×844 无页面横向溢出；两个窗口尺寸均验证键盘启动后焦点移到可见标题。只读浏览器全链路冒烟通过，页面异常、API 错误和拦截请求均为 0；365 项前端测试、生产构建和差异检查通过。
- 整体回顾：回应上一阶段的浏览器观察，缩短从客户看到首页到实际理解决策的路径。本阶段不改变模型、审批、摄取或门禁逻辑。客户 OIDC、远端备份恢复及独立签收仍待受控验收。未提交或推送 Git。

## 第758阶段 为独立上传的客户证据增加安全检查

- 发布工作流原先只在组包模式集中检查部分客户文件；单独上传客户签收、摄取、保管、复核、信任与事件记录时，可能只判断路径是否配置。现在文件模式、工件模式和复核准备模式均须在上传前完成客户材料检查，运行时身份报告也设独立检查。校验以实际上传路径为准，拒绝缺失文件、符号链接目标、工作区外路径和通配路径；工作流错误只记录固定提示。
- 合格的客户阻断报告可留档，因为上传安全检查只核对文件与内容安全，不把报告状态解释为验收通过。预检、对账报告仍按各自的检查留档；不安全的客户材料也会阻止发布包安全检查通过。
- 176 项工作流、工件安全、复核交接和发布对账回归通过，包含本地执行工作流检查命令；YAML 可解析，51 段 Bash 语法检查和差异检查通过。
- 整体回顾：统一了客户诊断证据和正式发布工件的上传边界，保留对失败的可追溯性。未运行远程工作流；客户 OIDC、远端备份恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第759阶段 在工作流首页区分就绪阻断、复核准备和门禁结果

- Platform Quality 手工启用门禁后，就绪任务将发布参数错误、客户工件接收失败及严格就绪未通过写入运行摘要；只有收到了实际上传的工件编号才提示可下载就绪报告。
- 门禁任务摘要明确区分技术门禁通过、失败、未执行以及只准备独立复核材料。针对客户预检、运行时身份、组包、对账、安全复核等失败显示固定处理建议，并仅列出上传成功的诊断材料。摘要不引用客户文件内容或原始错误值，不改变门禁条件和部署流程。操作手册已同步。
- 本地 105 项工作流、上传安全和发布门禁测试通过，含真实执行摘要脚本的 8 种状态分支，覆盖安全失败无下载、复核材料上传后不视为发布、门禁步骤通过但任务失效等情形。工作流 YAML 可解析，53 段 Bash 和差异检查通过。
- 整体回顾：让发布负责人在 CI 证据链中更快找到下一步，延续第 758 阶段的留档取舍。本阶段未执行远程工作流，实际客户 OIDC、远端恢复和独立签收仍缺受控验收；未提交或推送 Git。

## 第760阶段 让最终交付门禁明确证明已核验独立签收

- 门禁输出单列后置签收状态，区分未请求、阻断、仅材料绑定通过及受信签名通过，并明确不授权发布。双来源最终复验只有看到整体门禁通过且后置签收受信签名明确通过时才成功；不把常规门禁通过或仅绑定材料当成签收通过。
- Platform Quality 技术门禁摘要标明本次未核验后置签收，并引导有该要求的交付执行双来源最终复验。复验使用同一次发布的既有材料，避免要求在生成发布包之前先给该包签收。操作手册同步说明。
- 279 项本地回归通过，覆盖技术门禁、签收绑定、受信签名、续办、双来源复验及工作流摘要；复验回归验证即使门禁退出成功，缺少已核验签名标记也阻断。工作流 YAML、Bash 语法和差异检查通过。
- 整体回顾：技术就绪和最终签收的证据边界现在可由程序判定。未运行远程工作流；客户 OIDC、远端恢复和实际独立签收仍待客户受控环境验收。未提交或推送 Git。

## 第761阶段 运营台核对双来源复验摘要及签收原件

- 可选 `dual_source` 策略要求同时提供签收原件、受信签名和经独立确认原始字节 SHA-256 的双来源复验摘要。运营台先重新核验签收原件，再对摘要检查目标、租户、批次、版本、签收及归档绑定和有效期。仅有“通过”摘要、旧格式、过期或原件不一致时均阻断。摘要不会代替签名，运营台不重新访问 GitHub。
- 最终复验摘要新增经核验的签收记录与签名封套摘要。运营台与试点准备清单显示策略及修复提示；操作手册和环境变量示例已同步。
- 本地 219 项后端测试、366 项前端测试及生产构建通过，覆盖缺少独立哈希、摘要字节变化、旧格式、绑定不一致、过期及签收原件无效。差异检查通过。
- 整体回顾：把操作员看到的最终状态与固定签收原件关联，避免把技术就绪或独立摘要误当作已完成客户签收。未运行远程工作流，实际客户 OIDC、远端备份恢复与独立签收仍待受控验收。未提交或推送 Git。

## 第762阶段 在连接数据库前识别别名指向同一恢复目标

- PostgreSQL 备份适配器和静态预检统一检查连接地址，并额外核对配置声明的集群编号和数据库名。不同域名、端口或 Unix socket 别名指向同一声明身份时，在连接前用固定诊断阻断；进入执行时仍核对实际身份和空目标。备份操作手册已更新。
- 275 项备份、OIDC 配置及证据 CI 定向测试通过；默认跳过的本机 OIDC 依赖检查也用实际安装的 Playwright 和 Chrome 单独通过，未启动浏览器或连接客户 IdP。差异检查通过。
- 在新建的隔离 PostgreSQL 17 集群复验：179 项业务测试、750 个子测试及 9 项备份专项通过。新回归同时覆盖同库别名离线阻断、声明与实际身份不符时在线阻断，以及合法隔离目标可恢复。原始摘要在 `/private/tmp/fk762.QrQ0Nh/acceptance/summary.json`，另以 pg_ctl 独立确认集群停止。
- 整体回顾：将客户恢复验收的明确配置错误提前到连接前，并用实际本机数据库验证正反路径。本机结果不属于客户证据，不授权发布；客户 OIDC、远端恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第763阶段 为双来源复验提供可选的 Compose 部署配置

- 新增 Compose 叠加文件，为 API 单独配置只读的证据目录及双来源复验策略，固定容器内原件路径。目录路径及两个独立公钥目录摘要、复验 JSON 的独立 SHA-256 均须显式提供；不自动创建宿主目录。基础 Compose 保持原启动方式。
- 更新环境示例和客户手册，说明如何选择同批次证据、给非 root API 提供读取权限、分别确认信任锚，以及生产需配置的客户执行链和联演验收材料。Platform Quality 已增加叠加配置渲染检查。
- 205 项本地 Compose 合同、最终签收、运营就绪和工作流测试通过；YAML、Bash 和差异检查通过。当前主机没有 Docker Compose，尝试获取官方独立客户端连接超时；未声称真实 Compose 渲染、容器启动或远端 CI 已通过。
- 整体回顾：把第 761 阶段已有的双来源复验能力变成可配置的客户部署入口。客户 OIDC、远端恢复和独立签收仍待受控验收。未提交或推送 Git。

## 第764阶段 按发布证据有效期分派摄取补件

- 实施简报按 `PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS` 或显式 `--max-age-hours` 核对摄取清单时间，默认 168 小时。未提供完整范围、已过期、范围不符或无法读取的清单不再生成当前批次补件行。明确指定范围且无法采用清单时仍输出诊断简报，但退出 1，调用方可以停止自动分派。
- 实施手册注明与发布门禁使用同一时限，并说明简报只核对清单时间和范围；封套时效、可信来源、签名及实际外部执行仍由受控验收检查。
- 219 项简报、客户证据 CI 和摄取回归通过，覆盖短时限拒绝、有效期边界、显式时限和未配置范围；差异检查通过。
- 整体回顾：避免旧材料流入本批客户实施待办，保留现有门禁和发布权责。客户 OIDC、远端备份恢复和独立签收仍待受控验收；未运行远程工作流，未提交或推送 Git。

## 第765阶段 运营台不再从过期摄取清单分派补件

- 客户接入准备页与 Markdown 导出采用后端当前目标的摄取时效判定。匹配批次的清单或封套已过期、或清单时间无法核验时，优先提示重新获取有效证据并复验，不再把该历史清单的缺项、拒收或目录问题列为本批的具体补件动作。当前有效清单仍保留具体诊断；原始技术门禁详情仍可排查。
- 367 项前端测试、类型检查和生产构建通过。回归在页面及导出中验证：同批过期报告即使同时列有缺失、拒收和静态报告混入，也不再分派对应补件。差异检查通过。
- 整体回顾：把第 764 阶段的分派边界延伸到客户试点运营台，保持与门禁判定一致。本次未运行远端 CI 或使用客户材料；客户 OIDC、远端备份恢复和独立签收仍待实际验收。未提交或推送 Git。

### 本地网页预览检查（第 765 阶段后）

- 按 README 在系统临时目录初始化隔离 SQLite 合成演示库，启动 FastAPI 与 Vite，通过同源代理验证健康接口，并在默认浏览器打开风险总览（`http://127.0.0.1:5193/`）。
- Chrome 实跑两套浏览器检查：只读路演检查 9 项通过，页面及 API 错误均为 0；评分卡到审批来源检查 4 项通过，覆盖评分卡分箱、权重和分数、无标签双模型回放及门禁阻断、现行模型审批来源。未会签或发放授信。这些均为本地合成数据验证。
- 整体方向复盘：保留首页 5 分钟演示作为客户评估入口；后续继续完善证据摄取失败后的交接提示，确保客户试点状态与本地演示结果清楚区分。客户环境验收状态不变。

## 第766阶段 客户证据清单时间诊断贯通发布门禁和预检

- 摄取清单的生成时间缺失、格式无效、无时区或超出允许的未来时间偏差时，使用固定原因码 `intake_timestamp_unverified`。清单摘要和所需发布范围匹配时，原因码才从无效清单进入当前批次门禁与预检。系统继续区分证据过期和时间无法核验，诊断里不携带原始时间值。
- 运营台、接入准备页和 Markdown 导出提示核对客户受控环境的时钟与时区，并用本批次原件重跑摄取。无法核验时间的清单不用于分派具体补件。
- 348 项后端回归、368 项前端测试和生产构建通过，覆盖过期清单、过期封套、无效时间、批次与租户不符、缺少显式批次以及摘要不匹配。差异检查通过。
- 整体回顾：补齐真实依赖验收失败后从摄取到客户交接的链路，保持发布门禁继续阻断。客户 OIDC、远端备份恢复和独立签收仍待客户受控环境实测。

## 第767阶段 在同批次重试中指定本次摄取清单

- 摄取命令的 JSON 输出增加清单摘要、目标、租户、发布批次与执行编号。就绪检查和预检可通过 `--expected-intake-manifest-hash` 绑定本次选定的清单，并重新计算其摘要。摘要不符时，严格模式退出失败，拒绝用旧尝试进入交接。
- 手册说明每次摄取使用新目录，并将本次输出的摘要同时传给就绪检查和预检。运行两次隔离的本地摄取，验证同批次的新清单可用，而旧清单和只复制新摘要的文件均被拒绝。349 项相关后端测试通过。
- 整体回顾：这一步降低人工重试选错证据的概率，支持按本次选定的证据交接。客户 OIDC、远端备份恢复和独立签收仍待客户受控环境实测。

## 第768阶段 发布工作流按所选清单摘要验收

- Platform Quality 的就绪检查与预检在工件模式下使用接收程序核验的摄取清单摘要。文件模式可在 `release_options.customer_intake_manifest_hash` 指定本次清单摘要，配置时须同时提供证据目录和清单路径。工件和手工证据选项混用时在发布参数解析阶段阻断。更新工作流参数示例和操作手册。
- 本地通过 510 项工作流、工件接收、就绪检查和预检回归，覆盖工件接收输出与落地清单一致、文件模式参数验证，以及两个工作流步骤传入摘要。YAML 解析、相关 Bash 语法和差异检查通过。
- 整体回顾。本阶段将第 767 阶段的手工清单选择接入发布自动化。GitHub Actions 运行、客户 OIDC、远端备份恢复及独立签收仍待在受控环境验证。

## 第769阶段 显示本次清单选择失败后的处理步骤

- 清单与选定摘要不一致时，就绪检查与客户预检使用固定原因码。两处工作流摘要提示使用本次摄取输出的清单和摘要重新检查。摘要正文只显示处理步骤。
- 运营台和客户接入准备页显示对应阻断原因，Markdown 导出保留同样的处理建议。API 按当前目标及批次投影预检原因。回归覆盖错误批次和另一目标，以及报告和工作流摘要中的信息范围。
- 414 项后端回归、369 项前端测试和生产构建通过。此阶段补齐了证据选用失败后的实施交接。GitHub Actions 实跑、客户 OIDC、远端备份恢复和独立签收仍待受控环境验证。

## 第770阶段 实施简报使用本次选定的摄取清单

- 独立复核交接已核对清单与就绪报告及预检的绑定。实施简报现在也可通过 `--expected-intake-manifest-hash` 绑定本次输出，摘要不一致时保留处理提示、跳过补件分派并退出 1。
- 220 项实施简报、摄取和客户证据工作流回归通过。实测同一租户、批次、执行编号和提交下，两份清单只有与所选摘要一致的一份可用于分派补件。
- 整体回顾。本阶段让首次接入的实施分派和发布检查可以引用同一次摄取。GitHub Actions 实跑、客户 OIDC、远端备份恢复与独立签收仍待受控验收。

## 第771阶段 独立复核包沿用所选摄取清单

- Platform Quality 冻结独立复核包时，使用就绪检查与预检采用的摄取清单摘要重新核对暂存副本。复核人下载后也可提供独立记录中的摄取摘要。摘要不一致时，冻结阶段不生成交接包，下载后的复验也会阻断。
- 280 项本地回归通过，覆盖交接包冻结、下载复验、工作流参数、发布续办和最终交付。两处入口均验证了匹配摘要及摘要不符的结果。
- 整体回顾。本阶段把发布工作流的清单选择延伸至独立复核入口。GitHub Actions 实跑、客户 OIDC、远端备份恢复和独立签收仍待受控实测。

## 第772阶段 发布续办和最终复验记录冻结清单摘要

- 续办从已核验的交接包取得摄取清单摘要，传给最终预检，并将其写入接收记录和续办汇总。最终复验会核对两份记录与冻结清单是否一致，再读取签收工件。
- 两份旧记录均未包含摘要时，最终复验继续从已核验的冻结清单取得摘要。306 项本地回归通过，覆盖冻结清单绑定、缺少单份摘要、摘要不符和历史记录兼容。
- 整体回顾。本阶段把第 771 阶段冻结的证据选择延伸到发布续办和最终复验。GitHub Actions、客户 OIDC、远端备份恢复和独立签收仍待受控环境实测。

## 第773阶段 运营台复核最终交付报告中的摄取摘要

- 双来源签收模式下，运营台先核验最终交付报告及签收原件，再将报告中的摄取清单摘要与当前发布包核对。摘要格式错误或不一致时，运营台阻断签收状态并提示用当前发布包对应的证据重新复验。此前未记录该字段的历史报告仍按原有签收与工件绑定规则核验。
- 225 项后端回归、369 项前端测试和生产构建通过。后端回归覆盖摘要匹配、错误摘要、无效摘要和历史报告。
- 整体回顾。本阶段让运营人员能在发布台发现最终复验与当前发布包的证据不一致。GitHub Actions、客户 OIDC、远端备份恢复及独立签收仍待受控实测。

## 第774阶段 一次列出客户验收配置的独立缺项

- 客户证据工作流核对获批 runner 配置后，会同时报告信任目录或签名配置问题、内置 OIDC 与备份适配器配置的来源问题，以及已存在的输出目录。实施人员可在同一轮配置检查中定位这些缺项。
- 158 项客户证据工作流与实施简报测试通过。回归覆盖 check 和 execute 两种模式下信任摘要、签名及两个适配器配置同时缺失的情况。两种模式均在配置阶段阻断。
- 整体回顾回到客户接入的首轮验收，把能离线检查的配置提前发现。客户 GitHub Actions、OIDC、远端备份恢复和独立签收有待受控环境实测。

## 第775阶段 静态配置阻断项可按本次运行分派

- 客户工作流通过目标、租户、批次、实际执行编号和提交校验后，即可为静态检查报告记录范围摘要。签名或信任配置缺失时，实施简报和运营台仍能将该报告与本次运行匹配，按检查项列出负责方和处理步骤。
- 158 项客户证据工作流与实施简报测试通过。相同范围可显示签名、公钥目录、OIDC 和备份配置待办，其他尝试的执行编号无法采用这些待办。配置阻断时适配器保持未运行。
- 整体回顾。本阶段把首轮客户配置发现的问题用于本次试点交接。客户 GitHub Actions、OIDC、远端备份恢复和独立签收仍待受控环境实测。

## 第776阶段 运营台可单独导出静态预检待办

- 浏览器确认静态报告与填写的预期范围匹配后，可单独导出 Markdown。文件标明目标、批次与工作流执行编号，列出固定的负责方和处理建议。挂载就绪报告属于另一批次时，两份清单不会合并。
- 369 项前端测试和生产构建通过。使用本机真实 Chrome 导入合成报告验证：错误的执行尝试不能下载，匹配的尝试能导出 OIDC 配置及签名待办，文件内容不含输入租户。
- 整体回顾。本阶段让客户实施人可在正式就绪报告挂载前交接静态检查待办。客户 GitHub Actions、OIDC、远端备份恢复及独立签收仍待受控验收。

## 第777阶段 明确授信审批验收的台账唯一性

- 审批交付页对当前申请匹配全部可见台账。发现多笔时显示笔数并要求复核，不再取首笔显示条款一致。试点资料包 UAT-04 分开记录申请条款、原始评级建议、审批建议、最终批复和台账，明确多笔关联记录应标为待复核。
- 369 项前端测试、生产构建和 15 项路演资料包测试通过。浏览器验收脚本新增交付页一致性断言，语法检查通过，本轮未执行完整审批浏览器流程。差异检查通过。
- 整体回顾。本阶段回到授信业务闭环，降低现场验收把单笔抽查误判为完整交付的风险。客户 OIDC、远端备份恢复和独立签收仍待受控实测。

## 第778阶段 在隔离 PostgreSQL 上完成授信交付浏览器验收

- 新建仅监听私有 Unix socket 的 PostgreSQL 17 集群，迁移至 head。使用合成样本，通过真实 API 准备资料和补件门禁，再用 Chrome 从发起审批开始，填写分位申请金额与账期，选择模型、形成评级与建议，完成两席独立会签及最终策略。
- 浏览器核对会签未完成时不能提交最终策略，提交前无台账；最终将建议额度下调一分钱，交付页显示台账与最终条款一致，回读确认只有一笔台账，准确保留批准额度及账期、持久化会签、两道资料门禁快照与来源决策。共通过 15 项报告检查。原始本机结果：`/private/tmp/fk778.KIpxGwhn/browser.json`。已确认该集群与本轮两个 Web 服务停止。
- 整体回顾：补齐第 777 阶段正常单笔路径的实际浏览器验证。本轮未在数据库中构造重复台账；本机合成数据测试不代表客户 OIDC、远端备份恢复、独立签收或 GitHub Actions 验收。

## 第779阶段 验证最终策略重复提交不会重复生成授信台账

- 在新建的隔离 PostgreSQL 17 集群上迁移至 head，从发起审批开始执行真实 Chrome 授信交付流程。交付成功后，用相同开发审批身份及原始请求正文向同一申请重放最终策略，实际收到 HTTP 409「审批流程已经终止」。回读确认审批行版本、批复及会签数据不变，唯一一笔台账及其条款也保持不变。
- 16 项检查全部通过；从迁移后的 PostgreSQL 目录核实 `uq_credit_facility_case` 为已校验的 `UNIQUE (case_id)` 约束。原始证据：`/private/tmp/fk779.I4whlmk1/browser.json` 和 `/private/tmp/fk779.I4whlmk1/constraint.txt`。本轮独立数据库及前后端服务已停止。
- 整体回顾：本轮补齐客户试点 UAT-04 的顺序重试证据，验证重复点击或成功后重发不会增加授信台账。未运行并发提交，也未构造重复台账验证界面。客户 GitHub Actions、OIDC、远端备份恢复和独立签收仍待受控实测。

## 第780阶段 将最终审批并发交付纳入 PostgreSQL 发布证据

- 从真实评级与会签流程准备同一申请和版本，通过两个独立数据库会话同时提交不同账期。在实际 ORM 写入前同步，请求一成一败（200、并发冲突 409）。回读证明只增加一个审批版本，会签不变，只有一笔授信台账和一条决策差异，保留成功请求的条款；审批完成、差异落档和台账启用各有一条审计事件。
- 并发场景已加入 PostgreSQL 发布门禁必验清单，回归核实缺项的执行报告会被拒绝。专项与门禁共 78 项通过。完整本机验收通过：180 项业务测试、750 个子测试、三类数据库结构检查和 9 项备份演练测试。试点、生产摄取均拒绝本机备份证明；隔离集群已停止。原始证据：`/private/tmp/fk780-full-DEF7EB06/summary.json` 及同目录执行报告。
- 整体回顾：本阶段把客户试点 UAT-04 的并发交付唯一性落实到自动化门禁，接续第 779 阶段的顺序重试验证。工作区未提交，发布资格仍阻断；客户 GitHub Actions、OIDC、远端备份恢复和独立签收仍待受控实测。

## 第781阶段 在运营台列出 PostgreSQL 发布验收缺项

- 运营台的 PostgreSQL 执行证据区可列出当前必验场景、报告记录次数和要求次数。对于原始执行报告结构完整但缺少新场景的情况，重新生成 readiness 时仅保留已知场景的诊断计数，不生成通过所需的执行观测。缺失或无效的覆盖不推断具体缺项，诊断字段不能参与放行。
- 256 项后端回归、369 项前端测试及生产构建通过。使用第 678 阶段实际本机执行原件按历史时间进行只读复核；运营台投影列出两项缺口，包括最终审批并发交付 0/1，试点门禁保持阻断，原件字节未变。诊断证据：`/private/tmp/fk781-bmq_o6yq/projection.json`。
- 整体回顾：把必验项新增造成的交接阻断转化为可执行的补验清单，保留受控发布边界。客户 GitHub Actions、OIDC、远端备份恢复和独立签收仍待实际环境验证。

## 第782阶段 将 PostgreSQL 必验缺项随实施清单交接

- 「准备客户接入材料」和 Markdown 导出复用运营台的 PostgreSQL 缺项展示规则，按本条验收的负责人交接缺项、已有次数及要求次数。报告过期、缺少有效覆盖或没有唯一对应检查项时，不从诊断推断缺项。
- 命令行实施简报在核对本机摘要和执行原件的摘要绑定后，同步列出固定必验缺项；仍提示按获批提交重跑完整套件。用第 678 阶段实际原件生成试点和生产简报，两份均列出供应商回放转审批及审批并发交付缺口（均 0/1），未包含输入路径，原件摘要保持不变。输出：`/private/tmp/fk782.KkPn6bbI/`。
- 266 项后端回归、370 项前端测试及生产构建通过。整体回顾：沿证据链让实施人可在运营台外分派发布补验，诊断不改变门禁。客户 GitHub Actions、OIDC、远端备份恢复及独立签收仍待受控实测。

## 第783阶段 在发布门禁结果中输出 PostgreSQL 补验明细

- 试点和生产的发布门禁命令在阻断时可附上 PostgreSQL 必验缺项、已有次数、最低要求与重跑说明。Platform Quality 已调用同一个命令，现有步骤可直接记录该结果。运营台与命令行复用同一缺项判定；覆盖缺失、无效或检查重复时不猜测具体缺项。发布判定及退出码未变。
- 409 项后端回归通过。用第 781 阶段从实际历史 PostgreSQL 原件生成的 readiness 执行两种目标的门禁命令，均实测退出 1，并列出供应商回放转审批及最终审批并发交付两项 0/1。保存原始命令结果：`/private/tmp/fk783.1Aa8Sdhf/`。
- 整体回顾：让实施人员、运营台和值班人员对同一发布补验问题采用一致的诊断。此次只在本机运行门禁命令，客户 GitHub Actions、OIDC、远端备份恢复及独立签收仍待受控实测。

## 第784阶段 在隔离 PostgreSQL 上运行真实浏览器 OIDC 演练

- 本机演练新增 `--postgres-bin-dir`，每次新建私有 socket 集群、核对实际实例、完成迁移和结构检查，再写入合成租户与成员数据。前后端使用真实 OIDC 模式，浏览器和前端不接收数据库连接串；退出后核对集群已停止。默认 SQLite 路径保留。
- PostgreSQL 17 与 Chrome 实测六项检查通过：三身份登录与 PKCE、令牌刷新、角色边界、双向租户隔离及正常退出。试点与生产严格摄取均按本机演练范围拒绝原件。交付回归 94 项通过、1 项跳过、1 项排除；报告见 `/private/tmp/fk784-delivery.Mqi4YFRH/results.xml`，数据库证据见同目录 `pytest/test_real_browser_rehearsal_po0/result/summary.json`。
- 整体回顾：补齐本机 OIDC 与真实 PostgreSQL 联动。完整回归发现原有拒绝退出场景可能触发适配器外层 150 秒超时；试验修复未能稳定通过，已撤回，保留失败报告 `/private/tmp/fk784final.EEjh0I9g/results.xml` 并列为下一轮待查。客户 GitHub Actions、真实 IdP、远端备份恢复和独立签收仍待受控实测。

## 第785阶段 OIDC 实际退出拒绝返回明确诊断

- 适配器在点击之前订阅 IdP 退出端点的实际导航响应。收到 4xx/5xx 时立即以固定步骤 `provider_response` 标记退出失败，不再等待不会发生的回调；正常响应仍逐项核对真实回调、本地会话清除和匿名 401。导航及可选诊断读取设有独立等待上限，诊断不写响应正文或凭据。
- 本机 Chrome 连接合成 IdP 实测合法退出请求收到 503；适配器退出 1 并留下 `oidc_browser_logout_failed`，整项定向测试 14.13 秒。完整组合回归 95 项通过、1 项跳过；跳过的预装依赖检查已用实际 Playwright 和 Chrome 单独通过。SQLite 和 PostgreSQL 正常路径均通过，成功的本机演练仍被两种目标的严格摄取拒绝。保留完整报告 `/private/tmp/fk785.FwGMFBJG/results.xml` 和 503 原件 `/private/tmp/fk785target.V8TsusvN/pytest/test_real_browser_rehearsal_de0/result/oidc-browser-rehearsal.json`。
- 整体回顾：关闭第 784 阶段发现的拒绝退出超时，实施人员能区分 IdP 已拒绝与回调或本地会话验证失败。本机合成 IdP 不等于客户验收；受控 GitHub Actions、真实 IdP、远端备份恢复及独立签收仍待实际材料和执行。

## 第786阶段 按 OIDC 退出失败环节分派客户接入待办

- 客户 Runner 的阻断摘要在执行编号、租户和失败合同匹配时，可保留已知退出环节。IdP 拒绝由客户身份管理员核对；未返回平台或未观察到回调，由身份管理员和平台接入负责人联合核对；本地会话与匿名 401 分别交给平台接入和 API 负责人。未知环节回退到通用建议，原始页面状态、响应、会话和凭据不进入摘要。
- 291 项回归通过，覆盖本机合成适配器子进程、未知步骤及错误失败分类、摘要安全检查，以及 OIDC 阻断后工作区与备份不启动、不产生可上传证据。未触发客户工作流。
- 整体回顾：把第 785 阶段的浏览器失败诊断接到受控 Runner 的实施交接，保留同一次验收范围和发布门禁。真实客户 OIDC、远端备份恢复、独立签收和 GitHub Actions 仍待受控执行。

## 第787阶段 在客户来源工作流摘要展示 OIDC 退出排查待办

- Customer Evidence 的工作流步骤摘要在执行阻断且 Runner 确认 OIDC 退出失败时，按已知环节展示负责方和处理建议。IdP 拒绝、未返回平台、未观察到回调分别给出不同处理入口；未知环节只保留通用失败状态。摘要与 Runner 使用同一套固定文案，不读取适配器自带建议或页面详情。
- 233 项本机回归通过。采用实际合成适配器子进程执行工作流 CLI，核对摘要内容、退出 1、上传禁止、后续工作区与备份未运行、仅保留 Runner 阻断摘要。
- 整体回顾：把前一阶段 Runner 的失败诊断接到客户值班人员实际查看的工作流摘要，保持摄取和发布门禁不变。真实客户 GitHub Actions、OIDC、远端备份恢复及独立签收仍待受控验收。

## 第788阶段 在客户来源工作流说明备份恢复版本不匹配

- Customer Evidence 步骤摘要现在区分备份程序失败与程序退出 0 但恢复证明未被接受。报告迁移版本与本批批准部署版本不一致时，显示固定原因码，交给客户数据库负责人及发布负责人核对；不展示原始版本值。重试仍需核对既有恢复目标，取得新空目标的本次授权。
- 312 项本机回归通过。试点和生产均以真实合成子进程输出结构有效但版本不同的材料，均验证程序退出 0、证据验收阻断、工作流退出 1、禁止上传且仅保留 Runner 阻断摘要。未执行远端恢复或客户工作流。
- 整体回顾：减少备份证明被拒后的误判和无效重试，维持部署绑定、证据摄取与发布门禁。客户 GitHub Actions、OIDC、远端备份恢复与独立签收仍待受控验收。

## 第789阶段 在独立接收时区分备份部署版本不符

- 固定工件进入独立接收时，如果其他摄取检查通过，只有恢复库迁移版本与本批批准部署版本不符，接收器返回 `intake_backup_migration_mismatch`。工作流摘要指明客户数据库和发布负责人核对实际版本，不输出版本值。若同时存在签名或范围问题，保留通用核验阻断。
- 421 项本机回归通过，覆盖签名封套、固定工件接收、就绪报告、客户预检与复核交接。合成签名材料验证了单独版本不符与同时签名不符均不发布接收目录，且只有前者显示版本专项建议。
- 整体回顾：接收方不再依赖来源日志判断版本问题，独立核验与发布门禁保持阻断。客户 GitHub Actions、真实 OIDC、远端备份恢复和独立签收仍待受控实测。

## 第790阶段 采集备份恢复核验耗时并绑定证据

- 内置适配器从恢复前最后一次空库及归档校验开始计时，直到数据库和附件恢复、数据库指纹及迁移版本核对、冻结决策回放成功。摄取保留可选毫秒值并绑定到恢复观测摘要与证据封套；旧报告摘要和门禁判定不变。308 项本机回归通过，包括严格签名摄取后保留该值，以及非法值和摘要变更检查。
- 隔离 PostgreSQL 17 实测 9 项全部通过；本轮成功恢复的核验耗时为 510 毫秒。将原件原样送入试点与生产严格摄取，两者均按本地演练范围拒绝且仅生成诊断清单。集群确认已停止。证据：`/private/tmp/fk790.EzLQ9idz/results.xml`、同目录 `tests/test_real_snapshot_dump_restor0/result.json`、`intake-pilot/` 与 `intake-production/`、`shutdown.txt`。
- 整体回顾：为远端恢复交接新增可复核观测，未将本机结果、单个耗时或未知客户阈值当作客户放行依据。下一步可将该观测透传至实施复核；正式 RTO、RPO 仍需约定起止、核验可恢复数据点及客户批准目标。客户 GitHub Actions、真实 OIDC、远端备份恢复及独立签收仍待受控实测。

## 第791阶段 将恢复核验耗时交给独立复核人

- 冻结交接从已核验的本批签名备份封套提取恢复核验耗时，写入交接清单及工作流步骤摘要。下载后复验要重新核对封套；摘要解释测量边界，旧交接清单没有该字段时提示未记录。
- 322 项本机回归通过。合成签名材料覆盖摄取、交接冻结、下载复验和 CLI 步骤摘要。改动耗时且重算交接摘要仍因封套中的原值不同而被拒绝；旧清单仍可复验。没有触发外部工作流。
- 整体回顾：把第 790 阶段的采集值推进到客户独立复核入口；它不用于判定 RTO、RPO 或发布资格。客户 GitHub Actions、真实 OIDC、远端备份恢复及独立签收仍待受控实测。

## 第792阶段 在最终交付复验展示已核对的恢复观测

- 最终交付复验通过后，结果 JSON 和工作流摘要从已重新核验的冻结交接展示恢复核验耗时。续办摘要和接收记录中的同名值不作为来源；旧交接显示未记录。若交接清单的值与签名备份封套不符，最终复验给出交接阶段的专项诊断。
- 255 项本机回归通过，7 项关于临时 Git 检出的既有测试未运行。合成固定工件覆盖续办、归档、对账、双来源签收复验及命令摘要；续办记录即使包含其他数值，最终结果仍展示签名备份封套绑定的原值。报告：`/private/tmp/fk792.kDYJ1zSh/results.xml`。
- 整体回顾：恢复观测已从采集和签名摄取贯通至独立复核与最终交付复验；未增加放行条件。正式恢复目标、真实 OIDC、客户 GitHub Actions、远端备份恢复与独立签收仍待受控验收。

## 第793阶段 授信审批八阶段在试点界面完整可见

- 修复授信审批详情进度条在演示时裁掉「最终策略」的问题。按详情面板的实际宽度切换 8、4 或 2 列，不再依赖横向滚动。提高阶段及责任角色文本的可读性，并为辅助技术提供有序列表、状态和当前步骤标记。
- 通过 Chromium 实际打开本地演示前后端，读取待会签的合成申请。在 320、390、768、1024、1280、1440 像素窗口宽度下，八阶段均完整可见，进度条无横向溢出，辅助技术当前步骤标记为「最终策略」。修改前六个宽度均发生裁切。生产构建及差异检查通过。测量与截图：`/private/tmp/fk793.g5slIt1z/`。
- 整体回顾：推进客户试点 UAT-04 的可读性，演示和现场办理均可直接辨认最终策略及责任角色。本轮只读查看本机合成申请；审批状态、会签权限、发布门禁和客户验收状态未变。

## 第794阶段 在运营台显示双来源核验通过的恢复观测

- 运营台仅在签收原件、受信签名及独立固定的双来源最终复验摘要均通过核验后展示恢复核验耗时。摘要没有耗时或其格式不符合证据合同，提示没有可展示的观测；签收待补、失败或仅核验单份签名时不显示数值。
- 214 项后端回归、50 项前端测试及生产构建通过。覆盖摘要无独立哈希、改字节、过期、签收原件不符及异常耗时等情况；展示使用合成材料，后端报告为 `/private/tmp/fk794.T07jZN3u/results.xml`。
- 整体回顾：运营人员无需打开工作流日志即可查看已核验的恢复观测；数值未改变签收或发布判定，不证明 RTO 或 RPO 达标。客户 GitHub Actions、真实 OIDC、远端备份恢复及独立签收仍待受控验收。

## 第795阶段 将后置签收待补材料按角色交接

- 同目标、同批次的后置签收缺项，在「准备客户接入材料」及 Markdown 导出中按负责角色列出材料与下一步。双来源最终复验执行人提供本批原始 JSON，独立复核人从独立渠道确认字节摘要；签收材料与信任配置分别交接。未知缺项只提示发布负责人核对，不展示原始诊断；跨目标、错批次不引用这些待办。
- 全部 372 项前端测试和生产构建通过。组件与 Markdown 导出覆盖分派、去重、未知项及跨目标隔离。
- 整体回顾：让实施团队能从同一份清单分派签收补件，保留独立确认的边界，发布门禁判定未变。客户 GitHub Actions、真实 OIDC、远端备份恢复及独立签收仍待受控实测。

## 第796阶段 区分双来源最终复验摘要的阻断原因

- 运营台及客户接入清单区分摘要字节与独立 SHA-256 不符、批次等发布范围不符、签收与归档原件不符、时间无效和过期。提示对应负责方和可执行的补救步骤，不展示原始工件值。摘要未通过核验时仍阻断。
- 147 项后端回归、377 项前端测试及生产构建通过。合成签名材料覆盖摘要变更、错批次、原件差异、未来时间、过期及旧格式。后端报告：`/private/tmp/fk796.PatqrNeg/results.xml`。
- 整体回顾：将签收失败转为可分派的排查项，减少误选材料或无效重跑，发布条件未变。客户 GitHub Actions、真实 OIDC、远端备份恢复及独立签收仍待受控实测。

## 第797阶段 用固定样本验证自动准入可独立复算

- UAT-01 使用自动准入的合成制造业供应商和固定模型、管线、规则集版本。同号重试复用原追踪和证据；换号执行有独立的追踪及整体证据摘要，输入、资产、结果摘要和完整决策一致，两份留档均可查询。直接查库确认未新建审批或额度台账，并按请求编号核对没有重复留档。原人工复核样本继续覆盖显式发起审批至授信台账，拒绝样本继续验证规则命中与零台账。
- 初验确认原审批样本为人工复核，因此单独选择已核对的自动准入样本；新增两份留档后，将最终只计总数的断言改为核对实际请求编号。修正后 SQLite 黄金路径 9 项通过（`/private/tmp/fk797.fcZYEGSz/sqlite-final.xml`）。隔离 PostgreSQL 17 的业务测试 180 项全部通过，其中包括同一黄金路径；业务、恢复、历史迁移三库结构检查和 9 项备份恢复测试也通过，确认集群已停止。报告：`/private/tmp/fk797.fcZYEGSz/postgres/summary.json`，对应单例见同目录 `postgres-business-execution.json`。
- 整体回顾：补上现场 UAT 对「同号重试」与「独立复算」的不同证据要求，且未改变审批、台账或发布门禁。执行报告为本机范围，工作区有未提交改动，报告明确未授权发布。下一步可用本机浏览器串联客户操作：固定请求执行、复算、分别下载两份决策引用，再校对 UAT 记录所需字段。客户 GitHub Actions、真实 OIDC、远端备份恢复及独立签收仍待受控实测。

## 第798阶段 在浏览器复验 UAT-01 决策引用

- 新增可重复运行的本机浏览器验收。从模型实验室带入稳健制造业样本和固定的模型、管线、两个规则集及八条规则版本。在接入沙箱预检、执行、同号重试、换号预检和执行，再查询原始历史记录。只允许脚本显式发起的三次合成决策执行，不调用审批写入接口。
- Chrome 使用真实本机前后端和新建 SQLite 演示库，7 项检查通过。两次独立执行的业务结果、输入、资产和结果摘要一致；追踪编号与整体证据摘要不同。两份下载逐字段对照执行响应，历史下载与首次下载一致。审批与额度台账前后无变化。报告和下载原件：`/private/tmp/fk798.EdMnFyaa/replay-5/`。
- 整体回顾：将第 797 阶段的服务端断言扩展到实施人员实际使用的页面和下载入口。报告固定为合成演示范围，客户业务验收和发布授权保持独立。客户 GitHub Actions、真实 OIDC、远端备份恢复及独立签收仍待受控实测。

## 第799阶段 在浏览器复验 UAT-03 拒绝路径

- 扩展决策浏览器验收脚本。客户经理有建单权限，在接入沙箱固定 `general@MCR-20260711-001`、`PIPELINE-GENERAL@1`、两个规则集和八条规则版本。合成拒绝样本实际命中「失信被执行记录大于阈值」（`SR-002 v1`），页面显示拒绝结论和命中证据，建议额度与账期均为零，且无发起授信申请入口。
- Chrome 连接本机前后端和独立 SQLite 演示库，拒绝路径和自动准入回归各 7 项通过。首次与历史下载逐字段一致，历史响应无关联申请，执行前后审批和额度台账清单一致。报告与下载原件：`/private/tmp/fk799.IsxijfY7/reject-3/`、`/private/tmp/fk799.IsxijfY7/approve-3/`。
- 整体回顾：客户验收人员可按同一套操作验证「为何拒绝」和「拒绝后未建单」，补齐 UAT-03 的浏览器证据。报告仅用于本机演练，发布门禁未变。客户 GitHub Actions、真实 OIDC、远端备份恢复与独立签收仍待受控实测。

## 第800阶段 用真实本机存档复验 UAT-05 比较引用

- 扩展现有评分卡浏览器验收。从独立 SQLite 演示库读取实际固化的双模型比较。刷新后重新进入决策规则，按比较编号选择原记录，核对独立快照 API 返回的编号与内容摘要；浏览器下载件与两侧模型和管线实际版本、共享快照及摘要、资产和比较证据摘要逐字段一致。
- Chrome 五项检查通过。合成回放实测 3 个样本、0 个标签，双方 KS 和混淆矩阵均无结果，页面明确为非监督稳定性证据，门禁保持阻断。评分卡试算和现行模型审批来源仍通过，未会签、未新增授信台账。报告与原件：`/private/tmp/fk800.pu6zvuil/journey-2/`。
- 整体回顾：补上以真实本机持久化记录验证下载和追溯的环节，客户试点可依同样步骤复查。没有扩大放行范围；真实客户标签、OIDC、远端备份恢复、客户 GitHub Actions 和独立签收仍待受控实测。

## 第801阶段 用实际台账复验 UAT-06 预警闭环和下载

- 新增可复跑浏览器验收。在迁移至 head 的隔离 SQLite 库通过黄金路径准备已会签生效的授信，再以风控经理从贷后页面登记合成回款事件、定位关联台账、确认接收和持续监控闭环。刷新后用审计身份查看关联合同申请、人员、时间与结论，后端预警与风险事件均已闭环，三项审计事件与同一预警对应。
- Chrome 7 项通过。下载原件逐字段匹配后端记录，未导出人员和自由文本；授信状态、批准额度、余额、账期和额度流水前后不变。报告和原件：`/private/tmp/fk801.K0scDxPi/run-2/`。初次运行已写入合成记录，保留在本轮专用库。
- 整体回顾：补齐真实本机预警从发现到审计交接的证据，以现有流程验证试点可用性。真实客户身份、客户 GitHub Actions、远端备份恢复及独立签收仍待受控实测；本轮未改变发布门禁。

## 第802阶段 保留就绪报告与摄取封套不一致的诊断

- 复现同一批次已签名的 OIDC 或备份封套与就绪报告读取的版本不一致时，命令行已有明确阻断原因，但平台接口投影丢掉了原因码。平台现保留固定原因码，并在发布看板、客户接入准备页和 Markdown 提示使用本批已校验的清单及对应封套重新生成就绪报告、再执行预检。另一个发布目标或批次不会收到该诊断，未知原因码不会被导出。
- 先复现后修复。隔离开发配置下，摄取、就绪报告、发布门禁、后端投影和客户复核交接共 366 项回归通过；前端 39 项通过，类型检查通过。模拟证据只用于本机回归，两种不一致场景均保持阻断。
- 整体回顾：补齐从摄取校验到客户交接的可操作诊断，未扩大放行范围，也不要求对有效原件重复执行真实依赖验收。客户 GitHub Actions、真实 OIDC、远端备份恢复和独立签收仍待受控实测；下一阶段继续核对真实执行失败的恢复指引能否保留到客户首次交接。

## 第803阶段 将客户执行失败项带入工作流交接摘要

- 执行适配器失败后，Job Summary 按既有白名单显示失败检查及固定处理建议，另列已明确标为未运行的检查。沿用 OIDC 退出细分和备份恢复前核对目标、另行授权的提示；不带入适配器原文或未知检查项。
- 三个本机子进程用例先复现、后通过：OIDC 刷新、工作区鉴权和备份恢复。三种失败均只保留本地脱敏摘要，禁止上传，不授权发布。相关 342 项回归通过。
- 整体回顾：本轮打通从实际执行入口到客户首次交接的诊断路径，保留独立授权和证据门禁。测试使用本机合成适配器；客户 GitHub Actions、真实 OIDC、远端备份恢复和独立签收仍须受控实测。下一步检查适配器均完成但上传前复核阻断时，能否准确区分执行结果和交付失败。

## 第804阶段 区分运行完成与上传前复核失败

- 来源 CI 仅在运行器实际返回完成后，将后续证据复核错误标记为 `upload_review`。运行摘要保留执行事实和固定原因码；交付仍禁止上传，不授权发布，前置异常不会被推定为已执行。
- 本机 208 项回归通过。实测 CLI 覆盖签名缺失、文件集合和类型异常、脱敏检查失败及清单无法解析，均保留执行事实、退出非零且不写上传许可；未输出原件或私密路径。已更新客户交接清单和发布手册。
- 整体回顾：客户可以按本次失败阶段处理证据，避免把运行完成误记为验收通过或未经确认重复恢复。客户 GitHub Actions、真实 OIDC、远端备份恢复和独立签收仍待受控实测。后续可检查正式工件已上传、候选接收请求失败时的交接路径。

## 第805阶段 确认候选接收请求已上传才提示交接

- 来源工作流在候选请求上传步骤报告成功后，额外核对有效的候选工件编号。缺少或无效的编号会令确认步骤失败；编号有效但缺下载链接时，仍可按本次 run/attempt 的工件名查找。摘要分别提示请求生成、上传或确认失败，并要求来源工作流成功后再交接。
- 本机 245 项定向回归通过，包含实际运行工作流的 Bash 片段，覆盖空编号、无效编号、生成失败、上传失败和有效编号下有无下载链接。接收端原有来源成功、执行范围及签名校验保持不变。
- 整体回顾：补上来源上传回执与客户交接之间的验证，未把正式工件已上传视为客户验收完成。客户 GitHub Actions、真实 OIDC、远端备份恢复和独立签收仍待受控实测。后续继续检查独立接收对同一次运行的错误定位和交接提示。

## 第806阶段 区分独立接收时的来源运行结果

- 独立接收先核对最新运行与固定尝试的身份及批准范围，再校验两者的状态，最后才查正式工件。保留 `run_not_successful`，通过固定的 JSON 状态和 Job Summary 区分等待原尝试结束、已结束但未成功、以及无法确认状态。两次读取的分类冲突时按无法确认处理；身份不符优先阻断。不回显 GitHub 原始状态字段。
- 本机 401 项定向回归通过，覆盖客户接收、来源 CI、续办、最终签收与交付验证。状态失败和身份不符均没有查询或下载正式工件，未写接收目录或工作流输出，也未授权发布。已同步更新交接清单和发布手册。
- 整体回顾：本轮减少接收方误用旧请求或把来源状态问题当成工件故障，补齐客户试点的证据交接，放行条件保持不变。客户 GitHub Actions、真实 OIDC、远端备份恢复和独立签收仍待受控实测。本机回归不代表客户验收，未提交或推送 Git。

## 第807阶段 最终复验保留续办与签收来源状态

- 最终交付复验保留 `run_not_successful` 和原有来源阶段，同时在失败 JSON 和 Job Summary 显示来源及固定建议。区分等待同一次运行、来源结束但未成功、状态无法确认；未知状态值和原始 GitHub 元数据不进入摘要。
- 280 项本机定向回归通过。新增的 CLI 回归覆盖两种来源各三种状态，检查退出非零、持久化 JSON 与命令行结果一致、摘要文本不泄露原始元数据、失败来源不查询或下载工件、发布授权和部署标志均为假。
- 整体回顾：客户交接现在可定位该查续办还是签收，并优先处理实际来源状态。未改变发布门禁。客户 GitHub Actions、真实 OIDC、远端备份恢复和独立签收仍待受控实测；未提交或推送 Git。

## 第808阶段 续办报告定位冻结交接与独立复核来源

- 续办接收两份固定工件时，失败 JSON 和 Job Summary 现在标明失败来源。运行未成功时保留固定状态和补正建议；运行身份不符时优先提示核对运行和尝试编号。外部返回的原始状态不写入摘要。
- 本机 277 项定向回归通过。两种来源各覆盖等待、未成功、无法确认和身份不符。测试确认失败来源只读取运行元数据，不查询或下载其工件，临时目录已清理，未调用依赖预检、未生成或允许上传续办包，仅保留脱敏诊断。
- 整体回顾：补齐客户证据摄取、续办和最终复验之间的来源诊断，让接收方能按阶段定位补正责任。发布门禁不变；真实客户 GitHub Actions、OIDC、远端备份恢复和独立签收仍待受控实测。本轮未提交或推送 Git。

## 第809阶段 统一发布链路的固定工件请求校验

- 续办两份请求、独立签收请求和最终复验两份请求统一复用初次接收的严格读取器。拒绝重复字段、超过 4 KiB 的输入以及无效 JSON，避免同名运行编号被后一个值静默覆盖。续办和最终复验保留失败来源。
- 358 项本机回归通过，新增 15 个 CLI 用例逐一验证五个入口和三种错误，确认在访问工件来源前阻断，未授权发布，诊断不回显测试原文。
- 整体回顾：本阶段收紧客户交接到最终复验的输入一致性。客户 GitHub Actions、真实 OIDC、远端备份恢复和独立签收仍待受控实测；本机回归不能替代外部验收。未提交或推送 Git。

## 第810阶段 拒绝原始证据及封套中的重复字段

- 复现 OIDC 登录与备份恢复检查先写失败、再写通过时，默认解析器保留最后一个值，原始摄取与封套复核均接受冲突结果。四个用例先失败后通过。适配器输出、预校验、摄取、封套生成、就绪检查、工件接收与冻结交接读取证据时统一拒绝各层重复字段。
- 533 项本机定向回归通过。冲突原件不会生成对应封套；已生成封套被加入冲突字段后，原摄取清单复核不通过。
- 整体回顾：本阶段消除签名前后对检查结果的歧义，直接保护发布证据可信度。客户 GitHub Actions、真实 OIDC、远端备份恢复与独立签收仍待受控实测。未提交或推送 Git。

## 第811阶段 最终签收和门禁拒绝冲突决定

- 用本机合成签名与 ZIP 复现：在已接受的记录或签名封套里先插入同名拒绝决定，重新固定 ZIP 摘要后接收器仍放行；直接读取冲突记录的最终门禁返回 signed_verified。三个回归用例修复前均失败。
- 签收接收、续办、最终复验、客户验收、独立复核、组包、归档、对账和门禁统一严格读取证据文件。412 项本机回归通过，包含有效签收的正向验证、两种冲突输入的阻断和接收临时目录清理。
- 整体回顾：确保客户决定只有一种解释，运输摘要不能替代内容校验。未授权发布或部署，未提交或推送 Git。客户 GitHub Actions、真实 OIDC、远端备份恢复和独立签收仍待受控实测。

## 第812阶段 受信签名目录拒绝冲突字段

- 三个本机用例复现固定目录哈希仍接受重名状态、转义等价的 keys 字段以及冲突目录下的签收。将严格 JSON 读取器移到 backend/evidence_json.py，目录与证据共用，保留脚本导入接口。
- 481 项本机回归通过。冲突签收目录在查询工件前被拒绝，无接收输出。整体回顾发现运营台仍单独解析签收文件，下一阶段校准其显示结论。客户受控验收仍待实测，未提交或推送 Git。

## 第813阶段 运营台与门禁一致识别冲突签收

- 本机复现冲突决定和已固定字节摘要的冲突复验状态仍显示 verified。运营台读取就绪报告、归档、签收原件和双来源摘要时改用共享读取器，两个用例均改为 blocked。
- 149 项本机回归通过，覆盖有效签收与阻断原因，另有一条 Starlette 测试客户端弃用提示。已更新客户试点手册。
- 整体回顾发现客户试点仍需受控 GitHub Actions、真实 OIDC、远端恢复及独立签收证据。本轮只验证本机判定逻辑，未触发发布、提交或推送。网页巡检还发现模型实验室长达十余屏，后续可优化结果与操作入口。
- 运营台新增签收材料无法核验时的排查指引，提示检查文件、重复字段和独立摘要，不显示底层错误码。前端运营中心 20 项测试通过。

## 第814阶段 隔离数据库业务与备份复验

- 运行 scripts.local_postgres_acceptance 并启用 --include-backup。全新 PostgreSQL 17 集群身份已核验，180 项业务测试、750 项子测试及 9 项备份恢复用例通过，无跳过。总报告 /private/tmp/fk814-local-acceptance/summary.json 记录集群已关闭。
- 整体回顾确认本机业务与恢复路径可复现。客户受控环境材料尚未提供，未将本机结果计入客户验收，未授权发布，未提交或推送 Git。

## 第815阶段 浏览器登录与摄取边界复验

- 使用 Chrome、本机合成身份服务和独立 PostgreSQL 17 验证三次登录及 PKCE 交换、一次刷新、一次退出、角色矩阵和租户隔离。六项检查通过，集群已停止。结果保存在 /private/tmp/fk815-oidc/summary.json。
- 试点和生产摄取均拒绝本机原件。整体回顾确认演练与客户证据保持隔离。客户身份服务、客户工作流、远端恢复和独立签收仍未实测，未提交或推送 Git。

## 第816阶段 模型实验室分区浏览

- 客户经理视图按结果概览、评分与模拟、风险指标、决策规则、治理发布切换。保留已挂载的表单和已有分区锚点。Chrome 1440 × 900 下相同样本默认页从 9584 像素缩短到 1443 像素。浏览器逐一切换五区、后退、返回模拟页核对输入值均通过。类型检查和 4 项前端测试通过。
- 整体回顾聚焦客户试点的授信解释路径。分区切换保留页面内输入，未新增跨刷新草稿存储。客户外部验收仍待受控材料。未提交或推送 Git。

## 第817阶段 授信审批差异展示与完整浏览器验收

- 在途申请显示本次评级和相对模型建议的额度、账期差异，来源编号、版本和摘要按需展开。实测合成样本 BB，申请与建议均为 123456.78 元，45 天较 15 天长 30 天。来源核对通过，390、1024、1440 像素宽下对比区域无水平溢出。前端类型检查及审批相关 24 项测试通过。
- 首次隔离验收因演示模块不再导出两个常量而在样本准备阶段失败。固定本机合成样本与开发身份后，Chrome 和 PostgreSQL 17 全流程通过，覆盖三份资料、两人会签、一笔台账和重复提交冲突。结果见 /private/tmp/fk817-credit-rerun/browser.json，集群已关闭。
- 回顾：将申请与建议对比纳入浏览器自动核验，模型建议不替代最终审批。本机演练不计入客户证据，客户受控工作流、身份服务、远端恢复和独立签收仍待实测。未提交或推送 Git。

## 第818阶段 受信目录按公钥指纹核对撤销状态

- 本机复现同一公钥使用另一编号后仍被信任。现在同一目录中的撤销与启用、退役中状态冲突会使目录失效，无论条目顺序或独立摘要是否匹配。不同公钥的正常轮换通过。
- 352 项回归通过，签收接收在访问工件前阻断。已更新试点手册。检查限于所提供的目录，不推断历史目录或客户密钥系统的实时状态。未提交或推送 Git。

## 第819阶段 客户预检拒绝冲突材料

- OIDC 元数据和运行环境身份响应、摄取清单、就绪报告及独立复核回执统一拒绝重复字段。受信目录失败提示补充同一公钥的撤销状态检查。
- 本机预检、CI 和摄取 270 项通过。模拟响应内的冲突值未进入报告。客户真实身份服务、远端恢复与独立签收仍待实测。下一步检查触发外部操作前的配置读取。未提交或推送 Git。

## 第820阶段 执行前检查客户适配器配置

- CI、命令行执行器、OIDC 浏览器配置快照、备份配置预检与适配器读取统一拒绝重复字段。执行器配置冲突在检查和执行两种模式均阻断，未执行适配器，诊断不回显原值。
- 303 项本机测试通过，包括 299 项常规验证、3 项因沙盒禁止 ps 而在本机复跑的中断清理验证、1 项显式启用的本机浏览器依赖检查。依赖检查未执行客户登录。未提交或推送 Git。

## 第821阶段 上传前复核摄取清单和执行摘要

- 执行后向摄取清单或执行摘要插入第二个租户字段，原有效值保留在末尾。两种冲突均在上传前阻断，报告保留适配器已执行的事实，不生成可上传标记，不回显注入值。上传前复核 7 项通过。
- 整体回顾确认本机配置、执行与上传复核均有冲突检查。当前进程未配置客户 OIDC、备份配置、受信目录摘要、工作流运行编号及最终复验摘要。未执行客户远端恢复、登录或独立签收，未提交或推送 Git。

## 第822阶段 从备份配置读取到恢复后业务核验

- 真实数据库验收原先直接传入字典，跳过了适配器配置读取。现在先验证冲突的恢复地址引用被拒绝，确认没有生成归档及恢复目录，再从有效文件载入配置，运行快照备份、恢复、附件和固定决策回放。PostgreSQL 17 业务测试 180 项、750 项子测试、9 项备份测试通过。本次本机恢复核验耗时 550 毫秒，报告见 /private/tmp/fk822-postgres/summary.json。
- Chrome 与本机合成身份服务完成三次登录和 PKCE 交换、一次刷新和退出，角色与租户隔离通过。报告见 /private/tmp/fk822-oidc/summary.json。两套数据库均已停止，试点和生产摄取均拒绝演练原件。
- 整体回顾确认本机证据生成与受控接收边界。客户工作流、真实身份服务、远端恢复和独立签收仍待受控实测。未授权发布，未提交或推送 Git。

## 第823阶段 运营台预检待办与模型迁移

- 将预检失败和未执行分组展示，按白名单提供恢复、登录和复核建议。无效报告、批次不匹配、重复行和非必需项不生成相应待办。后端 89 项通过，另有 Starlette 测试客户端弃用提示。
- 迁移前将 TypeScript 缓存放到临时目录，应用与 Node 配置检查均通过。Vitest 运营台 21 项通过。未运行本次全量 CI 或客户实测。
- 用户暂停原目标，要求本次提交并推送 GitHub，迁移到另一模型。仓库根目录 MODEL_HANDOFF.md 收录入口、历史验证范围和下一步。客户受控证据仍待提供。
