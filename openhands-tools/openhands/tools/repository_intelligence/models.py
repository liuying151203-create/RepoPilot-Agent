"""Structured contracts for the Repository Intelligence layer."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


IndexState = Literal["not_indexed", "building", "indexed", "error"]
IntelligenceProvider = Literal["local", "sourcebot", "potpie"]


class ProviderStatus(BaseModel):
    name: str
    configured: bool = False
    available: bool = False
    detail: str | None = None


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
    error: str | None = None


class BuildIndexRequest(BaseModel):
    repository_path: str = Field(min_length=1)
    providers: list[IntelligenceProvider] = Field(
        default_factory=lambda: ["local", "sourcebot", "potpie"]
    )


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


class DependencyAnalysisResponse(BaseModel):
    edges: list[DependencyEdge] = Field(default_factory=list)
    impacted_files: list[str] = Field(default_factory=list)
    providers_used: list[str] = Field(default_factory=list)


class DiffAnalysisResponse(BaseModel):
    changed_files: list[str] = Field(default_factory=list)
    impacted_files: list[str] = Field(default_factory=list)
    relationships: list[DependencyEdge] = Field(default_factory=list)


class RepositoryContextResponse(BaseModel):
    task: str
    repository_path: str
    relevant_files: list[str] = Field(default_factory=list)
    symbols: list[CodeSymbol] = Field(default_factory=list)
    relationships: list[DependencyEdge] = Field(default_factory=list)
    tests: list[str] = Field(default_factory=list)
    matches: list[CodeMatch] = Field(default_factory=list)
    providers_used: list[str] = Field(default_factory=list)
    summary: str = ""
