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
