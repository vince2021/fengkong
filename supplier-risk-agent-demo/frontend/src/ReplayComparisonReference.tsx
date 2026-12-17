import type { RuleCenterReplayComparison } from "./types";

type ReferenceSource = Pick<RuleCenterReplayComparison,
  "id" | "dataset_snapshot_id" | "dataset_snapshot_hash" | "assets_hash" | "evidence_hash" | "evidence_level" |
  "champion_model_key" | "champion_model_version" | "champion_pipeline_code" | "champion_pipeline_version" |
  "challenger_model_key" | "challenger_model_version" | "challenger_pipeline_code" | "challenger_pipeline_version">;

export function buildReplayComparisonReference(comparison: ReferenceSource) {
  return {
    schema_version: "replay-comparison-reference-v1",
    scope: "comparison_reference_only",
    comparison_id: comparison.id,
    evidence_level: comparison.evidence_level,
    snapshot: { id: comparison.dataset_snapshot_id, sha256: comparison.dataset_snapshot_hash },
    champion: {
      model: { key: comparison.champion_model_key, version: comparison.champion_model_version },
      pipeline: { code: comparison.champion_pipeline_code, version: comparison.champion_pipeline_version },
    },
    challenger: {
      model: { key: comparison.challenger_model_key, version: comparison.challenger_model_version },
      pipeline: { code: comparison.challenger_pipeline_code, version: comparison.challenger_pipeline_version },
    },
    digests: { assets_hash: comparison.assets_hash, evidence_hash: comparison.evidence_hash },
  };
}

export function ReplayComparisonReference({ comparison }: { comparison: ReferenceSource }) {
  const reference = buildReplayComparisonReference(comparison);
  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(reference, null, 2) + "\n"], { type: "application/json" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "replay-comparison-reference.json";
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <details className="comparison-frozen-reference">
    <summary>查看固定快照与比较引用</summary>
    <dl>
      <dt>比较编号</dt><dd>{reference.comparison_id}</dd>
      <dt>共享样本快照</dt><dd>{reference.snapshot.id}</dd>
      <dt>快照摘要</dt><dd>{reference.snapshot.sha256}</dd>
      <dt>解析资产摘要</dt><dd>{reference.digests.assets_hash}</dd>
      <dt>比较证据摘要</dt><dd>{reference.digests.evidence_hash}</dd>
    </dl>
    <p>两个模型使用同一快照。下载件只用于定位本条记录和核对版本及摘要；原始门禁、例外处理和最终发布审批各自留档。</p>
    <button type="button" className="secondary-button" onClick={download}>下载比较引用</button>
  </details>;
}
