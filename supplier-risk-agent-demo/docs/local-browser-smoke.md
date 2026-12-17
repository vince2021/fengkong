# 本地试点页面只读检查

`scripts/smoke_local_browser.cjs` 用真实 Chrome 访问正在运行的本机前端及后端，不替换 API 响应。执行前按 README 初始化隔离演示数据库、启动 development/dev 后端及同源代理前端。

```sh
NODE_PATH=<包含 playwright 的 node_modules 目录> \
TEST_BROWSER=<Chrome 可执行文件绝对路径> \
node scripts/smoke_local_browser.cjs
```

默认访问 `http://127.0.0.1:5173/`，可通过 `LOCAL_SMOKE_URL` 指定其他本机端口。脚本只接受 HTTP、127.0.0.1 和根路径，拒绝凭据、查询参数及 fragment。仅允许同源 GET/HEAD；任何其他请求都会中断并导致检查失败。使用全新浏览器上下文，不复用用户登录状态。

检查客商中心、贷后优先队列是否打开，身份、客商、授信台账及汇总接口是否成功返回，并检查页面运行错误及 API 错误响应。 风险总览还会依次打开制造业供应商的自动准入、人工复核和禁入样例，核对页面结论与 API 返回一致，并复跑稳健样例核对证据摘要。只输出计数和固定检查名称，不保存页面正文、企业数据或令牌。失败退出码为 1。

本检查验证页面加载和真实 HTTP 接线，不验证额度金额正确性、审批写入、租户隔离、浏览器视觉布局或完整授信流程。空授信台账也可能通过；通过不能说明已有有效授信样本。它只用于本地开发演示，不产生客户 OIDC、PostgreSQL、恢复验收或生产发布通过证据。

制造业样例逐项核对建议额度和账期的页面展示与接口结果，禁入样例两项均须为零。双模型对照区须展示与接口一致的比较摘要，并明确标出未取得监督指标时的非监督证据状态。

资料包检查通过浏览器点击「下载路演与试点资料包」触发，核对 ZIP 摘要、清单摘要、包内文件清单与各文件的 SHA-256，并对照双模型比较摘要。业务验收模板的六项记录均应为待填写和未执行。检查使用 Python 3 标准库，默认调用 `python3`，可用 `LOCAL_SMOKE_PYTHON` 指定解释器。

实施人员收到原始 ZIP 后，可以在项目目录用同一个检查器离线复核。

```sh
python3 -m scripts.verify_roadshow_package /path/to/roadshow-pilot-package.zip
```

有下载时独立保存的摘要时，可附加 `--expected-package-hash`、`--expected-manifest-hash` 或 `--expected-comparison-hash` 核对来源引用。只提供 ZIP 时，命令检查包内一致性，输出摘要以便交接比对。

风险总览中的「本次资料包下载摘要」可另存为 `roadshow-package-download.json`。将它与 ZIP 分开保留，收到 ZIP 后可直接核对两份摘要。

```sh
python3 -m scripts.verify_roadshow_package /path/to/roadshow-pilot-package.zip \
  --download-receipt /path/to/roadshow-package-download.json
```

如果同时提供单独保存的 ZIP 或清单摘要，两处记录必须一致。

## 评分卡、UAT-05 比较引用与审批来源

按 README 新建隔离演示库，将初始化标准输出保存在 `bootstrap.json`，并启动对应前后端服务。使用同一份初始化报告运行：

```sh
NODE_PATH="/path/to/node_modules" \
LOCAL_SMOKE_URL=http://127.0.0.1:5173/ \
LOCAL_DEMO_BOOTSTRAP_REPORT="$demo_database_dir/bootstrap.json" \
LOCAL_SCORECARD_OUTPUT_DIR="$demo_database_dir/scorecard-journey" \
node scripts/smoke_local_scorecard_journey.cjs
```

如果 Playwright 已能解析其依赖，省略 `NODE_PATH`。如果使用系统 Chrome，可用 `TEST_BROWSER` 指定可执行文件路径。输出目录必须是尚不存在的绝对路径。成功时报告包含五项检查和本机范围；失败时标准错误给出失败阶段，退出码为 1。

检查从已发布评分卡开始，以两笔固定样本分别核对分箱、权重和总分，然后在候选回放中核对同一得分、现行和候选模型版本、准入差异及门禁阻断。最后切换审批人，核对同一关注供应商的申请引用现行模型，确认待会签席位和授信台账状态。浏览器仅放行同源读取及隔离演示评分卡的两次只计算试算请求。报告范围固定为 `local-synthetic-sales-demo`。

UAT-05 在刷新后重新进入「决策规则」，按原比较编号选择历史记录。核对共享快照、两侧实际模型与管线版本、资产和比较证据摘要，并将 `replay-comparison-reference.json` 与后端历史记录逐字段比对。无标签记录只展示稳定性，双方 KS 和混淆矩阵均无结果，门禁仍阻断。`summary.json` 与下载原件保存在输出目录。

## UAT-01 自动准入与独立复算

按 README 初始化**单独的本机演示库**并启动前后端。使用同一份初始化报告和一个尚不存在的绝对输出目录运行：

```sh
NODE_PATH=/path/to/node_modules \
LOCAL_SMOKE_URL=http://127.0.0.1:5173/ \
LOCAL_DEMO_BOOTSTRAP_REPORT="$demo_database_dir/bootstrap.json" \
LOCAL_REPLAY_OUTPUT_DIR="$demo_database_dir/decision-replay" \
node scripts/smoke_local_decision_replay.cjs
```

使用系统 Chrome 时可额外设置 `TEST_BROWSER`。脚本验证对应演示申请、SQLite 与开发身份，随后以风控经理从模型实验室带入稳健制造业样本及固定版本，预检并执行，同号重试，再生成新号重新预检和执行。浏览器只放行同源读取、只读分析和预检，以及脚本显式发起的三次合成决策请求。演练会写入决策留档；审批与额度台账在演练前后保持不变。

成功后，`first-reference.json` 和 `independent-reference.json` 是两次独立执行的浏览器下载原件，`historical-reference.json` 用于核对首次执行的历史下载，`summary.json` 记录检查结果。正式 UAT 仍须使用客户批准的样本、版本和证据留存位置重新执行。

## UAT-03 拒绝、规则命中与零台账

使用同一个隔离演示环境和新的输出目录。沿用上一节的环境变量，将 `LOCAL_REPLAY_OUTPUT_DIR` 改为该目录，执行 `node scripts/smoke_local_decision_replay.cjs reject`。

脚本以有建单权限的客户经理在接入沙箱选择拒绝样本，固定通用模型、管线及规则版本，再预检并执行。核对准入拒绝、建议额度和账期均为零，在实际规则证据中查看 `SR-002 v1` 的命中条件，并确认页面没有建单操作。通过历史查询再次下载引用，逐字段对照首次下载；前后分别查询审批与额度台账，不发送审批写入请求。

`first-reference.json` 与 `historical-reference.json` 是浏览器下载原件；`summary.json` 包含命中条件和决策引用，范围仅限本机合成演练。
