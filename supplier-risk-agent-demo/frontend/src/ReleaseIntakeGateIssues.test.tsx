import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { ReleaseIntakeGateIssues } from "./ReleaseIntakeGateIssues";
import type { ReleaseReadiness } from "./types";

it("shows target-specific remediation without exposing unrecognized diagnostics", () => {
  const readiness: ReleaseReadiness = {
    status: "ready", checks: [],
    current_gate: {
      pilot: { passed: true, failure_count: 0, intake_reason_codes: [] },
      production: { passed: false, failure_count: 3, intake_reason_codes: [
        "intake_execution_unverified", "intake_batch_mismatch", "private-unrecognized-diagnostic",
      ] },
    },
  };
  const html = renderToStaticMarkup(<ReleaseIntakeGateIssues readiness={readiness} />);
  expect(html).toContain("生产摄取检查阻断");
  expect(html).toContain("按当次执行重新摄取");
  expect(html).toContain("同一有效发布批次");
  expect(html).toContain("未识别的问题");
  expect(html).not.toContain("private-unrecognized-diagnostic");
  expect(html).not.toContain("试点摄取检查阻断");
});
