from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Query, Request

from openhands.tools.repository_intelligence.models import (
    BuildIndexRequest,
    DependencyAnalysisResponse,
    DependencyQuery,
    DiffAnalysisRequest,
    DiffAnalysisResponse,
    RepositoryContextRequest,
    RepositoryContextResponse,
    RepositoryIndexStatus,
    RepositoryIntelligenceToggleRequest,
    RepositoryQuery,
    SearchCodeResponse,
)
from openhands.tools.repository_intelligence.service import (
    RepositoryIntelligenceService,
)


repository_intelligence_router = APIRouter(
    prefix="/repository-intelligence", tags=["Repository Intelligence"]
)


def get_repository_intelligence_service(
    request: Request,
) -> RepositoryIntelligenceService:
    service = getattr(request.app.state, "repository_intelligence_service", None)
    if service is None:
        service = RepositoryIntelligenceService()
        request.app.state.repository_intelligence_service = service
    return service


def _bad_request(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


def _index_state_conflict(exc: RuntimeError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


@repository_intelligence_router.get("/status")
async def get_status(
    request: Request,
    repository_path: str = Query(min_length=1),
) -> RepositoryIndexStatus:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(service.status, repository_path)
    except ValueError as exc:
        raise _bad_request(exc) from exc


@repository_intelligence_router.put("/enabled")
async def set_enabled(
    body: RepositoryIntelligenceToggleRequest, request: Request
) -> RepositoryIndexStatus:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(service.set_enabled, body)
    except ValueError as exc:
        raise _bad_request(exc) from exc


@repository_intelligence_router.post("/indexes")
async def build_index(
    body: BuildIndexRequest, request: Request
) -> RepositoryIndexStatus:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(service.build_index, body)
    except ValueError as exc:
        raise _bad_request(exc) from exc


@repository_intelligence_router.post("/indexes/refresh")
async def refresh_index(
    body: BuildIndexRequest, request: Request
) -> RepositoryIndexStatus:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(service.build_index, body)
    except ValueError as exc:
        raise _bad_request(exc) from exc


@repository_intelligence_router.post("/search")
async def search_code(body: RepositoryQuery, request: Request) -> SearchCodeResponse:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(service.search_code, body)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except RuntimeError as exc:
        raise _index_state_conflict(exc) from exc


@repository_intelligence_router.post("/dependencies")
async def analyze_dependencies(
    body: DependencyQuery, request: Request
) -> DependencyAnalysisResponse:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(
            service.analyze_dependencies,
            body.repository_path,
            body.symbol_or_path,
            body.depth,
        )
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except RuntimeError as exc:
        raise _index_state_conflict(exc) from exc


@repository_intelligence_router.post("/diff")
async def analyze_diff(
    body: DiffAnalysisRequest, request: Request
) -> DiffAnalysisResponse:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(service.analyze_diff, body)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except RuntimeError as exc:
        raise _index_state_conflict(exc) from exc


@repository_intelligence_router.post("/context")
async def get_repository_context(
    body: RepositoryContextRequest, request: Request
) -> RepositoryContextResponse:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(service.get_repository_context, body)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except RuntimeError as exc:
        raise _index_state_conflict(exc) from exc
