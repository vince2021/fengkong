type SampleCoverage = {
  sample_count: number; eligible_sample_count?: number; unscored_sample_count?: number;
  scoring_coverage_rate?: number | null;
};

export default function ScorecardSampleCoverage({metrics}:{metrics:SampleCoverage}) {
  if (metrics.eligible_sample_count === undefined || metrics.unscored_sample_count === undefined
      || metrics.scoring_coverage_rate === undefined) {
    return <p>历史证据未提供计分覆盖，不能根据有效样本数推断全部资料可用；新批准须重新运行验证。</p>;
  }
  return <section className="scorecard-sample-coverage" aria-label="成熟标签样本计分覆盖">
    <dl><div><dt>成熟有标签样本</dt><dd>{metrics.eligible_sample_count}</dd></div>
      <div><dt>实际计分 / 未计分</dt><dd>{metrics.sample_count} / {metrics.unscored_sample_count}</dd></div>
      <div><dt>计分覆盖</dt><dd>{metrics.scoring_coverage_rate === null ? "无成熟标签样本，不可测试" : `${(metrics.scoring_coverage_rate * 100).toFixed(1)}%`}</dd></div></dl>
    <p>{metrics.unscored_sample_count ? "存在类型错误、未命中分箱或计算无效的样本；性能仅基于实际计分部分，当前验证门禁阻断。" : "性能基于实际计分样本；缺字段/null按显式缺失箱计分，不代表资料完整或来源已核验。"}</p>
  </section>;
}
