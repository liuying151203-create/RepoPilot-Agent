from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from pydantic import Field

from openhands.sdk.tool import (
    Action,
    DeclaredResources,
    Observation,
    ToolAnnotations,
    ToolDefinition,
    register_tool,
)


if TYPE_CHECKING:
    from openhands.sdk.conversation.state import ConversationState


class GetRepositoryContextAction(Action):
    task: str = Field(description="Software engineering task to retrieve context for")
    limit: int = Field(default=20, ge=1, le=100)


class SearchCodeAction(Action):
    query: str = Field(description="Symbol, phrase, or code concept to locate")
    limit: int = Field(default=20, ge=1, le=100)


class AnalyzeDependencyAction(Action):
    symbol_or_path: str = Field(
        description="Symbol or repository-relative file path to analyze"
    )
    depth: int = Field(default=2, ge=1, le=5)


class AnalyzeDiffAction(Action):
    diff: str = Field(description="Git diff text whose impact should be analyzed")


class RepositoryIntelligenceObservation(Observation):
    operation: str
    result: dict[str, Any] = Field(default_factory=dict)


_ANNOTATIONS = ToolAnnotations(
    title="Repository Intelligence",
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)


class _RepositoryIntelligenceToolMixin:
    def declared_resources(self, action: Action) -> DeclaredResources:
        del action
        return DeclaredResources(keys=(), declared=True)


class GetRepositoryContextTool(_RepositoryIntelligenceToolMixin, ToolDefinition):
    """Retrieve task-focused files, symbols, relationships, and tests."""

    @classmethod
    def create(
        cls, conv_state: ConversationState
    ) -> Sequence[GetRepositoryContextTool]:
        from openhands.tools.repository_intelligence.impl import (
            RepositoryIntelligenceExecutor,
        )

        return [
            cls(
                description=(
                    "Retrieve task-focused repository context before planning a code "
                    "change. Combines the local index, Sourcebot search, and Potpie "
                    "graph context when configured."
                ),
                action_type=GetRepositoryContextAction,
                observation_type=RepositoryIntelligenceObservation,
                annotations=_ANNOTATIONS,
                executor=RepositoryIntelligenceExecutor(
                    conv_state.workspace.working_dir, "context"
                ),
            )
        ]


class SearchCodeTool(_RepositoryIntelligenceToolMixin, ToolDefinition):
    """Search indexed code and symbols."""

    @classmethod
    def create(cls, conv_state: ConversationState) -> Sequence[SearchCodeTool]:
        from openhands.tools.repository_intelligence.impl import (
            RepositoryIntelligenceExecutor,
        )

        return [
            cls(
                description=(
                    "Search the repository intelligence index for files and symbols."
                ),
                action_type=SearchCodeAction,
                observation_type=RepositoryIntelligenceObservation,
                annotations=_ANNOTATIONS,
                executor=RepositoryIntelligenceExecutor(
                    conv_state.workspace.working_dir, "search"
                ),
            )
        ]


class AnalyzeDependencyTool(_RepositoryIntelligenceToolMixin, ToolDefinition):
    """Analyze repository dependencies and impact paths."""

    @classmethod
    def create(cls, conv_state: ConversationState) -> Sequence[AnalyzeDependencyTool]:
        from openhands.tools.repository_intelligence.impl import (
            RepositoryIntelligenceExecutor,
        )

        return [
            cls(
                description=(
                    "Find dependency relationships and potentially impacted files for "
                    "a symbol or path."
                ),
                action_type=AnalyzeDependencyAction,
                observation_type=RepositoryIntelligenceObservation,
                annotations=_ANNOTATIONS,
                executor=RepositoryIntelligenceExecutor(
                    conv_state.workspace.working_dir, "dependencies"
                ),
            )
        ]


class AnalyzeDiffTool(_RepositoryIntelligenceToolMixin, ToolDefinition):
    """Analyze Git diff impact using repository relationships."""

    @classmethod
    def create(cls, conv_state: ConversationState) -> Sequence[AnalyzeDiffTool]:
        from openhands.tools.repository_intelligence.impl import (
            RepositoryIntelligenceExecutor,
        )

        return [
            cls(
                description=(
                    "Analyze a Git diff and report changed files, impacted files, and "
                    "dependency relationships."
                ),
                action_type=AnalyzeDiffAction,
                observation_type=RepositoryIntelligenceObservation,
                annotations=_ANNOTATIONS,
                executor=RepositoryIntelligenceExecutor(
                    conv_state.workspace.working_dir, "diff"
                ),
            )
        ]


def register_repository_intelligence_tools() -> None:
    register_tool(GetRepositoryContextTool.name, GetRepositoryContextTool)
    register_tool(SearchCodeTool.name, SearchCodeTool)
    register_tool(AnalyzeDependencyTool.name, AnalyzeDependencyTool)
    register_tool(AnalyzeDiffTool.name, AnalyzeDiffTool)


register_repository_intelligence_tools()
