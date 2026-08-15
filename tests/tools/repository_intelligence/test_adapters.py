import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

from openhands.tools.repository_intelligence.adapters import (
    PotpieAdapter,
    SourcebotAdapter,
)


def test_sourcebot_status_uses_public_health_endpoint(monkeypatch) -> None:
    monkeypatch.setenv("OH_SOURCEBOT_URL", "http://sourcebot.local")
    response = Mock()
    response.raise_for_status.return_value = None
    get = Mock(return_value=response)
    monkeypatch.setattr(
        "openhands.tools.repository_intelligence.adapters.httpx.get", get
    )

    status = SourcebotAdapter().status()

    assert status.available
    get.assert_called_once_with(
        "http://sourcebot.local/api/health",
        headers={
            "Content-Type": "application/json",
            "X-Sourcebot-Client-Source": "repopilot-harness",
        },
        timeout=15.0,
    )


def test_sourcebot_search_maps_public_api_results(monkeypatch) -> None:
    monkeypatch.setenv("OH_SOURCEBOT_URL", "http://sourcebot.local")
    monkeypatch.setenv("OH_SOURCEBOT_API_KEY", "test-key")
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "files": [
            {
                "fileName": {"text": "src/inventory.py"},
                "chunks": [
                    {
                        "content": "def restore_stock(): pass",
                        "contentStart": {"lineNumber": 42},
                        "symbols": [{"symbol": "restore_stock"}],
                    }
                ],
            }
        ]
    }
    post = Mock(return_value=response)
    monkeypatch.setattr(
        "openhands.tools.repository_intelligence.adapters.httpx.post", post
    )

    matches = SourcebotAdapter().search("restore stock", "mall", 5)

    assert matches[0].path == "src/inventory.py"
    assert matches[0].line == 42
    assert matches[0].symbol == "restore_stock"
    post.assert_called_once_with(
        "http://sourcebot.local/api/search",
        json={
            "query": "restore stock repo:mall",
            "matches": 5,
            "contextLines": 3,
        },
        headers={
            "Content-Type": "application/json",
            "X-Sourcebot-Client-Source": "repopilot-harness",
            "Authorization": "Bearer test-key",
        },
        timeout=15.0,
    )


def test_potpie_registers_repository_when_active_pot_is_unrelated(
    tmp_path: Path, monkeypatch
) -> None:
    repository = tmp_path / "Inventory_Service"
    repository.mkdir()
    adapter = PotpieAdapter()
    calls: list[tuple[str, ...]] = []

    def run(_repository: Path, *args: str):
        calls.append(args)
        if args == ("pot", "info"):
            return {
                "active_pot": {"id": "other", "name": "other"},
                "current_repo": {
                    "reason": "active_pot",
                    "effective_pot": {"id": "other", "name": "other"},
                },
            }
        return {"id": "new-pot"}

    monkeypatch.setattr(adapter, "_run", run)

    status = adapter.ensure_repository(repository)

    assert status.available
    assert calls == [
        ("pot", "info"),
        (
            "pot",
            "create",
            "repopilot-inventory-service",
            "--repo",
            ".",
            "--use",
        ),
    ]


def test_sourcebot_snapshot_includes_local_source_changes_without_mutating_origin(
    tmp_path: Path, monkeypatch
) -> None:
    repository = tmp_path / "local-repository"
    repository.mkdir()
    subprocess.run(["git", "init", str(repository)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repository), "config", "user.name", "Test"], check=True
    )
    subprocess.run(
        ["git", "-C", str(repository), "config", "user.email", "test@example.com"],
        check=True,
    )
    (repository / "app.py").write_text("value = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repository), "add", "app.py"], check=True)
    subprocess.run(
        ["git", "-C", str(repository), "commit", "-m", "initial"],
        check=True,
        capture_output=True,
    )
    (repository / "app.py").write_text("value = 2\n", encoding="utf-8")
    (repository / "new.py").write_text("new_value = 3\n", encoding="utf-8")
    (repository / "notes.txt").write_text("not indexed\n", encoding="utf-8")
    (repository / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    (repository / "ignored.py").write_text("secret = True\n", encoding="utf-8")

    storage = tmp_path / "managed"
    monkeypatch.setenv("OH_SOURCEBOT_CONFIG_PATH", str(storage / "config.json"))
    adapter = SourcebotAdapter(storage)
    key = adapter._create_snapshot(repository)
    adapter._upsert_local_connection(key)

    snapshot = adapter.snapshot_root / key
    assert (snapshot / "app.py").read_text(encoding="utf-8") == "value = 2\n"
    assert (snapshot / "new.py").is_file()
    assert not (snapshot / "notes.txt").is_file()
    assert not (snapshot / "ignored.py").is_file()
    assert (
        SourcebotAdapter._git(repository, "remote", "get-url", "origin", check=False)
        == ""
    )
    config = json.loads(adapter.config_path.read_text(encoding="utf-8"))
    assert config["connections"][f"repopilot-{key}"]["url"] == (
        f"file:///repositories/{key}"
    )
    (repository / "new.py").write_text("new_value = 4\n", encoding="utf-8")
    refreshed_key = adapter._create_snapshot(repository)
    assert refreshed_key == key
    assert (snapshot / "new.py").read_text(encoding="utf-8") == "new_value = 4\n"


def test_potpie_baseline_uses_verified_idempotent_bulk_apply(
    tmp_path: Path, monkeypatch
) -> None:
    repository = tmp_path / "inventory"
    repository.mkdir()
    adapter = PotpieAdapter(tmp_path / "managed")
    calls: list[tuple[str, ...]] = []

    def run(_repository: Path, *args: str):
        calls.append(args)
        if args == ("pot", "info"):
            return {
                "current_repo": {
                    "reason": "repo_default",
                    "effective_pot": {"id": "pot-1", "name": "inventory"},
                }
            }
        return {"applied": True}

    monkeypatch.setattr(adapter, "_run", run)
    status = adapter.ensure_repository(
        repository, {"files": ["inventory.py"], "dependencies": []}
    )

    assert status.repository_state == "indexed"
    bulk_call = calls[-1]
    assert bulk_call[:3] == ("graph", "bulk", "apply")
    assert "--verify" in bulk_call
    assert "--idempotency-key" in bulk_call
    baseline_path = Path(bulk_call[bulk_call.index("--file") + 1])
    operations = json.loads(baseline_path.read_text(encoding="utf-8"))["operations"]
    assert operations[0]["subject"]["type"] == "Repository"
    assert operations[2]["subgraph"] == "infra_topology"
    assert isinstance(operations[2]["evidence"], list)


def test_potpie_graph_neighborhood_maps_daemon_contract(
    tmp_path: Path, monkeypatch
) -> None:
    repository = tmp_path / "inventory"
    repository.mkdir()
    monkeypatch.setenv("OH_POTPIE_URL", "http://context.local")
    adapter = PotpieAdapter(tmp_path / "managed")
    monkeypatch.setattr(
        adapter,
        "_run",
        Mock(
            return_value={
                "current_repo": {
                    "reason": "repo_default",
                    "effective_pot": {"id": "pot-1"},
                }
            }
        ),
    )
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "nodes": [{"id": "service:inventory", "caption": "Inventory"}],
        "edges": [],
    }
    get = Mock(return_value=response)
    monkeypatch.setattr(
        "openhands.tools.repository_intelligence.adapters.httpx.get", get
    )

    graph = adapter.graph(repository, node_id="service:inventory")

    assert graph.nodes[0].caption == "Inventory"
    get.assert_called_once_with(
        "http://context.local/ui/api/neighborhood",
        params={"pot": "pot-1", "key": "service:inventory", "depth": 1},
        timeout=45.0,
    )
