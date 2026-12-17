# 本机资料门禁浏览器验收

要在全新本机环境一次完成注册到台账，可直接运行下列命令。该入口会创建私有 PostgreSQL 集群、应用迁移、生成样本、启动本机 API 和浏览器前端，完成后停止服务。先安装 PostgreSQL、Node、前端依赖和 Playwright Chromium。输出路径必须是源码树外的新目录：

```sh
NODE_PATH=<playwright 所在 node_modules> \
../.venv/bin/python -m scripts.local_credit_journey \
  --output-dir <私有父目录下的新目录> --pg-bin <PostgreSQL bin 绝对路径> --node <Node 绝对路径>
```

可用 `--browser-executable` 指定 Chromium 绝对路径。完成后查看 `summary.json` 和 `browser.json`；失败时查私有 `execution.log`，并确认 `cluster_stopped`。运行目录保留合成申请及数据库，摘要不是客户证据。下文的分段命令供已有隔离环境时使用。

按 [本机 PostgreSQL 指南](local-postgres-acceptance.md) 启动仅 Unix socket 的专用集群并迁移验收库 `platform_local`。保持 `DATABASE_URL`、`APP_ENV=development`、`AUTH_MODE=dev`、`AUTO_CREATE_SCHEMA=false`，并让本地附件目录也位于同一私有目录下：

```sh
export STORAGE_BACKEND=local LOCAL_STORAGE_PATH=<private-dir>/uploads
../.venv/bin/python -m scripts.prepare_local_credit_journey --private-root <private-dir>
```

该命令在真实决策及审批 API 中新建一笔合成申请，停在注册环节，保存私有 `fixture.json`。不清空原有业务记录。需要新样本时另指定 `--fixture-name second-fixture.json`。如果失败且留下空文件，先保留本次记录并检查是否已写入测试数据；用新文件名重新准备。不要用客户库或已有生产数据的集群。

启动同一数据库的独立本机开发后端，设置 `LOCAL_STORAGE_PATH=<private-dir>/uploads`、`STORAGE_BACKEND=local`；启动开发认证的 Vite 同源代理前端，例如 5175 → 8001。再执行：

```sh
NODE_PATH=<playwright 所在 node_modules> \
TEST_BROWSER=<Chrome 可执行文件> \
CONFIRM_LOCAL_DOCUMENT_BROWSER=1 \
LOCAL_SMOKE_URL=http://127.0.0.1:5175/ \
LOCAL_DOCUMENT_FIXTURE=<private-dir>/fixture.json \
node scripts/smoke_local_document_gate.cjs
```

脚本通过页面填写注册联系人，分别检查缺资料和上传后待核验时门禁按钮禁用。上传营业执照、近三年审计报告和征信授权书后，切换独立风控身份，按编号重新打开同一申请，对每份资料完成五项检查。再切回客户经理重新打开申请，执行两次资料门禁，最终进入 approval_submit。核对上传绑定申请、核验状态及上传人与核验人不同。文件正文明确标记为本机合成数据。

随后从「已通过的资料门禁」分别下载初始资料和补件引用，将申请编号、历史版本、检查时间及摘要与数据库落盘后由审批 API 返回的快照逐项核对。下载件用于 UAT-02 定位原记录，不包含附件或核验人员明细。

只接受本机 PostgreSQL、development/dev、迁移 head 环境；页面仅允许指定申请推进、上传，以及本次识别到的资料核验请求，其他写入/外部请求阻断。证据只输出固定检查项和计数，不输出资料正文或凭据。

失败可能已经注册、上传或核验。脚本可从 document_upload 恢复，复用尚未核验资料；不自动撤销记录，不支持核验一部分后的盲目重跑。先检查实际状态，连续验收应使用新的专用库与样本。输出 initial_stage 区分新样本与恢复执行。

申请创建和来源决策由真实 API 前置准备。如果要继续验证同一申请，保留前后端和数据库，将上面生成的同一 `fixture.json` 作为 [审批交付脚本](local-approval-browser.md) 的 `LOCAL_APPROVAL_FIXTURE`，从 approval_submit 继续到评级、会签和贷后台账。两份输出分别记录，后半段失败时保留已写入的数据。客户 OIDC、真实数据、客户存储及正式验收仍需独立执行。

已准备全新注册申请且希望一次运行两段时，使用以下入口替代两个分段命令：

```sh
NODE_PATH=<playwright 所在 node_modules> \
CONFIRM_LOCAL_CREDIT_JOURNEY=1 \
LOCAL_SMOKE_URL=http://127.0.0.1:5175/ \
LOCAL_CREDIT_JOURNEY_FIXTURE=<private-dir>/fixture.json \
node scripts/smoke_local_credit_journey.cjs
```

此入口仍需要先按上文启动本机隔离 PostgreSQL、API 和前端。它固定一份申请配置，资料验收通过后再启动审批交付，并在成功时输出同一份本机摘要。失败摘要指出主阶段和可用的脚本子步骤；后续不再运行，也不会回滚前一阶段的实际写入。已开始补件或审批的样本只能按对应分段脚本排查；完整路径请另准备新申请。摘要始终标为本机合成演练，不授予发布权限。
