import asyncio
import time
from pathlib import Path

from fastapi.testclient import TestClient

from openhands.agent_server.api import create_app
from openhands.agent_server.config import Config
from openhands.agent_server.repository_intelligence.task_manager import (
    RepositoryIndexTaskManager,
)
from openhands.tools.repository_intelligence.models import (
    BuildIndexRequest,
    RepositoryIndexStatus,
    RepositoryIndexTask,
)
from openhands.tools.repository_intelligence.service import (
    BuildCancellationCheck,
    BuildProgressCallback,
    IndexBuildCancelled,
    RepositoryIntelligenceService,
)


def _repository(tmp_path: Path) -> Path:
    repository = tmp_path / "inventory"
    repository.mkdir()
    (repository / "inventory.py").write_text("stock = 1\n", encoding="utf-8")
    return repository


def _result(repository: Path) -> RepositoryIndexStatus:
    return RepositoryIndexStatus(
        repository_path=str(repository),
        repository_name=repository.name,
        enabled=True,
        state="indexed",
    )


async def _wait_for_state(
    manager: RepositoryIndexTaskManager,
    task_id: str,
    state: str,
) -> RepositoryIndexTask:
    for _ in range(200):
        task = manager.get(task_id)
        assert task is not None
        if task.state == state:
            return task
        await asyncio.sleep(0.01)
    raise AssertionError(f"task {task_id} did not reach {state}")


async def test_index_task_persists_structured_progress(
    tmp_path: Path, monkeypatch
) -> None:
    repository = _repository(tmp_path)
    service = RepositoryIntelligenceService(tmp_path / "indexes")

    def build(
        request: BuildIndexRequest,
        *,
        progress_callback: BuildProgressCallback | None = None,
        cancellation_check: BuildCancellationCheck | None = None,
    ) -> RepositoryIndexStatus:
        assert progress_callback is not None
        progress_callback("repository_map", 25, "Repository scan started")
        progress_callback("repository_map", 100, "Repository scan completed")
        return _result(repository)

    monkeypatch.setattr(service, "build_index", build)
    manager = RepositoryIndexTaskManager(service)

    created = manager.start(
        BuildIndexRequest(repository_path=str(repository), providers=["local"])
    )
    completed = await _wait_for_state(manager, created.id, "succeeded")

    assert completed.progress == 100
    assert completed.stage == "repository_map"
    assert any(
        log.progress == 25
        and log.stage == "repository_map"
        and log.message == "Repository scan started"
        for log in completed.logs
    )
    restored = RepositoryIndexTaskManager(service).get(created.id)
    assert restored is not None
    assert restored.state == "succeeded"
    assert restored.result is not None


async def test_failed_index_task_can_retry(tmp_path: Path, monkeypatch) -> None:
    repository = _repository(tmp_path)
    service = RepositoryIntelligenceService(tmp_path / "indexes")
    attempts = 0

    def build(
        request: BuildIndexRequest,
        *,
        progress_callback: BuildProgressCallback | None = None,
        cancellation_check: BuildCancellationCheck | None = None,
    ) -> RepositoryIndexStatus:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("temporary indexing failure")
        return _result(repository)

    monkeypatch.setattr(service, "build_index", build)
    manager = RepositoryIndexTaskManager(service)
    created = manager.start(
        BuildIndexRequest(repository_path=str(repository), providers=["local"])
    )
    failed = await _wait_for_state(manager, created.id, "failed")

    assert failed.error == "temporary indexing failure"
    retried = manager.retry(created.id)
    completed = await _wait_for_state(manager, retried.id, "succeeded")

    assert completed.attempt == 2
    assert attempts == 2
    assert any("retry 2" in log.message for log in completed.logs)


async def test_active_index_task_can_be_cancelled(tmp_path: Path, monkeypatch) -> None:
    repository = _repository(tmp_path)
    service = RepositoryIntelligenceService(tmp_path / "indexes")

    def build(
        request: BuildIndexRequest,
        *,
        progress_callback: BuildProgressCallback | None = None,
        cancellation_check: BuildCancellationCheck | None = None,
    ) -> RepositoryIndexStatus:
        assert progress_callback is not None
        assert cancellation_check is not None
        progress_callback("repository_map", 10, "Scanning")
        while not cancellation_check():
            time.sleep(0.005)
        raise IndexBuildCancelled("cancelled")

    monkeypatch.setattr(service, "build_index", build)
    manager = RepositoryIndexTaskManager(service)
    created = manager.start(
        BuildIndexRequest(repository_path=str(repository), providers=["local"])
    )
    await _wait_for_state(manager, created.id, "running")

    cancelling = manager.cancel(created.id)
    cancelled = await _wait_for_state(manager, created.id, "cancelled")

    assert cancelling.state == "cancelling"
    assert cancelled.finished_at is not None
    assert any(log.message == "Cancellation requested" for log in cancelled.logs)


def test_index_task_rest_endpoints(tmp_path: Path, monkeypatch) -> None:
    repository = _repository(tmp_path)
    service = RepositoryIntelligenceService(tmp_path / "indexes")

    def build(
        request: BuildIndexRequest,
        *,
        progress_callback: BuildProgressCallback | None = None,
        cancellation_check: BuildCancellationCheck | None = None,
    ) -> RepositoryIndexStatus:
        if progress_callback is not None:
            progress_callback("repository_map", 100, "Completed")
        return _result(repository)

    monkeypatch.setattr(service, "build_index", build)
    app = create_app(Config(static_files_path=None, session_api_keys=[]))
    app.state.repository_intelligence_service = service

    with TestClient(app) as client:
        created = client.post(
            "/api/repository-intelligence/index-tasks",
            json={"repository_path": str(repository), "providers": ["local"]},
        )
        assert created.status_code == 202
        task_id = created.json()["id"]
        detail = client.get(f"/api/repository-intelligence/index-tasks/{task_id}")
        for _ in range(100):
            if detail.json()["state"] == "succeeded":
                break
            time.sleep(0.01)
            detail = client.get(f"/api/repository-intelligence/index-tasks/{task_id}")
        assert detail.json()["state"] == "succeeded"

        latest = client.get(
            "/api/repository-intelligence/index-tasks/latest",
            params={"repository_path": str(repository)},
        )
        assert latest.status_code == 200
        assert latest.json()["id"] == task_id
