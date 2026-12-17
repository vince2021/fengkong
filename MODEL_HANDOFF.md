# 供应商风险评级与授信平台交接 · 2026-12-17

当前分支为 `feature/indicator-factory`，上次推送基线为 `db30f6d`。本次按用户要求保存并推送迁移快照。原持续开发目标已暂停，接手时先确认用户新的工作安排。此前约定每阶段验证、记录结果并回顾产品主线，后续提交和推送按用户新的指示执行。

## 建议阅读顺序

1. 进入 `supplier-risk-agent-demo`，阅读 [README](supplier-risk-agent-demo/README.md) 和 [产品路线图](supplier-risk-agent-demo/docs/product-market-readiness-roadmap.md)。主要产品是面向客户试点的企业评级、准入、额度及账期平台，支持前端指标配置、分箱、评分卡权重、规则编排、模型回放和版本治理。
2. 从 [阶段记录](supplier-risk-agent-demo/docs/production-baseline-progress.md) 末尾倒读第 810–823 阶段。该文件是历次开发和验证的主要索引。历史临时路径可能失效，需要时重新运行验收。
3. 阅读 [客户试点手册](supplier-risk-agent-demo/docs/customer-pilot-release-runbook.md)、[材料交接清单](supplier-risk-agent-demo/docs/customer-evidence-handoff-checklist.md) 和 [试点实施映射](supplier-risk-agent-demo/docs/customer-pilot-implementation-map.md)。GitHub 工作流位于仓库根目录 `.github/workflows/`。

## 目前可验证的范围

- React 工作区在 `frontend/src`，FastAPI 服务和数据访问在 `backend`，迁移在 `migrations`。从客商资料、评级与规则、授信申请到独立会签和台账是主要业务路径。模型实验室支持五个分区，审批页显示申请条款与模型建议的差异。
- 本机已运行隔离 PostgreSQL 17、合成身份服务配合 Chrome、备份恢复和授信交付。第 822 阶段有 180 项业务测试、750 项子测试、9 项备份测试和六项浏览器检查。各阶段结果对应当时版本，迁移时只重核最后阶段，不代表本提交已通过完整 CI。
- 运营台预检待办只显示当前批次中摘要与必需明细一致的已知项目。入口在 `backend/release_readiness.py`、`frontend/src/OperationsCenter.tsx` 和 `frontend/src/releaseEvidenceRemediation.ts`。最近一轮后端 89 项、前端 21 项通过，应用和 Node 两个 TypeScript 项目检查通过。尚未在真实客户页面验收。

## 接手后的优先事项

1. 在独立检出中核对目标提交和工作区状态，按 README 安装依赖。先核查 `scripts.local_credit_journey`、`scripts.local_postgres_acceptance --include-backup` 和 `scripts.oidc_browser_rehearsal` 的帮助与环境条件。每次使用新的隔离输出目录，避免覆盖历史证据。
2. 客户尚未提供受控接入材料。待可用时先执行静态预检，再核对受保护工作流、租户、提交、发布批次、独立信任摘要和实际执行编号。外部身份服务、远端空库恢复、真实证据摄取、独立签收与双来源复验均待受控实测。执行前确认恢复目标为空并取得对应授权。
3. 客户材料未齐时可先验证运营台在窄屏和不同身份下的失败指引。优先保证业务人员能解释评级、额度、账期和阻断原因。保持本地演练标识，不将其计入客户验收或发布授权。

原始对话、私有配置、客户资料和运行目录保留在本机。换模型时可先提供本文件和阶段记录，再按需选取本机记录。
