# 恢复后的业务 API 与资料下载核验

`scripts.restored_business_probe` 解决“数据库恢复完成，但业务页面/API是否能读取原评级、授信和附件”的核验问题。它先通过源 API 采集一组已完成授信样本的关键内容指纹，再通过恢复 API 比较同一组记录，全部请求均为 GET。可显式加入该审批的信用报告和本租户的模型验证签发包，核对其实际文件。工具不启动服务、不执行迁移、不写入决策/审批/用信/回款，也不更改资料或元数据。普通资料成功下载会由服务端持久追加 [下载审计](document-download-audit.md)，验证附件会追加既有 `model_validation_attachment_downloaded` 事件；报告下载目前无独立下载事件。因此这属于业务只读，不是全数据库零写入；诊断标记为 `business_read_only=true`、`download_audit_appends=true`。

诊断的 `mode=capture` 只表示采集源基线，成功时 `comparison_passed=false`；只有使用独立确认的基线 hash 完成所有恢复 API 比对后，`mode=verify` 才会给出 `comparison_passed=true`。两种模式均固定 `database_identity_verified=false`：该工具不能证明 API 所连接的物理数据库就是指定恢复实例，仍需客户独立核对部署和数据库身份；也不构成发布授权。

业务 JSON 和文件下载都检查声明的 Content-Length 是否完整，提前断开会阻断；文件还需与基线的大小、SHA-256 和响应头一致。无长度声明的连接关闭式响应无法单凭 EOF 证明传输完整，需依赖受控服务和网络；此检查不证明恢复实例身份。

本工具是可独立运行的排障和验收辅助入口，不新增发布证据类型或审批。其输出 `purpose=restored_business_diagnostic`，没有客户证据schema；不能将它重命名为backup/workspace证据或凭退出0直接发布。既有 [备份入口](customer-postgres-backup-acceptance.md) 的decision_smoke仍为冻结决策回放，原客户runner、签名、独立复核及发布门禁继续按 [试点Runbook](customer-pilot-release-runbook.md) 执行。

## 准备样本与访问范围

选择当前租户一条“已完成”的审批，及其关联的评级运行、授信台账和原始同步决策request_id。审批必须具有decision_origin、scoring.rating_run_id等完整关联；历史缺少固定证据的记录会失败，工具不会补造。审批下须有1—100份资料，每份不超过20MiB；每个JSON响应不超过4MiB。该入口验证这一组样本及其全部资料，不代表所有企业、资料、控制条件、续授信和报表都已验收。

源及恢复API都需已经部署并配置到相应数据库与对象存储。操作人员应单独核对恢复API确实连接批准的隔离恢复库；内容匹配不能证明物理数据库映射，两个地址都误指源库时也可能匹配。需要独立确认运行版本时，沿用现有deployment/runtime identity探针。

使用允许读取审批、评级、授信、同步决策和资料的受限身份；选择报告需 `reports:view`，选择验证签发包及其附件需 `models:view`，不需上传、扫描或签发权限。两个阶段要求相同tenant_id和client_id，账号subject可以不同。令牌只从指定环境变量读取，不写入命令参数或私有指纹文件；不能把证据签名私钥变量当访问令牌。工具不跟随重定向、不继承HTTP代理，避免凭据被带至其他origin；客户目标使用系统信任的HTTPS证书。

`target=pilot` 要求非本机HTTPS、OIDC、PostgreSQL及staging/production环境；`production` 还要求实际environment为production。`rehearsal` 仅允许本机地址、development环境及PostgreSQL，结果明确标注local-synthetic-rehearsal。源指纹中的target不能在恢复阶段改成另一目标。

## 恢复前采集

以下命令从项目目录运行，替换真实路径和已批准样本ID。secret store先注入 `RISK_PLATFORM_SMOKE_TOKEN`，指纹输出父目录需已经准备好且受控，文件必须全新：

```bash
../.venv/bin/python -m scripts.restored_business_probe capture \
  --base-url https://approved-source.example/api/v1 \
  --target pilot \
  --tenant-id approved-tenant \
  --client-id approved-client \
  --case-id approved-case-id \
  --rating-run-id approved-rating-run-id \
  --facility-id approved-facility-id \
  --decision-request-id approved-decision-request-id \
  --expectation /absolute/private/new-source-expectations.json \
  --output /absolute/private/new-source-capture.json
```

采集会验证源数据关联和可读性，不接受一个任意拼接的ID清单。成功后私有expectation仅含引用ID、迁移版本、关键内容SHA-256和资料ID/大小/指纹，文件0600；不会保存企业名称、金额、账期、评级输入、原始API响应或文件正文。引用ID及哈希仍属于客户受控材料，不提交Git，也不放入Customer Evidence上传包。

终端和可选脱敏诊断输出给出 `expectation_hash`（规范JSON的SHA-256）。通过独立操作记录保存这份源hash，恢复时必须明确提供。它绑定本次预期内容，不是签名或审批。不要在恢复端重新采集后以新hash代替源基准。

API采集是顺序GET，不具备跨请求事务快照。应在批准的业务静默窗口采集并备份，保证样本在两者之间未变化；源数据变化或API与数据库快照不一致时会如实失败，应重新规划备份/采集尝试，不能改写期望值掩盖漂移。该样本比较不测量RPO或RTO。

## 可选：报告和模型验证签发附件

需要验收这些文件时，在上述 `capture` 命令中显式增加：

```bash
  --credit-report-id approved-credit-report-id \
  --validation-issuance-id approved-model-validation-issuance-id
```

两个参数分别可重复，最多各20个，不自动搜索或替操作人员选取。报告须属于当前审批、客商和评级运行，其快照内的输入/结果hash及资料引用需与样本一致。签发包须属于当前租户，且其模型变更、监督报告、冻结附件引用与当前元数据一致；本工具不推断所选签发包就是该评级实际使用的模型批准。需要证明模型上线关联时，继续通过现有模型发布/运行证据验收。

只有普通资料时仍输出原 `restored-business-expectations-v1`。显式增加选取后，私有文件使用 `restored-business-expectations-v2`，增加两类选取ID和聚合内容指纹，不保存快照原文、签名公钥、文件名、正文或原始VersionId。`verify` 自动按原文件范围检查，不能追加或替换ID，旧v1不会被静默升级为全部对象验收。诊断 `coverage` 给出选取数量及附件实际数量；未选择的扩展检查显示 `not_selected`。零附件签发包可核对包本身，但明确显示附件数0，不能声称附件下载已通过。

签发包核验除检查API返回状态外，还独立重算package hash及签名正文。SHA-256历史签名仅提供内容一致性；Ed25519实际验签，但包内携带的公钥不是独立机构信任来源，`institutional_key_trust_verified=false` 始终保持。原可信目录、密钥撤销核对及客户发布批准仍单独执行。包与签名有效也不代表当前附件可用：已撤销、扫描回退、版本/正文漂移、文件缺失均阻断。

扩展核验在下载后重读选中报告、签发包及其附件元数据，以检测本次读取区间内可观测的变化；这不是跨请求原子快照，也不能保证检查完成后状态不再变化。单个文件继续限制20MiB、单次JSON限制4MiB；每个签发包的附件清单/当前清单及本次去重后下载的验证附件分别最多100份，全部沿用请求超时和流式hash限制。

验证附件API自身另有[读取后锁行复核](model-validation-attachment-consistency.md)：读取期间撤销或扫描回写先提交时，旧下载410/409且没有该次成功事件；下载已锁行准备提交时，后来的状态命令等待。恢复探针的多请求复查仍需保留，单附件事务不能保证整组审批/报告/签发数据形成原子快照，也不能证明扫描服务真实执行。

模型签发/换发、独立验证及提交/发布也使用变更单与附件锁复核，防止当前命令把已失效附件带入新签发或发布；发布另锁定有效签发。该业务事务保证不改变本探针跨HTTP请求的观察范围，也不能代替恢复后的当前状态和实际正文检查。历史无版本包仍保留原hash/签名，当前提交/发布同样核对其附件的有效状态、扫描和正文元数据。

## 恢复后核验

先完成数据库/对象恢复、启动恢复API并核对其实际连接，再执行：

```bash
../.venv/bin/python -m scripts.restored_business_probe verify \
  --base-url https://approved-restored.example/api/v1 \
  --target pilot \
  --expectation /absolute/private/new-source-expectations.json \
  --expected-hash independently-confirmed-source-expectation-sha256 \
  --output /absolute/private/new-restored-business-diagnostic.json
```

`verify`不接受新的样本ID覆盖源文件；私有文件须为绝对路径、非符号链接普通JSON、最大64KiB，且独立hash和target匹配。访问令牌环境变量可用 `--token-env APPROVED_RESTORE_READ_TOKEN` 改名；不把token的实际值放入参数。`--timeout-seconds` 可设1—30秒，用于单次HTTP请求，不是整次恢复SLA。

| 检查 | 核验范围 |
| --- | --- |
| scope / runtime | 实际tenant/client、PostgreSQL、迁移head、目标环境与认证模式 |
| approval | 已完成审批、客商、原决策与评级关联、固定data/timeline和版本，与源指纹一致；排除动态SLA倒计时 |
| rating | 同一审批/租户/客商，input/result/asset_snapshot内部hash有效，评级运行内容与源一致 |
| facility | 同一审批和客商的额度、余额、可用额度、账期、评级、状态、版本及交易历史与源一致 |
| decision | 原request、审批关联、decision_origin证据hash及结果/trace内部hash，与源决策快照一致 |
| document_metadata | 同审批资料清单、租户/客商、类型、审核状态、row_version、可空object_version_id、大小/指纹与源一致 |
| document_downloads | 实际授权下载全部样本资料，流式计算正文大小/SHA-256，同时核对X-Content-SHA256及与元数据一致的X-Object-Version-Id；未绑定时不得伪造版本头 |
| credit_reports / report_downloads | 显式选择时，报告归属、快照内部hash、评级和资料关联与源一致；下载实际PDF并核对大小/hash、快照/PDF响应hash头及版本头 |
| validation_issuances / validation_attachment_downloads | 显式选择时，签发状态/变更/冻结包/签名一致；附件仍active且扫描passed，大小/hash/版本与冻结值一致，实际授权读取并核对正文及响应头 |
| evidence_recheck | 扩展下载后重读选中报告/签发包/附件元数据，须与本次下载前一致 |
| business_recheck | 下载后重读审批、评级、授信、决策及普通资料元数据，与本次下载前的指纹比较；检测期间变化，但不是原子快照，也不能排除复查之后的变化 |
| anonymous_denied | 不带令牌读取同一授信和其中一份普通资料；扩展选取时还读取每份报告、每份验证附件和每个离线签发包，均返回401；不代表完整角色矩阵或双向租户隔离已覆盖 |

任何接口失败、内容变化、缺失/损坏附件或身份漂移都会停止后续检查，保留failed/not_run。此前已成功下载的普通资料/验证附件仍有合法审计，后续失败不会撤销这些记录。输出只含固定阶段码、检查状态、期望hash、覆盖范围/数量和观察时间，不记录URL、路径、样本ID、异常、凭据或业务正文。成功退出0、观测失败退出1、私有输入/输出配置无效退出2；既有输出不覆盖，失败不自动重试或修改原样本。

0124后的采集将可空对象版本纳入资料指纹；扩展v2也把选中报告和验证附件的版本纳入聚合指纹及下载头核对，不在私有清单中另存原VersionId。历史未绑定文件保持空值，不能伪造版本头。迁移/代码口径或验收范围变化需要重新安排源采集与备份，不改写旧expectation的hash来掩盖差异。本工具核对显式选中的样本，不能推断全部对象或跨桶S3版本映射均已恢复。

新模型验证附件/签发审计按实际存储记录的租户归属路由，优先于平台的通用 `model_` 前缀，并拒绝payload中的冲突租户。历史误入平台域的审计保持原文、原hash与原链；不会通过数据迁移重写或伪造迁移事件，新租户事件仅延续本租户已有链或建立其新根。历史平台域记录的查询/归档复核仍需授权的平台身份，不能把新事件修复称作历史事件已修复。

## 本地真实依赖验证

默认离线测试：

```bash
../.venv/bin/python -m pytest tests/test_restored_business_probe.py tests/test_restored_evidence_probe.py tests/test_model_evidence_audit_scope.py -q
```

显式PostgreSQL专项继续使用 [备份指南](customer-postgres-backup-acceptance.md#本地合成验证) 的三个全新隔离库及开关。首项启动独立源API进程采集基准，真实生成PDF及合成扫描/批准/Ed25519签发附件，再通过扩展v2采集并核验；这些合成操作不是客户独立批准或真实扫描。逐项确认只新增本次样本的普通资料/验证附件下载审计、原审计逐字不变且链有效、其他表行数和已采集的关键业务内容不变；以采集后的数据库作为真实备份基准。恢复完成后仍须采集快照一致，再验证恢复API仅追加预期下载审计。快照覆盖全部表行数、决策/审批关键内容和评级/授信/资料/报告/验证附件/签发/模型变更/审计等关键表全行，不代表已逐字段比较所有数据库表。错误租户与首份普通资料缺失/损坏请求不得产生成功下载事件；报告/验证文件缺失或损坏、附件撤销或扫描回退导致稍后失败时，只允许此前已完成的普通资料下载审计，不以忽略整张审计表的方式放宽检查。

随后**仅在这份合成恢复库**通过真实HTTP执行用信/回款、幂等、旧版本拒绝、超额拒绝、角色拒绝、新决策和新审批；原源库保持不变。业务写入后原指纹核验应失败，证明工具检测变化而非只检查API返回200。写入逻辑只在opt-in测试里，不作为本工具的客户功能，也不对客户生产额度自动执行。本地development/dev结果不代替客户OIDC、TLS、S3、恢复时限、批准身份或远端CI验收。
