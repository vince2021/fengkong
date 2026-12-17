import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, it, expect } from "vitest";
import { ReleaseWorkspaceEvidence } from "./ReleaseWorkspaceEvidence";
import { ReleaseReadinessPanel } from "./OperationsCenter";
import type { ReleaseReadiness } from "./types";

function evidence(): NonNullable<ReleaseReadiness["workspace_observation"]> {
  return { status: "blocked", release_authorized: false, evaluated_at: "2026-11-09T02:00:00Z",
    observed_at: "2026-11-01T02:00:00Z", reason_codes: ["workspace_observation_expired"] };
}
const render = (value: ReturnType<typeof evidence>) => renderToStaticMarkup(createElement(ReleaseWorkspaceEvidence, { evidence: value }));

describe("current workspace observation evidence", () => {
  it("explains actual expiry and recovery without granting release authority", () => {
    const html = render(evidence());
    expect(html).toContain("工作区实际观察已过期");
    expect(html).toContain("刷新报告或签名时间不能延长有效期");
    expect(html).toContain("2026-11-01T02:00:00Z");
    expect(html).toContain("本面板不授予发布权限");
  });
  it("keeps unknown times unknown and hides unknown codes", () => {
    const value = evidence(); delete value.observed_at; value.reason_codes = ["private-sentinel", "constructor"];
    const html = render(value);
    expect(html).toContain("不能推断验收已执行");
    expect(html).not.toContain("private-sentinel"); expect(html).not.toContain("constructor");
  });
  it.each([
    ["workspace_observation_time_future", "核对执行环境的时钟和时区"],
    ["workspace_observation_time_invalid", "重新采集带时区的观察记录"],
    ["workspace_observation_envelope_time_invalid", "不要手工补写历史封套"],
    ["workspace_observation_after_envelope", "实际验收完成后再生成新封套"],
    ["workspace_observation_check_count_invalid", "工作区证据缺失或重复"],
    ["workspace_observation_not_run", "在本次客户环境执行只读工作区验收"],
    ["workspace_observation_not_accepted", "工作区验收必须保留为必需项"],
  ])("provides recovery for %s", (code, action) => {
    const value = evidence(); value.reason_codes = [code]; expect(render(value)).toContain(action);
  });
  it("shows accepted observation as a partial report check", () => {
    const value = evidence(); value.status = "passed"; value.reason_codes = [];
    const html = render(value); expect(html).toContain("当前观察条件检查通过");
    expect(html).toContain("原始签名、租户、批次、目标版本及独立批准仍由发布流程验证");
    expect(html).not.toContain("当前工作区证据已阻断");
  });
  it("distinguishes historical ready and current blocked in the actual panel", () => {
    const readiness: ReleaseReadiness = {status:"blocked", pilot_status:"ready", production_status:"ready", checks:[],
      current_gate:{pilot:{passed:false,failure_count:1},production:{passed:false,failure_count:1}}, workspace_observation:evidence()};
    const html = renderToStaticMarkup(createElement(ReleaseReadinessPanel, {readiness}));
    expect(html).toContain("原报告：ready"); expect(html).toContain("工作区实际观察已过期");
    expect(html).toContain("已阻断"); expect(html).not.toContain("试点可交付");
    expect(html).toContain("当前门禁问题"); expect(html).toContain("1 / 1");
    expect(html).toContain("按目标分别计数"); expect(html).toContain("原报告检查记录");
  });
});
