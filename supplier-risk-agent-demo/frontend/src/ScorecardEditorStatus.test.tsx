import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardEditorStatus from "./ScorecardEditorStatus";
import type { ScorecardChange } from "./types";

const render = (status?: ScorecardChange["status"], dirty = false) => renderToStaticMarkup(createElement(ScorecardEditorStatus, {
  change: status ? { code: "SYNTHETIC", candidate_version: "2", created_by_name: "创建人", status } as ScorecardChange : null,
  dirty, onOpenGovernance: () => {},
}));

describe("scorecard editor governance guidance", () => {
  it("distinguishes unsaved design and saved draft from submission", () => {
    expect(render()).toContain("保存后才能提交治理");
    expect(render("draft")).toContain("保存草稿不会生效");
    expect(render("draft", true)).toContain("变更治理仅能提交已保存配置");
  });
  it("explains independent review and published model binding boundaries", () => {
    expect(render("submitted")).toContain("原创建人不能批准自己的变更");
    expect(render("published")).toContain("不会自动替换现有模型");
    expect(render("rejected")).toContain("驳回记录保留用于审计");
    expect(render("published")).toContain("查看变更治理");
  });
});
