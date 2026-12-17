import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardDevelopmentPreflightPanel from "./ScorecardDevelopmentPreflightPanel";
import type { ScorecardDevelopmentPreflight, ScorecardDevelopmentRun } from "./types";

function preview(): ScorecardDevelopmentPreflight {
  const thresholds = {} as ScorecardDevelopmentRun["label_policy"]["validation_thresholds"];
  return {
    schema_version:"scorecard-development-preflight-v1",read_only:true,preflight_hash:"a".repeat(64),
    scorecard_asset_id:"synthetic-asset",scorecard_code:"SYNTHETIC",scorecard_version:7,
    scorecard_config_hash:"b".repeat(64),dataset_snapshot_id:"synthetic-training",dataset_snapshot_hash:"c".repeat(64),
    label_policy:{positive_labels:["bad"],observation_start:null,observation_end:null,performance_window_days:90,
      maturity_days:30,min_sample_count:8,min_event_count:4,min_non_event_count:4,validation_thresholds:thresholds,exclusion_rules:[]},
    report:{schema_version:"scorecard-development-report-v8",evidence_level:"degraded",warnings:["合成概率证据缺失"],
      summary:{snapshot_sample_count:10,eligible_sample_count:8,event_count:4,non_event_count:4,unlabeled_count:1,
        immature_count:1,outside_window_count:0,excluded_count:0,exclusion_reasons:{},total_information_value:1},
      gates:{sample_count:{actual:8,required:8,passed:true},event_count:{actual:4,required:4,passed:true},non_event_count:{actual:4,required:4,passed:true}},
      label_definition:{positive_labels:["bad"],observation_start:null,observation_end:null,performance_window_days:90,maturity_days:30},indicators:[],
      performance:{training:{sample_count:7,eligible_sample_count:8,unscored_sample_count:1,scoring_coverage_rate:.875,event_count:4,non_event_count:3,
        auc:1,ks:1,brier:null,probability_coverage_rate:0,score_distribution:{},calibration:[]},validation:null,oot:null},
      exclusion_evidence:{schema_version:"scorecard-exclusion-policy-v1",comparison:"json_type_aware",rule_count:0,
        splits:{training:{snapshot_sample_count:10,excluded_count:0,included_before_label_window_filter_count:10,rules:[]},validation:null,oot:null}},
      sample_selection_evidence:{schema_version:"scorecard-sample-selection-v1",splits:{
        training:{snapshot_sample_count:10,excluded_count:0,outside_window_count:0,immature_count:1,time_unverifiable_count:0,labeled_time_unverifiable_count:0,unlabeled_count:1,eligible_sample_count:8,observation_time_required:true,exclusion_reasons:{}},
        validation:null,oot:null}},
      split_evidence:{subject_id_field:"id",leakage_passed:true,overlaps:[],snapshots:{training:{id:"synthetic-training",content_hash:"c".repeat(64),as_of_date:"2026-06-30"},validation:null,oot:null}},
      validation_gate:{passed:false,summary:"合成未计分门禁阻断",thresholds,checks:[],warnings:[],
        violations:[{key:"training.unscored_sample_count",label:"未计分",scope:"训练集",actual:1,threshold:0,operator:"<=",testable:true,passed:false,detail:"未计分样本不能隐去"}]}}
  };
}

describe("read-only development preflight", () => {
  it("distinguishes excluded, eligible and scored populations while explaining failed governance", () => {
    const html=renderToStaticMarkup(<ScorecardDevelopmentPreflightPanel preflight={preview()}/>);
    expect(html).toContain("原始 10 / 排除 0 / 排除后保留 10");
    expect(html).toContain("87.5%");expect(html).toContain("实际计分事件 / 非事件：4 / 3");
    expect(html).toContain("未计分样本不能隐去");expect(html).toContain("存在阻断");
    expect(html).toContain("不是独立批准证据");expect(html).toContain("不能批准或绑定模型");
    expect(html).toContain("未固定快照，该集合不可测试");
    expect(html).toContain("当前要求时间核验");
    expect(html).toContain("synthetic-training");expect(html).toContain("c".repeat(64));
  });
  it("never represents unlabeled evidence as complete coverage", () => {
    const result=preview();const metrics=result.report.performance!.training!;
    Object.assign(metrics,{sample_count:0,eligible_sample_count:0,unscored_sample_count:0,scoring_coverage_rate:null,event_count:0,non_event_count:0});
    result.report.evidence_level="unlabeled";
    result.report.validation_gate!.violations[0]={...result.report.validation_gate!.violations[0],actual:null,testable:false,detail:"标签不足"};
    const html=renderToStaticMarkup(<ScorecardDevelopmentPreflightPanel preflight={result}/>);
    expect(html).toContain("无成熟标签样本，不可测试");expect(html).toContain("标签不足");expect(html).not.toContain("100.0%");
  });
  it("labels a successful gate as preflight, keeping independent approval separate", () => {
    const result=preview();result.report.validation_gate!.passed=true;result.report.validation_gate!.violations=[];
    result.report.validation_gate!.summary="全部验证门槛通过";
    const html=renderToStaticMarkup(<ScorecardDevelopmentPreflightPanel preflight={result}/>);
    expect(html).toContain("验证门禁通过");expect(html).toContain("不保存验证运行");
    expect(html).toContain("正式固化将重新核对固定版本和口径");
    expect(html).toContain("兼容内置门槛");
  });
});
