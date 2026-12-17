# 本机授信审批交付浏览器验收

按 `local-postgres-acceptance.md` 创建私有集群，另建一个全新的专用 PostgreSQL 库并迁移 head。配置 development/dev、关闭自动建表、`DATABASE_URL` 指向新库，不能指向现有或客户库。

以下准备代码会调用黄金路径的清理逻辑，只能在新建专用库执行。替换 `<private-dir>` 后，在项目目录用虚拟环境 Python 执行。它通过真实 API 完成资料、评级与授信建议，拦截第一次会签请求之前的调用，保留未会签的最终策略申请，不创建授信台账。

```python
import json
import os
import unittest
from pathlib import Path
from backend.database import SessionLocal
from backend.tenant_registry import seed_development_tenant_registry
from scripts.seed_counterparties import seed_development_counterparties
from scripts.seed_indicators import seed_from_pool_json
from scripts.seed_rule_center import seed_all
from tests.test_golden_path import CorporateCreditGoldenPathScenario

entry_stage = os.getenv("LOCAL_APPROVAL_ENTRY_STAGE", "final_strategy")
assert entry_stage in {"approval_submit", "final_strategy"}

with SessionLocal() as session:
    seed_development_tenant_registry(session)
    seed_development_counterparties(session)
    seed_from_pool_json(session)
    seed_all(session=session)

class Prepared(Exception):
    pass

class ApprovalFixture(CorporateCreditGoldenPathScenario, unittest.TestCase):
    def advance(self, case, headers, payload):
        if entry_stage == "approval_submit" and case["current_stage"] == entry_stage:
            assert not case.get("credit_facility")
            Path("<private-dir>/approval-fixture.json").write_text(json.dumps({
                "case_id": case["case_id"], "entry_stage": entry_stage,
                "requested_limit": 123456.78, "requested_term_days": 45}))
            raise Prepared()
        return super().advance(case, headers, payload)

    def request(self, method, path, headers, **kwargs):
        if entry_stage == "final_strategy" and method == "POST" and path.endswith("/signoffs"):
            case = super().request("GET", path.rsplit("/", 1)[0], self.risk)
            assert case["current_stage"] == "final_strategy"
            assert not case.get("credit_facility")
            Path("<private-dir>/approval-fixture.json").write_text(json.dumps({
                "case_id": case["case_id"], "proposal": case["data"]["credit_proposal"]}))
            raise Prepared()
        return super().request(method, path, headers, **kwargs)

scenario = ApprovalFixture("test_pinned_decision_to_approved_facility")
scenario.storage_root = "<private-dir>/approval-uploads"
scenario.setUp()
try:
    scenario.test_pinned_decision_to_approved_facility()
except Prepared:
    print("Local approval browser fixture ready")
else:
    raise RuntimeError("Expected to stop at configured entry stage")
finally:
    scenario.doCleanups()
```

使用同一数据库及 uploads 路径启动独立开发后端，例如 8001，再启动同源代理前端，例如 5175，明确 `VITE_AUTH_MODE=dev VITE_API_BASE_URL=/api/v1 VITE_API_PROXY_TARGET=http://127.0.0.1:8001`。

```sh
NODE_PATH=<playwright 所在 node_modules> \
TEST_BROWSER=<Chrome 可执行文件> \
CONFIRM_LOCAL_APPROVAL_BROWSER=1 \
LOCAL_SMOKE_URL=http://127.0.0.1:5175/ \
LOCAL_APPROVAL_FIXTURE=<private-dir>/approval-fixture.json \
node scripts/smoke_local_approval_delivery.cjs
```

脚本检查 PostgreSQL、development/dev、head 及 fixture 建议匹配，拒绝已完成申请。浏览器仅允许指定申请的会签和最终提交写入，其他写入和外部请求被拦截。通过页面切换独立演示身份完成会签，将建议额度审慎下调一分钱并填写调整原因、保留建议账期，完成策略，然后点击交付入口到贷后；核对分位金额能通过浏览器步长校验、交付摘要精确显示、只有一笔授信、批准条款和来源决策保持。

交付成功后，脚本用同一开发审批身份和原始请求正文，单独向同一申请重放一次最终提交。要求返回 409（审批流程已经终止），并回读审批和台账，确认行版本、审批数据（含会签和批复）及唯一台账完全不变。结果记录 `final_submit_replay_status` 和 `final_submit_replay_conflict_without_state_change`。这验证成功响应之后的顺序重试，不验证并发写入或多笔台账时的界面。

输出 `signoffs_in_this_run` 区分本次会签数量与已有会签。失败可能已经完成部分会签，允许保留记录后继续；已完成申请不能重跑。连续全链验证必须准备新申请，不能把分段恢复表述为单次完整通过。

默认准备到最终会签之前。若准备样本时设置 `LOCAL_APPROVAL_ENTRY_STAGE=approval_submit`，则停在发起审批之前，浏览器还会填写带分位的申请额度、45 天账期，提交申请、选择 general 模型、形成可信评级和额度建议，再完成会签与交付。脚本核对申请要素的实际响应及评级记录与建议的关联；相应模式会在 checks 中增加四个 UI 检查。不要手工给已在其他阶段的 fixture 改 entry_stage 来绕过前置条件。

要从注册连续验收到台账，先完成[资料门禁浏览器验收](local-document-browser.md)，再用同一服务和同一个 `fixture.json` 运行本脚本。会签待办时确认页面未提供提交最终策略的操作；会签全部完成后、提交最终策略前再次检查台账为零。最终分别回读审批和台账，核对持久化会签、批准额度和账期；如前一段保存了两道门禁快照，还要逐项确认它们未被后续审批覆盖。只有两段均通过且针对同一申请，才可以记录本机连续验收通过。

资料上传、独立核验及更早的申请注册仍由真实 API 准备。使用合成数据和开发身份，不证明客户 OIDC、HTTPS、实际授权或生产发布验收。结束后停止本轮前后端进程，保留证据与合成台账。
