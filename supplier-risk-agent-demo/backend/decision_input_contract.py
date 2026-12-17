"""Informational input semantics for the resolved model, without imputing values.

Native scale descriptions are based on the existing model consumers and editable
indicator definitions. Governed fields use their own binding and never inherit a
native model's business unit merely because a field path happens to match.
"""
from __future__ import annotations

from copy import deepcopy

from backend.counterparty_data_contract import CONTRACT_FIELDS
from backend.scorecard_input_contract import validated_input_contract
from rating.model_impact import EDITABLE_INDICATORS, TECH_EDITABLE_INDICATORS
from rating.models import TAX_CREDIT_SCORES
from rating.scorecard_input import scorecard_input_type


INPUT_CONTRACT_VERSION = "decision-model-input-contract-v1"
_MASTER = {item["target_field"]: item for item in CONTRACT_FIELDS}
_EDITABLE = {item["path"]: item for item in EDITABLE_INDICATORS}
_TECH = {item["path"]: item for item in TECH_EDITABLE_INDICATORS}

# Whole percentages are explicit native model semantics, not a suffix heuristic.
_WHOLE_PERCENT_PATHS = {
    "corporate_profile.operations.sales_growth_pct", "corporate_profile.operations.profit_growth_pct",
    "corporate_profile.financial.net_profit_margin_pct", "corporate_profile.financial.return_on_equity_pct",
    "corporate_profile.financial.debt_to_assets_pct", "corporate_profile.financial.asset_growth_pct",
    "corporate_profile.financial.capital_preservation_pct", "corporate_profile.financial.ffo_to_debt_pct",
}
_FRACTION_PATHS = {
    "internal.invoice_match_rate", "internal.delivery_fulfillment_rate",
    "financial.overdue_rate", "financial.limit_utilization_rate",
    *[item["path"] for item in TECH_EDITABLE_INDICATORS if item.get("unit") == "%"],
}
_TECH_BOOLEANS = {
    "known_vc_invested": ("知名创投入股", "基础评分：投资机构质量"),
    "government_guidance_fund_invested": ("政府引导基金入股", "基础评分：投资机构质量"),
    "industrial_investor_invested": ("产业投资者入股", "基础评分：投资机构质量"),
    "broker_investor_invested": ("券商机构入股", "基础评分：投资机构质量"),
    "famous_company_order": ("知名企业订单", "基础评分：订单及政府支持"),
    "strategic_bank_customer_order": ("银行战略客户订单", "基础评分：订单及政府支持"),
    "government_procurement_order": ("政府采购订单", "基础评分：订单及政府支持"),
    "industry_leader_order": ("行业龙头企业订单", "基础评分：订单及政府支持"),
    "aa_minus_customer_order": ("AA-及以上客户订单", "基础评分：订单及政府支持"),
    "government_industrial_space_support": ("政府产业空间支持", "基础评分：订单及政府支持"),
    "continuous_government_subsidy_or_reward": ("连续政府补贴或奖励", "基础评分：订单及政府支持"),
    "government_subsidy_or_reward": ("政府补贴或奖励", "基础评分：订单及政府支持"),
    "controller_top500_experience": ("实控人500强等企业经历", "基础评分：实控人从业经历"),
    "applicant_or_team_industry_expert": ("申请人或团队为领域专家", "基础评分：实控人从业经历"),
    "shareholding_directors_no_exit_3y": ("近三年持股董事未退出", "基础评分：团队稳定性"),
    "audited_financial_report": ("财务报表经过审计", "基础评分：经营规范程度"),
    "high_level_talent_shareholder": ("股东含高层次人才", "科创人才资质加分"),
    "top_two_credit_banks_include_major_bank": ("授信提用余额前两位含主要银行", "融资结构扣分判断"),
    "controller_changed_3y": ("近三年实控人变更", "控制权稳定性扣分判断"),
    "environmental_penalty_2y": ("近两年环保处罚", "合规风险扣分判断"),
    "cfda_new_drug_rd_enterprise": ("CFDA认证新药研发企业", "营业收入增长率支持条件的豁免判断"),
    "gba_registration": ("注册地位于粤港澳大湾区九市", "科创企业支持条件检查"),
}
_TECH_PURPOSES = {
    "software_copyright_count":"自主创新技术评分", "invention_patent_count":"自主创新技术评分",
    "pct_patent_count":"自主创新技术评分", "utility_model_patent_count":"自主创新技术评分",
    "other_vc_count":"投资机构质量与数量评分", "entrepreneurship_years":"实控人创业经历评分",
    "top_two_natural_person_shareholding_ratio":"自然人股东持股与团队稳定性评分",
    "rd_expense_revenue_ratio_3y":"近三年累计研发投入加分判断",
    "annual_income_tax_paid":"近一年所得税贡献加分判断", "bank_credit_count":"融资结构扣分判断",
    "core_team_shareholding_ratio":"实控人及核心团队控股支持条件",
    "rd_staff_ratio":"核心研发人员占比支持条件", "main_business_revenue":"主营业务规模支持条件",
    "latest_net_assets":"最近一期净资产支持条件", "revenue_growth_rate":"营业收入增长支持条件及新药企业豁免判断",
    "asset_liability_ratio":"资产负债率支持条件", "gross_margin":"毛利率支持条件",
    "cash_reserve_to_three_expenses":"现金储备与三项费用覆盖支持条件",
    "rd_expense_revenue_ratio_current":"当年研发投入支持条件",
}
_EXTRA = {
    "tech_enterprise": {"label":"科创企业资料", "purpose":"科创模型评分主体资料，须为非空对象", "scale":"object", "source":"科创评分引擎"},
    "tech_enterprise.previous_startup_count": {"label":"实控人此前创业次数", "unit":"次", "purpose":"实控人创业经历评分", "source":"科创评分引擎"},
    "tech_enterprise.controller_education_level": {"label":"实控人学历", "purpose":"实控人教育背景基础评分", "scale":"category", "values":["none","bachelor","master","doctor"], "source":"科创评分引擎"},
    "tech_enterprise.specialized_new_enterprise_level": {"label":"专精特新认定级别", "purpose":"专精特新资质加分，级别不累计", "scale":"category", "values":["none","municipal","provincial","national"], "source":"科创评分引擎"},
    "internal.order_amount_12m": {"label":"近12月订单金额", "unit":"元", "purpose":"企业信用额度承载上限，在内部交易资料完整时使用", "source":"企业信用额度计算引擎"},
    "data_quality.internal_transaction_complete": {"label":"内部交易资料完整", "purpose":"决定交易指标是否使用及交易规模额度上限是否适用", "scale":"boolean", "source":"企业信用评分引擎"},
    "external.registration_status": {"label":"工商登记状态", "purpose":"主体经营状态评分及规则判断", "scale":"category", "source":"通用评分引擎；具体状态集合按模型配置确认"},
    "external.tax_credit_level": {"label":"纳税信用等级", "purpose":"税务信用评分", "scale":"category", "values":list(TAX_CREDIT_SCORES), "source":"通用评分引擎"},
    "external.related_party_high_risk": {"label":"关联方高风险", "purpose":"关联信用风险评分", "scale":"boolean", "source":"通用评分引擎"},
    "internal.cooperation_years": {"label":"合作年限", "unit":"年", "purpose":"合作稳定性评分", "source":"通用评分引擎"},
    "internal.quality_issue_count": {"label":"质量问题次数", "unit":"次", "purpose":"履约质量评分", "source":"通用评分引擎"},
    "internal.return_rate": {"label":"退货率", "unit":"%", "scale":"fraction", "purpose":"退货与履约质量评分", "source":"通用评分引擎"},
    "financial.bad_debt_flag": {"label":"确认坏账或核销损失", "purpose":"坏账风险评分与规则判断", "scale":"boolean", "source":"通用评分引擎"},
}
_NOTES = {
    "fraction":"小数比例：7%填写0.07；负增长同样使用小数，不填写百分号字符串。",
    "percent_points":"百分数值：70%填写70，不填写0.70或百分号字符串。",
    "boolean":"使用JSON true/false；缺失与false是不同状态。",
    "category":"列出当前引擎/分箱识别值；其他值是否可用仍按模型缺失/默认/其他分箱策略处理。",
    "object":"提供结构化JSON对象；叶子字段分别按其口径提供。",
    "multiple":"填写倍数原值，例如1.5倍填写1.5。",
    "absolute":"按声明单位填写数值，平台不自动换算来源单位。",
    "unspecified":"当前定义未明确单位或数值尺度，须由客户数据与模型团队确认。",
}


def _import_target(path: str) -> str | None:
    if path == "id":
        return "counterparty_id"
    if path in _MASTER or path.split(".",1)[0] in {"external","internal","financial"}:
        return path
    if path.startswith(("corporate_profile.","tech_enterprise.","data_quality.")) or path == "tech_enterprise":
        return f"extensions.{path}"
    # An unknown governed path might refer to a derived/provider input. Do not
    # fabricate an import mapping for it.
    return None


def describe_model_input(field: dict, config: dict) -> dict:
    path = field["field_path"]
    spec: dict = {}
    binding = config.get("scorecard_binding")
    input_type = field.get("expected_type", "unknown")
    declared = None
    declared_invalid = False
    if field.get("indicator_code") and binding:
        item = next((item for item in binding["config"]["indicators"] if item["indicator_code"] == field["indicator_code"] and item["field_path"] == path), {})
        categorical = item.get("data_type") == "categorical"
        boolean = item.get("data_type") == "boolean"
        input_type = scorecard_input_type(item)
        spec = {"label":item.get("indicator_name",path),"purpose":"当前治理评分卡的已配置分箱评分输入", "source":"当前固定治理评分卡定义",
                "scale":"category" if categorical else "boolean" if boolean else "unspecified",
                "values":list(dict.fromkeys(str(value) for band in item.get("bins",[]) for value in (band.get("values") or [])))}
        try:
            declared = validated_input_contract(item)
        except ValueError:
            declared_invalid = True
        if declared:
            spec.update(purpose=declared.purpose, source=declared.source_basis,
                scale=declared.value_scale, unit=declared.unit)
    elif path in _MASTER or path == "id":
        master = _MASTER["counterparty_id" if path == "id" else path]
        spec = {"label":master["label"],"purpose":master["purpose"],"unit":master["unit"],"values":master["enum_values"],"source":"客商主数据字段合同",
                "scale":"category" if master["enum_values"] else "object" if master["data_type"] == "object" else "boolean" if master["data_type"] == "boolean" else "absolute" if master["data_type"] in {"number","integer"} else "text"}
    elif config.get("scorecard_type") == "corporate_credit_v2":
        for dimension in config["indicator_model"]["dimensions"].values():
            for group in dimension["groups"]:
                for item in group["indicators"]:
                    if item["path"] == path:
                        scoring = item["scoring"]
                        spec = {"label":item["label"],"purpose":f"{dimension['label']} / {group['label']}评分输入", "unit":item.get("unit"),
                                "source":"当前固定企业信用模型指标定义", "values":list(scoring.get("scores",{})),
                                "scale":"boolean" if scoring["type"] == "boolean" else "category" if scoring["type"] == "categorical" else None}
                        break
    if not spec and config.get("scorecard_type") == "tech_enterprise_basic":
        key = path.removeprefix("tech_enterprise.")
        if key in _TECH_BOOLEANS and path.startswith("tech_enterprise."):
            label, purpose = _TECH_BOOLEANS[key]
            spec = {"label":label,"purpose":purpose,"scale":"boolean","source":"科创评分引擎"}
        elif path in _TECH:
            spec = {**_TECH[path],"purpose":_TECH_PURPOSES[key],"source":"科创评分引擎与模型影响模拟字段定义"}
    if not spec and path in _EXTRA:
        spec = _EXTRA[path]
    if not spec and path in _EDITABLE and not binding:
        spec = {**_EDITABLE[path],"purpose":"当前模型评分及额度/账期判断的输入", "source":"模型影响模拟字段定义"}

    unit = {"CNY_yuan":"元", "day":"天"}.get(spec.get("unit"), spec.get("unit"))
    scale = spec.get("scale")
    if not scale:
        if unit == "%":
            scale = "percent_points" if path in _WHOLE_PERCENT_PATHS else "fraction" if path in _FRACTION_PATHS else "unspecified"
        else:
            scale = "multiple" if unit == "倍" else "absolute" if unit else "unspecified"
    note = _NOTES.get(scale, "按原字段文本提供。")
    if input_type == "scalar":
        note = "离散枚举接受文本、有限JSON数值或布尔值；按配置去空格并忽略大小写匹配，不接受对象或列表。未知值不自动进入缺失箱。"
    if unit == "亿元":
        note = "以人民币亿元输入；1亿元填写1，不填写100000000。"
    elif unit == "元":
        note = "以人民币元输入；100万元填写1000000，平台不自动换算来源单位。"
    if declared:
        note += {"raw":" 原始资料可通过统一导入或受控补数提供；来源声明仍须独立核验。",
            "derived":" 派生输入应由计算链提供，本声明不会自动建立计算任务，不能通过手工补数替代。",
            "provider":" 外部服务输入应由已接入服务提供，本声明不代表服务已经接通，不能通过手工补数替代。"}[declared.source_kind]
    if declared_invalid:
        note += " 已声明的输入口径无效，须通过评分卡治理修订；不生成导入映射。"
    if path in {"tech_enterprise.controller_education_level","tech_enterprise.specialized_new_enterprise_level"}:
        note += " none=未设定；bachelor=本科，master=硕士，doctor=博士。" if path.endswith("controller_education_level") else " none=未设定；municipal=市级，provincial=省级，national=国家级。"
    result = {
        "contract_version":INPUT_CONTRACT_VERSION,
        "input_type":input_type,
        "label":spec.get("label",path), "purpose":spec.get("purpose","此版本模型的评分输入，业务释义待确认"),
        "unit":unit,"value_scale":scale,"recognized_values":deepcopy(spec.get("values") or (["true","false"] if scale == "boolean" else [])),
        "import_target":None if declared_invalid else declared.import_target if declared else _import_target(path),"definition_status":"needs_confirmation" if declared_invalid or scale == "unspecified" or not spec else "documented",
        "source_basis":spec.get("source","当前定义未提供字段口径"), "note":note,
    }
    if declared:
        result["source_kind"] = declared.source_kind
    return result
