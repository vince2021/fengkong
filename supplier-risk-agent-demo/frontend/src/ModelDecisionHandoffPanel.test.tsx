import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ModelDecisionHandoffPanel from "./ModelDecisionHandoffPanel";
import type { ModelDecisionHandoff } from "./modelDecisionHandoff";

const source = { counterpartyId: "CP-1" } as ModelDecisionHandoff;
describe("analysis handoff recovery", () => {
  it("offers retry and return while preserving the original version boundary", () => {
    const html = renderToStaticMarkup(<ModelDecisionHandoffPanel source={source} error="原分析版本已不可用" busy={false} onRetry={() => {}} onReturn={() => {}} />);
    expect(html).toContain('role="alert"');
    expect(html).toContain("原分析版本已不可用");
    expect(html).toContain("重新读取目录并核对原分析");
    expect(html).toContain("不自动换用最新版本");
    expect(html).toContain("返回原客商和模型重新分析");
    expect(html).toContain("请先保存需要的请求 JSON");
    expect(html).toContain("不复制决策结论或创建申请");
  });
  it("keeps return available after preparation, without offering an unnecessary reload", () => {
    const html = renderToStaticMarkup(<ModelDecisionHandoffPanel source={source} error="" busy={false} onRetry={() => {}} onReturn={() => {}} />);
    expect(html).toContain("返回原客商和模型重新分析");
    expect(html).not.toContain("重新读取目录并核对原分析");
    expect(html).toContain("本入口只准备请求，不自动执行决策");
  });
  it("provides permission guidance when return navigation is unavailable", () => {
    const html = renderToStaticMarkup(<ModelDecisionHandoffPanel source={source} error="身份已变化" busy={false} onRetry={() => {}} />);
    expect(html).not.toContain("返回原客商和模型重新分析");
    expect(html).toContain("具备客商、模型、评级及指标数据查看权限");
  });
  it("prevents recovery navigation during an in-flight operation", () => {
    const html = renderToStaticMarkup(<ModelDecisionHandoffPanel source={source} error="读取失败" busy onRetry={() => {}} onReturn={() => {}} />);
    expect(html.match(/disabled=""/g)).toHaveLength(2);
  });
});
