import type { ScorecardChange } from "./types";

export default function ScorecardEditorStatus({ change, dirty, onOpenGovernance }: {
  change: ScorecardChange | null; dirty: boolean; onOpenGovernance: () => void;
}) {
  const title = !change ? "正在设计新评分卡" : change.status === "draft" ? dirty ? "有未保存修改" : "草稿已保存，尚未提交复核"
    : change.status === "submitted" ? "已提交独立复核，配置只读"
    : change.status === "published" ? "评分卡已发布，配置只读" : "本次变更已驳回，配置只读";
  return <section className="scorecard-editor-status" aria-label="评分卡编辑状态" role="status">
    <div><strong>{title}</strong>
      {change && <span>{change.code} · v{change.candidate_version} · {change.created_by_name}</span>}
      <p>{!change ? "选择指标并配置分箱和相对权重，保存后才能提交治理。"
        : change.status === "draft" ? dirty ? "请先保存设计页修改；变更治理仅能提交已保存配置。" : "下一步进入变更治理提交复核，由独立复核人批准发布；保存草稿不会生效。"
        : change.status === "submitted" ? "等待独立复核；此处不能修改已提交配置，原创建人不能批准自己的变更。"
        : change.status === "published" ? "发布只形成可绑定资产；启用评分卡仍需开发验证、模型绑定与独立审批，不会自动替换现有模型。"
        : "驳回记录保留用于审计。可通过新建重新准备变更，按后端版本与在途变更规则检查。"}</p>
    </div>
    {change && <button type="button" onClick={onOpenGovernance}>查看变更治理</button>}
  </section>;
}
