from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, SecretStr

from openhands.agent_server.config import Config
from openhands.agent_server.persistence import get_secrets_store
from openhands.agent_server.repository_intelligence.task_manager import (
    RepositoryIndexTaskManager,
)
from openhands.tools.repository_intelligence.models import (
    BuildIndexRequest,
    DependencyAnalysisResponse,
    DependencyQuery,
    DiffAnalysisRequest,
    DiffAnalysisResponse,
    IntelligenceGraphResponse,
    RepositoryContextRequest,
    RepositoryContextResponse,
    RepositoryIndexStatus,
    RepositoryIndexTask,
    RepositoryIntelligenceLevelRequest,
    RepositoryIntelligenceToggleRequest,
    RepositoryQuery,
    SearchCodeResponse,
)
from openhands.tools.repository_intelligence.service import (
    RepositoryIntelligenceService,
    configure_sourcebot_api_key_provider,
)


repository_intelligence_router = APIRouter(
    prefix="/repository-intelligence", tags=["Repository Intelligence"]
)

_CODE_SEARCH_SECRET_NAME = "REPOPILOT_CODE_SEARCH_API_KEY"


class CodeSearchCredentialRequest(BaseModel):
    api_key: SecretStr


class RepositoryIntelligenceCredentialStatus(BaseModel):
    code_search_configured: bool = False
    code_search_source: Literal["none", "environment", "secure_store"] = "none"
    secure_storage_available: bool = False
    secure_storage_detail: str | None = None


def _config(request: Request) -> Config:
    return request.app.state.config


def _environment_code_search_key() -> str:
    return os.getenv("OH_SOURCEBOT_API_KEY", "").strip()


def _stored_code_search_key(config: Config) -> str | None:
    return get_secrets_store(config).get_secret(_CODE_SEARCH_SECRET_NAME)


def _code_search_key(config: Config) -> str | None:
    return _environment_code_search_key() or _stored_code_search_key(config)


def configure_repository_intelligence_credentials(
    config_provider: Callable[[], Config],
) -> None:
    configure_sourcebot_api_key_provider(lambda: _code_search_key(config_provider()))


def _credential_status(request: Request) -> RepositoryIntelligenceCredentialStatus:
    config = _config(request)
    if _environment_code_search_key():
        source: Literal["none", "environment", "secure_store"] = "environment"
    elif _stored_code_search_key(config):
        source = "secure_store"
    else:
        source = "none"
    return RepositoryIntelligenceCredentialStatus(
        code_search_configured=source != "none",
        code_search_source=source,
        secure_storage_available=config.secret_key is not None,
        secure_storage_detail=(
            None
            if config.secret_key is not None
            else "Secure credential storage requires OH_SECRET_KEY"
        ),
    )


def get_repository_intelligence_service(
    request: Request,
) -> RepositoryIntelligenceService:
    service = getattr(request.app.state, "repository_intelligence_service", None)
    if service is None:
        service = RepositoryIntelligenceService()
        request.app.state.repository_intelligence_service = service
    return service


def get_repository_index_task_manager(
    request: Request,
) -> RepositoryIndexTaskManager:
    manager = getattr(request.app.state, "repository_index_task_manager", None)
    if manager is None:
        manager = RepositoryIndexTaskManager(
            get_repository_intelligence_service(request)
        )
        request.app.state.repository_index_task_manager = manager
    return manager


@repository_intelligence_router.get("/credentials")
async def get_credentials(
    request: Request,
) -> RepositoryIntelligenceCredentialStatus:
    return await asyncio.to_thread(_credential_status, request)


@repository_intelligence_router.put("/credentials/code-search")
async def set_code_search_credential(
    body: CodeSearchCredentialRequest, request: Request
) -> RepositoryIntelligenceCredentialStatus:
    if _environment_code_search_key():
        raise HTTPException(
            status_code=409,
            detail="Code search credential is managed by the server environment",
        )
    if _config(request).secret_key is None:
        raise HTTPException(
            status_code=409,
            detail="Secure credential storage requires OH_SECRET_KEY",
        )
    value = body.api_key.get_secret_value().strip()
    if not value:
        raise HTTPException(status_code=422, detail="API key must not be empty")
    store = get_secrets_store(_config(request))
    await asyncio.to_thread(
        store.set_secret,
        _CODE_SEARCH_SECRET_NAME,
        value,
        "RepoPilot managed code search credential",
    )
    return await asyncio.to_thread(_credential_status, request)


@repository_intelligence_router.delete("/credentials/code-search")
async def clear_code_search_credential(
    request: Request,
) -> RepositoryIntelligenceCredentialStatus:
    if _environment_code_search_key():
        raise HTTPException(
            status_code=409,
            detail="Code search credential is managed by the server environment",
        )
    store = get_secrets_store(_config(request))
    await asyncio.to_thread(store.delete_secret, _CODE_SEARCH_SECRET_NAME)
    return await asyncio.to_thread(_credential_status, request)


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


@repository_intelligence_router.put("/level")
async def set_level(
    body: RepositoryIntelligenceLevelRequest, request: Request
) -> RepositoryIndexStatus:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(service.set_level, body)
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


@repository_intelligence_router.post("/index-tasks", status_code=202)
async def start_index_task(
    body: BuildIndexRequest, request: Request
) -> RepositoryIndexTask:
    manager = get_repository_index_task_manager(request)
    try:
        return manager.start(body)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except RuntimeError as exc:
        raise _index_state_conflict(exc) from exc


@repository_intelligence_router.get("/index-tasks/latest")
async def get_latest_index_task(
    request: Request,
    repository_path: str = Query(min_length=1),
) -> RepositoryIndexTask | None:
    return get_repository_index_task_manager(request).latest(repository_path)


@repository_intelligence_router.get("/index-tasks/{task_id}")
async def get_index_task(task_id: str, request: Request) -> RepositoryIndexTask:
    task = get_repository_index_task_manager(request).get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Index task not found")
    return task


@repository_intelligence_router.post("/index-tasks/{task_id}/retry", status_code=202)
async def retry_index_task(task_id: str, request: Request) -> RepositoryIndexTask:
    try:
        return get_repository_index_task_manager(request).retry(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Index task not found") from exc
    except RuntimeError as exc:
        raise _index_state_conflict(exc) from exc


@repository_intelligence_router.post("/index-tasks/{task_id}/cancel")
async def cancel_index_task(task_id: str, request: Request) -> RepositoryIndexTask:
    try:
        return get_repository_index_task_manager(request).cancel(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Index task not found") from exc
    except RuntimeError as exc:
        raise _index_state_conflict(exc) from exc


@repository_intelligence_router.delete("/indexes")
async def clear_index(
    request: Request,
    repository_path: str = Query(min_length=1),
) -> RepositoryIndexStatus:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(service.clear_index, repository_path)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except RuntimeError as exc:
        raise _index_state_conflict(exc) from exc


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


@repository_intelligence_router.get("/graph")
async def get_graph(
    request: Request,
    repository_path: str = Query(min_length=1),
    limit: int = Query(default=200, ge=1, le=1000),
) -> IntelligenceGraphResponse:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(service.graph, repository_path, limit=limit)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except RuntimeError as exc:
        raise _index_state_conflict(exc) from exc


@repository_intelligence_router.get("/graph/neighborhood")
async def get_graph_neighborhood(
    request: Request,
    repository_path: str = Query(min_length=1),
    node_id: str = Query(min_length=1),
    limit: int = Query(default=100, ge=1, le=500),
) -> IntelligenceGraphResponse:
    service = get_repository_intelligence_service(request)
    try:
        return await asyncio.to_thread(
            service.graph,
            repository_path,
            node_id=node_id,
            limit=limit,
        )
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except RuntimeError as exc:
        raise _index_state_conflict(exc) from exc
