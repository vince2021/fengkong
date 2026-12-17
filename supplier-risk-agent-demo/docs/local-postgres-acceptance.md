# 本机隔离 PostgreSQL 验收

本入口执行真实 PostgreSQL 的业务、并发、迁移和备份恢复测试，数据与身份仍是合成开发样本，不代表客户验收。测试会清理业务数据库，并要求恢复库、历史迁移库为空；仅使用为本轮新建的独立集群和三个专用数据库。

## 自动执行完整本机验收

在项目目录使用已安装依赖的Python，指定一个**尚不存在、位于源码目录外**的绝对输出路径。下面路径仅为示例；每次尝试使用新名称，不要先用 `mktemp -d` 创建该输出目录：

```sh
../.venv/bin/python -m scripts.local_postgres_acceptance \
  --bin-dir /opt/homebrew/opt/postgresql@17/bin \
  --output-dir /private/tmp/fengkong-local-pg-20261109-01
```

命令面向macOS/Linux，使用本机已安装的PostgreSQL工具，不下载依赖，不接受已有集群或数据库URL。它创建0700专属目录、独立集群和私有socket，禁用TCP，实际核对服务目录、角色和端口，然后创建business/restore/migration三个专用库；已有 `DATABASE_URL`、libpq `PG*` 环境和测试Docker容器选项不会成为目标。`--port` 只指定此私有socket端口，默认55432。路径过长会在创建集群前拒绝，请使用较短的输出路径。

执行仍复用 `alembic upgrade head`、`scripts.postgres_business_evidence` 固定套件及 `scripts.check_schema`，不复制通过规则。结束后确认专属集群停止，保留集群目录、`execution.log`、`postgres.log`、原始 `postgres-business-execution.json`、三个 `schema-*.json` 和 `summary.json`。摘要绑定原始执行SHA-256及自身canonical hash；它只是本机编排结果，不是签名封套或客户受信材料。原始日志和数据库可能包含合成业务细节，留在本机私有目录，不能直接作为客户上传包。

如需在同一命令中验收内置客户备份适配器，在上述命令加 `--include-backup`。基础套件通过后，入口在同一专属集群内另建独立的源、恢复及保护验证库，迁移源库，执行真实备份、附件恢复、固定决策回放，以及同库和非空目标拒绝。三库专用于此专项，不复用基础业务套件的库。专项失败或跳过会使整次验收失败；`summary.json` 的 `backup` 项记录阶段状态，通过时附测试数及 `backup-junit.xml` 的 SHA-256；原始结果保存在 `backup-tests/`。专项还会将成功恢复的原始报告送入试点与生产严格摄取，要求两者以 `customer_evidence_scope_not_supported` 拒绝且只留下诊断清单，明细与原始报告一并保留。

退出码0表示本机完整验收及关闭检查通过；1表示本次执行失败或无法确认停止；2表示参数、路径或输出目录不符合要求。失败输出保持原状，换新目录重试，不覆盖或删除旧结果。可处理的超时、中断和SIGTERM会终止本命令子进程组并关闭专属集群；强制终止进程/断电后，应先查看原输出目录及对应 `pg_ctl -D <该次输出>/cluster status`，不能猜测服务已停止或操作其他集群。`summary.cluster_stopped=false` 时先核查该专属集群，保留诊断。

本机 `status=passed` 与正式发布资格分别记录。摘要始终声明 `customer_evidence=false`、`release_authorized=false`；源码不干净时 `release_context_error=postgres_execution_source_not_clean` 保持阻断，不因本机测试通过获得批准。客户OIDC、远端备份、受信签名和独立复核继续走原发布流程。

## 手动执行与排查

安装 PostgreSQL 17 后，使用其绝对工具目录（macOS Homebrew 通常为 `/opt/homebrew/opt/postgresql@17/bin`）。不需要 `brew services start`。用 `mktemp -d` 创建私有目录，记录其绝对路径，将下面的 `<private-dir>` 替换为该路径：

```sh
<pg-bin>/initdb -D <private-dir>/cluster --locale=en_US.UTF-8 -E UTF8 --auth-local=trust --auth-host=reject
<pg-bin>/pg_ctl -D <private-dir>/cluster -l <private-dir>/server.log -o "-h '' -k <private-dir> -p 55432" -w start
<pg-bin>/createdb -h <private-dir> -p 55432 platform_local
<pg-bin>/createdb -h <private-dir> -p 55432 platform_restore_local
<pg-bin>/createdb -h <private-dir> -p 55432 platform_migration_local
```

该实例禁用 TCP，只通过私有目录的 Unix socket 访问；本机 trust 认证仅用于此隔离开发实例，不能复制到客户部署。不要使用 Homebrew 创建的默认集群，也不要指向已有业务库。

在项目目录设置以下环境（URL 中 `<os-user>` 为当前操作系统用户名）：

```sh
export APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false
export DATABASE_URL='postgresql+psycopg://<os-user>@/platform_local?host=<private-dir>&port=55432'
export POSTGRES_RESTORE_DATABASE_URL='postgresql+psycopg://<os-user>@/platform_restore_local?host=<private-dir>&port=55432'
export POSTGRES_MIGRATION_DATABASE_URL='postgresql+psycopg://<os-user>@/platform_migration_local?host=<private-dir>&port=55432'
export POSTGRES_TEST_BIN=<pg-bin>
export RUN_POSTGRES_TESTS=1
../.venv/bin/python -m alembic upgrade head
../.venv/bin/python -m scripts.postgres_business_evidence --output <private-dir>/business-execution.json
../.venv/bin/python -m scripts.check_schema
```

执行器拒绝覆盖已有证据文件。失败后保留原结果，再诊断修复；重新执行前检查恢复库和历史迁移库状态，必要时为新尝试分配全新的库和证据路径。不要删除失败证据或将未执行的场景标记通过。

结果由 `execution_error` 独立验证逐项报告，缺失、跳过、子测试失败或 teardown 失败都不能视为完整通过。输出包含固定测试名称、状态、计数，以及脱敏执行上下文；原始 pytest 日志仍可能有诊断信息，只在本机保留。正式客户摄取继续使用现有客户受控执行、签名、信任锚及发布门禁流程，本机执行记录不替代客户审批。

完整套件还必须执行 `PostgresCorporateCreditGoldenPathTest::test_restored_probe_against_real_business_api`：以合成业务完成评级、审批和授信，通过真实应用路由采集并比较业务指纹及资料下载，并读取该隔离 PostgreSQL 的实际迁移状态。这个场景使用进程内 TestClient，将探针传输接到应用路由；不启动 HTTP 服务、不验证 TLS/OIDC，也不把同一数据库的重复读取称为跨实例恢复比对。SQLite 路径仍使用数据库运行信息夹具，只验证 API 比较逻辑。

`test_postgres_scorecard_pins_keep_frozen_single_and_batch_explanations` 也是必验项：复用完整评分卡治理场景，在当前迁移后的 PostgreSQL 上完成评分卡验证复核、模型发布、企业指标补件、单笔决策、新版评分卡发布、批次幂等复用和新执行，并读取批次成功项证据。断言整个场景使用原 PostgreSQL 引擎，不调用共享测试类的 SQLite 初始化。既有模型仍使用批准绑定版本，新发布评分卡不能静默替换它。

此链同时检查复核提交后证据哈希有效，以及批次完成时间读回后的证据核验。复核时间按带时区 UTC 写入，批次证据时间按 UTC 归一化后比较，避免 PostgreSQL 会话时区改变同一时刻的字符串表示。每日批量配额按 UTC 当日的半开时间范围 `[00:00, 次日00:00)` 统计，避免日期与字符串类型不匹配及会话时区影响。缺少本评分卡场景的旧报告应保留，但不满足更新后的必验清单。

数据库备份恢复由另一个必验场景 `test_postgres_dump_restore_preserves_decision_and_approval_evidence` 验证：实际 dump/restore 至独立空库，在新解释器通过恢复库 API 核对授信/评级/资料，并执行恢复后用信、回款和新决策审批。两类场景共同覆盖工具接入与恢复后业务能力；客户远程 API、真实身份和物理实例映射仍须单独验收。缺少新增探针场景的旧执行记录不满足当前必验清单，应保留原文件、另存新尝试。

该备份恢复场景还在备份前经源应用路由运行 `restored_business_probe` 的 capture，保留源基线及其 hash；对象恢复完整后，由连接独立恢复库的新解释器执行 verify，确认审批、评级、授信、决策及资料元数据/正文与源基线一致，再执行恢复后的新增交易。两端不替换数据库健康信息。传输仍使用进程内 TestClient，因此跨库内容一致性不等于远程 HTTP、TLS 或真实 OIDC 验收；探针继续保留 `database_identity_verified=false`、`release_authorized=false`。

验收后如需停止本实例：

```sh
<pg-bin>/pg_ctl -D <private-dir>/cluster -m fast -w stop
```

保留证据后再由使用者决定临时目录保留期限。不要对其他数据目录执行停止或清理命令。


## 执行报告与待发布提交的绑定

当前必验清单还包括“服务端已提交、客户端丢弃成功响应”后的业务恢复：真实写入固定版本决策，客户端模拟丢弃成功响应，再按原请求查询和重试；随后对来源决策建单重复同样步骤。核对只有一条决策和一个申请、trace/证据/固定资产一致、同编号不同载荷拒绝、申请重试不新增审计或改变行版本，且没有自动生成评级记录或生效授信。该场景由SQLite与PostgreSQL共用实际API断言，不伪造提交结果；客户端丢弃是本机故障注入，不能描述为真实客户网络故障验收。缺少此场景的旧报告保留为历史材料，不满足更新后的完整必验清单。

完整套件还必须执行 `test_postgres_competing_final_approvals_deliver_once`：真实应用路由从已会签的同一版本接收两组合法但账期不同的最终策略，在两个独立数据库会话即将写入时同步。要求一组返回 200、另一组返回并发冲突 409；审批只增加一个版本，会签保持不变，仅保留成功请求对应的一笔台账、一条决策差异和各一条审批完成、差异落档及台账启用审计事件。同步只控制时机，实际事务与数据库约束照常运行。缺少本场景的旧报告不满足当前发布门禁。

readiness 现在从通过完整原始执行校验的逐项记录提取 `observed.scenario_coverage`。发布门禁在每次复核时按当前必验清单重新检查这些场景及最低次数；旧 readiness 即使声明 ready、通过总数相同且上下文尚未过期，也不能凭总数推断新场景已执行。缺少覆盖信息、字段非法或未覆盖当前场景均阻断；运营看板展示同一诊断。交接和发布包还从原始签名封套重新提取覆盖并逐项比对，不只信任 readiness 自报计数。它仍不是独立信任根，签名、来源、租户/批次、提交及独立批准继续各自核验。

运营台的 PostgreSQL 执行证据区会在覆盖数据可复核时列出具体缺项，以及报告已有次数和当前最低要求。旧封套重新生成 readiness 时，只有原始执行记录结构完整且仅缺当前场景，才会生成诊断覆盖；该字段不能替换用于门禁的已验收覆盖。材料过旧而没有可复核覆盖时，只提示重跑，不推定具体场景通过或缺失。

`pilot_release_gate` 的阻断 JSON（包括 Platform Quality 门禁步骤日志）在能核对覆盖时也会输出 `postgres_missing_scenarios` 和 `postgres_remediation`。定位后在获批提交运行完整套件，再生成就绪报告。缺项明细用于排查，不替代原有阻断原因、授权或原件校验。

不要手工给旧 readiness 补覆盖或刷新时间；保留原件，实际运行当前套件、生成新报告并重新复核。曾满足旧范围的报告只是历史记录；无法从现有原始记录证明当前完整范围时必须重新验收。

当前原始报告使用 `postgres-business-regression-v2`，新增 `execution_context`：唯一运行 ID、带时区的实际开始/结束时间、执行前后源码摘要、输入文件数量、实际 Git HEAD 与输入是否干净。摘要不含源码正文、文件清单、主机路径、连接串或凭据。输入策略 `postgres-release-inputs-v1` 覆盖 backend、rating、scripts、migrations、tests、data、frontend/src、frontend/public、deploy 的指定源码/配置扩展，以及固定依赖、构建配置和仓库质量 workflow；排除缓存、上传、报告和构建产物。这是明确范围内的输入观测，不是整个机器、依赖安装环境或部署镜像的真实性证明。

执行前后上下文必须一致；测试全部通过而输入发生变化，也不能产生有效通过报告。输入中的符号链接被拒绝。Git 检查还核对被摘要的文件是否均在索引中，防止被 `.gitignore` 隐藏的源码借用干净提交身份。Git 信息不可用时保留未知状态；脏源码可以产生本机执行证据，但不能满足基于提交的发布要求。

现有 `pilot_readiness` 对该报告新增三项校验：以实际执行结束时间检查有效期及未来时间；要求输入干净；要求观测 HEAD 与封套的 `commit_sha` 相同。重新生成一个当前时间的封套不能刷新过期执行，也不能把同一执行换绑到另一个提交。原有封套时间、来源、完整性哈希、受信签名和客户摄取校验继续生效，没有另建发布门禁。

旧 v1 报告应保留原样作为历史记录；因缺少执行上下文，不能满足更新后的当前门禁。重跑必须使用新文件路径，不能将旧文件改成 v2 或补写合成上下文。自报摘要和提交号本身不证明执行者可信，正式交付仍依赖受控 CI、受信签名及独立客户复核。本机只可声明本机来源，例如 `local-postgres-regression`，不能声明 GitHub Actions 或客户生产验收。


第440阶段把同一 `release_context_error` 校验继续接到现有 `pilot_release_gate.evaluate_report`：复核时重新检查实际执行有效期、前后输入、干净状态和封套提交；若 readiness 声明 `expected_commit_sha`，该项来源提交还须与期望一致。报告必须恰有一项必需且严格 passed 的 `postgres_business`，不能删除该项、重复添加或改为可选以绕过复核。旧 readiness 即使曾标记 ready，缺少执行上下文也不能直接放行，应以新原始报告重新生成，不修改历史记录。

该检查由现有 CLI、客户 preflight、review handoff 和 bundle 构建入口共用。例如：实际执行已过去6天，当天生成 readiness 可以有效；两天后 readiness 本身仅2天，但执行已8天，默认168小时有效期下仍须重新验收。复核不会延长原始执行期限，也不改写冻结报告。复核回执记录精确报告与人的决定；其存在不替代最终门禁。此处验证的是报告内的执行观测与已有信任链声明，不是从摘要反推源码或证明CI执行者可信。


## 原始封套随复核材料交付（第441阶段）

`customer_review_handoff` 现在把 `postgres-business-regression.json` 原始封套逐字节复制到固定的 `evidence/` 路径，由既有 handoff index 与独立 hash 固定。准备及下载后复核均重新检查原始封套哈希、受信签名/公钥目录、完整必验场景、实际执行有效期与提交，并将验证出的 `observed` 和 `provenance` 与 readiness 逐项比较。readiness 上的 `trusted=true` 或 `passed` 声明不能替代原始签名和完整执行报告。缺少原始封套的旧快照保留历史，但不能作为更新后当前发布材料直接通过。

CI 与客户证据可以分目录。以下现有命令均支持 `--postgres-evidence <CI原始封套路径>`：`scripts.customer_review_handoff`、`scripts.verify_release_bundle`、`scripts.customer_pilot_release`、`scripts.reconcile_release_evidence`。不传时默认取 `--evidence-dir` 下的固定文件。handoff 准备后统一写到自己的冻结目录；后续 resume 沿用该冻结路径，不回写客户下载目录，不重新封装或签名 CI 工件。

GitHub 主 workflow 的 release gate job 从同一 workflow 下载原始 PostgreSQL artifact 到 `release-evidence/`，在 handoff 和 assembly 中显式传入该路径。仅做了本地 YAML 与 shell 语法核验，未触发或声称远程 GitHub 执行成功。

bundle 新增必需的 `artifacts.postgres_business_envelope_hash`，固定原始封套的 canonical JSON hash。归档使用 `postgres-business` 种类并沿用既有归档机制，assembly 自动纳入，归档构建/复核均要求其 hash 与 bundle 相同。保管与下载后对账共用该种类；对账须提供原始文件所在的 evidence-dir 或显式路径，并重新验签和核对 readiness。手工调用 archive builder 时必须用 `--artifact postgres-business=<原始封套路径>` 提供文件；assembly 会处理此项。归档 canonical hash 忽略 JSON 空白，handoff 的独立文件索引另行固定原始字节。

原始文件大小限为2MiB；符号链接、无效编码、原始签名缺失/不受信、缺场景、执行换绑、摘要与 readiness 不符或校验中原文件改变均阻断。返回诊断码不含输入正文、日志或主机路径。信任目录/密钥状态变化导致重新计算的来源投影不一致时，也需要基于当前可信状态重新生成复核材料，不能改写旧冻结文件。

本轮只补齐 PostgreSQL 业务执行封套的原始关联，不据此宣称其他 CI 证据、OIDC、远程备份或物理数据库身份均已验收。受控 CI 与独立信任锚仍必要；本机脏源码报告只能证明本机执行，不能满足基于干净提交的发布要求。

## 在运营页面理解原报告与当前检查（第442阶段）

进入“运营监控”的“试点发布证据”，先看当前试点/生产报告检查，再查看“原报告”状态。原状态保留生成时的结论；页面读取时使用现有发布门禁重新核验，因此原报告曾为 ready，也可能因实际执行过期而显示当前已阻断。刷新页面不延长执行期限，不修改原始报告。

“PostgreSQL 实际执行证据”显示可验证格式的实际开始/结束时间、执行标识、源码摘要、文件数量及观测提交。源码状态区分干净、存在未提交/未跟踪输入和未能观测。完整本机执行即使因源码不干净或执行过期而未被发布接受，也可以保留执行观测供诊断；保留观测不等于验收放行。缺失、重复或格式无效的上下文不能补造显示。

页面按固定原因说明后续操作：脏源码须在目标提交的干净受控环境重跑；过期须重新完整验收；提交不一致须核对实际 HEAD、原始封套与目标提交；缺少上下文须使用当前执行器另存新证据。不得编辑旧报告来消除阻断。所有执行时间以带时区原值展示。

此面板仅核验报告内条件，API 明确返回 `release_authorized=false`。即使上下文检查通过，仍须由原发布流程重新验证原始签名封套、受控环境预检及独立批准。报告未配置或无效时不能推断已通过。

### 资料门禁与退补场景（第451阶段）

固定PG业务套件新增三项必需场景：资料预览的双权限/租户/客商范围与只读性、未关闭补件阻断旧已核验版本、替换版本闭环及明确UTC日期。它们复用实际业务API测试，在当前迁移后的PG引擎执行，不调用测试类的SQLite初始化器；场景内部断言实际引擎未被替换。

原始逐项执行报告必须包含上述三项。旧报告即使当时通过，缺少新必需场景仍不能满足当前验收。一次本机执行通过只证明该次隔离数据库运行；源码不干净、提交不符、过期或缺少客户证据时仍不能发布。

2026-11-08本机隔离执行：147项、635子检查全部通过且无跳过；迁移头20261027_0125，ORM差异0。原件位于 `/private/tmp/fengkong-phase451-business-execution.json`，摘要及释放门禁诊断位于 `/private/tmp/fengkong-phase451-verification.json`。本次 `execution_error=null`，发布诊断仍为 `postgres_execution_source_not_clean`，不是客户生产验收或发布授权。恢复和迁移目标均为本次新建数据库，未覆盖旧目标。

### 本机摄取与新旧诊断（第452阶段）

第451阶段实际原件已通过临时本机Ed25519签名和本机公钥目录摄取，仍因源码不干净阻断。旧第441阶段原件即使现在重新封装签名，也因缺少当前必需场景被拒绝，页面保留此固定原因，不补认未执行场景。两份原件均未改写；签名载荷篡改另行验证被拒绝。本机目录用于流程验证，不是生产或客户的独立信任根。

本次工件清单位于 `/private/tmp/fengkong-phase452-artifacts.json`，实际目录 `/private/tmp/fengkong-phase452.fjwge2zd` 包含公钥目录、current/historical封套与readiness及verification.json。私钥仅在本机生成脚本的进程内存存在，未写入项目或工件。当前页面挂载current/readiness.json，发布授权仍为false；第451阶段执行时间和源码观测保持原值，不代表第452阶段新增诊断代码重新通过了PG验收。

### 租户分析目录与运行版本隔离（第457阶段）

固定套件增加四个必需场景，均通过共享业务API断言在真实PostgreSQL执行：

- `test_postgres_rating_analysis_override_and_read_only`：租户覆盖与治理基线分离，目录/元数据读取无业务写入，解析图与计算链一致。
- `test_postgres_rating_analysis_suspended_dependencies_and_safe_errors`：暂停依赖不可用于分析，错误不复制私有异常内容。
- `test_postgres_rating_analysis_pinned_custom_model_without_baseline`：无平台治理基线的租户固定模型仍可分析。
- `test_postgres_rating_analysis_tenant_isolation_and_permissions`：不枚举外租户私有绑定，角色权限继续生效。

桥接器不调用共享测试类的SQLite初始化，进入setUp前后及运行结束均核对实际引擎；使用当前迁移后PG连接和实际TestClient。每项均须有完整setup/call/teardown成功记录，缺任一场景的历史报告不满足当前验收清单。

2026-11-08本机执行151项、635子检查通过，零跳过，89.65s；迁移头20261027_0125、ORM差异0。三个新数据库为`platform457_{business,restore,migration}_400f3535`，沿用已核实属于本项目的私有socket集群，TCP关闭。运行后停止集群，保留数据库和旧证据。

原件`/private/tmp/fengkong-phase457-business-execution.json`，SHA256 `2b8903b905b31ea6399f78ba2586b6f5733ac005434e0b30582c71eedd6c7093`；独立核验`/private/tmp/fengkong-phase457-verification.json`。run_id `b41cce8e-966f-4c9c-9221-f0e725fa11e8`，UTC 08:30:07.823594至08:31:38.502433，源码774文件、前后摘要`c653315b6729bcbbc91b3d9ece2beb982b118f25ecbc002c5199996ccd22ae36`一致。`execution_error=null`，但`release_error=postgres_execution_source_not_clean`；没有提交Git或把脏源码描述为可发布。451原件SHA保持不变，当前检查为`postgres_execution_required_scenario_missing`。

### 摄取后的运营诊断（第458阶段）

本机457新原件与451历史原件已分别通过既有封套/readiness流程摄取并用实际API和Chrome展示验证。新原件显示源码不干净，历史原件显示缺必验场景；两者均blocked且无发布授权。目录`/private/tmp/fengkong-phase458._n0yjus6`保留原始封套、readiness及独立核验。临时本机签名仅验证本机链路，不代表客户信任或批准；原始执行文件未改动。

缺必验场景时摄取会刻意不提供执行观测，页面不能据此推断原件缺少上下文。投影仅保留已确认缺场景原因，且仍不展示未采纳的执行身份。实际缺上下文的报告继续阻断。当前API8433已挂载新报告，临时历史对照API8434验证后停止。本阶段投影与测试改动未重跑全PG；457原件只适用于其记录的固定源码输入。

当前固定套件还要求 `test_postgres_stale_batch_run_claim_preserves_winner_evidence`：两个真实 API 请求在旧领取写入前交错，旧请求返回409，胜出任务的结果、行版本、单笔决策、完成审计和回调保持唯一。复用共享SQLite业务断言并在PG中保持原引擎。旧152项报告缺少本场景，不能满足新的153项完整范围；保留原件并重新验收，不能补写历史场景。

当前还必验 `test_postgres_all_failed_batch_replay_preserves_evidence_and_callback`：全部失败任务的重复执行返回原终态，原失败结果/完成时间/行版本/哈希、审计及单份回调保持不变，不新增决策。固定完整范围由153增154，旧报告不补写场景，须保留原件后重跑当前范围。

第493阶段新增必验 `test_postgres_batch_callback_failure_keeps_completion_atomic`，完整范围由154增155。真实API在沙箱首次模拟尝试后故障，验证完成证据/审计与回调一起回滚、原逐笔决策保留、running仍阻断重跑。仅适用于无网络I/O的沙箱模拟；真实外部回调需要独立持久化待投递与幂等方案。历史154项原件不可补写本场景；中断恢复设计见 `decision-job-interruption-recovery-design.md`。

第494阶段新增 `test_postgres_batch_item_journal_failure_rolls_back_decision`、`test_postgres_failed_batch_item_survives_interruption`、`test_postgres_batch_progress_is_read_only_scoped_and_verified`，固定范围155增158。原收尾故障场景追加核对成功条目日志保留；历史迁移往返场景追加条目证据的直接和跨多版本降级保护。数据库头更新至20261110_0126，旧实例需要先执行迁移；不补造历史running/终态日志。原155项报告不覆盖本阶段新增场景和源码。

第495阶段固定范围158增164：新增排队后画像变化仍使用原数据、当前质量策略变化与原阻断保持、迟到的不同输入执行拒绝、缺失/篡改输入不领取任务、已核验导入质量证据固定、相同输入迟到执行只复用原证据六项PG场景。复用真实API共享断言；没有增加新DDL，当前迁移头仍20261110_0126。旧158项报告缺本轮范围，不补写历史场景或替换源码摘要。

### 批量执行所有权（第497阶段）

当前完整必验范围为170项。新增接管后旧执行器不得执行首项、保存失败或收尾，以及提交前租约失效整体回滚四项共享业务场景；另用真实线程和独立数据库会话验证旧执行器挂起后接管的代际隔离，以及原事务持锁跨过实际数据库租约时间后NOWAIT接管仍被拒绝。历史迁移场景增加0127所有权证据直接/跨版本降级阻断，分别覆盖条目代际和任务所有权证据。未使用SQLite模拟PostgreSQL锁竞争。

本机原件 `/private/tmp/fengkong-phase497-pg`：170 passed、635 subtests，三个库均为0127且ORM差异0，集群结束停止。独立复核 `/private/tmp/fengkong-phase497-independent.json` 检查原件SHA、摘要canonical hash、执行前后与当前源码绑定。仅为本机合成数据验收；脏源码仍阻断正式发布，网页主预览保持第496阶段。

### 受控恢复端到端（第498阶段）

完整必验范围177项。新增6个共享场景覆盖mixed原结算证据保留、全部结算仅收尾、active/stale/非法请求无写入、独立权限与租户、当前输入策略变化在领取前阻断、恢复再次中断后代际推进；另有真实PostgreSQL并发公共恢复接口单赢家场景。两个请求提交同一预期代际，只允许一次接管和一份沙箱回调。

最终源码完整验收 `/private/tmp/fengkong-phase498-ready-pg`：177 passed、635 subtests、98.55秒，三库0127/ORM差异0、集群已确认停止；独立复核见 `/private/tmp/fengkong-phase498-main-preview/independent-verification.json`。先前phase498-pg及-final-pg为不同界面源码时点的真实通过报告，保留原件，不能冒用为最终源码证明。本机仍是合成开发数据和脏工作区，不是客户认证/备份验收或正式发布许可。

### 评分卡候选回放与审批来源（第688阶段）

`test_postgres_supplier_replay_to_approval_reference` 纳入固定必验清单。测试在迁移后的 PostgreSQL 上通过实际应用接口发布本机演示评分卡、运行无标签双模型比较，并以同一笔合成供应商的现行模型存档创建待会签审批。授信审批人通过申请内的只读入口核对来源。重跑必须沿用同一份比较和同一笔申请，候选保持草稿，未生成模型发布或授信台账。新建演示库仍单独校验预期客商数量；本业务场景核对租户与固定样本，不以整个测试库的行数作为业务条件。

旧报告即使总数和旧门禁曾满足要求，缺少本场景时也不能覆盖当前必验范围。该场景验证本机 PostgreSQL 与应用接口，不替代客户 OIDC、真实数据验证或独立签收。
