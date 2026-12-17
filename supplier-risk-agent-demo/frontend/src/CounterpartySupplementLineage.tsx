import type { CounterpartySupplementLineage as Lineage } from "./types";

export default function CounterpartySupplementLineage({lineage}:{lineage:Lineage}) {
  return <section className="counterparty-supplement-lineage" aria-label="受控补数批次说明">
    <h4>受控补数 · 原资料保留</h4>
    <p>本批次基于原画像合并已提供的补数。未提供值保留；继承资料不代表本次新验证的来源事实。质量门禁通过也不等于客户资料真实性或授信批准。</p>
    <p>以下是预检时的基线核对结果；当前画像可能已变化，提交或决策时仍重新核对。</p>
    {lineage.subjects.some(subject=>!subject.baseline_matched) && <p>基线过期时，请回模型供数工作区重新检查资料并生成差异预览，不要手工修改基线或删除基线转为普通覆盖。</p>}
    <details><summary>查看{lineage.subjects.length}户补数基线与变化字段</summary><div className="counterparty-supplement-subjects">
      {lineage.subjects.map(subject=><article key={subject.counterparty_id}>
        <strong>{subject.counterparty_id}</strong><p>读取基线v{subject.baseline.row_version} · {subject.baseline_matched ? "预检时基线匹配且行校验通过" : "预检时基线不匹配或行校验未通过"}</p>
        <small>读取时画像 SHA-256</small><code>{subject.baseline.profile_hash}</code>
        <p>可核验变化{subject.changed_paths.length}项</p>{subject.changed_paths.length ? subject.changed_paths.map(path=><code key={path}>{path}</code>) : <p>请检查行级错误；不能据此推断没有资料缺口。</p>}
      </article>)}
    </div></details>
  </section>;
}
