import type { RuleCenterReplayDataset, RuleCenterReplaySnapshot } from "./types";

export function snapshotOptionLabel(snapshot: RuleCenterReplaySnapshot, datasets: RuleCenterReplayDataset[]) {
  const dataset = datasets.find(row => row.id === snapshot.dataset_id);
  const identity = dataset ? `${dataset.name} (${dataset.code})` : `数据集 ${snapshot.dataset_id}`;
  return `${identity} · v${snapshot.version} · ${snapshot.as_of_date} · ${snapshot.sample_count} 条 · ${snapshot.id}`;
}

export default function ScorecardSnapshotIdentity({ snapshots, datasets, training, validation, oot }: {
  snapshots: RuleCenterReplaySnapshot[]; datasets: RuleCenterReplayDataset[];
  training: string; validation: string; oot: string;
}) {
  return <section className="scorecard-snapshot-identities" aria-label="已选验证快照身份">
    <p>核对每套数据集与固定快照。选定快照不代表样本适用或门禁通过，仍须预检主体交叉、时间口径、计分覆盖与标签证据。</p>
    <div>{([["训练集", training], ["验证集", validation], ["时间外集", oot]] as const).map(([name, id]) => {
      const snapshot = snapshots.find(row => row.id === id);
      return <article key={name}><strong>{name}</strong>{snapshot ? <>
        <span>{snapshotOptionLabel(snapshot, datasets)}</span>
        <p>{snapshot.data_classification === "synthetic" ? "合成演练数据，不代表客户验证" : "脱敏数据，来源真实性与适用性仍需独立核验"}</p>
        <dl><div><dt>快照哈希</dt><dd><code>{snapshot.content_hash}</code></dd></div>
          <div><dt>标签字段 / 观察时间字段</dt><dd>{snapshot.label_field || "未配置"} / {snapshot.observed_at_field || "未配置"}</dd></div></dl>
      </> : <p>{id ? "所选快照当前不可见，请重新选择" : "尚未固定快照；是否必填以生效验证策略为准"}</p>}</article>;
    })}</div>
  </section>;
}
