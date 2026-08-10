from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from openhands.agent_server.api import create_app
from openhands.agent_server.config import Config
from openhands.tools.repository_intelligence.models import (
    BuildIndexRequest,
    DependencyEdge,
    DiffAnalysisRequest,
    RepositoryContextRequest,
    RepositoryIntelligenceToggleRequest,
    RepositoryQuery,
)
from openhands.tools.repository_intelligence.service import (
    RepositoryIntelligenceService,
)


def _sample_repository(tmp_path: Path) -> Path:
    repository = tmp_path / "inventory"
    repository.mkdir()
    (repository / "orders.py").write_text(
        "from inventory import restore_stock\n\n"
        "def cancel_order(order_id):\n"
        "    return restore_stock(order_id)\n",
        encoding="utf-8",
    )
    (repository / "inventory.py").write_text(
        "def restore_stock(order_id):\n"
        "    return {'order_id': order_id, 'restored': True}\n",
        encoding="utf-8",
    )
    (repository / "test_orders.py").write_text(
        "from orders import cancel_order\n\n"
        "def test_cancel_order_restores_stock():\n"
        "    assert cancel_order('1')['restored']\n",
        encoding="utf-8",
    )
    return repository


def test_build_search_context_and_diff_analysis(tmp_path: Path) -> None:
    repository = _sample_repository(tmp_path)
    service = RepositoryIntelligenceService(tmp_path / "indexes")

    status = service.build_index(
        BuildIndexRequest(repository_path=str(repository), providers=["local"])
    )

    assert status.state == "indexed"
    assert status.file_count == 3
    assert status.symbol_count == 3
    assert status.graph_ready

    search = service.search_code(
        RepositoryQuery(
            repository_path=str(repository), query="restore_stock", limit=10
        )
    )
    assert any(match.symbol == "restore_stock" for match in search.matches)

    context = service.get_repository_context(
        RepositoryContextRequest(
            repository_path=str(repository), task="fix restore_stock", limit=10
        )
    )
    assert "inventory.py" in context.relevant_files
    assert "orders.py" in context.relevant_files
    assert context.tests == ["test_orders.py"]
    assert context.providers_used == ["local"]

    impact = service.analyze_diff(
        DiffAnalysisRequest(
            repository_path=str(repository),
            diff="diff --git a/inventory.py b/inventory.py\n+++ b/inventory.py\n",
        )
    )
    assert impact.changed_files == ["inventory.py"]
    assert any(edge.source == "orders.py" for edge in impact.relationships)


def test_index_metadata_does_not_copy_source(tmp_path: Path) -> None:
    repository = _sample_repository(tmp_path)
    storage = tmp_path / "indexes"
    service = RepositoryIntelligenceService(storage)

    service.build_index(
        BuildIndexRequest(repository_path=str(repository), providers=["local"])
    )

    stored_files = [path for path in storage.rglob("*") if path.is_file()]
    assert {path.name for path in stored_files} == {"index.json", "state.json"}
    payload = next(
        path for path in stored_files if path.name == "index.json"
    ).read_text(encoding="utf-8")
    assert "return {'order_id'" not in payload


def test_tools_require_user_enabled_built_index(tmp_path: Path) -> None:
    repository = _sample_repository(tmp_path)
    service = RepositoryIntelligenceService(tmp_path / "indexes")

    service.set_enabled(
        RepositoryIntelligenceToggleRequest(
            repository_path=str(repository), enabled=True
        )
    )

    try:
        service.search_code(
            RepositoryQuery(
                repository_path=str(repository), query="restore_stock", limit=10
            )
        )
    except RuntimeError as exc:
        assert "click Build Index" in str(exc)
    else:
        raise AssertionError("search should not build an index implicitly")


def test_git_worktrees_share_the_same_project_index(
    tmp_path: Path, monkeypatch
) -> None:
    service = RepositoryIntelligenceService(tmp_path / "indexes")
    first = tmp_path / "worktree-one"
    second = tmp_path / "worktree-two"
    first.mkdir()
    second.mkdir()
    common_git_dir = tmp_path / "source" / ".git"
    run = Mock(return_value=Mock(returncode=0, stdout=str(common_git_dir)))
    monkeypatch.setattr(
        "openhands.tools.repository_intelligence.service.subprocess.run", run
    )

    assert service._index_path(first) == service._index_path(second)


def test_dependency_analysis_combines_potpie_graph(tmp_path: Path, monkeypatch) -> None:
    repository = _sample_repository(tmp_path)
    service = RepositoryIntelligenceService(tmp_path / "indexes")
    service.build_index(
        BuildIndexRequest(repository_path=str(repository), providers=["local"])
    )
    resolve = Mock(
        return_value=(
            [],
            [
                DependencyEdge(
                    source="inventory.py",
                    target="payments.py",
                    relation="related",
                    provider="potpie",
                )
            ],
        )
    )
    monkeypatch.setattr(service.potpie, "resolve", resolve)

    result = service.analyze_dependencies(str(repository), "inventory.py")

    assert "potpie" in result.providers_used
    assert any(edge.provider == "potpie" for edge in result.edges)


def test_repository_intelligence_rest_flow(tmp_path: Path) -> None:
    repository = _sample_repository(tmp_path)
    service = RepositoryIntelligenceService(tmp_path / "indexes")
    app = create_app(Config(static_files_path=None, session_api_keys=[]))
    app.state.repository_intelligence_service = service

    with TestClient(app) as client:
        initial = client.get(
            "/api/repository-intelligence/status",
            params={"repository_path": str(repository)},
        )
        assert initial.status_code == 200
        assert initial.json()["enabled"] is False

        unavailable = client.post(
            "/api/repository-intelligence/search",
            json={
                "repository_path": str(repository),
                "query": "restore_stock",
            },
        )
        assert unavailable.status_code == 409
        assert "disabled" in unavailable.json()["detail"]

        enabled = client.put(
            "/api/repository-intelligence/enabled",
            json={"repository_path": str(repository), "enabled": True},
        )
        assert enabled.status_code == 200
        assert enabled.json()["enabled"] is True

        built = client.post(
            "/api/repository-intelligence/indexes",
            json={"repository_path": str(repository), "providers": ["local"]},
        )
        assert built.status_code == 200
        assert built.json()["state"] == "indexed"

        context = client.post(
            "/api/repository-intelligence/context",
            json={
                "repository_path": str(repository),
                "task": "restore_stock",
                "limit": 10,
            },
        )
        assert context.status_code == 200
        assert "inventory.py" in context.json()["relevant_files"]
