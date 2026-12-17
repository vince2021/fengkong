from __future__ import annotations

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.database import validate_database_configuration
from backend.routers import approvals, audit, auth, authority_policies, counterparties, credit_facilities, credit_reports, decision_governance, decision_jobs, decisions, documents, enterprise_data, governance_evidence, health, indicator_center, indicator_observations, model_governance, models, notifications, operations, product_packages, rule_center, sales_demo, tenant_admin, tenant_assets, tenant_rollouts
from backend.security import validate_security_configuration
from backend.secret_provider import validate_secret_provider_configuration
from backend.storage import ObjectStorageUnavailableError
from backend.model_evidence_transactions import ModelGovernanceUnavailableError


validate_security_configuration()
validate_database_configuration()
validate_secret_provider_configuration()


app = FastAPI(
    title="客商信用风险平台 API",
    description="客户/供应商准入、评级、审批、额度策略与模型影响分析接口。",
    version="0.1.0",
)


@app.exception_handler(ObjectStorageUnavailableError)
async def object_storage_unavailable(_request, _exc: ObjectStorageUnavailableError):
    return JSONResponse(status_code=503, content={
        "detail": "对象存储暂不可用，请联系管理员核查连接、权限和存储配置",
        "reason_code": "object_storage_unavailable",
    })


@app.exception_handler(RequestValidationError)
async def request_validation_error(_request, exc: RequestValidationError):
    # Pydantic includes raw inputs and exception contexts. Those may contain
    # secrets or non-JSON NaN/Infinity, turning a validation failure into a 500.
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]})


@app.exception_handler(ModelGovernanceUnavailableError)
async def model_governance_unavailable(_request, exc: ModelGovernanceUnavailableError):
    return JSONResponse(status_code=503, content={
        "detail": str(exc),
        "reason_code": "model_governance_unavailable",
    })


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:3000", "http://localhost:3000", "http://127.0.0.1:5173", "http://localhost:5173"],
    allow_origin_regex=r"^http://(?:127\.0\.0\.1|localhost):\d+$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Package-Hash", "X-Evidence-Hash"],
)

API_PREFIX = "/api/v1"
app.include_router(health.router, prefix=API_PREFIX)
app.include_router(counterparties.router, prefix=API_PREFIX)
app.include_router(governance_evidence.router, prefix=API_PREFIX)
app.include_router(models.router, prefix=API_PREFIX)
app.include_router(approvals.router, prefix=API_PREFIX)
app.include_router(authority_policies.router, prefix=API_PREFIX)
app.include_router(audit.router, prefix=API_PREFIX)
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(documents.router, prefix=API_PREFIX)
app.include_router(notifications.router, prefix=API_PREFIX)
app.include_router(operations.router, prefix=API_PREFIX)
app.include_router(model_governance.router, prefix=API_PREFIX)
app.include_router(credit_facilities.router, prefix=API_PREFIX)
app.include_router(credit_reports.router, prefix=API_PREFIX)
app.include_router(decision_governance.router, prefix=API_PREFIX)
app.include_router(enterprise_data.router, prefix=API_PREFIX)
app.include_router(indicator_observations.router, prefix=API_PREFIX)
app.include_router(indicator_center.router, prefix=API_PREFIX)
app.include_router(rule_center.router, prefix=API_PREFIX)
app.include_router(sales_demo.router, prefix=API_PREFIX)
app.include_router(decision_jobs.router, prefix=API_PREFIX)
app.include_router(decisions.router, prefix=API_PREFIX)
app.include_router(tenant_admin.router, prefix=API_PREFIX)
app.include_router(product_packages.router, prefix=API_PREFIX)
app.include_router(tenant_assets.router, prefix=API_PREFIX)
app.include_router(tenant_rollouts.router, prefix=API_PREFIX)
app.include_router(tenant_rollouts.definition_router, prefix=API_PREFIX)


@app.get("/", include_in_schema=False)
def root() -> dict:
    return {"service": "supplier-risk-api", "docs": "/docs", "health": f"{API_PREFIX}/health"}
