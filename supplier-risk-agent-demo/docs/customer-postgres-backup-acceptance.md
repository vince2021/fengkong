# PostgreSQL 与本地附件备份恢复验收

`scripts.customer_postgres_backup_adapter` 是既有客户 evidence runner 的可选备份入口。它实际执行快照备份、隔离恢复、逐表内容核对、附件校验、迁移结构检查和冻结决策回放；任一项失败即输出失败，不自动清库、升级或修复历史数据。

本入口覆盖 PostgreSQL 和平台本地目录中三类对象：普通资料、信用报告PDF、模型验证附件；已撤销附件仍作为历史文件复制。它们的元数据来自同一个数据库快照，每份文件均按大小/指纹核验。S3、托管数据库快照、备份加密/保留策略、客户恢复时限及完整恢复后 API 验收仍须按客户方案执行。它不启动恢复环境的 API、不验证客户 IdP，也不执行新增用信或回款。

迁移0125后，若源documents、credit_reports或supervised_validation_attachments存在任意非空object_version_id，入口会在创建归档前拒绝。该入口不能把S3固定版本恢复为本地附件，也不会清空版本字段绕过限制。S3版本恢复及其API验收见 [资料版本绑定](document-object-versions.md)。

恢复API启动后可使用 [只读业务与资料核验工具](restored-business-api-verification.md)，比较恢复前采集的审批、评级、额度/账期、交易历史和资料正文指纹；显式选择信用报告及模型验证签发包时，还会独立核对包/签名一致性、附件当前状态、固定版本和实际正文，并在下载后复查元数据。未选择的范围不计通过。该诊断不新增客户证据类型或发布批准，也不证明机构公钥信任；客户实际环境仍需按原流程验收。

## 运行前准备

操作人员应批准本次全库备份及目标恢复。全库归档包含所有租户业务数据，租户编号只限定决策回放和证据归属，不能把它理解成单租户备份。源数据库及备份文件应属于受控、可信环境，操作身份需要读取全部业务表、导出快照，以及读取 `pg_control_system()` 的权限；目标身份需要恢复应用对象的权限。按客户最小权限方案授权，不因演练而默认授予超级用户。

恢复目标必须是已分配的独立空库，只有默认 public schema 和 plpgsql 扩展，没有表、独立函数、自定义类型或其他连接。脚本不创建或删除数据库，不执行 `--clean`、`--create`、upgrade 或 stamp。目标需由客户隔离并在整个尝试期间禁止其他工具或服务接入；入口的 advisory lock 仅协调同一入口，不能阻止任意客户端在检查后连接。

源库必须已在当前迁移 head，存在当前租户可确定重放的一条已存决策，且全部资料元数据对应的本地附件可读取。源库连接为 REPEATABLE READ、READ ONLY；使用同一个导出快照进行逐表指纹与 pg_dump。附件不具备数据库事务快照能力，操作窗口应保证对象不可变且不被后台清理；入口按快照中的 SHA-256/大小逐个验证，缺失或变化即失败。

预装项目 Python 依赖、psycopg，以及与服务端兼容的 `pg_dump` 和 `pg_restore`。工具目录由 `CUSTOMER_POSTGRES_BIN` 指定，使用绝对路径。数据库 URL 只从环境变量读取，格式为 `postgresql+psycopg://...`，应显式给出单一主机或 Unix socket 及端口；仅允许 host、port、sslmode、sslrootcert、sslcert、sslkey 和 connect_timeout 查询参数。多主机/端口列表被拒绝，省略主机/端口时身份检查和数据库工具均固定为127.0.0.1:5432。入口拒绝继承PGSERVICE、PGSERVICEFILE、PGHOSTADDR和PGOPTIONS，以免身份检查与恢复实际连接不同；使用批准URL明确配置。不要将密码写入命令参数或版本库。

pilot/production 的源库和恢复库 TCP URL 均须显式设置 `sslmode=verify-full`，并由客户配置可信 CA、匹配数据库主机名的服务端证书及必要的客户端证书；入口对 SQLAlchemy 和数据库工具禁用 GSS 加密优先，确保使用配置的 TLS 证书校验。Unix socket 不适用 TLS，必须由客户控制本机 socket 和目录权限；本地合成 rehearsal 不受此新要求约束。离线预检只检查 URL 配置，不验证证书、握手或实际连接；真实客户环境须单独验证。既有客户 TCP 配置没有 `verify-full` 的将被阻断，须先更新受控 secret 和证书配置。

## 配置与执行

从 [配置模板](evidence-templates/customer-postgres-backup-config-v1.json) 创建客户自己的普通 JSON 文件，使用绝对路径。文件不得为符号链接，上限64KiB，字段必须与模板一致。

- `source_identity` / `restore_identity` 分别填写实际 PostgreSQL system identifier、数据库名及当前操作角色；模板中的 `0` 是待替换值。运维可通过只读 SQL `SELECT (SELECT system_identifier::text FROM pg_control_system()), current_database(), current_user` 核对。入口还比较实际数据库 OID，拒绝同一库的不同 URL 别名。
- `restore_target` 是交付证据里的脱敏主机/库引用，schema 固定 public；实际目标由恢复 URL 和 `restore_identity` 双重核对。
- `source_objects_path` 为现有本地附件根目录；`archive_path` 和 `restore_objects_path` 必须全新不存在且父目录已经准备好，三个目录不得互相嵌套。入口不创建任意多层父目录。附件拒绝绝对 object key、路径穿越和符号链接。
- 将模板的 `<migration-head>` 替换为本次批准部署的实际 Alembic 迁移版本。通过批准版本的发布记录和源库的只读查询 `SELECT version_num FROM alembic_version` 核对，再把同一个版本写入备份配置的 `migration_head` 和 runner 的 `deployment_identity.migration_head`。若实际部署与源库版本不一致，先处理版本差异。隔离空库由备份恢复写入该版本，适配器会在恢复后复核。
- `decision_request_id` 必须属于 `CUSTOMER_EVIDENCE_TENANT_ID`，且具有完整冻结输入、资产及结果指纹。
- `timeout_seconds` 为每个 pg_dump/pg_restore 子进程的超时（1—1800秒），不是整次恢复的 SLA。逐表指纹、附件校验和回放也需要时间，外层 runner 总超时应留足余量。

接入既有 runner 配置的 `adapters.backup`，固定解释器绝对路径，并把项目根绝对路径加入 PYTHONPATH，以适应 runner 新建的工作目录：

```json
{
  "argv": ["/absolute/project-python", "-m", "scripts.customer_postgres_backup_adapter"],
  "timeout_seconds": 900
}
```

由客户 secret store 注入模板两个 URL 变量；额外设置 `CUSTOMER_POSTGRES_BACKUP_CONFIG`、`CUSTOMER_POSTGRES_BIN`，并将 `CUSTOMER_BACKUP_RESTORE_AUTHORIZED` 设置为**本次** runner 的 `execution_id`。直接调用 runner 时，配置中填写具体执行编号及部署提交 SHA。该授权值表示已为本次尝试准备并批准目标，不能作为客户审批回执。runner 会提供当前 target、租户、execution ID、唯一输出路径和 `CUSTOMER_DEPLOYMENT_MIGRATION_HEAD`；配置 migration_head 必须匹配它。pilot 也需配置 deployment_identity，不能依靠省略版本绕过检查。

先运行同一离线预检，检查不会连接数据库、执行工具或创建证据：

```bash
/absolute/project-python -m scripts.customer_evidence_runner \
  --check-config --config /absolute/approved-customer-runner.json
```

内置入口会增加固定 `backup_*` 检查：模块调用/PYTHONPATH、配置普通文件与64KiB限制、两个URL变量是否注入、严格配置合同及目录条件、固定部署migration head、工具文件及执行权限、外层超时。使用runner配置中的目标/租户/execution/head，不相信继承环境中的旧范围。工具文件可执行不证明版本兼容、系统依赖或数据库可用，目录存在也不证明空间、对象一致性或数据库为空；这些由实际执行验证。

若源与恢复 URL 使用同一主机（或 socket）、端口和数据库，或两端声明的是同一 PostgreSQL system identifier 及数据库名，静态预检会报告 `backup_restore_database_overlap`，实际入口也会在连接前拒绝。不同域名、端口、账号或 TLS 参数不足以证明隔离。执行时仍须按实际连接核对两端身份及目标是否为空。

配置检查不要求提前批准恢复。未提供执行授权时 `backup_restore_authorization=not_configured` 仍可得到 `status=configured`；已提供但执行编号错误则阻断。预检不会返回或保存可执行授权；实际入口仍要求匹配当前execution ID。CLI真实执行继续使用：

```bash
/absolute/project-python -m scripts.customer_evidence_runner \
  --config /absolute/approved-customer-runner.json \
  --output-dir /absolute/new-evidence-attempt \
  --trusted-key-directory /absolute/approved-public-keys.json \
  --expected-trust-directory-hash independently-approved-sha256
```

生产签名、信任锚、独立复核及最终发布门禁仍按 [试点 Runbook](customer-pilot-release-runbook.md#30-在客户受控-ci-执行适配命令并摄取本次输出) 执行。签名私钥不传入备份入口，也不传给 PostgreSQL 工具。

## 标准客户 CI 接入

使用仓库根 `.github/workflows/customer-evidence.yml` 时，管理员在受保护的 `customer-evidence` environment 配置：

| 类型 | 名称 | 用途 |
| --- | --- | --- |
| variable | CUSTOMER_POSTGRES_BACKUP_CONFIG_PATH | 所选commit内备份JSON的仓库根相对路径 |
| variable | CUSTOMER_POSTGRES_BIN | 已预装且版本兼容的PostgreSQL工具绝对目录 |
| secret | CUSTOMER_BACKUP_SOURCE_URL | 模板引用的源PostgreSQL URL |
| secret | CUSTOMER_BACKUP_RESTORE_URL | 模板引用的独立恢复目标URL |

备份JSON只提交非凭据配置；URL仍通过secret store提供。CI会核对文件属于所选commit的普通Git blob且原始字节一致，拒绝未跟踪、修改、符号链接、绝对路径和穿越；预检后再次核验。execute只给适配器提供已核验字节的0600临时快照，结束后清理快照；不会读后来被改写的checkout配置，也不上传配置。OIDC和备份可同时使用各自快照。

默认 `mode=check` 仅离线诊断，无须启用 `authorize_backup`，不生成快照、不运行适配程序或上传证据。确实批准本次源与独立空目标后选择 `mode=execute`、`authorize_backup=true`；CI才将授权绑定为当前 `gha-<run_id>-<attempt>`。继承环境中的旧 `CUSTOMER_BACKUP_RESTORE_AUTHORIZED` 会被忽略，不能替代工作流开关。该开关不证明客户业务审批，environment reviewers/允许分支及责任人批准仍由管理员配置。

离线预检分别标记源附件、恢复附件和归档目录问题（`backup_source_objects_path`、`backup_restore_objects_path`、`backup_archive_path`），并标记三个有效路径的重叠（`backup_directory_overlap`）。即使数据库 URL 尚未配置，也可以先看到目录诊断；其中不包含真实路径。适配器会在连接数据库前按同一规则复验，恢复和归档的父目录须提前准备。

标准工作流配置将顶层 `execution_id` 写为 `workflow-execution`，将顶层及 `deployment_identity` 中的 `commit_sha` 均写为 `workflow-commit`。CI 仅绑定这两个标记。备份配置与 runner 的 `migration_head` 均须填写本次部署的实际版本。工具及源附件必须在实际执行的runner上可访问，推荐客户受控runner；工作流不会安装PostgreSQL客户端、配置私网访问、创建目标或注入自定义名称的secret。模板两个URL变量名已有固定映射，自定义命名/工具方案继续使用客户维护的来源工作流。工作流代码接入不代表已在远端或客户环境执行。

## 结果和保留

| 检查 | 实际验证内容 |
| --- | --- |
| backup_created | 身份/空目标保护、源结构及决策可重放、三类对象均无S3绑定、快照dump、按元数据复制普通资料/报告/验证附件 |
| checksum_verified | 私有归档中数据库文件与全部附件的大小/哈希 |
| restore_completed | 单事务 pg_restore、恢复附件、源/恢复 public 表的行数及内容 SHA-256 全部一致 |
| migration_head_verified | 恢复后的实际 Alembic head 与 ORM 结构匹配固定版本 |
| decision_smoke | 当前租户指定决策的输入/资产/结果 hash有效，按冻结模型/管线/规则/指标回放得到相同结果 |

客户模式输出既有 `backup-restore-evidence-v1`，成功退出0、观测失败退出1、配置或输出路径无效退出2。内置及自定义适配器都须在报告生成时写入当前 `CUSTOMER_EXECUTION_ID` 作为 `execution_id`。runner、摄取和签名复验核对同一个编号。未绑定执行编号的历史归档仍可按原合同读取。进入指定执行编号的交付时，缺字段或编号不符的报告需重新采集。失败只含固定阶段码，后续为 not_run。runner 仅在失败结果的租户和 `execution_id` 都与当前尝试一致时，汇总已知检查名和固定修复建议。旧编号或缺少编号时，只显示通用失败和恢复目标核查提示，不将该文件的检查结果归给本次执行；两种情况均阻断证据交接。摘要不会复制异常、URL、路径、SQL 或业务响应。

摄取、采集器和发布就绪检查使用同一组顶层引用规则：`environment`、`backup_reference`、`restore_reference` 及已声明的 `execution_id` 必须是最长 128 字符的安全引用，不能填 URL、文件路径、对象或含空白的文本。已有独立执行编号时仍须与报告匹配。违规诊断只列字段名。

内置适配器在恢复核验成功后，记录 `restore_observation.restore_verification_elapsed_ms`。它用单调时钟计时，从恢复前最后一次空库和归档校验开始，到恢复数据库、复制附件、核对数据库指纹和迁移版本、重放冻结决策成功为止，向上取整到毫秒。它不含故障探测、恢复授权、准备备份或恢复目标、应用重新上线与流量恢复；也不测量可恢复数据点与故障时刻的差距。因此不能作为客户 RTO 达标或 RPO 的证据。

该字段可选；旧报告和未采集该指标的自定义适配器仍按原合同读取，旧观测摘要保持不变。提供时须为正整数且不超过 `2^53-1`。摄取保留该值并纳入恢复观测摘要与封套；启用封套签名时一并受签名保护。当前发布门禁没有为该字段设置阈值。

独立复核交接从本批已通过核验的签名备份封套提取该值，写入 `handoff-manifest.json` 与工作流步骤摘要。下载复验会重新按签名封套核对清单中的值；旧交接清单若未记录耗时，摘要会明确提示。耗时仅用于实施人员复核本次恢复核验的观测范围。

如果适配器退出 0，但报告中的恢复库迁移版本与本批固定部署版本不同，Customer Evidence 的步骤摘要会显示 `adapter_migration_head_mismatch`，并由客户数据库负责人和发布负责人核对实际恢复库与批准版本。备份证据不会进入交接；摘要不展示原始版本值。按现有流程保留本轮原件，核对恢复进程及目标状态，再使用获批的新空目标重跑。

`archive_path` 保留 `database.dump`、`objects/` 和包含附件 object key 的 `checksums.json`；恢复对象存放于 `restore_objects_path`。这些是含业务数据的私有材料，根目录0700、文件0600，**不能放入 runner 输出目录、Git、或待上传 evidence 工件**。输出 JSON只包含脱敏引用及检查结果；目录位置由客户受控配置管理。失败后不删除或清空归档、恢复库或对象目录，重试应分配新的空目标、目录和执行编号。旧输出不覆盖。

## 本地合成验证

单元验证默认不连接 PostgreSQL：

```bash
../.venv/bin/python -m pytest tests/test_customer_postgres_backup_adapter.py tests/test_customer_postgres_backup_setup.py tests/test_customer_postgres_backup_ci.py tests/test_customer_runner_setup.py -q
```

本机推荐通过[专属 PostgreSQL 验收入口](local-postgres-acceptance.md)加 `--include-backup` 自动准备三库并运行本专项；仅在手动排障时按以下方式准备环境。

真实依赖专项 `tests/test_postgres_backup_adapter.py` 仅在同时设置 `RUN_POSTGRES_BACKUP_TESTS=1` 和 `RUN_POSTGRES_TESTS=1` 后运行。显式准备三个可丢弃但不复用的隔离库：DATABASE_URL 指向完整迁移且业务数据为空的源库，POSTGRES_BACKUP_RESTORE_DATABASE_URL / POSTGRES_BACKUP_FUNCTION_DATABASE_URL 分别指向两个全新空库，并设置 POSTGRES_TEST_BIN。使用 development/dev、AUTO_CREATE_SCHEMA=false，指定全新 `--basetemp` 和 `--junitxml` 保留结果。测试会种入合成授信黄金路径、真实生成PDF并为合成验证附件扫描回写/Ed25519签发，通过原恢复业务探针扩展v2采集基准，执行实际备份/恢复后再次核对三类文件正文与签发关联；精确比较下载审计增量。另验证恢复文件缺失/损坏、撤销或扫描回退、三类S3绑定拒绝、源报告/验证文件缺失、已有函数目标和同物理库别名拒绝，不会清空目标后重试。合成扫描和批准不代表客户真实服务/批准。

本地调用须使用 `--rehearsal`，target为 rehearsal，输出独立 `postgres-backup-rehearsal-v1` / `evidence_scope=local-synthetic-rehearsal`。摄取器拒绝将它作为客户备份证据。真实依赖专项也使用此模式；测试通过只证明本地合成数据库流程，不能证明客户生产备份、S3、RTO/RPO、API或实际批准已通过。

一键本机备份专项还将同轮生成的成功恢复报告原样送入试点和生产严格摄取，逐条核对其中备份报告被按演练范围拒绝，并确认只生成诊断清单。诊断保存在专项测试输出目录中的 `intake-pilot/` 与 `intake-production/`；这一步不连接客户依赖。
