"""Structured contracts for the Repository Intelligence layer."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


IndexState = Literal["not_indexed", "building", "indexed", "error"]
IntelligenceProvider = Literal["local", "sourcebot", "potpie"]
IntelligenceLevel = Literal["repository_map", "code_search", "context_graph"]
Capability = Literal["repository_map", "code_search", "context_graph"]
ProviderServiceState = Literal["unavailable", "ready"]
ProviderRepositoryState = Literal[
    "not_built", "preparing", "indexing", "indexed", "error"
]
IndexTaskState = Literal[
    "queued", "running", "succeeded", "failed", "cancelling", "cancelled"
]
IndexTaskLogLevel = Literal["info", "warning", "error"]


class ProviderStatus(BaseModel):
    name: str
    configured: bool = False
    available: bool = False
    detail: str | None = None
    service_state: ProviderServiceState = "unavailable"
    repository_state: ProviderRepositoryState = "not_built"
    capability: Capability = "repository_map"
    selected: bool = False
    supports_build: bool = True
    supports_refresh: bool = True
    supports_visualization: bool = False
    indexed_at: datetime | None = None
    item_count: int = 0
    credential_configured: bool = False
    requires_credential: bool = False


class RepositoryIdentity(BaseModel):
    """Stable repository identity plus the concrete agent workspace identity."""

    repository_id: str
    workspace_id: str
    common_dir: str
    canonical_remote: str | None = None
    revision: str | None = None


class CodeSymbol(BaseModel):
    name: str
    kind: str
    path: str
    line: int | None = None
    provider: str = "local"


class CodeMatch(BaseModel):
    path: str
    line: int | None = None
    symbol: str | None = None
    snippet: str | None = None
    score: float = 0.0
    provider: str = "local"


class DependencyEdge(BaseModel):
    source: str
    target: str
    relation: str = "imports"
    provider: str = "local"


class RepositoryIndexStatus(BaseModel):
    repository_path: str
    repository_name: str
    enabled: bool = False
    state: IndexState = "not_indexed"
    file_count: int = 0
    symbol_count: int = 0
    relationship_count: int = 0
    graph_ready: bool = False
    updated_at: datetime | None = None
    providers: list[ProviderStatus] = Field(default_factory=list)
    index_level: IntelligenceLevel = "repository_map"
    capabilities: list[Capability] = Field(default_factory=lambda: ["repository_map"])
    error: str | None = None


class BuildIndexRequest(BaseModel):
    repository_path: str = Field(min_length=1)
    index_level: IntelligenceLevel | None = None
    providers: list[IntelligenceProvider] = Field(
        default_factory=lambda: ["local", "sourcebot", "potpie"]
    )


class IndexTaskLog(BaseModel):
    timestamp: datetime
    level: IndexTaskLogLevel = "info"
    stage: Capability | None = None
    progress: int = Field(default=0, ge=0, le=100)
    message: str


class RepositoryIndexTask(BaseModel):
    id: str
    repository_path: str
    index_level: IntelligenceLevel
    state: IndexTaskState = "queued"
    progress: int = Field(default=0, ge=0, le=100)
    stage: Capability | None = None
    attempt: int = Field(default=1, ge=1)
    max_attempts: int = Field(default=3, ge=1)
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    logs: list[IndexTaskLog] = Field(default_factory=list)
    result: RepositoryIndexStatus | None = None


class RepositoryIntelligenceLevelRequest(BaseModel):
    repository_path: str = Field(min_length=1)
    index_level: IntelligenceLevel


class RepositoryIntelligenceToggleRequest(BaseModel):
    repository_path: str = Field(min_length=1)
    enabled: bool


class RepositoryQuery(BaseModel):
    repository_path: str = Field(min_length=1)
    query: str = Field(min_length=1)
    limit: int = Field(default=20, ge=1, le=100)


class DependencyQuery(BaseModel):
    repository_path: str = Field(min_length=1)
    symbol_or_path: str = Field(min_length=1)
    depth: int = Field(default=2, ge=1, le=5)


class DiffAnalysisRequest(BaseModel):
    repository_path: str = Field(min_length=1)
    diff: str = Field(min_length=1)


class RepositoryContextRequest(BaseModel):
    repository_path: str = Field(min_length=1)
    task: str = Field(min_length=1)
    limit: int = Field(default=20, ge=1, le=100)


class SearchCodeResponse(BaseModel):
    matches: list[CodeMatch] = Field(default_factory=list)
    providers_used: list[str] = Field(default_factory=list)
    providers_queried: list[str] = Field(default_factory=list)
    capabilities_used: list[Capability] = Field(default_factory=list)
    capability_contributions: dict[Capability, int] = Field(default_factory=dict)
    index_level: IntelligenceLevel = "repository_map"


class DependencyAnalysisResponse(BaseModel):
    edges: list[DependencyEdge] = Field(default_factory=list)
    impacted_files: list[str] = Field(default_factory=list)
    providers_used: list[str] = Field(default_factory=list)
    capabilities_used: list[Capability] = Field(default_factory=list)
    capability_contributions: dict[Capability, int] = Field(default_factory=dict)
    index_level: IntelligenceLevel = "repository_map"


class DiffAnalysisResponse(BaseModel):
    changed_files: list[str] = Field(default_factory=list)
    impacted_files: list[str] = Field(default_factory=list)
    relationships: list[DependencyEdge] = Field(default_factory=list)
    capabilities_used: list[Capability] = Field(default_factory=list)
    capability_contributions: dict[Capability, int] = Field(default_factory=dict)
    index_level: IntelligenceLevel = "repository_map"


class RepositoryContextResponse(BaseModel):
    task: str
    repository_path: str
    relevant_files: list[str] = Field(default_factory=list)
    symbols: list[CodeSymbol] = Field(default_factory=list)
    relationships: list[DependencyEdge] = Field(default_factory=list)
    tests: list[str] = Field(default_factory=list)
    matches: list[CodeMatch] = Field(default_factory=list)
    providers_used: list[str] = Field(default_factory=list)
    capabilities_used: list[Capability] = Field(default_factory=list)
    capability_contributions: dict[Capability, int] = Field(default_factory=dict)
    index_level: IntelligenceLevel = "repository_map"
    summary: str = ""


class IntelligenceGraphNode(BaseModel):
    id: str
    type: str = "Entity"
    caption: str
    summary: str | None = None
    properties: dict[str, object] = Field(default_factory=dict)


class IntelligenceGraphEdge(BaseModel):
    id: str
    source: str
    target: str
    relation: str


class IntelligenceGraphResponse(BaseModel):
    nodes: list[IntelligenceGraphNode] = Field(default_factory=list)
    edges: list[IntelligenceGraphEdge] = Field(default_factory=list)
    truncated: bool = False
    index_level: IntelligenceLevel = "context_graph"
