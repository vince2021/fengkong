# 真实 PostgreSQL 额度交易浏览器演练

`scripts/smoke_local_credit_transactions.cjs` 用真实 Chrome、Vite 代理和业务后端提交一分钱合成占用、再一分钱回款，以核对实际记账精度与页面显示。审批前置样本通过共享黄金路径的真实 API 准备；这不是浏览器完整审批验收。

前置条件：按 `local-postgres-acceptance.md` 建立私有集群，再新建专用 `platform_browser_local` 数据库并迁移到 head。不要使用客户库或已有业务库。将环境 `DATABASE_URL` 指向这个新库，设置 `APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false`，在项目目录执行下面的 Python 样本准备代码（**会清理所连接库的业务数据**，只允许在新建专用库运行）：

```python
import json
import unittest
from pathlib import Path
from backend.database import SessionLocal
from backend.tenant_registry import seed_development_tenant_registry
from scripts.seed_counterparties import seed_development_counterparties
from scripts.seed_indicators import seed_from_pool_json
from scripts.seed_rule_center import seed_all
from tests.test_golden_path import CorporateCreditGoldenPathScenario

with SessionLocal() as session:
    seed_development_tenant_registry(session)
    seed_development_counterparties(session)
    seed_from_pool_json(session)
    seed_all(session=session)

class BrowserFixture(CorporateCreditGoldenPathScenario, unittest.TestCase):
    pass

scenario = BrowserFixture("test_pinned_decision_to_approved_facility")
scenario.storage_root = "<private-dir>/browser-uploads"
result = unittest.TestResult()
scenario.run(result)
assert result.wasSuccessful(), "Browser fixture workflow failed"
Path("<private-dir>/browser-fixture.json").write_text(json.dumps(scenario.completed_workflow))
```

使用同一数据库和 uploads 路径启动独立后端，例如 8001；再启动开发认证前端，例如 5175，API 基址为 `/api/v1`，代理目标为该后端。使用空浏览器上下文，默认角色 dev-manager。样本库应仅包含这笔授信，脚本会核对 fixture 的台账 ID、审批 ID、批准额度和账期，并拒绝非 PostgreSQL、非开发认证或未迁移至 head 的后端。

```sh
NODE_PATH=<playwright 所在 node_modules> \
TEST_BROWSER=<Chrome 可执行文件> \
CONFIRM_LOCAL_CREDIT_BROWSER=1 \
LOCAL_SMOKE_URL=http://127.0.0.1:5175/ \
LOCAL_CREDIT_FIXTURE=<private-dir>/browser-fixture.json \
node scripts/smoke_local_credit_transactions.cjs
```

只允许本机 HTTP 根路径目标；页面外部请求与其他写入均被拦截。仅允许 fixture 台账的两次一分钱交易，使用本次生成的独立交易号。脚本核对成功回执、成功提示、重载后的页面已用/可用额度及 API 余额、账期保持一致、每号一笔流水，最终余额恢复为零。通过后仍保留两笔合成交易，可再次执行；没有自动删除流水。

中途失败可能已经记账，不得直接反复运行。先核对错误阶段与实际台账；如需复位，只在本轮专用合成库通过独立标识的回款恢复余额，保留原流水。脚本只输出固定阶段、状态与计数，不输出页面正文或凭据。

该演练不验证浏览器审批、OIDC、TLS、客户数据库、真实资金或客户授权流程，也不替代备份恢复和正式发布门禁证据。

## UAT-06 贷后预警闭环与引用

使用上述黄金路径在**新建专用库**准备一笔已生效的合成授信，另存其 fixture。此脚本也支持迁移至 head 的隔离 SQLite 开发库。启动同源前后端后运行：

```sh
NODE_PATH=<playwright 所在 node_modules> \
TEST_BROWSER=<Chrome 可执行文件> \
CONFIRM_LOCAL_FACILITY_ALERT=1 \
LOCAL_SMOKE_URL=http://127.0.0.1:5175/ \
LOCAL_CREDIT_FIXTURE=<private-dir>/browser-fixture.json \
LOCAL_ALERT_OUTPUT_DIR=<private-dir>/alert-review \
node scripts/smoke_local_facility_alert.cjs
```

输出目录必须是尚不存在的绝对路径。脚本定位唯一台账，核对来源申请及决策摘要，由风控经理登记一笔合成回款事件、确认预警并选择持续监控闭环。浏览器只放行三次匹配本轮样本的写入。刷新后由审计人员复核关联资料和处置留痕，核对三个审计事件，并将 `facility-alert-reference.json` 与持久化预警、台账和申请编号逐字段比对。金额、余额、账期和额度流水保持不变。

验收报告为 `summary.json`。中途失败可能已登记或闭环合成事件，先按失败阶段检查实际记录。报告只用于本机演练，不计入客户验收或发布审批。
