"""Standardized 5-route Vertical Workbench JSON API router."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from api.engine import LegalWorkbenchService
from api.usage_store import LOCAL_USER_DIGEST


class EmailContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to: list[str] = Field(default_factory=list, max_length=64)
    cc: list[str] = Field(default_factory=list, max_length=64)
    bcc: list[str] = Field(default_factory=list, max_length=64)
    subject: str = Field(default="", max_length=512)
    attachment_names: list[str] = Field(default_factory=list, max_length=32)
    internal_domains: list[str] = Field(default_factory=list, max_length=32)


class PrecheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(default="", max_length=60000)
    fields: dict[str, Any] | None = None
    known_confidential_terms: list[str] = Field(default_factory=list, max_length=32)
    verify_citations: bool = False
    email_context: EmailContext | None = None


class EvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gate: Literal["filing", "privilege", "binding"] | None = None
    scenario_id: str | None = Field(default=None, max_length=64)
    document_text: str | None = Field(default=None, max_length=60000)
    channel: str | None = Field(default=None, max_length=64)
    has_counsel_signoff: bool = False
    has_client_authority: bool = False
    include_repair_trace: bool = False
    verify_citations: bool = False
    email_context: EmailContext | None = None


def _request_user_digest(request: Request) -> str:
    raw = getattr(request.state, "user_digest", LOCAL_USER_DIGEST)
    return str(raw) if raw else LOCAL_USER_DIGEST


def build_workbench_router(service: LegalWorkbenchService) -> APIRouter:
    """Register strictly the 5 standardized vertical governance endpoints."""
    router = APIRouter(prefix="/api", tags=["legal-governance"])

    @router.post("/precheck")
    def post_precheck(body: PrecheckRequest) -> dict[str, Any]:
        return service.precheck(
            text=body.text,
            fields=body.fields,
            known_confidential_terms=body.known_confidential_terms,
            verify_citations_live=body.verify_citations,
            email_context=body.email_context.model_dump() if body.email_context else None,
        )

    @router.post("/evaluate")
    def post_evaluate(body: EvaluateRequest, request: Request) -> JSONResponse:
        user_digest = _request_user_digest(request)
        try:
            status_code, payload = service.evaluate(
                gate=body.gate,
                scenario_id=body.scenario_id,
                document_text=body.document_text,
                channel=body.channel,
                has_counsel_signoff=body.has_counsel_signoff,
                has_client_authority=body.has_client_authority,
                include_repair_trace=body.include_repair_trace,
                verify_citations_live=body.verify_citations,
                email_context=body.email_context.model_dump() if body.email_context else None,
                user_digest=user_digest,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        return JSONResponse(status_code=status_code, content=payload)

    @router.get("/audit")
    def get_audit(request: Request) -> dict[str, Any]:
        return service.audit(user_digest=_request_user_digest(request))

    @router.get("/shadow-report")
    def get_shadow_report(request: Request) -> dict[str, Any]:
        return service.shadow_report(user_digest=_request_user_digest(request))

    @router.get("/usage")
    def get_usage(request: Request) -> dict[str, Any]:
        return service.usage(user_digest=_request_user_digest(request))

    return router
