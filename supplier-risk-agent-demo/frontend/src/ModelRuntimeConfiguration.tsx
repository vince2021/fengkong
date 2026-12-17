import type { ModelLabRuntimeContext } from "./types";
import { policyActionDescriptions } from "./RiskPolicyResult";

const sourceLabels:Record<string,string>={tenant_override:"租户私有覆盖",platform_pinned:"固定平台版本",platform_inherited:"跟随平台版本",platform_execution_pin:"执行固定版本",implicit_platform_default:"兼容平台基线",legacy_pool:"旧版指标池",platform:"平台版本"};
const stageLabels:Record<string,string>={strong_rules:"强规则",risk_screening:"风险筛查",strategy_mapping:"策略映射",admission:"准入判断"};
const strategyLabels:Record<string,string>={most_restrictive:"按最严格动作收紧",first_hit:"首条命中后停止",all_hit:"全部命中规则"};
const layerLabels:Record<string,string>={atomic:"原子指标",derived:"派生指标",composite:"复合指标"};

export function RuntimeModelIdentity({context,baselineVersion}:{context:ModelLabRuntimeContext;baselineVersion?:string}) {
  return <div className="model-runtime-identity" aria-label="当前租户模型版本">
    <p>当前租户运行版本：{context.model.version} · {sourceLabels[context.model.source_scope] ?? context.model.source_scope} · {context.tenant_id}</p>
    {baselineVersion ? <p>平台治理基线：{baselineVersion}。下方治理草稿基于该平台版本；租户固定/覆盖配置由租户资产目录维护。</p> : <p>当前没有可用的平台治理基线，租户固定/覆盖配置由租户资产目录维护。</p>}
    <p>本页计算与以下配置来自同一份解析资产；配置更新后需重新加载分析。灰度路由另按业务执行入口处理。</p>
  </div>;
}

export function RuntimeScreeningConfiguration({context}:{context:ModelLabRuntimeContext}) {
  return <details className="model-runtime-screening"><summary>查看本次筛查的固定配置（{context.screening_indicators.length}项）</summary>
    {context.screening_indicators.map(indicator=><article key={indicator.id}>
      <strong>{indicator.name} · {indicator.id} @ {indicator.version ?? "旧指标池未提供治理版本"}</strong>
      <p>{layerLabels[indicator.layer] ?? indicator.layer} · {indicator.data_type} · 相对权重{indicator.model_weight} · {sourceLabels[indicator.source_scope] ?? indicator.source_scope}</p>
      <code>{indicator.field_path || "由表达式及依赖计算"}</code><p>{indicator.scoring.formula ?? "此版本未声明公式说明"}</p>
      <p>缺失分：{indicator.scoring.missing_score ?? "此版本未声明"} · {indicator.observation_note}</p>
    </article>)}
    {!context.screening_indicators.length && <p>本次配置无筛查指标，不补取静态池清单。</p>}
  </details>;
}

export function RuntimeRuleStages({context}:{context:ModelLabRuntimeContext}) {
  return <section className="panel rule-panel runtime-rule-panel" aria-label="当前租户规则配置">
    <div className="section-title"><div><span>RESOLVED DECISION RULES</span><h2>当前租户规则与阶段配置</h2></div></div>
    <p>按本次解析图展示各阶段的规则与动作声明；启用不等于实际命中，实际求值请查看本次运行轨迹。此清单独立于平台治理草稿中的旧规则开关。</p>
    {context.rule_stages.map(stage=><details key={stage.stage_index} open>
      <summary>阶段{stage.stage_index+1} · {stageLabels[stage.stage_type] ?? stage.stage_type} · {stage.rule_set_code} @ {stage.rule_set_version} · {strategyLabels[stage.evaluation_strategy] ?? stage.evaluation_strategy}</summary>
      <div className="rule-grid">{stage.rules.map(rule=><article className="rule-card" key={rule.code}>
        <div><span>{rule.code} @ {rule.version}</span><i className={rule.enabled ? "enabled" : ""}>{rule.enabled ? "配置启用" : "配置停用"}</i></div>
        <h3>{rule.name}</h3><p>{sourceLabels[rule.source_scope] ?? rule.source_scope}</p>
        <p>条件关系：{rule.condition_relation === "all" ? "全部满足" : rule.condition_relation === "any" ? "任一满足" : rule.condition_relation}</p>
        {rule.conditions.map((condition,index)=><p key={index}>{condition.label && <span>{condition.label}：</span>}<code>{condition.expression ?? "表达式未记录"}</code>
          {condition.operator && condition.operator !== "bool" && <span> {condition.operator} {JSON.stringify(condition.value)}</span>}</p>)}
        <ul>{policyActionDescriptions({id:rule.code,name:rule.name,expression:"",action:{},actions:rule.actions}).map((action,index)=><li key={index}>{action}</li>)}</ul>
      </article>)}</div>
    </details>)}
    {!context.rule_stages.length && <p>本次管线没有引用规则阶段；不会将平台模板规则显示为本次使用的规则。</p>}
  </section>;
}
