# 客户试点发布 Runbook

本 runbook 用于供应商风险评级、授信和模型治理平台的客户试点交付。它描述“如何产生和复核发布证据”，不授予发布权限，也不替代客户的信息安全、数据库变更和灾备审批。

## 1. 角色与边界

| 角色 | 责任 | 不应执行 |
| --- | --- | --- |
| 客户环境执行人 | 在客户隔离环境执行 OIDC、PostgreSQL、备份恢复和业务冒烟，生成脱敏 evidence envelope | 不上传 token、cookie、密码、连接串、业务明细 |
| 平台交付人 | 摄取 evidence、生成 readiness/preflight、组装 bundle/archive | 不修改客户业务数据，不替客户批准生产发布 |
| 独立复核人 | 复核当前批次 hash、时效、目标环境和失败项，签署 review receipt | 不使用证据签发 key 代替独立复核 |
| 客户发布审批人 | 根据 gate、风险接受和变更流程批准 pilot/production | 不仅凭本地测试或截图批准 |

所有命令都应在固定 commit、UTC 批次时间和受控工作目录执行。正式生产环境必须将密钥通过客户 KMS/secret manager 注入，不能写入 shell 历史或 JSON artifact。

## 2. 输入清单

开始前确认以下输入已由客户或受保护流水线提供：

- `oidc-e2e.payload.json`：登录、PKCE callback、token refresh、logout、角色矩阵和租户隔离结果。
- `workspace-smoke.payload.json`：由只读 smoke 命令生成，覆盖客户 HTTPS 同源代理、tenant/client、OIDC、PostgreSQL、迁移 head、客商读取和 Decision contract。
- `backup-restore.payload.json`：备份生成、checksum、恢复、migration head、decision smoke，以及脱敏 `restore_target` 和 `restore_observation`。
- `pilot-readiness.json`：平台 CI、PostgreSQL schema/business、container smoke 和客户 evidence 汇总。
- production 还需要 CI 生成的 `deployment-identity.json`，其中绑定镜像 `sha256` digest、tested commit 和单一 Alembic migration head。
- 生产发布额外需要受信签名目录、独立复核回执、PostgreSQL 身份锚点、备份目标身份和期望 migration head。
- 若客户启用验收时限，需提供治理流程批准的 `customer-acceptance-sla-policy-v1`；draft 模板不能作为批准事实。
- 所有 JSON 文件必须使用当前 tested commit 生成，不能复用过期或其他目标环境的 artifact。

PostgreSQL业务证据须覆盖当前执行器声明的全部必需场景，不能仅按历史测试总数判断。验证附件下载/撤销/扫描、签发/换发、独立复核、提交/发布的锁等待及6路签发幂等均纳入原门禁；另覆盖48项治理事务故障、冲突、提交后无查询及提交确认丢失。无存储版本绑定的历史附件失效也会阻断当前提交/发布，历史包与签名不重写。旧61/71/94项记录不自动满足当前部署的覆盖要求，需重新完整执行并封套化。详见[附件一致性与验证说明](model-validation-attachment-consistency.md)，本机合成验证不替代客户扫描/批准或真实依赖验收。

在“运营监控 → 试点发布证据”检查时，区分原报告状态和读取时重新核验的当前状态。PostgreSQL 执行面板会显示实际执行时间、源码状态与修复建议；生成新 readiness 不能刷新旧执行有效期。此页面不授予发布权限，不能替代原始签名、preflight 或独立批准。详见[执行证据页面说明](local-postgres-acceptance.md#在运营页面理解原报告与当前检查第442阶段)。

治理操作返回model_governance_unavailable/503时，提交结果可能已经生效。先刷新原变更单/签发及其审计，再依据当前状态决定是否重新操作；不把503等同“没有发布”，不直接重放或清理已有签发/发布。现有前端会展示这条核对提示，未增加自动重试。数据库/网络真实故障恢复仍由客户预案及授权窗口验收，本地注入不证明客户恢复时限。

## 3. 执行顺序

### 3.0 在客户受控 CI 执行适配命令并摄取本次输出

`scripts.customer_evidence_runner` 将客户已有的 OIDC 浏览器测试、工作台只读检查和备份恢复工具接到摄取入口。配置示例为 `docs/evidence-templates/customer-evidence-runner-config-v1.json`；其中尖括号占位值不能直接运行，须填写本次真实租户、批次、唯一执行编号、tested commit、部署身份以及客户维护的适配程序。配置属于客户受控代码，不是沙箱；只应在客户批准的 CI 环境执行。平台质量工作流不会自动执行这些命令或恢复客户数据库；3.0.2 的独立来源工作流须手动选择 execute 才执行。

首次接入先在实际客户 runner 上检查配置，不启动 OIDC/恢复程序或网络探针：

```bash
../.venv/bin/python -m scripts.customer_evidence_runner \
  --check-config --config customer-evidence-runner.json \
  --trusted-key-directory customer-evidence-signing-keys.json \
  --expected-trust-directory-hash <independently-approved-directory-sha256>
```

检查模式逐项列出配置字段、适配程序/常见 Python 脚本路径、生产签名材料、受信目录及密钥有效性；不再只返回第一处通用错误。每个失败项有固定 `reason_code` 和 `action`，不回显命令、路径、环境变量值、未知字段名称或凭据。内置 workspace adapter 还检查绝对 PYTHONPATH 是否包含项目模块、非本机 HTTPS `/api/v1` 地址及受限令牌是否已配置。模块检查不运行其他解释器或导入客户模块，无法证明其他解释器的依赖、任意自定义工具参数或业务脚本正确。

内置 OIDC CJS入口还会检查浏览器配置/三账号范围与凭据、刷新窗口、预装Playwright/core入口及浏览器文件，使用固定 `oidc_browser_*` 检查名；不执行Node或导入JavaScript。包和浏览器文件可用不代表运行兼容或客户认证通过。接入及受控CI变量见 [OIDC浏览器验收](customer-oidc-browser-acceptance.md#接入既有-runner)。

退出码0 / `status=configured` 只代表本机静态配置满足对应检查；报告固定 `purpose=runner_configuration_diagnostic`、`adapters_executed=false`、`external_checks_performed=false`、`release_authorized=false`，不能作为 intake payload、客户执行回执或发布证据。不会创建输出目录；不要同时传 `--output-dir`。缺配置退出2，按 `failed` 列表修复后再检查。pilot 保留原本地无签名运行兼容性，会将未配置签名/目录标为 not_configured；跨CI运输仍须按3.0.1提供签名、公钥目录、独立hash及40位commit，不能把本地 configured 当作已通过接收门禁。

每个 adapter 使用 `argv` 数组运行，不经过 shell；`timeout_seconds` 范围为 1—3600 秒。按 OIDC、workspace、backup 顺序执行，每条命令都有全新工作目录；任一启动失败、超时、非零退出、输出缺失、非法 JSON 或不通过证据合同，都会停止后续命令。不会因 exit code 为0而自动填充任何通过项，也不会复用旧文件。pilot 必须配置 OIDC 和 workspace，backup 可省略；production 三项都需要，并在执行前验证签名密钥、受信目录和独立目录 hash。

在 POSIX 环境，采集器为每个适配器建立独立进程组；主进程退出后如果组内仍有进程，会发送终止信号并以 `adapter_processes_remain` 阻断，不读取该适配器输出。若无法确认或终止则返回 `adapter_process_cleanup_failed`，由客户运维核查残留进程和输出目录。此机制不覆盖主动脱离进程组的进程，也不能证明信号发送后所有外部副作用已停止；非 POSIX 环境不提供同样的进程组检查。客户应使用受控容器或任务级隔离及外层超时，适配程序须等待其子进程结束。

适配程序从环境读取以下上下文：

| 环境变量 | 用途 |
| --- | --- |
| `CUSTOMER_EVIDENCE_OUTPUT` | 本次唯一输出文件，必须写成对应 `*.payload.json` 的脱敏 JSON 对象 |
| `CUSTOMER_EVIDENCE_TARGET` / `CUSTOMER_EVIDENCE_TENANT_ID` | 本次目标和租户，输出中的 tenant 必须一致 |
| `CUSTOMER_RELEASE_BATCH_ID` / `CUSTOMER_EXECUTION_ID` | 当前批次及执行编号；OIDC `test_run_id` 和备份 `execution_id` 必须使用当前执行编号 |
| `CUSTOMER_RELEASE_COMMIT_SHA` / `CUSTOMER_DEPLOYMENT_*` | 固定代码及部署身份；备份 `restore_observation.migration_head` 必须一致 |

OIDC adapter 必须真正运行登录、PKCE、刷新、登出、角色矩阵及租户隔离测试，再将测试结果转换为原有 `oidc-e2e-evidence-v1`，不能只把模板中的检查项设为通过。backup adapter 使用客户自己的备份/恢复工具和受控目标，实际核对 checksum、恢复、迁移版本和 decision smoke 后输出原有备份合同。二者的工具/身份系统因客户而异，平台不提供默认成功实现。凭据由 CI 环境注入；runner 的证据签名私钥和 GitHub 令牌不会传给 adapter 子进程。Runner 将标准工作流凭据及内置配置声明的凭据变量只传给所属适配器；离线预检与实际执行均会阻断跨适配器复用同一变量，或将执行编号等 Runner 上下文字段用作凭据引用。自定义适配器应优先使用对应的专用变量；其他自定义环境变量仍继承，需通过客户受控任务或容器隔离。

平台提供可选的真实浏览器入口 `scripts/customer_oidc_browser_adapter.cjs`，接入方式与本地演练见 [OIDC 浏览器验收指南](customer-oidc-browser-acceptance.md)。它适用于同一 issuer 源上的单步账号密码表单，使用现有前端、真实 token endpoint 与后端权限检查；多步 MFA、外部联邦或特殊客户端继续使用客户维护的 adapter。内置入口不会预填成功结果，也不自动批准发布。其本地合成身份演练采用独立 schema，摄取器会拒绝将其作为客户 OIDC 证据。

本地附件方案可选 `scripts.customer_postgres_backup_adapter`，见 [PostgreSQL备份恢复验收](customer-postgres-backup-acceptance.md)。它要求执行编号授权、固定数据库身份及独立空目标，实际进行快照备份、恢复、内容/附件校验、结构检查和冻结决策回放；不清库、不自动迁移，归档含全部租户业务数据，须保留在客户私有目录。原离线预检已有固定backup_*诊断，标准CI已映射版本化配置、工具及两个URL secret，执行开关绑定当前编号并使用0600核验字节快照；直接运行 Runner 时也须先批准当前执行编号，整批在启动前校验该授权，备份只读取通过校验的临时配置副本；具体环境配置见指南。本地演练独立schema不可摄取为客户证据；S3/托管备份、完整API恢复和RTO/RPO仍需客户验证。

工作台只读探针要求认证与运行状态响应符合对象合同、客户记录含租户和有效 ID，决策合同含版本及非空模型/管线对象列表；结构错误或单次响应超过 256 KiB 会阻断。它只核对运行端点及合同，不执行决策、授信交易或客户审批。

每个工作台端点的响应体分块读取使用单调时钟截止检查和连接超时，缓慢持续响应不会无限延长读取。同步 DNS 解析、连接及响应头阶段受系统网络实现影响，不保证严格的全流程墙钟时限；多个端点分别使用各自的超时预算，客户工作流仍应配置外层任务超时。

对于声明 `Content-Length` 的响应，工作台探针在解析 JSON 前检查内容是否完整；提前断开即使留下合法 JSON 前缀也会阻断。没有长度声明的连接关闭式响应无法仅凭 EOF 判断是否被截断，仍依赖 HTTPS 服务和网络基础设施保证响应完整性。

pilot/production 工作台地址在发送令牌前拒绝回环或未指定 IP 字面量、`localhost` 子域和有歧义的数字地址；配置检查及摄取证据使用相同分类。该检查不解析 DNS，也不能证明普通域名不会解析到本机或不受信地址；客户仍需通过受控域名、TLS 和网络出口策略保护令牌及目标。

手动 `validate_customer_evidence`、批量 `intake_customer_evidence` 入口和自动 runner 均先校验输入，再仅把合同字段及规定检查项写入封套；额外字段不会随这些入口生成的封套交付。批量清单的 input hash 仍绑定完整原输入，payload hash 则绑定投影后的签封内容。手动输出必须是不存在的新路径，不覆盖已有文件或符号链接。单份 `validate_customer_evidence` 输入须为 UTF-8 JSON 普通文件，最大 2 MiB、最多64层容器嵌套；拒绝符号链接和 FIFO 等特殊文件。文件缺失、编码错误、超限或结构过深返回退出码2及固定诊断，不生成封套、不改写原件。请在客户受控环境核对原导出文件，修复后指定一个不存在的新输出路径重试；不要编辑历史封套、刷新时间来消除失败或过期。该输入检查不证明 OIDC/恢复测试实际通过，后续仍须验证受信来源、执行时效、租户、批次和目标提交。固定字段仍需客户确保为脱敏引用，字段投影和敏感键检查不能替代数据防泄漏审计，也不改变历史封套或通过其他途径直接提交的材料。

为避免错误清单泄漏客户提供的字段名或文件名，敏感字段错误只给出固定提示；批量清单的 `unexpected_files` 使用固定标识 `unrecognized_input` 表示存在额外文件，不列举名称或数量。需定位具体文件时，在客户受控输入目录内人工检查，不要把原始目录清单贴入公开日志。

摄取目录只放本次约定名称的 payload 文件。额外的报告、子目录或链接都会让整批无效；严格或非严格模式均只输出诊断清单，不发布证据封套。本机 `browser.json` 与其他演练摘要应另行保存。同目标、同发布批次的门禁和客户接入材料准备清单会提醒按约定目录重新摄取；整批校验失败时不确认任何条目已接收。已知名称的可选备份未提交，仍按非严格试点规则处理。

同批预检若提示「摄取目录含非约定条目」，先另存演练产物，再用约定目录重新摄取并生成就绪报告后重跑预检。预检会阻断并跳过在线探针；此时数据库、OIDC 和运行时身份都尚未在线验收。

批量摄取的单份原始 payload 和清单重验时的单份 envelope 上限均为 2 MiB，超限按无效处理；业务明细和日志不能放入证据文件。摄取使用系统原子排他重命名发布完整目录，目标已存在时不会替换；当前支持 macOS `renamex_np` 和 Linux `renameat2`，系统或文件系统不支持时直接失败，不回退到覆盖式操作。仍须使用仅本次任务可写的私有父目录，以防止其他进程篡改输入、暂存目录或已发布结果；在目标客户运行环境先验证文件系统支持。

自动采集器最终 handoff、客户证据接收、最终签收接收及独立复核 handoff 也采用上述排他发布；发布失败不会暴露部分暂存文件。续办流程会在接收完成后继续逐步写入预检与门禁诊断，不能把目录出现视为续办成功，应检查其最终摘要和工作流状态。

批量摄取和采集器 CLI 在原子发布阶段可报告 `publication_target_exists`（目标冲突）、`publication_not_supported`（平台、文件系统或跨文件系统发布不支持）或 `publication_io_failed`（其他 I/O 失败）。应检查受控目录和平台配置，不能改用覆盖式重命名绕过失败；发布前就检测到目标已存在时仍可能返回常规输出路径错误。

客户可在运行证据任务前，对实际私有输出父目录显式执行：

```bash
python -m scripts.check_atomic_publication --parent /客户指定的私有输出父目录
```

该命令仅在指定目录下创建并清理自己的临时目录，检查新目录发布及已有空目录的排他保护；`configured` 只表示该次文件系统探测通过，不是客户环境依赖验收或发布批准。应使用与实际任务相同的运行身份、挂载和权限，并确保其他进程不能修改该私有目录。失败时查看固定 reason code，不粘贴客户目录或凭据。

恢复环境启动后，可按 [业务API核验指南](restored-business-api-verification.md) 使用原样本的私有指纹与独立hash，核对审批—评级—授信—决策关联及资料实际下载。需要报告/模型证据验收时，在源采集显式加入 `--credit-report-id` / `--validation-issuance-id`，按私有v2范围检查报告快照/PDF、签发包/签名一致性、冻结附件版本/当前状态/正文，并下载后复查。多个签发引用同一附件时，其观测元数据必须一致，否则阻断并需排查数据或并发变更。旧v1仍只覆盖原范围，未选择的对象不计通过。工具对业务记录只读，成功普通资料/验证附件下载会追加审计；输出为诊断而非客户证据，不证明公钥机构信任，需运维独立确认API连接了批准的恢复库。完整角色矩阵/租户隔离、S3和恢复SLA仍按原验收流程核对。

数据库恢复不会自动恢复附件：`pg_dump` 不包含本地上传目录或S3对象。客户需按实际存储方案协调数据库与对象备份时间点，恢复到隔离目标后，按资料元数据的大小和SHA-256检查文件，并通过授权下载核对正文；仅有资料列表或数据库行数不足以证明附件可用。平台下载在缺失对象时返回404、大小/指纹不匹配时返回409，不能以重写元数据绕过错误。授信恢复冒烟还应读取既有审批、评级、额度与账期，并在明确授权的隔离合成案例中核对用信和回款；不要在生产额度上运行写入测试。本地PostgreSQL专项已覆盖这些合成场景，但不代替客户S3、恢复时限或实际备份一致性验收，也不自动产生客户通过证据。

S3 `GetObject` 仅在明确的 `NoSuchKey` 和HTTP404均匹配时转为文件不存在；已绑定版本另接受NoSuchVersion+404，且绝不回退最新版本。AccessDenied、NoSuchBucket、含义不明确的通用404/NotFound、服务故障、连接/读取中断按不可用处理，业务API返回503和固定 `object_storage_unavailable`，不回显SDK响应。通用404也可能来自错误端点或代理，不能据此确定对象缺失。实际文件已完整读取但内容不匹配仍为409。SDK协议及API合成回归不代表客户S3实跑，客户仍须用实际受限身份核对读写权限、对象可用性、备份一致性与恢复后授权下载；不要把权限拒绝当成可删除的缺失资料。

普通资料、信用报告PDF和模型验证附件按 [对象版本绑定](document-object-versions.md) 保存上传实际返回的VersionId，读取、核验、附件扫描回写/签发与相应事件关联同一版本。迁移0124/0125不回填历史资料，有绑定时拒绝有损降级；本地备份包含这三类文件，任一文件缺失/损坏即失败，任一S3绑定均拒绝，不能用本地副本替代版本恢复。报告下载只关联原封存记录，未新增普通资料式下载准备审计。

指定已有S3版本的保留期限可按 [只读保留探针指南](customer-s3-retention-verification.md) 实际查询，以独立配置hash、明确VersionId、正文指纹和制度最短期限绑定观察对象。该诊断不改保留/对象，也不生成客户批准；它不访问业务API，不能单凭探针退出0证明实际下载命中同版本。原object_storage的保留、下载审计及跨租户拒绝引用/hash仍分别核验。

开发/交付团队可先运行 [本机真实S3兼容服务联演](s3-service-rehearsal.md)，用独立API和实际SeaweedFS协议验证上传、下载、核验及多类故障。它只创建本轮本地数据和合成身份，不生成客户回执；客户云服务、锁定/保留策略、下载审计和真实恢复验收仍按原流程执行。

workspace 可以直接配置 `python -m scripts.customer_workspace_adapter`，复用已有 HTTPS 只读 probe；设置 `CUSTOMER_WORKSPACE_BASE_URL=https://<customer-host>/api/v1` 和受限的 `RISK_PLATFORM_SMOKE_TOKEN`。在项目目录内固定解释器与 `PYTHONPATH`，使命令在全新工作目录也能找到模块：

```bash
export PYTHONPATH="$PWD"
# CI secret store 注入 EVIDENCE_ED25519_PRIVATE_KEY、EVIDENCE_SIGNING_KEY_ID；不要写进 config。
../.venv/bin/python -m scripts.customer_evidence_runner \
  --config customer-evidence-runner.json \
  --output-dir customer-execution-<unique-attempt> \
  --trusted-key-directory customer-evidence-signing-keys.json \
  --expected-trust-directory-hash <independently-approved-directory-sha256> \
  --workflow-run <customer-ci-run-reference>
```

`argv` 中的 Python 必须指向已安装项目依赖的解释器。 内置 workspace 的 argv 必须恰为 `["<解释器绝对路径>", "-m", "scripts.customer_workspace_adapter"]`；`--check-config` 会用 `workspace_invocation` 指出前置 `-c`、额外参数或直接调用脚本等非规范写法。仅在命令中出现模块名不表示该模块会执行。其他自定义适配器继续按客户合同配置；静态检查通过不证明解释器依赖、网络、身份或业务检查成功。 实际执行前会再次检查整批适配器：任一已配置适配器的必需静态条件未满足时，命令列出固定诊断并退出，不启动任何适配器、不创建证据输出目录。runner 不保存 adapter 命令、stdout/stderr、原始测试响应或截图；客户程序如需这些日志，应存入客户受控日志系统。

同时使用内置 OIDC 浏览器和内置工作区探针时，将 `CUSTOMER_WORKSPACE_BASE_URL` 设为浏览器 `app_url` 同一 HTTPS 主机和端口的 `/api/v1`，无需另填后端直连地址。域名、端口或代理路径不一致时，预检和执行均以 `oidc_workspace_origin` 阻断，不启动适配器。此检查仅核对配置入口，不能代替实际代理路由、部署身份或客户环境验收。

runner 收到 Ctrl-C 或 SIGTERM 时，会将当前 adapter 及其同进程组子进程视为本次执行失败，先终止并回收该进程组，再发布只含固定诊断的 blocked `runner-summary.json`；不会启动后续 adapter。`adapter_interrupted` 需要客户核对受控日志、进程和备份恢复目标，再以新的 execution_id、release_batch_id（如批次已变更）及全新输出目录重试。若中断发生在 backup，进程停止不证明远端事务已经回滚，必须由客户确认目标状态后使用新的空恢复目标；不要清空、复用或编辑原失败目录。该摘要仍校验 tenant、批次、commit、execution_id 和 summary hash，不能获得发布授权。单份输出最多2MB，符号链接被拒绝；workspace 观察时间必须在本次运行的有效时间范围内。摄取前只投影既有合同的必需检查、身份和版本字段，额外业务响应不进入 envelope。最终再次校验 envelope hash、签名、受信目录、租户、批次、commit 和交付安全字段。

生成 readiness 时还会核对 workspace 的实际 `observed_at`：必须带时区，不能超过当前时间5分钟，不能超过本次 `--max-age-hours`（默认168小时），也不能晚于封套生成时间5分钟。重新签名或重新生成封套不会延长实际观察的有效期；请在原受控环境重新执行只读 smoke，保留旧记录并提交新输出。单份结构校验通过不等于当前时效验收通过；OIDC/备份的既有合同不提供同类实际执行时间，本规则不补造这些字段。

readiness 将已通过 workspace 的实际观察时间保存在 `checks[].observed.observed_at`，仅包含时间摘要。CLI 发布门禁、预检、bundle 核验、复核交接及后端当前门禁均在读取时重新核对这一时间，不以报告仍新或历史 `pilot_status=ready` 代替当前验收。workspace 必须恰好一项、必需且通过；旧报告缺少摘要、重复记录或删除必需标记会失败关闭。请保留旧报告，在原受控环境重新执行 smoke 并按既有流程生成、复核新一批证据，不手工补填时间、删改记录或编辑历史封套。此时间摘要不替代原封套签名与批次、租户、提交绑定验证。

运营监控的“工作区实际观察证据”显示实际观察时间、本次检查时间及当前固定诊断，区分过期、未来时间、缺少有效时间、封套顺序异常、缺项/重复及验收未通过。未提供有效时间时保持未知，不推断已经执行；仅通过时间条件也不代表发布已获批准。顶部“当前门禁问题”按试点/生产分别计数，同一问题可影响两个目标，不能把两者相加当作唯一证据项数量。下方“原报告检查记录”保留生成时结论，以当前门禁为准。

退出码 `0` 表示本次适配命令及摄取完成；`1` 表示执行/证据阻断；`2` 表示配置或I/O无效。完成时输出 `evidence/`（原有 envelope 和 `intake-manifest.json`）以及不含命令/日志的 `runner-summary.json`；中途失败只保留 blocked summary，不交付部分通过的 envelope。已有输出目录不会覆盖；重试请使用新执行编号和新目录，保留失败摘要。`runner-summary.json` 的 `release_authorized` 恒为 false，不能拿它替代客户 execution receipt、PostgreSQL probe、独立复核或发布门禁。

本次 runner 还写入两个脱敏指纹：`config_hash` 是本次已校验配置（包括 adapter 范围）的 canonical SHA-256，`summary_hash` 是摘要自身去掉该字段后的 canonical SHA-256。它们只用于证明“收到的摘要对应哪份配置且未被改写”，不会暴露 argv、环境变量、凭据、日志或客户业务响应；接收端若收到摘要，会同时核对 target、tenant、release batch、commit、intake manifest、`started_at/finished_at` 时间窗口、全部 adapter 已完成及 `release_authorized=false`。摘要时间必须带时区、`finished_at` 不早于 `started_at`，并与 intake manifest 生成时间保持不超过5分钟的合理漂移；摘要缺失的历史 evidence-only 工件仍可按原 intake 合同接收，但不能据此声称经历了本 runner。

当前 runner 还把 `execution_id` 写入 intake manifest 并纳入 manifest hash。复核交接及 bundle 在 manifest 声明该值时，要求 runner summary 的执行编号一致；重算 summary hash 或更换其 manifest hash 不能消除编号不一致。CI 上传前还强制校验 manifest 的 `execution_id=gha-<run_id>-<run_attempt>`，预期值来自本次受控执行上下文。工件接收器在已验证的来源 run/attempt 下复验该编号：有 runner summary 时清单必须声明一致的编号；无 summary 但清单声明编号时也必须匹配。缺失、空值或跨 run/attempt 混用不能靠重算 manifest、summary 和 ZIP 摘要通过。CI 和工件接收器仍独立按 GitHub run/attempt 检查 summary。旧 evidence-only manifest 未声明 execution_id 时按既有合同处理，不据此补认本次 runner；本机入口没有跨目录的全局执行编号注册表，独立新目录中的重复编号不会被全局查重，客户应由受控CI/执行回执链分配与追踪唯一尝试。

摄取重验还会检查已签名 OIDC payload 的 `test_run_id`：调用方提供预期执行编号时以该编号为准，否则与 manifest 已声明的 `execution_id` 一致。旧封套即使签名仍有效、租户／批次／提交都相同，也不能被新执行清单复用。请保留旧封套，重新运行真实 OIDC 验收，再生成、摄取和复核新材料；不要修改原 payload 的编号并重封。未声明执行编号的历史 evidence-only 通道仍按原合同检查，不代表已证明本次 attempt。备份合同没有等价的 OIDC `test_run_id`，本规则不补造其执行身份。

执行失败时先查看 summary 中失败 adapter 的 `reason_code` / `action`，再到客户受控日志系统定位细节。workspace 若已输出同目标、同租户的当前失败 payload，summary 仅投影预定义检查的 `failed_checks`、`not_run_checks` 和固定修复建议，例如 auth 失败提示核对 OIDC/令牌/租户权限，runtime 失败提示核对 PostgreSQL/迁移，decision_contract 失败提示检查已发布模型/管线。backup 的同租户失败合同也可投影五个既有检查，例如 restore_completed 失败提示保留失败目标并分配新的空库，不自动清空重试。不会复制 payload 的 reason、异常正文、路径、原始响应或未知检查名称，不因诊断存在而提升结果；原始非零退出码仍失败，workspace失败后backup不运行，备份失败也不交付此前部分通过的封套。其他内部日志与依赖由客户控制，平台不猜测失败原因，也不自动重跑备份恢复。

交付人将生成的 `evidence/` 作为后续 `--evidence-dir`，将其中 `intake-manifest.json` 作为 `--intake-manifest`；在 readiness 汇总前把 envelope 与同批 CI 证据放在同一证据目录。客户 runner/变更系统仍须根据实际检查和 manifest 中的 `envelope_hash` 产生并签署 execution receipt，数据库实际探针沿用 `customer_pilot_preflight --probe-database`。后续按以下步骤复核、组装和下载后对账，不能只凭 runner exit code 发布。执行摘要只用于客户排障，不用作新的生产证据类型。

### 3.0.1 从客户 CI 工件接收证据，不提交到源码仓库

`scripts.receive_customer_artifact` 负责运输与 intake 复核，不执行客户命令，也不产生 execution receipt、独立复核或发布批准。自动接入目前限定 GitHub.com、与发布 workflow 同仓库、预先批准的 `workflow_dispatch` 来源工作流；客户可在该工作流使用能访问其私网的受控 runner。其他来源继续使用原 CLI 文件交接流程。

客户来源工作流先运行 3.0 的真实 adapter，再通过 `actions/upload-artifact@v4` 上传整个新执行目录。仓库内置工作流使用 `path: supplier-risk-agent-demo/customer-evidence-run/`；该目录本身是上传根，ZIP 内必须从其内容开始，不能出现 `customer-evidence-run/` 或其他额外前缀。等来源 workflow 全部成功结束后才启动平台发布。上传包只允许以下固定结构：

```text
runner-summary.json                       # 可选，仅排障
evidence/intake-manifest.json
evidence/oidc-e2e.json
evidence/workspace-smoke.json
evidence/backup-restore.json               # production 必需
customer-execution-receipt.json            # 可选运输；生产发布仍需真实执行证明
customer-execution-chain.json              # 可选
customer-artifact-custody.json              # 可选
customer-rehearsal-verification.json        # 可选
customer-pilot-acceptance.json              # 可选
```

接收器按上述相对路径逐项解包，并把文件 basename 作为后续 bundle/archive/custody 对账的稳定指向。下载后若发现目录前缀、重命名、同名重复、反斜杠路径或其他额外条目，必须保持 `blocked`；不能手工移动后再声称是原始上传包。`customer-evidence_ci` 在上传前也会重新计算同一固定集合，工作流成功上传不代表客户依赖或发布门禁已通过。

如果后续走独立复核 handoff / resume 链路，建议同时把 `runner-summary.json` 作为固定文件带入 handoff；handoff 在冻结前会按 intake manifest 的 accepted evidence kind 集合复核摘要中的 adapter 集合，resume 会将其传给 release bundle、archive 和 reconciliation，继续校验摘要 hash、配置范围及 execution ID。摘要缺失的历史 evidence-only handoff 仍兼容，但携带摘要而集合不完整、重复或与 intake 不一致会在冻结阶段阻断。它仍是来源执行摘要，不是 execution receipt、客户批准或发布授权。

当 bundle 同时提交客户 execution receipt 或 chain 时，production（以及显式要求该摘要的 pilot）还应在 receipt/chain 顶层写入 `customer_runner_summary_hash`，其值为 `runner-summary.json` 的 canonical JSON SHA-256（包含 `summary_hash` 字段）。可使用 receipt/chain 校验命令的 `--expected-runner-summary-hash` / `--runner-summary-hash` 进行核对。摘要存在但回执未绑定、链顶层 hash 不一致或任一 attempt 回执缺少该字段，发布 bundle 和对账都会阻断；该 hash 只证明两类客户材料属于同一摘要，不替代签名、客户批准或真实依赖检查。

原始 payload、日志、截图、凭据、公钥信任目录、独立复核回执及 SLA policy 不放进此包。后三类独立治理材料仍由发布侧受控路径输入。未知文件、重复条目、目录穿越、符号链接、非普通文件、加密 ZIP、单文件超过 2 MiB 或压缩包超过 16 MiB 均拒绝；没有“最新工件名”回退，不覆盖既有目录，不重新封套或改签。

发布负责人从已批准来源工作流的上传结果取得 `artifact-id` 和 `artifact-digest`，优先使用本次执行摘要生成的候选请求，也可按 `docs/evidence-templates/customer-artifact-request-v1.json` 填写。正式工件名须与请求中的 run ID 和 attempt 一致，静态预检工件不可用于接收。`archive_sha256` 是 digest 去掉 `sha256:` 后的 64 位小写十六进制；run/attempt/artifact ID 必须为正整数，模板的 0 和尖括号值不可运行。`release_batch_id` 在客户执行前分配，并与 runner、manifest 和回执一致，不能改成随后才创建的平台 run id。

在发布负责人独立批准并设置 `CUSTOMER_EVIDENCE_WORKFLOW_ID` 后，优先把本次成功尝试下载的候选请求作为对象写入该次 Platform Quality dispatch 的 `release_options.customer_artifact_request`。默认选择方式下，省略请求或设为 `null` 时仍兼容仓库变量 `CUSTOMER_EVIDENCE_ARTIFACT_REQUEST`；两处都未指定时使用原路径模式。工件模式在 CI 签发证据前固定请求、发布批次和已批准的来源工作流编号。工作流编号缺失或格式无效会停止；仓库随后修改批准编号不会替换该次运行的值。显式对象无效时停止，不改用旧仓库变量。工件模式不要同时填写原 customer 路径。来源审批和签名信任不能由下载包自称。自动接收只给 readiness/release 两个 job 增加 `actions: read`，不会主动 dispatch 或修改 GitHub 配置。

如果仓库留着其他批次的默认请求，可在本次 `release_options` 里设置 `"customer_evidence_source":"files"`，使用原有受控文件路径模式，完全忽略该仓库变量。此模式禁止同时提供当次候选请求。`"artifact"` 强制使用工件交接，未取得当次或仓库默认请求时停止。`"auto"`（默认）沿用上面的选择顺序。工件和客户原始证据路径混填时，在签发 CI 证据前阻断；独立复核回执和 SLA 策略仍按发布侧路径配置。

使用预先签名的文件交接时，在 `release_options.release_batch_id` 填入批准记录中的批次编号，并保持与摄取清单及签名封套一致。同一批次在复核准备和最终发布时填同一个编号，重跑不会改用新的 GitHub run ID。未填写时，文件模式沿用 `run-<run_id>`。工件模式默认沿用固定请求中的批次；若同时填入批准批次，两者必须逐字一致，否则在签发 CI 证据之前停止。不要改写原始证据或请求来消除不匹配。

发布表单现在有 10 项：发布开关、目标、信任目录/独立 hash、租户、preflight、数据库探针、bundle、archive、`release_options`。其他原顶层输入迁入 `release_options` JSON，字段名不变；原 workflow-dispatch API 调用也须迁移。模板 `release-workflow-options-v1.json` 列出全部高级键，可仅选择所需项。候选请求直接嵌入 JSON 对象，不需要转义成 JSON 字符串：

```json
{
  "require_signed_evidence": true,
  "require_intake_manifest": true,
  "require_intake_evidence_binding": true,
  "preflight_probe_oidc": true
}
```

布尔值必须是 JSON `true/false`；字符串布尔值、未知键、错误类型、多行值及越界路径会先阻断。模板默认 false 不代表生产推荐配置或门禁豁免。工件模式必须填写 `release_tenant_id`、受控公钥目录路径及独立 hash；production 还须配置与 preflight 相同的 `PILOT_DEPLOYMENT_IMAGE_DIGEST / COMMIT_SHA / MIGRATION_HEAD` 三个变量。生产签名、执行证明、独立复核和客户验收仍由原门禁判断。

生产发布任务启动时检查是否已勾选 `preflight_probe_database`，并在 `release_options` 中设置 `preflight_probe_oidc: true`。执行最终门禁还需填写 `release_review_receipt`；若尚未完成独立复核，请先使用 `prepare_customer_review: true`，该模式不传回执。缺少参数会在发布任务下载工件并启动客户预检前停止，同一次运行的任务摘要会列出待补字段。

本地也可使用同一接收器。`GH_TOKEN` 从受控凭据环境注入，不写入配置或参数；production 同时通过 `DEPLOYMENT_EXPECTED_IMAGE_DIGEST / COMMIT_SHA / MIGRATION_HEAD` 注入独立期望版本：

```bash
../.venv/bin/python -m scripts.receive_customer_artifact \
  --request-file customer-artifact-request.json \
  --output-dir received-customer-attempt-001 \
  --repository <approved-owner/repository> \
  --trusted-workflow-id <approved-workflow-id> \
  --expected-commit-sha <40-character-tested-commit> \
  --target production --tenant-id <tenant-id> \
  --release-batch-id <preallocated-release-batch> \
  --trust-directory <controlled-public-directory.json> \
  --expected-trust-directory-hash <independent-directory-hash>
```

执行前请核对 runner、OIDC 浏览器和 PostgreSQL 备份配置中每层字段名是否唯一。配置重复时在受控工作流中修正配置来源，重新执行检查。若已执行适配器但上传复核失败，请先核实恢复目标的实际状态，保留原始记录，避免向已写入的目标重复恢复。

候选请求应是解压后的 UTF-8 JSON 对象，最大 4 KiB；不能使用 ZIP、日志外层摘要或静态预检报告。文件入口只接收普通文件，不跟随符号链接；文件和仓库变量入口都拒绝重复字段。显式传入 `--request-file` 后，文件缺失或无效会直接阻断，不回退到仓库变量。接收失败时按摘要的固定指引取回本次原始请求，并核对批准批次。

接收器核对 repository、workflow ID、成功状态、事件、commit、run attempt 及工件创建时段，比较 API digest、请求摘要与实际 ZIP 字节，再重验 manifest、payload 摘要、封套时效、签名、租户、批次及备份 migration。pilot 跨 CI 运输也强制受信签名。下载重定向不携带 GitHub 令牌，也不自动跟随任意主机或后续跳转。

如交付方使用内置 OIDC 浏览器或备份配置，接收方可从独立批准记录取得对应**原始文件字节**的 SHA-256（64 位小写十六进制），配置仓库变量 `CUSTOMER_EXPECTED_OIDC_CONFIG_SHA256`、`CUSTOMER_EXPECTED_BACKUP_CONFIG_SHA256`，或在本机使用 `--expected-oidc-config-sha256`、`--expected-backup-config-sha256`。可按使用的适配器逐项提供；不要从待接收工件复制期望值。期望值非法时停止下载，已指定的摘要缺失或不一致时不会发布接收目录。Platform Quality 在签发 CI 证据前固定并校验独立配置的摘要，readiness 和最终发布任务使用同一映射；运行期间修改仓库变量不会影响本次核验。工件模式下固定记录丢失会阻断，有意未设置时传递空映射；文件模式不读取这两个工件接收变量。接收摘要的 `adapter_config_hashes` 为来源执行摘要报告的值，`independently_matched_adapter_config_kinds` 仅列出已匹配独立批准值的类别。未设置期望值时可兼容旧工件，但接收成功不表示已独立复核配置，也不表示发布获批。

客户工件接收支持 `--max-age-hours`（1 至 168 小时），也可用 `PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS` 与客户预检对齐；未配置时为 168 小时。Platform Quality 在签发 CI 证据前校验并固定本次运行的时限。两处工件接收及后续发布步骤均使用固定值。接收摘要记录实际使用的时限；`intake_evidence_expired` 表示工件来源与传输已通过检查，但清单或封套过期，输出目录不会发布。请按原受控流程取回或重新采集证据并生成新的固定工件请求，工件上传时间不会刷新证据年龄。GitHub 来源工件本身的接收期限独立检查。

接收器分别查询当前 run 和请求中固定的 attempt，二者都必须与请求一致并成功完成；已经发生新重试时，旧 attempt 会被阻断。工件 API 不提供独立签名的 attempt 绑定，创建时间窗口只是附加一致性检查；多次 API 查询也不是原子快照，客户仍需保护工作流与工件来源并独立确认固定摘要。

当 GitHub 或工件存储响应提供 Content-Length 时，接收器限制其格式与大小，并要求实际读取长度一致；畸形或提前中断的响应会阻断。无长度声明时仍依赖 JSON 解析、固定工件摘要及来源校验，不应将传输成功等同客户审批。

readiness 成功接收后固定请求及 workflow ID，最终发布 job 重新下载并验证同一不可变工件，不随 repository variable 中途变化而替换材料。收到的原字节及脱敏 `reception-summary.json` 留存为 `customer-evidence-reception` CI artifact，默认 30 天；其 `release_authorized=false`、`delivery_contracts_verified=false`。 接收摘要和工作流页面会列出本次通过摄取校验的材料类别，以及来源执行编号、工件 ID、经核验的工件名称和 GitHub 创建时间（UTC）。接收器还会用这份 GitHub 创建时间核对摄取清单、已接收签名封套的生成时间和执行摘要的完成时间。若其中任何时间落在工件创建秒之后，停止接收；同一秒内允许亚秒差异，以适配 GitHub 时间的秒级精度。发现倒置时核对受控 Runner 时钟，重新验收并上传，保留原件。校验不替代证据有效期或人工复核。工件附带执行摘要时，页面显示其范围和执行编号是否与此次摄取一致。旧工件未附执行摘要时，页面会提示查阅本次执行记录。可选回执/链/保管/验收文件只原样运输，仍由 assembly、reconciliation 和最终 gate 检查签名、范围和部署版本；没有附齐后续人工复核等材料时继续阻断。

### 3.0.2 采用 Customer Evidence 受控来源工作流

工作区根目录 `.github/workflows/customer-evidence.yml` 提供同仓库 GitHub.com 来源入口，仅支持 `workflow_dispatch`，不接受 PR 触发或下载包中的代码。管理员须先设置 `customer-evidence` environment 的 required reviewers 和分支/标签限制，并审核所选 commit 的代码、配置与适配命令；仅在 YAML 声明 environment 不等于保护已经生效。`CUSTOMER_EVIDENCE_RUNNER` 指定能访问客户依赖且已安装实际适配工具的 runner label；默认 ubuntu-latest 通常无法访问客户私网。该工作流安装项目依赖，客户适配程序所需的浏览器、客户端及依赖仍须由客户预装或维护。

在受控 environment 配置以下内容，路径均相对仓库根目录，文件须属于批准的 checkout，不允许绝对路径、目录穿越或符号链接：

| 类型 | 名称 | 内容 |
| --- | --- | --- |
| variable | `CUSTOMER_EVIDENCE_CONFIG_PATH` | 客户 runner JSON 配置路径 |
| variable | `CUSTOMER_EVIDENCE_TRUST_PATH` / `CUSTOMER_EVIDENCE_TRUST_HASH` | 公钥目录路径及独立批准的目录 hash |
| variable | `EVIDENCE_SIGNING_KEY_ID` | 受信签名 key ID |
| secret | `EVIDENCE_ED25519_PRIVATE_KEY` | 已批准 key 的私钥，仅 runner 签发使用，不传给适配子进程 |
| variable / secret | `CUSTOMER_WORKSPACE_BASE_URL` / `RISK_PLATFORM_SMOKE_TOKEN` | 实际客户 HTTPS API 及受限令牌 |
| secret | `CUSTOMER_OIDC_ADAPTER_CREDENTIAL` / `CUSTOMER_BACKUP_ADAPTER_CREDENTIAL` | 客户适配工具读取的可选凭据；按实际工具配置，不写入 argv |
| variable | `CUSTOMER_OIDC_BROWSER_CONFIG_PATH` | 内置浏览器配置相对仓库根路径，必须属于所选commit且原始字节一致 |
| variable | `CUSTOMER_OIDC_NODE_PATH` / `CUSTOMER_OIDC_BROWSER_EXECUTABLE` / `CUSTOMER_OIDC_BROWSERS_PATH` | 内置入口预装包、可选浏览器绝对路径及可选缓存；不触发自动安装 |
| secret | `CUSTOMER_OIDC_OPERATOR_USER` / `CUSTOMER_OIDC_OPERATOR_PASSWORD` | 模板主租户风控账号，由secret store注入 |
| secret | `CUSTOMER_OIDC_LIMITED_USER` / `CUSTOMER_OIDC_LIMITED_PASSWORD` | 模板主租户客户经理账号 |
| secret | `CUSTOMER_OIDC_OTHER_USER` / `CUSTOMER_OIDC_OTHER_PASSWORD` | 模板第二租户风控账号 |

执行入口还会只读核对实际 Git 仓库根目录和 HEAD 与本次 `github.sha` 一致，并按该 commit 的原始普通 blob 逐字节校验配置、公钥目录。未纳入所选版本的文件、仅暂存但未进入该版本的改动、checkout 后的内容变化，以及 Git tree 中原本为符号链接的路径都会阻断；不会自动 add、commit、恢复文件或获取远程对象。保留精确 JSON 字节，不对这些文件使用会改变 checkout 内容的换行/编码过滤器。独立目录 SHA-256 与签名验证仍然必需，Git blob ID 只用于源码内容一致性，不替代信任锚或数字签名。

来源检查的固定错误码包括 `checkout_source_unavailable`（Git不可用、超时或对象缺失）、`checkout_root_mismatch`（路径不是仓库根目录）、`checkout_commit_mismatch`（HEAD与选择版本不同）、`controlled_file_not_in_commit`（文件未进入选择版本）、`controlled_file_not_regular_in_commit`（原路径不是普通文件）、`controlled_file_content_mismatch`（原始字节变化）。修复时由客户按正常代码审核流程准备正确版本；不要在 CI 内自动提交、重置或覆盖已有材料。配置从核验后的内存快照执行，后续不会重新读取改变后的命令配置；公钥目录在配置检查结束后再次核对。这个检查不证明管理员已经批准分支，也不证明仓库外部的客户工具已通过代码审核，二者仍由受控环境管理。

当主配置和受信目录可以核验时，`check` 会同时报告内置 OIDC 和备份配置的来源问题。查看 `configuration.checks` 中的 `oidc_controlled_config_source` 和 `backup_controlled_config_source`，按提示核对 CI 配置变量和相应文件在选定提交中的版本。

在 GitHub Actions 的运行摘要中查看「客户证据验收」。配置检查失败时，摘要列出失败项、原因码和补正提示。摘要也会说明适配器执行状态未知的情况。此时先核对原运行和恢复目标，再决定如何重试。

选择内置浏览器入口时，浏览器配置也必须通过同样的当前commit字节核验；预检后再次核对以发现检查期间改写。execute仅把已核验字节写入独立0600临时配置供浏览器读取，结束清理；不会把checkout后变化的配置重新读入执行，也不把临时配置加入上传工件。check保持只读。直接运行 Runner 时，内置浏览器的配置也只读取一次；离线检查、同源核对和浏览器执行基于同一份 UTF-8 字节。只有浏览器适配器接收临时配置路径。 Runner 摘要记录内置浏览器和备份实际交给适配器的配置字节 SHA-256（`adapter_config_hashes`），不记录内容、路径或凭据。受控 CI 在允许上传前逐项与当前批准提交核对，必要摘要缺失或不一致时阻断。自定义OIDC入口无需提供这个配置，不受内置浏览器合同限制。

沿用3.0的配置模板，先填写真实 target、tenant_id、预分配 release_batch_id、source、image digest、migration head 和实际 adapter。CI 专用配置将顶层 `commit_sha` 及 `deployment_identity.commit_sha` 写为字面量 `workflow-commit`，将 `execution_id` 写为 `workflow-execution`。入口仅在内存中把这些标记分别绑定到本次 checkout 的40位 SHA 和 `gha-<run_id>-<run_attempt>`，原文件不改写；已写入具体值时必须完全匹配，不静默覆盖历史身份。这样避免配置文件必须包含自身 commit 的循环依赖。部署声明仍须对应实际被测版本，后续 runtime/preflight 会按原门禁复核，替换标记本身不证明部署已经更新。

手动表单填写与批准配置完全一致的 target、tenant_id 和 release_batch_id。默认 `mode=check`：只运行既有离线诊断，不运行 adapter、连接客户网络或上传证据；CI 的 pilot 与 production 都强制签名、公钥目录及独立 hash。配置检查失败给出已有脱敏检查项；信任/范围/文件路径无效则返回固定错误码。静态配置通过不代表客户检查通过。

首次接入时应先单独执行一次 `mode=check`，并保存该次 workflow URL、run ID、attempt、checkout commit 和 Job Summary。通过时应看到 `mode=check`、`status=configured`、`safe_for_upload=false`、`release_authorized=false`、`adapters_executed=false`，且工作区不应出现 `customer-evidence-run/`；这只能证明受控配置可被静态检查，不能证明 OIDC、工作区或备份已连接。失败时只记录脱敏的 `reason_code` 和 `configuration.failed` 检查 key，按 runbook 修复后使用新的 attempt 重跑，不复制或手工修改客户配置。只有客户批准真实执行窗口后，才可从同一已核对 commit 选择 `mode=execute`；成功结果应同时声明 `mode=execute`、`adapters_executed=true`，仍保持 `release_authorized=false`。

若工作区残留旧的 `customer-evidence-run/`，或同名路径为文件或符号链接，`mode=check` 就会报告 `workflow_output_directory`（`fresh_output_directory_required`）。检查不会修改旧输出；先保留原件并核对上次运行及备份目标，再换干净工作区。执行前入口还会重新检查该路径。

获得客户真实执行授权后选择 `mode=execute`。若配置含 backup（包括 pilot 的可选 backup），还须勾选 `authorize_backup`，否则在运行任何 adapter 前阻断。客户须审核恢复目标确为获准的隔离目标，checkbox 不能证明目标已经隔离。每租户串行且不取消已有执行，避免同租户批次间恢复并发；跨租户共享恢复目标仍需客户工具/runner 自行加锁。工作流不自动重试，不在更早检查失败后继续恢复。

适配器执行失败时，本次 Job Summary 会显示已识别的 OIDC、工作区或备份失败项与固定处理建议，并单列适配器明确报告为未运行的检查。若适配器没有生成可识别的诊断，按适配器状态和本次受控日志排查；不要从缺失项推断检查未运行或恢复未开始。

运行器已返回完成、但来源 CI 上传前复核失败时，Job Summary 会保留这一执行事实并列出固定阻断原因。此时证据未获准上传，工单也不能登记客户验收通过。先按原因核对本次清单、封套、运行摘要或目录，再判断是否需要重跑；涉及再次恢复时，先确认前次目标状态，再批准新的独立空目标。

执行完成后，入口对包括 pilot 在内的 intake 重新强制验证受信签名、tenant/batch/commit、备份迁移及既有安全字段，并检查上传目录仅含 `runner-summary.json`、`evidence/intake-manifest.json` 与本次实际 adapter 对应的固定 envelope。失败只在客户 runner 保留脱敏摘要，不上传部分材料；未知文件、符号链接、超大文件或敏感字段均阻止上传。正式工件按 `customer-evidence-gha-<run_id>-<run_attempt>` 命名，保留 7 天。同一运行重试生成新工件，接收请求须用本次上传结果。历史固定名称 `customer-evidence` 仍可读取，且同样检查运行尝试、工件时间、摘要和签名清单。正式工件不包含配置、私钥、公钥目录、原始 payload、日志或截图。自托管 runner 应按客户策略保留/清理失败目录，重试使用隔离干净工作区；入口不会覆盖旧目录。

正式证据上传完成后，工作流从其 `artifact-id`、`artifact-digest` 和当前 run/attempt/batch 生成 3.0.1 的**候选接收请求**。请求在 Job Summary 中预览，并单独上传为 `customer-evidence-request-gha-<run_id>-<run_attempt>`，不修改正式证据 ZIP。等整个来源 workflow 成功结束后，从本次运行下载请求工件并解压取得 `customer-artifact-request.json`；该文件可直接作为固定接收器的 `--request-file`。请求中的 ID 与摘要指向正式证据工件，不是请求 ZIP 自己的 ID 或摘要。发布负责人仍须独立批准来源 workflow 数字 ID；接收器仍复核来源运行、commit、API digest、正式 ZIP 的 SHA-256 和签名。若请求上传失败，来源运行失败，不能把摘要中的 JSON 当成备用交接。工作流不会自动填写 repository vars、启动发布或授予批准。

候选请求上传后，确认步骤必须拿到有效的候选工件编号；编号无效时，本次来源工作流失败。编号有效但缺少下载链接时，按摘要列出的本次工件名下载。候选请求生成、上传或确认失败时，按本次失败步骤排查，不使用日志预览或手工拼接请求；正式证据已上传也不能替代来源工作流成功。

接收器先核对 GitHub 最新运行与固定尝试的来源身份，确认两者都成功后才查询正式工件。来源状态未通过时，接收仍以 `run_not_successful` 阻断；JSON 可通过 `source_run_state` 区分 `pending`（等待同次成功）、`completed_without_success`（查看失败步骤并等待成功尝试生成新请求）和 `unconfirmed`（状态未知或读取结果不一致，先核对 GitHub Actions）。若运行或尝试身份不符则优先返回 `run_identity_mismatch`。这些路径均不会查询或下载正式工件，也不会生成接收目录。

CI 在上传前还会重新读取 `runner-summary.json`，校验 `summary_hash`、`config_hash`、manifest hash、target/tenant/batch/commit、全部 adapter 已完成及 `release_authorized=false`；其中 `config_hash` 必须等于本次已绑定 checkout 配置的指纹，`execution_id` 必须是 `gha-<run_id>-<run_attempt>`。接收 GitHub 工件时再次用固定 artifact 来源的 run/attempt 核对该 execution ID，跨执行拼接会阻断接收。任一摘要、配置范围或执行编号漂移都会阻断 `safe_for_upload`，即使 envelope 签名和文件安全检查仍然通过。`--upload-request` 只生成 `mode=upload-request`、`adapters_executed=false`、`safe_for_upload=false` 的候选请求，等待来源 workflow 成功后由接收器复核，不代表证据已执行或发布批准。该检查只保护来源工件完整性，不证明来源 workflow 成功、客户真实依赖或发布批准。

该入口只交接本次 runner 的 envelope，不自动生成 execution receipt、数据库验收、独立复核或客户验收；production 仍须通过原合同提供真实签名执行证明。需要把其他材料一起运输时，继续采用3.0.1的客户维护来源流程，不把后到审批自动拼入本次冻结包。

### 3.1 摄取客户 evidence

非严格试点摄取可接收必需项并拒绝无效的可选备份。运营监控的客户接入清单和 Markdown 导出会在同一目标、同一批次显示该提醒；它不把备份计为必需项，也不能视为恢复验收通过。严格摄取和生产要求保持原规则。

先由客户受控 runner 注入短期令牌，并执行只读 workspace smoke。命令只发送固定的五个 GET，不创建决策或修改业务数据；pilot/production 必须是非本机 HTTPS、OIDC、PostgreSQL 且迁移已到 head：

```bash
../.venv/bin/python -m scripts.smoke_running_workspace \
  --base-url https://risk.customer.example/api/v1 \
  --expected-tenant-id <tenant-id> \
  --expected-auth-mode oidc \
  --target pilot \
  --token-env RISK_PLATFORM_SMOKE_TOKEN \
  --output customer-evidence-payloads/workspace-smoke.payload.json
```

令牌必须由 secret manager 或受保护 CI 环境注入，不能写入参数、输出文件或 shell 历史。`development` 目标可用于本机诊断，但其 payload 会被客户 evidence 摄取门禁拒绝。

```bash
../.venv/bin/python -m scripts.intake_customer_evidence \
  --input-dir customer-evidence-payloads \
  --output-dir customer-evidence-envelopes \
  --target pilot \
  --source customer-sandbox \
  --commit-sha <tested-commit> \
  --release-batch-id "$RELEASE_BATCH_ID" \
  --strict
```

摄取客户 OIDC/workspace smoke/备份 payload 时应同时传入与本次 workflow 相同的 `--release-batch-id`（或设置 `RELEASE_BATCH_ID`）。该值会写入 intake manifest；readiness、preflight 和 bundle 在启用批次时会拒绝缺失、漂移或从旧批次复制的 manifest。pilot 必须有 OIDC 和 workspace smoke，production 还必须有备份证据。 手工摄取生产材料时，必须同时提供发布批次与实际执行编号（`--execution-id` 或 `CUSTOMER_EXECUTION_ID`）。缺少任一字段时命令退出 2，返回 `production_intake_scope_missing` 和缺失字段，不创建输出目录。执行编号应与原始 OIDC 的 `test_run_id` 及备份的 `execution_id` 一致。

生产摄取始终采用严格模式。发现缺件、无效证据或目录内额外文件时，仅保留用于排障的摄取清单，不发布任何封套；请修正输入后用新输出目录重试。试点仍可按原有规则选择严格模式。 命令的 JSON 输出中，`diagnostics` 分别列出缺少的材料、无效的材料和额外输入；同批有多类问题时会一并列出。按提示修复后使用新输出目录重试。诊断不会回显额外文件名、文件内容或原始校验细节。

同一发布批次内重新摄取时，保留原目录，并为此次输出指定一个新目录。摄取命令的 JSON 输出包含目标、租户、发布批次、执行编号和 `manifest_hash`。保存本次输出中的摘要，随后给 `scripts.pilot_readiness` 和 `scripts.customer_pilot_preflight` 同时传入本次目录的 `--intake-manifest`、`--evidence-dir` 和 `--expected-intake-manifest-hash <本次输出中的 manifest_hash>`。自动化流程应为这两个命令启用 `--strict`，并在非零退出时停止交接。命令会重新计算清单摘要，摘要不一致会阻断检查。该参数锁定此次选择的清单，签名、封套、执行范围和有效期仍按原流程核验。

通过 Platform Quality 工作流联演时，选择文件交接可将本次摘要填入 `release_options.customer_intake_manifest_hash`，并同时填写 `customer_intake_manifest` 与 `customer_evidence_dir`。选择工件交接时，工作流从已核验的接收结果取得摘要，并在就绪检查和预检中使用该摘要。

客户 runner 可另外提交 `docs/evidence-templates/customer-execution-receipt-v1.json` 的脱敏实例。它记录真实执行引用和结果，不包含原始 payload、token 或密码；传入 assembly 的 `--customer-execution-receipt` 后，平台会按目标要求校验 OIDC/workspace_smoke/database/backup_restore 检查，并把回执 hash 纳入 bundle、custody 和 archive。平台不会替客户生成或修改回执。

回执中的 `deployment_identity` 是客户 runner 对本次实际执行版本的非敏感声明，必须包含 `image_digest`（`sha256:` 加 64 位小写十六进制）、`commit_sha` 和 `migration_head`。三个值会进入 `receipt_hash`，因此也被签名正文间接绑定。production 必须声明该对象，并且必须与 readiness、preflight 及备份恢复/运行时身份中的对应版本一致；pilot 可省略以兼容历史回执。已声明版本的试点回执和执行链在组包与下载对账时须与交付部署一致，包括仅由预检声明部署身份的情况。版本摘要只证明 artifact 之间的 hash/版本交叉一致，不等于平台已经替客户执行真实探针。

production 目标不是“可选提交”路径：组装 production bundle 时必须传入 customer execution receipt 或 execution chain；只有 intake envelope、CI readiness 或本地 preflight 不能替代客户 runner 回执。若只传 execution chain，production 仍需同时提供最新 receipt 以完成链上最新执行和 intake evidence hash 复核。

如果同一批次发生失败后重试、撤销或重新执行，客户 runner 应保留每次 receipt，并用 `scripts.customer_execution_chain` 生成 `customer-execution-chain-v1`。链中的 `attempt` 必须从 1 连续递增，旧尝试标记为 `superseded`，最新尝试通过 `supersedes_execution_id` 指向上一份；最新 receipt 必须是 `passed` 且未撤销。链只保存文件名、执行引用、状态和 SHA-256，不保存原始 payload。组装时同时传入：

`signatures_verified` 采用保守口径：只有提供受信目录且整个回执链校验通过时才为 `true`；其他校验失败也会使其为 `false`，应结合 `failures` 排查。该摘要不是签名本身，发布时仍须提供最新原始 receipt 重新核验，客户应独立确认目录及其哈希锚点。

execution chain 顶层和每个 attempt 都会保存同一份 `deployment_identity`；production 缺失、跨 attempt 漂移、最新 receipt 与链顶层不一致，或与 readiness/preflight 版本不一致，都会阻断 bundle。`execution_scope_hash` 也包含该版本摘要，避免复核人只绑定检查范围却漏掉实际部署版本。

```bash
../.venv/bin/python -m scripts.customer_execution_chain \
  --target pilot \
  --receipt-dir customer-execution-receipts \
  --release-batch-id "$RELEASE_BATCH_ID" \
  --tenant-id <tenant-id> \
  --output customer-execution-chain.json \
  --strict
```

将 `--customer-execution-chain customer-execution-chain.json` 传给 `customer_pilot_release`，并将同一文件以 `--archive-artifact customer-execution-chain=customer-execution-chain.json` 固定到 custody/archive。若同时传入最新 `--customer-execution-receipt`，bundle 会核对链的 `latest_receipt_hash`；链 hash 漂移、attempt 跳号、跨批次/租户或撤销最新执行都会阻断。

默认门禁不会被追加策略削弱：pilot 至少要求 `oidc`、`workspace_smoke`，production 至少要求 `oidc`、`workspace_smoke`、`database`、`backup_restore`。客户需要把对象存储 retention、运行时身份等纳入本次联演时，可在 chain 和 assembly 同时追加检查，例如 `--require-check object_storage --require-check runtime_identity`；策略会写入 chain/bundle 摘要，检查项缺失或两边策略不一致会阻断。
production chain 生成后会计算非敏感的 scope summary hash。独立复核回执和客户验收记录应绑定该 hash；它只证明各责任人看过同一组检查范围，不证明检查结果成功。若同时绑定 `customer_runner_summary_hash`，链顶层和每个 attempt entry 都必须绑定同一摘要，历史 attempt 漂移也会阻断；当策略使用受信签名目录时，每个 attempt entry 还必须声明已验证的 Ed25519 算法和安全 Key ID。pilot 旧回执可以不携带该字段，production 缺失或漂移会由 bundle/reconciliation 阻断。
当启用 `--require-intake-evidence-binding`（production bundle 默认启用）时，customer execution receipt/chain 中 `oidc`、`workspace_smoke` 与 `backup_restore` 的 `evidence_hash` 必须等于同一批次 intake manifest 中已接受 envelope 的 SHA-256。这样可以防止回执声称检查通过，却实际引用了另一份未摄取或跨租户证据；客户 runner 仍负责产生真实 envelope 和执行回执，平台只做 hash 交叉校验。
对象存储检查标记为 `passed` 时，客户 receipt 必须同时提交 retention mode/until、retention lock、下载审计和跨租户拒绝的脱敏引用及 SHA-256。`retention_until` 必须晚于执行时间和当前校验时间；这些字段是客户 runner 的证据索引，不是平台对对象存储锁定成功的模拟。

通过 GitHub Actions `Platform Quality` 手动 workflow 交付时，将 chain 文件放在 workflow 可读取的相对仓库路径，填写 `customer_execution_chain`；如需追加检查，在 `required_customer_checks` 中填写逗号分隔值。workflow 只负责传递、校验、封存和上传 hash-only chain，不会在客户环境执行 OIDC、数据库、备份或对象存储操作。

双租户联演开始前可生成准备模板（模板明确不可作为发布证据）：

```bash
../.venv/bin/python -m scripts.customer_rehearsal_fixture \
  --tenant-id tenant-a \
  --tenant-id tenant-b \
  --release-batch-id "$RELEASE_BATCH_ID" \
  --output rehearsal-fixture.json
```

模板中的两个 execution chain 都是 `blocked` 且没有 attempt；客户 runner 必须分别在两个租户生成真实 signed receipt，再按模板的顺序完成跨租户拒绝、scope 比对、独立复核和验收。`fixture_only=true` 或 `prohibited_for_release=true` 的文件不得传给 release gate。

两份真实 production chain 生成后，先使用统一验证器做双租户对账：

```bash
../.venv/bin/python -m scripts.verify_customer_rehearsal \
  --tenant-chain tenant-a=tenant-a/customer-execution-chain.json \
  --tenant-chain tenant-b=tenant-b/customer-execution-chain.json \
  --release-batch-id "$RELEASE_BATCH_ID" \
  --trusted-key-directory customer-evidence-signing-directory.json \
  --expected-trust-directory-hash "$TRUSTED_DIRECTORY_HASH" \
  --output customer-production-rehearsal-verification.json \
  --strict
```

该验证器要求两个不同租户、同一 release batch、production required checks、受信签名目录和全局唯一 execution id；输出只保留租户、attempt、chain/scope hash 和失败摘要。任一租户失败、跨租户拼接或检查范围不一致都会退出非零；它不会执行 OIDC、数据库或备份探针。

如果本次发布启用了 `--trust-directory`，客户应在受控 runner 对每份 receipt 进行签名：

```bash
../.venv/bin/python -m scripts.sign_customer_execution_receipt \
  --input customer-execution-receipt.json \
  --output customer-execution-receipt.signed.json \
  --signing-key-id <customer-key-id> \
  --strict
```

签名工具只封印已有 receipt，不执行任何外部探针；私钥通过环境变量 `EVIDENCE_ED25519_PRIVATE_KEY` 或客户 secret manager 注入。传入受信目录时，bundle 会拒绝缺少签名、签名正文漂移、目录哈希漂移、过期/未生效/撤销 key；链只有在提供最新 signed receipt 时才能被 bundle 复核为受信执行来源。

生产目标将强制 OIDC、workspace smoke 和 backup 三份证据均 accepted，并拒绝额外文件、敏感字段、错误 target 或非法 reference。失败时只保留可诊断的 manifest，不把原始 payload 复制进发布包。

### 3.2 生成 readiness 与 preflight

手工运行 Platform Quality 并勾选 `enforce_release_gate` 时，先严格检查所选目标的就绪报告和摄取结果。生产要求本批次摄取通过。试点启用客户环境预检、复核准备、发布包或归档验证时，同样要求摄取通过。仅运行试点门禁时，可用 `require_intake_manifest` 启用这个要求。严格检查失败时，仍可下载通过工件安全检查的报告。修复报告列出的阻断项后再重跑，客户环境预检在就绪任务通过后启动。

先按项目 README 生成 `pilot-readiness.json`，再在客户环境执行只读 preflight：

生产严格就绪检查、客户预检和发布包验证均需独立确认的受信目录 SHA-256。分别传入受信目录及 `--expected-trust-directory-hash`。组装发布包时会复核预检报告记录的目录摘要，目录变更后需要重跑预检。最终门禁收到目录及独立摘要时，也会与提供的发布包核对。

```bash
../.venv/bin/python -m scripts.customer_pilot_preflight \
  --target pilot \
  --evidence-dir customer-evidence-envelopes \
  --intake-manifest customer-evidence-envelopes/intake-manifest.json \
  --readiness-report pilot-readiness.json \
  --probe-database --probe-oidc \
  --strict \
  --output customer-pilot-preflight.json
```

预检先离线核对运行配置、证据摄取、就绪报告及部署身份。提供复核回执时也先验证回执。正式生产预检必须有通过验证的回执，准备独立复核阶段可先按其他前置条件启动探针。任何离线前置项失败或缺失时，已请求的在线探针会记录为 `not_run` 并列出需处理的检查项。显式指定发布批次时，就绪报告必须属于该批次。

如果 Platform Quality 的客户预检失败，从同一次运行下载 `customer-pilot-preflight` 工件查看失败项和未执行的探针。单独预检和复核准备也保留这份报告。只有生成的 JSON 通过工件安全检查后才会上传。

手工运行并启用门禁后，先看 GitHub Actions 运行的 Summary。「发布就绪检查」说明参数、客户接收或当前批次就绪是否阻断，以及就绪报告是否已上传。「客户发布门禁」说明门禁通过、未通过或未执行；独立复核准备成功时会明确提示尚未执行门禁。摘要只列实际上传成功的诊断工件，按同一次运行的 Artifacts 和对应步骤日志排查。技术门禁通过表示核验通过，部署仍由单独流程执行。

`--probe-database` 只执行 `SELECT 1`、`current_database()`、`current_schema()` 和配置期望的 Alembic `version_num`；若配置 `DATABASE_EXPECTED_ROLE`/`DATABASE_EXPECTED_TENANT_SETTING`，会额外只读核对 `current_user` 和 `current_setting('app.tenant_id', true)`。`--probe-oidc` 只读取 discovery metadata。该命令不迁移数据库、不登录、不恢复备份、不写业务数据。production 还必须配置 `DATABASE_EXPECTED_MIGRATION_HEAD`，使 live 数据库版本与备份 observation 的 migration head 可以分别核对。

预检按配置原文核对 discovery 返回的 `issuer` 和 `jwks_uri`，包括末尾斜杠。若发现不一致，请核对客户 IdP 的元数据及平台的 `OIDC_ISSUER`、`OIDC_JWKS_URL`。预检在连接前验证两个 HTTPS 地址的格式。

OIDC discovery、预检运行时身份探针和独立运行时身份证据采集限制响应体为 64 KiB，并拒绝声明长度未收齐或 HTTP 分块异常的响应；无长度声明的连接关闭式响应不能仅凭 EOF 证明未截断。连接使用 socket 超时，不保证整个网络请求的严格墙钟上限，客户应配置外层任务超时。通过元数据检查也不代表真实登录、令牌刷新或授权流程已验收。工作台及身份探针由 HTTP 客户端生成 Host，支持非默认端口和 IPv6；实际代理路由和证书仍须在客户环境验证。

数据库主机锚点比较有效配置：URL 中的 `host` 查询参数优先于 URL 主机；不一致在连接前阻断。预检不支持 `hostaddr`、service 或多主机路由，并拒绝继承 `PGHOSTADDR`、`PGSERVICE`、`PGSERVICEFILE`；URL 未提供主机时也拒绝使用环境中的 `PGHOST`。这些配置须由客户先移除或改为明确的单一主机。主机名匹配只是配置一致性，不证明 DNS、TLS、实际物理实例或租户隔离；这些仍需客户独立验证。
若客户受控 CI 已配置 `EVIDENCE_ED25519_PRIVATE_KEY` 与 `EVIDENCE_SIGNING_KEY_ID`，preflight 会自动生成签名报告。生产预检会在联网前核对签名配置及密钥在独立受信目录中的有效状态。缺失、格式无效或不受信时，报告的 `preflight_signing` 项会阻断，在线探针保持未执行。生产组包强制核验最终 preflight 的受信签名和独立批准回执；缺少任一项都会阻断。试点可用 `--require-signed-preflight`（GitHub Actions 中的 `require_signed_preflight=true`）启用强制签名校验。签名正文只绑定报告元数据和 `report_hash`，不包含私钥或探针响应正文。公钥目录和预期 hash 必须通过客户独立受控渠道确认，签名验证不证明签署人已获授权或探针确实在客户环境执行。

历史贷后事件排查可由具备 `audit:view` 且不含 `client` 角色的授权人员调用 `GET /api/v1/credit-facilities/risk-events/shared-alerts`，或使用贷后管理中的核查入口。接口按当前身份的租户筛选，列出被多条事件关联的预警 ID 和事件数，每页最多 100 组；`truncated=true` 时可将返回的 `next_cursor` 作为下次请求的 `after` 参数继续查询。各页是独立的实时查询，期间增删改可能造成遗漏或变化，完整复核须使用客户受控的一致性快照。结果是疑似异常，不证明碰撞原因；空结果也只反映当前数据库权限与租户可见范围，不证明全部历史数据无误。复核和修复须遵循客户审批、备份及变更流程，接口不会修改历史数据。

production preflight 同时要求 `DEPLOYMENT_EXPECTED_IMAGE_DIGEST`、`DEPLOYMENT_EXPECTED_COMMIT_SHA` 和 `DEPLOYMENT_EXPECTED_MIGRATION_HEAD`，并与 readiness 的 deployment identity 逐项比对；这些值应来自客户受控部署清单，不能从可变 image tag 推断。预检会核对已填写的数据库、备份迁移版本锚点与部署迁移版本是否一致。已配置部署提交时，摄取清单和证据封套必须使用同一提交。试点可省略备份版本锚点，此时用已声明的部署版本核验随附的备份证据。

组装 bundle 时会再次把 readiness、preflight、intake manifest 的 commit，以及备份恢复 observation 的 migration head 与 deployment identity 交叉核对；若提供运行时部署身份 observation，其镜像摘要、提交、迁移版本及封套来源提交都必须与交付部署一致，组包和对账分别核对。提供运行时观察的试点或生产发布，均须用受信目录核验观察签名、时效和探针结果，否则组包会阻断。 历史试点 readiness 没有部署身份时，复核交接和组包使用预检已声明的身份核对摄取材料。归档继承组包身份，有原始证据目录时对账会再次核验备份版本。 历史试点的 readiness 缺少部署身份时，发布门禁和独立后置签收继续沿用发布包及归档中声明的身份。签收记录声明了部署身份时，必须与该发布一致。production 缺少通过的 deployment identity 或任一版本漂移会阻断，即使各文件自身的 hash 都正确。

最终交付也使用同一 `deployment_identity` 合同：bundle 的 `artifacts.deployment_identity`、archive 顶层、custody 顶层、独立复核回执和客户验收记录都绑定 `image_digest`、`commit_sha`、`migration_head`，并将其纳入各自的 canonical hash。production 缺失、格式错误或跨文件版本漂移会阻断；旧 pilot 文件未声明该字段仍可核验历史 hash，已声明的不同版本不能拼接。归档继承发布包绑定的身份，独立复核回执从 readiness 的通过检查取得身份。保管清单声明了部署身份时，组包和下载对账都将其与交付部署比对，即使清单只列了部分试点工件。对账也核对随附预检声明的部署身份。

客户验收命令从 `--artifact readiness=...`、`bundle-verification=...` 或 `release-archive=...` 自动提取部署版本并比较所有声明。若只有无法投影版本的 artifact，可显式传入 `--deployment-identity <identity.json>`（仅包含上述三项非敏感值）；独立验证 `--verify` 时同一参数作为期望版本，最终 gate、reconciliation 和运营投影仍会与当前 readiness 比较。版本摘要表示交付文件描述同一部署，不证明 OIDC 登录、PostgreSQL、备份恢复或客户演练已发生。

若客户平台提供运行时观察地址，可在 preflight 环境设置 `RUNTIME_IDENTITY_URL` 并增加 `--probe-runtime-identity`。探针只允许 HTTPS、无凭据 URL，读取 `/api/v1/health/deployment-identity` 的 `deployment-runtime-identity-v1` JSON，并将 image digest、commit、migration head 与 `DEPLOYMENT_EXPECTED_*` 逐项核对。端点由 API 的 `RELEASE_IMAGE_DIGEST`、`RELEASE_COMMIT_SHA`、`RELEASE_MIGRATION_HEAD` 注入；任何缺失、非 ready、不可达或漂移都应保持 `blocked`，不会被解释为部署成功。

配置 `DATABASE_EXPECTED_NAME` 后，请在 `DATABASE_URL` 路径显式填写同名数据库。预检在连接前检查该名称，拒绝通过查询参数 `dbname` 或 `database` 覆盖。连接后继续通过 `current_database()` 核对实际数据库。

需要保留客户运行时观察证据时，使用 `scripts.runtime_identity_evidence` 生成 `deployment-runtime-observation-evidence-v1` envelope，再以 `--archive-artifact runtime-identity=<path>` 交给 release assembly。该证据当前是可选观察项，不会在没有客户 endpoint 时把生产 readiness 自动标记为 ready；实际客户演练后应由独立复核人确认其与部署清单、CI digest 和 live migration head 属于同一批次。

建议按两步执行：第一轮只捕获并保留 observation envelope；独立复核人读取该固定文件后生成带 `runtime_identity_observation_hash` 的 review receipt；第二轮再把同一 observation 文件和 receipt 交给 bundle/archive。preflight 不要求读取 runtime artifact，因此不会在 capture 之前误判；bundle 在明确提供 artifact 时会强制核对 receipt hash。

发布 workflow 会把 `RELEASE_BATCH_ID` 写入 readiness 和 preflight（默认值为 `run-<github-run-id>`；客户工件模式使用执行前分配的固定批次）。不能拼接不同批次的报告。下述两阶段交接保留同一固定 readiness/intake，复核后生成同批的最终 preflight，不重跑整条 CI 来刷新其中一份报告；材料过期或实际版本变化时重新执行整批 evidence 并复核。

启用 bundle/archive 门禁的 workflow 会单独上传 preflight 报告；如果本次输入了 intake manifest 或 trusted signing directory，也会以独立 artifact 保留。交付人下载后应先检查 trust directory hash，再验证 preflight 签名和 bundle/reconciliation；公钥目录可以分发，私钥和客户探针响应不得进入上传包。

### 3.2.1 先准备复核材料，再继续发布

生产 preflight 原本必须先收到独立复核回执，而复核人需要查看这一轮刚生成的探针/运行时材料。不要为了提供旧回执而重跑整条 Platform Quality：新的 readiness 时间和 hash 会改变被复核对象。使用以下两阶段交接，始终保留固定 readiness。

第一阶段，在手工发布表单设置 `enforce_release_gate=true`（用于启动客户环境 job）、数据库探针及所需检查；`release_options` 中增加 `"prepare_customer_review": true`，并配置 `"preflight_probe_oidc": true`。需要观察运行时身份时，另设 `"capture_runtime_identity_evidence": true`。此模式不能同时提供 `release_review_receipt`；必须设置租户、签名私钥/key ID、受控公钥目录及独立 hash，其他客户证据配置与3.0.1相同。

预检先核验摄取清单。清单声明执行编号时，预检自动继承该编号，显式提供的 `--execution-id` 须与清单一致。独立复核交接、发布包组装和归档对账会核对预检报告记录的执行编号和清单哈希。若缺少编号或观测到的是其他清单，需要基于当前材料重跑预检。

preflight 会实际运行所请求探针，保留每个检查的原结果。只有独立复核是唯一未执行的必需项时，`--prepare-review --strict` 才成功退出；报告仍为 `status=incomplete`、`purpose=review_preparation`、`release_authorized=false`。缺配置、探针未执行/失败、readiness/intake 无效、租户/版本漂移均阻断，不能用该模式跳过其他检查。 冻结复核包时会独立检查必需项：即使预检已签名，把数据库或 OIDC 探针标记为可选也不会放行；已尝试但失败的可选检查同样阻断。工作流显示为 `Prepare Customer Review (No Release)`，准备成功只表示材料可交给复核人；本轮不执行最终 bundle/archive 组装、对账或发布门禁。

成功后下载 `customer-review-handoff` artifact，包含原字节的 `pilot-readiness.json`、`preflight-for-review.json`、`evidence/`、公钥目录便利副本及已提供的执行回执/链、运行时观察等材料。工作流选定的 `supplier-risk-agent-demo/customer-review-handoff` 目录只是上传根，ZIP 内必须直接从 `handoff-manifest.json`、固定根文件或 `evidence/` 开始，不得保留 `customer-review-handoff/` 前缀；可选 artifact 的 kind 到 basename 必须一一对应，新增或改名不能复用已有文件名，否则 handoff 在读写前阻断。`handoff-manifest.json` 固定文件 SHA-256，不保存业务响应、凭据或机器路径；可选交付合同仍由后续 assembly/gate 检查，`delivery_contracts_verified=false`。来源 job 输出的 `handoff_hash` 应通过受控 CI 日志/变更单独立保存，不能只从同一个下载包读取后自证。材料不提交进源码仓库。

下载后先在具备项目运行环境的受控终端核验。预期租户、批次、commit、公钥目录 hash 和 handoff hash 均来自发布侧独立批准记录；分发包里的公钥目录不能自动成为信任根：

```bash
../.venv/bin/python -m scripts.customer_review_handoff \
  --verify --handoff-dir customer-review-handoff \
  --expected-handoff-hash <independently-recorded-handoff-hash> \
  --target production --tenant-id <tenant-id> \
  --release-batch-id <original-batch-id> \
  --expected-commit-sha <original-40-character-commit> \
  --trust-directory <independently-controlled-public-directory.json> \
  --expected-trust-directory-hash <independent-directory-hash>
```

工作流冻结复核包时，会用就绪检查和预检所用的摄取清单摘要再次核对。复核人也可从独立交接记录取得这份摘要，下载后在上述命令中加上 `--expected-intake-manifest-hash <manifest_hash>`。摘要不一致会阻断复核。

该命令同时重新验证当前时效、受信 preflight 签名、readiness 状态和 intake 的受信封套，拒绝更换文件、重算包内 hash、额外文件/目录或符号链接。输出 `verified_for_review` 仍不是发布批准。不要把复核回执或最终报告写入此冻结目录；使用外部的新文件保存，后续仍能重复核验原包。

冻结包包含 `runner-summary.json` 时，复核人生成回执需用 `--customer-runner-summary` 指向这份原文件。自动续办在启动客户环境探针前核对回执中的摘要哈希。回执漏绑、哈希不一致或声明了包内不存在的摘要时，续办返回 `resume_review_artifact_binding_invalid`。

复核交接清单与 `--verify` 输出按 OIDC、备份恢复分别显示 `adapter_config_review`：`matched_independent_expectation` 表示配置摘要与本批次固定的独立期望值一致；`source_reported_only` 表示只收到来源摘要；`not_provided` 表示没有配置摘要（例如旧工件或未使用内置配置的自定义适配器）。工作流只有在固定工件重新接收成功后才把期望值交给交接步骤。准备交接和下载复验都会重算状态；清单与配置状态通过独立取得的 `handoff_hash` 一起固定。早期交接包若没有这个字段，只能视为未记录配置核对状态。摘要核对不代替对真实登录、备份恢复或最终发布条件的复核。

第二阶段，由独立复核人按3.3对包内这一份 readiness、已固定 runtime observation、执行回执/链、联演验证、SLA policy 及客户验收材料作出真实决定，并绑定实际提供的对应 hash。不能自动生成批准理由；缺失材料应继续补齐或拒绝。复核回执保存为目录外的 `independent-review.json`。然后在能访问客户环境的受控 runner/终端重跑正常 preflight：

```bash
../.venv/bin/python -m scripts.customer_pilot_preflight \
  --target production \
  --readiness-report customer-review-handoff/pilot-readiness.json \
  --evidence-dir customer-review-handoff/evidence \
  --intake-manifest customer-review-handoff/evidence/intake-manifest.json \
  --trust-directory <independently-controlled-public-directory.json> \
  --expected-trust-directory-hash <independent-directory-hash> \
  --review-receipt independent-review.json \
  --expected-tenant-id <tenant-id> --release-batch-id <original-batch-id> \
  --probe-database --probe-oidc --strict \
  --output final-preflight.json
```

保持原客户配置、版本期望和签名环境；如需运行时身份探针，增加原 `--probe-runtime-identity`。这是重新执行实际只读检查，不是把准备报告中的 pending 改为 passed；生产配置或版本变化、材料过期、回执拒绝/不匹配都会失败。不得刷新冻结报告的时间或重算 hash 来续期；超过时效需重新执行整批证据并重新复核。

最后按3.4和后续下载对账/最终 gate，使用冻结的 readiness/intake、目录外新生成的 `final-preflight.json`、独立复核及实际交付文件组装发布包。需要 custody 时按最终实际文件重建保管清单，不能把绑定准备版 preflight 的旧清单用于最终版。production 的真实 execution receipt、双租户联演、SLA、版本及客户验收要求全部保持；准备成功不会替代这些合同。自动 CI 续办入口见下一节；这里的本地 CLI 路径仍可使用。

### 3.2.2 独立复核回传后的 CI 续办

`Customer Release Resume` 是单独的手工工作流，不重新运行 Platform Quality，不刷新 readiness，不执行部署。它接收两份固定工件：原 Platform Quality 的 `customer-review-handoff`，以及独立受控复核工作流上传的 `customer-release-review`。两者均须来自同仓库 GitHub.com、成功完成的 workflow_dispatch、同一40位 commit 和原发布批次；workflow ID 必须不同，且分别由 repository variables `CUSTOMER_HANDOFF_WORKFLOW_ID` / `CUSTOMER_REVIEW_WORKFLOW_ID` 独立批准。工件请求沿用 `customer-artifact-request-v1`，固定 run ID、attempt、artifact ID/name、原 ZIP SHA-256 和批次。未知文件、过期、fork、换版本、重算包内 hash 等均阻断。 续办还核对两份经验证的 GitHub 工件创建时间：冻结预检须在交接工件创建秒结束前生成，回执的复核时间须落在交接工件创建秒至复核工件创建秒之间。若回执绑定包内新提交的客户验收记录，验收时间不得晚于回执。时间顺序不符会在连接真实依赖前阻断；请校对时钟并按顺序重新冻结、复核或上传。

启用前由仓库管理员配置 `customer-release` environment 的 required reviewers 和受保护分支/标签限制；仅声明 environment 名不会自动建立这些保护。`CUSTOMER_RELEASE_RUNNER` 可指定能访问客户 PostgreSQL/OIDC/HTTPS runtime 的 runner label，默认 ubuntu-latest 通常无法访问客户私网。沿用原工作流的 `PILOT_*` 配置、数据库 secret 及证据签名配置；续办始终重新执行数据库、OIDC metadata 和 runtime identity 三个只读探针，不安装或执行下载包中的代码。启用这些外部配置、上传复核工件和运行真实网络检查仍需客户/运维实际完成，本地测试不会配置它们。

独立复核人先按3.2.1核验冻结包，真实检查材料并作出决定。使用3.3命令生成回执时额外指定 `--handoff-hash <独立确认的原 handoff hash>` 和 `--intake-manifest <冻结包的 evidence/intake-manifest.json>`；继续绑定实际提供的 runtime、执行回执/链、联演、SLA、客户验收等。输出文件须命名为 `release-review.json`。该字段纳入原回执 hash；续办拒绝只绑定 readiness、未声明当前 handoff 的旧回执，普通本地复核合同仍兼容不含此字段的旧记录。

复核方在独立批准工作流中以 `actions/upload-artifact@v4` 上传名为 `customer-release-review` 的工件，ZIP 根目录仅允许 `release-review.json`、可选 `customer-pilot-acceptance.json` 和 `release-event-log.json`，也不能保留复核工作流选定目录前缀。续办工作流的输出目录 `supplier-risk-agent-demo/customer-release-resume/` 同样只是上传根；平台使用同一固定解包器拒绝前缀、重命名、额外目录、重复条目和符号链接。回执不是新建的数字签名身份机制；其可信来源依赖受保护复核工作流、独立权限和固定工件 digest，不应把 hash 当作真实复核人身份的密码学证明。这里不提供自动批准步骤。

后到的客户验收记录须经客户真实确认，绑定冻结 readiness 的 canonical SHA-256（`artifact_hashes` 只包含 `readiness`），并由回执绑定该验收文件的 canonical hash；不得声称已验收续办后才生成的 bundle/archive。已在原 handoff 中的验收不得被新包覆盖。客户要求验收最终 bundle 或最终 preflight 的场景，应在最终材料生成后按现有交付 CLI 完成单独复核/保管，不把准备阶段的审批解释为最终材料批准。附带的 custody 仍按原合同核验，绑定准备版 preflight 的旧清单会阻断，续办不会自动重建或忽略它。

在 Actions 中选择指向原 commit 的受保护分支/标签，填写9项输入：`target`、`tenant_id`、`release_batch_id`、`handoff_request`、独立 `handoff_hash`、`review_request`、仓库相对 `trust_directory`、独立 `trust_hash`、预分配 `release_id`。不要从下载包自取 hash 作为信任锚；release ID 必须与客户验收和事件记录一致。回传材料验证成功后，流程依次执行：正常签名 preflight → 原 assembly/bundle/archive → 完整对账 → 原最终 gate。保留原 runtime observation 供已批准回执绑定，同时重新调用实际 runtime 探针；如有冻结 runtime 文件，还会重验其签名、时效、租户、批次和版本。

输出 `customer-release-resume` artifact 仅在全部输入和诊断通过既有敏感字段/绝对路径检查后上传；门禁失败也可保留安全的诊断。`resume-summary.json.stage` 指出 preflight、assembly、reconciliation 或 release_gate，`release_ready=true` 只表示技术门禁通过，`release_authorized=false` / `deployment_performed=false` 保持明确。production 缺少执行证明或 accepted 客户验收仍失败。超过材料时效须重新执行和复核整批证据，不能重封 hash 续期。若要本地调用同一入口，可设置上述输入对应的 `RESUME_*` 环境变量、两个批准 workflow ID、GITHUB_REPOSITORY/GITHUB_SHA/GITHUB_TOKEN，再运行：

```bash
../.venv/bin/python -m scripts.resume_customer_release \
  --output-dir customer-release-resume \
  --trust-directory <independently-controlled-public-directory.json> \
  --diagnostic-output customer-release-resume-diagnostic.json
```

此入口会从 GitHub 下载工件并执行实际探针；不要把本地合成测试的通过当作执行过上述命令或真实客户验收。

续办失败时可下载 `customer-release-resume-diagnostic`。摘要给出失败阶段、固定原因码和补正提示。即使错误发生在冻结包接收期间，或完整材料无法通过上传检查，续办仍会尝试生成该摘要。命令退出状态保持失败。若诊断文件路径已被占用，查看本次工作流日志中的提示。

每份固定工件请求均须使用 UTF-8 JSON，最多 4 KiB，不得含重复字段。该限制同样适用于续办的交接和复核请求、独立签收请求，以及最终复验的续办和签收请求。若遇到 `request_duplicate_fields`、`request_too_large` 或 `request_json_invalid`，请从对应来源重新取得原始请求，不要手工合并或截断。以上错误在访问 GitHub 前即阻断。

受信签名目录、签收记录和双来源复验摘要均拒绝重复字段，包括转义后相同的字段名。即使独立摘要匹配，运营台也会阻断冲突材料。若签收接收返回 `final_signoff_trust_directory_invalid`，请先向目录签发方核对原件、密钥状态和独立摘要，再重试接收。目录检查发生在查询工件之前。

轮换签名密钥时，请按公钥指纹核对全部编号。同一目录中，同一指纹同时标记为已撤销和启用或退役中，会导致整份目录被拒绝。请签发方核实撤销记录，使用独立的新密钥完成轮换，重新出具目录并独立确认摘要。

OIDC、备份恢复和工作区证据的每层 JSON 对象都必须使用唯一字段名。即使两次填写的值相同，原始摄取和封套复核也会拒绝重复字段。请保留原件，核对适配器的输出和实际执行记录，修复生成逻辑后按批准流程重新出具证据，不要直接删改封套。

客户验收决定、复核回执、对账报告和最终签收封套也须满足字段唯一性。即使 ZIP 摘要与请求一致，签收记录或封套内出现重复的 `decision` 也会阻断接收和最终门禁。请保留冲突原件，由原签收方核对决定并重新出具签收材料。

接收来源失败时，诊断报告的 `handoff_source` 指冻结交接工件，`review_source` 指独立复核工件。Job Summary 也显示具体来源。若原因是 `run_not_successful`，用 `source_run_state` 区分等待原尝试、换用后续成功尝试的新请求、或先核对 GitHub Actions 状态；若运行或尝试不符，重新取得对应尝试的固定请求。这两类阻断均不查询或下载失败来源的工件，也不启动依赖探针或生成续办包。

续办保留签名执行回执/链 `required_checks` 中声明的追加检查，并与 pilot/production 默认最低项合并；不会丢弃已固定的运行时或对象存储要求。若原发布另有未写入固定材料的人工策略，须先将其纳入受控执行 scope 并重新复核，或使用原受控交付流程，不能假定新入口已恢复未留存的策略。

### Artifact custody

两轮流程完成后，交付人应使用 `scripts.customer_artifact_custody` 固定实际收到的 readiness、preflight、runtime observation 和 review receipt 文件 hash。manifest 只保留 kind、文件名、hash、批次、接收人、时间及部署版本摘要，不保留原始 payload 或机器路径。将它作为 `--custody-manifest` 传给 assembly；bundle 会重新读取当前文件进行 hash 和部署版本比对。所声明文件缺失或替换、批次/版本漂移或 manifest 过期都会保持 `blocked`。生产清单必须能从实际交付文件提取有效身份，不能只登记不含版本的任意文件来生成生产清单。

custody 仍是可选交付合同：production 一旦提供，bundle 和下载对账会启用**完整集合**校验，清单必须与当前发布输入的 kind 集合完全一致。必列 `readiness`、最终 `preflight`、`intake-manifest`；若实际提供，还须逐项列出 `runtime-identity`、`review-receipt`、`release-event-log`、`customer-execution-receipt`、`customer-execution-chain`、`customer-runner-summary`、`customer-rehearsal-verification` 和 `customer-acceptance-sla-policy`。清单漏列当前输入，或声明当前流程未提供的 kind，均阻断；每项仍重新计算内容 hash、批次及可投影的部署身份，并要求清单 `filename` 与当前 kind 对应路径的 basename 完全相等，防止同一 hash 被错误文件名或错文件替代。对账须传入与 bundle 相同的这些输入，bundle 已声明却漏传的文件也会独立阻断。`bundle-verification`、`archive` 和 custody 自身不放入此集合，避免自引用；受信目录与客户验收记录按各自合同另行核验。pilot/直接诊断仍可使用部分清单，但不能把它描述为完整 production custody。

完整清单必须在最终 preflight、独立复核等文件实际确定后生成；原 handoff 中只包含准备阶段材料时，不能预先声明尚未生成的最终文件。自动 resume 不会代客户生成或修改 custody；如果客户要求保管最终 bundle/archive，应在最终文件生成后另行完成受控交付及复核。custody hash 只证明声明的文件内容一致，不证明接收人身份、客户批准或真实依赖检查已经发生。

下载对账若包含 runtime observation，必须增加 `--runtime-identity-observation <原 runtime-identity-observation.json>`；对账会复核其受信签名、时效、版本、租户、批次及 bundle/archive/review hash。bundle 或归档已声明 runtime 时漏传该文件会阻断。上述要求也适用于普通交付 CLI，不能仅在归档登记文件名而不交付实际文件。

### 3.3 生成复核回执

独立复核人应在同一 UTC 批次检查 readiness、preflight 和 intake manifest，再生成 review receipt。复核人 ID 不得与 evidence signing key ID 相同。报告变化、过期或重新摄取后必须重新复核。

如果本次 bundle 提供 `customer-execution-receipt` 或 `customer-execution-chain`，复核人还必须在 review receipt 中绑定对应文件的 canonical SHA-256。可使用：

```bash
../.venv/bin/python -m scripts.release_review_receipt \
  --report pilot-readiness.json \
  --target pilot \
  --reviewer-id auditor-17 \
  --reviewer-role auditor \
  --decision approved \
  --rationale "已复核 readiness、客户执行回执及批次绑定。" \
  --independent \
  --customer-execution-receipt customer-execution-receipt.signed.json \
  --customer-execution-chain customer-execution-chain.json \
  --customer-execution-scope-hash <execution-scope-summary-sha256> \
  --customer-acceptance-sla-policy customer-acceptance-sla-policy.json \
  --customer-acceptance customer-pilot-acceptance.json \
  --release-event-log release-event-log.json \
  --output release-review.json
```

bundle/reconciliation/gate 在提供 customer execution artifact、客户验收记录或 release event log 且要求独立复核时，会拒绝 review receipt 缺少绑定或 hash 漂移；没有这些 artifact 的旧 readiness-only review receipt 保持兼容。若模型治理 API 返回 `reason_code=model_governance_unavailable`，应在同一事件日志中先记录 `model_governance_uncertain`，待操作人刷新当前变更/签发状态并核对审计后，再记录同一 `change_ticket_ref` 的 `model_governance_reconciled`，并在 `resolution_ref` 中只放客户控制的审计/状态引用。没有对应核对事件的日志不能进入通过 bundle，也不能依靠重新提交或删除失败记录消除不确定性。
production 双租户联演还应增加 `--customer-rehearsal-verification customer-production-rehearsal-verification.json`，将验证报告 hash 写入 review receipt。

如果 readiness 含 `release_batch_id`，回执生成器会自动继承该值并把它纳入 `receipt_hash`；验证时会拒绝回执缺失、格式错误或批次漂移。不要在没有 readiness 批次时手工给回执添加批次，也不要只重算回执顶层 hash。

### 3.4 组装发布包

```bash
../.venv/bin/python -m scripts.customer_pilot_release \
  --target pilot \
  --readiness-report pilot-readiness.json \
  --preflight-report customer-pilot-preflight.json \
  --evidence-dir customer-evidence-envelopes \
  --intake-manifest customer-evidence-envelopes/intake-manifest.json \
  --bundle-output release-bundle-verification.json \
  --archive-output release-archive-manifest.json \
  --release-id pilot-<yyyymmdd>-<sequence> \
  --review-receipt release-review.json \
  --customer-execution-receipt customer-execution-receipt.json \
  --customer-execution-chain customer-execution-chain.json \
  --customer-acceptance-sla-policy customer-acceptance-sla-policy.json \
  --archive-artifact preflight=customer-pilot-preflight.json \
  --archive-artifact intake-manifest=customer-evidence-envelopes/intake-manifest.json \
  --archive-artifact customer-execution-chain=customer-execution-chain.json \
  --strict
```

该命令只组装已有 artifact。bundle 被阻断时不会生成 `status=ready` 的 archive；已有输出拒绝覆盖。生成结果只包含状态、失败摘要和 hash，不包含客户 payload、凭据或本地路径。
production 双租户联演组装时增加 `--customer-rehearsal-verification customer-production-rehearsal-verification.json`；assembly 会自动将该文件登记到 archive，并要求 review receipt 绑定当前 hash。

production archive 还会闭合 bundle 的文件型 hash 声明：bundle 中存在的 `preflight`、`intake-manifest`、受信目录、复核回执、运行时观察、execution receipt/chain、runner 摘要、联演、SLA 和 custody（如声明）都必须有对应 archive entry。production 组装入口会把已传入的同一文件自动登记；缺少对应输入或只在 bundle 中声明而未登记时保持 `blocked`。客户验收记录可作为独立的额外 archive artifact，但不能替代 bundle 已声明的文件；pilot/诊断仍可显式使用部分 archive。

### 交付后证据对账

独立复核前冻结的 preflight 如已填写执行编号，该编号必须与 intake manifest 一致。续办会从冻结清单继承该编号，再次生成签名 preflight。最终交付复验会比对当前对账结果与原报告中的发布范围、执行编号和工件哈希。两次对账可以在不同时间运行。

从固定的 GitHub 客户工件接收证据时，工作流把验过的执行编号传给 preflight。有 runner 摘要时，工作流把原文件带入复核包、发布包和对账。直接组装路径会在工件安全检查通过后单独上传 `customer-runner-summary`，供下载复验。对账读取单独下载的原始 PostgreSQL 工件，客户摄取目录仍按 intake 清单保存。

客户受控 CI 下载最终文件后，交付人应再次运行 `scripts.reconcile_release_evidence`，把当前文件与 bundle/archive/custody/review receipt 逐项对账。该步骤会重新计算文件 hash，检查 release batch、tenant、target、archive entry filename/content hash 和 filename 唯一性，以及 bundle 对客户 execution receipt/chain 的声明；漏传、替换、重命名、同 basename 冲突或跨批次拼接会输出 `blocked`。

生产对账需要提供独立确认的受信目录 SHA-256，并用它核对实际目录、发布包和原始预检报告。最终签收复验会重新执行这项对账。

组包和对账会重新核验最终预检的逐项记录。仅含 `ready` 摘要、缺少必需检查、误用复核准备报告或有已执行检查失败的工件，都不能作为最终预检；应在受控环境重新执行并提交完整报告。 运营监控会显示「最终预检」阻断及修复指引；签名状态单独显示，签名有效仍不代表检查通过。 即使发布批次未变，重新生成就绪报告后也必须以该报告重新执行最终预检；运营监控按当前报告内容核对绑定。 生产发布链路还要求当前生产门禁通过；如果试点和预检均通过但生产门禁阻断，应先处理生产待补项。 生产运营监控必须挂载受信签名目录并配置独立确认的 SHA-256；更换目录后，应使用新目录重新运行最终预检，旧报告不能沿用。

生产最终预检会在签名报告中记录已核对的独立复核回执摘要。组包和对账必须使用同一份回执，最终门禁会再与发布包的摘要比较。若独立复核回执更新，或旧生产预检未记录回执摘要，应使用实际回执重新执行最终预检，再组包和对账。

artifact kind 的公共命名以 archive 为准：custody 在 archive/客户验收中使用 `custody-manifest`，对账内部可接受历史 `custody` 别名并归一化；`release-archive` 只用于客户验收记录绑定 archive 本身，不能与 archive entry 的 kind 混用。验收记录若绑定 archive 中的额外文件 entry，对 gate/reconciliation 必须使用该 entry 的 canonical kind 和 content hash，未知或未提供的 kind 仍会阻断。

```bash
../.venv/bin/python -m scripts.reconcile_release_evidence \
  --target production \
  --bundle-verification release-bundle-verification.json \
  --readiness-report pilot-readiness.json \
  --preflight-report customer-pilot-preflight.json \
  --intake-manifest customer-evidence-envelopes/intake-manifest.json \
  --evidence-dir customer-evidence-envelopes \
  --customer-runner-summary runner-summary.json \
  --trust-directory customer-evidence-signing-directory.json \
  --expected-trust-directory-hash "$TRUSTED_DIRECTORY_HASH" \
  --archive-manifest release-archive-manifest.json \
  --custody-manifest customer-artifact-custody.json \
  --customer-execution-receipt customer-execution-receipt.json \
  --customer-execution-chain customer-execution-chain.json \
  --customer-rehearsal-verification customer-production-rehearsal-verification.json \
  --customer-acceptance-sla-policy customer-acceptance-sla-policy.json \
  --release-event-log release-event-log.json \
  --require-signed-preflight \
  --output release-evidence-reconciliation.json \
  --strict
```

手工组装和下载后对账会沿用预检报告中的 `evidence_max_age_hours`；命令行可以收紧，不能放宽。发布包记录组装时实际采用的时限，并纳入 `verification_hash`。对账和提供发布包的最终门禁会继续沿用该上限，并在各自报告中记录实际采用的时限。旧报告未声明时限时，沿用其他已声明上限及当前命令的配置。

下载后对账会按本次核验时间及 `--max-age-hours` 重新检查就绪报告和必需证据，不能只看文件摘要或组装时的通过状态。若出现 `readiness: <证据键>: evidence_expired`，即使归档本身仍在有效期内，也须补采该项证据并重新生成发布材料。生产或使用受信签名目录的试点还必须保留原始证据时间。

对账会复用 preflight、客户 execution receipt/chain、事件日志和独立复核的验证器，并核对 intake manifest 的 `manifest_hash` 和 trust directory 的 `directory_hash`。当 bundle 声明 runner 摘要时，传入同一份 `runner-summary.json` 及其 intake manifest。发布包保留经核验的摄取清单执行编号，归档和对账均自动继承，即使未附 runner 摘要。随包提供 custody 时，生成该清单需要通过 `--execution-id` 传入同一编号。 受控流水线会将已接收的编号传入对账和使用发布包的最终门禁。手工执行最终门禁时，也可使用 `--execution-id` 与独立记录核对，且须同时提供 `--bundle-verification`。对账也可通过 `--execution-id` 指定受控交付记录中的期望值，并核对摘要的执行编号、配置哈希、摄取清单和已完成的适配器集合。`--require-signed-preflight` 应与本次 bundle 的生产策略保持一致。生产验收仍需客户 OIDC、数据库/RLS、备份恢复、对象存储 retention、运行时身份和独立审批证据。

客户联演完成后，责任人可生成 `customer-pilot-acceptance-v1` 验收记录，固定实际已复核且可对账文件的 SHA-256、租户、批次、操作人和独立批准人。同一份准备阶段验收记录不应同时作为复核回执的输入又声称覆盖由该回执生成的最终 bundle/archive：这会产生循环依赖。最终包可使用下述独立后置签收；现有默认 production 门禁只校验准备验收声明的文件，需显式要求后置签收才会额外验证。失败、重试、撤销和回滚只记录事件类型、时间、责任人和短说明，不复制客户 payload、token、数据库输出或对象存储路径；事件时间必须带时区、按时间顺序排列且不得晚于 `accepted_at`。以下命令展示读取已存在文件的形式，实际选择必须符合本次签收时序：

```bash
../.venv/bin/python -m scripts.customer_pilot_acceptance \
  --target production \
  --release-id release-<yyyymmdd>-<sequence> \
  --release-batch-id "$RELEASE_BATCH_ID" \
  --tenant-id <tenant-id> \
  --decision accepted \
  --operator-id customer-runner \
  --approver-id customer-auditor \
  --rationale "已复核真实客户依赖、下载后对账和失败处置记录。" \
  --artifact bundle-verification=release-bundle-verification.json \
  --artifact release-archive=release-archive-manifest.json \
  --artifact customer-rehearsal-verification=customer-production-rehearsal-verification.json \
  --customer-execution-scope-hash <execution-scope-summary-sha256> \
  --customer-acceptance-sla-policy customer-acceptance-sla-policy.json \
  --event retry,2026-10-06T10:30:00Z,customer-runner,"第一次探针超时后重试。" \
  --output customer-pilot-acceptance.json
```

客户批准验收时效后，由治理系统或责任人填写 `customer-acceptance-sla-policy-v1` 的租户、目标、提交/整改时限、审批引用、生效区间和批准人，再执行以下校验封存。该命令只计算 canonical hash，不改变 `status`，因此 `draft` 模板仍会失败，不能把本地封存当作客户批准：

```bash
../.venv/bin/python -m scripts.customer_acceptance_sla_policy \
  --input customer-approved-sla-policy.json \
  --output customer-acceptance-sla-policy.json \
  --target production \
  --tenant-id <tenant-id>
```

将同一 policy 传给 review receipt、release assembly、customer acceptance、reconciliation 和最终 gate。提交时限以 release archive 的 `generated_at` 为唯一门禁起点；整改时限以 conditional/rejected 验收记录的 `accepted_at` 为起点。运营环境通过 `PILOT_CUSTOMER_ACCEPTANCE_SLA_POLICY_PATH` 挂载该文件，只展示安全摘要。旧 hours 环境变量仅作兼容，若与 policy 不一致会按策略漂移阻断；平台不内置 SLA 数值。

将该文件作为 `--customer-acceptance` 传给 `scripts.reconcile_release_evidence`。`--acknowledge-failure-code` 只用于 conditional/rejected 记录声明客户已知悉并处置的发布链失败码，例如 `event_duplicate` 或 `event_lifecycle_invalid`；不能把失败 evidence 升级成通过。production 对账会要求 `decision=accepted`，并校验记录中的 target、tenant、release batch、release id 及其声明的 artifact hash 与当前下载文件一致；最终 gate、对账和 resume 还会拒绝验收记录中当前流程没有提供和核对的额外 artifact 声明；验收记录只能固定客户真实演练的最终责任和处置结论。

运营监控的客户接入清单及导出按依赖验收、独立复核、最终交付排序。页面的报告检查只代表挂载材料的校验结果。需要后置签收的交付，在续办、归档和对账完成后按以下流程复验；准备验收记录和独立复核回执不能替代最终签收。

### 最终包后置签收

在最终 archive 生成、完整对账通过且客户实际复核后，使用受控渠道创建另一份验收记录（不要放回已冻结的 archive 或用它替换准备验收），`--artifact` 必须且只能包含 `readiness`、`bundle-verification`、`release-archive`、`reconciliation` 四项，分别指向当前文件。使用 `scripts.customer_pilot_acceptance` 创建时沿用本批次、租户、release ID、部署身份及真实操作人和独立批准人。再执行：

```bash
../.venv/bin/python -m scripts.customer_pilot_acceptance \
  --target production --release-id <release-id> --release-batch-id <batch-id> --tenant-id <tenant-id> \
  --decision accepted --operator-id <operator-id> --approver-id <independent-approver-id> \
  --rationale '<customer-review-rationale>' \
  --artifact readiness=pilot-readiness.json --artifact bundle-verification=release-bundle-verification.json \
  --artifact release-archive=release-archive-manifest.json --artifact reconciliation=release-evidence-reconciliation.json \
  --output final-customer-acceptance.json
```

此命令只封存输入，不确认责任人身份或替客户批准。签收后执行：

```bash
../.venv/bin/python -m scripts.final_release_acceptance \
  --target production --tenant-id <tenant-id> \
  --readiness pilot-readiness.json --bundle release-bundle-verification.json \
  --archive release-archive-manifest.json --reconciliation release-evidence-reconciliation.json \
  --acceptance final-customer-acceptance.json
```

若已从独立来源确认客户执行编号，可在签收校验或最终门禁命令中使用 `--execution-id`。自动交付复验从已核验的冻结摄取清单读取该编号，并再次核对对账报告、发布包和归档。摄取清单、发布包和归档中的执行编号须同时一致，归档不能用命令行参数替旧发布包补写编号。若从独立记录传入期望编号，发布包必须已绑定同一编号。全链均未声明编号的历史材料仍按既有合同复验，不据此确认当前执行。对记录逐项封套绑定的新生产报告，独立签收也要求就绪报告确认摄取执行，并要求发布包明确记录摄取执行编号；即使 Runner 编号相同，也不能代替摄取绑定。对账报告与归档在编号有无及取值上也必须一致。

如客户规定更短的证据有效期，在独立签收和正式门禁均传入同一个 `--max-age-hours`（1 至 168 小时，默认 168 小时）。独立后置签收会比较该配置与就绪报告、发布包、原始对账记录的时限，采用其中最短值，并在核验时重新检查原始就绪证据。即使发布包和签收记录本身仍有效，只要必需证据已过期，签收核验也会阻断。独立签收命令和运营看板显示实际采用的时限。正式门禁和最终交付复验摘要通过 `final_acceptance_evidence_max_age_hours` 单列该时限；常规门禁或工作流采用的时限可能更长。重新对账不会让旧材料重新生效。

最终交付复验通过后，如冻结交接记录了 `restore_verification_elapsed_ms`，复验结果和工作流摘要会列出该值。它来自重新核验的冻结交接与本批签名备份封套，续办摘要中的值不作为来源。旧交接没有记录时，摘要显示未记录。该观测只衡量备份恢复核验步骤，不判断服务恢复时间、数据损失或发布资格。

也可在现有 `pilot_release_gate` 命令中追加 `--require-final-acceptance --final-acceptance final-customer-acceptance.json --reconciliation-report release-evidence-reconciliation.json`，并提供同一 bundle/archive 和 `--tenant-id`。校验绑定四份文件、发布范围、accepted 状态，并要求发布归档生成不晚于原始对账、原始对账不晚于验收；不会重新执行对账中的客户探针。

门禁 JSON 用 `final_acceptance_check` 区分 `not_requested`（未核验）、`blocked`、`binding_verified`（仅核对材料绑定）和 `signed_verified`（受信签名通过）。该字段描述签收这一项，仍需同时查看 `release_gate` 的整体结果。Platform Quality 的技术门禁不核验独立后置签收；客户要求后置签收时，使用下方双来源工作流，最终复验只接受明确的 `signed_verified`。门禁结果中的 `release_authorized` 始终为 `false`，不会自动授权或执行部署。

客户可使用独立控制的签收密钥对这份记录生成现有 `evidence-envelope-v1`，设置 `EVIDENCE_ED25519_PRIVATE_KEY`、`EVIDENCE_SIGNING_KEY_ID` 后执行 `scripts.evidence_envelope`，并明确指定 `--source`、与 readiness 相同的 `--commit-sha`、`--tenant-id`、`--release-batch-id`。输出应选择不存在的新路径，该封套工具会覆盖指定输出。签名私钥必须只留在客户受控密钥系统，不写入工件；签收公钥目录及其哈希必须由客户独立批准和固定。独立校验时追加 `--signature-envelope <封套> --trust-directory <公钥目录> --expected-trust-directory-hash <独立哈希> --require-trusted-signature`；gate 使用对应的 `--final-acceptance-signature`、`--final-acceptance-trust-directory`、`--final-acceptance-trust-hash` 和 `--require-final-acceptance-signature`。签名封套、目录与独立哈希缺一即阻断，撤销密钥、签名漂移或跨批次/租户/commit 也阻断。

受信密钥只证明对应密钥签署了该记录，不自动证明密钥控制人是所填批准人或其具有客户授权；仍须客户受保护流程核验身份、授权和工件来源。`identity_verified=false`、`release_authorized=false` 始终保留。resume 不会自动收取后置记录，须在其输出之后通过下述独立验证入口执行；不把技术通过当作客户发布授权。

客户独立受控的成功 `workflow_dispatch` 可将 `final-customer-acceptance.json` 和 `final-customer-acceptance-envelope.json` 作为 ZIP 根目录的唯二文件上传，artifact 名称固定为 `customer-final-signoff`。由独立渠道固定该受保护 workflow ID、同仓库 commit、run/attempt、artifact ID 和 GitHub SHA-256 digest，按 `customer-artifact-request-v1` 将请求 JSON 注入 `FINAL_SIGNOFF_REQUEST`，并在受控环境注入 `GH_TOKEN`。接收命令：

```bash
../.venv/bin/python -m scripts.receive_final_signoff \
  --output-dir customer-final-signoff-received --repository <owner/repo> \
  --trusted-workflow-id <independently-approved-workflow-id> --expected-commit-sha <40-character-commit> \
  --tenant-id <tenant-id> --target production --release-batch-id <batch-id> \
  --trust-directory <customer-signoff-directory.json> --expected-trust-directory-hash <independent-hash>
```

接收器核对来源、原 ZIP 摘要、固定文件集合、签名、目录和范围，拒绝目录前缀、额外文件与替换，不执行下载的代码，也不覆盖已有输出。签名封套的 `generated_at` 不得早于验收时间，也不能晚于同一次经核验的 GitHub 工件创建秒；时钟偏差导致倒置时须核对客户签名主机和工作流时间并重新签署、上传，不可修改原封套时间。该约束只检查声明时间和 GitHub 时间的顺序，不证明实际签署时钟准确。`reception-summary.json` 保留 `artifact_created_at`、`accepted_at` 与 `signed_at`，并明确 `final_release_verified=false`、`identity_verified=false`、`release_authorized=false`；须将接收的两份文件和原始固定 release 文件送入前述后置签收校验及最终 gate。必须在 GitHub 实际配置受保护环境、限制可执行人员并独立批准 workflow ID 和公钥哈希；workflow ID 或签名本身不证明人员授权。

生成交接包及下载后核验使用 `scripts.customer_review_handoff`。它自动沿用签名预检所载的有效期；`--max-age-hours` 或 `PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS` 可进一步收紧。只有证据仍有效才会生成交接包，实际时限写入由交接摘要绑定的索引。独立复核时即使未配置时限也会沿用索引和签名预检中较短的要求；曾通过冻结的材料到复核时仍可能过期。

受控续办读取 `PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS`（也可用 `--max-age-hours` 显式传入）。将此值与冻结预检对齐；续办允许收紧，不能放宽冻结预检或交接索引记录的时限。续办用同一时限复核冻结交接、独立复核、运行身份、最终预检、组装归档、证据对账和正式门禁。摘要中的 `max_age_hours` 与续办预检报告一致，双来源最终复验不会接受比续办更宽的时限。未声明时限的历史材料继续按当前配置复验，固定 GitHub 来源工件的接收期限保持独立。

### 双来源最终验证工作流

`Customer Final Delivery Verification` 手工工作流接收分别固定的 `customer-release-resume` 和 `customer-final-signoff` 请求；它们须来自不同的已批准 workflow ID 和 run、同一仓库与 commit。管理员应配置 `customer-final-delivery` environment 的独立 required reviewers 和分支限制，以及 `CUSTOMER_RESUME_WORKFLOW_ID`、`CUSTOMER_SIGNOFF_WORKFLOW_ID`，并独立核实 handoff hash、证据与签收公钥目录 hash；仅将 environment 写入 YAML 不代表保护已生效。两个目录路径须位于检出仓库内，目录 hash 是独立信任锚。

如客户采取更短的有效期，在受保护环境变量 `CUSTOMER_FINAL_DELIVERY_MAX_AGE_HOURS` 中设置与独立签收和正式门禁相同的 1 至 168 的整数；未设置时默认 168 小时。本地复验入口 `scripts.verify_final_delivery` 接受相同的 `--max-age-hours`。同一有效期用于冻结交接复查、重新对账和最终门禁；通过摘要记录实际使用的 `max_age_hours`。配置非法时阻断并记录固定原因码，不能用此选项延长来源工件的接收时限。

工作流只读取固定来源的 JSON，验证完整 ZIP 路径、原 handoff 和签名，重新运行交付对账，再对原固定 reconciliation 与后置签收执行最终 gate。时间顺序必须满足：GitHub 续办工件的创建秒起点 ≤ 验收记录的 `accepted_at` ≤ 签收封套的 `generated_at` < GitHub 签收工件创建秒的结束时刻。如果验收记录早于续办工件，即使封套签于工件创建之后仍会被拒绝。验收和签署时间是由签名保护的声明，不能当作可信时间戳。成功或可诊断的验证失败均尝试上传摘要 `customer-final-delivery-verification`；失败摘要使用固定错误码和操作建议，不包含原始异常或客户材料。未知错误统一归类，需在受控环境进一步排查。摘要保持 `identity_verified=false`、`release_authorized=false`、`deployment_performed=false`，失败仍使工作流失败；参数解析失败、进程异常终止或输出不可写时可能没有摘要，需检查受控运行日志。摘要输出不覆盖现有文件。工作流不运行下载代码、不部署、不证明外部依赖现场状态，不能替代客户最终授权；本地测试不代表远端 Actions 或环境保护已实际配置。

最终复验遇到 `run_not_successful` 时，失败摘要的 `stage` 标明需检查续办来源还是最终签收来源，`source_run_state` 区分等待同次完成、已结束但未成功、状态无法确认。Job Summary 显示对应来源和下一步。失败的来源只读取运行元数据，不读取或下载该来源工件；已结束但未成功时，由对应来源在后续成功尝试重新提供固定请求。

通过的摘要会记录已核对的发布 ID、仓库和提交、交接与两个受信目录摘要，以及 `sources.resume` 和 `sources.signoff` 中各自的工作流、运行、尝试次数、工件 ID、工件名称、ZIP SHA-256 和 GitHub 创建时间。摘要还记录 `review_timeline`：复验基于已固定的续办包内保存的交接与复核工件创建时间，重算预检、复核、验收与续办工件之间的时间顺序，不重新查询交接或复核工件。两项记录都没有的历史包标为 `not_recorded`；已声明记录但缺失，或时间矛盾的包，在下载签收前阻断。摘要同时记录归档、原始对账、验收、签署和本次复验时间，并通过 `verified_artifact_hashes` 列出签收记录实际绑定且门禁已复核的四份 JSON 内容摘要（就绪报告、发布包验证报告、归档清单、原始对账报告），便于在受控环境追溯两份来源，原有顶层工件 ID 字段继续保留。复验仍需原工件、独立批准的信任锚和访问权限；摘要不包含正文、签名值、凭据或下载链接，也不延长工件有效期。

来源接收阶段的失败摘要可包含固定 `stage`：`source_configuration` 表示来源客户端配置，`resume_source` 表示续办请求或工件，`signoff_source` 表示签收请求或工件。白名单原因码覆盖常见请求、网络、工作流来源、工件摘要和签名错误，并提供固定建议；如工作流并非手工触发、工件归属运行不符、时间或大小无效，摘要会指出具体来源阶段和固定原因；不在白名单中的错误仍归为通用原因。排查时不得通过放宽来源、摘要或签名校验使门禁通过，也不应在公开日志粘贴令牌、下载链接或客户材料。

生成对账报告时，若发布归档声明的生成时间仍在未来，本次对账会直接阻断；请核对运行时钟和归档来源。复验还要求原始对账报告的生成时间不早于发布归档，且不得晚于 GitHub 续办工件的创建秒。即使报告摘要和客户签名有效，时间顺序不符仍会阻断；应核对原始流程并重新生成交付材料，不回填旧报告时间。

来源校验之后，失败摘要还可标明 `handoff`（冻结交接、来源报告或执行编号）、`reconciliation`（原始对账与本次复验）或 `release_gate`（最终门禁）。按该阶段检查受控原件；摘要只展示固定原因和建议，不复制客户记录或门禁原始输出。

工作流的两个受信目录必须是仓库内当前检出提交中的普通文件，工作区内容必须与该提交一致，不能是符号链接或未提交文件。验证时使用已核验字节的临时快照，并继续要求独立批准的 SHA-256 锚点；提交绑定不等于批准该提交或证明签收人身份。客户应先将受信目录通过正常审查纳入受保护分支，再固定独立锚点。仅直接使用 CLI 且未指定 `--repository-trust-root` 时，不执行此仓库提交绑定。

### 3.5 执行最终门禁

```bash
../.venv/bin/python -m scripts.pilot_release_gate \
  --report pilot-readiness.json \
  --target pilot \
  --require-intake-manifest \
  --require-bundle-verification \
  --bundle-verification release-bundle-verification.json \
  --require-archive-manifest \
  --archive-manifest release-archive-manifest.json \
  --require-independent-review \
  --review-receipt release-review.json \
  --customer-acceptance-sla-policy customer-acceptance-sla-policy.json \
  --customer-acceptance customer-pilot-acceptance.json \
  --require-customer-acceptance
```

只有退出码 `0` 且输出 `release_gate=passed` 才能进入客户审批。生产门禁默认要求签名证据、独立确认的受信目录摘要、独立批准回执、发布包、归档索引及客户联演验收记录，无需再启用对应的强制开关。生产手工工作流会预检并组装、对账本次运行的发布包和归档；如需先准备独立复核，使用 `prepare_customer_review`，该模式不执行最终门禁。客户执行探针仍按预检说明显式启用。

试点可通过 `--require-customer-acceptance` 要求验收记录。缺少必需记录、批次/租户/release 漂移或 artifact hash 不一致都会阻断。提供 SLA policy 后，缺少 archive 起点、验收未绑定当前 policy、迟交或整改逾期同样阻断。生产还必须具备真实备份恢复证据、数据库和备份目标身份锚点，以及期望 migration head。

## 4. 失败处置

| 现象 | 处置 | 禁止做法 |
| --- | --- | --- |
| evidence schema/sensitive field 失败 | 修正客户输入，重新摄取并重新生成 readiness | 手工编辑 envelope 的 hash 或状态 |
| preflight `blocked` | 根据 check reason 修复配置、网络、身份或目标实例，重新执行探针 | 将 `incomplete`/`blocked` 改成 `ready` |
| bundle/archive hash 不匹配 | 以当前批次重新生成所有上游 artifact 和复核回执 | 复制旧 bundle 或只重算顶层 hash |
| artifact 过期/来自未来 | 在同一 UTC 批次重新运行 readiness、preflight、assembly 和 gate | 放宽生产时效参数绕过过期 |
| 独立复核拒绝 | 记录原因并完成整改，再由不同复核人重新签署 | 删除拒绝回执或复用旧批准 |
| assembly 输出已存在 | 使用新的受保护发布目录或新的 release ID | 覆盖原文件 |

任何失败都应保留退出码、失败摘要、commit SHA、UTC 时间和关联 release ID。失败 artifact 只能进入受限诊断存储，不能作为通过证据发布。

## 5. 保留、撤销与回滚

- release archive 是 hash-only 索引，建议与完整 evidence artifact 一起写入客户受控对象存储，并按客户 retention policy 设置访问控制和保留期。
- 撤销发布时应在客户变更/审批系统记录 release ID、archive hash、撤销原因、操作者和时间；本工具不会自动撤销模型、规则或数据库状态。
- 回滚必须引用上一份通过 gate 的 release archive，并重新执行独立复核；当前 archive 的 `rollback.status=not_executed` 是边界声明，不是回滚成功证据。
- 运营中心可挂载 `PILOT_RELEASE_ARCHIVE_PATH` 展示发布链路和只读回滚建议。批次不一致或 custody 校验失败时必须在激活前停止；其他失败只能进入人工回滚复核。页面上的建议不会自动执行回滚，也不会替代客户部署平台的变更单、审批和恢复演练。
- 若客户变更/发布系统能导出 `release-event-log-v1`，将其作为 `PILOT_RELEASE_EVENT_LOG_PATH` 挂载。事件至少应覆盖 `published`、`revoked`、`rollback_review_requested`、`rollback_approved`、`rollback_executed`、`rollback_failed`、`restored` 中实际发生的事件；若发生治理 API 503，还应使用 `model_governance_uncertain` / `model_governance_reconciled` 成对记录同一变更单引用，后者必须带 `resolution_ref`。平台核对事件哈希链、目标、release ID 和时效，只显示安全摘要。没有真实事件日志时，页面会明确“未挂载”，不能用手工填写的成功事件替代。
- 组装 bundle 时使用 `--release-event-log`；如果 readiness/preflight 有 `release_batch_id`，事件日志必须带同一 `--release-batch-id`。assembly 会把事件日志 hash 放入 bundle，并在生成 archive 时自动登记 `release-event-log` artifact；独立复核回执也必须使用同一文件的 `--release-event-log` 绑定 hash。custody manifest 需要同时列出该文件，文件替换或批次漂移会阻断组装。
- 组装 bundle/archive 时，readiness、preflight、runtime、事件日志、custody、review receipt 和 archive 的 `release_batch_id` 必须属于同一批次。archive 会从 bundle/readiness 自动继承批次并纳入 `archive_hash`；缺失或漂移会阻断，不允许通过手工重算顶层 hash 绕过。
- 当客户要求事件日志具备机构级真实性时，使用客户受控的 `evidence-signing-key-directory-v1` 作为 `--trust-directory`，并固定 `--expected-trust-directory-hash`。目录只登记公钥和生命周期；签名私钥必须留在客户 KMS/CI secret store。运营挂载 `PILOT_RELEASE_TRUST_DIRECTORY_PATH` 与 `PILOT_RELEASE_TRUST_DIRECTORY_HASH` 后，事件日志必须通过签名、租户、有效期和撤销检查；`--tenant-id`/当前登录主体租户不一致时不得展示为 accepted。
- archive 可使用 `--tenant-id`、`--retention-until`、`--retention-policy-ref` 声明租户归属和客户 retention 约束。`retention_until` 必须包含时区且晚于生成时间；过期 archive 会被 gate 和运营投影阻断。该字段不是对象存储保留成功回执，客户仍需提供受控存储、WORM/retention 配置和访问审计证据。
- OIDC/workspace smoke/备份证据摄取时使用 `--tenant-id` 或 `EVIDENCE_TENANT_ID`。intake manifest、envelope provenance、readiness、preflight、bundle 和 runtime identity observation 必须声明同一租户；发布流程使用 `--expected-tenant-id` 进行交叉校验。租户缺失、错配或从旧批次复制时，严格门禁必须阻断并重新摄取，不能手工补改 hash。
- 对 customer scope，OIDC/workspace smoke/备份 payload 本身也必须带与期望租户一致的 `tenant_id`；运行时身份端点应在安全响应中返回同一字段。CI 结构证据不要求业务租户字段，但不能因此推断客户证据通过。
- 重新发布、密钥轮换、备份目标变化、migration head 变化或 OIDC realm 变化都视为新批次，不能沿用旧 bundle/archive。

## 6. 验收记录模板

客户交付包至少包含：

1. tested commit SHA 和 release ID；
2. readiness、preflight、intake manifest、bundle、archive、review receipt 的文件名与 hash；
3. 客户执行人、独立复核人、审批人和 UTC 时间；
4. 外部依赖结果：OIDC issuer/JWKS、PostgreSQL 目标身份、migration head、备份恢复和 decision smoke 的脱敏引用；
5. 失败、重试、撤销或回滚记录（如发生）。

缺少真实客户环境证据时，只能标记为“本地/CI 可执行”，不得写成“production ready”。

### CI 异常后的执行状态解释

`adapters_executed` 描述本次命令调用，不证明整个 workflow 的历史执行情况。`--upload-request` 不执行适配器，但此前 execute 步骤可能已执行。execute 模式异常且没有返回摘要时，该字段为 `null`（未知），不能据此认定没有执行备份或安全重试；须先检查受控 runner 日志及恢复目标，重试使用新的执行编号和获准空目标。若已经取得执行结果、随后写 GitHub output 失败，保留已知执行状态，但仍返回 blocked、safe_for_upload=false、release_authorized=false。check 模式异常保持 false。

备份适配器失败即使没有结构化 payload，runner-summary 中的 action 也会要求核对远端事务及目标状态、保留失败库和归档；重试须由客户确认并授权新的空恢复目标、编号和目录。进程超时/终止或没有输出，均不能推断恢复从未开始。


### PostgreSQL 原始执行证据更新（第439阶段）

当前 `postgres-business-regression-v2` 在现有封套下固定实际执行时间和源码观测。readiness 要求执行期间输入未改变、输入在实际 HEAD 下干净，且 HEAD 与封套提交一致；有效期同时约束实际执行结束时间。因此不能通过重新封装过期报告、修改封套提交号或只保留成功计数满足当前门禁。被 Git 忽略但进入摘要的源码也会使干净检查失败。v1 历史记录保持原文件，但当前验收应在目标提交重新执行。详细输入范围、未知/脏工作区语义及本机操作见 [本机隔离 PostgreSQL 验收](local-postgres-acceptance.md)。这不替代既有客户 OIDC、远程恢复、物理身份和独立批准。


### 复核时重新检查执行有效期（第440阶段）

`pilot_release_gate` 在每次复核 readiness 时重新校验其中 PostgreSQL 的实际执行上下文，因而 `preflight`、客户复核交付快照和 bundle 校验也继承相同要求。readiness 刚生成或仍在有效期内，不保证其引用的原始执行仍有效。过期、未来时间、前后输入不一致、脏/未知工作区、来源提交与观测HEAD/期望提交不符，均阻断；缺失、重复、被改为可选或仅降级通过的 PostgreSQL 项也阻断。不要通过更新 readiness 的 `generated_at`、修改状态、重封套或出具人工回执刷新执行期限，应重新运行目标提交的完整验收，并使用新路径生成报告及后续复核材料。原文件保留历史，不补写伪造执行观测。


### 原始 PostgreSQL 工件、分目录 CI 与交付归档（第441阶段）

客户复核快照现在必含 `evidence/postgres-business-regression.json` 原始执行封套；准备与下载复核会重验完整场景及原始受信签名，并与 readiness 的执行上下文和来源投影一致性比较。只在报告中声明通过或可信不足以满足原始证据合同。旧快照缺失该文件不能补写状态，应由原始当前证据生成新快照并独立固定 hash。

原始 CI 工件与客户 intake 目录分开保存时，在 handoff、verify_release_bundle、customer_pilot_release 和 reconcile_release_evidence 命令中使用 `--postgres-evidence`；缺省沿用 evidence-dir 的固定文件。不要把 CI 文件混入 customer artifact 下载包来冒充客户执行，也不要修改客户文件。主 workflow 已下载原始 PostgreSQL artifact 并为准备复核和组装传入实际 CI 路径；resume 继续使用冻结快照中的文件。

bundle 固定 `postgres_business_envelope_hash`；assembly 自动归档 `postgres-business`，直接 archive builder 需显式提供该 kind。缺失或 hash 不同即阻断，重新计算 archive_hash 不能掩盖原始工件漂移。生产完整 custody 集合与下载后对账也包含此工件；对账要传 evidence-dir 或原始 CI 显式路径，并核验实际文件。此阶段没有建立新的批准流程；人工回执、客户 OIDC、远程恢复及物理身份仍按原门禁独立要求处理。

## 首页展示与局部故障恢复

首页业务场景、固定回放看板、双模型比较和贷后预警分别加载。已取得的证据先展示；某一区块失败或 20 秒未收到结果时，使用该区块的“重试”按钮重新读取，不需要刷新整页，也不会修改审批、授信或发布状态。业务场景证据未取得时，演示开始按钮保持禁用；失败不能当作零风险、零样本或成功结果。

身份切换会重建首页展示范围，取消旧读取并清空旧审批选择；当前工作区加载只接受最新请求批次的结果。企业客户角色继续不展示跨企业路演样本。主动取消请求不会被当作 API 服务断开，真实连接失败仍保留全局连接提示。

上述行为只改善客户试点浏览与恢复体验。首页“固定演示回放”、无标签时的非监督证据说明和实际发布门禁仍分别适用；首页展示成功不代表客户 OIDC、备份恢复、独立验收或生产发布已通过。

## 从固定演示转入当前工作区验证

首页完成一个固定场景演示后，在“使用当前客商验证”中主动选择当前租户可见的有效客商和模型，再点击“进入所选客商的模型分析”。两个选择初始均为空，不按演示企业 ID 自动匹配，也不默认选择第一个企业。没有客商时先在客商中心登记或导入经核对的资料；模型目录失效或为空时入口保持不可办理，不能用演示版本代替。

该入口仅传递客商 ID 与模型 key。分析读取当前企业资料，并由现有租户资产解析生成计算链，演示资料、评分、额度、账期、输入哈希及模型版本均不作为实际业务输入。目录仅供选择模型，运行版本以分析时的租户解析为准；无法解析或输入不满足要求时按现有门禁处理。

分析页可继续“检查与准备此客商的模型资料”，完成后返回同一客商重新分析；具备决策接入权限的人员可再“为此客商准备决策请求”，在接入沙箱核对版本和输入、只读预检后显式执行。只有后续实际执行成功、具备申请权限时，才能另行发起授信申请。此入口及准备请求均不批准授信。

进入当前客商分析需要客商查看、模型查看、评级查看和指标数据查看权限；仅能查看固定路演的身份不显示办理选择器。切换登录身份会清空本次选择，须重新核对。实际环境验收仍以客户受控执行、签名摄取与独立批准为准，本机固定样本演示不是客户验收结果。

## 租户分析目录与平台治理基线

“使用当前客商验证”及模型实验室的模型选择使用只读 `GET /api/v1/ratings/models` 分析目录。该目录复用实际评级的租户解析器，核对当前模型、评分卡、管线与规则依赖；依赖暂停、版本不可用、授权排除等项保持不可用于分析。目录返回 `input_checked=false`，它未检查客商资料，也不证明模型评级、决策执行或发布验收已通过。旧评分路径降级会单独说明，不能推断完整决策资产可用。

分析元数据 `GET /api/v1/ratings/models/{model_key}` 分别返回当前租户模型配置和可选的平台治理基线。前端核对元数据与计算链的租户、模型 key、版本及完整解析哈希；不一致时不展示混合结果，须重新加载。解析后的模型元数据用于分析说明，平台治理候选继续使用平台基线。固定旧版本或租户模型没有平台治理基线时，分析可用但不以租户配置伪装平台候选；请通过已有租户资产目录维护绑定或覆盖。

平台治理目录 `/api/v1/models` 及单模型接口仍维持原语义。新分析目录不是新的授权或发布流程；后续决策执行仍会重新核对当前资产、输入及独立审批要求。

独立复核交接索引会展示已绑定的 `execution_id`，并将它纳入 `handoff_hash`。复核人下载后应核对它与本批摄取清单一致。含执行编号的旧快照若未在交接索引标明该编号，请使用原始材料重新生成交接，再通过独立渠道提供新摘要；不要编辑旧索引。原始材料本身未绑定编号的历史交接仍按原规则处理。

接收和续办摘要会沿用已验证交接索引的执行编号。最终交付会在读取独立签收前检查两个摘要均与交接索引一致。已绑定编号但未在旧续办摘要中保留编号的产物，须按原交接和有效复核回执重新续办；不要修改原产物。未绑定执行编号的历史链仍按原规则验证。

续办接收记录保留实际复核回执的摘要。最终交付在读取独立签收前核对来源仓库、接收记录与回执的交接摘要，并核对接收记录绑定的回执摘要。已绑定执行编号但无回执摘要的旧续办产物，应通过已验证的交接和回执重新续办。

冻结交接记录配置核对状态时，续办的 `reception.json` 和 `resume-summary.json` 均须保留同一份 `adapter_config_review`。最终复验从独立固定的交接包重新验证该状态，对两个续办报告逐一核对，缺失、擅自添加或不一致时在读取签收前阻断。通过后，最终复验 JSON 和工作流页面按类别展示结果；工作流页面不显示摘要值。确未记录该字段的历史交接仍可复验。配置核对状态只说明发布材料所用配置是否核对，不代表签收方确认了 OIDC 登录或恢复操作。

生产运营监控要求挂载当前批次、经独立批准且结论为「接受」的客户联演验收记录。记录若声明绑定就绪报告，须与当前挂载报告匹配。 同时挂载绑定本次批次和当前就绪报告的生产归档；联演验收若引用归档，也必须与当前归档的完整内容一致。联演验收与独立后置签收是两份材料；需要后置签收的交付仍按正式发布流程核验。

生产控制台按已核验事件日志的最后一条生命周期事件判断撤销或回滚状态。撤销后停止继续发布；回滚待复核、已执行未恢复或失败时由发布负责人核对。后续治理核对记录不会清除此状态；界面不会自动回滚或批准发布。

如需在运营监控查看独立后置签收，配置 `PILOT_FINAL_ACCEPTANCE_PATH`、`PILOT_FINAL_BUNDLE_PATH` 和 `PILOT_FINAL_RECONCILIATION_PATH`，并挂载同一批的就绪报告和交付归档。需要核对受信签名时，另配置 `PILOT_FINAL_ACCEPTANCE_SIGNATURE_PATH`、`PILOT_FINAL_ACCEPTANCE_TRUST_DIRECTORY_PATH` 和独立确认的 `PILOT_FINAL_ACCEPTANCE_TRUST_DIRECTORY_HASH`。只配置其中一部分时显示材料未齐。未配置签名材料时，界面仅报告材料是否绑定，不表示签名已验证；这里是只读检查，不能代替正式门禁的签收要求。

执行 `scripts.customer_pilot_preflight` 时也可通过 `--max-age-hours` 或 `PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS` 采用同一有效期（显式参数优先；`Platform Quality` 将本次固定值作为显式参数传入）。预检会在启动线上只读探针前复核就绪报告、摄取材料和独立复核回执。时限配置非法或离线材料过期时，不启动探针；生成的预检报告记录实际采用的时限。此设置不授权客户验收适配器执行。

当前批次的摄取清单或客户证据封套过期时，就绪检查和客户预检会给出重新采集提示。请在客户受控环境重新取得有效证据，完成摄取后重新生成就绪报告并执行门禁。运营监控和接入准备导出使用同一处置提示。 新生成的就绪报告保留采用的证据有效期和已验证摄取清单的原始生成时间。后续预检、组包、对账与发布门禁使用适用时限中最短的一项。重新生成报告时，原清单与封套仍按各自的生成时间检查。

在 Platform Quality 配置 `PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS`（1 至 168 小时，留空用 168 小时）。就绪报告、客户材料接收与预检、独立复核交接、组装归档、对账和正式门禁均使用本次固定值。运行中修改仓库变量不会改变该值，交接丢失会阻断。就绪报告生成时间不会刷新原始证据时间；无效配置会在签发证据前阻断，不能回退到默认值。手工运行上述发布命令时，将相同值传给 `--max-age-hours`。

在运营服务用 `PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS` 配置证据有效期（1 至 168 小时，留空用 168 小时）。部署时将该值与正式门禁的 `--max-age-hours` 和双来源工作流的 `CUSTOMER_FINAL_DELIVERY_MAX_AGE_HOURS` 对齐。运营监控显示实际时限；无效配置会阻断当前发布链路，不显示配置原值。时限用于当前挂载证据的复核（包括独立后置签收），与历史归档的保留期及联演验收 SLA 分开计算。控制台不检查 GitHub 环境变量或正式命令值是否已同步。

就绪报告仍在有效期内时，正式门禁也会复核所需检查记录已声明的证据封套时间。运营监控的「准备客户接入材料」及导出清单会标出可识别的过期证据和无效时间，并列出原有采集入口。若只是报告过期，先核对原件时限和发布范围；仍有效的原件可在同一发布范围复用。若原件已过期，须重新执行对应验收，不能改时间或重签旧结果。随后重新生成报告、执行预检和正式门禁；已冻结的交付须按更新后的材料重新复核、归档，并在适用时重新签收。生产及要求签名或受信来源的试点，必需证据缺少原封套生成时间时，门禁以 `evidence_missing_timestamp` 阻断。请取回有时区的原始封套，重新生成报告；原件无法核验时重新采集。未要求签名的试点仍可读取历史报告，但缺少时间的条目不能单凭报告确认新鲜度。

按客户交付要求设置 `PILOT_FINAL_ACCEPTANCE_POLICY`：`optional`（默认）仅展示已挂载材料；`required` 无材料也提示待补，对应正式门禁的 `--require-final-acceptance`；`signed` 还要求签名封套、独立受信目录及其 SHA-256，对应正式门禁的 `--require-final-acceptance-signature`。必需签收缺失、核验失败或策略无效时，控制台将整体发布链标为阻断，技术门禁结果仍单独显示。此时先补齐签收材料；控制台不会自动回滚或授权发布。正式发布流程仍须传入相应参数。

正式门禁只需传 `--require-final-acceptance-signature` 即同时要求独立后置签收和受信签名。若失败，按输出逐项补齐；空的独立目录 SHA-256 按缺失处理，不会降级为只核对材料。

客户同时要求运营台核对双来源最终复验时，可用 `PILOT_FINAL_ACCEPTANCE_POLICY=dual_source`。在原签收、签名封套、受信目录及独立目录哈希之外，挂载从同一次受保护的 Customer Final Delivery Verification 成功运行下载的原始 JSON（`PILOT_FINAL_DELIVERY_SUMMARY_PATH`），由独立复核人通过受控渠道确认这份 JSON 的原始字节 SHA-256（`PILOT_FINAL_DELIVERY_SUMMARY_SHA256`）。不要从待验证文件所在的同一不可信渠道获取哈希，也不要重排或重新保存 JSON。运营台先重新核验签收原件和受信签名，再核对固定摘要的有效期、范围及原件摘要；旧格式、双方原件不一致或过期时阻断。运营台不重新查询 GitHub 来源，实际来源验证仍由受保护工作流完成。

双来源核验通过后，运营台会显示摘要中格式有效的备份恢复核验耗时；未记录或格式无效时提示没有可展示的观测。只挂载签收原件、固定摘要未核验通过或未配置双来源策略时，不展示该耗时。该观测不参与签收或发布判定。

若双来源摘要被阻断，运营台和客户接入清单会区分独立 SHA-256 不匹配、发布范围不一致、签收或归档原件不一致、摘要时间无效，以及摘要过期。按对应提示联系复验执行人、发布负责人或独立复核人。过期时先核对原始证据有效期，再决定重新复验或重新采集。

使用 Compose 的实施团队可叠加 [双来源证据挂载配置](../deploy/compose.dual-source-evidence.yaml)。先将同批的就绪报告、最终预检、发布包、归档、原始对账、签收记录、签名封套、双来源复验摘要及两个公钥目录文件按配置中的文件名放进专用目录。让 API 容器内的非 root 用户可以读取；目录只存脱敏证据和公钥，不放私钥、数据库备份或客户业务数据。用 `PILOT_DUAL_SOURCE_EVIDENCE_DIR` 指向宿主机绝对路径，并分别在受控配置中填入两个独立批准的目录哈希及独立确认的摘要 SHA-256。生产另外配置客户执行链和联演验收的容器内路径，例如 `PILOT_CUSTOMER_EXECUTION_CHAIN_PATH=/app/release-evidence/customer-execution-chain.json` 和 `PILOT_CUSTOMER_ACCEPTANCE_PATH=/app/release-evidence/customer-pilot-acceptance.json`；按当前批次要求配置其他运营材料。

```bash
docker compose -f compose.yaml -f deploy/compose.dual-source-evidence.yaml config --quiet
docker compose -f compose.yaml -f deploy/compose.dual-source-evidence.yaml up -d
```

叠加文件只为 API 加上只读挂载，基础 Compose 的启动方式不变。配置检查只渲染拓扑；启动后使用授权身份在运营台核对当前批次、签名及双来源摘要状态。

后置签收材料应按就绪报告、发布包、归档、对账、签收的顺序生成，允许同一时间戳；对账时间须包含时区并处于有效期内。正式门禁的 `--max-age-hours` 同样适用于后置签收及签名封套。材料过期或顺序异常时，按流程重跑并取得实际签收。

对记录逐项封套摘要的新就绪报告，最终门禁和后置签收会核对发布包引用的摄取清单以及 OIDC、同源工作区和已接收备份的封套摘要。后置签收还须看到对账报告对本次摄取清单的匹配结果。发现不一致时，从同一次摄取的原件重新生成就绪报告、发布包、归档和对账，再由签收人复核。
