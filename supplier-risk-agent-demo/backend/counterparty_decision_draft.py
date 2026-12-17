"""Read-only handoff from a committed import to a bounded decision selection."""
from __future__ import annotations

import hashlib
from uuid import uuid4

from sqlalchemy import select

from backend.counterparty_import_repository import CounterpartyImportError, CounterpartyImportRepository
from backend.counterparty_repository import CounterpartyRepository
from backend.db_models import CounterpartyRecord
from backend.repository import RuleCenterReplayDatasetRepository


def prepare_import_decision_draft(repository: CounterpartyImportRepository, tenant_id: str, batch_id: str, *, limit: int, offset: int) -> dict:
    record = repository._record(tenant_id, batch_id)
    try:
        verified = RuleCenterReplayDatasetRepository(repository.session).verified_quality_source(tenant_id, batch_id)
        if hashlib.sha256(record.source_content.encode("utf-8")).hexdigest() != record.source_hash:
            raise ValueError("冻结的导入原文完整性校验失败")
    except ValueError as exc:
        raise CounterpartyImportError("COUNTERPARTY_IMPORT_DRAFT_SOURCE_INVALID", str(exc), 422) from exc

    current = {row.counterparty_id: row for row in repository.session.scalars(select(CounterpartyRecord).where(
        CounterpartyRecord.tenant_id == tenant_id,
        CounterpartyRecord.counterparty_id.in_(verified["counterparty_ids"]),
    )).all()}
    eligible, excluded, seen = [], [], set()
    for frozen in record.normalized_rows_json or []:
        counterparty_id = str(frozen.get("counterparty_id") or frozen.get("id"))
        row = current.get(counterparty_id)
        action = frozen.get("_import_action")
        reason = None
        if action not in {"create", "update"}:
            reason = "not_written_by_batch"
        elif counterparty_id in seen:
            reason = "duplicate_subject"
        elif row is None:
            reason = "counterparty_missing"
        elif row.status != "active":
            reason = "counterparty_archived"
        elif row.profile_hash != verified["profile_hashes"].get(counterparty_id) or row.profile_hash != CounterpartyRepository._profile_hash(row):
            reason = "profile_changed"
        if reason:
            excluded.append({"counterparty_id": counterparty_id, "reason": reason})
        else:
            seen.add(counterparty_id)
            eligible.append({"id":row.counterparty_id,"name":row.name,"counterparty_type":row.counterparty_type,"current_rating":row.current_rating,"source_type":row.source_type})
    return {
        "schema_version": "counterparty-import-decision-draft-v1",
        "tenant_id":tenant_id,"source_batch_id":record.id,"source_import_key":record.import_key,
        "source_preview_hash":record.preview_hash,
        "suggested_job_key":f"IMPORT-DECISION-{record.id[:8].upper()}-{offset // limit + 1}-{uuid4().hex[:8].upper()}",
        "items":eligible[offset:offset+limit],"total":len(eligible),"limit":limit,"offset":offset,
        "excluded":excluded,
        "require_quality_evidence":True,
        "scope":"selection_draft_only",
    }
