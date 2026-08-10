from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

import httpx

from openhands.tools.repository_intelligence.models import (
    CodeMatch,
    DependencyEdge,
    ProviderStatus,
)


class SourcebotAdapter:
    def __init__(self) -> None:
        self.base_url = os.getenv("OH_SOURCEBOT_URL", "").rstrip("/")
        self.worker_url = os.getenv("OH_SOURCEBOT_WORKER_URL", "").rstrip("/")
        self.api_key = os.getenv("OH_SOURCEBOT_API_KEY", "")
        self.timeout = float(os.getenv("OH_SOURCEBOT_TIMEOUT", "15"))

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "X-Sourcebot-Client-Source": "repopilot-harness",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def status(self) -> ProviderStatus:
        if not self.configured:
            return ProviderStatus(name="sourcebot", detail="OH_SOURCEBOT_URL is unset")
        try:
            response = httpx.get(
                f"{self.base_url}/api/health",
                headers=self._headers(),
                timeout=self.timeout,
            )
            response.raise_for_status()
            return ProviderStatus(
                name="sourcebot", configured=True, available=True, detail="ready"
            )
        except Exception as exc:
            return ProviderStatus(
                name="sourcebot",
                configured=True,
                detail=f"unavailable: {exc}",
            )

    def refresh_repository(self, repository_name: str) -> ProviderStatus:
        status = self.status()
        if not status.available or not self.worker_url:
            if status.available:
                status.detail = "search ready; worker refresh URL is not configured"
            return status
        try:
            repos = httpx.get(
                f"{self.base_url}/api/repos",
                params={"query": repository_name, "page": 1, "perPage": 20},
                headers=self._headers(),
                timeout=self.timeout,
            )
            repos.raise_for_status()
            rows = repos.json()
            row = next(
                (
                    item
                    for item in rows
                    if item.get("name", "").endswith(repository_name)
                ),
                None,
            )
            if row is None:
                status.detail = "repository is not configured in Sourcebot"
                return status
            response = httpx.post(
                f"{self.worker_url}/api/index-repo",
                json={"repoId": row["id"]},
                timeout=self.timeout,
            )
            response.raise_for_status()
            status.detail = f"refresh queued: {response.json()}"
            return status
        except Exception as exc:
            status.available = False
            status.detail = f"refresh failed: {exc}"
            return status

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
    def __init__(self) -> None:
        self.command = os.getenv("OH_POTPIE_COMMAND", "potpie")
        self.timeout = float(os.getenv("OH_POTPIE_TIMEOUT", "45"))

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
            raise RuntimeError(detail or f"Potpie exited with {completed.returncode}")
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
    def _status_from_info(cls, payload: dict[str, Any]) -> ProviderStatus:
        active = payload.get("active_pot")
        routing = payload.get("current_repo") or {}
        effective = routing.get("effective_pot")
        if cls._repository_is_linked(payload) and effective:
            detail = f"repository pot: {effective.get('name')}"
        elif active:
            detail = f"active pot {active.get('name')}; repository is not linked"
        else:
            detail = "no repository pot"
        return ProviderStatus(
            name="potpie", configured=True, available=True, detail=detail
        )

    def status(self, repository: Path) -> ProviderStatus:
        try:
            payload = self._run(repository, "pot", "info")
            return self._status_from_info(payload)
        except FileNotFoundError:
            return ProviderStatus(name="potpie", detail="potpie command not found")
        except Exception as exc:
            return ProviderStatus(
                name="potpie", configured=True, detail=f"unavailable: {exc}"
            )

    def ensure_repository(self, repository: Path) -> ProviderStatus:
        try:
            payload = self._run(repository, "pot", "info")
            if self._repository_is_linked(payload):
                return self._status_from_info(payload)
            name = f"repopilot-{repository.name.lower().replace('_', '-')}"
            self._run(repository, "pot", "create", name, "--repo", ".", "--use")
            return ProviderStatus(
                name="potpie",
                configured=True,
                available=True,
                detail=f"repository registered in {name}",
            )
        except Exception as exc:
            return ProviderStatus(
                name="potpie", configured=True, detail=f"registration failed: {exc}"
            )

    def resolve(
        self, repository: Path, task: str
    ) -> tuple[list[CodeMatch], list[DependencyEdge]]:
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
            source = data.get("source")
            target = data.get("target")
            if source and target:
                edges.append(
                    DependencyEdge(
                        source=str(source),
                        target=str(target),
                        relation=str(data.get("relation") or "related"),
                        provider="potpie",
                    )
                )
        return matches, edges
