import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { buildReplayComparisonReference, ReplayComparisonReference } from "./ReplayComparisonReference";

it("exports only the selected comparison's frozen references without turning unlabeled evidence into a supervised result", () => {
  const comparison = {
    id: "comparison-history", dataset_snapshot_id: "snapshot-history", dataset_snapshot_hash: "a".repeat(64),
    assets_hash: "b".repeat(64), evidence_hash: "c".repeat(64), evidence_level: "unlabeled" as const,
    champion_model_key: "incumbent", champion_model_version: "1.3", champion_pipeline_code: "p1", champion_pipeline_version: "7",
    challenger_model_key: "candidate", challenger_model_version: "2.0", challenger_pipeline_code: "p2", challenger_pipeline_version: null,
    tenant_id: "private-tenant", asset_snapshot: { input: "private-record" },
    metrics: { segments: ["private-segment"] }, latest_exception: { reviewer: "private-reviewer" },
  };
  expect(buildReplayComparisonReference(comparison)).toEqual({
    schema_version: "replay-comparison-reference-v1", scope: "comparison_reference_only",
    comparison_id: "comparison-history", evidence_level: "unlabeled",
    snapshot: { id: "snapshot-history", sha256: "a".repeat(64) },
    champion: { model: { key: "incumbent", version: "1.3" }, pipeline: { code: "p1", version: "7" } },
    challenger: { model: { key: "candidate", version: "2.0" }, pipeline: { code: "p2", version: null } },
    digests: { assets_hash: "b".repeat(64), evidence_hash: "c".repeat(64) },
  });
  const html = renderToStaticMarkup(<ReplayComparisonReference comparison={comparison} />);
  expect(html).toContain("下载比较引用");
  expect(html).toContain("comparison-history");
  expect(html).not.toContain("private-");
});
