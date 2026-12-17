"""Freeze the dispatch evidence request and batch before CI produces evidence."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

from scripts.customer_artifact_request import (
    ADAPTER_CONFIG_KINDS,
    CUSTOMER_EVIDENCE_FILE_OPTIONS,
    ReceptionError,
    load_request,
    customer_evidence_artifact_name,
    valid_adapter_config_expectations,
)
from scripts.release_evidence_age import DEFAULT_DELIVERY_MAX_AGE_HOURS, valid_delivery_max_age
from scripts.release_workflow_options import load_release_options


def resolve_context(options_json: str, legacy_request: str, *, event: str, run_id: str, trusted_workflow_id: str) -> tuple[str, str, str]:
    if not re.fullmatch(r"[1-9][0-9]{0,19}", run_id):
        raise ValueError("release_context_run_invalid")
    if event != "workflow_dispatch":
        return "", f"run-{run_id}", ""
    options = load_release_options(options_json)
    explicit = options.get("customer_artifact_request")
    source = options.get("customer_evidence_source", "auto")
    expected_batch = options.get("release_batch_id") or ""
    if source == "files":
        if explicit is not None:
            raise ReceptionError("release_context_files_with_artifact_request")
        return "", expected_batch or f"run-{run_id}", ""
    if explicit is None and not legacy_request:
        if source == "artifact":
            raise ReceptionError("release_context_artifact_request_missing")
        return "", expected_batch or f"run-{run_id}", ""
    if any(options.get(key) for key in CUSTOMER_EVIDENCE_FILE_OPTIONS):
        raise ReceptionError("mixed_customer_inputs")
    if explicit is not None:
        request = load_request(None, json.dumps(explicit, separators=(",", ":")))
    else:
        request = load_request(None, legacy_request)
    if request["artifact_name"] not in (
        "customer-evidence", customer_evidence_artifact_name(request["run_id"], request["run_attempt"])
    ):
        raise ReceptionError("customer_evidence_artifact_name_invalid")
    if expected_batch and request["release_batch_id"] != expected_batch:
        raise ReceptionError("release_context_batch_mismatch")
    if not re.fullmatch(r"[1-9][0-9]{0,19}", trusted_workflow_id):
        raise ReceptionError("release_context_workflow_id_invalid")
    return json.dumps(request, separators=(",", ":")), request["release_batch_id"], trusted_workflow_id


def main() -> int:
    try:
        request, batch, workflow_id = resolve_context(
            os.environ.get("RELEASE_WORKFLOW_OPTIONS", "{}"),
            os.environ.get("LEGACY_CUSTOMER_ARTIFACT_REQUEST", ""),
            event=os.environ.get("GITHUB_EVENT_NAME", ""), run_id=os.environ.get("GITHUB_RUN_ID", ""),
            trusted_workflow_id=os.environ.get("CUSTOMER_TRUSTED_WORKFLOW_ID", ""),
        )
        age = os.environ.get("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS", "") or str(DEFAULT_DELIVERY_MAX_AGE_HOURS)
        if not re.fullmatch(r"[0-9]{1,3}", age) or not valid_delivery_max_age(int(age)):
            raise ReceptionError("release_context_max_age_invalid")
        age_hours = int(age)
        source = "artifact" if request else "files"
        expectations = ""
        if request:
            expected_configs = {
                kind: digest for kind in ADAPTER_CONFIG_KINDS
                if (digest := os.environ.get(f"CUSTOMER_EXPECTED_{kind.upper()}_CONFIG_SHA256", ""))
            }
            if not valid_adapter_config_expectations(expected_configs):
                raise ReceptionError("adapter_config_expectation_invalid")
            expectations = json.dumps(expected_configs, separators=(",", ":"))
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"customer_artifact_request={request}\nrelease_batch_id={batch}\n"
                         f"trusted_workflow_id={workflow_id}\nresolved_evidence_source={source}\n"
                         f"adapter_config_expectations={expectations}\nrelease_evidence_max_age_hours={age_hours}\n")
    except (ValueError, OSError, KeyError) as error:
        reason = str(error) if isinstance(error, ValueError) else "release_context_output_invalid"
        print(json.dumps({"status": "blocked", "reason_code": reason}))
        if path := os.environ.get("GITHUB_STEP_SUMMARY"):
            try:
                with Path(path).open("a", encoding="utf-8") as summary:
                    action = {
                        "release_context_files_with_artifact_request": "已选择 files。请移除当次候选请求，或切换为 artifact 并移除证据文件路径。",
                        "release_context_artifact_request_missing": "已选择 artifact。请提供本次候选请求，或检查仓库默认请求。",
                        "release_context_batch_mismatch": "候选请求与本次指定的发布批次不一致。请核对批准记录并选取对应请求，不要改写原始请求。",
                        "release_options_batch_invalid": "请填写批准记录中的发布批次编号（最多 128 个字符，仅限英文字母、数字、点、下划线、冒号和连字符，开头须为字母或数字）。",
                        "release_context_workflow_id_invalid": "请从独立批准记录核对 CUSTOMER_EVIDENCE_WORKFLOW_ID；工件模式需要正整数工作流编号。",
                        "adapter_config_expectation_invalid": "请核对独立批准的 OIDC 和备份配置摘要。已填写项须是 64 位小写 SHA-256。",
                        "release_context_max_age_invalid": "请将 PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS 设置为 1 至 168 小时的整数。",
                        "mixed_customer_inputs": "不能同时使用工件接收和手工客户证据选项。请选择 files，或移除手工文件路径和清单摘要。",
                        "release_options_customer_evidence_source_invalid": "customer_evidence_source 只接受 auto、artifact 或 files。",
                    }.get(reason, "请核对本次 `release_options.customer_artifact_request`，"
                                  "或未指定当次请求时检查仓库变量。使用成功尝试的正式证据候选请求。")
                    summary.write("## 无法固定本次发布批次\n\n" + action + "\n")
            except OSError:
                pass
        return 1
    print(json.dumps({"status": "resolved", "artifact_mode": bool(request)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
