# 客户指定 S3 对象版本的保留状态核验

`scripts.s3_retention_probe` 为批准的对象键和明确的非 null VersionId 发送只读请求，核对版本控制、Object Lock、实际版本保留期限和正文指纹。它不创建对象/版本，不启用或修改保留策略，不删除对象，也不通过尝试删除客户资料测试锁。

该入口解决“配置写着已保留，实际选中的版本是否真的有保留期限”的问题。结果是 `purpose=s3_retention_diagnostic` 的诊断材料，`release_authorized=false`，不属于新的客户证据schema，不替代原执行回执、摄取、签名、复核或发布门禁。

## 选择样本并固定配置

由客户存储管理员选择经批准的已有样本，确认桶所属账号、对象键、明确的 VersionId、正文实际大小及独立 SHA-256。不要用空版本、字符串 `null`、ETag、自动选择的“最新版本”或桶默认策略代替这些信息。新普通资料的object_version_id来自实际上传响应，可与S3管理工具及元数据指纹核对；历史字段为空时不能从资料ID或hash推测版本，也不能补造绑定。

复制 [私有配置模板](evidence-templates/s3-retention-probe-config-v1.json)，填入实际值，保存在批准的私有绝对路径，建议0600。模板所有尖括号占位值和0字节大小都不能直接运行。配置没有凭据字段，不应加入令牌或access key。

| 字段 | 含义 |
| --- | --- |
| target / endpoint_url | pilot、production须为批准的非本机HTTPS S3根端点，无路径、凭据、query或fragment；rehearsal仅接受本机端点 |
| region / bucket / expected_bucket_owner | 实际区域、普通桶名、12位所属账号；每次S3请求都携带ExpectedBucketOwner。仅本机rehearsal允许owner为null，并如实输出未强制校验owner |
| object_key / version_id | 同一对象的明确已有版本；所有对象读取均显式携带此VersionId，不改为读取最新对象 |
| expected_sha256 / expected_size_bytes | 独立确认的正文SHA-256和字节数，1字节至20MiB；摘要不会打印原始对象信息 |
| retention_mode | 批准的GOVERNANCE或COMPLIANCE，要求实际版本模式精确一致 |
| minimum_retain_until | 制度要求的最短保留到期时间，须带时区且晚于当前时间；实际版本期限必须达到此时间 |

配置以规范JSON的SHA-256固定，而非文件原始字节hash。可在项目目录查看其指纹：

```bash
../.venv/bin/python -c 'import json,sys; from scripts.s3_retention_probe import digest; print(digest(json.load(open(sys.argv[1]))))' /absolute/private/approved-s3-config.json
```

通过独立渠道复核配置和hash后再执行。工具不会自行读取输入文件并“信任自己刚算出的hash”；`--expected-config-hash` 是必需参数，配置缺项、额外字段、重复JSON键、hash不符、符号链接及大于16KiB输入会在联网前拒绝。

## 准备只读身份并执行

客户按审批流程向本次进程注入 `S3_PROBE_ACCESS_KEY_ID`、`S3_PROBE_SECRET_ACCESS_KEY`，临时凭据另注入 `S3_PROBE_SESSION_TOKEN`。工具不会从普通AWS环境变量、共享profile或云元数据自动寻找凭据。不要把实际凭据放在命令参数或提交到项目。

只读身份需要对所选桶/版本具备 GetBucketVersioning、GetBucketObjectLockConfiguration、GetObjectRetention、GetObjectVersion权限；实际IAM action名称为 `s3:GetBucketVersioning`、`s3:GetBucketObjectLockConfiguration`、`s3:GetObjectRetention`、`s3:GetObjectVersion`。如正文使用KMS加密，还需客户批准的相应解密权限。无需PutObject、DeleteObject、PutObjectRetention或BypassGovernanceRetention。存储兼容服务若不支持实际要求的API或ExpectedBucketOwner，应保留失败结果，不能去掉检查后冒充通过。

```bash
../.venv/bin/python -m scripts.s3_retention_probe \
  --config /absolute/private/approved-s3-config.json \
  --expected-config-hash independently-confirmed-canonical-json-sha256 \
  --output /absolute/private/new-retention-diagnostic.json
```

输入及输出父目录须已存在且为规范绝对路径；输出必须是全新文件，0600创建，不覆盖既有材料。成功退出0，观测/身份失败退出1，私有配置或输出无效退出2。输出仅含配置hash、固定检查状态/失败码、观察时间及成功时实际保留模式/到期时间；不回显端点、账号、桶名、对象键、VersionId、凭据、正文或SDK异常。

## 实际检查与适用范围

按顺序观察桶版本控制Enabled、桶ObjectLockEnabled、指定版本HEAD的VersionId/大小/非删除标记/保留元数据、同版本GetObjectRetention，再流式读取同版本正文计算大小及SHA-256，最后重新核对同版本HEAD与Retention。前后模式和期限须一致，期限在结束时仍有效；只配置桶默认规则、对象本身未保留、权限拒绝、服务不可用、正文变化或版本不符均失败，后续检查保留not_run。

SDK只使用本次明确注入的凭据和批准端点，关闭代理及自动重试，忽略共享AWS配置/profile和自定义模型目录；发送前再次限制目标origin与GET/HEAD方法，拒绝区域重定向到其他主机。TLS校验保持开启。`--timeout-seconds`为1—30秒的单次连接/读取与正文读取预算，不是整次恢复SLA。credentials检查只表示凭据已显式加载及客户端建立，不是单独的STS身份认证；后续API必须实际成功。

GOVERNANCE模式允许具有相应权限的身份绕过或缩短保留；探针不会推断权限策略安全或尝试绕过。COMPLIANCE状态也属于服务本次报告的事实，本工具不通过删除测试证明服务实现完全正确，不验证KMS密钥生命周期、备份可恢复性或持续配置无漂移。

新普通资料已支持 [上传版本绑定](document-object-versions.md)，历史及无版本上传保持为空。本探针只调用S3，不调用业务下载API；通过只说明**指定S3版本**达到所选保留条件并具有确认的正文，输出仍固定 `business_download_version_verified=false`。业务下载须核对元数据object_version_id、X-Object-Version-Id及 [原资料审计](document-download-audit.md) 中的同版本记录。客户需把实际版本保留、业务版本绑定、下载审计及跨租户拒绝分别核对，按 [试点Runbook](customer-pilot-release-runbook.md) 的原object_storage要求提供引用/hash和独立批准，不能凭这份诊断退出0直接发布。

## 本机合成验证

默认执行 `python -m pytest tests/test_s3_retention_probe.py -q` 运行离线配置/SDK/失败边界检查。真实专项须显式设置 `RUN_S3_RETENTION_TESTS=1`、已核验的 `LOCAL_S3_SERVICE_BINARY` 及 `LOCAL_S3_SERVICE_BINARY_SHA256`。依赖与 [本机S3服务联演](s3-service-rehearsal.md) 相同的SeaweedFS4.51；使用全新pytest basetemp，不能复用旧证据目录。

真实专项仅创建本轮隔离服务/桶和合成对象：先创建受COMPLIANCE保留的版本，通过实际CLI观察；再在同一键下新增无保留版本，确认被拒绝；最后仍按历史VersionId读取原受保护版本。初始化夹具允许30秒首个写入等待，以等待master/filer成员及冷卷分配，不重试不确定的PUT；探针读取预算不变。测试结束关闭进程，保留对象、日志和诊断，不据此声称客户云S3或账号校验已通过。
