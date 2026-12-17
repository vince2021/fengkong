import type { RuleCenterReplayDataset, RuleCenterReplaySnapshot } from "./types";
import { snapshotOptionLabel } from "./ScorecardSnapshotIdentity";

export default function ModelComparisonSnapshot({ id, snapshots, datasets }: {
  id: string; snapshots: RuleCenterReplaySnapshot[]; datasets: RuleCenterReplayDataset[];
}) {
  const snapshot = snapshots.find(row => row.id === id);
  return <section className="model-comparison-snapshot" aria-label="候选比较快照身份">
    {snapshot ? <><strong>{snapshotOptionLabel(snapshot, datasets)}</strong>
      <p>{snapshot.data_classification === "synthetic" ? "合成演练数据，不代表客户验证" : "脱敏数据，来源真实性与适用性仍须独立核验"}</p>
      <p>标签字段：{snapshot.label_field || "未配置，不能提供监督标签证据"}；观察时间字段：{snapshot.observed_at_field || "未配置"}</p>
      <p>固定内容哈希 <code>{snapshot.content_hash}</code></p>
    </> : <p>{id ? "所选快照当前不可见，请重新选择。" : "尚未固定比较快照。请选择包含两模型所需输入的代表性样本；开发验证样本不一定适用于完整决策回放。"}</p>}
    <p>运行针对变更单已保存的候选配置，固定基线、样本和实际解析的管线版本。比较通过仍须满足评分卡验证、模型验证和独立审批等发布条件。</p>
    <p>当前表单用于下一次比较；修改快照、门槛或标签要求不会改变已固化的历史证据。</p>
  </section>;
}
