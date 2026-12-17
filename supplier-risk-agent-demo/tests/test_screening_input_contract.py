from copy import deepcopy

import pytest

from backend.decision_screening_readiness import assess_screening_inputs
from backend.decision_supply_contract import build_supply_contract
from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
from rating.indicator_definition_validation import validate_screening_indicator
from tests.test_decision_screening_readiness import definition, graph


def input_binding(path="financial.cash", data_type="numeric", **changes):
    return {"field_path": path, "data_type": data_type, "input_contract": {
        "source_kind": "raw", "value_scale": "boolean" if data_type == "boolean" else "absolute",
        "unit": None if data_type == "boolean" else "元", "purpose": "用于筛查现金风险",
        "source_basis": "最近一期经核对的客户财务报表", "import_target": path, **changes}}


def configured(binding=None):
    item = definition()
    item["scoring_json"]["input_contracts"] = [binding or input_binding()]
    return item


def test_contract_is_validated_without_rewriting_and_frozen_diagnostics_have_no_raw_values():
    item = configured()
    original = deepcopy(item)
    assert validate_screening_indicator(item)["valid"]
    report = assess_screening_inputs({"financial": {"cash": 987654321}}, graph(item))
    contract = report["input_fields"][0]["field_contract"]
    assert contract["unit"] == "元"
    assert contract["source_kind"] == "raw"
    assert contract["import_target"] == "financial.cash"
    assert "987654321" not in str(report)
    assert item == original
    assert "input_contracts" not in definition()["scoring_json"]
    assert assess_screening_inputs({}, graph(definition()))["input_fields"][0]["field_contract"] is None


@pytest.mark.parametrize("change", [
    {"unit": None}, {"value_scale": "fraction"}, {"unit": "%"}, {"purpose": ""},
    {"source_basis": ""}, {"source_kind": "other"}, {"import_target": "current_limit"},
    {"import_target": "financial.other"}, {"import_target": "extensions.__proto__.cash"},
    {"source_kind": "provider"}, {"unknown": "ignored?"},
])
def test_invalid_contract_cannot_enter_tenant_governance(change):
    item = configured(input_binding(**change))
    assert not validate_screening_indicator(item)["valid"]
    with pytest.raises(TenantAssetError):
        TenantAssetRepository._validate_override_config("indicator", "A", item)


@pytest.mark.parametrize("bindings", [None, {}, "cash", [None], [{}], [input_binding(), input_binding()],
    [{**input_binding(), "field_path": "financial.other"}], [{**input_binding(), "data_type": "categorical"}],
    [{**input_binding(), "extra": "ignored?"}], [input_binding()] * 201])
def test_malformed_and_unread_bindings_fail_publication(bindings):
    item = configured()
    item["scoring_json"]["input_contracts"] = bindings
    assert not validate_screening_indicator(item)["valid"]


def test_provider_or_derived_responsibility_does_not_create_a_hand_entry_mapping():
    for source in ("provider", "derived"):
        item = configured(input_binding(source_kind=source, import_target=None))
        assert validate_screening_indicator(item)["valid"]
        screening = assess_screening_inputs({}, graph(item))
        supply = build_supply_contract({"fields": [], "asset_resolution_hash": "a" * 64}, screening)
        assert supply["fields"][0]["field_contract"]["source_kind"] == source
        assert supply["fields"][0]["field_contract"]["import_target"] is None
        assert supply["fields"][0]["exclusion_reason"]
    derived = {**configured(), "layer": "derived", "field_path": None, "expression": "financial_cash"}
    assert not validate_screening_indicator(derived)["valid"]
    derived["scoring_json"].pop("input_contracts")
    assert validate_screening_indicator(derived)["valid"]
    assert assess_screening_inputs({}, graph(derived))["input_fields"] == []


def test_composite_contracts_distinguish_real_counts_from_booleans_in_frozen_evaluator():
    item = definition()
    item["scoring_json"] = {"type": "composite_boolean", "missing_score": 2,
        "input_fields": ["external.changes", "external.flag"],
        "input_contracts": [input_binding("external.changes", unit="次"), input_binding("external.flag", "boolean")],
        "bands": [{"operator": "both_true", "score": 1}, {"operator": "any_true", "score": 2}, {"operator": "none_true", "score": 3}]}
    assert validate_screening_indicator(item)["valid"]
    assets = graph(item)
    assert assess_screening_inputs({"external": {"changes": 0, "flag": False}}, assets)["evaluated_count"] == 1
    for values in ({"changes": True, "flag": False}, {"changes": 0, "flag": 0}, {"changes": "0", "flag": False}):
        report = assess_screening_inputs({"external": values}, assets)
        assert report["evaluated_count"] == 0
        assert report["indicators"][0]["error_code"] == "INDICATOR_INPUT_TYPE_INVALID"


@pytest.mark.parametrize("key,value", [("unit", "万元"), ("value_scale", "multiple"),
    ("source_kind", "provider"), ("input_type", "boolean"), ("import_target", None)])
def test_cross_scope_conflicts_are_excluded_without_choosing_a_contract(key, value):
    screening = assess_screening_inputs({}, graph(configured()))
    field = deepcopy(screening["input_fields"][0])
    field["required"] = True
    field["field_contract"][key] = value
    before = deepcopy(field)
    supply = build_supply_contract({"fields": [field], "asset_resolution_hash": "a" * 64}, screening)
    assert len(supply["fields"]) == 1
    assert supply["fields"][0]["scopes"] == ["scoring", "screening"]
    assert "冲突" in supply["fields"][0]["exclusion_reason"]
    assert len(supply["fields"][0]["references"]) == 2
    assert field == before


def test_consistent_shared_input_merges_references_without_counting_screening_as_scoring():
    screening = assess_screening_inputs({}, graph(configured()))
    field = deepcopy(screening["input_fields"][0])
    field["required"] = True
    readiness = {"fields": [field], "asset_resolution_hash": "a" * 64}
    supply = build_supply_contract(readiness, screening)
    assert len(supply["fields"]) == 1
    assert supply["fields"][0]["exclusion_reason"] is None
    assert supply["fields"][0]["required"]
    only_screening = build_supply_contract({**readiness, "fields": []}, screening)
    assert not only_screening["fields"][0]["required"]
