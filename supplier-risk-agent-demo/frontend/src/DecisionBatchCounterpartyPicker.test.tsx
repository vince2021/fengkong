import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionBatchCounterpartyPicker, { addBatchCounterparties, type BatchCounterparty } from "./DecisionBatchCounterpartyPicker";

const row = (id: string): BatchCounterparty => ({id,name:`测试企业${id}`,counterparty_type:"supplier"});

describe("batch tenant counterparty selection", () => {
  it("retains selection order and deduplicates across pages without changing earlier snapshots", () => {
    const selected = [row("B"),row("A")];
    const result = addBatchCounterparties(selected,[{...row("A"),name:"新版名称"},row("C"),row("C")]);
    expect(result.map((item) => item.id)).toEqual(["B","A","C"]);
    expect(result[1].name).toBe("测试企业A");
    expect(selected).toHaveLength(2);
  });
  it("caps additions at the API maximum of 100 and preserves request ordering", () => {
    const selected = Array.from({length:99},(_,index) => row(String(index)));
    const result = addBatchCounterparties(selected,[row("0"),row("new-1"),row("new-2")]);
    expect(result).toHaveLength(100);
    expect(result[99].id).toBe("new-1");
    expect(addBatchCounterparties(result,[row("new-3")])).toEqual(result);
  });
  it("labels the sample/tenant boundary and makes a full basket removable", () => {
    const selected = Array.from({length:100},(_,index) => row(String(index)));
    const html = renderToStaticMarkup(createElement(DecisionBatchCounterpartyPicker,{
      samples:[{counterparty_id:"extra",name:"额外演示",counterparty_type:"supplier",input:{} as never}],selected,onChange:()=>{},disabled:false,
    }));
    expect(html).toContain("内置演示样本"); expect(html).toContain("当前租户客商");
    expect(html).toContain("搜索与翻页保留已选"); expect(html).toContain("已达100户上限");
    expect(html).toMatch(/type="checkbox" disabled=""/);
    expect(html).toContain('aria-label="移除已选客商 测试企业0"');
    expect(html).not.toMatch(/disabled="" aria-label="移除已选/);
  });
});
