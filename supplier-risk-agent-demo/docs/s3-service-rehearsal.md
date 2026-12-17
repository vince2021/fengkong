# 本机真实 S3 兼容服务与资料业务联演

`scripts.s3_service_rehearsal` 使用预装的 SeaweedFS 4.51，启动新的本机存储服务、合成身份服务和独立风控 API，验证真实 HTTP 下的资料上传、下载、核验及故障处理。S3 请求实际经过服务的签名、权限和对象读写处理，不使用 SDK Stubber。

这是**本地合成业务联演**。数据库为全新 SQLite，身份提供方为项目已有合成 IdP，存储为本机 SeaweedFS；不证明客户 PostgreSQL、商业 IdP、云 S3、TLS、对象锁、备份恢复、RTO/RPO或完整权限矩阵通过。工具不产生客户证据封套、签名回执或发布批准，不替代既有 [客户试点流程](customer-pilot-release-runbook.md)。

## 准备及执行

预装项目开发依赖和可信的 SeaweedFS 4.51 可执行文件，工具不会下载或安装服务。官方固定发布为 [SeaweedFS 4.51](https://github.com/seaweedfs/seaweedfs/releases/tag/4.51)。按实际操作系统选择归档，先将归档 SHA-256 与官方 release asset 的 digest 独立核对，再解压并记录可执行文件 SHA-256。

`--expected-service-sha256` 填**可执行文件**的hash，不是归档hash。hash用于绑定已核对的本机工具，不能自行证明来源可信。可用 `shasum -a 256 /absolute/trusted/weed` 查看文件hash。

从项目目录执行，输出目录须全新、父目录存在且使用规范绝对路径，二进制不能是符号链接。macOS使用 `/private/tmp/...`，不要使用其符号链接别名 `/tmp/...`：

```bash
../.venv/bin/python -m scripts.s3_service_rehearsal \
  --service-binary /absolute/trusted/weed \
  --expected-service-sha256 independently-checked-executable-sha256 \
  --output-dir /private/tmp/new-local-s3-attempt \
  --confirm-local-service
```

确认开关允许工具在这份全新本地环境中创建合成资料、删除并恢复该合成对象、覆盖为损坏正文、执行合成资料核验，并最终强制停止这次创建的存储进程以模拟崩溃。它不允许工具操作既有服务或客户桶；命令没有客户端点、数据库、桶名或凭据参数。旧输出拒绝复用，每次重试使用新目录。

服务仅绑定127.0.0.1。master、volume、filer、S3的HTTP/gRPC使用八个动态分配端口；关闭遥测、WebDAV、SFTP、MQ、独立/嵌入IAM和Iceberg/Lance入口。使用 `server` 模式，避免 `mini` 隐式启动管理服务和维护worker。端口预留释放到服务绑定之间仍有竞争窗口，若被其他进程抢占，本次应失败并使用新尝试重跑。

对象数据、合成数据库、身份配置和日志位于本次输出的 `private/`；根和private目录0700，工具创建的身份/配置/日志/摘要文件0600。SeaweedFS也会使用自身按端口生成的本机临时Unix socket；不向长输出路径强行指定socket，避免Unix路径长度限制。服务生成的内部文件遵循其自身权限，由外层0700目录保护。

工具不继承客户DATABASE_URL、OIDC、S3、AWS、代理或签名变量。生成仅本轮使用的S3身份，使用空的本地AWS共享配置，关闭API的云元数据凭据发现。API启用合成OIDC签名及真实JWKS读取，令牌仅在进程内生成使用；不把浏览器登录/刷新/登出列为本工具通过项。

## 实际核验范围

| 检查 | 通过条件 |
| --- | --- |
| service_ready | 可信版本服务启动，签名请求可访问，新建本轮独有桶 |
| oidc_scope | 主/另一租户真实API身份正确，均有documents:view权限 |
| api_upload / stored_content | 通过API上传合成PDF，直接从S3读取相同正文，核对元数据大小/指纹 |
| authorized_download | 授权下载返回原正文与X-Content-SHA256 |
| download_audit | 重复下载各新增独立持久事件，实际主体/客户端/资料版本/指纹和响应审计头一致，原链前缀不变且全链hash有效 |
| anonymous_denied / cross_tenant_denied | 匿名401；有读取权限的另一租户下载404且自己的资料列表为空 |
| missing_object_denied | 只删除本轮对象，真实S3返回NoSuchKey，API404；恢复后再次下载成功 |
| corruption_denied | 缩短正文和等长损坏都被API以409阻断，元数据不变；恢复后下载成功 |
| storage_permission_denied | 真实受限S3身份返回AccessDenied，使用它的独立API对合法业务身份返回503 |
| denied_writes_unchanged | 同一受限API上传和核验均503，资料/版本/审核状态不变，桶内没有新对象 |
| missing_bucket_unavailable | 真实NoSuchBucket导致业务API503，不能当成资料对象缺失 |
| independent_review | 原上传人与核验人不同，存储正常后核验成功，资料版本加一，下载仍正确 |
| service_outage_unavailable | 强制停止本轮存储进程后，API下载和上传均503，已有资料元数据保持原值 |
| services_stopped | 正常联演结束，存储进程和合成身份线程均已退出，独立API随上下文关闭 |

各类被拒绝的下载还须确认原审计链逐字不变，且响应没有成功审计头；另一租户无法查询主租户资料审计。独立核验后再次下载的审计必须使用更新后的资料版本。故障测试只改动本轮新建的合成对象。最终模拟进程崩溃，可能留下未正常闭合的存储文件；这些材料用于诊断，不能复用成恢复已通过的环境，也不能据此声称崩溃恢复能力通过。

## 输出及失败处理

`summary.json` 仅含固定检查状态、固定失败码、服务实现/版本/可执行文件hash、`evidence_scope=local-synthetic-rehearsal` 和 `release_authorized=false`。成功退出0，观测/子进程失败退出1，输入或输出配置无效退出2。失败停止后续检查，保留failed/not_run，服务通过上下文清理；必要时只终止本轮创建的进程组，不触碰其他服务。

`private/` 含合成凭据、数据库、文件正文和进程日志，不能放进Customer Evidence上传包。工具保留这些材料，不自动删除归档、旧尝试或用户文件；如需对外分享，只按既有工件审核流程选择脱敏摘要。摘要没有客户schema，不能重命名为backup/workspace材料或填充对象存储执行回执。

原 `object_storage` 回执仍要求真实保留模式/到期时间、锁定证据、下载审计及跨租户拒绝的引用/hash。这份联演没有验证这些客户事实，也不会生成它们。

## 自动回归

默认离线保护测试不执行二进制、不启动服务：

```bash
../.venv/bin/python -m pytest tests/test_s3_service_rehearsal.py tests/test_storage.py -q
```

真实专项需显式启用及提供已独立核对的本机工具，不接受客户端点：

```bash
RUN_S3_SERVICE_TESTS=1 \
LOCAL_S3_SERVICE_BINARY=/absolute/trusted/weed \
LOCAL_S3_SERVICE_BINARY_SHA256=independently-checked-executable-sha256 \
../.venv/bin/python -m pytest tests/test_s3_service_rehearsal.py -q \
  --basetemp=/private/tmp/new-s3-test-attempt \
  --junitxml=/private/tmp/new-s3-test-results.xml
```

`--basetemp` 也必须全新，pytest会清理复用的basetemp。不要指向项目目录、既有证据或用户目录。专项验证完整业务路径，以及启动就绪检查异常时实际服务进程仍被关闭；默认未启用时这两项会明确skip。
