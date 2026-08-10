from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from openhands.sdk.tool import ToolExecutor
from openhands.tools.repository_intelligence.definition import (
    AnalyzeDependencyAction,
    AnalyzeDiffAction,
    GetRepositoryContextAction,
    RepositoryIntelligenceObservation,
    SearchCodeAction,
)


if TYPE_CHECKING:
    from openhands.sdk.conversation import LocalConversation


Operation = Literal["context", "search", "dependencies", "diff"]


class RepositoryIntelligenceExecutor(ToolExecutor):
    def __init__(self, repository_path: str, operation: Operation) -> None:
        self.repository_path = str(Path(repository_path).resolve())
        self.operation = operation

    def __call__(
        self,
        action: (
            GetRepositoryContextAction
            | SearchCodeAction
            | AnalyzeDependencyAction
            | AnalyzeDiffAction
        ),
        conversation: LocalConversation | None = None,
    ) -> RepositoryIntelligenceObservation:
        del conversation
        from openhands.tools.repository_intelligence.models import (
            DiffAnalysisRequest,
            RepositoryContextRequest,
            RepositoryQuery,
        )
        from openhands.tools.repository_intelligence.service import (
            RepositoryIntelligenceService,
        )

        service = RepositoryIntelligenceService()
        try:
            if self.operation == "context" and isinstance(
                action, GetRepositoryContextAction
            ):
                result = service.get_repository_context(
                    RepositoryContextRequest(
                        repository_path=self.repository_path,
                        task=action.task,
                        limit=action.limit,
                    )
                )
            elif self.operation == "search" and isinstance(action, SearchCodeAction):
                result = service.search_code(
                    RepositoryQuery(
                        repository_path=self.repository_path,
                        query=action.query,
                        limit=action.limit,
                    )
                )
            elif self.operation == "dependencies" and isinstance(
                action, AnalyzeDependencyAction
            ):
                result = service.analyze_dependencies(
                    self.repository_path, action.symbol_or_path, action.depth
                )
            elif self.operation == "diff" and isinstance(action, AnalyzeDiffAction):
                result = service.analyze_diff(
                    DiffAnalysisRequest(
                        repository_path=self.repository_path, diff=action.diff
                    )
                )
            else:
                raise TypeError(
                    f"Action {type(action).__name__} does not match {self.operation}"
                )
            payload = result.model_dump(mode="json")
            return RepositoryIntelligenceObservation.from_text(
                text=json.dumps(payload, ensure_ascii=False, indent=2),
                operation=self.operation,
                result=payload,
            )
        except Exception as exc:
            return RepositoryIntelligenceObservation.from_text(
                text=str(exc),
                operation=self.operation,
                result={},
                is_error=True,
            )
