# Supplier Risk Agent Demo

用户操作、角色权限、指标工厂、规则中心、模型治理和 API 使用说明见
[《衡信客商信用风险与授信决策平台用户手册》](docs/用户手册_风控平台功能指南.md)。

交付前依赖与运行时矩阵见[依赖可重复性基线](docs/dependency-reproducibility.md)；首次客户受控接入请按[Customer Evidence handoff 清单](docs/customer-evidence-handoff-checklist.md)准备非敏感材料，并结合[客户试点发布手册](docs/customer-pilot-release-runbook.md)执行 `mode=check`。

交付负责人可先看[客户试点实施路线图](docs/customer-pilot-implementation-map.md)，按业务验收、配置、真实执行、来源接收、独立复核和最终交付安排负责人与前置条件；其中列明本机离线核对结果及尚缺的客户材料。

客户独立复核后可通过 `Customer Release Resume` 工作流续办同一发布批次：固定原交接包及独立回执的 GitHub 工件来源，保留 readiness 原字节，重新执行数据库/OIDC/运行时探针，再串联 bundle、归档、对账和最终门禁。需独立批准的两个 workflow ID、签名信任锚和可访问客户环境的 runner；不自动生成审批或执行部署。配置与边界见[试点发布手册 3.2.2](docs/customer-pilot-release-runbook.md#322-独立复核回传后的-ci-续办)。

首次接入可先运行 `scripts.customer_evidence_runner --check-config --config <配置文件>`，一次定位配置、适配路径及签名信任缺项，逐项给出脱敏修复建议。检查不执行适配命令或网络请求；真实执行失败摘要可定位已知 workspace 检查项，后续恢复动作仍保持停止。见[客户执行与首次排障](docs/customer-pilot-release-runbook.md#30-在客户受控-ci-执行适配命令并摄取本次输出)。

内置OIDC浏览器入口已接入同一离线预检，可提前发现配置、三账号凭据、Playwright/core或浏览器文件缺项；客户CI支持六项secret注入及所选commit内浏览器配置的字节核验。见[浏览器验收与接入](docs/customer-oidc-browser-acceptance.md#接入既有-runner)。静态预检通过仍不能代替真实登录验收。

PostgreSQL和本地附件可采用[内置备份恢复入口](docs/customer-postgres-backup-acceptance.md)，实际核对快照、附件、逐表内容、迁移及冻结决策回放。已接入离线配置/工具预检及标准CI的配置版本快照、URL secret映射与当前执行编号授权。目标须为已授权的独立空库，归档含业务数据并留在客户私有目录；失败不清库重试。本地演练使用独立schema，不能作为客户证据；S3、客户恢复时限、完整恢复后API及远端CI仍需实际验收。

恢复后的业务可用性可通过 [只读API与资料核验](docs/restored-business-api-verification.md) 检查：恢复前采集私有业务指纹，恢复后比较审批、评级、额度/账期、交易和授权下载正文；可显式选取信用报告和模型验证签发包，核对快照/签名一致性、固定版本、附件当前状态及实际正文，下载后复查变化。结果明确显示覆盖范围，未选对象不计通过。客户工具只发GET，成功资料/验证附件下载追加审计；本地opt-in专项另在合成恢复库验证用信、回款和新决策/审批，不生成客户通过证据或机构信任批准。

客户来源 CI 可直接采用 `Customer Evidence` 手动工作流：默认 `check` 只检查配置，明确选择 `execute` 后才执行受控适配程序；配置包含 backup 时还需显式授权。执行前只读核对实际 HEAD 及配置/公钥目录原始内容均属于所选 commit，未跟踪或发生漂移即阻断，不自动修改 Git。成功后仅上传固定脱敏工件，并用实际上传 ID/digest 生成候选接收请求。需管理员设置 `customer-evidence` 环境审批、批准代码/配置和客户 runner；不提供默认成功适配器，也不产生发布批准。见[受控来源工作流](docs/customer-pilot-release-runbook.md#302-采用-customer-evidence-受控来源工作流)。

来源 artifact 的 ZIP 路径也是固定合同：工作流选定的 `supplier-risk-agent-demo/customer-evidence-run/` 目录不应出现在 ZIP 内部，接收器只接受 `runner-summary.json`、`evidence/...` 及明确列出的可选交付文件。目录前缀、重命名、重复 basename 或额外文件会在接收阶段阻断，不能通过手工解包/移动来改变原始交付含义；这保证后续 archive/custody 的 filename 与当前路径可唯一对应。该路径检查只证明运输边界，不代表客户 OIDC、PostgreSQL、备份恢复或远端 Actions 已真实通过。

独立复核 handoff/resume 沿用同一 ZIP 路径合同：`customer-review-handoff` 只允许固定根文件和 `evidence/`，`customer-release-review` 只允许 `release-review.json` 及明确的可选记录，上传工作流选定目录不能成为 ZIP 前缀。`Customer Release Resume` 解包后会再次按 `handoff-manifest`、固定文件集合和 SHA-256 映射校验，路径漂移会在重新执行客户探针前阻断；这仍不代表复核人批准或客户外部依赖已通过。

handoff 的可选 kind（execution receipt/chain、runner summary、custody、runtime、联演和 SLA 等）与固定 basename 采用一一映射；如果未来扩展复用已有 basename，准备或验证会直接阻断，避免字典合并静默覆盖后把一个文件解释成另一个 artifact。

准备验收只校验其声明的已提供文件，production 技术门禁默认通过不代表客户已签收最终归档。最终包可在归档和对账完成后另行生成后置签收，通过 `scripts.final_release_acceptance` 或 gate 的 `--require-final-acceptance` 显式验证，并可要求独立锚定的受信 Ed25519 签名。新增独立 `Customer Final Delivery Verification` 工作流接收固定续办和签收工件并重新验证；受信密钥不自动证明签收人身份或授权。详见客户发布手册。

`scripts.receive_final_signoff` 可从明确批准的同仓库 GitHub workflow 接收固定 ZIP，并核对来源 ID、commit、摘要、签名与独立公钥目录哈希；它只负责接收和签名范围检查，不代表最终发布包已校验或客户已授权部署。

大型企业供应商/客户风险管理 AI Agent Demo。

筛查资料可通过版本化的 `scoring_json.input_contracts` 声明来源、单位、尺度与精确导入映射，经过租户独立复核后进入统一供数模板和受控补数。评分与筛查的同字段口径冲突会排除映射并提示修订；补数预览分别展示评分覆盖和筛查求值变化，正式决策保存固定版本的合同。配置说明见[筛查指标配置与发布](docs/indicator-configuration-governance.md)。声明不等于来源已核验或服务已接通。

在线模型输入预检：`POST /api/v1/decisions/input-readiness` 接收与同步 Decision API 相同的请求，由 `decision_api:execute` 身份调用，按当前租户固定目录解析资产，只读返回评分输入覆盖、硬缺失/无效字段、模型缺失值策略及独立的来源质量门禁结果。不执行评分，不创建灰度路由、决策或审批，不占用 request_id；预检之后输入、目录或策略变化时需重新检查。实际执行按最终路由资产重做检查，阻断返回 `422 DECISION_INPUT_NOT_READY`，成功将 `model_readiness` 和哈希冻结到 trace，并由 trace hash 进入最终证据。当前诊断仅覆盖评分与基础额度输入，不能替代规则表达式、外部指标覆盖或客户业务审批。

## 目标

实际管线规则执行新增 `rule-runtime-evaluation-v1`：各规则阶段的 `evaluation_evidence` 保存启用规则的命中与正常未命中、缺失输入、null结果、表达式/算术/比较异常，并记录停用规则及 first_hit 后未执行规则（`triggered=null`）。接入沙箱可下钻逐规则证据，历史记录没有该证据时不推定完整通过。除非单独配置业务门禁，异常仍按既有规则降级行为处理；非有限的标量表达式结果明确降级为无效输入。

规则输入依赖预检与评分输入分开显示：同一预检响应及执行 trace 的 `rule_readiness` 按固定管线、规则集和启用规则提取表达式变量，区分原始输入、模型配置和 `current_result` / `indicator_screening` 派生输入。静态检查不求值、不新增业务阻断，缺失、名称冲突、缺少前置阶段及无效表达式明确提示；风险筛查原始指标覆盖尚未计入。原始输入缺失时不猜测扁平变量对应的点路径，调用方自报的运行时结果不计为已验证。`rule_readiness_hash` 与 trace hash 共同保留诊断证据。

当前采用“双轨结构”：Streamlit 保留为可点击的售前演示端，FastAPI 作为生产化前后端分离的业务 API 基础。
新增的 React + TypeScript 前端位于 `frontend/`，作为生产化业务工作台入口。

演示端跑通以下客商风险管理流程：

1. 样本场景选择
2. 行业模板解释
3. 端到端演示流程
4. 客户演示脚本
5. 客户问题应答
6. 获客资产与试点工作台
7. 模型配置、人工复核和审计留痕

当前版本除模拟样本外，已加入从用户提供的标准信用报告提炼的英纳法广州原始企业样本；原始值、派生值、缺失字段和来源页保存在 `data/raw_enterprise_profiles/inalfa_guangzhou.json`，并预留企查查 MCP/API 与内部系统数据适配层。

材料增强型工商企业信用模型不再采用单层线性扣分：业务风险与财务风险分别按指标组运算并进入 6×6 矩阵，形成信用锚点后再合成外部信用与交易行为，最后执行风险规则调整。模型同时输出数据完整度、逐指标公式、局部指标敏感性，以及“申请额度、等级系数、收入承载、交易规模、强规则”最小约束形成的建议额度。方法与字段边界见 `docs/material-informed-credit-model.md`。

## Setup

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r supplier-risk-agent-demo/requirements.txt
```

第212阶段开发运行和持续监控共用样本数、成熟期、表现窗口、分群最低数及分类阈值的严格数值合同：数量/天数要求实际JSON整数，分类阈值要求0至1有限非布尔数值。前端两处均可编辑并保留未完成空白，明确0天成熟期/分类阈值0仍可保存；样本不足、概率缺失及表现窗口较短继续按实际证据降级或提示，不补造标签。旧非法运行不能新批准或绑定，旧非法监控计划记录执行失败而不生成开发证据；合法修复同时持久化JSON类型。

第211阶段验证门槛在请求、领域计算、策略保存/提交/发布、活动策略解析及固定证据的新批准/绑定/复验中共用严格合同：数值须有限、非布尔且在字段范围内，开关须真实布尔，未知字段及显式null拒绝。省略字段沿用默认值，明确数值0保留；门槛编辑清空为未完成并阻止保存/运行，自动机构默认策略按实际生效版本只读展示。旧非法配置不重封哈希，仍可驳回；配置哈希不证明语义有效。请求校验错误只返回位置、类型和说明，避免回传原始输入或NaN/Infinity导致500。

## Run

### Streamlit 演示端

From the repository root:

```bash
.venv/bin/streamlit run supplier-risk-agent-demo/app_credit_rating.py --server.port 8502 --server.address 127.0.0.1 --server.headless true --server.fileWatcherType none --browser.gatherUsageStats false
```

### FastAPI 业务接口

首次演示优先使用受约束的一键初始化命令。它只接受显式隔离的 SQLite 文件和 `--confirm-development-demo`，内部固定使用 development/dev、Alembic 和禁止自动建表；完成后会验证 3 个租户、42 条租户客商记录、201 项已发布指标、25 条规则、3 条管线，以及自动准入/人工复核/拒绝三类黄金路径。命令也会通过正常业务接口准备一笔带资料、评分和模型建议的合成申请，停在待会签。可在首页点「进入授信申请」查看，初始化不会代签或发放授信，重复执行不会创建第二笔演示申请：

```bash
cd supplier-risk-agent-demo
demo_database_dir=$(mktemp -d)
../.venv/bin/python -m scripts.bootstrap_sales_demo \
  --database-path "$demo_database_dir/platform-demo.db" \
  --confirm-development-demo > "$demo_database_dir/bootstrap.json"
```

初始化还会由两个不同的演示身份提交并复核「制造业供应商准入评分卡（合成演示）」。进入「指标配置 → 已发布资产 → 试算此版本」，载入稳健供应商或关注供应商。点「运行试算」可查看该版本的命中分箱、归一化权重和原分贡献，两笔合成样本得分分别为 900 和 446.67。评分卡绑定在草稿候选上，试算只输出评分。

用同一演示身份进入「决策规则 → 双模型并行验证」，可展开三笔固定回放，比较现行模型与评分卡候选的评级、准入、建议额度和账期，并查看候选的分箱。候选保持草稿；回放使用无标签合成样本，发布门禁显示阻断。重新初始化沿用同一份回放。

新建演示库的待会签申请使用同一笔「现行模型人工复核、候选模型禁入」的合成供应商，但来源只引用现行模型的存档决策。切换「授信审批人」，在申请内点「核对来源决策」，即可核对实际模型、管线和摘要是否与冻结引用一致。已创建的旧版演示申请会保留原来源；需要演示同一供应商的完整路径时，请新建隔离演示库。

初始化输出中的 `status` 必须为 `passed`。随后使用同一数据库及输出中的 `local_storage_path` 启动 API，并以同源 `/api/v1` 启动前端：

```bash
export APP_ENV=development
export AUTH_MODE=dev
export AUTO_CREATE_SCHEMA=false
export DATABASE_URL="sqlite:///$demo_database_dir/platform-demo.db"
export STORAGE_BACKEND=local
export LOCAL_STORAGE_PATH="$demo_database_dir/platform-demo.db.uploads"
../.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

```bash
cd frontend
VITE_AUTH_MODE=dev \
VITE_API_BASE_URL=/api/v1 \
VITE_API_PROXY_TARGET=http://127.0.0.1:8000 \
npm run dev
```

服务启动后可对前端同源代理执行只读 smoke；该命令只发起 GET，不创建决策或业务数据。令牌只从环境变量读取，非本机 HTTP 会被拒绝，客户远程目标必须使用 HTTPS：

```bash
RISK_PLATFORM_SMOKE_TOKEN=dev-integration \
../.venv/bin/python -m scripts.smoke_running_workspace \
  --base-url http://127.0.0.1:5173/api/v1 \
  --expected-tenant-id tenant-demo-hengxin \
  --expected-auth-mode dev
```

评分卡、候选回放和审批来源可以用同一份初始化报告进行[浏览器验收](docs/local-browser-smoke.md#评分卡到审批来源)。

需要逐步排查时，也可以手工执行迁移和各类种子。以下路径由 `mktemp` 创建，不会覆盖现有业务库：

```bash
cd supplier-risk-agent-demo
export APP_ENV=development
export AUTH_MODE=dev
export AUTO_CREATE_SCHEMA=false
export VITE_AUTH_MODE=dev
demo_database_dir=$(mktemp -d)
export DATABASE_URL="sqlite:///$demo_database_dir/platform-demo.db"
../.venv/bin/alembic upgrade head
../.venv/bin/python -m scripts.seed_tenant_registry
../.venv/bin/python -m scripts.seed_counterparties
../.venv/bin/python -m scripts.seed_indicators
../.venv/bin/python -m scripts.seed_rule_center
../.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

现有 `data/platform.db` 是早期自动建表演示库，其 Alembic 版本标记与实际表结构存在漂移。不要对该库直接执行 `alembic upgrade head`：先做备份和 schema 差异核对，在副本上制定补齐/迁移方案并完成恢复演练。全新隔离库可以从空库正常升级到当前 head。

API 启动不创建任何表，也不运行迁移；设置 `AUTO_CREATE_SCHEMA=true` 或其他非 `false` 值会拒绝启动。配置缺失时默认使用 `APP_ENV=production`、`AUTH_MODE=oidc`，缺少 OIDC 配置会在启动前报错，不会回退到开发令牌。

前端也默认使用 OIDC，演示角色切换只在显式 `VITE_AUTH_MODE=dev` 构建中出现。正式前端需按 `frontend/.env.example` 配置公开客户端 authority、client ID 和 `/api/v1` 同源代理，并在身份提供方登记当前域名的 `/auth/callback`、`/auth/logout-callback` 重定向地址。前端默认 API 地址为 `/api/v1`；OIDC 模式仅接受该精确值，显式设置其他地址时在请求前报错，既有使用绝对地址的部署须先配置同源反向代理并重新构建。开发模式仍可显式指定其他地址。静态服务器须将这两个路径回退到 `index.html`。后端的 `OIDC_ISSUER`/`OIDC_AUDIENCE` 必须与提供方签发的 access token 一致，并将租户、客户端和角色声明登记到平台；前端 PKCE 登录不代替后端的签名、受众和租户授权校验。令牌与 PKCE 状态只存于当前标签页的 `sessionStorage`，不使用持久本地存储；会话过期且无 refresh token 时要求重新登录。正式 IdP 联调和端到端退出仍需在客户环境验收。

本地 Vite 开发可在 `frontend/.env.local` 设置 `VITE_API_PROXY_TARGET=http://127.0.0.1:8000`；浏览器仍通过同源 `/api/v1` 访问，生产构建不要设置该变量，正式环境应由反向代理提供 `/api/v1`。

通知渠道的正式出口、原始字节签名、接收方幂等和持久化投递租约见 [通知 Webhook 安全与恢复](docs/notification-webhook-security.md)。运行新投递代码前需在经批准的目标库完成 `0117` 迁移；不得直接升级存在历史漂移的默认业务库。

通知密钥不接收明文，只保存环境变量引用。轮换使用 `POST /api/v1/notifications/channels/{channel_id}/rotate-secret`，会递增密钥代次、停用渠道并要求重新测试；轮换后的正式渠道必须重新启用，旧预检不会继续生效。

开发种子命令可重复执行，只创建缺失的演示数据，不改变 schema；要求 `APP_ENV=development` 和显式隔离 `DATABASE_URL`，拒绝默认 `data/platform.db` 及 SQLite URI 目标。生产环境应由租户开户流程写入正式身份映射。所有 OIDC 令牌必须包含已登记的 `tenant_id`，客户端标识取 `client_id`，未提供时兼容标准 `azp` 声明；租户、成员关系或客户端停用后，访问会在进入业务接口前被拒绝。

启动后访问：

- OpenAPI 文档：`http://127.0.0.1:8000/docs`
- 健康检查：`http://127.0.0.1:8000/api/v1/health`
- 就绪检查：`http://127.0.0.1:8000/api/v1/health/readiness`（只读检查数据库连通性、Alembic 迁移头和密钥 provider；生产环境数据库不可用、迁移版本落后或未知 provider 返回 503，开发环境迁移版本落后标记为降级；不会执行迁移或建表）
- 工作区诊断：`http://127.0.0.1:8000/api/v1/health/workspace`（需要有效租户身份，只返回环境/认证模式、当前租户与客户端、数据库类型和迁移状态；不返回连接串、凭据或业务数据。前端桌面侧边栏使用该结果显示实际接线，便于识别页面接错 API、数据库或身份模式。）
- API 根路径：`http://127.0.0.1:8000/api/v1`

平台租户控制面使用 `/api/v1/tenant-admin/tenants`。仅平台管理员可以分页查看和开户租户、暂停/恢复租户、维护成员授权、创建/停用 API 客户端及调整配额；更新操作必须提交当前 `row_version` 和变更原因，所有前后值写入哈希审计链。接口不接收明文密钥，只允许保存密钥服务引用和不可逆指纹，并保护当前平台租户、当前管理员成员关系及当前登录客户端不被自我停用。

商业产品包与租户授权使用 `/api/v1/tenant-admin/product-packages` 和 `/api/v1/tenant-admin/entitlements`。平台管理员可将指标、评分卡、模型、规则、规则集和管线组合为带环境范围、调用配额及到期阻断策略的版本化产品包；产品包发布和客户授权开通分别执行四眼复核。授权激活会原子初始化或更新租户资产目录、暂停包外目录、同步 API 客户端 QPS/并发任务/日处理量配额，并冻结产品包、目录与配额快照及激活哈希。升级、降级和续期通过新授权替代旧授权保留完整台账；暂停、终止、到期、环境不匹配或请求包外资产时，运行时解析会明确拒绝。尚无任何授权历史的存量演示租户暂时保留 `implicit_compatibility`，可通过 `TENANT_ENTITLEMENT_STRICT_MODE=true` 关闭兼容。

租户用量账本位于“租户与产品 → 用量与对账”。平台从封存的同步决策、异步任务、组合评级、回放和文档记录重复聚合 UTC 日账，而非使用前端展示统计；异步任务按提交时 `total_count` 计量，避免其执行产生的决策记录被重复计费。`POST /api/v1/tenant-admin/usage/refresh` 刷新指定租户日账，`GET /api/v1/tenant-admin/usage/summary` 返回月度汇总与逐日证据，`POST /api/v1/tenant-admin/usage/statements` 生成不可覆盖的版本化月度对账快照，`GET /api/v1/tenant-admin/usage/statements/{id}/export.csv` 导出固定证据。该快照明确为对账证据而非税务发票；当前异步任务已实际执行日项目数、并发和 QPS 门禁，同步 Decision API 的全局日限额仍只计量、尚未强制。

授权生命周期由独立后台任务自动处理。任务按 UTC 五分钟窗口生成稳定键，将已到开始时间的排期授权激活，将到期授权持久归档为 `expired`，并在同一租户存在多个逾期排期时只保留最新一项、终止旧排期。每次执行写入 `tenant_entitlement_lifecycle_runs`，保存触发来源、逐租户动作、成功/失败计数和稳定证据哈希；单租户失败使用嵌套事务隔离，不会阻断其他客户。失败运行会向平台管理员和目标租户模型管理员发送严重通知，必须先在“租户与产品 → 运行控制”确认异常，才能发起补偿重试；恢复后原故障事实保留，相关通知自动闭环。授权有效期门禁不依赖调度任务：即使后台任务尚未把状态归档为 `expired`，运行时仍会立即阻断已过期授权。

本地手工运行授权生命周期调度：

```bash
cd supplier-risk-agent-demo
../.venv/bin/python -m backend.jobs.tenant_entitlement_lifecycle
```

生产环境可由 Kubernetes CronJob、systemd timer 或 Celery Beat 每 5 分钟调用同一命令；存在未隔离失败时命令以退出码 `2` 通知基础设施。运行控制 API 为 `GET /api/v1/tenant-admin/entitlement-lifecycle/status`、`POST /api/v1/tenant-admin/entitlement-lifecycle/scan`、`GET /api/v1/tenant-admin/entitlement-runs`、`POST /api/v1/tenant-admin/entitlement-runs/{id}/acknowledge` 和 `POST /api/v1/tenant-admin/entitlement-runs/{id}/retry`。

租户模型与规则资产目录使用 `/api/v1/tenant-assets`。指标、评分卡、模型、规则、规则集和决策管线继续保留为只读平台基线；每个租户可建立显式目录，选择跟随平台活动版本或固定已发布版本。开启租户覆盖后，模型管理员可从固定平台基线创建私有 JSON 配置草稿，由不同的风控经理或审批人独立复核，批准后以 `tenant-vN` 优先解析。目录暂停会直接阻断解析；没有授权历史和显式目录的存量租户暂时使用 `implicit_platform_default` 兼容回退。目录清单返回 `governed`、`blocked` 或 `implicit_compatibility` 授权模式；每次解析返回来源作用域、资产编号、版本、配置哈希和独立解析哈希，目录与覆盖生命周期写入目标租户自己的审计链。

在线单笔评级、审批选模与评分、组合批量评级、同步 Decision API、异步 Decision Job 和 Champion/Challenger 治理回放已统一使用租户运行时资产解析器。模型内评分卡绑定会替换为当前租户解析后的评分卡，管线依赖的规则集与规则也按同一租户目录解析；显式请求的平台版本与租户有效版本不一致时返回 `ASSET_VERSION_NOT_ALLOWED`，不能绕过固定目录或租户覆盖。运行前会冻结模型、评分卡、管线、规则集和规则的版本、来源、目录/覆盖编号及 `resolution_hash`，评级运行、组合批次、同步执行、异步任务、双模型比较和发布包回放均保存完整资产证据与 `assets_hash`；异步任务执行时只读取入队快照，不受后续发布影响。`GET /api/v1/decisions/contract` 与沙箱示例按认证租户返回当前可执行版本，并支持将 `tenant-vN` 版本原样用于管线和规则版本请求。

同步 Decision API 支持在 `input_evidence.counterparty_import_batch_id` 中声明已提交的客商导入批次，并用 `require_quality_evidence` 要求在模型执行前强制通过数据质量门禁。平台客商可自动识别最近一次有效导入来源；直接 JSON 输入必须显式绑定批次，并同时校验主体归属、当前画像与冻结批次是否一致。通过后，`counterparty-master-v1` 合同版本、`counterparty-import-quality-v2` 报告哈希、预检哈希及独立 `input_quality_hash` 会写入 trace、审计摘要和最终证据链；缺少、陈旧、跨租户或被篡改的来源返回 `DECISION_INPUT_QUALITY_REQUIRED`。非严格请求仍可用于沙箱调试，但响应明确标记“输入质量未绑定”，不能据此宣称客户数据已经验收。

“租户与产品 → 输入质量门禁”由平台管理员配置租户的 `decision-input-quality-policy-v1`：默认模式和供应商准入、企业评级、额度、账期四个场景均支持 `observe/required`，未列出的场景继承默认模式。`PATCH /api/v1/tenant-admin/tenants/{tenant_id}/decision-input-policy` 要求租户 `expected_row_version` 与变更依据，保存后立即生效并写入前后快照审计；它是现有平台管理员控制项，不宣称已具备四眼发布流程。Decision contract `2026-10-10-r2` 返回当前策略版本与哈希，调用方只能收紧，不能通过传 `false` 降低平台门禁。执行 trace 固化平台模式、调用方模式与最终模式，策略完整性异常返回 `503 DECISION_INPUT_POLICY_INVALID`；历史幂等结果不随策略变更重算，尚未执行的批量项目按执行当时策略校验。

历史回放数据集、不可变快照、发布包回放、双模型比较和比较例外均按认证租户隔离。接口不接受客户端指定租户；相同数据集编码和相同源数据可以由不同租户独立固化，跨租户列表、快照、比较和例外统一按不存在处理。快照、比较与例外使用租户复合外键约束所有权，证据哈希包含租户和冻结资产图；模型变更、评分卡开发及信用校准通过快照编号读取时也会复核租户归属。Alembic `20260915_0090` 负责历史归属回填、证据重封印和结构升级，有跨租户重复编码时会阻止有损降级。

租户级 Champion/Challenger 灰度发布使用 `/api/v1/model-governance/rollouts`。模型管理员只能从已通过门禁或已获有效例外的固定快照双模型比较创建策略，平台同时冻结比较证据哈希以及双侧模型、评分卡、管线、规则集和规则资产图；策略须由另一名风控复核人批准后才能进入排期或生效。在线评级、组合评级、同步 Decision API 和异步 Decision Job 使用 `SHA-256(tenant_id + policy_id + counterparty_id) % 10000` 稳定分桶，并为每笔请求保存策略哈希、脱敏分流键哈希、桶位、选边、固定资产和结果证据。显式指定模型、管线或规则版本时绕过灰度，异步任务在入队时完成选边，运行时不因策略变化重新路由。观察窗口按 Challenger 失败率、相对延迟增幅、评分分布 PSI 和准入分布偏移执行自动保护，越过阈值会将策略切回 Champion；在线样本没有成熟结果标签时证据等级明确为 `unlabeled_online`，不生成虚假的 KS 或混淆矩阵结论。

灰度周期扫描使用 `../.venv/bin/python -m backend.jobs.tenant_rollout_scan`，生产环境应每五分钟由 CronJob、systemd timer 或 Celery Beat 调用。任务按租户和 UTC 五分钟窗口生成幂等键，自动激活排期策略、评估新增在线样本，并在观察期结束后停止 Challenger；未达到最低样本量会明确标记“在线证据不足”，不会宣称候选模型验证通过。每租户运行记录保存于 `tenant_rollout_scans`，扫描失败以退出码 `2` 提醒调度基础设施，并向本租户模型管理员和风控经理发送站内严重通知。自动熔断同样发送两类角色通知；事故执行“确认 → 提交整改 → 不同人员独立复核关闭”，保留原策略 `rolled_back` 状态与评估证据，关闭事故不会自动恢复候选流量，重新上线必须创建并复核新策略。租户端 API 为 `GET /api/v1/model-governance/rollouts/scans`、`POST /api/v1/model-governance/rollouts/scan` 和 `POST /api/v1/model-governance/rollouts/{id}/incident`。

租户监控快照生成使用 `../.venv/bin/python -m backend.jobs.tenant_monitoring_snapshot`，生产环境建议在灰度周期扫描完成后每小时调用，或由事件调度器在标签批次核验完成后触发。任务只处理当前生效且未过期的灰度策略，自动选择租户当前已发布标签口径，为 Champion/Challenger 各生成一条由已封存路由与已核验结果标签推导的幂等快照；无足够成熟事件/非事件样本时证据等级保持 `non_supervised`，不会虚构 AUC、KS 或混淆矩阵。自动快照先进入 `draft`，提交人和独立复核人必须分离，审批发布后才可绑定监督评估；发布快照可由非原审批人撤回，撤回会保留原哈希和原因。任务按租户隔离身份运行，单租户失败不会污染其他租户，存在失败时退出码为 `2`。人工补证可调用 `POST /api/v1/model-governance/rollouts/{id}/tenant-monitoring-runs/generate`，但必须具备 `models:review` 权限并指定冻结标签口径和截止时间；查询仍使用 `GET /api/v1/model-governance/rollouts/{id}/tenant-monitoring-runs`。

监控门禁使用 `../.venv/bin/python -m backend.jobs.tenant_monitoring_gate_scan` 定时扫描每个租户、策略和模型版本的最新已发布或已撤回快照，也可由复核人员在治理页手工触发。门禁基于策略冻结的 Challenger 失败率、延迟增幅、评分 PSI、准入分布偏移阈值，并可配置最低 AUC/KS，输出 `accepted`、`at_risk`、`blocked`、`evidence_stale`。无标签、样本不足或指标不可测统一保持 `at_risk`，不会提升为正式监督证据；超阈值、运行失败或快照撤回为 `blocked`；证据哈希变化为 `evidence_stale`。异常按模型管理员和风控经理去重通知，状态恢复或新快照替代后自动闭环。正式模型再接受只允许绑定 `accepted` 的租户监控门禁，历史未固化门禁字段的记录仍可读取，但每次读取都会重新计算当前门禁。

监控差异可从快照台账登记为独立处置工单。工单冻结比较双方、证据哈希、差异载荷和 `diff_hash`，按门禁状态自动分为一般、关注或重大，并设置责任角色和处置期限。负责人执行重算时，系统使用原快照的观察截止时间、标签定义、模型版本和策略资产重新读取租户路由与已核验标签，只生成新的 `draft` 快照，不覆盖原证据；重算人不能提交最终处置结论，须由具备 `models:review` 权限的独立人员选择接受变化、数据问题、计算问题、模型漂移、调整阈值政策或新证据替代。未关闭的重大工单会阻止关联原快照或重算快照发布。无标签重算仍保持 `non_supervised`，只能支持诊断结论，不能因人工处置升级为监督证据。

模型治理页通过 `GET /api/v1/model-governance/risk-review-queue?template_key={model_key}` 提供统一风险复核队列。队列不新增可漂移状态表，而是实时汇总风险接受到期、在役再接受续期、每个策略/模型版本的最新监控门禁异常和未关闭监控差异工单；按 `P0` 证据失效、`P1` 门禁阻断或重大差异、`P2` 逾期、`P3` 待独立处置/临期/诊断观察、`P4` 计划处理稳定排序。每项返回责任人或责任角色、模型版本、期限、证据等级和页面操作锚点；差异证据被篡改会实时升级为 `P0`，工单关闭或门禁恢复后自动离队。`non_supervised` 项在界面明确显示为非监督诊断证据，不代表正式验证通过。

监控差异工单 SLA 由 `GET /api/v1/model-governance/rollouts/monitoring-diff-cases/sla-dashboard` 实时计算，并在模型治理页以跨策略、跨模型运营看板展示待办总数、临期、逾期、严重升级、未分派、待独立处置和重大工单，以及按策略/模型版本的工作量和优先处置队列。SLA 分层不新增状态表：重大工单临期阈值 6 小时、逾期 4 小时升级；关注工单临期 24 小时、逾期 12 小时升级；一般工单临期 48 小时、逾期 24 小时升级。`POST /api/v1/model-governance/rollouts/monitoring-diff-cases/sla-scan` 会按阶段向责任人/责任角色、风控经理和平台管理员逐级发送去重通知，状态变化或工单关闭后自动结案旧通知。生产环境可每小时调用 `../.venv/bin/python -m backend.jobs.tenant_monitoring_diff_sla_scan`；任务逐租户隔离，任一租户失败返回退出码 `2`，建议使用 CronJob、systemd timer 或 Celery Beat 调度。

当前 API 覆盖：

- 租户客商主数据的列表、正式分页检索、活动/归档筛选、创建、乐观锁更新、逻辑归档和变更历史（`GET /counterparties/{id}/history`），以及材料样本原始数据与来源追踪（`GET /counterparties/{id}/raw-profile`）；
- 客商 JSON/CSV 两阶段批量导入：`GET /counterparties/import-contract` 提供版本化标准字段、类型、枚举、单位、用途与质量门禁；`POST /counterparties/imports/precheck` 冻结原文、字段映射、重复策略、逐行回执和批次质量报告，`POST /counterparties/imports/{id}/commit` 复验数据合同、质量报告、预检哈希及存量版本后原子提交。单批最多 500 行、2MB，任一错误会阻断整批写入；`GET /counterparties/imports/{id}/receipt.csv` 下载中文行级回执，`GET /counterparties/imports/{id}/correction-draft` 将阻断批次安全复制为新修正草稿。金额字段合同单位为人民币元，平台不隐式推断或换算来源单位。
- 客户回放数据质量绑定：`GET /rule-center/governance/replay-data-sources` 只列出当前租户已提交的客商导入批次，并重新校验质量报告哈希、预检哈希和质量门禁。固化快照时可绑定批次、验证用途及业务口径引用；平台校验每个回放主体属于该批次，并生成 `replay-validation-readiness-v1`。只有已脱敏、质量证据通过、标签与观察时间完整且业务口径已确认的样本才标记为客户监督验证候选，其余明确降级为非监督证据。Champion/Challenger 默认要求绑定质量证据，不能用未验证数据生成可上线比较结论。
- 客商导入字段映射模板通过 `/counterparties/import-mapping-templates` 新建、查询、乐观锁更新和逻辑归档；模板按租户隔离并将前后快照写入哈希审计链，企业客户身份不可见。
- 企业数据按批次幂等接入，拆分为字段级不可变事实，保存值哈希、来源优先级、证据定位、时效状态和冲突状态，并形成当前有效值视图与字段血缘。
- 字段冲突支持“提议候选值 → 独立审核 → 生效/驳回 → 新证据自动重开”的治理闭环，裁决不会修改或删除原始导入事实。
- 治理字段按版本化映射规则转换为模型输入，提供覆盖率、必需字段、超期/冲突、内部交易完整度和自动决策门禁，并把字段 ID、运算公式及输入快照哈希固化到每次评级运行。
- 模型列表、单户评级、组合批量评级和指标运算链；组合批次冻结模型快照、逐户评级运行、结果哈希、跳过原因和评级/准入/风险分布，并形成待复核风险队列。
- 单指标敏感性分析；
- 审批申请创建、查询、校验与逐环节流转。
- 审批中的模型选择、可信评分、建议额度与账期自动编排；
- OIDC/Keycloak 身份认证、RBAC 权限和客户数据范围；
- 按模型逐项列示客户资料，左侧提供可点击的状态导航，以绿色标记符合、红色标记缺失、黄色标记待核验或预检问题；支持上传、历史资料关联申请、五项检查、补充/驳回、四眼复核、文件哈希和 S3/MinIO 兼容存储；核验要求补充时自动生成退补任务，绑定企业、审批单和资料类型，连续保留 V1/V2/V3 替换版本、失败检查项、补交次数与最终处理人，未关闭任务不能误用其他资料替代。退补会自动把审批单切换为“待补件”并暂停主流程 SLA；替换版本被驳回时任务重新开放，不形成流程死路；同一审批单最后一个补件通过后恢复原审批环节并重新计时。每次重传后自动比较最近两个版本，列示预检项趋势、主体字段变化、已解决/遗留/新增异常和人工复核建议；新版未重新识别出旧版异常字段时仍保持待核对状态。自动预检会辅助识别文件完整性、资料分类与企业主体线索。macOS 演示环境可通过本机 Vision 对图片及扫描版 PDF 前 5 页执行离线 OCR，输出企业名称、统一社会信用代码、法定代表人与有效期字段及置信度；其他环境会安全降级为人工核验。OCR 不替代人工核验，只有已核验资料可推动审批流转。
- 八阶段审批页提供当前步骤操作指引，明确办理角色、当前登录身份、具体操作、完成条件、下一流转角色和阻断原因；演示环境可从指引直接切换至建议办理身份，并保持当前审批单上下文。
- 全站使用统一页面地图和功能分区语言：每个工作台在首屏列示当前任务、功能区域、登录角色和操作提示；内容卡片通过顶部色带、标题导轨和留白区分业务域，主要动作、辅助操作与风险操作使用不同按钮层级。审批办理区、资料承接/核验/上传区、模型五段运算区和贷后额度/复评/风险/控制区均采用独立视觉边界，复杂页面的吸顶导航不会被顶部栏遮挡。
- 授信审批申请队列提供在途、待我办理、SLA 风险和补件处理摘要，可按企业名称、申请编号、当前环节和办理范围组合筛选；队列按超时、即将超时、当前身份可办理和截止时间排序，并明确显示当前责任角色、个人认领人及筛选后仍保留的右侧详情上下文。已完成、已拒绝或已撤回申请不再提示切换角色办理。
- 基于第三方风险排查参考表形成 185 项、15 类企业风险指标池；指标工厂提供数据库版本化定义、模型级指标选择与权重、受限 AST 派生表达式、依赖拓扑排序、发布审计和 v2 优先/v1 回退的收紧层接入，并输出 1—3 分计算规则、数据完整度与逐项计算轨迹。种子脚本另保留 32 项未激活科创健康分草稿，待口径治理后发布。
- 科创模型按原始评价表提供基础 100 分、加减分、额度分档、19 项可调指标、11 项准入/财务门槛及 CFDA 新药研发企业增长率豁免。
- 运营中心提供覆盖审批、补件和贷后的全域 SLA 扫描、角色催办通知、运营驾驶舱与扫描审计；一次扫描同时处理审批/补件时限、认领租约回收、授信到期/复评/高使用率预警、控制条件逾期升级及通知去重，并统一返回工作流通知、贷后预警和任务升级数量。自动调度按 UTC 五分钟窗口生成稳定任务键，同一窗口被多实例或基础设施重试拉起时只执行一次，下一窗口自动恢复为新运行。人工、自动和恢复扫描均在执行前原子获取数据库全局租约并记录开始轨迹，后台每 60 秒续租，完成或失败后由同一执行释放；不同页面、服务实例和后台任务不能同时进入扫描事务。冲突的人工请求返回当前执行来源、处理人和开始时间，冲突的自动任务安全跳过并保存去重审计。治理台自动轮询执行状态，显示发起时间、来源、操作人、最近心跳、续租次数和保护剩余时间；心跳超过 120 秒标记延迟、超过 300 秒标记失联，10 分钟无结果进入预警，但心跳中断 30 分钟才允许自动接管。运营管理角色也可在预警后填写进程核验原因受控释放。执行台账可按全部、执行中和异常证据筛选，逐次展开来源、处理人、耗时、终止原因及按哈希链还原的完整审计事件；读取台账时重新计算每个事件的内容哈希，并核对唯一根事件与父级指针连续性，形成当前终端哈希，异常时定位到具体事件并区分内容篡改与链路断裂。运行过程按批次检查所有权，失锁进程会回滚未提交写入并留下终止证据。扫描异常会先完整回滚业务事务，再以独立失败根事件记录安全错误类型，并向运营和平台管理员各发送一条去重严重告警；后续自动扫描成功后，调度健康恢复、未关闭失败告警自动闭环并留下恢复审计。具备扫描权限的运营人员也可在失败运行行内填写原因，沿用原任务键受控重试；服务端会校验失败记录、恢复状态和角色权限，重试次数、处理人、原因及结果进入同一失败审计链，已恢复任务禁止重复执行。扫描治理台复用哈希审计链展示成功、失败与人工恢复历史，分开标记人工、自动和重试来源，以自动调度心跳判断从未接管、执行阻断、超过 15 分钟未运行和疑似漏跑，避免人工点击或人工恢复掩盖后台任务停摆；同时逐次对比新增通知、预警和升级任务，突出风险产出突然上升的运行。首次补件由客户经理负责并设置 48 小时时限，客户重传后自动转交风控经理并重启 24 小时复核时限。补件创建、重传、驳回重开、核验完成和审批恢复均即时向责任角色投递通知，通知携带结构化任务入口，可一键定位审批单或补件任务并自动标记已读。运营处置台支持人工催办、在具备实际处理权限的角色间转派、1—72 小时合规延期、乐观并发控制及最近处置历史；人工催办至少间隔 30 分钟，单任务最多延期 3 次且累计不超过 168 小时。
- 统一个人待办中心按当前登录角色汇总审批环节、补件、贷后控制条件与控制条件延期审批任务，按升级处置、已超时、即将超时、正常及截止时间顺序排列。审批进入待补件后不再重复显示暂停中的审批任务；补件待上传时由明确责任角色主办、企业客户协作，重传后自动从上传方队列移交风控复核队列。任务可由具体人员认领、续期或释放；认领租约为 4 小时，过期后立即停止阻塞其他处理人，并在周期扫描时自动回收和写入审计链。贷后任务则按执行/督办/审批角色系统直派，不允许误走认领接口；延期完成审批、控制条件完成闭环后会自动移出队列。每项待办均可直接进入对应审批单、补件或具体贷后控制条件上下文。
- 团队任务控制塔面向风控、审计、运营和平台管理员展示全部审批、补件与贷后任务，分别汇总已认领、待认领、系统直派、过期占用、时限风险、角色负载和个人负载。审计人员只读；仅运营和平台管理员可填写业务原因后监督释放有效占用，原处理人、租约到期时间、释放人及原因进入哈希审计链。系统直派任务不可释放，运营人员可直接定位授信及具体控制条件进行监督。
- 任务通知同时支持角色广播和个人定向投递；个人消息按可信登录主体隔离，同角色其他人员不能查看或标记已读。运营人员可从团队控制塔填写原因后催办具体认领人，也可对贷后控制和延期审批等系统直派任务催办当前执行/升级角色；两类催办均要求业务依据，同一任务 30 分钟内不能重复催办。角色催办会广播给对应风控经理、授信审批人或平台管理员，点击后直达具体授信控制条件；催办人、任务版本、接收角色、原因和通知编号全部写入哈希审计链。认领租约剩余 30 分钟时自动提醒本人，过期回收后通知原认领人。
- 最终策略按模型评级、准入策略和建议额度自动匹配授权层级：500 万元以内低风险申请进入标准单签，500 万至 2,000 万元或需加强复核的申请进入风控+审批双签，超过 2,000 万元或高风险申请进入风控+两名独立审批人的委员会三签。会签严格顺序流转，同一人员不能占用多个席位；已签人员不再收到或认领后续席位，且只有最后一名有权审批会签人可以提交最终策略。每次签署、否决、处理意见和主体身份均进入审批时间线与哈希审计链。
- 授信授权策略已从代码常量升级为独立版本化策略中心：可配置标准/加强额度边界、评级集合、准入策略集合和各层级会签席位，执行草稿、提交、创建人/审核人分离、独立发布和陈旧基线门禁。候选策略会在现有多模型客商组合上重算授权层级，输出样本覆盖、3×3 层级迁移矩阵、上/下迁额度、新增会签工作量和逐户触发原因；样本量、覆盖率或计算完整性未达门槛时禁止提交审核。策略配置与影响评估分别使用 SHA-256 封印；每笔申请形成额度建议时冻结策略版本、配置指纹、授权层级和席位，不因后续策略发布而改变在途会签要求。
- 多策略情景实验室在同一企业组合、模型配置和评级结果快照上并行测算 2—5 个授权策略。界面内置宽松、基准、审慎三情景，横向展示标准/加强/委员会分布、总会签席次、户均会签、控制强度指数及迁移矩阵，并可将任一结果带入策略草稿。系统仅标识工作量最低和控制强度最高的情景，不自动推荐风险偏好。
- 授权策略影响评估同步生成结构化变更审阅包，逐项对比额度边界、低/高风险评级集合、加强/禁入策略、三层会签席位及层级说明，展示变更前后值和趋严、放宽、混合或中性方向。差异结果随组合影响一起冻结并进入影响评估哈希；方向由显式治理规则辅助判定，只为审核提供证据，不自动替代风险偏好决策。
- 授权策略支持安全恢复到内置基线或任一已停用的已发布历史版本。恢复不会直接切换生效指针，而是由服务端读取并校验历史配置、记录恢复来源、基于当前生效策略重新计算组合影响，生成全新的恢复草稿；草稿仍须提交并由不同人员独立审核发布。当前已生效配置、草稿、驳回版本和不存在的来源均不能作为有效恢复操作。
- 授权策略审核支持“立即生效”与“预约生效”两种发布方式。预约版本在到达有效时间前保持非生效状态，同一时间只允许一个待生效版本，其他立即发布或并行排期会被阻断；到期扫描幂等切换唯一生效指针并记录实际激活时间、停用时间与执行主体。审核角色可填写业务原因取消排期，取消人、时间、原因及原有效时间完整进入审计链。
- 策略到期扫描使用调用方提供的 `run_key` 实现调度幂等，并持久化空跑、成功激活和安全阻断三类运行台账；重复任务键直接返回原运行结果，不会重复切换。配置完整性、影响评估或生效基线异常时保留原生效策略，记录结构化错误，并向模型管理员、风控经理和授信审批人分别发送去重的严重告警。策略中心展示当前待生效版本及最近运行记录，统一呈现切换前后版本、执行时间和阻断原因。
- 策略激活阻断进入 `待确认 → 已确认待处置 → 已关闭` 的异常闭环。同一待生效策略的连续阻断运行归并到一个主异常，不重复制造待办和严重告警；责任人确认并填写核查结论后，才可使用独立运行键幂等重试。成功激活会自动关闭同一策略的全部未结异常及关联告警。若基线条件已不再适合发布，已确认异常允许在预约时间之后终止排期，并以“取消排期”方式关闭异常。确认人、说明、重试来源、关闭方式、关闭运行和乐观版本号均持久化并进入哈希审计链。
- 授权策略提供可由 CronJob、systemd timer 或 Celery Beat 直接调用的自动调度任务。任务按 UTC 五分钟窗口生成稳定运行键，重复拉起只返回原运行结果；阻断时以非零退出码通知基础设施。策略中心同步计算自动调度心跳、下一预计扫描时间、预约逾期秒数和空闲/正常/待关注/逾期/阻断状态。
- 每个数据库授权策略版本均可生成只读审计证据包。服务端一次聚合策略快照、冻结影响评估、生命周期审计链、关联激活运行、运行审计链与角色告警，并逐项复验配置/影响指纹、四眼分离、事件完整性、运行结果一致性和异常闭环。证据包使用可复算的 SHA-256 稳定封印（生成时间不参与哈希），前端支持查看核验结果与下载 JSON，审计人员无需人工拼接多张台账。
- 审计人员可任选两个数据库策略版本生成带独立 SHA-256 封印的跨版本证据对比，统一查看配置趋严/放宽方向、生命周期事件、激活运行、未结异常、新增失败项和已恢复核验。下载后的 JSON 可在无数据库、无网络环境使用命令行工具复算包哈希和全部内嵌审计链；若同时提供从独立可信渠道保存的原始哈希，可完成外部锚定复验，避免把可自行重算的普通哈希误当成数字签名。
- 风控经理或审计人员可将某一时点的完整策略证据包签发到服务端可信锚点台账。平台冻结原始 JSON，封印策略版本、schema、包哈希、原始完整性结论、签发主体与时间；同一策略同一包哈希幂等登记。后续实时审计链变化不会覆盖历史快照，而锚点元数据或冻结包被改动时会立即显示登记失效。
- 可信锚点支持不可逆撤销，不通过删除或覆盖历史记录实现。撤销人与原签发人必须分离，撤销原因、主体、时间及前后哈希进入同一审计链；平台分别展示“登记技术完整”和“当前可作为可信来源”，已撤销锚点仍可下载追溯，但不得继续用作外部可信哈希。
- 每个可信锚点均可下载带独立 SHA-256 封印的核验回执。回执冻结核验时点、锚点可信资格、撤销元数据和审计链终端检查点，并可与冻结证据包离线交叉复验；已撤销或登记异常的锚点即使回执本身未被改动，也不能通过可信资格门禁。回执只证明生成时点的状态，后续使用前仍须复查最新撤销状态。
- 通用审计事件具有强制租户归属和显式 `tenant/platform` 作用域。业务事件只能从载荷、复合业务编号或已落库业务对象解析唯一租户，归属冲突或无法判定时拒绝写入；模型、评分卡、规则、授权策略、租户管理和全域调度事件归入平台内部租户。租户、作用域与事件正文共同参与 SHA-256 链式封印，同一聚合编号可由不同租户建立互不相连的链，审计查询始终按登录租户过滤。
- 已撤销锚点在冻结包技术完整且原始业务完整性通过时，可由区别于原签发人和撤销人的第三名授权人员显式换发。换发创建新的活动锚点，不恢复或覆盖旧记录；新锚点封印替代来源与换发原因，旧记录反向显示替代锚点。同一策略同一证据包始终只允许一个活动锚点，普通重复签发不能绕过换发治理。
- 模型草稿编辑、全样本影响评估、独立审核、版本发布与回滚。
- 模型目标样本验证、等级偏差、高风险召回、风险排序、数据完整度、发布硬门槛和 PSI 待测状态（`GET /model-governance/validation`）。
- 跨期评分分布 PSI、AUC、KS、Brier Score、实际/预期事件率偏差及验证证据等级；内置代理数据明确标记为演示用途，不计作正式违约证据。
- 真实到期结果按“来源 + 外部观察编号”幂等接入，经独立风控核验证据后才计入样本；已核验样本达到 30 条、2 个季度、事件/非事件各 5 条后才替换代理数据进入正式回溯。异常指标形成带责任人、SLA、整改、独立复验和审计链的监控问题。
- 单批最多 500 条结果数据，逐条返回新增、幂等或拒绝；周期监控按运行键幂等执行，保存指标快照并向模型管理员、风控经理分别投递治理通知。异常问题可关联模型重校准草稿。
- 结果数据可按导入任务编号持久化对账，记录预期/实收数量、数量差异与逐行回执；模型监控计划支持月度/季度频率、时区、启停、下次运行时间和乐观版本控制，外部定时器可安全触发到期计划扫描。
- 完成最终审批后，可生成信用评级与授信决策 PDF；报告冻结模型版本、评级运行、最终策略、资料指纹、来源追踪和审批轨迹，业务快照与 PDF 分别使用 SHA-256 封印，下载前强制复验。
- 最终审批自动对比模型建议与人工决策，结构化登记额度、账期、准入策略和监控频率偏差；非一致决策必须说明原因，风险放宽必须补充控制措施，并形成组合偏差看板。
- 最终审批原子生成授信台账、额度占用/归还、贷后复评、到期与高使用率预警。
- 贷后台账可发起续授信：复用已核验企业主体，对营业执照、章程、法人身份、股权/受益所有人和有效资质等静态可信资料按独立时效窗口承接，对财务、征信授权和业务资料强制提交最新版本并重新独立核验；同一来源授信只能存在一笔在途续授信，重复请求按幂等规则返回原申请。续授信通过后，旧台账关闭、实时已用余额转入新台账、新额度生效在同一事务中完成，并保留新旧审批、授信和资料血缘；批准额度不得低于需承接余额。
- 续授信发起时冻结原额度、已用余额、账期、评级、准入策略、监控频率和有效期基线；贷后台账与审批页面统一展示“原授信 → 本次申请 → 模型建议/最终决策”差异。申请额度低于当前已用余额会在发起环节直接阻断，避免无效申请流转至最终审批才失败。
- 续授信同时冻结发起时未结预警、严重预警、活跃风险事件及前三项风险事实，形成独立风险复核基线。贷后台账和审批页会明确区分“历史未捕获、未见未结风险、存在一般风险、存在重大风险”四种状态，并在重新评分后并列展示本次评级，避免续期动作掩盖原授信风险。
- 续授信进入模型选择后必须由风控经理形成独立风险复核结论，可选择风险已排除、落实控制措施后推进或建议拒绝，并留存复核依据、控制措施、责任人、时间与风险快照哈希。评分及最终策略提交都会重新读取来源授信的最新风险状态；复核后如有新增或处置风险，原结论自动失效。若在最终策略阶段重新复核，已完成的授权会签同步重置，审批人必须基于最新风险重新签署。
- 续授信风险结论现已贯穿授权、最终策略、信用报告和贷后执行：要求落实控制措施的申请至少升级加强授权，建议拒绝的申请强制升级委员会授权；最终审批若偏离拒绝建议，必须登记特别审批理由和补偿措施。批准时承接的每项措施会在同一事务内生成贷后控制条件，进入任务雷达并由风控经理逐项登记执行证据、完成时间和审计轨迹；拒绝申请不会误生成贷后任务。
- 贷后控制条件具备独立 SLA 与分级升级：截止后自动形成专项预警，逾期 1—6 天由风控经理督办，逾期 7 天升级授信审批人，逾期 30 天升级当前业务租户运营人员，并向当前督办角色发送可直达贷后台账的去重通知。专项预警不能绕过条件台账单独关闭；条件完成后，关联预警在同一事务内自动闭环。任务雷达可按逾期控制条件筛选，并展示剩余天数、逾期天数、升级层级和责任边界。
- 控制条件无法按原计划完成时，风控经理可申请 3—30 天受控延期，单项最多批准 2 次且累计不超过 60 天。申请冻结原截止日、拟延期日、业务原因和申请人身份，并通知授信审批人独立审批；申请人不能审批自己的申请。批准后原子更新截止日、重置当前升级层级并闭环原逾期预警，驳回则保持原时限和预警不变；待审批延期不会阻止条件提前完成，条件完成时申请自动取消。申请、批准、驳回、取消及关联通知全部持久化并进入审计轨迹。
- 贷后管理将授信、预警、复评、到期和使用率统一转换为任务雷达，支持按企业、审批单、授信状态和任务范围筛选，并按严重预警、状态异常、复评/到期、高使用率和最近任务日期排序；每笔授信明确列示当前风险、责任角色、下一动作、完成条件及当前身份可用操作。
- 多来源风险事件幂等接入、预警处置，以及授信冻结、解冻、压降和关闭控制。

### React 业务前端

先启动 FastAPI，再在另一个终端运行：

```bash
cd supplier-risk-agent-demo/frontend
npm ci
npm run dev
```

客商中心提供正式的单户新建、编辑和逻辑归档工作台，展示资料完整度、数据来源、乐观版本、画像哈希与最近变更；保存发生并发冲突时自动加载最新版本，避免覆盖他人修改。另提供 JSON/CSV 文件读取、标准字段合同、字段映射、重复策略、逐行预检、批次质量门禁和显式原子提交工作台；预检报告展示必填映射覆盖率、必填值完整率、无效率、未映射字段、聚合问题及独立哈希，失败时不会写入部分客商。

访问 `http://127.0.0.1:5173/`。当前前端包含风险总览、客商中心、八阶段授信审批、模型实验室、可信资料中心、运营监控和贷后管理。客商中心支持按模型和客户/供应商范围运行组合批量评级，回看历史批次的评级分布、待复核、禁入、贷策收紧、建议额度与跳过样本，并把逐户策略结论映射到客商清单；还可展开材料样本，查看三年财务原始值、外部基准、数据缺口、风险命中和逐份材料来源。缺失的内部订单、应收和逾期数据明确标为“待接入”，不会被解释为零风险。模型实验室既支持原有“指标扣分 → 维度得分 → 权重汇总”链路，也支持“指标分箱 → 分层子模型 → 业务财务矩阵 → 风险规则调整 → 额度约束”的工商企业模型，支持单指标影响模拟，以及模型草稿、组合重算、审核发布和回滚。模型治理看板按目标行业样本计算覆盖率、标签覆盖、等级偏差、高风险召回、风险排序一致率和数据完整度；样本量、计算覆盖、标签量或计算完整性未达到硬门槛时，候选版本只能保存草稿，不能提交发布。跨期看板计算 PSI、AUC、KS、Brier Score 和实际/预期事件率偏差，并展示基线期、观察期、样本量和证据等级；演示代理标签始终附带限制说明，正式上线必须替换为真实逾期、违约或损失观察数据。贷后工作台展示授信余额、使用率、额度流水、复评计划、风险事件和预警处置，可按权限冻结、解冻、压降或关闭授信。运营监控展示环节分布、SLA 分级、扫描状态和按角色隔离的站内催办通知。本地开发可在页面右上角切换角色，后端仍会独立执行 RBAC、客商范围与审批环节权限校验。

企业风险指标池支持逐项数据补充与证据复核：客户经理、企业客户或风控人员提交实际值、截止日期和证据来源，独立复核后才进入模型计算。生效数据保留版本、数值哈希、复核人和审计事件，并纳入选模与评级数据快照，防止审批期间静默替换指标值。

生产构建检查：

```bash
npm run typecheck
npm run build
```

### 本地开发身份

只有显式设置 `APP_ENV=development`、`AUTH_MODE=dev` 才允许使用本地演示身份，所有业务 API 都需要 Bearer Token。Swagger 页面点击 **Authorize** 后可输入以下令牌：

- `dev-client`：客户账号，只能上传和查看绑定企业资料；
- `dev-manager`：客户经理，可创建和推进审批；
- `dev-risk`：风控经理，可评级、审批和查看审计；
- `dev-model-admin`：模型管理员；
- `dev-approver`：授信审批人；
- `dev-approver-peer`：第二独立授信审批人，用于委员会级四眼会签；
- `dev-auditor`：审计追溯、可信锚点签发与独立撤销角色；
- `dev-operations`：运营值班，可运行 SLA 扫描并接收升级催办；
- `dev-admin`：本地全权限管理员。

例如：

```bash
curl -H 'Authorization: Bearer dev-risk' http://127.0.0.1:8000/api/v1/auth/me
```

生产环境必须设置 `AUTH_MODE=oidc`，并配置 Keycloak/OIDC 的 issuer、audience 和 JWKS 地址。角色可来自令牌的 `roles`、Keycloak realm roles 或客户端 roles。
`APP_ENV=test/staging/production` 均禁止开发令牌；未知或空的环境/认证模式会拒绝启动。非开发环境要求 issuer、JWKS 使用不含账号信息的有效 HTTPS 地址，audience 不能为空。当前 React 前端仍为演示认证入口，标准构建成功不代表已具备生产登录；OIDC 登录、令牌续期及演示/生产前端隔离安排在后续生产基线阶段。

审批流转按当前环节校验角色，操作人只取自已认证身份；客户端提交 `expected_row_version`，过期版本返回 HTTP 409。每次创建申请都会生成独立申请编号，同一客商可以发起多次授信申请。

审批、模型快照、评级运行和审计事件均已通过 SQLAlchemy 持久化；审计表以强制租户键隔离查询与哈希父链，平台治理事件使用独立内部租户。本地未设置 `DATABASE_URL` 时使用 `data/platform.db`；生产环境应使用 PostgreSQL 并通过 Alembic 管理结构变更。

### PostgreSQL 与数据库迁移

本地启动 PostgreSQL：

```bash
cd supplier-risk-agent-demo
docker compose up -d postgres
cp .env.example .env
```

加载环境变量后执行初始迁移：

```bash
export DATABASE_URL='postgresql+psycopg://risk_user:risk_password@127.0.0.1:5432/risk_platform'
../.venv/bin/alembic upgrade head
```

#### 真实 PostgreSQL 业务与恢复回归

`tests/test_postgres_business_regression.py` 验证完整企业授信黄金路径、冻结/到期回款与结清生命周期、续授信实时余额及预警/任务衔接、额度压降即时预警、并发决策转审批、额度交易/续授信/压降/复评并发一致性、风险事件并发重发与内容冲突、预警重复确认及确认/处置竞争、控制条件延期/审批/完成与预警确认竞争、旧扫描与条件完成/延期审批竞争及后台受控恢复、台账扫描与回款/复评/续授信/关户竞争、并发资料下载审计、真实 `pg_dump`/`pg_restore` 后的证据一致性与新增决策/审批，以及历史迁移升级、回退再升级。默认测试会跳过此模块；质量工作流在独立 PostgreSQL 17 服务中执行完整套件。黄金路径与 SQLite 共用同一套 API 断言，PostgreSQL 入口明确检查实际引擎方言，使用 Alembic 迁移后的表，不自动切换数据库或建表。下载审计场景也纳入原执行证据必需项，缺失该项时门禁拒绝，不只信任passed标志。

完整授信场景覆盖固定模型/管线决策、资料上传与复核、补件、评级、授信建议、必要会签及最终额度/账期落地，并核对实际持久化的租户、审批、评级和来源决策证据关联。额度落地后继续验证占用与回款、重复交易只记一次、旧版本和超额交易被拒绝、无权限角色不能操作，最后从新查询核对余额和账期。合成资料的人工复核与开发角色只用于自动化测试，不构成客户业务审批。

九种额度并发场景覆盖不同交易号争抢额度、同号重复占用、同号不同金额，以及生效/冻结/到期三种状态下的不同交易号争抢回款和同号重复回款。测试仅在真实ORM写入前同步两个独立会话，不替换SQL或业务结果；核对只有一笔实际交易、余额不超限或为负、版本只递增一次、授信状态/有效期不被回款改写、审计链连续且无多余事件，以及高使用率预警的产生/消除。相同内容同号竞争返回同一交易的幂等结果；其他冲突返回409，调用方应刷新余额与版本后再决定是否提交。审计提前flush与预警更新均包含在交易的异常回滚范围内。

续授信增加四种真实交错场景：来源台账占用/回款先提交，以及续授信先提交。测试在双方读取来源版本后暂停其中一方的真实ORM写入，让另一独立请求完成提交；失败方应返回409，提交前后数据库快照必须一致，不能留下孤立的新授信、审批完成状态、偏差、交易、预警或审计。来源交易先提交时刷新后重试续授信，承接该笔交易后的最新余额；续授信先提交时旧台账关闭，未入账的竞争交易不能追记到旧台账。成功交易的原号核对仍返回原流水，不会向旧台账或新台账重复记账。完整顺序回归还验证审批在途期间先占用再回款、发起时快照不变、新旧台账汇总守恒和审计链完整。

该专项会清理源库业务数据，只能使用一次性测试集群。提前创建同一服务、同一用户下三个不同的测试库：源库先执行 `alembic upgrade head`，恢复库和历史迁移库必须为空。不要使用演示库、客户库或共享开发库。示例连接使用专用测试端口，需按实际隔离集群调整：

```bash
export APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false PYTHONPATH=.
export DATABASE_URL='postgresql+psycopg://platform@127.0.0.1:56439/platform_regression'
export POSTGRES_RESTORE_DATABASE_URL='postgresql+psycopg://platform@127.0.0.1:56439/platform_restore_regression'
export POSTGRES_MIGRATION_DATABASE_URL='postgresql+psycopg://platform@127.0.0.1:56439/platform_migration_regression'
export POSTGRES_TEST_BIN='/absolute/path/to/postgresql/bin'
../.venv/bin/python -m alembic upgrade head
RUN_POSTGRES_TESTS=1 ../.venv/bin/python -m scripts.postgres_business_evidence --output /absolute/path/to/new-attempt/postgres-business-payload.json
```

`POSTGRES_TEST_BIN` 必须包含可执行的 `pg_dump` 和 `pg_restore`，客户端版本须兼容服务端；CI 使用 `POSTGRES_TEST_CONTAINER` 指定 PostgreSQL 服务容器 ID，在容器内运行工具。缺少恢复或迁移连接时对应测试会跳过，因此验收需确认当前全部必需场景通过、没有跳过（现142项，包括33项验证附件/模型治理并发及48项治理故障、冲突、响应和提交确认场景）。工具子进程通过环境变量接收连接凭据，不把密码放入命令参数。

模型签发、撤销、换发、独立验证、提交和发布遇数据库异常时返回脱敏503，提示先核对当前状态与审计。成功操作在提交前构造响应，提交后不再查询响应；提交确认丢失仍可能已经落库，不自动重试或清理已提交产物。用途、HTTP含义和验证边界见[模型验证一致性说明](docs/model-validation-attachment-consistency.md)。

发布证据使用上面的执行入口，不再手写 `passed=true`。入口只执行固定完整模块，采集每项测试的setup/call/teardown及子测试结果；跳过、排除、仅收集未运行、预期失败/意外通过、清理失败、重复报告或缺失必需场景都不能通过。直接使用pytest仍可用于诊断，但其退出码0不证明恢复/迁移已执行。输出路径必须为新文件，失败尝试也保留原结果，不能覆盖旧证据；证据只保存测试标识、阶段状态及计数，不包含断言正文、连接串或业务资料。运行该入口仍须明确设置 `RUN_POSTGRES_TESTS=1`，且源库数据清理和三个库隔离要求与原专项相同。

质量工作流对成功及失败结果都沿用既有封套和上传步骤；`pilot_readiness` 会独立复核逐项记录、计数及授信/并发/恢复/迁移必需覆盖，报告同时展示实际通过和跳过数量。旧的仅含布尔通过值或缺少当前必需场景（包括验证附件下载/撤销/扫描竞争及提交失败）的PostgreSQL业务证据会被拒绝，须在当前版本重新执行并封套化，不会自动升级为已通过。采集结果证明的是本次本地或CI测试执行，仍需现有封套的提交、租户、发布批次与签名校验。

恢复使用单事务，先拒绝已有表、视图、序列或额外用户 schema 的目标。备份前通过完整黄金路径产生已审批额度、评级、资料及占用/回款记录；恢复后核对迁移头、可检测结构、全部 ORM 表行数、决策/审批证据，以及评级、模型快照、额度、交易、资料的完整记录。独立进程读取恢复后的已完成审批和账期，继续用信、幂等重试及回款，再执行新增决策与幂等审批；源库及源附件不得受到这些操作影响。

`pg_dump` 只备份数据库，附件需单独备份并恢复到独立对象目录。专项以临时本地存储验证：只恢复数据库时附件下载404；同样长度但内容损坏时409；按数据库大小和SHA-256正确恢复后才可下载，并核对响应正文与指纹。下载接口会在返回正文前执行这两项完整性检查，失败不返回文件或成功指纹头。此测试不证明客户S3恢复、备份时间点一致性、加密、保留策略或RPO/RTO。

恢复库与迁移库测试后保留，重新运行必须重新分配空库；失败也应核查目标状态，不直接覆盖。历史回退只用于隔离演练，不能据此批准业务库降级或保证任意历史数据都可逆。

此结果只证明本地或 CI 合成数据的 PostgreSQL 流程，不代替客户备份策略、真实 OIDC、恢复时限、租户验收或发布批准。没有设置这些专项环境变量的默认全量回归应在独立进程中运行，避免绑定到测试 PostgreSQL 源库。

### 容器化试点部署

项目提供 API、迁移任务和静态前端镜像的最小 Compose 拓扑。它不会把默认 `data/platform.db` 打进镜像，启动顺序固定为 PostgreSQL 健康、Alembic 迁移成功、API 健康后再提供前端入口：

```bash
cd supplier-risk-agent-demo
cp .env.example .env
# 将 OIDC_*/VITE_OIDC_* 改为试点环境的真实值
# 本地 Compose 默认使用 risk_platform/risk_user/risk_password；正式环境必须由 secret manager 注入 POSTGRES_DB、POSTGRES_USER、POSTGRES_PASSWORD
docker compose up --build -d
docker compose ps
```

浏览器入口为 `http://127.0.0.1:8080`，前端容器探针为 `/healthz`，API 通过同源 `/api/v1` 反向代理。Compose 的 PostgreSQL 端口只绑定 `127.0.0.1`，不接受外部网卡连接；API 镜像使用 `/api/v1/health/readiness` 作为健康探针，数据库不可连接时不会被标记为健康；环境变量密钥 provider 会返回 HTTP 200 的 `degraded`，用于明确区分试点可运行与生产密钥就绪。`migrate` 是一次性服务，迁移失败时 API 和前端不会启动；正式环境仍应将数据库密码、OIDC 配置和 webhook 密钥放入平台密钥服务，而不是提交 `.env`。

容器化配置只证明启动拓扑和边界已固化，不等于已经完成真实 IdP、备份恢复、容量压测或生产网络策略验收。

### 试点/生产发布门禁

GitHub Actions 的 `pilot-readiness` 会把 PostgreSQL、Compose、OIDC、运行中工作区只读 smoke 和备份恢复证据汇总为 `pilot-readiness.json`。普通 push/PR 只生成报告，不会因为客户环境证据尚未上传而阻断开发；在手动发布检查中勾选 **enforce release gate** 后，才执行失败即阻断的门禁：

```bash
../.venv/bin/python -m scripts.pilot_release_gate \
  --report pilot-readiness.json \
  --target pilot       # 或 production
```

`pilot` 允许 Compose 密钥 provider 处于明确的 `passed_with_degradation`，`production` 不允许任何试点必需证据降级，并且必须包含备份恢复证据。门禁只消费已有报告，不会重新运行测试、迁移数据库或修改业务数据；缺失、过期、篡改或状态不一致的报告均不能通过。

readiness 报告本身也有默认 7 天有效期。即使报告历史状态为 `ready`，超过有效期后发布 gate 会阻断，运营页显示“报告已过期”；必须重新生成证据汇总，不能通过长期挂载旧报告维持 ready 状态。

readiness 原文只保留逻辑 evidence 文件名和固定的 `evidence-dir` scope，不会把执行机绝对路径写入 CI artifact 或客户交付包；运营 API 还会进一步过滤签名公钥和原始 payload。

手动发布 workflow 会在上传 readiness、preflight、bundle 和 archive 前运行 `scripts.verify_release_artifact_safety`，阻断明显的绝对路径、token、secret、password、private key、cookie、authorization 和连接串字段。该检查是交付物防泄露护栏，不替代客户 DLP、KMS 或人工安全审计。

客户环境证据必须使用结构化 payload，再通过 `scripts.evidence_envelope` 封套化。模板位于 `docs/evidence-templates/`：OIDC 证据必须覆盖登录、PKCE callback、token refresh、logout、角色矩阵和租户隔离；workspace smoke 必须只读验证 HTTPS 同源代理、租户/client scope、OIDC、PostgreSQL、迁移 head、客商读取和 Decision contract；备份证据必须覆盖备份生成、校验和、恢复完成、迁移头校验和决策冒烟。模板中的 `passed=false`/`not_run` 只是填写起点，不能直接作为验收证据；禁止写入 token、cookie、client secret、数据库密码或业务明细。

先在客户受控环境生成脱敏 workspace payload。令牌只从指定环境变量读取，不会写入输出；pilot/production 会拒绝 localhost、HTTP、DEV、SQLite 或目标环境不一致：

```bash
../.venv/bin/python -m scripts.smoke_running_workspace \
  --base-url https://risk.customer.example/api/v1 \
  --expected-tenant-id <tenant-id> \
  --expected-auth-mode oidc \
  --target pilot \
  --token-env RISK_PLATFORM_SMOKE_TOKEN \
  --output customer-evidence-payloads/workspace-smoke.payload.json
```

客户环境可在上传前执行：

```bash
../.venv/bin/python -m scripts.validate_customer_evidence \
  --kind oidc \
  --input oidc-e2e.payload.json \
  --output oidc-e2e.json \
  --source customer-sandbox \
  --commit-sha <tested-commit>
```

`--kind backup` 用于备份恢复证据，`--kind workspace --target pilot|production` 用于已生成的 workspace smoke payload。命令会先校验 schema、必需检查项、目标环境和敏感字段键名，失败时不会生成输出文件；成功后直接生成 readiness 可消费的 envelope。

客户受控 CI 需要执行测试而不只是上传既有文件时，可使用 `python -m scripts.customer_evidence_runner --config <customer-config.json> --output-dir <new-attempt-directory>`。入口按配置执行 OIDC/workspace/backup 适配命令，校验本次全新输出，再调用同一摄取与签名合同；任一超时、非零退出、错误租户/版本或无效输出都阻断，不交付部分通过的 envelope。workspace 可直接使用 `scripts.customer_workspace_adapter` 复用已有 HTTPS 只读 probe；OIDC 单步表单可接入 [内置真实浏览器适配器](docs/customer-oidc-browser-acceptance.md)，PostgreSQL与本地附件可接入 [内置备份恢复适配器](docs/customer-postgres-backup-acceptance.md)。多步 MFA/联邦、S3及托管备份继续使用客户适配工具。本地合成演练采用独立 schema，不能作为客户验收证据。production 在执行前要求签名密钥、受信公钥目录和独立 hash。配置模板为 `docs/evidence-templates/customer-evidence-runner-config-v1.json`，完整接入说明见 [客户试点 Runbook](docs/customer-pilot-release-runbook.md#30-在客户受控-ci-执行适配命令并摄取本次输出)。执行摘要还必须携带带时区且顺序正确的 `started_at/finished_at`，并与 intake manifest 生成时间保持合理漂移；它不是 execution receipt 或发布批准，PostgreSQL 探针与独立复核仍按原流程进行。

客户 CI 完成后可通过 `python -m scripts.receive_customer_artifact` 按固定 run/attempt/artifact ID 和 ZIP 摘要接收证据，无需提交材料到源码仓库。接收器复核批准的来源工作流、commit、租户、批次、受信签名及封套时效，安全解包到新目录；工作流在 readiness 和发布 job 重验同一固定工件。配置变量、包目录和高级发布选项迁移见 [客户工件接收说明](docs/customer-pilot-release-runbook.md#301-从客户-ci-工件接收证据不提交到源码仓库)。接收摘要不批准发布，可选交付回执仍须经过原门禁。

人工复核需要等本轮探针材料生成时，设置高级选项 `prepare_customer_review=true`，先导出 `customer-review-handoff`。准备报告保持 incomplete，只有复核一项待办时才交付；下载后以独立 handoff hash 和信任目录核验，再用固定的 readiness/intake 生成复核回执、重新执行正常 preflight 和原发布门禁。若 handoff 携带 `runner-summary.json`，冻结阶段还会校验其 adapter 集合与 intake manifest 的 accepted 集合闭合；该流程不把准备成功视为生产批准。操作与继续执行路径见 [两阶段复核交接](docs/customer-pilot-release-runbook.md#321-先准备复核材料再继续发布)。

客户试点也可以使用批量摄取入口，避免分别上传 OIDC、workspace smoke 和备份文件时漏项。输入目录只允许固定文件名 `oidc-e2e.payload.json`、`workspace-smoke.payload.json`、`backup-restore.payload.json`，输出目录会生成 envelope 和不含原始 payload 的 `intake-manifest.json`：

```bash
../.venv/bin/python -m scripts.intake_customer_evidence \
  --input-dir customer-evidence-payloads \
  --output-dir customer-evidence-envelopes \
  --target production \
  --source customer-sandbox \
  --commit-sha <tested-commit> \
  --release-batch-id "$RELEASE_BATCH_ID" \
  --strict
```

`pilot` 必须同时接受 OIDC 与 workspace smoke，`production` 还必须接受备份证据。`--strict` 在任何缺失、格式错误、敏感字段、额外文件或封套失败时不落地 envelope，只保留失败 manifest。`pilot-readiness` 可通过 `--intake-manifest` 验证 manifest 哈希、时效和 envelope 对应关系；发布门禁使用 `--require-intake-manifest` 时会拒绝未经过该摄取边界的报告。
启用 `RELEASE_BATCH_ID` 时，intake manifest 也会封存同一批次；readiness、preflight 和 bundle 会拒绝缺失或漂移的 manifest 批次。

发布批次还可以通过 `pilot-readiness --expected-commit-sha <tested-commit>` 固定测试提交；所有 evidence envelope 的 provenance、intake manifest 和 CI 生成证据必须属于同一 commit。GitHub Actions 发布流程自动使用当前 `GITHUB_SHA` 作为该锚点，发现混合提交时阻断 readiness，而不是拼接成一个看似完整的批次。

production readiness 还要求 CI 生成 `deployment-identity.json`：它绑定 API 镜像的 `sha256` digest、`GITHUB_SHA` 和单一 Alembic migration head。镜像 digest 由 `docker image inspect` 读取，migration head 只从迁移目录读取；该证据不包含镜像仓库凭据或运行时 secret。

备份恢复 payload 还必须包含脱敏的 `restore_target.host`、`restore_target.database`、`restore_target.schema`，以及 `restore_observation.migration_head`、`restore_observation.decision_smoke_reference`。摄取 manifest 只保存目标和 observation 的 canonical hash；生产 preflight 通过 `BACKUP_EXPECTED_TARGET_HOST`、`BACKUP_EXPECTED_TARGET_NAME`、`BACKUP_EXPECTED_TARGET_SCHEMA`、`BACKUP_EXPECTED_MIGRATION_HEAD` variables 校验恢复证据没有指向错误实例、数据库或迁移版本，不会把连接串、密码或业务明细写入报告。

在客户环境运行发布前置检查：

```bash
../.venv/bin/python -m scripts.customer_pilot_preflight \
  --target production \
  --evidence-dir customer-evidence-envelopes \
  --intake-manifest customer-evidence-envelopes/intake-manifest.json \
  --trust-directory customer-evidence-signing-directory.json \
  --readiness-report pilot-readiness.json \
  --review-receipt release-review.json \
  --probe-database --probe-oidc --strict \
  --output customer-pilot-preflight.json
```

该命令只读取配置、执行 `SELECT 1`、`current_database()/current_schema()`、Alembic `version_num` 和 OIDC discovery（显式提供探针参数时），不会迁移数据库、登录、恢复备份或写入业务数据。生产目标必须设置 `DATABASE_EXPECTED_HOST`、`DATABASE_EXPECTED_NAME`、`DATABASE_EXPECTED_MIGRATION_HEAD`，可选设置 `DATABASE_EXPECTED_SCHEMA`；如果客户启用了 RLS/session tenant setting，还可设置 `DATABASE_EXPECTED_ROLE` 与 `DATABASE_EXPECTED_TENANT_SETTING`，探针会额外只读核对 `current_user` 和 `current_setting('app.tenant_id', true)`。探针只输出是否完成锚定，不回显角色或租户值。`ready` 表示前置条件和已有报告均通过；`incomplete` 表示仍有未执行探针；`blocked` 表示存在明确配置/证据失败。GitHub Actions 手动发布通过 `PILOT_DATABASE_HOST`、`PILOT_DATABASE_NAME`、`PILOT_DATABASE_SCHEMA`、`PILOT_DATABASE_MIGRATION_HEAD`、`PILOT_DATABASE_ROLE` 和 `PILOT_DATABASE_TENANT_SETTING` variables 传入身份锚点。
preflight 报告也支持可选 Ed25519 封印：`EVIDENCE_ED25519_PRIVATE_KEY` 和 `EVIDENCE_SIGNING_KEY_ID` 注入时，命令会把签名绑定到报告版本、target、批次、租户、生成时间和 `report_hash`，不会把私钥写入报告。发布组装可增加 `--require-signed-preflight`，要求签名能够通过受信目录验证；未启用该参数时仍兼容历史 unsigned preflight，但生产门禁不应把 unsigned 报告当作机构级来源证明。GitHub Actions 对应 `require_signed_preflight` 输入。
发布 workflow 在启用 bundle/archive 门禁时还会单独保留 `customer-pilot-preflight.json`；若提供 `customer_intake_manifest` 或 `trusted_signing_directory`，会先扫描安全字段再上传对应 artifact。这样客户下载后可以独立核对 preflight、intake 清单和公钥目录，而不必只依赖 bundle 中的摘要哈希。公钥目录仍不包含私钥，artifact 上传也不代表客户外部系统已完成验收。
production preflight 还必须配置 `DEPLOYMENT_EXPECTED_IMAGE_DIGEST`、`DEPLOYMENT_EXPECTED_COMMIT_SHA` 和 `DEPLOYMENT_EXPECTED_MIGRATION_HEAD`，与 readiness 中的 deployment identity 逐项比对；GitHub Actions 对应 `PILOT_DEPLOYMENT_IMAGE_DIGEST`、`PILOT_DEPLOYMENT_COMMIT_SHA` 和 `PILOT_DEPLOYMENT_MIGRATION_HEAD` variables。该比对只核对声明和配置，不替代客户对实际运行容器的独立观测。

如客户部署平台已暴露 API 运行时身份端点，可显式增加 `RUNTIME_IDENTITY_URL=https://<customer-host>/api/v1/health/deployment-identity`，并使用 `--probe-runtime-identity` 执行只读 HTTPS GET。端点返回 `deployment-runtime-identity-v1`，仅包含镜像 digest、release commit、migration head 和检查状态；preflight 会与上述三个 `DEPLOYMENT_EXPECTED_*` 值逐项比对，不记录 URL、响应正文、连接串或凭据。未开启该参数时不会访问客户运行时；开启后端点不可达、未 ready 或发生漂移都会阻断严格模式。API 端点需要由部署流水线注入 `RELEASE_IMAGE_DIGEST`、`RELEASE_COMMIT_SHA`、`RELEASE_MIGRATION_HEAD`，并通过 live migration head 只读检查后才返回 ready。

运行时观察也可以单独封套为 `deployment-runtime-observation-evidence-v1`：

```bash
../.venv/bin/python -m scripts.runtime_identity_evidence \
  --url "$RUNTIME_IDENTITY_URL" \
  --output runtime-identity-observation.json \
  --strict
```

该命令输出的是 hash/provenance 可追溯的 evidence envelope；成功时包含脱敏 host、镜像 digest、commit、migration head 和期望值匹配状态，失败时保留 blocked 观察而不会伪造 ready。将其作为 `--archive-artifact runtime-identity=runtime-identity-observation.json` 传给 release assembly，可在客户真实演练后绑定到发布归档。

GitHub Actions 手动发布对应输入为 `capture_runtime_identity_evidence`；勾选后会使用 `PILOT_RUNTIME_IDENTITY_URL` 和 `PILOT_DEPLOYMENT_*` variables 捕获并上传 observation。该输入与 `preflight_probe_runtime_identity` 相互独立：前者生成可归档 evidence，后者只做 preflight gate 检查。

runtime observation 的独立复核建议分两轮完成：先固定 observation 文件并由复核人把其 canonical hash 写入 review receipt，再在下一轮 assembly 中传入同一文件。preflight 不强制消费该文件；只有 bundle/archive 明确收到 `--runtime-identity-observation` 时才强制回执 hash 一致。

同一发布 workflow 会给 readiness 和 preflight 注入 `RELEASE_BATCH_ID=run-<github-run-id>`。bundle 如果发现任一报告声明了批次，就要求两者都声明且完全一致，避免把不同 workflow run 的 readiness 与 preflight 拼成一份发布证据。

客户真实 runner 或变更系统还可以提供 [customer-execution-receipt-v1](docs/evidence-templates/customer-execution-receipt-v1.json)。平台只验证执行 ID、批次、租户、目标、检查状态、脱敏引用和 SHA-256，不执行外部探针、不生成回执、不接受 token/密码等敏感字段。传入 `customer_pilot_release --customer-execution-receipt` 后，pilot 至少要求 OIDC 与 workspace_smoke，production 还要求 database 和 backup_restore；失败、缺失或批次漂移会阻断 bundle。

同一批次存在失败重试时，使用 [customer-execution-chain-v1](docs/evidence-templates/customer-execution-chain-v1.json) 索引全部脱敏回执：`attempt` 连续、旧尝试 `superseded`、最新尝试 `passed`，并绑定最新 receipt hash。若使用 `customer_runner_summary_hash`，顶层和每个历史 attempt entry 都必须绑定同一摘要；受信签名策略下每个 entry 还必须声明已验证的 Ed25519 签名元数据。命令 `scripts.customer_execution_chain` 不执行客户探针，只校验客户已经提供的回执；将 `--customer-execution-chain` 传入发布组装后，链 hash 会进入 bundle/custody/archive，避免用新回执覆盖失败历史。

客户联演可以追加门禁而不会降低默认标准：pilot 始终要求 `oidc`、`workspace_smoke`，production 始终要求 `oidc`、`workspace_smoke`、`database`、`backup_restore`；使用 `--require-check object_storage` 或 `--require-check runtime_identity` 可将对象存储保留/运行时身份观察纳入本批次。请在生成 chain 和执行 `customer_pilot_release` 时传入相同的追加检查，bundle 会把最终策略写入摘要并拒绝策略漂移。
当追加 `object_storage` 且回执将其标记为 `passed` 时，还必须提供 `retention_mode`、未过期的 `retention_until`、retention lock 引用及 hash、下载审计引用及 hash、跨租户拒绝引用及 hash。平台只验证这些字段的格式、时效和证据 hash，不执行对象存储 API、不验证 WORM/retention 实际状态；真实操作仍需由客户 runner 和对象存储审计日志证明。

GitHub Actions 的 `Platform Quality` 手动 workflow 也已接通 `customer_execution_chain` 和 `required_customer_checks` 输入：前者填写相对仓库根目录的 hash-only chain，后者用逗号分隔追加检查（例如 `object_storage,runtime_identity`）。workflow 会把 chain 传入 assembly、archive artifact safety 和 artifact upload；不会自动生成客户回执，也不会把未提供的外部检查当成通过。

客户可在受控 runner 使用 `scripts.sign_customer_execution_receipt` 为已经产生的 receipt 添加 Ed25519 签名；私钥只能来自客户 KMS/CI secret，不写入 JSON。bundle 传入 `--trust-directory` 时，客户 execution receipt 必须带与目录匹配的签名，平台会校验签名正文、SHA-256、key 生命周期、有效期和撤销状态；未配置受信目录时仍保持 hash-only 兼容，但不代表机构级来源可信。

独立复核回执也必须覆盖本次 customer execution artifact：生成 review receipt 时传入 `--customer-execution-receipt`/`--customer-execution-chain`，其 canonical hash 会写入复核回执。bundle 同时提供客户 artifact 和独立复核时会核对这两个 hash，避免复核通过后替换客户执行证据。

批次约束会继续贯穿复核和归档：生成 review receipt 时会自动从 readiness 继承 `release_batch_id`，验证时拒绝缺失或漂移；release archive 也会从 bundle/readiness 继承同一批次并进行哈希绑定。若任一上游 artifact 没有声明批次，则不能手工只给下游 receipt/archive 添加批次来“补齐”，必须重新生成完整批次。

客户两轮交付可用 `scripts.customer_artifact_custody` 生成 hash-only custody manifest：

```bash
../.venv/bin/python -m scripts.customer_artifact_custody \
  --target pilot \
  --custody-id custody-20261005-001 \
  --received-by release-operator \
  --release-batch-id run-123 \
  --artifact readiness=pilot-readiness.json \
  --artifact preflight=customer-pilot-preflight.json \
  --artifact runtime-identity=runtime-identity-observation.json \
  --output customer-artifact-custody.json \
  --strict
```

它只记录文件名、canonical hash、批次和接收元数据，不保存本地路径或 payload。将 `--custody-manifest` 传给 release assembly 后，bundle 会重新计算当前 artifact hash，并校验 readiness/preflight/runtime 的批次；文件被替换、过期、重命名或批次漂移都会阻断发布。production 如果提供 custody，bundle 与交付后对账会启用完整集合模式：清单必须与当前提供的 `readiness`、`preflight`、`intake-manifest` 及其他实际输入逐项相等，且每个 `filename` 必须等于当前 kind 对应路径的文件名，漏列或多列都会阻断；pilot/诊断仍兼容部分清单。`bundle-verification`、archive、custody 自身、受信目录和客户验收按各自合同处理，不放入该完整集合。完整清单应在最终 preflight/复核材料就绪后生成；custody hash 只证明文件一致，不等于客户批准或真实依赖已验收。

如客户环境已接入受控签发服务，可在封套生成时提供 Base64 Ed25519 私钥和 key id（私钥只通过 secrets manager 注入，不写入命令历史）：

```bash
EVIDENCE_ED25519_PRIVATE_KEY="$EVIDENCE_KEY" \
EVIDENCE_SIGNING_KEY_ID="customer-kms-2026q4" \
../.venv/bin/python -m scripts.validate_customer_evidence \
  --kind backup --input backup-restore.payload.json --output backup-restore.json
```

`pilot-readiness` 会验证签名正文、payload hash、公钥指纹和 Ed25519 签名。签名默认是可选的；手动生产发布检查可勾选 `require_signed_evidence`，并提供受信公钥 SHA-256 指纹，避免把“自带公钥的自签名”误当成机构可信签发。

需要密钥轮换和撤销治理时，使用 [evidence-signing-key-directory-v1](docs/evidence-templates/evidence-signing-key-directory-v1.json) 维护只读公钥目录。目录只保存 `key_id`、算法、公钥指纹、状态和有效期，不保存私钥；`active`/`retiring` 密钥在有效期内可验签，`revoked`、过期、未生效或未知密钥会被拒绝。目录自身使用 `directory_hash` 封印，发布流程可再通过独立的 `trusted_directory_hash` 锚定目录版本。`pilot-readiness` 生成报告时传入 `--trusted-key-directory`，`pilot-release-gate` 使用同一参数复核报告中的目录 ID 和可信标记。

GitHub Actions 手动运行时可填写 `trusted_signing_directory`（相对仓库根目录）和 `trusted_directory_hash`；普通 push/PR 不强制要求目录。目录文件建议由受保护分支或客户专用工作流提供，密钥轮换时新增 active key、将旧 key 标记 retiring，撤销时必须保留撤销回执并重新生成目录哈希。

所有环境保持 `AUTO_CREATE_SCHEMA=false`，只允许经审核的 Alembic 迁移改变数据库结构。演示种子不再调用 `create_all()`。`0115` 已收敛新建 SQLite 迁移库与 ORM 的类型、可空性、索引和约束差异，不改变已有业务库的版本标记；这不代表 PostgreSQL 实库已完成生产验收。收敛证据见 [数据库结构基线](docs/schema-baseline-convergence.md)。

### 数据库结构门禁

迁移或 ORM 变更必须在新建隔离库通过以下检查，沿用上文已显式配置的 `DATABASE_URL`，不要对默认业务库直接升级：

```bash
../.venv/bin/alembic upgrade head
../.venv/bin/alembic check
../.venv/bin/python -m scripts.check_schema
```

`scripts.check_schema` 只读取数据库并输出 JSON，不迁移、不建表、不 stamp。必须显式提供 `DATABASE_URL` 或 `--database-url`，SQLite 以只读 URI 打开现有文件，PostgreSQL 使用只读事务。退出码 `0` 表示单一迁移头、版本匹配且 Alembic 可检测结构无差异；`1` 表示版本或结构漂移；`2` 表示配置或连接失败。它不替代 CHECK 条件、部分索引谓词、服务端默认值、数据完整性和权限的专门验收。

新增 GitHub Actions `Platform Quality`，执行后端全量回归、空库迁移、`alembic check`、JSON 结构报告和前端标准构建。工作流本地已配置，须提交推送后由 GitHub 实际执行，并在仓库保护规则中设为必需检查；当前未自动启用分支保护，也未宣称远程 CI 已通过。

CI 证据 artifact 默认保留 30 天，汇总报告会保留每项证据的 source、commit SHA、生成时间、签名和目录摘要。保留期只解决可追溯下载，不替代独立复核；生产交付应将通过 gate 的报告、受信目录哈希和复核人回执一并归档到客户受控存储。

发布复核可生成绑定报告哈希的独立回执，复核人不能与证据签发 key id 相同：

```bash
../.venv/bin/python -m scripts.release_review_receipt \
  --report pilot-readiness.json \
  --target pilot \
  --reviewer-id auditor-17 \
  --reviewer-role auditor \
  --decision approved \
  --independent \
  --rationale '已复核证据来源、时效、签名和试点必需项。' \
  --output release-review.json
../.venv/bin/python -m scripts.pilot_release_gate \
  --report pilot-readiness.json \
  --target pilot \
  --require-independent-review \
  --review-receipt release-review.json
```

回执只证明指定时点的人工复核，不替代客户环境执行；报告过期或内容变化后必须重新复核。

跨 artifact 发布 bundle 复核会把 readiness、客户环境 preflight、intake manifest、证据封套、受信签名目录和独立复核回执绑定到同一批次。它只输出哈希和状态，不复制客户 payload、凭据或本地路径；生产目标默认要求受信目录和独立复核：

```bash
../.venv/bin/python -m scripts.verify_release_bundle \
  --target pilot \
  --readiness-report pilot-readiness.json \
  --preflight-report customer-pilot-preflight.json \
  --evidence-dir customer-evidence-envelopes \
  --intake-manifest customer-evidence-envelopes/intake-manifest.json \
  --review-receipt release-review.json \
  --strict \
  --output release-bundle-verification.json

../.venv/bin/python -m scripts.pilot_release_gate \
  --report pilot-readiness.json \
  --target pilot \
  --bundle-verification release-bundle-verification.json \
  --require-bundle-verification
```

bundle 复核不会重新执行数据库、OIDC 或备份探针；它验证各报告的时效、声明哈希、目标环境和相互绑定关系。真实客户依赖仍须由 `customer_pilot_preflight` 和客户受控流程产生，缺失或篡改任一 artifact 都会阻断严格模式。

通过的 bundle 可以进一步生成 hash-only 归档索引，用于受控存储、审计下载和回滚前置核对。索引只记录发布 ID、目标、artifact 文件名、canonical hash 和“回滚未执行”状态，不复制任何证据正文：

```bash
../.venv/bin/python -m scripts.release_bundle_archive \
  --release-id pilot-20261005-001 \
  --target pilot \
  --bundle-verification release-bundle-verification.json \
  --readiness-report pilot-readiness.json \
  --artifact preflight=customer-pilot-preflight.json \
  --artifact intake-manifest=customer-evidence-envelopes/intake-manifest.json \
  --output release-archive-manifest.json \
  --strict
```

归档索引不会自动回滚模型、规则或数据库；正式回滚必须由受保护发布流程引用上一份通过的版本并重新执行独立复核。归档 builder 和 release gate 还要求所有 artifact 的 basename 唯一，避免不同来源文件在下载/对账时发生同名歧义。production archive 必须闭合 bundle 中已经声明的文件型 hash（preflight、intake、受信目录、复核、运行时、客户执行、runner 摘要、联演、SLA、custody 等）；组装入口会自动登记已提供的对应文件，缺少登记会阻断，pilot/诊断仍可使用部分 archive。手动 workflow 可通过 `require_archive_manifest` 和 `release_archive_id` 开启归档生成，release gate 会再次校验归档与当前 readiness/bundle 的 hash 绑定。

客户从 CI 下载 bundle/archive/custody 后，可再运行 `scripts.reconcile_release_evidence` 做交付后对账。它会重新计算当前文件 hash，并核对 bundle、archive、custody、intake manifest、trust directory、执行回执/链、复核回执的批次、租户、文件名和绑定关系；公共 artifact kind 以 archive 为准，custody 使用 `custody-manifest`（对账兼容旧 `custody` 别名），客户验收绑定 archive 本身时使用 `release-archive`，不能混用；输出只包含状态、失败原因和 hash，不证明客户外部依赖真实执行：

```bash
../.venv/bin/python -m scripts.reconcile_release_evidence \
  --target production \
  --bundle-verification release-bundle-verification.json \
  --readiness-report pilot-readiness.json \
  --preflight-report customer-pilot-preflight.json \
  --intake-manifest customer-evidence-envelopes/intake-manifest.json \
  --trust-directory customer-evidence-signing-directory.json \
  --archive-manifest release-archive-manifest.json \
  --custody-manifest customer-artifact-custody.json \
  --customer-execution-receipt customer-execution-receipt.json \
  --customer-execution-chain customer-execution-chain.json \
  --tenant-id tenant-a \
  --release-batch-id run-123 \
  --output release-evidence-reconciliation.json \
  --strict
```

对账报告适合随客户变更单和对象存储下载记录一起留存；`blocked` 必须重新生成受影响的整批 artifact，不能只重算报告顶层 hash。

运营中心在挂载 `PILOT_RELEASE_ARCHIVE_PATH` 后，会把 readiness、preflight、custody 和 hash-only archive 汇总为发布链路与回滚决策摘要。摘要只显示批次对齐、失败原因码、归档 ID/数量和建议动作：链路一致时提示继续发布，批次或 custody 不一致时提示发布前停止，其他失败进入人工回滚复核。该摘要明确 `can_auto_execute=false`，不会替代受保护发布流程，也不会把 archive 的存在解释为客户运行时已部署。

如客户变更系统或受保护发布 workflow 能导出 `release-event-log-v1`，可通过 `PILOT_RELEASE_EVENT_LOG_PATH` 挂载。`scripts.release_event_log` 会对发布、撤销、回滚复核/批准/执行、失败、恢复以及模型治理提交不确定/已核对事件建立连续哈希链；运营中心只展示事件类型、时间、变更单引用、原因码和当前状态，不接受自由文本，也不会自行生成或执行这些事件。治理 API 返回 `reason_code=model_governance_unavailable` 后，必须先记录 `model_governance_uncertain`，再由操作人核对当前变更/签发状态和审计，记录带 `resolution_ref` 的 `model_governance_reconciled`；缺少对应核对事件时 bundle/reconciliation 会阻断。事件日志必须来自实际变更系统，过期、篡改、目标或 release ID 不一致都会被标记为阻断。

客户联演完成后，可通过 `PILOT_CUSTOMER_ACCEPTANCE_PATH` 挂载 `customer-pilot-acceptance-v1` 验收记录。运营中心只展示验收状态、操作人与独立批准人、事件类型数量和安全哈希摘要；事件时间必须带时区、按顺序排列且不晚于 `accepted_at`，无效责任人或未来事件会阻断。最终 gate、对账和 resume 还会拒绝当前流程未提供/核对的额外 artifact hash。production 目标的 conditional/rejected、批次/租户/release 漂移会进入发布链阻断。该记录必须由客户受控 runner 和责任人生成，平台不会把本地测试结果当作客户验收。

客户确认 SLA 后，应由客户治理流程产生 `customer-acceptance-sla-policy-v1`，再用 `scripts.customer_acceptance_sla_policy` 校验并封存 canonical hash。`docs/evidence-templates/customer-acceptance-sla-policy-v1.json` 固定为 `draft` 且时限为 `0`，不能直接发布；封存动作也不会把 draft 自动变成 approved。批准策略通过 `--customer-acceptance-sla-policy` 贯穿验收记录、review receipt、bundle、archive、reconciliation 和 release gate。门禁以 archive `generated_at` 作为提交 SLA 唯一起点，以 conditional/rejected 的 `accepted_at` 作为整改起点，缺少 archive、hash 漂移、迟交或整改逾期都会阻断。

运营服务通过 `PILOT_CUSTOMER_ACCEPTANCE_SLA_POLICY_PATH` 挂载同一 approved policy，只安全展示策略引用、hash、生效窗口和时限。旧的 `PILOT_CUSTOMER_ACCEPTANCE_SUBMISSION_SLA_HOURS` / `PILOT_CUSTOMER_ACCEPTANCE_REMEDIATION_SLA_HOURS` 仅保留兼容；与 policy 不一致时按策略漂移阻断。没有客户批准 policy 时平台不选择默认时限，也不会把审批引用解释为外部审批系统真实性证明。

production execution chain 还会生成非敏感的 `customer_execution_scope_hash`，用于把检查范围同时绑定到 review receipt 和 customer acceptance；它不是执行成功证明。双租户联演可先使用 `scripts.customer_rehearsal_fixture` 生成明确标记为 `fixture_only`/`prohibited_for_release` 的准备模板，真实客户 runner 生成 signed receipt 后再替换模板并重新组装整批 evidence。
两租户真实 chain 可用 `scripts.verify_customer_rehearsal` 一次性验证批次、租户、required checks、受信签名和跨租户 execution id 唯一性；该命令只做 hash-only 对账，不执行外部探针。
生成的 `customer-production-rehearsal-verification-v1` 应通过 `--customer-rehearsal-verification` 同时传给 release assembly 和 reconciliation，并由 review receipt 与 production customer acceptance 绑定同一文件 hash；文件缺失、替换、过期、批次/租户或受信目录漂移都会阻断。

在组装 release bundle 时传入 `--release-event-log`，事件日志会按 canonical hash 写入 bundle；若同时生成 archive，会自动加入 `release-event-log` artifact。readiness/preflight 声明 `release_batch_id` 时，事件日志也必须声明相同批次；custody manifest 若列出该文件，bundle 会重新校验其当前 hash。独立复核人生成回执时同时传入 `--release-event-log`，回执会绑定同一 hash；如果 bundle 带事件日志而回执未绑定，bundle、对账和续办均阻断。事件日志仍是可选 evidence，只有客户真实变更系统能够稳定导出并完成受信签名/保留后，才应提升为 production 必需门禁。

需要把事件日志作为受信证据使用时，同时传入 `--trust-directory` 和 `--expected-trust-directory-hash`。受信目录只包含 Ed25519 公钥及 active/retiring/revoked 生命周期，不包含私钥；配置目录后，带入 bundle 的事件日志必须有对应签名、有效期和未撤销状态。运营服务可通过 `PILOT_RELEASE_TRUST_DIRECTORY_PATH`、`PILOT_RELEASE_TRUST_DIRECTORY_HASH` 挂载同一目录，并用当前登录主体的 `tenant_id` 校验事件日志租户边界；页面仅显示 key ID、指纹、目录 ID 和校验状态，不展示公钥或本地路径。CI/assembly 可选传入 `--tenant-id`，缺少匹配租户或签名目录漂移会阻断严格组装。

hash-only archive 也可在组装时带上 `--tenant-id`、`--retention-until` 和 `--retention-policy-ref`。门禁只接受含时区且晚于生成时间的保留截止时间，并在截止后将 archive 标记为阻断；这些字段只表达客户受控对象存储的保留约束，不代表本地文件真的已按策略保存。运营页只展示租户摘要和保留状态，真正的对象存储访问、WORM/retention 与下载审计仍由客户部署平台负责。

客户 OIDC、workspace smoke 和备份封套也可以通过 `--tenant-id`（或 `EVIDENCE_TENANT_ID`）绑定租户。`intake_customer_evidence` 会把租户写入 manifest 和每个 envelope provenance，`pilot_readiness`、`customer_pilot_preflight`、bundle 和运行时身份观察会交叉校验同一租户；启用 `--expected-tenant-id` 后，缺失或漂移的旧证据会阻断，不会按当前用户租户推断通过。该绑定只证明证据声明一致，真实租户 claim、OIDC realm 和客户身份系统仍需真实联演。

对 customer scope 的 OIDC、备份和运行时身份证据，严格租户校验还会检查 payload 内的 `tenant_id`，不只检查 envelope provenance。CI 内部结构/容器证据不强制该字段，避免把平台构建租户与客户业务租户混为一谈；客户 payload 缺失或不匹配时，readiness 会标记为 invalid。

为减少客户试点发布时的手工串联和参数错配，可使用统一组装入口一次生成 bundle，并按需生成 hash-only archive：

```bash
../.venv/bin/python -m scripts.customer_pilot_release \
  --target pilot \
  --readiness-report pilot-readiness.json \
  --preflight-report customer-pilot-preflight.json \
  --evidence-dir customer-evidence-envelopes \
  --intake-manifest customer-evidence-envelopes/intake-manifest.json \
  --bundle-output release-bundle-verification.json \
  --archive-output release-archive-manifest.json \
  --release-id pilot-20261005-001 \
  --archive-artifact preflight=customer-pilot-preflight.json \
  --archive-artifact intake-manifest=customer-evidence-envelopes/intake-manifest.json \
  --strict
```

该入口只组装已有报告，不执行数据库、OIDC、备份、迁移或业务操作；bundle 未通过时不会生成成功 archive。输出文件采用不可覆盖写入，summary 只返回状态和哈希，不返回本地路径、客户 payload 或凭据。`--require-archive` 可在未提供 archive 参数时显式要求归档，否则命令以 blocked 结束。

面向客户交付的角色职责、失败处置、保留/撤销/回滚边界和验收记录见 [客户试点发布 Runbook](docs/customer-pilot-release-runbook.md)。

`0115` 将签发记录的 `signature` 从 `VARCHAR(64)` 扩展为 `TEXT`，支持 88 字符 Ed25519 Base64 签名。降级前若存在超过 64 字符的签名会直接拒绝，不截断或删除历史证据；回滚应使用已验证的备份恢复方案。缺失监督证据仅回填为空对象，不改变已有证据哈希或升级证据等级。

当前持久化表：

- `tenants`：租户主体、SaaS/专有部署模式、数据地域、启停状态和乐观版本；
- `tenant_memberships`：OIDC 用户主体与租户、允许角色、有效期和启停状态的映射；
- `api_clients`：租户客户端、密钥指纹与密钥引用、调用配额、CIDR 策略、轮换时间和启停状态；
- `counterparties`：租户客商主数据、业务编号与统一信用代码复合唯一键、模型输入 JSON、主数据哈希、逻辑归档和乐观版本；
- `counterparty_import_batches`：客商导入批次、原始文件、字段映射、重复策略、规范化快照、逐行回执、版本化质量报告、原文/预检哈希及两阶段提交证据；
- `counterparty_import_mapping_templates`：租户级 JSON/CSV 字段映射模板、映射哈希、适用说明、生命周期和乐观版本；
- `approval_cases`：审批主单、当前环节、表单数据、个人认领租约和乐观版本号；
- `audit_events`：带强制租户与业务/平台作用域的只追加审计事件；租户、作用域、事件正文和父级哈希共同封印，父节点唯一约束限定在租户聚合链内；
- `model_snapshots`：完整模型配置及配置哈希；
- `model_changes`：模型治理变更单、校验结果、样本组合影响与评审状态；
- `model_releases`：已发布模型版本、生效指针和配置哈希；
- `model_outcomes`：真实结果观察、预测评分/PD、事件标签、模型版本、季度口径与证据引用；
- `model_outcome_imports`：结果数据导入任务、批次幂等键、来源、数量对账、逐行处理回执与任务状态；
- `model_monitoring_issues`：监控异常、证据等级、责任人、整改、复验、SLA 和乐观版本号；
- `model_monitoring_runs`：周期监控运行键、触发来源、证据与指标快照、问题清单及运行结果；
- `model_monitoring_schedules`：模型监控频率、时区、启停、下次执行时间、最近运行与乐观版本号；
- `tenant_rollout_policies`：租户灰度策略、固定回放比较、双侧完整资产图、流量比例、观察窗口、保护阈值、四眼复核、生命周期和乐观版本号；
- `tenant_routing_decisions`：逐笔稳定分桶、选边结果、固定资产、耗时、评分/评级/准入摘要、失败码、结果哈希和证据哈希；
- `tenant_rollout_evaluations`：人工或自动观察窗口评估、非监督证据等级、双侧分布与性能指标、门禁结论、熔断动作和证据哈希；
- `tenant_outcome_label_definitions`：租户结果标签口径代码与版本、事件类型、观察/宽限期、来源优先级、适用模型、损失/暴露必填约束、四眼发布状态和不可变定义哈希；
- `tenant_outcome_import_batches`：租户结果标签批次键、来源与标签口径、声明/实收数量、逐行新增/幂等/拒绝回执、批次状态和证据哈希；
- `tenant_outcome_labels`：租户结果标签、历史灰度路由/Decision API 执行强关联、冻结预测与模型版本、观察截止、事件/损失事实、四眼核验、批次归属，以及不覆盖原事实的冲正替代版本链；
- `tenant_monitoring_runs`：租户原生监控运行快照，绑定灰度策略、模型/版本、观察窗口、数据集、监督/非监督证据级别、标签口径和结果水位、监控指标及证据哈希；另保存草稿、待复核、发布、驳回、撤回状态、四眼审批和乐观版本号；不与平台共享 `model_monitoring_runs` 混用；
- `tenant_supervised_evaluations`：延迟监督评估截止日、冻结标签口径、成熟标签水位、可选租户原生监控运行绑定、双侧 AUC/KS/混淆矩阵、事件率及置信区间、损失率与风险暴露、统计可靠性、评级与准入分群表现、降级原因、不可覆盖证据哈希和四眼结论审批；
- `tenant_supervised_upgrade_decisions`：已批准监督结论到模型变更草稿的幂等决策证据，冻结标签口径、灰度资产、Champion 基线、Challenger 配置、模型变更编号和证据哈希；
- `supervised_validation_attachments`：租户隔离的验证附件对象键、文件指纹、扫描状态、上传/撤销主体与生命周期元数据；下载前重新读取对象并核验 SHA-256；
- `model_validation_report_issuances`：模型验证报告冻结签发包、监督证据绑定哈希、签名算法、签名密钥版本/公钥、签发签名、撤销主体、换发来源及乐观版本；同一有效报告幂等签发，撤销和换发执行人员分离；
- `tenant_model_risk_policies`：租户模型风险政策版本、三级目录、接受席位、复核周期、配置哈希、四眼发布与唯一生效指针；
- `model_risk_acceptances`：模型变更单与监督证据绑定的风险接受台账、逐席签署、定期复核到期日、撤销历史及乐观版本；
- `model_risk_reacceptances`：已发布在役模型的独立运行证据快照、政策/发布配置哈希、逐席再接受、到期与撤销历史；
- `model_risk_reacceptances` 可绑定已批准的同租户监督评估，冻结标签口径、评估哈希、租户监控运行及灰度资产版本；平台共享 `model_monitoring_runs` 仅附作 PSI/KS/AUC/Brier 诊断，不能单独完成正式再接受签署；
- 新接入的租户结果标签使用 `tenant-outcome-label-v4` 规范证据载荷：金额、预测分值、风险分值和 UTC 时间先规范化后写入 `canonical_evidence_json`，并以 `evidence_hash` 封印；历史 v3 标签保持兼容，不做未经复核的批量重算。
- 生产迁移前可在数据库副本执行 `../.venv/bin/python -m scripts.audit_label_evidence_normalization --tenant-id <tenant> --output label-evidence-audit.json --fail-on-review`。命令只读扫描并输出 `canonical_valid`、`legacy_reconstructable`、`legacy_manual_review`、`evidence_invalid` 分类，任何待人工复核或失效证据都会返回非零，不会更新标签。
- 验证报告不单独复制业务事实：由 `tenant_supervised_evaluations` 的不可变快照实时生成 JSON/CSV，报告哈希覆盖评估、口径、双侧指标、覆盖率、模型资产和治理边界。
- `credit_reports`：审批报告版本、业务快照、对象存储键、快照哈希、PDF 文件指纹和归档操作人；
- `decision_variances`：租户内审批、正式客商与评级运行强关联的模型建议、最终决策、差异幅度、偏差方向、重要性、调整原因、补偿措施及决策人；
- `credit_authority_policies`：授信授权策略版本、基线版本、额度与风险边界、会签席位模板、组合影响评估及其指纹、四眼审核、恢复来源、预约/实际生效时间、排期取消记录、唯一生效及待生效指针、乐观版本号；
- `authority_policy_activation_runs`：策略扫描幂等键、触发方式、到期策略、生效前后版本、空跑/激活/阻断状态、错误原因、异常确认/关闭状态、重试来源、关闭运行、处置人与乐观版本号；
- `authority_policy_evidence_anchors`：策略证据包冻结快照、包哈希、锚点哈希、原始完整性结论、签发主体、签发时间、撤销状态、撤销主体、替代来源、换发原因及乐观版本号；
- `enterprise_data_imports`：租户内正式客商强关联的企业数据导入任务、来源、载荷哈希、质量结果、冲突/超期数量和租户内幂等键；
- `enterprise_data_fields`：与同租户导入任务、正式客商绑定的字段级不可变值、值哈希、来源优先级、证据定位、观测日期、时效和冲突状态；
- `enterprise_data_resolutions`：与同租户客商、候选字段绑定的字段冲突快照、提议值、裁决依据、独立审核结论、乐观版本号和裁决历史；
- `model_governance_notifications`：按角色隔离的模型异常通知、去重键与已读状态；
- `rating_runs`：评级输入、结果、模型快照引用及结果哈希。
- `portfolio_rating_batches`：租户内组合评级幂等键、平台模型快照、当前租户客商范围、逐户评级运行引用、分布汇总、跳过样本及结果哈希。
- `documents`：资料元数据、对象键、上传人、文件大小及 SHA-256。
- `document_corrections`：补件版本链、失败检查项、当前责任角色、个人认领租约、SLA 起止时间、催办/延期次数、累计延期时长、处理状态及最终处理人。
- `notifications`：按审批环节、补件任务、角色或个人主体投递的事件/SLA/租约通知、结构化任务入口、去重键及已读时间。
- `sla_scan_leases`：全域扫描唯一运行租约，保存当前执行编号、任务键、来源、处理人、获取时间、最近心跳、续租次数和硬过期时间；原子更新用于跨页面、跨进程互斥，后台执行每 60 秒独立续租，结束时按执行编号条件释放，避免旧进程误释放新租约。运行 10 分钟进入预警但只要心跳持续就保持保护；心跳中断 30 分钟才允许自动接管。运营管理角色可在预警后填写核验原因受控释放，操作人、原因和原租约快照写入同一审计链。
- `credit_facilities`：租户内审批和正式客商强关联的最终批准额度、已用额度、账期、有效期、复评计划及乐观版本号；
- `credit_usage_transactions`：租户内交易号幂等、且与同租户授信复合关联的不可变额度占用/归还流水；
- `facility_alerts`：租户内去重的高使用率、复评到期、授信临期/到期预警及闭环状态；
- `risk_events`：租户内按“来源 + 外部事件号”幂等的风险事件、原始载荷、关联预警和解决状态；
- `facility_control_conditions`：租户内审批决策生成的贷后控制条件、执行证据、SLA 升级和关联预警；
- `facility_control_extensions`：与同租户控制条件、授信绑定的受控延期申请、独立审批结论和乐观版本。

验证报告签发支持离线验签包：`GET /api/v1/model-governance/validation-issuances/{issuance_id}/offline-package` 返回冻结业务包、包哈希、签名算法、密钥标识、公钥及逐项核验结果。`registry_valid` 是整体可信结论，必须同时满足包哈希和签名校验；`signature_valid` 仅表示签名密码学验证通过，包内容变化时仍需以 `registry_valid=false` 为准。

签名配置：

```bash
# 默认历史兼容模式，仅提供规范 JSON 的 SHA-256 完整性封印
export MODEL_VALIDATION_SIGNATURE_ALGORITHM=SHA-256-CANONICAL-JSON

# 开发/隔离环境可使用 Ed25519；私钥必须是 32 字节原始私钥的标准 Base64
export MODEL_VALIDATION_SIGNATURE_ALGORITHM=ED25519-SHA256-CANONICAL-JSON
export MODEL_VALIDATION_ED25519_PRIVATE_KEY='...'
export MODEL_VALIDATION_SIGNING_KEY_ID='kms-dev-v1'

# 非敏感密钥生命周期元数据；轮换时切换 key_id/rotation_id，不覆盖历史报送
export MODEL_VALIDATION_SIGNING_KEY_STATUS=active       # active | retiring | revoked
export MODEL_VALIDATION_SIGNING_KEY_ISSUER='enterprise-kms'
export MODEL_VALIDATION_SIGNING_KEY_ROTATION_ID='2026-Q3'
export MODEL_VALIDATION_SIGNING_KEY_NOT_BEFORE='2026-07-01T00:00:00+00:00'
export MODEL_VALIDATION_SIGNING_KEY_NOT_AFTER='2027-01-01T00:00:00+00:00'
export MODEL_VALIDATION_TRUST_DIRECTORY_ID='institution-kms-2026-q3'
export MODEL_VALIDATION_SIGNING_KEY_REVOCATION_REFERENCE='kms://enterprise/revocations/2026-q3'
```

生产环境不得把本地 Ed25519 私钥写入数据库、镜像、普通日志或前端配置。应由 KMS/HSM 或等价密钥服务托管私钥，通过受控签名适配器提供密钥版本、轮换、权限审计和可信时间戳；平台数据库只保存 `key_id`、公钥（如适用）和签名结果。`SHA-256-CANONICAL-JSON` 仅用于历史兼容和开发隔离，不应被当作机构数字签名。

再接受监管报送视图下载后可脱离数据库和网络验签：

```bash
../.venv/bin/python scripts/verify_model_risk_reacceptance_regulatory_report.py regulatory-report.json \
  --expected-hash '<report_hash>' \
  --expected-package-hash '<package_hash>' \
  --trusted-key-directory institution-trust-directory.json \
  --expected-directory-hash '<directory_hash>'
```

验签器会复算 `report_hash`，核对底层审计包哈希，比较签名主体并使用报送文件内公钥验证签名；提供机构目录时，改用目录中的公钥并核对 `key_id`、算法、指纹、状态、有效期和撤销回执引用，不再单独信任文件内公钥。`--expected-directory-hash` 应来自独立配置或交付清单，避免只依赖目录自身哈希。`active` 和 `retiring` 可验签，`revoked`、过期或尚未生效的密钥会被标记为不具备信任资格。成功返回退出码 `0`，篡改或签名不可信返回 `1`，文件读取/JSON 格式错误返回 `2`。签名主体不包含动态 `generated_at`，因此相同证据视图的签名可稳定复验。

模型风险政策默认沿用平台三级目录；租户可调整各级定期复核周期和接受席位，生成草稿并由不同人员复核发布。租户一旦发布政策，监督验证变更必须创建风险接受台账，按模型所有者、风控经理、模型风险委员会对应席位独立签署；不同席位不能由同一人代签。风险接受与监督证据哈希、政策版本绑定，签发包冻结当时的政策和接受快照。接受逾期、政策换版或监督证据变化时，签发与发布门禁阻断；原签发登记需撤销后按当前政策重新签发。未发布租户政策的存量租户仍使用平台默认目录兼容路径。

定期复核队列展示未来 30 天与已逾期的有效接受结论及原签署人/台账发起人；风控复核人可手动扫描全租户。生产环境应每天由 CronJob、systemd timer 或 Celery Beat 调用 `../.venv/bin/python -m backend.jobs.model_risk_review_scan`，按 30 天、7 天和逾期阶段发送租户内站内提醒。通知唯一键包含台账、到期日、阶段和接收人，重复扫描不重复投递；进入新阶段、撤销或证据/政策失效后的旧提醒在下次扫描中自动结案。扫描不会改变到期日或重新签署旧结论，受控再接受须建立新证据和新签署周期。调度器未实际部署前，自动提醒不会发生。

已发布模型进入在役运行后，若原风险接受逾期，运行解析会阻断该租户继续使用受治理的平台版本。模型管理员需在治理页填写观察窗口、证据引用和运行摘要，生成独立再接受快照，再由当前政策要求的模型所有者、风控经理和模型风险委员会逐席签署；再接受通过后才恢复在役门禁。再接受不会修改原变更单、原签发包或原接受到期日；发布配置、监督证据或政策发生变化时自动失效。
治理页选择当前活动发布版本对应、已批准的租户监督评估，并提交评估证据哈希；服务端重新核对租户、模型版本、冻结资产、标签口径与水位及双臂监督门槛，签署和运行读取时重复校验。已完成的平台监控运行仍可附作辅助诊断，但其结果样本没有租户归属，不具备独立正式签署资格。审计包导出原接受、发布版本、租户监督评估、可选监控快照、签署人和哈希链；通过 `?format=regulatory` 可下载稳定监管报送视图，明确监督/非监督证据降级、四眼状态和运行影响。每次导出均写入租户审计事件，下载事件不会改变包哈希。
在役再接受的复核队列展示未来 30 天及已逾期结论、责任人和运行影响。可提前创建待签续期，旧结论在新结论签完前保持有效；最后一席签署时旧结论原子撤销并保留替代审计链。手工摘要与共享监控运行只能存档为非监督证据，不能新签为正式再接受。已有历史签署记录保留原状，但续期须绑定租户监督评估。每日调度命令 `../.venv/bin/python -m backend.jobs.model_risk_review_scan` 同时扫描初始接受和在役再接受，按 30 天、7 天、逾期阶段去重推送定向站内提醒；生产调度器仍需部署。

评级接口返回 `rating_run_id`、`model_snapshot_id` 和 `result_hash`，用于复算、审计和结果一致性核验。
审批编排会把评级运行绑定到 `case_id`：模型选择前先校验适用性，评分时在同一事务中固化输入、模型快照和结果哈希，额度建议生成前再次校验审批单归属与结果完整性。模型选择、评分和额度建议环节禁止通过普通表单手工伪造结果。

### 组合批量评级与风险驾驶舱

组合评级在当前租户内使用业务批次号保证幂等；不同租户可以复用相同批次号，同一租户的相同批次号和相同输入重复请求直接返回原结果，携带不同模型、范围或输入时拒绝覆盖。候选范围来自当前租户的正式客商主数据，每个成功样本都会生成同租户独立 `rating_run`，批次结果引用其运行编号并固化平台模型快照；组合层汇总评级、准入策略和风险分层分布，识别待人工复核、禁入、贷策收紧和强规则影响样本。输入门禁失败或模型不适用的企业保留在跳过清单，不会被误计为低风险或零分。

主要 API：

- `POST /api/v1/ratings/batches`
- `GET /api/v1/ratings/batches?template_key=general`
- `GET /api/v1/ratings/batches/{batch_id}`

### 模型治理与发布

模型管理员通过模型实验室创建或编辑候选版本，可调整当前模型声明的决策维度权重、评分阈值及强规则启停。平台在保存草稿前完成以下校验：

- 权重完整且合计为 100%；
- 阈值字段完整且为有限JSON数值，金额/次数等保持非负，收入及利润变动保留允许的负百分数；
- 强规则编号、条件关系及运算符合法；
- 策略区间与当前模型适用分数范围一致；
- 对全部适用样本重算评分、评级、额度、账期和最终策略，并保存影响明细。

草稿提交后只能由具有 `models:review` 权限的风控角色评审；创建人即使拥有管理员权限也不能审批自己的变更单。发布时数据库保证同一模板只有一个生效版本，失败事务不会留下半发布状态。历史版本可回滚，发布、驳回、更新和回滚均写入哈希审计链。

评级接口和新审批选模只读取当前已发布版本；审批单选定模型后会冻结具体版本，即使评分前又发布了新版本，在途审批仍按选模时版本计算。

授信授权策略采用独立于评分模型的生命周期，模型管理员或有权审批人可维护候选策略，风控经理或其他独立有权审批人复核发布。发布不会回写已形成额度建议的申请；在途申请继续按其冻结的策略版本和席位完成会签。

租户 Champion/Challenger 灰度 API：

- `GET/POST /api/v1/model-governance/outcome-label-definitions`
- `PUT /api/v1/model-governance/outcome-label-definitions/{id}`
- `POST /api/v1/model-governance/outcome-label-definitions/{id}/submit`
- `POST /api/v1/model-governance/outcome-label-definitions/{id}/review`
- `GET/POST /api/v1/model-governance/rollouts`
- `POST /api/v1/model-governance/rollouts/{id}/submit`
- `POST /api/v1/model-governance/rollouts/{id}/review`
- `POST /api/v1/model-governance/rollouts/{id}/status`
- `GET /api/v1/model-governance/rollouts/{id}/routes`
- `GET /api/v1/model-governance/rollouts/{id}/evaluations`
- `POST /api/v1/model-governance/rollouts/{id}/evaluate`
- `GET/POST /api/v1/model-governance/rollouts/{id}/outcomes`
- `GET/POST /api/v1/model-governance/rollouts/{id}/outcome-imports`
- `POST /api/v1/model-governance/rollouts/{id}/outcome-imports/csv`（UTF-8、512KB、500 行上限，文件哈希与逐行回执）
- `POST /api/v1/model-governance/rollouts/{id}/outcomes/{label_id}/verify`
- `POST /api/v1/model-governance/rollouts/{id}/outcomes/{label_id}/correct`
- `GET /api/v1/model-governance/rollouts/{id}/supervised-evaluations`
- `GET/POST /api/v1/model-governance/rollouts/{id}/tenant-monitoring-runs`
- `POST /api/v1/model-governance/rollouts/{id}/tenant-monitoring-runs/generate`
- `POST /api/v1/model-governance/rollouts/{id}/tenant-monitoring-runs/{run_id}/submit`
- `POST /api/v1/model-governance/rollouts/{id}/tenant-monitoring-runs/{run_id}/review`
- `POST /api/v1/model-governance/rollouts/{id}/tenant-monitoring-runs/{run_id}/retract`
- `GET /api/v1/model-governance/rollouts/{id}/tenant-monitoring-runs/{run_id}/diff`
- `GET /api/v1/model-governance/rollouts/{id}/tenant-monitoring-runs/{run_id}/gate`
- `GET/POST /api/v1/model-governance/rollouts/{id}/monitoring-diff-cases`
- `POST /api/v1/model-governance/rollouts/{id}/monitoring-diff-cases/{case_id}/assign`
- `POST /api/v1/model-governance/rollouts/{id}/monitoring-diff-cases/{case_id}/recompute`
- `POST /api/v1/model-governance/rollouts/{id}/monitoring-diff-cases/{case_id}/dispose`
- `POST /api/v1/model-governance/rollouts/monitoring-gates/scan`
- `GET /api/v1/model-governance/rollouts/{id}/supervised-evaluations/{evaluation_id}/verification-report`
- `GET /api/v1/model-governance/rollouts/{id}/supervised-evaluations/{evaluation_id}/verification-report.csv`
- `POST /api/v1/model-governance/rollouts/{id}/supervised-evaluate`
- `POST /api/v1/model-governance/rollouts/{id}/supervised-evaluations/{evaluation_id}/submit`
- `POST /api/v1/model-governance/rollouts/{id}/supervised-evaluations/{evaluation_id}/review`
- `POST /api/v1/model-governance/rollouts/{id}/supervised-evaluations/{evaluation_id}/create-change-draft`
- `POST /api/v1/model-governance/changes/{change_id}/supervised-validation/review`
- `GET /api/v1/model-governance/risk-catalog`
- `GET /api/v1/model-governance/release-approval-dashboard`
- `GET/POST /api/v1/model-governance/changes/{change_id}/supervised-validation/attachments`
- `GET /api/v1/model-governance/supervised-validation/attachments/{attachment_id}/download`
- `POST /api/v1/model-governance/supervised-validation/attachments/{attachment_id}/revoke`
- `POST /api/v1/model-governance/supervised-validation/attachments/{attachment_id}/scan`（扫描器回写 `pending/passed/rejected`；服务端重新核验对象 SHA-256）
- `GET/POST /api/v1/model-governance/changes/{change_id}/validation-issuances`
- `GET /api/v1/model-governance/validation-issuances/{issuance_id}`
- `POST /api/v1/model-governance/validation-issuances/{issuance_id}/revoke`
- `POST /api/v1/model-governance/validation-issuances/{issuance_id}/reissue`
- `GET /api/v1/model-governance/validation-issuances/{issuance_id}/offline-package`（下载离线验签包）
- `GET /api/v1/model-governance/risk-catalog`（返回租户生效政策或平台默认目录）
- `GET/POST /api/v1/model-governance/risk-policies`、`POST /risk-policies/{id}/submit`、`POST /risk-policies/{id}/review`（租户政策四眼发布）
- `GET /api/v1/model-governance/risk-acceptances`、`POST /changes/{id}/risk-acceptances`、`POST /risk-acceptances/{id}/accept`、`POST /risk-acceptances/{id}/revoke`（风险接受台账）
- `GET /api/v1/model-governance/risk-acceptances/review-queue`、`POST /api/v1/model-governance/risk-acceptances/review-scan`（临期/逾期队列、租户内手动扫描）
- `GET /api/v1/model-governance/risk-reacceptances`、`POST /releases/{id}/risk-reacceptances`、`POST /risk-reacceptances/{id}/accept`、`POST /risk-reacceptances/{id}/revoke`、`GET /releases/{id}/in-service-risk`（在役模型再接受与运行门禁）
- `GET /api/v1/model-governance/risk-reacceptances/{id}/audit-package?format=full|regulatory`（再接受完整内审包或监管报送视图，包含稳定 `package_hash`/`report_hash`，并记录下载留痕）
- `GET /api/v1/model-governance/risk-reacceptances/review-queue`、`POST /risk-reacceptances/review-scan`（在役再接受续期责任队列和分阶段提醒）
- `GET /api/v1/model-governance/risk-review-queue?template_key={model_key}`（统一风险复核队列，实时汇总接受、续期、监控门禁和差异工单）
- `POST /api/v1/model-governance/rollouts/{id}/restart-after-release`

灰度结果回流只接收逾期、违约、损失等结果事实，不允许调用方重新填报预测分值或模型版本。新标签必须引用当前已发布的标签口径；事件定义、观察/宽限期、来源优先级、适用模型以及损失金额/风险暴露约束会随标签永久冻结。平台从决策当时的冻结路由读取选边、模型、分值、评级、准入和资产哈希；Decision API 样本还必须与同租户历史执行、企业、模型版本和结果哈希一致。批量导入按租户内批次键和载荷哈希幂等，保存来源数量对账与逐行回执，单行拒绝不撤销同批有效行。标签需由录入人以外的复核人核验，且观察截止时间到达后才进入监督评估；错误标签通过“旧版本已替代 + 新版本待核验”的版本链冲正，禁止覆盖原始事实。

一次监督评估只允许使用同一冻结口径，混合口径会被拒绝。只有 Champion 与 Challenger 两侧的事件/非事件样本均达到配置门槛时才计算 AUC 和 KS；事件率使用 Wilson 95% 区间，同时保存损失金额、风险暴露、损失率及区间，并把结论明确标记为 `statistically_reliable` 或 `directional`。评估可配置 200—5000 次固定种子的分层 bootstrap，封存 AUC/KS 95% 区间、双模型差异区间及 `significant_challenger_better`、`significant_champion_better`、`directional_only` 等信号；信号只提供统计验证线索，不替代独立验证和业务审批。快照同时输出按月稳定性趋势、评级/准入分群样本与事件率差异；由于当前标签未绑定受保护属性，分群结果明确标记为“非公平性结论”。样本不足时保留 `insufficient_maturity` 或 `insufficient_labels` 降级证据。完整监督证据可提交四眼结论审批；只有 `approved + promote_candidate + promotion_readiness=ready` 才能显式生成一个幂等模型变更草稿。生成前会再次校验口径、灰度资产、Champion 基线和 Challenger 配置，且不会自动提交、发布、恢复灰度或切换流量。

监督晋级草稿会自动绑定验证报告哈希、报告模板版本、风险分级建议和附件清单；模型制作者不能批准自己的独立验证意见。附件进入租户隔离对象存储并在下载和报告签发前重新核验内容哈希。扫描器通过最小权限 `models:scan` 回写扫描引擎、状态、原因、主体和时间；对象缺失或哈希漂移时回写会被拒绝。独立验证通过后还必须形成与当前监督绑定哈希一致的有效可信签发记录，且所有绑定附件必须为 `passed`，未扫描或扫描拒绝都会阻断签发、提交与发布。治理页的发布审批看板统一呈现监督报告、独立验证、风险等级、可信签发、发布版本和灰度重启阻断原因。发布审核通过后才允许使用“发布后重启观察”动作创建新的灰度草稿；该动作只复制固定比较资产和观察参数，不恢复旧策略、不直接切换流量，新的灰度计划仍需单独提交和四眼批准。

授权策略 API：

- `GET /api/v1/authority-policies`
- `GET /api/v1/authority-policies/active`
- `POST /api/v1/authority-policies/impact`
- `POST /api/v1/authority-policies/scenarios`
- `POST /api/v1/authority-policies/restore-drafts`
- `POST /api/v1/authority-policies`
- `PUT /api/v1/authority-policies/{id}`
- `POST /api/v1/authority-policies/{id}/submit`
- `POST /api/v1/authority-policies/{id}/review`
- `POST /api/v1/authority-policies/activation-scan`
- `GET /api/v1/authority-policies/activation-status`
- `GET /api/v1/authority-policies/{id}/evidence`
- `GET /api/v1/authority-policies/evidence/compare?base_policy_id=...&candidate_policy_id=...`
- `GET/POST /api/v1/authority-policies/{id}/evidence/anchors`
- `GET /api/v1/authority-policies/evidence/anchors/{anchor_id}`
- `GET /api/v1/authority-policies/evidence/anchors/{anchor_id}/receipt`
- `POST /api/v1/authority-policies/evidence/anchors/{anchor_id}/revoke`
- `POST /api/v1/authority-policies/evidence/anchors/{anchor_id}/replace`
- `POST /api/v1/authority-policies/activation-runs/{run_id}/acknowledge`
- `POST /api/v1/authority-policies/activation-runs/{run_id}/retry`
- `POST /api/v1/authority-policies/{id}/cancel-schedule`

### 授权策略自动调度

本地或生产调度器每 5 分钟执行：

```bash
cd supplier-risk-agent-demo
../.venv/bin/python -m backend.jobs.authority_policy_activation
```

同一个 UTC 五分钟窗口始终生成相同 `run_key`，因此进程重启、网络重试或多实例重复拉起不会重复切换策略。无到期策略或激活成功时进程返回 `0`；安全门禁阻断时返回 `2`，便于 CronJob 或监控系统直接触发基础设施告警。`GET /api/v1/authority-policies/activation-status` 同时返回最近自动运行、预计下次扫描、扫描周期、逾期秒数和调度健康状态。

### 授权策略证据包离线复验

从策略中心下载 JSON 后，可在仓库根目录离线执行：

```bash
cd supplier-risk-agent-demo
../.venv/bin/python -m backend.jobs.verify_authority_policy_evidence \
  "/path/to/AUTH-2026.08-授权策略审计证据包.json"
```

仅使用文件本身时，工具返回 `self_sealed`，表示包内哈希和审计链一致，但不能单独证明文件来源。若平台可信锚点台账、审计台账、邮件封存或其他独立可信渠道已经保存了下载时的哈希，应同时传入：

```bash
../.venv/bin/python -m backend.jobs.verify_authority_policy_evidence \
  "/path/to/evidence.json" \
  --expected-hash "<independently-saved-sha256>"
```

平台策略中心的“可信锚点签发台账”可下载当时冻结的原始 JSON，并显示登记哈希、锚点哈希和当前信任状态。只有 `trust_eligible=true` 的锚点才能作为 `--expected-hash` 的可信来源；已撤销记录即使技术完整也仅用于历史追溯。外部锚点、包内封印或任一审计链不一致时进程返回 `2`；全部通过时返回 `0`。

若同时下载了“锚点核验回执”，可把回执状态、审计链检查点与冻结包一起离线复验：

```bash
../.venv/bin/python -m backend.jobs.verify_authority_policy_evidence \
  "/path/to/evidence.json" \
  --anchor-receipt "/path/to/anchor-receipt.json"
```

如已通过审计邮件、档案系统或其他独立渠道保存回执哈希，可再传入 `--expected-receipt-hash "<sha256>"`。工具会同时要求证据包有效、回执未被修改、包哈希与锚点一致、登记技术完整且回执时点仍具可信资格；已撤销回执返回退出码 `2`。单独持有回执文件仍属于自封印证据，且无法感知回执生成后的撤销，因此正式使用前应从平台重新取得最新回执或查询最新状态。

### 单户治理证据包

客商中心可按当前认证租户内的一家企业生成治理证据包。包内聚合客商主数据、企业数据和字段血缘、指标观测、评级运行、审批与偏差、资料及补件、信用报告哈希、授信与额度流水、贷后预警/风险事件/控制条件、通知闭环和相关业务审计链。平台共享模型、评分卡、规则和管线不复制成租户私有数据，只记录固定版本、配置哈希及可关联的平台审计终端检查点。

证据包明确列出缺失域并给出 `complete`、`partial` 或 `limited` 等级；等级只表示当前已归档范围，不会把缺失评级、报告或授信虚构为完整证据。文档正文、对象存储内部路径、API 密钥和密钥引用不会进入包内。生成时间不参与包级 SHA-256，因此同一业务状态可以稳定复验。

主要接口：

- `GET /api/v1/governance-evidence/counterparties/{counterparty_id}`：在线生成并查看；
- `GET /api/v1/governance-evidence/counterparties/{counterparty_id}/download`：下载 JSON；
- `POST /api/v1/governance-evidence/verify`：复验包级封印、租户边界、记录摘要与内嵌审计链。

下载后也可完全离线执行：

```bash
cd supplier-risk-agent-demo
../.venv/bin/python scripts/verify_counterparty_evidence.py \
  "/path/to/counterparty-governance-evidence.json" \
  --expected-hash "<independently-saved-sha256>"
```

未提供独立哈希时结果为 `self_sealed`；同时提供并通过外部哈希比对时为 `externally_anchored`。复验通过返回退出码 `0`，证据被修改或范围不一致返回 `1`，文件无法读取或 JSON 无效返回 `2`。

主要 API：

- `GET/POST /api/v1/model-governance/changes`
- `PUT /api/v1/model-governance/changes/{id}`
- `POST /api/v1/model-governance/changes/{id}/submit`
- `POST /api/v1/model-governance/changes/{id}/review`
- `GET /api/v1/model-governance/releases`
- `POST /api/v1/model-governance/releases/{id}/rollback`
- `GET/POST /api/v1/model-governance/outcomes`
- `POST /api/v1/model-governance/outcomes/{id}/verify`
- `POST /api/v1/model-governance/outcomes/batch`
- `GET/POST /api/v1/model-governance/outcome-imports`
- `GET /api/v1/model-governance/monitoring-summary`
- `GET/POST /api/v1/model-governance/runs`
- `GET/POST /api/v1/model-governance/schedules`
- `PUT /api/v1/model-governance/schedules/{id}`
- `POST /api/v1/model-governance/schedules/run-due`
- `GET /api/v1/model-governance/governance-notifications`
- `GET /api/v1/model-governance/issues`、`POST /api/v1/model-governance/issues/scan`
- `POST /api/v1/model-governance/issues/{id}/remediation`
- `POST /api/v1/model-governance/issues/{id}/submit-revalidation`
- `POST /api/v1/model-governance/issues/{id}/review`

### 信用评级与授信决策报告

报告只能基于状态为“已完成”的审批单生成。生成前重新校验审批单关联的评级运行归属、模型快照编号、评级结果哈希，以及每一份关联资料的客商归属、对象存在性和 SHA-256 指纹。同一审批业务快照重复请求时返回原归档版本，不重复生成报告。

报告元数据、业务快照和 PDF 对象分别持久化；报告生成同时向报告聚合和审批单聚合写入哈希审计链。完整性接口同时复算业务快照和 PDF 文件指纹，任一不一致都会阻止下载。报告生成权限仅开放给风控经理和授信审批人，客户经理与审计人员可以只读查看和下载，模型管理员不能读取最终授信报告。

主要 API：

- `GET/POST /api/v1/credit-reports`
- `GET /api/v1/credit-reports/{id}`
- `GET /api/v1/credit-reports/{id}/integrity`
- `GET /api/v1/credit-reports/{id}/download`

生产环境随应用安装 `reportlab` 即可在 API 进程内生成 PDF。本地受限环境也可通过 `PDF_RENDERER_PYTHON` 指向已安装 ReportLab 的隔离 Python 运行时；中间文件只写入 `tmp/pdfs/` 并在生成结束后清理。

### 审批决策偏差治理

最终策略提交前，平台会以审批单冻结的额度建议为基准，计算最终审批在结论、额度、账期、准入策略和监控频率上的差异。结果分为“模型一致、审慎收紧、风险放宽、混合调整、最终拒绝”，并按幅度标记无偏差、一般偏差或重大偏差。

只要存在差异，就必须选择原因类别并填写不少于 10 个字的具体说明；账期延长、准入策略放宽或监控频率降低时，还必须登记补偿性控制措施。最终额度高于模型建议仍被硬性阻止，需要退回额度建议环节重新评估。审批单、偏差台账和授信台账在同一事务内提交，任一环节失败都会整体回滚。

偏差台账只对风控经理、授信审批人、审计人员和平台管理员开放：

- `GET /api/v1/decision-governance/variances`
- `GET /api/v1/decision-governance/summary`

归档报告会同步冻结偏差方向、重要性、原因和补偿措施，确保人工决策与模型建议之间的差异能够被复核。

### 企业原始数据接入与字段血缘

企业数据不再以可覆盖的单份 JSON 作为唯一事实。每个导入批次必须带有目标客商、统一社会信用代码主体锚点、来源类型、来源名称、数据截止日期、证据引用和幂等任务编号；平台将载荷拆分为最多 500 个叶子字段，并为每个字段保存独立值哈希和证据定位。

来源优先级由服务端按字段域固定：主体与股权字段优先官方工商，财务字段优先审计财务，外部风险字段优先风险数据源，内部交易字段优先 ERP。查询当前画像时先选择时效内数据，再比较字段域来源优先级和观测时间；任何不同值都会保留为候选并登记冲突，不会静默删除低优先级证据。ERP 交易字段默认 30 天、外部风险 90 天、工商/经营 365 天、财务 540 天，查询时动态重算是否超期，未决候选冲突同时进入当前画像质量分。

主要 API：

- `GET/POST /api/v1/data-governance/imports`
- `GET /api/v1/data-governance/counterparties/{id}/profile`
- `GET /api/v1/data-governance/counterparties/{id}/lineage?field_path=...`
- `GET /api/v1/data-governance/counterparties/{id}/conflicts`
- `GET /api/v1/data-governance/counterparties/{id}/rating-readiness?template_key=corporate_credit_v2`
- `GET/POST /api/v1/data-governance/resolutions`
- `POST /api/v1/data-governance/resolutions/{id}/review`

客户经理和风控经理可以导入；模型管理员、授信审批人和审计人员只读查看；企业客户不能读取内部字段治理明细。单批载荷最大 512KB，任务编号相同且载荷相同返回原处理结果，任务编号相同但载荷变化会拒绝处理。

### 字段冲突裁决与质量闭环

存在多个不同候选值时，平台首先保留全部来源事实，并按“时效内优先、字段域来源优先级、观测时间”生成系统推荐值。客户经理或风控经理可以选择任一候选值并提交来源确认、文件核验、主数据系统确认或人工调查依据；裁决提议人与审核人必须分离，只有风控经理、授信审批人或平台管理员拥有审核权限。

审核通过后，当前企业画像使用裁决值，未决冲突数、质量评分、模型映射状态和评级输入快照同步重算。裁决绑定当时全部候选字段的快照哈希；如果后续导入新证据，旧裁决不会继续静默生效，冲突会自动标记为“新证据触发重开”，必须基于新的候选集合重新提议和审核。评级输入快照同时纳入裁决编号和冲突状态，因此审批选模后发生裁决或冲突重开，也会触发现有的数据快照漂移保护。

### 治理字段到模型输入

材料增强型工商企业模型不再直接读取英纳法静态展示对象。`corporate-governed-input-v1` 映射快照将治理画像转换为模型字段：例如最新期资产从万元换算为亿元，收入与利润使用材料约定的跨期加权值，成立年限按模型截止日计算，纳税信用选择最新年度，经营状态转换为布尔指标，ERP 比率保持 0-1 口径。每个映射结果同时记录目标字段、源字段 ID、来源名称、公式、映射值和时效/冲突状态。

门禁分为四种状态：`blocked` 表示必需字段缺失并拒绝计算；`review` 表示可以计算但因超期、冲突、质量分或内部交易缺口必须人工复核；`pass` 表示覆盖率、时效、冲突和内部交易完整性均达到自动决策要求；尚未启用治理映射的旧模板使用 `legacy` 兼容模式。直接评级、计算链、指标影响模拟和审批流中的模型选择/评分共用相同映射逻辑，评级运行的 `input_json._data_governance` 保存完整映射快照及数据哈希，`input_hash` 独立封存全部模型输入。审批流会比较选模预检与正式评分时的数据快照，数据变化后必须重新选模，后续额度建议和信用报告也会同时校验输入与结果哈希，确保评级可精确回放且无法静默替换。

### 授信落地与贷后管理

企业风险指标池已通过显式贷策层接入最终授信策略。主评分保持原始分值和原始评级，筛查层根据标准分、完整度、关键低分指标数及缺失数命中规则，再按最严格原则收紧评级、额度、账期、准入与监控频率。策略层不会放宽强规则结论，并保存调整前后快照、命中表达式和动作；模型治理草稿可配置这些规则并执行全样本影响评估。

最终审批会显式冻结批准额度、批准账期、准入策略、监控频率和授信有效期，并与授信台账在同一个数据库事务中提交；如果额度落账失败，审批单不会被错误标记为完成。最终批准额度不得高于模型建议额度，需要上调时应退回额度建议环节重新评估。

审批完成页会集中展示最终决策、批准额度与账期、模型建议到人工决策的偏差、封印报告状态、授信台账状态和首次贷后复评日期。具备权限的用户可从交付清单直接定位归档报告，或跳转并自动选中由当前审批生成的授信台账；拒绝和撤回申请仅展示关闭原因，不误导为已形成授信。

贷后工作台会将严重预警、冻结/到期、复评临期、授信临期和高使用率转换为可筛选的风险信号，并按业务紧急程度自动排列授信队列。授信详情根据当前状态给出下一最佳动作，明确客户经理、风控经理、授信审批人或运营值班的责任边界，同时显示当前登录身份实际拥有的额度交易、复评、风险事件、预警处置和授信控制能力。所有授信、交易、事件、预警和控制条件接口都从认证主体取得租户，不接收客户端指定租户；跨租户对象统一返回不存在。页面发起的扫描只处理当前租户，后台全域 SLA 调度使用不暴露为业务 API 的系统扫描入口。

客户经理可以从非关闭授信直接发起续授信。平台沿用主体注册信息，将流程定位到资料上传环节，并在审批单中冻结来源授信、原审批、发起时额度余额、申请额度、账期和业务原因。数据库部分唯一索引保证同一来源授信最多只有一个处理中或待补件的续授信申请；完全相同的重试返回原申请，不同参数的重复发起会明确提示在途申请。

资料中心会基于原审批单生成续授信差异清单，逐项区分“可承接、已承接、本次资料、必须更新、来源过期、来源缺失”。承接操作重新复制对象并复验 SHA-256，不直接引用或改写原审批证据；新资料记录保存来源资料、承接人和承接时间，数据库唯一约束保证重复点击或并发请求不会重复落档。已承接记录冻结原核验结论，如需更新必须上传本次新版本。营业执照、章程、法人身份、股权/受益所有人和资质证明按资料类型设置 180—365 天复用窗口；最近一期财务报表、近三年审计报告、征信授权书和业务合同等动态资料始终进入本次更新门禁。

审批通过时系统读取来源台账的实时已用余额，在同一事务内关闭旧台账、清零旧余额、创建新台账并写入期初承接余额；任一步失败则审批、旧台账和新台账全部回滚。

在途续授信不会自动冻结旧授信，符合原台账状态和权限的业务仍可占用或回款；发起时余额只是历史申请快照，最终承接使用生效时的最新余额。来源交易与续授信竞争时以数据库版本校验保护：冲突返回409并回滚该次审批落地及全部关联写入，调用方须刷新台账和审批后重试。若最新余额已超过拟批准额度，仍按原业务规则阻断，不能忽略余额强行承接。承接后旧台账禁止新增交易，但原已成功交易可继续按原号核对，不重复入账。

续授信生效时，若承接余额达到新批准额度的90%，同一事务立即为新台账生成严重高使用率预警，无需等待下一次扫描。旧台账归零关闭时只自动闭环其高使用率预警，说明中记录新台账编号，承接审计记录本次闭环的预警ID；新台账激活审计记录是否新开使用率预警。原司法、经营等风险事件及关联预警不会因余额转移而自动解除，审批采纳的控制措施继续形成新台账的待落实任务；回款使使用率降低只闭环使用率预警，不代替风险处置或控制措施完成。重复扫描复用新台账原预警，不重复生成。

直接压降额度和预警处置中的压降操作同样按新额度立即检查90%使用率阈值，生效和冻结台账均适用；沿用原使用率预警ID，不因再次触发重复建单。额度改变、相关风险处置、使用率预警及审计在同一事务内完成，包括审计提前flush；并发冲突返回409，失败方不能留下部分额度/预警/风险状态。两种入口的真实PostgreSQL竞争回归分别核对只有一份变更及完整审计链。人工“持续监控并闭环”保留原有处置含义；生效台账仍满足触发条件时，后续扫描会重新打开同一使用率预警，原处置依据仍保留在审计中。

授信金额与交易金额使用 `NUMERIC(18,2)` 定点数。额度交易通过业务交易号保证幂等，并使用台账版本号防止并发超额占用；达到 90% 使用率自动生成严重预警，额度释放后自动闭环。扫描任务识别复评逾期、30 天内到期和已到期授信，已到期台账会立即禁止继续用信。

冻结或到期只阻断新增占用，存量已用余额仍可回款归还，尚未扫描但实际已到期的台账同样适用。回款不得超过已用余额，不会解冻授信、延长有效期或自动消除到期预警；零余额不能新增归还，已关闭台账不能新增交易。风控/审批角色可在到期台账结清后执行关闭，存在余额时仍禁止关闭。贷后页面按交易类型显示可操作状态、金额上限和原因说明，冻结/到期有余额时默认进入归还操作。

贷后汇总以响应中的 `as_of` 为共同统计时点：`used_limit` 表示全部待回款余额，包含生效、冻结、到期及异常关闭/未知状态的未结余额。`approved_limit`、`available_limit`、`active_facilities` 和高使用率账户数仅统计实际未到期的 active 台账；实际到期但尚未扫描的账户不再提供可新增占用额度。响应同时提供生效、冻结、到期、关闭、其他状态余额及受限未结合计，冻结后已到期的余额只计入到期项。汇总和页面均保留客户及租户范围，不因冻结或到期隐藏风险敞口，汇总读取不会扫描或改变台账状态。

额度交易在发送前将交易号、类型、金额、版本和原因保存到当前浏览器标签页的 `sessionStorage`，按租户、登录主体、客户端及台账隔离；自动号使用 UUID，快速重复点击共用同一次请求。网络错误、5xx、会话失效或暂时无权访问时，结果仍视为待核对，原内容锁定，切换页面或在同一标签页刷新后可使用原交易号核对。即使余额、版本或状态已变化，原请求仍可发送至服务端按幂等规则核对；已经入账的交易不会再次入账。明确的409/422业务或版本拒绝解除当前锁定并刷新台账；确认成功后清除待核对记录，刷新失败则提示先刷新页面核对再提交新交易。无法保存或恢复记录损坏时阻断新提交，须先核对流水并处理存储问题。此机制只覆盖当前标签页会话，不保证关闭标签页、清除站点数据或更换浏览器后恢复；`sessionStorage` 不是审批或入账凭据，入账结果以服务端流水为准。

申请、建议、批准、续授信、交易及管控金额只接受有限数值，拒绝布尔值、数字文本和超出 `NUMERIC(18,2)` 范围的金额；入账继续采用按分四舍五入，申请/通过类批准/续授信/交易在按分计量后须大于零。模型拒绝建议和拒绝审批保留零额度，管控目标也允许零。账期须为 0—365 的整数天数，0 表示现结；授信有效期为 30—1825 的整数天数。小数天数不会再静默截断，文本和布尔值不会转换为天数。

审批、会签及额度命令的版本号须为正整数；布尔、文本和浮点版本号返回422，合法但过期的版本保持409语义。最终审批先校验输入再生成偏差证据和台账，非法命令不能留下审批变更、偏差、额度交易、预警或审计事件。SQLite与真实PostgreSQL共用的完整授信回归同时核对这些失败请求前后的持久化状态，并继续完成合法会签、用信和回款。

最终审批结论、准入策略和监控频率必须使用支持的文本选项，未知文本、布尔、数组和对象返回422。既有“正常/优先/标准准入”和“不建议准入”等名称继续保留，后者必须对应拒绝结论。周度监控按7天、半年/半年度按180天排定首次复评，不再对这些已知名称使用默认月度周期；偏差比较与页面建议结论也使用对应含义。已完成审批不能再次推进、自动编排、执行异常动作或会签，接口保持409且不追加业务证据。

风险事件在租户内以“来源 + 外部事件号”作为幂等键，兼容企查查、ERP、回款监控等多个数据源使用各自编号空间，也允许不同租户复用外部系统编号。事件接入后自动形成租户内关联预警；处置时风险事件、预警状态和授信控制在同一事务中更新。运营角色可确认或持续监控闭环，冻结、解冻、额度压降和关闭授信仅开放给风控/审批角色。目标额度不能低于已用额度，存在额度余额时禁止关闭授信。

风险事件的并发重复推送覆盖完整写入事务：同租户、同来源、同外部事件号且内容及台账相同，返回已保存的事件和预警回执，不重复产生事件、预警或审计；同号不同内容的并发请求返回409，不能覆盖先提交内容。已存在记录的顺序重发继续按原规则校验内容。事件插入、预警和审计提前flush都纳入失败回滚。两人同时提交同一版本的贷后复评时只有一人成功，另一人返回409；评级、下次复评时间、复评到期预警闭环及审计保持同一份已提交结论。冲突后需刷新核对，不自动覆盖他人复评。

预警“确认接收”只表示已接收，不等于风险事件已解除。相同预警同时确认时返回已提交的同一回执，只记录一次审计；若其他操作已先闭环，确认返回当前已闭环结果，不重开预警，页面显示已闭环。先确认后提交旧版本处置时返回409，需刷新预警后再决定是否处置；先处置后到达的确认不改变处置结论、风险闭环或冻结结果。同一台账不同预警争用审计父链时，未提交的确认完整回滚并返回409，刷新后可重新确认。重复查询已确认/已闭环回执不追加审计；确认与处置必须保留当前租户范围。

控制条件的延期申请、批准、驳回及完成共用条件版本保护。申请或审批延期会递增条件版本，即使申请/驳回没有改变截止日；后续命令须读取最新条件版本，旧版本返回409，不自动覆盖或重做人工决定。前端操作成功后已自动刷新，API调用方同样须重新查询台账。延期与完成竞争时只有先提交的操作生效；条件完成后不能插入在途延期，先提交的申请在刷新后完成条件时一并取消。批准或驳回延期会把原待审批通知置为已读，并通知申请人；完成条件会取消待批延期、关闭对应预警、结束相关待办并保留审计。任何并发失败均回滚条件、延期、预警、通知与审计，包括commit之前的flush，不会改变授信余额或清除其他未完成条件。

旧扫描不能用已失效的条件快照重开预警：条件完成或延期批准先提交后，竞争扫描完整失败，保留已关闭的预警、截止日、延期结果和审计。贷后扫描和运营人工 SLA 扫描返回409，刷新核对后可重新扫描；全域调度记录失败、保留失败通知，按已有人工恢复流程重试成功后关闭失败通知，不能记为成功或静默吞掉冲突。扫描实际改变条件预警时会校验并递增条件版本；没有实际变化的重复扫描不递增条件版本。嵌入 SLA 的扫描使用commit=False，由外层统一提交/回滚，包括调用前已经执行的工作。

台账类预警同样保护其依据的余额、生命周期和复评版本。回款结清、复评完成、续授信承接或关户先提交时，旧扫描不能重开已消除的使用率/复评预警，也不能给已关闭台账新增临期预警；租户扫描返回409、全域调度记录failed，整次扫描回滚。扫描先新开或重开有效预警时递增台账版本，在途旧版本回款/复评返回409，须刷新核对后重试；不改变余额、额度、评级、有效期或审批结论，没有变化的重复扫描不递增台账版本。余额交易仍按原交易号核对幂等回执。

主要 API：

- `GET /api/v1/credit-facilities` 与 `GET /api/v1/credit-facilities/{id}`
- `POST /api/v1/credit-facilities/{id}/transactions`
- `POST /api/v1/credit-facilities/{id}/reviews`
- `POST /api/v1/credit-facilities/{id}/renewals`
- `GET /api/v1/credit-facilities/alerts`
- `POST /api/v1/credit-facilities/alerts/{id}/acknowledge`
- `POST /api/v1/credit-facilities/alerts/{id}/dispose`
- `GET /api/v1/credit-facilities/risk-events`
- `POST /api/v1/credit-facilities/{id}/risk-events`
- `POST /api/v1/credit-facilities/{id}/controls`
- `POST /api/v1/credit-facilities/{id}/control-conditions/{condition_id}/complete`
- `POST /api/v1/credit-facilities/{id}/control-conditions/{condition_id}/extensions`
- `POST /api/v1/credit-facilities/{id}/control-conditions/{condition_id}/extensions/{extension_id}/review`
- `POST /api/v1/credit-facilities/scan`
- `GET /api/v1/documents/renewal-carryover`
- `POST /api/v1/documents/renewal-carryover`

审批异常流程支持退回补件、驳回、客户经理撤回及审批意见。退回后会清理失效的下游模型/评分/额度数据，并按指定补件类型重新校验；所有动作使用可信登录身份、乐观版本号和哈希审计链留痕。每个环节设置独立 SLA，API 返回开始时间、截止时间、剩余秒数和正常/即将超时/已超时/已暂停/已停止状态。审批单进入待补件后不再产生主流程超时通知，由补件任务自身 SLA 接管计时；补件完成后恢复审批 SLA。

### SLA 扫描与催办

扫描器同时检查审批环节和活跃补件任务，按剩余时限分为“即将超时”、 “已超时”和“升级处置”三级，并自动回收超过 4 小时的个人认领租约。补件退回时由客户经理负责并启动 48 小时 SLA，替换版本上传后转交风控经理并重启 24 小时 SLA；持续超时 4 小时后升级给运营及相关业务角色。生命周期通知和 SLA 通知分别以事件/重传次数或任务/SLA 开始时间、等级和接收角色组成唯一去重键，重复请求或重复扫描不会重复投递。每次入口调用先原子获取 `sla_scan_leases` 全局租约并写入 `sla_scan_started`，随后由独立心跳线程每 60 秒将硬过期时间续至未来 30 分钟；业务处理每 25 项及关键阶段重新校验租约，最终提交前锁定并确认仍由本执行持有。没有闭合事件的轨迹运行 10 分钟后进入超时预警，但只要心跳持续就不会被自动接管；心跳中断 30 分钟后下一执行才可接管并持久补记 `sla_scan_execution_timed_out`。运营管理角色可在预警后通过 `POST /api/v1/operations/sla/lease/release` 提交当前执行编号和原因受控释放，形成 `sla_scan_execution_force_released` 审计；旧进程在下一检查点发现失锁后回滚未提交业务写入，补记 `sla_scan_execution_lease_lost` 和迟到终态，不会覆盖接管者数据或释放接管者租约。后台任务再按 UTC 五分钟时间桶生成 `sla-scheduler:YYYYMMDDTHHMMZ:5m` 任务键；重复任务键直接返回首次运行结果并标记 `deduplicated=true`，不会新增扫描审计或重复执行贷后升级。已有扫描占用租约时，后台任务返回 `status=skipped` 和当前占用详情，并用 `sla_scan_skipped` 事件去重留痕，不将正常互斥误报为系统故障。执行失败时进程以退出码 `2` 通知外部基础设施，因租约失效主动中止则使用退出码 `3` 且不制造系统故障告警；错误事务整体回滚后另行保存安全错误类型，避免把数据库连接凭据写入运营台账。人工重试以 `retry` 作为独立运行来源，不会伪装成新的自动调度心跳；恢复成功后失败行保留并标记“失败已恢复”，从而同时保留故障事实与恢复证据。每条通知保存审批单、企业和补件任务导航目标；用户选择“前往处理”时先落已读审计，再跳转到实际业务对象。每次有效扫描无论是否生成通知都会写入独立审计事件。运营角色可通过 `GET /api/v1/operations/document-corrections` 查看活跃任务，并通过 `POST /api/v1/operations/document-corrections/{id}/actions` 执行催办、转派或延期；所有动作要求任务版本号和业务原因。

本地手工运行：

```bash
cd supplier-risk-agent-demo
../.venv/bin/python -m backend.jobs.sla_scan
```

生产环境可由 Kubernetes CronJob、systemd timer 或 Celery Beat 每 5 分钟调用同一命令；调度任务使用稳定窗口键并由审计根事件唯一约束兜底，多实例重试不会形成第二次有效运行。运营 API 为 `GET /api/v1/operations/sla/summary`、`GET /api/v1/operations/sla/scans?limit=10`、`POST /api/v1/operations/sla/scan`、`POST /api/v1/operations/sla/lease/release` 和 `POST /api/v1/operations/sla/scans/{run_key}/retry`；租约释放要求任务管理权限、当前执行编号和 5—1000 字核验原因，人工重试则要求扫描权限且仅允许处理尚未恢复的失败任务。扫描历史接口默认返回最近 10 次、最多 100 次运行、人工/自动/重试来源、心跳健康分级、终止原因、哈希证据链及完整性校验、恢复状态和风险趋势。通知 API 默认最多返回最近 100 条，可通过 `limit` 调整，最大 200 条。

### 资料对象存储

本地默认写入 `data/uploads/`。生产环境设置以下变量即可切换到兼容 S3 的 MinIO 或云对象存储：

```bash
export STORAGE_BACKEND=s3
export S3_ENDPOINT_URL='http://127.0.0.1:9000'
export S3_BUCKET='risk-documents'
export S3_ACCESS_KEY_ID='...'
export S3_SECRET_ACCESS_KEY='...'
```

平台不以原始文件名作为存储路径；对象键使用企业 ID 和随机文档 ID，下载时根据数据库元数据恢复原始文件名。
上传会同时校验声明类型、扩展名和文件签名；绑定审批单时还会校验审批单确实存在且属于同一客商。对象写入成功但元数据落库失败时会尝试清理对象；存储不可用导致清理失败，或上传响应中断而无法确认写入结果时，仍需运维核对孤儿对象，不能保证自动清理成功。
资料下载在本地和S3模式均区分真实缺失（404）与正文大小/指纹不符（409）。S3权限拒绝、桶不存在、服务/连接故障及读取中断返回503和固定 `reason_code=object_storage_unavailable`，不把存储访问失败当成资料缺失，也不回显桶名、对象键、地址或SDK凭据细节。S3下载流在成功和读取失败时均关闭；失败不会修改资料的指纹、审核状态或版本，也不自动重试上传/删除。上传失败后先核对资料列表与存储，不应把503理解成远端必定未写入。

成功下载还须先提交 [下载审计](docs/document-download-audit.md)：在原资料hash链记录实际subject/client、租户、资料版本与指纹，响应头关联持久事件；审计失败返回503且不返回文件。资料读取期间变更返回409，PostgreSQL行锁串行化并发下载事件，资料本身版本不变。事件仅表示文件已校验并准备返回，不证明浏览器完整接收；GET下载属于业务只读、审计追加，恢复工具与验收快照按这一语义核对。
离线SDK协议与业务API回归见 `tests/test_storage.py`、`tests/test_api.py` 中的S3场景；这些测试使用合成响应，不证明客户S3连通、备份、保留策略或恢复验收通过。
需要验证实际服务协议时，可使用 [本机S3服务联演](docs/s3-service-rehearsal.md)：显式提供已核验的SeaweedFS工具，启动隔离S3与独立API，实际上传、下载、核验，并检查缺失、损坏、权限、跨租户和服务中断。结果仍是本地联演，不能替代客户S3/保留策略/备份证据。

新普通资料保存S3上传实际返回的VersionId，后续读取、核验、承接和下载审计均绑定该版本；原版本缺失不回退最新对象。迁移0124不回填历史版本，有绑定时拒绝有损降级；本地附件备份入口拒绝S3绑定，不能伪装恢复成功。范围、权限及限制见 [资料版本绑定](docs/document-object-versions.md)。

迁移0125进一步覆盖信用报告PDF和模型验证附件，固定版本进入完整性检查、扫描回写与可信签发；模型发布检查签发包与当前附件版本/状态一致，历史包不重封。信用报告每次生成使用独立对象键，失败/并发清理不删除已归档PDF。PostgreSQL+本地附件备份现包括普通资料、报告和全部验证附件，三类任一S3绑定均拒绝；任一文件缺失不能通过恢复验收。

模型验证附件另有[下载与状态变更一致性保护](docs/model-validation-attachment-consistency.md)：读取文件后锁行刷新并复核绑定，读取期间已撤销返回410、扫描/绑定变化返回409，不返回旧文件；下载审计、撤销和扫描回写按同一附件行串行提交。审计或数据库暂不可用返回脱敏错误，成功提交后不再查询构造响应。下载本身不代表扫描通过；签发/发布仍按原passed门禁执行。

已有指定对象版本可按 [客户S3保留状态核验](docs/customer-s3-retention-verification.md) 使用只读探针，固定私有配置hash、明确VersionId和独立正文指纹，实际检查版本控制、版本保留期限及读取前后一致性。探针只发GET/HEAD、不修改客户存储，失败脱敏，输出不是客户通过证据；它本身不调用业务下载API，仍须独立核对版本绑定、下载审计及原对象存储回执。
审批中的“上传资料”和“补充资料”不能手工填报完成状态：系统会读取审批单实际关联且经风控逐项核验通过的资料记录，复核客商归属、对象是否存在及 SHA-256 指纹。初始资料至少包含营业执照和一项财务/业务/授权资料；进入发起审批前，营业执照、征信授权书以及“财务报表、近三年审计报告、最近一期财务报表”中的至少一项必须核验通过。退回补件指定“业务合同”时，“主要业务合同”可按统一等价规则满足门禁。完整指标池与资料核验说明见 `docs/enterprise-risk-indicator-pool.md`。

## Test

From the repository root:

```bash
cd supplier-risk-agent-demo
../.venv/bin/python -m pip install -r requirements-dev.txt
env -u DATABASE_URL APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false ../.venv/bin/python -m pytest tests -q
```

测试使用独立临时数据库。运行全量迁移回归时不要全局设置 `DATABASE_URL`，否则可能覆盖迁移测试自己的临时目标；API 模块导入不会再自动建表。新的启动安全回归使用子进程清理认证环境，独立验证默认拒绝启动与数据库零写入，不会因测试命令显式启用开发身份而遗漏正式安全默认值。

## 风险筛查指标快照（第167阶段）

包含风险筛查阶段的租户资产图会按租户目录解析指标定义、依赖和最终有效权重，并保存 `tenant-screening-indicators-v1`、`screening_snapshot_hash`。模型选择权重优先于指标默认权重；目录固定版本、租户覆盖、暂停及授权检查均生效。同步决策、异步任务、双模型比较和发布包候选回放执行冻结定义，不再回读全局活动指标池或部署后的默认选择配置。Decision contract 为 `2026-10-10-r5`，沙箱可展开查看指标版本、来源与生效权重。

缺少指标定义、依赖不完整或循环时拒绝解析；尚未执行的历史任务/灰度快照若未冻结筛查指标及完整性证据，返回 `ASSET_SNAPSHOT_INCOMPLETE`，应重新提交任务或重新走灰度审批。定义/权重不一致返回 `ASSET_INTEGRITY_FAILED`。已完成的历史幂等结果保留原记录，不重算、不补造冻结证据。无管线的 legacy 路径及独立指标工厂预览仍使用原活动目录，不能与租户固定管线的版本承诺混同；输入资料不足的处理仍沿用原模型策略。

## 风险筛查输入诊断（第168阶段）

Decision contract `2026-10-10-r6` 的只读预检新增独立 `screening_readiness`，使用冻结指标和正式求值器计算诊断，不执行模型评分、规则动作或保存业务决策。逐指标区分输入缺失、依赖不可用、表达式无效、算术异常、非有限数值及输入/分箱异常，展示需要检查的字段、有效权重与 `missing_score`。同步/异步决策按实际筛查输出保存同结构诊断及哈希；预检输入或资产发生变化后需重新检查。

该诊断为 `diagnostic_only`，不改变既有准入政策或整体输入门禁。数值0与布尔false不算缺失；NaN/Infinity不进入正常分箱，按已有缺失计分降级。表达式保留短路行为，仅报告实际访问失败的字段及已访问的不可用依赖；“已求值”表示当前引擎可计算，不证明来源真实、字段业务口径合理或风险不存在。无筛查阶段与缺少实际证据分别显示，不补造历史诊断。

## 批量失败项修正（第169阶段）

批量任务台账支持展开失败项字段诊断，通过“生成新请求并修正”带入单笔沙箱；该动作只准备草稿，不重跑成功项，不修改原任务。`GET /api/v1/decision-jobs/{job_id}/failures/{item_index}/draft` 要求决策执行权限和同租户归属，检查原请求/结果哈希，生成新request_id，清除旧资产版本覆盖，保留原输入来源、业务场景及调用方严格证据要求。页面刷新当前租户目录并选择当前可用版本，修正资料后须重新预检、明确执行。

草稿携带 `metadata.recovery_origin`。预检及新执行会验证失败索引、原请求号与批次证据哈希，拒绝跨租户、成功项、篡改或复用原request_id；当前平台质量策略仍必须通过。成功后trace与审计记录已核验来源、输入来源和资产选择是否改变。新请求是独立计算，不承诺重现旧冻结图；原失败记录保留。当前支持逐笔修正，不提供无审查的整批自动重试。Decision contract 为 `2026-10-10-r7`。

## 输入质量门禁独立复核（第170阶段）

租户与产品工作台的“输入质量门禁”按默认及各业务场景的最终有效要求展示变更影响。门禁收紧可以直接保存；任何 `required → observe` 放宽（含移除强制覆盖、默认场景放宽及混合变更）必须提交待复核申请，由不同主体的另一名平台人员批准。待复核期间原策略继续生效，提出人只能撤回，独立复核人可批准或驳回。

`/api/v1/tenant-admin/tenants/{tenant_id}/decision-input-policy/changes` 提供列表与提交，`/{change_id}/review`、`/{change_id}/cancel` 提供复核和撤回。原PATCH入口拒绝放宽，不能通过旧客户端绕过。批准检查提案完整性、提案乐观锁、租户版本与原策略哈希；基线过期须撤回/驳回后重提。策略、批准记录与审计在同一事务生效，同租户仅一个待复核申请。数据库迁移0122保留复核历史，存在证据时拒绝有损降级。新决策采用批准后的策略，历史幂等结果不重算。

## 批量成功项只读核验（第171阶段）

批量任务台账的成功项可直接“查看证据”，在原台账内展开评分/评级、建议额度/账期、执行时输入门禁、冻结指标、实际求值诊断、规则轨迹及完整Trace。`GET /api/v1/decision-jobs/{job_id}/results/{item_index}/evidence` 要求同租户 `decision_api:view`，审计人员可查看，不需要执行权限。服务端重新核对批次请求/资产/结果/终端哈希及成功项与单笔请求、输入、资产、结果、Trace、终端证据的一致性，异常时拒绝展示详情。

查询不执行模型、不改写批次、不创建审批，响应no-store。命中历史幂等结果时明确标记“首次执行资产与策略”，不误称本批次按新快照重算；历史缺失诊断不补造。该核验仅证明当前存储内容及批次关联一致，不等同于外部签章或客户数据来源真实性验收。

## 整批只读输入预检（第172阶段）

批量任务创建区可“预检所选客商输入”，按每笔展示可计算、输入阻断、无法预检及降级/未验证来源，并展开评分输入、来源质量门禁、规则依赖和筛查诊断。修改选择、批次号或回调配置会使旧预检结果失效。预检不强制改变原逐项执行政策，正式执行仍以入队及执行当时的检查为准。

`POST /api/v1/decision-jobs/input-readiness` 使用与创建批次相同的 `DecisionJobCreate` 契约（最多100笔、请求号不重复），要求 `decision_api:execute`，复用单笔只读诊断，不创建批次/决策/灰度路由/审批/用量/回调。返回逐笔结果和整体汇总，单项输入或目录问题不会吞掉其他项诊断；响应no-store。该预检不预留标识、不冻结资产、不检查幂等占用或实时配额，也不证明准入或授信已批准。Decision contract为 `2026-10-10-r8`。

## 批量多模型与业务场景配置（第173阶段）

批量创建器支持从租户目录选择模型、模型版本、管线与管线版本，并切换供应商准入、企业评级、授信额度、账期决策。切换模型自动带入对应管线；租户版本字符串原样保留。来源系统、统一导入批次ID和调用方更严格来源要求均进入预检与执行共用的请求，配置变化使旧报告失效。

页面展示当前场景的平台最低门禁及本批次有效要求，调用方只能收紧。统一导入批次留空时逐户识别来源，填写时每户都必须属于该已提交批次。缺失资产目录时禁用动作；预检与执行期间锁定配置。实际执行重新读取门禁并冻结资产，预检不承诺后续结果。

## 租户客商批量选择（第174阶段）

批量任务的“客商来源”可切换为当前租户客商，按企业名称、客商编号或信用代码搜索，按供应商/客户筛选，每页20户。搜索和翻页保留已选顺序，支持添加本页、逐户移除与清空，最多100户。切换演示/租户来源会清空选择，避免混淆演示草稿与客户接入；记录展示演示初始化、批量导入或手工维护来源。

复用受 `counterparties:view` 和租户归属保护的客商分页接口，仅查询未归档数据。选择只生成请求草稿；发送客商编号、`input:null`，预检和执行重新读取画像并检查来源证据。搜索结果加载失败有重试入口，旧请求响应不会覆盖新搜索或卸载后的状态。统一导入批次ID可留空让各户自动解析来源；跨来源或当前画像变更仍由既有门禁诊断。

## 导入批次承接批量决策草稿（第175阶段）

客商中心已提交导入批次可“准备批量决策草稿”，进入接入沙箱的批量工作台，带入本组客商、来源批次、严格来源要求及独立新批次号，默认关闭模拟回调。进入后选择适用模型和业务场景，再预检、明确执行。草稿仅在本次页面内承接，离开工作区或切换身份后需重新准备。

只读 `GET /api/v1/counterparties/imports/{batch_id}/decision-draft?limit=100&offset=0` 同时要求 `counterparties:imports:view`、`counterparties:view`、`decision_api:execute`，按当前租户查询并响应no-store。复用质量来源核验并检查原文完整性；只选择本批次实际create/update、未归档且当前画像仍一致的主体，排除skip/拒绝、缺失、归档和画像变化，并返回原因。超过100户分组准备，各次重新核对当前资料，不预留任务或请求号、不冻结资产/画像、不产生评分/审批/回调，正式预检和执行仍须重新通过门禁。

## 预检补数与配置清单（第176阶段）

单笔和整批只读预检支持预览及下载UTF-8 CSV补数清单，按客商/请求保留模型与版本、字段或依赖名、预期类型、用途及处理建议。清单区分执行输入阻断、诊断提醒、运行阶段检查、配置检查和无法预检；规则/筛查诊断不会被升级成业务拒绝，派生量提示检查前置阶段，不能通过补数伪造。

清单依据当前预检输出整理，不重新推算字段是否缺失，不导出原始值、不填补默认数据、不写入任务或审批。字段单位与业务口径须按客户合同确认；请求变化使旧预检及下载入口失效。CSV对公式前缀、引号、逗号及换行作安全处理，保留BOM便于中文表格工具读取；无诊断项时禁用空清单下载。

## 模型专属字段口径（第177阶段）

单笔预检与执行时冻结的评分输入诊断增加字段合同说明，列出中文名称、用途、单位、填写口径、识别值、导入目标及依据。企业信用财务百分数采用 `70=70%`，科创和交易比例采用 `0.07=7%`；企业信用规模金额使用亿元，科创及申请额度使用人民币元。实际输入和评分逻辑不自动换算或改变。

预检“字段用途与导入口径”展示全部输入使用项；补数CSV扩展至20列，保留模型版本与口径。科创、企业信用及资料完整性扩展字段的导入目标为 `extensions.tech_enterprise.*`、`extensions.corporate_profile.*`、`extensions.data_quality.*`，提交后运行画像在根级读取对应对象。JSON保留原数值/布尔类型，CSV叶子字段不自动转换类型；导入后须重新预检。

治理评分卡读取其固定分箱定义，不因字段路径相同而继承内置模型的单位；未知单位/来源明确待确认。历史证据缺少字段合同则保留未提供状态，不补造当前说明。此说明不代替客户字段合同签认、真实来源验证或模型有效性校准。

## 模型驱动的供数准备模板（第178阶段）

当前单笔/逐笔批量预检可下载模型供数JSON模板，包含空白记录 `data_template`、中文字段字典 `fields` 和 `field_mapping`，所有值初始为 `null`。模板包含导入必填的客商编号、统一社会信用代码、名称、类型，以及可映射的评分输入；对象容器由叶子映射构建，重复使用项去重，未知来源、冲突及超出200列的部分明确排除。

按字典填写真实JSON数值/布尔/文本，可删除未提供的可选列并增加记录。客商中心支持选择此JSON文件，或粘贴整个模板后点击“解析预览并载入模型模板”；两者均只把记录与映射载入可编辑草稿，默认拒绝重复，不自动保存映射、预检或提交。之后通过现有导入门禁、显式提交，再承接批量模型预检。空白主体记录不能通过导入。

模板仅用于评分供数准备，不包含客商原值，不代表完整规则/筛查资料或客户来源凭证。模型版本仅供参考，正式决策仍按当前租户授权解析。覆盖更新会替换完整主数据，不能把空白模板当作局部补数；文件字典不进入客商画像，质量证据冻结的是用户最终提交预检的记录草稿与映射。

## 结构化模型供数编辑（第179阶段）

单笔与逐笔批量预检的“在线填写模型供数资料”按当前字段字典提供中文表单、单位提示、枚举建议及三态布尔选择。空白为未提供，0和false保留；支持字段搜索、多企业独立草稿及删除当前草稿。数值按原口径输入，不自动换算百分数或金额；格式、非有限数、极小下溢和不安全整数需先修正。

可下载包含真实填写值的供数草稿；具有客商维护/查看/导入查看权限时，可直接带入客商中心。带入前须提供每户4项主体资料，之后仍需执行原导入预检和显式提交，不自动保存映射、覆盖主数据、评分或审批。前端只做填写类型检查，主体有效性、缺失策略和模型分箱仍由现有服务端处理。

草稿只在本次浏览器页面保存，未提供值保持null，不复制预检客商原值；离开页面前需下载保存。模型或请求变化使原预检编辑区失效，身份切换/会话失效清空未消费承接，已消费草稿不重放。治理评分卡字段类型读取固定绑定，单位未知仍待确认，不借用内置模型口径。

## 保存后恢复模型供数草稿（第180阶段）

结构化供数编辑器增加“恢复已保存的供数草稿”，支持选择最大2MB的JSON文件或粘贴已下载内容。先核对模型、版本、运行配置哈希、字段合同版本及完整映射，并预览企业数量与主体缺口，再显式替换当前全部编辑草稿；取消、格式错误或口径不一致均保留当前编辑。

恢复只读取用户填写值，字段名称、用途、单位和类型始终采用当前预检合同。数字字符串不会自动变成数值，布尔字符串不会自动变成布尔；无法区分未提供的空白文本、非有限数、不安全整数和极小下溢数须先核对。0、false、未提供及原金额/比例口径保持，支持多企业恢复后继续编辑和再次下载。恢复不执行导入预检、提交或评分，模型切换仍清除旧编辑区。

## 客商中心模型供数工作区（第181阶段）

客商中心增加“按模型准备客商资料”，业务人员可选择当前租户客商、企业评级/准入/额度/账期用途、授权模型及其版本和配套管线版本，直接进行只读资料检查，下载缺口清单、按中文字段填写或恢复供数草稿，无须进入接入沙箱。该工作区要求现有决策查看与执行权限；模型和管线从当前租户目录解析，不以其他管线替代缺失配置。

企业、模型、版本、场景或画像版本变化，以及刷新目录，会清除旧诊断和编辑区；平台来源门禁仍由服务端检查。表单从空白开始，不复制已有画像，关闭或切换前请下载草稿。送到客商导入区后，先展示待载入提示；显式确认才替换当前记录、映射和预检结果，并恢复默认拒绝重复，取消保留原编辑。此行为同时适用于沙箱承接，不自动预检、提交或评分。

## 存量企业受控模型补数（第182阶段）

客商中心模型供数表单可只填写所选企业需要变化的字段，点击“预览所选客商的补数差异”核对中文字段、原值和合并后值。主体资料可不重复填写；填写时必须与所选企业一致。未提供/null保留原资料，0和false明确写入，此入口不支持清空。

服务端从完整存储画像生成合并文件，保留原有未知扩展、评级及授信台账。新只读接口 `POST /counterparties/{counterparty_id}/supplement-draft` 重新核对模型合同和读取基线，不写主数据。确认载入后使用原导入预检和显式整批提交；补数文件携带版本、画像哈希及声明补数，预检重新合并核对，提交再次检查版本，任一行变化整批回滚。继承资料不代表本次新验证的来源事实，质量报告保留这一边界和变化路径。

## 补数包恢复与历史批次解释（第183阶段）

客商导入区支持直接选择保存的受控补数JSON包，或将完整内容粘贴后点击“解析预览并载入模型模板或补数包”。载入保留原文中的完整记录、租户、读取基线和补数字段，并设置JSON、覆盖更新及空映射。这里只检查文件结构，不判定基线有效、不自动预检或提交；过期包仍由服务端阻断，须回工作区重新检查后生成。

历史补数批次增加“受控补数 · 原资料保留”说明，可展开查看每户读取版本、画像哈希和变化路径。匹配状态明确是预检当时的结果，不代表当前画像未变化；继承资料不代表本次新验证的来源事实，质量门禁通过不等于资料真实性或授信批准。

## 补数前后输入诊断对比（第184阶段）

受控补数差异预览增加“本次补数解决了什么”，在同一次解析的固定模型、管线和字段合同下，对比当前画像与未提交草稿的可用输入、覆盖率、阻断和降级字段，展开查看输入状态变化。覆盖变化使用百分点，解除和新增阻断分别显示；仅改变已有效值时不夸大覆盖改善，也不能据此推断评分结论不变。

对比复用现有评分输入预检，不另建评分实现、不写主数据、不执行评级或审批；合并后来源仍须原导入预检、显式提交和正式决策重新核验。模型运行配置、资产图及对比哈希可展开检查，旧预览和对比随表单/资产/场景变化失效。

## 治理评分卡输入口径与自定义供数（第185阶段）

指标配置的每个评分卡绑定可显式声明供数来源、单位、数值尺度、业务用途、数据依据和导入目标。原始资料按运行字段精确对应标准字段或 `extensions.<运行路径>`，接入已有模型供数表单、受控补数及统一原子导入；派生计算与外部服务字段不生成手工供数映射，声明不会自动建立计算任务或接通服务。比例必须区分7%填写0.07或7，申请额度保持人民币元口径。

口径跟随评分卡版本、独立复核、模型绑定和决策资产快照固定。变更治理及已发布资产提供只读口径明细；无合同的历史资产不自动补写声明。校验拒绝类型/尺度冲突、错误导入目标、保留字段、危险路径及同一运行字段的不一致口径，并覆盖租户覆盖配置。已用合成样本验证评分卡发布、开发验证批准、候选比较、模型独立发布、存量企业补数及正式决策证据完整链路；该演练不代表客户数据或生产依赖验收。

## 客商供数四类诊断（第186阶段）

客商模型供数工作区分别展示评分输入、来源门禁、规则依赖和筛查输入，复用原规则/筛查诊断与补数清单，并提供完整明细入口。“评分与来源门禁通过”只反映当前执行策略；评分覆盖100%仍可能有规则待运行、筛查缺失或观察模式来源未验证。规则、筛查专用资料未进入评分供数表单时，按清单交数据与模型团队核对，不猜测单位、映射或填充值。

## 模型实验室与正式执行一致性（第191阶段）

运算追溯、单指标影响模拟和正式评级复用租户解析后的固定资产，筛查展示采用实际执行结果，不另取活动指标池覆盖。没有筛查阶段时明确显示未执行。实际贷策动作保留有序动作、规则/规则集/管线版本及逐阶段变化；评分扣减与评级下调分别说明，阶段额度比例与旧版申请额度比例分别展示，不补造不存在的动作。

第192阶段进一步将当前模型版本、模拟字段、固定筛查定义及各阶段规则清单绑定到同一份运算上下文。页面区分当前租户运行版本与平台治理基线，平台草稿保持原流程；租户覆盖/固定配置由租户资产目录维护。旧指标证据表单仅列出与当前定义一致且其入口支持的指标，自定义或不一致输入使用统一供数及版本化数据接入。

## 供数冲突定位与候选检查（第190阶段）

统一供数页面可展开每份评分/筛查引用，比较类型、单位、尺度、来源责任、精确映射及固定资产版本。有目录查看权限时可跳转到对应模型、评分卡或指标；目录展示当前授权配置，离开前应下载未保存供数草稿。

`POST /api/v1/tenant-assets/overrides/{id}/input-contract-preview`只读比较已保存候选和所选模型及其配套管线，显示新增、消除和仍存在的冲突。支持指标、评分卡及模型候选；不执行决策，不发布，不代表全部消费者安全。保存后重新检查，独立批准后回供数工作区重新预检。替换活动覆盖版本在同一事务先退役旧版再激活新版，失败回滚全部状态。

## 筛查输入类型可靠性（第187阶段）

筛查指标工厂与旧版回退共用输入校验，字符串 `"false"`、`"0"`、`"Infinity"` 及对象不会隐式转换为真实风险观察值；错误类型和非有限数按原 `missing_score` 降级、扣除有效覆盖，并传播为依赖不可用。真实数字0、布尔false和联合变更次数保持既有语义；现有数值型命中标记保持兼容，不凭字段名推断新单位或数据来源。页面与CSV补数清单提供原始类型纠错说明，预检和正式管线使用同一求值器，不增加自动拒绝政策。

## 筛查指标配置发布校验（第188阶段）

平台指标发布、租户覆盖创建/更新/提交/独立批准和新运行资产图共用领域校验，拒绝错误分箱、非有限边界、超出1至3分刻度的分数与缺失分、不能按数据库精度保存的权重及无效表达式/依赖声明。错误指出具体配置位置，失败不替换原有效版本；哈希匹配不能替代内容校验。数值分箱保持按顺序首次命中，可选字段在内存中应用默认值，不改写冻结JSON和哈希。

指标种子在第一笔写入前整批校验，`--dry-run`同样覆盖全部201项定义；修正“新成立企业”注册年限被误标布尔的种子元数据。评分卡目录按发布版本展示名称和数据类型，将年限、次数等数值子类型正确用于连续分箱。配置界面增加用途及刻度说明；既有数据库元数据修订须经受控新版本或租户覆盖复核，详见[配置与发布说明](docs/indicator-configuration-governance.md)。

第193阶段修复模型实验室证据表单的缺失值默认0/false：空白与待确认不能提交，真实零值及false保留，联合字段须逐项核对。模拟当前值改从同一实际运算输入投影，包含已生效补数与证据；切换模型、客商、参数或身份后清除旧结果并忽略在途旧响应。每次模拟仍重新读取有效资料，不宣称跨请求固定版本。

第194阶段增加“检查当前各模型运行链”，按真实租户授权和各模型默认管线检查指标、评分卡或模型候选，显示引用、变化及新增/消除/仍有冲突。支持数据库模型及分页，错误和未授权不计成功；不覆盖历史、自选管线或灰度固定图，不作为自动发布凭证。

第195阶段新指标证据冻结提交时的定义、配置及录入口径，并保存完整性指纹。独立复核时重新检查口径变化及实际值完整性；不支持的租户新口径引导统一供数。数据库迁移0123保留历史记录为空，不补造版本来源；有新定义证据时拒绝有损降级。已核验不等于适用任意后续模型，运行时适用性需另行核对。

第196阶段评级、模拟、数据预检及审批按本次实际/冻结指标图筛选已核验证据。无版本、完整性异常、定义改变、未引用、输入合同冲突或证据字段重叠均排除并说明原因；保留原审核状态和基础资料，不按顺序覆盖或补0。适用性纳入选模数据快照保护。审批正式评分保留同一冻结图的筛查结果，未执行筛查不另读活动池补算。此治理不自动向Decision API、在途批次及历史回放注入观测。

第197阶段模型实验室携带本次实际准备输入和资产图的基线进行模拟。资料、适用证据或模型/规则配置变化时返回409，重新加载后再明确运行；页面不展示无法确认基线匹配的结果。旧API调用可省略baseline，但响应明确not_requested，不冒充已校验。模拟数值严格拒绝布尔、字符串及非有限值；此基线不创建持久化快照、不代替权限检查或数据库隔离。

第198阶段通用主评分拒绝字符串、布尔伪数值和非有限输入，并返回字段级修正清单。原生评分和管线执行共用领域校验，评级、追溯、模拟及审批保留结构化错误；企业信用、科创及治理评分卡继续各自缺失政策。主数据编辑和批量导入精确保留JSON类型，0/false及1/true的变化会保存并出现在变更历史中，内容指纹与重新读取的资料保持一致。

第199阶段模型实验室可带入所选客商和模型打开供数工作区，按最新授权目录主动检查、补数，再返回原组合重新分析。定位信息仅在同一租户与身份使用，身份切换或会话结束清除；不可用目标不会自动换成首个模型或客商。租户资产目录默认折叠，配置定位自动展开；目录缺少目标时明确提示核对发布及授权，避免误改其他资产。供数和评级的证据使用范围分别核对，导航不自动提交或执行正式评级。

第200阶段原生通用评级与管线评分阶段共用score_generic_counterparty，统一维度分、权重汇总、基础评级/额度/账期和解释输出。原生强规则、管线规则及各自筛查继续按实际执行链处理，不把不同策略入口的最终结果强行视为相同。供数检查跳转资产目录时同时保留所检查客商，避免误用首个企业生成分析。

第201阶段补齐模型维度权重校验：通用模型四维、企业信用模型三维分别核对完整字段、有限JSON数值、0至1范围及100%合计，保留合法零权重。平台草稿、提交、发布、回滚、租户覆盖和实际/冻结执行均校验相应边界；配置哈希一致不代替权重有效。科创加减分及绑定评分卡仍按自身计算，不强套通用四维。旧非法草稿可以驳回，历史配置不自动修写。

第202阶段配置页按真实评分分支说明维度权重用途，企业信用三维使用中文业务标签；科创与绑定评分卡的旧维度权重转为只读兼容元数据。绑定选择变化时说明同步变化，解除绑定按底层原生评分方式恢复编辑。当前租户结果概览从实际运行上下文显示评分方式，保留平台治理基线与租户执行区别。

第203阶段权重编辑保留空白为未完成输入，填写0才表示零权重；多项未完成值不互相覆盖。保存前检查有限性、范围和合计，非法草稿不发送创建/更新请求；合法数据转换成纯数值载荷，服务端继续独立校验。绑定切换仍保留未完成元数据并说明补全方式。

第204阶段阈值配置拒绝布尔、数字字符串及非有限数值，通用评分必需项和启用原生规则的阈值引用须完整。平台草稿/提交/发布/回滚、租户覆盖与冻结执行共同校验，保留合法零金额阈值及负百分数，不重写历史。页面区分金额、次数、比例和百分数，说明原生评分及强规则实际用途；未引用参数折叠只读。空白为未完成输入，保存前拦截。决策管线规则独立版本，本页不会自动改写规则的固定比较值，动态引用须检查实际运行链。

第205阶段修复资产草稿JSON类型等值更新漏写：模型、评分卡、规则中心及租户覆盖按配置哈希语义识别变化，不把0/false、1/true或整数/浮点视为同一份配置。保存后内容、哈希与版本一致，防止接口成功却在后续批准时报完整性错误。版本冲突、独立复核及模型比较证据门禁保留；不自动修写旧配置或重封历史证据。

第206阶段评分卡治理与运行共用rating.scorecard_validation：权重、分箱分数、WOE、有限边界及刻度须为有效JSON数值，空边界表示无界；评分方向和包含边界开关须为布尔值。指标/分箱结构、缺失箱、重叠及按实际匹配口径的枚举冲突共同检查。错误定义不能保存新草稿，旧草稿、模型绑定、租户覆盖及活动/历史/候选运行再次校验；哈希一致不能让错误定义通过。非有限定义返回SCORECARD_CONFIG_INVALID，加权计算溢出返回SCORECARD_CALCULATION_INVALID，不返回虚假100分或非有限结果。权重按既有API上限1000检查，汇总仍按相对权重归一化，缺失箱及反向评分算法保留。

第207阶段评分卡设计保留未填写的分箱分数、指标权重和最低/最高总分，不再清空即变0。保存前预检数字完整性、有限性、正权重和递增刻度，仅合法数字生成请求；预览在未完成时明确提示，不伪造零分范围。空边界及WOE仍分别表示无界和未配置；权重不强制合计100。数字字段增加可访问标签、错误态和用途说明，桌面分箱表修复WOE列横向裁切。

第208阶段统一治理评分卡预检、执行与开发样本的类型及分箱匹配。数值拒绝布尔、数字字符串、非有限数与溢出整数，布尔只接收真实true/false；离散枚举保留有限JSON标量并明确供数合同。错误输入返回字段级诊断，无分数；缺失箱只处理缺字段/null，未知值不会自动进入缺失箱。在线枚举供数、草稿导出和恢复保留文本/数字/布尔类型。

第209阶段开发验证升级为v5计分覆盖证据。每个已固定集合明确成熟标签总量、实际计分数、未计分数和覆盖率；存在未计分样本或实际计分数量未达门槛时阻断批准，不因局部AUC高分通过。线上与样本验证共用有限加权和刻度计算。历史报告不改写，仍可查看和驳回；新批准、候选绑定和整改复验须使用v5报告。

第210阶段当前报告升级为v6，追加预测事件概率的有效、缺失、无效数量和范围说明。概率只接受0至1的有限非布尔JSON数值；机构要求概率证据时，各已固定集合须完整覆盖实际计分样本。未强制概率时保留部分校准说明，Brier和校准曲线仅描述有效概率子集；未配置或无样本的覆盖明确不可测试。新批准、模型绑定和整改复验采用v6，旧报告原证据继续保留。

## Legacy Prototype

## 本机隔离 PostgreSQL 验收入口

完整业务、恢复和迁移验收可使用自动入口。指定一个尚不存在、位于源码目录外的短绝对路径；命令创建专属集群，关闭TCP，复用固定回归套件，结束后停止自己的服务并保留原始结果：

```bash
../.venv/bin/python -m scripts.local_postgres_acceptance \
  --bin-dir /opt/homebrew/opt/postgresql@17/bin \
  --output-dir /private/tmp/fengkong-local-pg-run \
  --include-backup
```

每次重试使用新目录。省略 `--include-backup` 只执行基础业务、恢复和迁移验收；加上此选项还会运行客户备份适配器的本机专项，并核对该本机恢复报告会被试点和生产摄取拒绝。`status=passed` 仅表示本机验收通过，`customer_evidence=false`、`release_authorized=false` 保持明确。详见[本机完整隔离验收](docs/local-postgres-acceptance.md)。


当客户受控接入材料尚未准备时，可使用 `scripts.local_postgres_preflight` 对本机
隔离 PostgreSQL 做只读配置和连接预检。入口固定 `APP_ENV=staging`、OIDC 模式、
`AUTO_CREATE_SCHEMA=false`，并绑定 socket、数据库、角色和迁移 head；它不会迁移、
写入业务数据或生成客户验收证据。

```bash
../.venv/bin/python -m scripts.local_postgres_preflight \
  --socket-dir "/private/tmp/<仍在运行的隔离集群 socket 目录>" \
  --migration-head "<当前目标迁移版本>" \
  --output /tmp/fengkong-local-preflight.json
```

只读预检需要仍在运行的隔离集群；上面的一键完整验收结束后已停止它创建的集群，请按只读预检文档确认实例及连接身份，再填入实际 socket 和目标迁移版本。

没有客户 OIDC、业务回归、备份恢复、签名信任目录和独立复核材料时，结果保持
`incomplete`；只有需要把缺口作为命令失败时才追加 `--strict`。详见
[本机隔离 PostgreSQL 只读 preflight](docs/local-customer-preflight.md)。

`app.py` is an earlier supplier onboarding prototype. The main demo entry is `app_credit_rating.py`.

```bash
.venv/bin/streamlit run supplier-risk-agent-demo/app.py
```

## 目录

```text
app_credit_rating.py    Main Streamlit app
app.py                  Legacy supplier onboarding prototype
backend/                FastAPI application, routers, schemas, and repositories
frontend/               React + TypeScript + Vite business workspace
migrations/             Alembic database migrations
data/                   Mock counterparties, model templates, and demo records
rating/                 Rating model, demo route, customer QA, and explainability logic
rules/                  Rule engine
services/               External data adapter placeholder
reports/                Report generation
tests/                  Unit tests
```
## 评分卡排除规则与样本证据（第213阶段）

开发验证与持续监控共用类型明确的排除规则。布尔false与数字0分别比较；文本精确匹配，in使用非空JSON列表，缺失指字段未提供或null。页面提供文本、数字、布尔、null与JSON输入及用途说明，未完成条件不能运行或保存。

新报告使用scorecard-development-report-v7，提供各集合首次命中的逐规则排除数量；排除后保留数发生在标签和成熟期过滤前，不等于实际计分数。历史v1—v6证据及哈希保留，新的批准、绑定和整改复验要求当前版本。

## 开发验证运行前预检（第214阶段）

在“指标配置 → 开发验证 → 运行与证据”选择固定评分卡、快照及样本口径，先点击“预检样本与门禁”查看逐集合排除、成熟标签/实际计分覆盖、阻断及降级原因，再“运行并固化证据”。预检不写运行或审计，不是批准证据。页面修改配置或身份后旧结果失效；服务端固化前重新计算，预检基线不一致返回409要求重查。门禁失败可以固化诊断证据，仍不可批准或绑定模型。

同源只读接口为POST /api/v1/indicator-center/scorecard-development-preflight，使用与正式创建相同的models:manage权限与快照租户边界。正式API可携带expected_preflight_hash；既有调用和持续监控可省略，继续执行完整正式验证。

## 样本时间与成熟期证据（第215阶段）

当成熟期大于0或配置观察窗口时，快照必须声明观察时间字段，且每条有标签样本都要有可解析观察时间；缺失时间的标签不会被当作成熟样本，也不能通过“丢弃后样本量刚好达标”来规避门禁。报告版本升级为scorecard-development-report-v8，新增`sample_selection_evidence`，按训练/验证/时间外集合记录规则排除、时间无法核验、窗口外、未成熟、无标签和可用标签数量，并在验证门禁中新增无法核验有标签数量检查。

页面展示样本进入验证的顺序和每类取舍，明确可用标签不是实际计分数，时间缺口会阻断独立批准、模型绑定和整改复验。历史v1—v7报告与哈希保留，只允许驳回或重新运行；本修复不补造观察时间、不改变客户标签口径。成熟期为0且没有观察窗口时不强制时间字段，但页面仍提示时间/来源未因此得到核验。
