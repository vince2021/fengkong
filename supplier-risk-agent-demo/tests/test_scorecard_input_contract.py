from copy import deepcopy

import pytest

from backend.decision_input_contract import describe_model_input
from backend.schemas import ScorecardDefinitionPayload
from backend.scorecard_validation import validate_scorecard
from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
from tests.test_scorecard_center import scorecard


def raw_contract():
    return {"source_kind": "raw", "value_scale": "absolute", "unit": "次",
        "purpose": "近一年股东变更次数用于控制权稳定性评分",
        "source_basis": "客户提供工商变更登记记录，观察窗口为近十二个月",
        "import_target": "extensions.enterprise_risk.shareholder_change"}


def definition_with_contract():
    definition = scorecard()
    definition["indicators"][0]["input_contract"] = raw_contract()
    return definition


def describe(definition):
    item = definition["indicators"][0]
    return describe_model_input(item, {"scorecard_binding": {"config": definition}})


def test_legacy_serialization_preserves_absent_contract_and_bin_nulls():
    legacy = scorecard()
    dumped = ScorecardDefinitionPayload.model_validate(legacy).model_dump()
    assert "input_contract" not in dumped["indicators"][0]
    assert dumped["indicators"][0]["bins"][0]["lower"] is None
    assert describe(legacy)["import_target"] is None
    assert describe(legacy)["definition_status"] == "needs_confirmation"
    assert "source_kind" not in describe(legacy)


def test_explicit_contract_round_trips_semantics_and_provider_has_no_manual_mapping():
    definition = definition_with_contract()
    assert validate_scorecard(definition)["valid"]
    assert ScorecardDefinitionPayload.model_validate(definition).model_dump()["indicators"][0]["input_contract"] == raw_contract()
    result = describe(definition)
    assert result["import_target"] == raw_contract()["import_target"]
    assert result["unit"] == "次"
    assert result["source_kind"] == "raw"
    assert result["definition_status"] == "documented"
    assert result["source_basis"] == raw_contract()["source_basis"]
    for source in ("derived", "provider"):
        item = definition["indicators"][0]
        item["field_path"] = "financial.custom_signal"  # even legacy mappable paths must be excluded
        item["input_contract"] = {**raw_contract(), "source_kind": source, "import_target": None}
        assert validate_scorecard(definition)["valid"]
        assert describe(definition)["import_target"] is None
        assert "不能通过手工补数替代" in describe(definition)["note"]


@pytest.mark.parametrize("patch", [
    {"unit": None}, {"unit": ""}, {"purpose": ""}, {"source_basis": ""},
    {"source_kind": "unknown"}, {"value_scale": "boolean"},
    {"unit": "%"}, {"value_scale": "fraction"},
    {"import_target": None}, {"import_target": "extensions.enterprise_risk.other"},
    {"source_kind": "provider"}, {"unexpected": "ignored?"},
])
def test_invalid_contract_cannot_enable_an_import_mapping_or_tenant_override(patch):
    definition = definition_with_contract()
    definition["indicators"][0]["input_contract"].update(patch)
    assert not validate_scorecard(definition)["valid"]
    assert describe(definition)["import_target"] is None
    assert describe(definition)["definition_status"] == "needs_confirmation"
    for kind, config in (("scorecard", definition), ("model", {"scorecard_binding": {"config": definition}})):
        with pytest.raises(TenantAssetError):
            TenantAssetRepository._validate_override_config(kind, "SME_SCORE" if kind == "scorecard" else "general", config)


@pytest.mark.parametrize("path,target", [
    ("enterprise_risk.__proto__.value", "extensions.enterprise_risk.__proto__.value"),
    ("row_version.value", "extensions.row_version.value"), ("current_limit", "current_limit"),
    ("extensions.custom", "extensions.extensions.custom"),
    ("enterprise_risk.a..b", "extensions.enterprise_risk.a..b"),
    ("enterprise_risk." + "a" * 250, "extensions.enterprise_risk." + "a" * 250),
])
def test_raw_mapping_rejects_unsafe_unprojectable_and_output_paths(path, target):
    definition = definition_with_contract()
    definition["indicators"][0]["field_path"] = path
    definition["indicators"][0]["input_contract"]["import_target"] = target
    assert not validate_scorecard(definition)["valid"]


def test_shared_runtime_field_requires_consistent_semantics_and_explicit_percent_scales():
    definition = definition_with_contract()
    other = deepcopy(definition["indicators"][0])
    other["indicator_code"] = "second"
    definition["indicators"].append(other)
    assert validate_scorecard(definition)["valid"]
    other["input_contract"]["unit"] = "万元"
    assert not validate_scorecard(definition)["valid"]
    definition["indicators"].pop()
    for scale in ("fraction", "percent_points"):
        definition["indicators"][0]["input_contract"].update(unit="%", value_scale=scale)
        assert validate_scorecard(definition)["valid"]
        assert describe(definition)["value_scale"] == scale


def test_global_strategy_amount_cannot_be_redeclared_in_different_units():
    definition = definition_with_contract()
    item = definition["indicators"][0]
    item["field_path"] = "requested_limit"
    item["input_contract"].update(import_target="requested_limit", unit="万元")
    assert not validate_scorecard(definition)["valid"]
    item["input_contract"]["unit"] = "元"
    assert validate_scorecard(definition)["valid"]
