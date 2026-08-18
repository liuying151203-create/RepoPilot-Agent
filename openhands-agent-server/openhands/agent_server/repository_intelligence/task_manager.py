from __future__ import annotations

import asyncio
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from openhands.tools.repository_intelligence.models import (
    BuildIndexRequest,
    Capability,
    IndexTaskLog,
    IndexTaskLogLevel,
    RepositoryIndexTask,
)
from openhands.tools.repository_intelligence.service import (
    IndexBuildCancelled,
    RepositoryIntelligenceService,
)


_ACTIVE_STATES = {"queued", "running", "cancelling"}
_RETRYABLE_STATES = {"failed", "cancelled"}
_MAX_LOG_ENTRIES = 200


class RepositoryIndexTaskManager:
    def __init__(self, service: RepositoryIntelligenceService) -> None:
        self.service = service
        self.storage_dir = service.storage_dir / "tasks"
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._tasks: dict[str, RepositoryIndexTask] = {}
        self._workers: dict[str, asyncio.Task[None]] = {}
        self._cancellations: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._load_persisted_tasks()

    @staticmethod
    def _now() -> datetime:
        return datetime.now(UTC)

    def _path(self, task_id: str) -> Path:
        return self.storage_dir / f"{task_id}.json"

    def _save(self, task: RepositoryIndexTask) -> None:
        path = self._path(task.id)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(task.model_dump(mode="json"), ensure_ascii=False),
            encoding="utf-8",
        )
        temporary.replace(path)

    def _append_log(
        self,
        task: RepositoryIndexTask,
        message: str,
        *,
        level: IndexTaskLogLevel = "info",
        stage: Capability | None = None,
        progress: int | None = None,
    ) -> None:
        task.logs.append(
            IndexTaskLog(
                timestamp=self._now(),
                level=level,
                stage=stage if stage is not None else task.stage,
                progress=task.progress if progress is None else progress,
                message=message,
            )
        )
        task.logs = task.logs[-_MAX_LOG_ENTRIES:]

    def _load_persisted_tasks(self) -> None:
        for path in self.storage_dir.glob("*.json"):
            try:
                task = RepositoryIndexTask.model_validate_json(
                    path.read_text(encoding="utf-8")
                )
            except (OSError, ValueError):
                continue
            if task.state in _ACTIVE_STATES:
                task.state = "failed"
                task.error = "Index task was interrupted by server restart"
                task.finished_at = self._now()
                self._append_log(task, task.error, level="warning")
                self._save(task)
            self._tasks[task.id] = task

    @staticmethod
    def _copy(task: RepositoryIndexTask) -> RepositoryIndexTask:
        return task.model_copy(deep=True)

    def get(self, task_id: str) -> RepositoryIndexTask | None:
        with self._lock:
            task = self._tasks.get(task_id)
            return self._copy(task) if task is not None else None

    def latest(self, repository_path: str) -> RepositoryIndexTask | None:
        normalized = str(Path(repository_path).expanduser().resolve())
        with self._lock:
            matches = [
                task
                for task in self._tasks.values()
                if task.repository_path == normalized
            ]
            if not matches:
                return None
            return self._copy(max(matches, key=lambda task: task.created_at))

    def start(self, request: BuildIndexRequest) -> RepositoryIndexTask:
        repository = Path(request.repository_path).expanduser().resolve()
        if not repository.is_dir():
            raise ValueError(f"Repository path does not exist: {repository}")
        level = request.index_level
        if level is None:
            if "potpie" in request.providers:
                level = "context_graph"
            elif "sourcebot" in request.providers:
                level = "code_search"
            else:
                level = "repository_map"
        normalized_request = request.model_copy(
            update={"repository_path": str(repository), "index_level": level}
        )
        with self._lock:
            if any(
                task.repository_path == str(repository) and task.state in _ACTIVE_STATES
                for task in self._tasks.values()
            ):
                raise RuntimeError(
                    "An index task is already active for this repository"
                )
            task = RepositoryIndexTask(
                id=str(uuid4()),
                repository_path=str(repository),
                index_level=level,
                created_at=self._now(),
            )
            self._append_log(task, "Index task queued")
            self._tasks[task.id] = task
            self._save(task)
            self._schedule(task.id, normalized_request)
            return self._copy(task)

    def retry(self, task_id: str) -> RepositoryIndexTask:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise KeyError(task_id)
            if task.state not in _RETRYABLE_STATES:
                raise RuntimeError(
                    "Only failed or cancelled index tasks can be retried"
                )
            if task.attempt >= task.max_attempts:
                raise RuntimeError("Index task retry limit reached")
            task.attempt += 1
            task.state = "queued"
            task.progress = 0
            task.stage = None
            task.started_at = None
            task.finished_at = None
            task.error = None
            task.result = None
            self._append_log(task, f"Index task retry {task.attempt} queued")
            self._save(task)
            request = BuildIndexRequest(
                repository_path=task.repository_path,
                index_level=task.index_level,
            )
            self._schedule(task.id, request)
            return self._copy(task)

    def cancel(self, task_id: str) -> RepositoryIndexTask:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise KeyError(task_id)
            if task.state not in _ACTIVE_STATES:
                raise RuntimeError("Only active index tasks can be cancelled")
            task.state = "cancelling"
            self._append_log(task, "Cancellation requested", level="warning")
            self._save(task)
            cancellation = self._cancellations.get(task_id)
            if cancellation is not None:
                cancellation.set()
            return self._copy(task)

    def _schedule(self, task_id: str, request: BuildIndexRequest) -> None:
        cancellation = threading.Event()
        self._cancellations[task_id] = cancellation
        self._workers[task_id] = asyncio.create_task(
            self._run(task_id, request, cancellation)
        )

    def _progress(
        self, task_id: str, stage: Capability, progress: int, message: str
    ) -> None:
        with self._lock:
            task = self._tasks[task_id]
            task.stage = stage
            task.progress = progress
            self._append_log(
                task,
                message,
                stage=stage,
                progress=progress,
            )
            self._save(task)

    async def _run(
        self,
        task_id: str,
        request: BuildIndexRequest,
        cancellation: threading.Event,
    ) -> None:
        with self._lock:
            task = self._tasks[task_id]
            if task.state == "cancelling":
                self._finish_cancelled(task)
                self._workers.pop(task_id, None)
                self._cancellations.pop(task_id, None)
                return
            task.state = "running"
            task.started_at = self._now()
            self._append_log(task, f"Index task attempt {task.attempt} started")
            self._save(task)
        try:
            result = await asyncio.to_thread(
                self.service.build_index,
                request,
                progress_callback=lambda stage, progress, message: self._progress(
                    task_id, stage, progress, message
                ),
                cancellation_check=cancellation.is_set,
            )
            selected_provider = next(
                (
                    provider
                    for provider in result.providers
                    if provider.capability == result.index_level
                ),
                None,
            )
            if selected_provider is not None and (
                selected_provider.repository_state == "error"
                or not selected_provider.available
            ):
                raise RuntimeError(
                    selected_provider.detail or "Selected indexing capability failed"
                )
        except IndexBuildCancelled:
            with self._lock:
                self._finish_cancelled(self._tasks[task_id])
        except Exception as exc:
            with self._lock:
                task = self._tasks[task_id]
                task.state = "failed"
                task.error = str(exc)
                task.finished_at = self._now()
                self._append_log(task, task.error, level="error")
                self._save(task)
        else:
            with self._lock:
                task = self._tasks[task_id]
                if cancellation.is_set():
                    self._finish_cancelled(task)
                else:
                    task.state = "succeeded"
                    task.progress = 100
                    task.stage = task.index_level
                    task.result = result
                    task.finished_at = self._now()
                    self._append_log(task, "Index task succeeded", progress=100)
                    self._save(task)
        finally:
            with self._lock:
                self._workers.pop(task_id, None)
                self._cancellations.pop(task_id, None)

    def _finish_cancelled(self, task: RepositoryIndexTask) -> None:
        task.state = "cancelled"
        task.error = None
        task.finished_at = self._now()
        self._append_log(task, "Index task cancelled", level="warning")
        self._save(task)
