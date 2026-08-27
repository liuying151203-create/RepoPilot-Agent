from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from openhands.tools.repository_intelligence.identity import (
    repository_id,
)
from openhands.tools.repository_intelligence.models import (
    CodeMatch,
    DependencyEdge,
    IntelligenceGraphEdge,
    IntelligenceGraphNode,
    IntelligenceGraphResponse,
    ProviderStatus,
)


_SNAPSHOT_SOURCE_SUFFIXES = {
    ".c",
    ".cc",
    ".cpp",
    ".cs",
    ".go",
    ".h",
    ".hpp",
    ".java",
    ".js",
    ".jsx",
    ".kt",
    ".kts",
    ".php",
    ".py",
    ".rb",
    ".rs",
    ".scala",
    ".swift",
    ".ts",
    ".tsx",
    ".vue",
}
_SNAPSHOT_IGNORED_PARTS = {
    ".git",
    ".idea",
    ".next",
    ".venv",
    "build",
    "dist",
    "node_modules",
    "target",
    "vendor",
}


class SourcebotAdapter:
    def __init__(
        self,
        storage_dir: Path | None = None,
        api_key_provider: Callable[[], str | None] | None = None,
    ) -> None:
        self.base_url = os.getenv("OH_SOURCEBOT_URL", "").rstrip("/")
        self.worker_url = os.getenv("OH_SOURCEBOT_WORKER_URL", "").rstrip("/")
        self._api_key_provider = api_key_provider
        self.timeout = float(os.getenv("OH_SOURCEBOT_TIMEOUT", "15"))
        root = (storage_dir or Path.cwd() / "storage" / "project_index").resolve()
        self.snapshot_root = root / "sourcebot" / "repositories"
        configured_path = os.getenv("OH_SOURCEBOT_CONFIG_PATH")
        self.config_path = Path(
            configured_path or root / "sourcebot" / "config.json"
        ).resolve()
        self.container_root = os.getenv(
            "OH_SOURCEBOT_REPOSITORY_MOUNT_ROOT", "/repositories"
        ).rstrip("/")

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    def _api_key(self) -> str:
        environment_key = os.getenv("OH_SOURCEBOT_API_KEY", "").strip()
        if environment_key:
            return environment_key
        if self._api_key_provider is None:
            return ""
        return (self._api_key_provider() or "").strip()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "X-Sourcebot-Client-Source": "repopilot-harness",
        }
        api_key = self._api_key()
        if api_key:
            headers["X-Sourcebot-Api-Key"] = api_key
        return headers

    def status(
        self, repository_name: str | None = None, *, selected: bool = False
    ) -> ProviderStatus:
        base = {
            "name": "sourcebot",
            "capability": "code_search",
            "selected": selected,
            "credential_configured": bool(self._api_key()),
        }
        if not self.configured:
            return ProviderStatus(
                **base, detail="enhanced search service is not configured"
            )
        try:
            response = httpx.get(
                f"{self.base_url}/api/health",
                headers=self._headers(),
                timeout=self.timeout,
            )
            response.raise_for_status()
            repository_state = "not_built"
            indexed_at = None
            detail = "service ready; repository index not built"
            if repository_name:
                row = self._find_repository(repository_name)
                if row:
                    indexed_at = row.get("indexedAt")
                    repository_state = "indexed" if indexed_at else "indexing"
                    detail = (
                        "repository search index ready"
                        if indexed_at
                        else "repository indexing"
                    )
            return ProviderStatus(
                **base,
                configured=True,
                available=True,
                service_state="ready",
                repository_state=repository_state,
                indexed_at=indexed_at,
                detail=detail,
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {401, 403}:
                return ProviderStatus(
                    **base,
                    configured=True,
                    service_state="ready",
                    repository_state="error" if selected else "not_built",
                    requires_credential=True,
                    detail=(
                        "code search authentication required; configure a "
                        "code search credential"
                    ),
                )
            return ProviderStatus(
                **base,
                configured=True,
                repository_state="error" if selected else "not_built",
                detail=(
                    "enhanced search unavailable: upstream returned "
                    f"HTTP {exc.response.status_code}"
                ),
            )
        except Exception as exc:
            return ProviderStatus(
                **base,
                configured=True,
                repository_state="error" if selected else "not_built",
                detail=f"enhanced search unavailable: {exc}",
            )

    def _repositories(self, query: str) -> list[dict[str, Any]]:
        response = httpx.get(
            f"{self.base_url}/api/repos",
            params={"query": query, "page": 1, "perPage": 50},
            headers=self._headers(),
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, list):
            return payload
        return payload.get("repos") or payload.get("items") or []

    def _find_repository(self, repository_name: str) -> dict[str, Any] | None:
        rows = self._repositories(repository_name)
        return next(
            (
                row
                for row in rows
                if str(row.get("repoName") or row.get("name") or "")
                .rstrip("/")
                .endswith(repository_name)
            ),
            None,
        )

    def build_repository(self, repository: Path) -> ProviderStatus:
        service = self.status(repository.name, selected=True)
        if not service.available:
            return service
        try:
            github = self._github_repository(repository)
            if github and self.worker_url:
                row = self._find_repository(repository.name)
                if row:
                    return self._queue_repository(row, service)
                response = httpx.post(
                    f"{self.worker_url}/api/experimental/add-github-repo",
                    json={"owner": github[0], "repo": github[1]},
                    timeout=self.timeout,
                )
                response.raise_for_status()
                service.repository_state = "indexing"
                service.detail = "remote repository registration queued"
                return service
            snapshot_key = self._create_snapshot(repository)
            self._upsert_local_connection(snapshot_key)
            row = self._find_repository(repository.name)
            if row and self.worker_url:
                return self._queue_repository(row, service)
            service.repository_state = "indexing"
            service.detail = "local repository snapshot prepared; indexing queued"
            return service
        except Exception as exc:
            service.repository_state = "error"
            service.detail = f"repository index build failed: {exc}"
            return service

    def refresh_repository(self, repository: Path | str) -> ProviderStatus:
        if isinstance(repository, Path):
            return self.build_repository(repository)
        service = self.status(repository, selected=True)
        if not service.available:
            return service
        try:
            row = self._find_repository(repository)
            if row is None:
                service.repository_state = "not_built"
                service.detail = "repository search index is not configured"
                return service
            return self._queue_repository(row, service)
        except Exception as exc:
            service.repository_state = "error"
            service.detail = f"repository refresh failed: {exc}"
            return service

    def _queue_repository(
        self, row: dict[str, Any], status: ProviderStatus
    ) -> ProviderStatus:
        if not self.worker_url:
            status.detail = "search ready; index worker is not configured"
            return status
        repo_id = row.get("repoId") or row.get("id")
        response = httpx.post(
            f"{self.worker_url}/api/index-repo",
            json={"repoId": repo_id},
            timeout=self.timeout,
        )
        response.raise_for_status()
        status.repository_state = "indexing"
        status.detail = "repository refresh queued"
        return status

    @staticmethod
    def _git(repository: Path, *args: str, check: bool = True) -> str:
        completed = subprocess.run(
            ["git", "-C", str(repository), *args],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if check and completed.returncode != 0:
            detail = completed.stderr.strip() or completed.stdout.strip()
            raise RuntimeError(detail or "git command failed")
        return completed.stdout.strip()

    @classmethod
    def _github_repository(cls, repository: Path) -> tuple[str, str] | None:
        remote = cls._git(repository, "remote", "get-url", "origin", check=False)
        if not remote:
            return None
        normalized = remote.replace("git@github.com:", "https://github.com/")
        parsed = urlparse(normalized)
        if parsed.hostname != "github.com":
            return None
        parts = parsed.path.strip("/").removesuffix(".git").split("/")
        return (parts[0], parts[1]) if len(parts) == 2 else None

    def _create_snapshot(self, repository: Path) -> str:
        self._git(repository, "rev-parse", "HEAD")
        key = self._snapshot_key(repository)
        target = (self.snapshot_root / key).resolve()
        root = self.snapshot_root.resolve()
        if target.parent != root:
            raise RuntimeError("invalid managed snapshot path")
        self.snapshot_root.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(target)
        completed = subprocess.run(
            ["git", "clone", "--local", "--no-hardlinks", str(repository), str(target)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stderr.strip() or "snapshot clone failed")
        self._copy_development_sources(repository, target)
        self._git(target, "remote", "set-url", "origin", str(repository.resolve()))
        self._git(target, "add", "-A")
        if self._git(target, "status", "--porcelain"):
            self._git(
                target,
                "-c",
                "user.name=RepoPilot",
                "-c",
                "user.email=repopilot@local",
                "commit",
                "-m",
                "RepoPilot local indexing snapshot",
            )
        return key

    @staticmethod
    def _snapshot_key(repository: Path) -> str:
        return repository_id(repository)

    def clear_repository(self, repository: Path) -> None:
        key = self._snapshot_key(repository)
        target = (self.snapshot_root / key).resolve()
        root = self.snapshot_root.resolve()
        if target.parent != root:
            raise RuntimeError("invalid managed snapshot path")
        if target.is_dir():
            shutil.rmtree(target)
        if not self.config_path.is_file():
            return
        payload = json.loads(self.config_path.read_text(encoding="utf-8"))
        connections = payload.get("connections") or {}
        connections.pop(f"repopilot-{key}", None)
        payload["connections"] = connections
        temporary = self.config_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(self.config_path)

    def _copy_development_sources(self, source: Path, target: Path) -> None:
        for path in self._snapshot_source_files(source):
            relative = path.relative_to(source)
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
        deleted = self._git(source, "ls-files", "--deleted", check=False).splitlines()
        for relative in deleted:
            destination = target / relative
            if destination.is_file():
                destination.unlink()

    @classmethod
    def _snapshot_source_files(cls, repository: Path) -> list[Path]:
        files = cls._git(
            repository,
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "-z",
        )
        selected: list[Path] = []
        for relative_value in files.split("\0"):
            if not relative_value:
                continue
            relative = Path(relative_value)
            path = repository / relative
            if (
                not path.is_file()
                or path.is_symlink()
                or path.suffix.lower() not in _SNAPSHOT_SOURCE_SUFFIXES
            ):
                continue
            if _SNAPSHOT_IGNORED_PARTS.intersection(relative.parts):
                continue
            selected.append(path)
        return selected

    def _upsert_local_connection(self, snapshot_key: str) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "$schema": "https://sourcebot.dev/schemas/v3/index.json",
            "connections": {},
        }
        if self.config_path.is_file():
            loaded = json.loads(self.config_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                payload.update(loaded)
        connections = payload.setdefault("connections", {})
        connections[f"repopilot-{snapshot_key}"] = {
            "type": "git",
            "url": f"file://{self.container_root}/{snapshot_key}",
        }
        temporary = self.config_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(self.config_path)

    def search(self, query: str, repository_name: str, limit: int) -> list[CodeMatch]:
        if not self.configured:
            return []
        scoped_query = f"{query} repo:{repository_name}"
        response = httpx.post(
            f"{self.base_url}/api/search",
            json={"query": scoped_query, "matches": limit, "contextLines": 3},
            headers=self._headers(),
            timeout=self.timeout,
        )
        response.raise_for_status()
        matches: list[CodeMatch] = []
        for file in response.json().get("files", []):
            path = str(file.get("fileName", {}).get("text", ""))
            for chunk in file.get("chunks", []):
                symbols = chunk.get("symbols") or []
                matches.append(
                    CodeMatch(
                        path=path,
                        line=chunk.get("contentStart", {}).get("lineNumber"),
                        symbol=symbols[0].get("symbol") if symbols else None,
                        snippet=str(chunk.get("content", ""))[:2000],
                        score=1.0,
                        provider="sourcebot",
                    )
                )
                if len(matches) >= limit:
                    return matches
        return matches


class PotpieAdapter:
    def __init__(self, storage_dir: Path | None = None) -> None:
        self.command = os.getenv("OH_POTPIE_COMMAND", "potpie")
        self.timeout = float(os.getenv("OH_POTPIE_TIMEOUT", "45"))
        root = (storage_dir or Path.cwd() / "storage" / "project_index").resolve()
        self.baseline_root = root / "potpie"
        self.configured_daemon_url = os.getenv("OH_POTPIE_URL", "").rstrip("/")
        self._discovered_daemon_url = ""

    def _command_available(self) -> bool:
        command = shlex.split(self.command)
        return bool(command and shutil.which(command[0]))

    @staticmethod
    def _validate_daemon_url(value: str) -> str:
        url = value.rstrip("/")
        parsed = urlparse(url)
        if parsed.scheme != "http" or parsed.hostname not in {
            "127.0.0.1",
            "localhost",
            "::1",
        }:
            raise RuntimeError("context graph daemon must use a loopback HTTP URL")
        if parsed.port is None:
            raise RuntimeError("context graph daemon URL is missing a port")
        return url

    def _daemon_base_url(self) -> str:
        value = self.configured_daemon_url or self._discovered_daemon_url
        return self._validate_daemon_url(value) if value else ""

    def _probe_daemon(self, url: str) -> None:
        response = httpx.get(f"{url}/health", timeout=min(self.timeout, 5.0))
        response.raise_for_status()
        payload = response.json()
        if payload.get("ok") is False:
            raise RuntimeError("context graph daemon health check failed")

    def _ensure_daemon(self, repository: Path) -> str:
        if self.configured_daemon_url:
            configured = self._validate_daemon_url(self.configured_daemon_url)
            self._probe_daemon(configured)
            return configured
        if self._discovered_daemon_url:
            try:
                self._probe_daemon(self._discovered_daemon_url)
                return self._discovered_daemon_url
            except Exception:
                self._discovered_daemon_url = ""

        status = self._run(repository, "daemon", "status")
        if status.get("up") and status.get("url"):
            discovered = self._validate_daemon_url(str(status["url"]))
            try:
                self._probe_daemon(discovered)
            except Exception:
                restarted = self._run(repository, "daemon", "restart")
                discovered = self._validate_daemon_url(str(restarted.get("url") or ""))
                self._probe_daemon(discovered)
        else:
            started = self._run(repository, "daemon", "start")
            discovered = self._validate_daemon_url(str(started.get("url") or ""))
            self._probe_daemon(discovered)
        self._discovered_daemon_url = discovered
        return discovered

    def _baseline_path(self, repository: Path) -> Path:
        key = repository_id(repository)
        return self.baseline_root / f"{key}.json"

    def clear_repository(self, repository: Path) -> None:
        path = self._baseline_path(repository).resolve()
        root = self.baseline_root.resolve()
        if path.parent != root:
            raise RuntimeError("invalid managed graph baseline path")
        if path.is_file():
            path.unlink()

    def _run(self, repository: Path, *args: str) -> dict[str, Any]:
        command = [*shlex.split(self.command), "--json", *args]
        completed = subprocess.run(
            command,
            cwd=repository,
            capture_output=True,
            text=True,
            timeout=self.timeout,
            check=False,
        )
        if completed.returncode != 0:
            detail = completed.stderr.strip() or completed.stdout.strip()
            raise RuntimeError(
                detail or f"context graph exited with {completed.returncode}"
            )
        return json.loads(completed.stdout)

    @staticmethod
    def _repository_is_linked(payload: dict[str, Any]) -> bool:
        routing = payload.get("current_repo") or {}
        return routing.get("reason") in {
            "repo_default",
            "single_linked_repo_pot",
            "active_linked_repo_pot",
        }

    @classmethod
    def _effective_pot(cls, payload: dict[str, Any]) -> dict[str, Any] | None:
        routing = payload.get("current_repo") or {}
        if cls._repository_is_linked(payload):
            return routing.get("effective_pot")
        return None

    @classmethod
    def _status_from_info(
        cls,
        payload: dict[str, Any],
        *,
        selected: bool = False,
        supports_visualization: bool = False,
    ) -> ProviderStatus:
        effective = cls._effective_pot(payload)
        active = payload.get("active_pot")
        if effective:
            detail = "repository context graph registered"
        elif active:
            detail = "context graph ready; repository not registered"
        else:
            detail = "context graph ready; repository graph not built"
        return ProviderStatus(
            name="potpie",
            configured=True,
            available=True,
            service_state="ready",
            repository_state="indexed" if effective else "not_built",
            capability="context_graph",
            selected=selected,
            supports_visualization=supports_visualization,
            detail=detail,
        )

    def status(self, repository: Path, *, selected: bool = False) -> ProviderStatus:
        if not self._command_available():
            return ProviderStatus(
                name="potpie",
                capability="context_graph",
                selected=selected,
                detail="context graph service is not installed",
            )
        try:
            if not self.configured_daemon_url:
                daemon = self._run(repository, "daemon", "status")
                if not daemon.get("up"):
                    return ProviderStatus(
                        name="potpie",
                        configured=True,
                        available=True,
                        service_state="ready",
                        repository_state="not_built",
                        capability="context_graph",
                        selected=selected,
                        detail=(
                            "context graph installed; daemon will start when "
                            "the intelligence index is built"
                        ),
                    )
                if daemon.get("url"):
                    self._discovered_daemon_url = self._validate_daemon_url(
                        str(daemon["url"])
                    )
            payload = self._run(repository, "pot", "info")
            return self._status_from_info(
                payload,
                selected=selected,
                supports_visualization=bool(self._daemon_base_url()),
            )
        except FileNotFoundError:
            return ProviderStatus(
                name="potpie",
                capability="context_graph",
                selected=selected,
                detail="context graph service is not installed",
            )
        except Exception as exc:
            return ProviderStatus(
                name="potpie",
                configured=True,
                capability="context_graph",
                selected=selected,
                repository_state="error" if selected else "not_built",
                detail=f"context graph unavailable: {exc}",
            )

    def ensure_repository(
        self, repository: Path, local_index: dict[str, Any] | None = None
    ) -> ProviderStatus:
        try:
            self._ensure_daemon(repository)
            payload = self._run(repository, "pot", "info")
            if not self._repository_is_linked(payload):
                slug = repository.name.lower().replace("_", "-")[:32]
                identity = repository_id(repository)
                name = f"repopilot-{slug}-{identity[:8]}"
                self._run(repository, "pot", "create", name, "--repo", ".", "--use")
                if local_index is None:
                    return ProviderStatus(
                        name="potpie",
                        configured=True,
                        available=True,
                        service_state="ready",
                        repository_state="indexed",
                        capability="context_graph",
                        selected=True,
                        supports_visualization=True,
                        detail=f"repository registered in {name}",
                    )
                payload = self._run(repository, "pot", "info")
            status = self._status_from_info(
                payload,
                selected=True,
                supports_visualization=True,
            )
            if local_index is not None:
                pot = self._effective_pot(payload) or payload.get("active_pot") or {}
                operation_count = self._apply_baseline(
                    repository, local_index, str(pot.get("id") or pot.get("name") or "")
                )
                status.repository_state = "indexed"
                status.item_count = operation_count
                status.detail = "repository context baseline indexed"
            return status
        except Exception as exc:
            return ProviderStatus(
                name="potpie",
                configured=True,
                capability="context_graph",
                selected=True,
                repository_state="error",
                detail=f"context graph build failed: {exc}",
            )

    def _apply_baseline(
        self, repository: Path, local_index: dict[str, Any], pot_id: str
    ) -> int:
        if not pot_id:
            raise RuntimeError("repository graph identifier is unavailable")
        identity = repository_id(repository)
        repository_key = f"repo:{identity}"
        service_key = f"service:{identity}"
        operations = [
            {
                "op": "upsert_entity",
                "subject": {
                    "type": "Repository",
                    "key": repository_key,
                    "name": repository.name,
                    "summary": (
                        f"Repository with {len(local_index.get('files', []))} "
                        "indexed source files"
                    ),
                },
            },
            {
                "op": "upsert_entity",
                "subject": {
                    "type": "Service",
                    "key": service_key,
                    "name": repository.name,
                    "summary": "Repository implementation baseline",
                },
            },
            {
                "op": "link_entities",
                "subgraph": "infra_topology",
                "subject": {"key": service_key, "type": "Service"},
                "predicate": "DEFINED_IN",
                "object": {"key": repository_key, "type": "Repository"},
                "truth": "source_observation",
                "confidence": 1.0,
                "description": "Repository implementation is defined here",
                "evidence": [
                    {
                        "source_ref": "repopilot:repository-map",
                        "authority": "repository_metadata",
                    }
                ],
            },
        ]
        external_dependencies = sorted(
            {
                str(item.get("target"))
                for item in local_index.get("dependencies", [])
                if item.get("target")
                and not str(item["target"]).endswith(tuple(_SNAPSHOT_SOURCE_SUFFIXES))
            }
        )[:100]
        for dependency in external_dependencies:
            dependency_key = (
                "dependency:" + hashlib.sha256(dependency.encode()).hexdigest()[:20]
            )
            operations.extend(
                [
                    {
                        "op": "upsert_entity",
                        "subject": {
                            "type": "Dependency",
                            "key": dependency_key,
                            "name": dependency,
                            "summary": "Dependency discovered by repository scan",
                        },
                    },
                    {
                        "op": "link_entities",
                        "subgraph": "infra_topology",
                        "subject": {"key": service_key, "type": "Service"},
                        "predicate": "USES",
                        "object": {
                            "key": dependency_key,
                            "type": "Dependency",
                        },
                        "truth": "source_observation",
                        "confidence": 0.9,
                        "description": "Dependency detected in source imports",
                        "evidence": [
                            {
                                "source_ref": "repopilot:repository-map",
                                "authority": "repository_metadata",
                            }
                        ],
                    },
                ]
            )
        payload = {"operations": operations}
        self.baseline_root.mkdir(parents=True, exist_ok=True)
        path = self._baseline_path(repository)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(path)
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode()
        ).hexdigest()
        self._run(
            repository,
            "graph",
            "bulk",
            "apply",
            "--file",
            str(path),
            "--pot",
            pot_id,
            "--verify",
            "--idempotency-key",
            f"repo-baseline:{digest}",
        )
        return len(operations)

    def resolve(
        self, repository: Path, task: str
    ) -> tuple[list[CodeMatch], list[DependencyEdge]]:
        self._ensure_daemon(repository)
        payload = self._run(repository, "resolve", task, "--mode", "balanced")
        matches: list[CodeMatch] = []
        edges: list[DependencyEdge] = []
        for item in payload.get("items", []):
            data = item.get("payload") or {}
            path = data.get("path") or data.get("file") or data.get("source")
            if path:
                matches.append(
                    CodeMatch(
                        path=str(path),
                        symbol=data.get("symbol") or data.get("entity"),
                        snippet=data.get("fact") or data.get("summary"),
                        score=float(item.get("score") or 0.0),
                        provider="potpie",
                    )
                )
            if data.get("source") and data.get("target"):
                edges.append(
                    DependencyEdge(
                        source=str(data["source"]),
                        target=str(data["target"]),
                        relation=str(data.get("relation") or "related"),
                        provider="potpie",
                    )
                )
        return matches, edges

    def graph(
        self, repository: Path, *, node_id: str | None = None, limit: int = 200
    ) -> IntelligenceGraphResponse:
        daemon_url = self._ensure_daemon(repository)
        info = self._run(repository, "pot", "info")
        pot = self._effective_pot(info) or info.get("active_pot") or {}
        endpoint = "/ui/api/neighborhood" if node_id else "/ui/api/graph"
        params: dict[str, Any] = {
            "pot": pot.get("id") or pot.get("name"),
        }
        if node_id:
            params["key"] = node_id
            params["depth"] = 1
        response = httpx.get(
            f"{daemon_url}{endpoint}", params=params, timeout=self.timeout
        )
        response.raise_for_status()
        payload = response.json()
        node_items = payload.get("nodes", [])
        selected_node_items = node_items[:limit]
        selected_node_ids = {
            str(item.get("id") or item.get("key")) for item in selected_node_items
        }
        nodes = [
            IntelligenceGraphNode(
                id=str(item.get("id") or item.get("key")),
                type=str(item.get("type") or item.get("entity_type") or "Entity"),
                caption=str(
                    item.get("caption")
                    or item.get("name")
                    or item.get("key")
                    or item.get("id")
                ),
                summary=item.get("summary"),
                properties=item.get("properties") or {},
            )
            for item in selected_node_items
        ]
        edges = [
            IntelligenceGraphEdge(
                id=str(item.get("id") or f"{item.get('source')}-{item.get('target')}"),
                source=str(item.get("source")),
                target=str(item.get("target")),
                relation=str(
                    item.get("relation") or item.get("predicate") or "related"
                ),
            )
            for item in payload.get("edges", [])
            if str(item.get("source")) in selected_node_ids
            and str(item.get("target")) in selected_node_ids
        ]
        return IntelligenceGraphResponse(
            nodes=nodes,
            edges=edges,
            truncated=bool(payload.get("truncated")) or len(node_items) > limit,
        )
