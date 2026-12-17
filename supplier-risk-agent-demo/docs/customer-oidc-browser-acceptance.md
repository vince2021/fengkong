# OIDC 浏览器验收

本入口让交付团队在客户受控 runner 上实际打开平台，验证机构登录与关键访问边界。沿用既有 `customer_evidence_runner`、摄取、签名和发布门禁。通过浏览器检查只构成 OIDC 证据，不单独构成部署、业务全流程或发布批准。

## 客户准备

使用已固定版本的真实平台和真实客户 IdP。runner 需预装 Node、`playwright` 包及其匹配浏览器；本入口不会联网安装软件。`require('playwright')` 必须从该 Node 可解析，受控 runner 可用 `NODE_PATH` 指向预装包。非默认浏览器可通过绝对路径 `CUSTOMER_OIDC_BROWSER_EXECUTABLE` 指定。

从 [配置模板](evidence-templates/customer-oidc-browser-config-v1.json) 生成受控配置，替换全部尖括号占位值，将 `CUSTOMER_OIDC_BROWSER_CONFIG` 设为其绝对路径。文件必须是非符号链接的普通 JSON，最大64 KiB。不要将账号密码写入 JSON、argv 或日志；模板只保存 secret store 注入的环境变量名。 各账号须使用专用登录变量；离线预检和实际浏览器入口均拒绝将证据签名私钥、工作区探针令牌或 GitHub 令牌引用为用户名或密码。预检会区分引用无效与登录材料未注入。

- `app_url`：平台根 origin，必须是非本机 HTTPS。前端回调为 `/auth/callback`，退出回调为 `/auth/logout-callback`，`/api/v1` 必须由平台同源代理。
- 前端 OIDC 构建的 `VITE_API_BASE_URL` 必须为 `/api/v1` 或不设置；错误值会在登录初始化时显示配置错误，不能通过更换为绝对 URL 绕过。调整反向代理及构建配置后重新构建部署。
- 前端业务 API 请求和下载不自动跟随 HTTP 重定向（开发模式同样适用）；代理须直接处理规范路径并返回业务响应。出现连接或重定向错误时检查代理和后端接线，不通过放开重定向绕过检查。浏览器不会区分网络异常与重定向拒绝，须结合受控代理日志排查。
- `issuer`：与前后端配置和 discovery 返回一致的 issuer（本入口使用不带末尾斜杠的规范值）；authorization/token/logout endpoint 必须处于该 issuer 的 origin，无 query、fragment 或账号信息。平台 origin 与 issuer origin 必须不同。
- `client_id`：真实前端 public client，使用 code flow、PKCE S256，允许上述两个精确回调。token 的 audience、issuer、客户端及租户成员授权仍由真实后端验证。
- `environment`：环境的脱敏 opaque 引用，不写 URL、目录或凭据。client、subject、tenant 和执行编号使用不超过128字符的字母数字、点、下划线、冒号或连字符引用。
- 对内置和自定义适配器，摄取及发布就绪检查均要求报告的 `environment` 和 `test_run_id` 使用上述引用格式；不得填入地址、路径、对象或带空白的文本。指定客户执行编号时，`test_run_id` 还须与该编号完全一致。
- 三个账号必须有不同 subject；operator 为主租户单一 `risk_manager`，limited 为主租户单一 `relationship_manager`，other_tenant 为另一租户单一 `risk_manager`。账号、客户端和租户成员关系需已登记，脚本不会创建它们。
- 两个租户都需预先准备当前账号可读取的客商，并各有一个对方不存在的客商业务 ID。使用双方均有的同名 ID 不能证明跨租户404，因此本入口拒绝以此替代隔离证据。
- selectors 是 issuer 页面上账号、密码和提交控件的 CSS 选择器。入口仅支持 issuer 单源、单步表单；MFA、验证码、跨源联邦、iframe 或特殊退出页应使用客户定制适配器，保留同等验证范围，不绕过认证。

`refresh_timeout_seconds` 为真实刷新等待窗口（1—3600秒）。IdP 必须向这个客户端发放 refresh token，必要时配置 `offline_access`；选择可在验收窗口自然刷新、符合客户策略的 token 生命周期。入口等待实际时间并重新加载页面触发现有刷新逻辑，不修改浏览器时钟、token 过期时间或 storage 里的会话值。外层 runner 的总 timeout 还需覆盖三个登录、刷新窗口及失败超时；例如刷新180秒时可配置总600秒，不能以运行时间不够为由手工填通过。

## 接入既有 runner

在既有 runner 配置的 `adapters.oidc` 中使用绝对脚本路径；示例须替换为受控 runner 的实际路径：

```json
{
  "argv": ["node", "/absolute/project/scripts/customer_oidc_browser_adapter.cjs"],
  "timeout_seconds": 600
}
```

将 `CUSTOMER_OIDC_BROWSER_CONFIG`、模板引用的六个凭据变量以及必要的 `NODE_PATH` 注入该 runner；其他 workspace/backup、签名和信任配置继续使用 [试点 Runbook](customer-pilot-release-runbook.md#30-在客户受控-ci-执行适配命令并摄取本次输出)。runner 会注入输出文件、target、tenant 和当前 execution ID，OIDC 输出中的 `test_run_id` 使用这个 ID。每次输出独占创建、权限0600，不覆盖旧尝试；非零退出或任一失败项会阻断后续摄取。

开始前运行既有离线预检：

```bash
../.venv/bin/python -m scripts.customer_evidence_runner \
  --check-config --config /absolute/customer-runner.json
```

内置入口会额外列出 `oidc_browser_*` 检查：CJS绝对路径和调用格式、浏览器配置普通文件/64KiB上限、HTTPS地址、三账号角色/租户、三组凭据是否注入、选择器、刷新与总timeout，以及Playwright/同版本core包的入口文件、浏览器文件与执行权限。预检使用runner配置的租户和执行范围，不相信继承环境中的同名范围变量。签名私钥不会传给适配进程，也不能用作浏览器密码引用。

包查找只读取脚本目录祖先的 `node_modules` 和绝对 `NODE_PATH`，支持解析安装目录的符号链接；不执行Node、npm、JavaScript、客户适配程序或网络探针。浏览器可使用显式绝对路径；未指定时按所安装core的 `browsers.json` 定位匹配revision的Chromium headless shell，支持常见macOS/Linux/Windows布局、`PLAYWRIGHT_BROWSERS_PATH`（绝对目录或`0`）、系统默认缓存。非标准布局或带平台revision override时请指定显式浏览器路径。检查文件不证明工具代码完整性、Node版本兼容、系统库、CSS选择器有效或真实登录成功；这些由后续实际运行验证。`status=configured` 仍是配置诊断，不能作为客户证据或发布批准。

如果 `oidc_browser_<身份>_credential_reused` 阻断，请检查这些身份是否被注入了完全相同的一对用户名和密码。不同的 secret 名称也可能取到相同值。预检只报告受影响的身份类型，不打印用户名或密码；内置浏览器也会在启动前拒绝同一对凭据。为三个身份配置独立测试账号后重跑检查，仍须实际登录才能确认 subject、租户和角色。

使用仓库根 `.github/workflows/customer-evidence.yml` 时，将浏览器配置纳入客户批准的所选commit，在受保护environment设置 `CUSTOMER_OIDC_BROWSER_CONFIG_PATH`，值为相对仓库根的普通文件路径。CI会像runner配置/信任目录一样检查该文件属于所选Git blob、字节一致且路径无符号链接/穿越；check模式不创建副本，execute模式仅给适配器提供已核验字节的0600临时副本，执行后清理，不上传配置。

该工作流已映射模板六个固定secret：`CUSTOMER_OIDC_OPERATOR_USER`、`CUSTOMER_OIDC_OPERATOR_PASSWORD`、`CUSTOMER_OIDC_LIMITED_USER`、`CUSTOMER_OIDC_LIMITED_PASSWORD`、`CUSTOMER_OIDC_OTHER_USER`、`CUSTOMER_OIDC_OTHER_PASSWORD`。用户名同样通过secret注入。预装工具可用environment variable `CUSTOMER_OIDC_NODE_PATH`、`CUSTOMER_OIDC_BROWSER_EXECUTABLE`、`CUSTOMER_OIDC_BROWSERS_PATH` 指定，分别映射到 `NODE_PATH`、浏览器路径和 `PLAYWRIGHT_BROWSERS_PATH`。工作流不自动安装Node/Playwright/浏览器，也不替客户配置这些值或environment reviewers。自定义secret名称或MFA入口继续使用客户维护的来源流程，不把凭据写进已提交配置。

| 检查项 | 实际观测范围 |
| --- | --- |
| login | 真按钮跳转、issuer 表单登录；页面自身先成功请求同源 `/api/v1/auth/me`，随后独立检查 subject、tenant、client 和单一角色与配置相符 |
| pkce_callback | 实际 authorize、callback、token POST 间的 state/code、client、redirect_uri，以及 verifier 的 SHA-256 与 S256 challenge 一致 |
| token_refresh | 真实 refresh grant 返回200、access token 更新、随后 `/auth/me` 返回200 |
| role_matrix | risk_manager 读取审计200、relationship_manager 读取审计403，同时后者读取客商200；仅覆盖这组代表性权限 |
| tenant_isolation | 两个租户先读取各自客商200，再双向读取对方独有业务 ID 均404；仅覆盖客商读取边界 |
| logout | 真退出请求和退出回调、本地会话删除、登录按钮重新显示、无 bearer 的 `/auth/me` 返回401 |

退出检查先观测 IdP 退出端点的实际导航响应。非成功或重定向的响应会立即记录为 `provider_response` 失败，不继续等待回调；成功响应后仍须观察真实返回、回调、本地会话清除和匿名 401。

logout 不证明已签发 access token 被撤销，也不证明所有其他应用的 IdP SSO 会话失效。上述 GET 不创建或更新业务数据；真实登录可能在客户 IdP 中产生正常登录审计。失败输出仅包含固定阶段码，未执行项为 `not_run`；不保存 HAR、截图、账号密码、token、URL 查询或原始响应。客户需在受控日志中定位具体 IdP/代理原因。 runner 的阻断摘要会从本租户、本次 `test_run_id=execution_id` 的失败输出中，仅保留六个已知检查项的失败/未执行名称和固定修复建议；旧执行编号、演练schema、未知状态或不安全文件不作为本次诊断。摘要不复制原始错误、账号、会话信息或浏览器响应，也不生成成功证据。先保留摘要并核对客户受控日志，修复后以新执行编号和全新目录重跑；OIDC失败时后续workspace/backup不会启动。

受控 Runner 的阻断摘要会在本次运行的结构化结果明确标记退出失败时，保留已知步骤并给出固定交接建议。身份提供方拒绝响应交给客户身份管理员；未回到平台或未观察到退出回调，由客户身份管理员与平台接入负责人核对；本地会话和匿名 401 分别交给平台接入与 API 负责人。未知步骤只给通用排查建议，摘要不包含页面状态或会话信息。 Customer Evidence 工作流的步骤摘要也显示已知退出环节和固定处理建议，可直接分派值班待办；它不引用适配器自带的建议内容。

登录失败的原始诊断可能包含固定枚举 `login_ui_state`，用于识别同源 API 配置错误；退出失败时可能包含固定枚举 `logout_failure_step`，点击阶段还可能包含 `logout_ui_state` 和会话存储条目存在与否的布尔值 `logout_session_present`；不会写入页面正文或会话内容。读取页面失败时该布尔值为 false，不能据此证明存储中没有会话。摄取仍只保留合同字段，这些诊断不构成通过证据。

## 本地可重复演练

本地脚本启动仅绑定127.0.0.1的合成 IdP、经完整 Alembic 迁移的临时 SQLite API，以及真实 Vite 前端。RSA/JWKS、一次性 authorization code、S256 校验和 refresh token 轮换在本地夹具中执行；它不是商业 IdP 的认证实现。前后端均运行 OIDC 模式，不使用 dev token、网络 mock 或注入 access token。每次演练隔离数据库、随机端口和合成密码；结束会停止服务并清理自建临时运行目录，保留指定目录中的脱敏结果。

在项目根目录运行（输出目录必须不存在，依赖由操作人员预装）：

```bash
../.venv/bin/python -m scripts.oidc_browser_rehearsal \
  --output-dir /absolute/new-local-rehearsal-directory \
  --node /absolute/node \
  --browser-executable /absolute/chromium
```

要同时验收 PostgreSQL 下的登录、权限与租户隔离，在命令后加 `--postgres-bin-dir "$(pg_config --bindir)"`（使用已安装的 PostgreSQL 工具）。该选项新建仅监听私有 Unix socket 的临时集群，核对实际实例身份，迁移到 head 并执行结构检查后才写入合成样本。它不接受外部连接串；退出时先停止前后端和专属数据库，再保留结果。`summary.json.database` 标明实际方言、迁移与清理结果。默认仍使用 SQLite。

可选 `--scenario deny-refresh`、`deny-logout`、`wrong-tenant`、`wrong-password`、`invalid-api` 或 `api-redirect` 验证真实浏览器失败保护。`invalid-api` 使用不兼容的合成前端配置，检查页面提示及合成 IdP 未收到授权请求；`api-redirect` 使用本机合成 API 的 302 和跳转目标计数，检查浏览器未访问目标。成功演练退出0，观测失败退出1，启动/依赖错误退出2。`deny-logout` 使用合成 IdP 的实际 503，验证浏览器在已收到拒绝响应时记录固定诊断，不等外层执行超时。负向演练应失败，不得把它们输出改成成功。自动验证入口为：

```bash
RUN_OIDC_BROWSER_TESTS=1 ../.venv/bin/python -m pytest tests/test_customer_oidc_browser_adapter.py -q
```

可用 `OIDC_TEST_NODE`、`OIDC_TEST_BROWSER_EXECUTABLE` 指定工具，`NODE_PATH` 指定预装 Playwright。设置 `OIDC_TEST_POSTGRES_BIN="$(pg_config --bindir)"` 同时运行 PostgreSQL 正常路径，否则该变体单独跳过。默认测试只运行离线合同与 schema 隔离检查，显式跳过真实浏览器，不把跳过算通过。 成功场景在直接运行演练命令和启用浏览器测试时，都将原始浏览器输出交给试点和生产的严格摄取。两边必须按演练范围拒绝、核对输入 SHA-256，且只留下诊断清单；否则演练整体不通过。两个清单分别保存在输出目录的 `intake-pilot/` 和 `intake-production/`，`summary.json` 的 `intake_boundary` 记录检查结果。

本地结果是 `oidc-browser-rehearsal-v1` / `evidence_scope=local-synthetic-rehearsal`，与客户 `oidc-e2e-evidence-v1` 不同，现有摄取器拒绝作为客户通过证据。本地演练不能证明真实客户 IdP、MFA、TLS、生产 PostgreSQL、对象存储、SLA 或远端 CI 已验收；这些仍需在客户环境实际执行并沿原门禁复核。

客户 OIDC、备份及工作区成功证据合同不接受根字段 `evidence_scope`。带本机演练范围标记的材料即使改写为客户 schema，摄取及 readiness 仍返回 `customer_evidence_scope_not_supported`；不得删除范围标记、改写 schema 或重新签名来冒充客户执行，应在批准的客户环境重新实际验收。原始本机演练文件须保留原样。该检查无法识别所有伪造材料，真实来源、固定执行身份、签名及独立复核仍按既有流程核验。
