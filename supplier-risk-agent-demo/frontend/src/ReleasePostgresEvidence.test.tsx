import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, it, expect } from "vitest";
import { ReleasePostgresEvidence } from "./ReleasePostgresEvidence";
import { ReleaseReadinessPanel } from "./OperationsCenter";
import type { ReleaseReadiness } from "./types";

const evidence = (): NonNullable<ReleaseReadiness["postgres_execution"]> => ({status:"blocked",release_authorized:false,
  evaluated_at:"2026-11-06T02:00:00Z",reason_codes:["postgres_execution_expired"],execution:{run_id:"run-a",started_at:"2026-10-29T01:00:00Z",completed_at:"2026-10-29T02:00:00Z",file_count:744,source_tree_hash:"a".repeat(64),observed_commit_sha:"b".repeat(40),tracked_inputs_clean:false}});

describe("release execution diagnostics",()=>{
  it("explains historical reports without current scope coverage",()=>{
    for(const code of ["postgres_execution_scope_missing","postgres_execution_scope_invalid"]) {
      const value=evidence();value.reason_codes=[code];
      const html=renderToStaticMarkup(createElement(ReleasePostgresEvidence,{evidence:value}));
      expect(html).toContain(code.endsWith("missing") ? "通过数量不能证明覆盖了当前必需场景" : "不手工补改覆盖信息");
      expect(html).toContain("本面板不授予发布权限");
    }
  });
  it("shows actual execution times, stale cause and repair without claiming release authority",()=>{
    const html=renderToStaticMarkup(createElement(ReleasePostgresEvidence,{evidence:evidence()}));
    expect(html).toContain("实际执行证据已过期");expect(html).toContain("更新报告时间不能延长执行有效期");
    expect(html).toContain("2026-10-29T02:00:00Z");expect(html).toContain("有未提交或未跟踪输入");
    expect(html).toContain("本面板不授予发布权限");
  });
  it("explains missing current scenarios without pretending the old suite ran them",()=>{
    const value=evidence();delete value.execution;value.reason_codes=["postgres_execution_required_scenario_missing"];
    value.missing_scenarios=[{scenario:"test_postgres_competing_final_approvals_deliver_once",observed:0,required:1}];
    const html=renderToStaticMarkup(createElement(ReleasePostgresEvidence,{evidence:value}));
    expect(html).toContain("最终审批并发交付");expect(html).toContain("报告记录 0 / 要求 1");
    expect(html).toContain("缺少当前必需验收场景");expect(html).toContain("更新报告或签名时间不能补足未执行场景");
    expect(html).toContain("本面板不授予发布权限");
  });
  it("keeps missing and unknown execution metadata explicit",()=>{
    const value=evidence();delete value.execution;value.reason_codes=["unknown-code"];
    let html=renderToStaticMarkup(createElement(ReleasePostgresEvidence,{evidence:value}));
    expect(html).toContain("不能推断执行时间或源码状态");expect(html).not.toContain("unknown-code");
    value.execution=evidence().execution!;value.execution.tracked_inputs_clean=null;
    html=renderToStaticMarkup(createElement(ReleasePostgresEvidence,{evidence:value}));expect(html).toContain("未能观测");
  });
  it("distinguishes declared ready from the current blocked report check",()=>{
    const readiness:ReleaseReadiness={status:"blocked",pilot_status:"ready",production_status:"ready",checks:[],postgres_execution:evidence(),current_gate:{pilot:{passed:false,failure_count:1},production:{passed:false,failure_count:1}}};
    const html=renderToStaticMarkup(createElement(ReleaseReadinessPanel,{readiness}));
    expect(html).toContain("原报告：ready");expect(html).toContain("已阻断");expect(html).not.toContain("试点可交付");
  });
});
