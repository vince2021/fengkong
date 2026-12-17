import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ScorecardSnapshotIdentity, { snapshotOptionLabel } from "./ScorecardSnapshotIdentity";
import type { RuleCenterReplayDataset, RuleCenterReplaySnapshot } from "./types";

const snapshot = {id:"snapshot-a",dataset_id:"dataset-a",version:1,as_of_date:"2026-06-30",sample_count:8,
  data_classification:"synthetic",content_hash:"fixed-hash",label_field:"outcome",observed_at_field:"observed_at"} as RuleCenterReplaySnapshot;
const datasets = [{id:"dataset-a",name:"合成训练",code:"TRAIN"},{id:"dataset-b",name:"合成验证",code:"VALID"}] as RuleCenterReplayDataset[];

describe("fixed sample identity", () => {
  it("distinguishes datasets and snapshots with identical dates, versions and counts", () => {
    const train = snapshotOptionLabel(snapshot,datasets);
    const valid = snapshotOptionLabel({...snapshot,id:"snapshot-b",dataset_id:"dataset-b"},datasets);
    expect(train).toContain("合成训练 (TRAIN)");
    expect(valid).toContain("合成验证 (VALID)");
    expect(train).not.toEqual(valid);
    expect(snapshotOptionLabel({...snapshot,id:"snapshot-c"},datasets)).not.toEqual(train);
    expect(snapshotOptionLabel(snapshot,[])).toContain("数据集 dataset-a");
  });
  it("shows frozen provenance while keeping missing selection and synthetic evidence explicit", () => {
    const html=renderToStaticMarkup(createElement(ScorecardSnapshotIdentity,{snapshots:[snapshot],datasets,training:snapshot.id,validation:"gone",oot:""}));
    for(const text of ["fixed-hash","outcome","observed_at","不代表客户验证","当前不可见","尚未固定快照"]) expect(html).toContain(text);
  });
});
