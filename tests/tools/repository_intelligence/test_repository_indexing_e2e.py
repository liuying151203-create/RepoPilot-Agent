import json
import subprocess
from pathlib import Path

import httpx

from openhands.tools.repository_intelligence.models import (
    BuildIndexRequest,
    ProviderStatus,
)
from openhands.tools.repository_intelligence.service import (
    RepositoryIntelligenceService,
)


def _git(repository: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repository), *args],
        capture_output=True,
        check=True,
        text=True,
    )
    return completed.stdout.strip()


def _repository(tmp_path: Path, name: str = "inventory") -> Path:
    repository = tmp_path / name
    repository.mkdir()
    _git(repository, "init")
    _git(repository, "config", "user.name", "RepoPilot Test")
    _git(repository, "config", "user.email", "repopilot@example.com")
    (repository / "inventory.py").write_text("stock = 1\n", encoding="utf-8")
    _git(repository, "add", "inventory.py")
    _git(repository, "commit", "-m", "initial")
    return repository


def _response(method: str, url: str, payload: dict[str, object]) -> httpx.Response:
    return httpx.Response(
        200,
        json=payload,
        request=httpx.Request(method, url),
    )


def _service(
    tmp_path: Path, monkeypatch, *, worker: bool = False
) -> RepositoryIntelligenceService:
    monkeypatch.setenv("OH_SOURCEBOT_URL", "http://sourcebot.local")
    if worker:
        monkeypatch.setenv("OH_SOURCEBOT_WORKER_URL", "http://worker.local")
    service = RepositoryIntelligenceService(tmp_path / "managed")
    monkeypatch.setattr(
        service.potpie,
        "status",
        lambda *args, **kwargs: ProviderStatus(
            name="potpie", capability="context_graph"
        ),
    )

    def get(url: str, **kwargs) -> httpx.Response:
        if url.endswith("/api/health"):
            return _response("GET", url, {"status": "ok"})
        if url.endswith("/api/repos"):
            return _response("GET", url, {"items": []})
        raise AssertionError(f"unexpected GET {url}")

    monkeypatch.setattr(
        "openhands.tools.repository_intelligence.adapters.httpx.get", get
    )
    return service


def _build_search_index(service: RepositoryIntelligenceService, repository: Path):
    return service.build_index(
        BuildIndexRequest(repository_path=str(repository), index_level="code_search")
    )


def test_public_github_repository_is_registered_without_local_snapshot(
    tmp_path: Path, monkeypatch
) -> None:
    repository = _repository(tmp_path)
    _git(
        repository,
        "remote",
        "add",
        "origin",
        "https://github.com/acme/inventory.git",
    )
    service = _service(tmp_path, monkeypatch, worker=True)
    posts: list[tuple[str, dict[str, object]]] = []

    def post(url: str, **kwargs) -> httpx.Response:
        posts.append((url, kwargs["json"]))
        return _response("POST", url, {"queued": True})

    monkeypatch.setattr(
        "openhands.tools.repository_intelligence.adapters.httpx.post", post
    )

    status = _build_search_index(service, repository)

    search = next(item for item in status.providers if item.name == "sourcebot")
    assert search.repository_state == "indexing"
    assert posts == [
        (
            "http://worker.local/api/experimental/add-github-repo",
            {"owner": "acme", "repo": "inventory"},
        )
    ]
    assert not service.sourcebot.snapshot_root.exists()


def test_local_repository_with_origin_uses_managed_snapshot(
    tmp_path: Path, monkeypatch
) -> None:
    repository = _repository(tmp_path)
    original_origin = "ssh://git@example.local/platform/inventory.git"
    _git(repository, "remote", "add", "origin", original_origin)
    service = _service(tmp_path, monkeypatch)

    status = _build_search_index(service, repository)

    search = next(item for item in status.providers if item.name == "sourcebot")
    key = service.sourcebot._snapshot_key(repository)
    snapshot = service.sourcebot.snapshot_root / key
    assert search.repository_state == "indexing"
    assert snapshot.is_dir()
    assert _git(repository, "remote", "get-url", "origin") == original_origin
    assert _git(snapshot, "remote", "get-url", "origin") == str(repository.resolve())
    config = json.loads(service.sourcebot.config_path.read_text(encoding="utf-8"))
    assert config["connections"][f"repopilot-{key}"]["url"] == (
        f"file:///repositories/{key}"
    )


def test_local_repository_without_origin_gets_snapshot_only_origin(
    tmp_path: Path, monkeypatch
) -> None:
    repository = _repository(tmp_path)
    service = _service(tmp_path, monkeypatch)

    _build_search_index(service, repository)

    key = service.sourcebot._snapshot_key(repository)
    snapshot = service.sourcebot.snapshot_root / key
    assert _git(repository, "remote") == ""
    assert _git(snapshot, "remote", "get-url", "origin") == str(repository.resolve())
    assert _git(snapshot, "rev-parse", "HEAD")


def test_local_development_sources_enter_snapshot_and_clear_removes_managed_data(
    tmp_path: Path, monkeypatch
) -> None:
    repository = _repository(tmp_path)
    (repository / "inventory.py").write_text("stock = 2\n", encoding="utf-8")
    (repository / "pricing.py").write_text("price = 3\n", encoding="utf-8")
    (repository / "notes.txt").write_text("not source\n", encoding="utf-8")
    (repository / ".gitignore").write_text("private.py\n", encoding="utf-8")
    (repository / "private.py").write_text("secret = True\n", encoding="utf-8")
    service = _service(tmp_path, monkeypatch)

    _build_search_index(service, repository)

    key = service.sourcebot._snapshot_key(repository)
    snapshot = service.sourcebot.snapshot_root / key
    assert (snapshot / "inventory.py").read_text(encoding="utf-8") == "stock = 2\n"
    assert (snapshot / "pricing.py").is_file()
    assert not (snapshot / "notes.txt").exists()
    assert not (snapshot / "private.py").exists()
    assert _git(repository, "status", "--porcelain")

    service.clear_index(str(repository))

    assert not snapshot.exists()
    config = json.loads(service.sourcebot.config_path.read_text(encoding="utf-8"))
    assert f"repopilot-{key}" not in config["connections"]
    assert (repository / "pricing.py").is_file()
