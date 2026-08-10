from types import SimpleNamespace
from typing import cast

from openhands.sdk.conversation.state import ConversationState
from openhands.sdk.tool.registry import list_registered_tools
from openhands.tools.repository_intelligence import GetRepositoryContextTool
from openhands.tools.repository_intelligence.definition import (
    GetRepositoryContextAction,
    RepositoryIntelligenceObservation,
)
from openhands.tools.repository_intelligence.models import BuildIndexRequest
from openhands.tools.repository_intelligence.service import (
    RepositoryIntelligenceService,
)


def test_repository_intelligence_tools_are_registered() -> None:
    registered = set(list_registered_tools())

    assert {
        "get_repository_context",
        "search_code",
        "analyze_dependency",
        "analyze_diff",
    } <= registered


def test_get_repository_context_tool_uses_built_index(tmp_path, monkeypatch) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "orders.py").write_text(
        "def cancel_order():\n    return restore_stock()\n",
        encoding="utf-8",
    )
    index_dir = tmp_path / "indexes"
    monkeypatch.setenv("OH_REPOSITORY_INTELLIGENCE_DIR", str(index_dir))
    RepositoryIntelligenceService(index_dir).build_index(
        BuildIndexRequest(repository_path=str(repository), providers=["local"])
    )
    state = cast(
        ConversationState,
        SimpleNamespace(workspace=SimpleNamespace(working_dir=str(repository))),
    )
    tool = GetRepositoryContextTool.create(state)[0]

    observation = cast(
        RepositoryIntelligenceObservation,
        tool(GetRepositoryContextAction(task="cancel_order")),
    )

    assert not observation.is_error
    assert "orders.py" in observation.result["relevant_files"]
