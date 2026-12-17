import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import IndicatorObservationDefinition from "./IndicatorObservationDefinition";
import type { EnterpriseIndicatorObservation, IndicatorObservationApplicability } from "./types";

const baseObservation:EnterpriseIndicatorObservation={id:"obs",counterparty_id:"cp",indicator_id:"I",indicator_name:"测试指标",values:{"external.years":0},values_hash:"values",evidence_reference:"已核对资料",observed_at:"2026-10-11",status:"verified",created_by:"maker",created_by_name:"提交人",row_version:1,created_at:"2026-10-11",updated_at:"2026-10-11"};

describe("indicator evidence definition provenance",()=>{
  it("does not imply unversioned history matches the current model",()=>{
    const html=renderToStaticMarkup(<IndicatorObservationDefinition observation={baseObservation}/>);
    expect(html).toContain("历史记录未固定指标口径");expect(html).toContain("不能据此确认适用当前模型");
    expect(html).not.toContain("提交时固定");
  });
  it("shows the submitted version and input definition with a limited applicability claim",()=>{
    const observation:EnterpriseIndicatorObservation={...baseObservation,definition_snapshot:{schema_version:"indicator-observation-definition-v1",indicator_id:"I",version:"tenant-v2",source_scope:"tenant_override",config_hash:"frozen",definition:{},entry_contract:{field_path:"external.years",statistics_period:"近一年"}},definition_snapshot_hash:"snapshot"};
    const html=renderToStaticMarkup(<IndicatorObservationDefinition observation={observation}/>);
    for(const text of ["提交时固定的指标口径","tenant-v2","external.years","近一年","已核验不代表适用任意后续模型"])expect(html).toContain(text);
  });
  it("separates verified history from actual use, exclusions and unknown runtime evidence",()=>{
    const evidence:IndicatorObservationApplicability={schema_version:"indicator-observation-applicability-v1",scope:"rating_inputs",asset_resolution_hash:"graph",applied_count:0,excluded_count:1,applied:[],excluded:[{id:"obs",indicator_id:"I",submitted_version:"1",current_version:"tenant-v2",reason_code:"OBSERVATION_DEFINITION_CHANGED",reason:"提交口径与固定定义不一致",conflicting_fields:[]}],limitations:[]};
    const excluded=renderToStaticMarkup(<IndicatorObservationDefinition observation={baseObservation} applicability={evidence}/>);
    expect(excluded).toContain("已核验但未用于本次计算：提交口径与固定定义不一致");
    expect(excluded).toContain("OBSERVATION_DEFINITION_CHANGED");
    expect(excluded).not.toContain("已用于本次计算：");
    const applied=renderToStaticMarkup(<IndicatorObservationDefinition observation={baseObservation} applicability={{...evidence,applied_count:1,excluded_count:0,excluded:[],applied:[{id:"obs",indicator_id:"I",submitted_version:"1",current_version:"1"}]}}/>);
    expect(applied).toContain("已用于本次计算：");
    const unknown=renderToStaticMarkup(<IndicatorObservationDefinition observation={baseObservation}/>);
    expect(unknown).toContain("尚未取得本次计算的适用性结果");
    expect(unknown).not.toContain("已用于本次计算：");
    const pending=renderToStaticMarkup(<IndicatorObservationDefinition observation={{...baseObservation,status:"pending_review"}} applicability={evidence}/>);
    expect(pending).not.toContain("已核验但未用于本次计算");
  });
});
