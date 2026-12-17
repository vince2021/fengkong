import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { SharedAlertDiagnosticView } from "./SharedAlertDiagnostic";

it("distinguishes unchecked, failed and empty checks", () => {
  const render = (state: Parameters<typeof SharedAlertDiagnosticView>[0]["state"]) =>
    renderToStaticMarkup(<SharedAlertDiagnosticView state={state} alerts={[]} onCheck={() => {}} onNext={() => {}} />);
  expect(render({ status: "idle" })).toContain("尚未检查");
  expect(render({ status: "loading" })).toContain("检查中");
  expect(render({ status: "error" })).toContain("检查失败");
  expect(render({ status: "done", page: 1, result: { items: [], limit: 100, truncated: false, next_cursor: null } })).toContain("不能代表全部历史数据已核验");
  expect(render({ status: "done", page: 2, result: { items: [], limit: 100, truncated: false, next_cursor: null } })).toContain("本页暂无结果");
});

it("shows suspected groups and warns when results are truncated", () => {
  const html = renderToStaticMarkup(<SharedAlertDiagnosticView state={{ status: "done", page: 1, result: {
    items: [{ alert_id: "alert-1", event_count: 2 }], limit: 100, truncated: true, next_cursor: "alert-1",
  } }} alerts={[]} onCheck={() => {}} onNext={() => {}} />);
  expect(html).toContain("疑似共享关联");
  expect(html).toContain("alert-1");
  expect(html).toContain("2 条事件");
  expect(html).toContain("下一页");
  expect(html).toContain("数据可能变化");
});
