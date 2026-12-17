"""Prepare a synthetic sales case through the same APIs as the workspace."""

import hashlib

from backend.document_policy import DOCUMENT_REVIEW_CHECKS

APPROVALS = "/api/v1/approval-cases"
DOCUMENTS = "/api/v1/documents"
LEGACY_REQUEST_ID = "SALES-DEMO-CREDIT-V1"
MANAGER = {"Authorization": "Bearer dev-manager"}
RISK = {"Authorization": "Bearer dev-risk"}
APPROVER = {"Authorization": "Bearer dev-approver"}
DOCUMENT_TYPES = ("营业执照", "近三年审计报告", "征信授权书")


def prepare_approval_demo(client, pinned_assets: dict, review_decision: dict, review_replay: dict) -> dict:
    def request(method, path, headers=MANAGER, **kwargs):
        response = client.request(method, path, headers=headers, **kwargs)
        if not response.is_success:
            raise RuntimeError(f"演示授信：{method} {path} 返回 HTTP {response.status_code}: {response.text[:300]}")
        return response.json()

    legacy = client.get(f"/api/v1/decisions/{LEGACY_REQUEST_ID}", headers=MANAGER)
    if legacy.status_code not in {200, 404}:
        raise RuntimeError(f"无法确认既有演示申请：HTTP {legacy.status_code}")
    previous = legacy.json() if legacy.is_success else {}
    source = previous if previous.get("approval_case_id") else review_decision
    counterparty_id, request_id = source["counterparty_id"], source["request_id"]
    uses_replay_sample = source is review_decision
    if uses_replay_sample:
        champion = review_replay["champion"]
        if (source["decision"]["final_admission"] != "manual_review"
            or source["decision"]["rating"] != champion["rating"]
            or source["decision"]["access_strategy"] != champion["admission"]):
            raise RuntimeError("现行模型的存档结论与回放样本不一致")

    case = request("POST", APPROVALS, json={
        "counterparty_id": counterparty_id, "decision_request_id": request_id,
    })
    path = f"{APPROVALS}/{case['case_id']}"

    def step(action, headers=MANAGER, **body):
        return request("POST", f"{path}/{action}", headers, json={
            "expected_row_version": case["row_version"], **body,
        })

    def verify_samples(types):
        rows = request("GET", DOCUMENTS, params={"case_id": case["case_id"]})
        for document_type in types:
            filename = f"【合成演示】{document_type}.txt"
            content = f"仅用于本地路演，无真实证明效力。\n资料类型：{document_type}\n".encode()
            document = next((row for row in rows if row["original_name"] == filename
                             and row["document_type"] == document_type), None)
            if not document:
                document = request("POST", DOCUMENTS, data={
                    "counterparty_id": counterparty_id, "case_id": case["case_id"], "document_type": document_type,
                }, files={"file": (filename, content, "text/plain")})
            if document["sha256"] != hashlib.sha256(content).hexdigest():
                raise RuntimeError("已有同名资料与演示样本不同，拒绝自动核验")
            if document["review_status"] == "verified":
                continue
            if document["review_status"] != "pending_review":
                raise RuntimeError("已有演示资料经过处置，拒绝覆盖核验结论")
            request("POST", f"{DOCUMENTS}/{document['id']}/review", RISK, json={
                "decision": "verify",
                "comment": "路演合成资料核验，仅用于演示流程",
                "expected_row_version": document["row_version"],
                "checks": [{**check, "status": "pass", "note": "合成样本，不构成客户资料验证"}
                           for check in DOCUMENT_REVIEW_CHECKS],
            })

    # Only prepare this reserved sample. Do not change it after a presenter
    # takes over for signoff, or recreate it after completion.
    if case["current_stage"] == "registration":
        company = request("GET", f"/api/v1/counterparties/{counterparty_id}")
        case = step("advance", payload={
            "registered_name": company["name"], "unified_social_credit_code": company["credit_code"],
            "contact_name": "合成路演联系人",
        })
    if case["current_stage"] == "document_upload":
        verify_samples(DOCUMENT_TYPES[:2])
        case = step("automate")
    if case["current_stage"] == "supplement":
        verify_samples(DOCUMENT_TYPES[2:])
        case = step("automate")
    if case["current_stage"] == "approval_submit":
        case = step("advance", payload={
            "business_type": "【合成演示】供应链赊销", "requested_limit": 123456.78, "requested_term_days": 45,
        })
    if case["current_stage"] == "model_selection":
        case = step("automate", RISK, template_key=pinned_assets["model_key"])
    if case["current_stage"] == "scoring":
        case = step("automate", RISK)
    if case["current_stage"] == "credit_proposal":
        case = step("automate", APPROVER)

    case = request("GET", path)
    origin = case["data"].get("_workflow", {}).get("decision_origin", {})
    verified = request("GET", f"{path}/decision-origin-verification", APPROVER)
    if (verified != {"status": "verified"} or origin.get("request_id") != request_id
        or origin.get("evidence_hash") != source["evidence"]["evidence_hash"]
        or origin.get("model_version") != pinned_assets["model_version"]):
        raise RuntimeError("审批角色无法核对该申请的现行模型决策来源")
    proposal = case["data"].get("credit_proposal", {})
    rating_id = case["data"].get("scoring", {}).get("rating_run_id")
    documents = request("GET", DOCUMENTS, params={"case_id": case["case_id"]})
    authority = case["data"].get("_workflow", {}).get("credit_authority", {})
    if (
        not rating_id or proposal.get("rating_run_id") != rating_id
        or not proposal.get("suggested_limit") or not proposal.get("suggested_payment_term_days")
        or not set(DOCUMENT_TYPES).issubset(row["document_type"] for row in documents
                                           if row["review_status"] == "verified")
        or not authority.get("slots")
    ):
        raise RuntimeError("演示授信缺少资料核验、可信评分、额度账期建议或授权席位")
    facilities = [row for row in request("GET", "/api/v1/credit-facilities", RISK)
                  if row["case_id"] == case["case_id"]]
    if len(facilities) > 1 or (facilities and case["status"] != "已完成"):
        raise RuntimeError("演示申请与授信台账状态不一致")
    return {
        "evidence_scope": "local-synthetic-sales-demo",
        "case_id": case["case_id"],
        "counterparty_id": counterparty_id,
        "source_request_id": request_id,
        "source_evidence_hash": origin["evidence_hash"],
        "source_model_version": origin["model_version"],
        "source_final_admission": origin["final_admission"],
        "source_verified_by_approver": True,
        "uses_replay_sample": uses_replay_sample,
        "current_stage": case["current_stage"],
        "status": case["status"],
        "rating_run_id": rating_id,
        "suggested_limit": proposal["suggested_limit"],
        "suggested_term_days": proposal["suggested_payment_term_days"],
        "pending_signoffs": sum(slot["status"] == "pending" for slot in authority["slots"]),
        "facility_created": bool(facilities),
    }
