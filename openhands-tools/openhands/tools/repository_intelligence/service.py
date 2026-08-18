from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openhands.tools.repository_intelligence.adapters import (
    PotpieAdapter,
    SourcebotAdapter,
)
from openhands.tools.repository_intelligence.models import (
    BuildIndexRequest,
    Capability,
    CodeMatch,
    CodeSymbol,
    DependencyAnalysisResponse,
    DependencyEdge,
    DiffAnalysisRequest,
    DiffAnalysisResponse,
    IntelligenceGraphResponse,
    IntelligenceLevel,
    ProviderRepositoryState,
    ProviderStatus,
    RepositoryContextRequest,
    RepositoryContextResponse,
    RepositoryIndexStatus,
    RepositoryIntelligenceLevelRequest,
    RepositoryIntelligenceToggleRequest,
    RepositoryQuery,
    SearchCodeResponse,
)


_LEVEL_CAPABILITIES: dict[IntelligenceLevel, list[Capability]] = {
    "repository_map": ["repository_map"],
    "code_search": ["repository_map", "code_search"],
    "context_graph": ["repository_map", "code_search", "context_graph"],
}


_SOURCE_SUFFIXES = {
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
_IGNORED_PARTS = {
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
_GENERIC_SYMBOL_RE = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:class|interface|function|def|fn)\s+"
    r"([A-Za-z_$][\w$]*)",
    re.MULTILINE,
)
_IMPORT_RE = re.compile(
    r"(?:from\s+['\"]([^'\"]+)['\"]|require\(['\"]([^'\"]+)['\"]\)|"
    r"^\s*import\s+(?:[^;]*?\s+from\s+)?['\"]([^'\"]+)['\"]|"
    r"^\s*import\s+([\w.]+))",
    re.MULTILINE,
)

BuildProgressCallback = Callable[[Capability, int, str], None]
BuildCancellationCheck = Callable[[], bool]
SourcebotAPIKeyProvider = Callable[[], str | None]

_default_sourcebot_api_key_provider: SourcebotAPIKeyProvider | None = None


def configure_sourcebot_api_key_provider(
    provider: SourcebotAPIKeyProvider | None,
) -> None:
    global _default_sourcebot_api_key_provider
    _default_sourcebot_api_key_provider = provider


class IndexBuildCancelled(RuntimeError):
    """Raised when an index build is cancelled between provider stages."""


class RepositoryIntelligenceService:
    def __init__(
        self,
        storage_dir: Path | None = None,
        sourcebot_api_key_provider: Callable[[], str | None] | None = None,
    ) -> None:
        configured = os.getenv("OH_REPOSITORY_INTELLIGENCE_DIR")
        self.storage_dir = Path(
            configured or storage_dir or Path.cwd() / "storage" / "project_index"
        ).resolve()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.sourcebot = SourcebotAdapter(
            self.storage_dir,
            api_key_provider=(
                sourcebot_api_key_provider or _default_sourcebot_api_key_provider
            ),
        )
        self.potpie = PotpieAdapter(self.storage_dir)

    def _repository(self, value: str) -> Path:
        repository = Path(value).expanduser().resolve()
        if not repository.is_dir():
            raise ValueError(f"Repository path does not exist: {repository}")
        return repository

    def _index_path(self, repository: Path) -> Path:
        identity = self._repository_identity(repository)
        key = hashlib.sha256(identity.encode()).hexdigest()[:20]
        return self.storage_dir / key / "index.json"

    @staticmethod
    def _repository_identity(repository: Path) -> str:
        try:
            result = subprocess.run(
                [
                    "git",
                    "-C",
                    str(repository),
                    "rev-parse",
                    "--path-format=absolute",
                    "--git-common-dir",
                ],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                identity = str(Path(result.stdout.strip()).resolve())
                return os.path.normcase(identity)
        except (OSError, subprocess.SubprocessError):
            pass
        return os.path.normcase(str(repository))

    def _state_path(self, repository: Path) -> Path:
        return self._index_path(repository).with_name("state.json")

    def _load(self, repository: Path) -> dict[str, Any] | None:
        path = self._index_path(repository)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _save(self, repository: Path, payload: dict[str, Any]) -> None:
        path = self._index_path(repository)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)

    def _load_state(self, repository: Path) -> dict[str, Any]:
        path = self._state_path(repository)
        if not path.is_file():
            return {"enabled": False, "intelligence_level": "repository_map"}
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload.setdefault("intelligence_level", "repository_map")
        payload.setdefault("provider_states", {})
        return payload

    def _save_state(self, repository: Path, payload: dict[str, Any]) -> None:
        path = self._state_path(repository)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)

    def _is_enabled(self, repository: Path) -> bool:
        return bool(self._load_state(repository).get("enabled"))

    def _level(self, repository: Path) -> IntelligenceLevel:
        value = self._load_state(repository).get("intelligence_level")
        if value in _LEVEL_CAPABILITIES:
            return value
        return "repository_map"

    def _provider_state(
        self, repository: Path, provider: str
    ) -> ProviderRepositoryState | None:
        states = self._load_state(repository).get("provider_states") or {}
        value = states.get(provider)
        if value in {"not_built", "preparing", "indexing", "indexed", "error"}:
            return value
        return None

    def set_enabled(
        self, request: RepositoryIntelligenceToggleRequest
    ) -> RepositoryIndexStatus:
        repository = self._repository(request.repository_path)
        state = self._load_state(repository)
        state["enabled"] = request.enabled
        self._save_state(repository, state)
        return self.status(str(repository))

    def set_level(
        self, request: RepositoryIntelligenceLevelRequest
    ) -> RepositoryIndexStatus:
        repository = self._repository(request.repository_path)
        state = self._load_state(repository)
        state["enabled"] = True
        state["intelligence_level"] = request.index_level
        self._save_state(repository, state)
        return self.status(str(repository))

    def clear_index(self, repository_path: str) -> RepositoryIndexStatus:
        repository = self._repository(repository_path)
        index_directory = self._index_path(repository).parent.resolve()
        storage = self.storage_dir.resolve()
        if index_directory.parent != storage:
            raise RuntimeError("invalid managed index path")
        self.sourcebot.clear_repository(repository)
        self.potpie.clear_repository(repository)
        if index_directory.is_dir():
            shutil.rmtree(index_directory)
        return self.status(str(repository))

    def status(self, repository_path: str) -> RepositoryIndexStatus:
        repository = self._repository(repository_path)
        payload = self._load(repository)
        state = self._load_state(repository)
        level = self._level(repository)
        capabilities = _LEVEL_CAPABILITIES[level]
        local_indexed = payload is not None
        sourcebot = self.sourcebot.status(
            repository.name, selected="code_search" in capabilities
        )
        potpie = self.potpie.status(
            repository, selected="context_graph" in capabilities
        )
        persisted_potpie_state = self._provider_state(repository, "potpie")
        if persisted_potpie_state:
            potpie.repository_state = persisted_potpie_state
        elif potpie.repository_state == "indexed":
            potpie.repository_state = "not_built"
        providers = [
            ProviderStatus(
                name="local",
                configured=True,
                available=True,
                service_state="ready",
                repository_state="indexed" if local_indexed else "not_built",
                capability="repository_map",
                selected=True,
                item_count=(len(payload.get("files", [])) if payload else 0),
                detail="built-in symbol and dependency index",
            ),
            sourcebot,
            potpie,
        ]
        if payload is None:
            return RepositoryIndexStatus(
                repository_path=str(repository),
                repository_name=repository.name,
                enabled=bool(state.get("enabled")),
                providers=providers,
                index_level=level,
                capabilities=capabilities,
            )
        return RepositoryIndexStatus(
            repository_path=str(repository),
            repository_name=repository.name,
            enabled=bool(state.get("enabled")),
            state="indexed",
            file_count=len(payload.get("files", [])),
            symbol_count=len(payload.get("symbols", [])),
            relationship_count=len(payload.get("dependencies", [])),
            graph_ready=bool(payload.get("dependencies")),
            updated_at=datetime.fromisoformat(payload["updated_at"]),
            providers=providers,
            index_level=level,
            capabilities=capabilities,
        )

    def build_index(
        self,
        request: BuildIndexRequest,
        *,
        progress_callback: BuildProgressCallback | None = None,
        cancellation_check: BuildCancellationCheck | None = None,
    ) -> RepositoryIndexStatus:
        repository = self._repository(request.repository_path)
        level = request.index_level or self._level(repository)
        if request.index_level is None:
            if "potpie" in request.providers:
                level = "context_graph"
            elif "sourcebot" in request.providers:
                level = "code_search"
            else:
                level = "repository_map"

        def report(stage: Capability, progress: int, message: str) -> None:
            if cancellation_check is not None and cancellation_check():
                raise IndexBuildCancelled("Repository index build was cancelled")
            if progress_callback is not None:
                progress_callback(stage, progress, message)

        report("repository_map", 5, "Scanning repository source files")
        files: list[str] = []
        symbols: list[dict[str, Any]] = []
        dependencies: list[dict[str, Any]] = []
        for path in self._source_files(repository):
            relative = path.relative_to(repository).as_posix()
            files.append(relative)
            file_symbols, file_dependencies = self._analyze_file(repository, path)
            symbols.extend(symbol.model_dump() for symbol in file_symbols)
            dependencies.extend(edge.model_dump() for edge in file_dependencies)
        module_paths: dict[str, str] = {}
        for relative in files:
            module = relative.rsplit(".", 1)[0].replace("/", ".")
            module_paths[module] = relative
            module_paths.setdefault(module.rsplit(".", 1)[-1], relative)
        for dependency in dependencies:
            dependency["target"] = module_paths.get(
                dependency["target"], dependency["target"]
            )

        updated_at = datetime.now(UTC)
        local_payload = {
            "schema_version": 2,
            "repository_path": str(repository),
            "updated_at": updated_at.isoformat(),
            "files": files,
            "symbols": symbols,
            "dependencies": dependencies,
        }
        self._save(repository, local_payload)
        report("repository_map", 55, "Repository map built")
        providers: list[ProviderStatus] = [
            ProviderStatus(
                name="local",
                configured=True,
                available=True,
                service_state="ready",
                repository_state="indexed",
                capability="repository_map",
                selected=True,
                item_count=len(files),
                detail="symbol and dependency metadata built",
            )
        ]
        capabilities = _LEVEL_CAPABILITIES[level]
        if "code_search" in capabilities:
            report("code_search", 60, "Preparing enhanced code search index")
            providers.append(self.sourcebot.build_repository(repository))
            report("code_search", 78, "Enhanced code search request completed")
        else:
            providers.append(self.sourcebot.status(repository.name))
        if "context_graph" in capabilities:
            report("context_graph", 82, "Preparing repository context graph")
            providers.append(self.potpie.ensure_repository(repository, local_payload))
            report("context_graph", 96, "Repository context graph built")
        else:
            providers.append(self.potpie.status(repository))
        state = self._load_state(repository)
        state.update({"enabled": True, "intelligence_level": level})
        state["provider_states"] = {
            provider.name: provider.repository_state for provider in providers
        }
        self._save_state(repository, state)
        report(capabilities[-1], 100, "Repository intelligence index completed")
        return RepositoryIndexStatus(
            repository_path=str(repository),
            repository_name=repository.name,
            enabled=True,
            state="indexed",
            file_count=len(files),
            symbol_count=len(symbols),
            relationship_count=len(dependencies),
            graph_ready=bool(dependencies),
            updated_at=updated_at,
            providers=providers,
            index_level=level,
            capabilities=capabilities,
        )

    def search_code(self, request: RepositoryQuery) -> SearchCodeResponse:
        repository = self._repository(request.repository_path)
        payload = self._require_index(repository)
        level = self._level(repository)
        terms = self._terms(request.query)
        ranked: list[CodeMatch] = []
        for symbol_data in payload.get("symbols", []):
            symbol = CodeSymbol.model_validate(symbol_data)
            score = self._score(f"{symbol.name} {symbol.path}", terms)
            if score:
                ranked.append(
                    CodeMatch(
                        path=symbol.path,
                        line=symbol.line,
                        symbol=symbol.name,
                        score=score,
                    )
                )
        for path in payload.get("files", []):
            score = self._score(path, terms)
            if score:
                ranked.append(CodeMatch(path=path, score=score * 0.8))

        providers_queried = ["local"]
        contributions: dict[Capability, int] = {"repository_map": len(ranked)}
        if level in {"code_search", "context_graph"}:
            sourcebot_status = self.sourcebot.status(repository.name, selected=True)
        else:
            sourcebot_status = None
        if sourcebot_status and sourcebot_status.repository_state == "indexed":
            providers_queried.append("sourcebot")
            contributions["code_search"] = 0
            try:
                external = self.sourcebot.search(
                    request.query, repository.name, request.limit
                )
                ranked.extend(external)
                contributions["code_search"] = len(external)
            except Exception:
                pass
        return SearchCodeResponse(
            matches=self._deduplicate_matches(ranked, request.limit),
            providers_used=providers_queried,
            providers_queried=providers_queried,
            capabilities_used=list(contributions),
            capability_contributions=contributions,
            index_level=level,
        )

    def analyze_dependencies(
        self,
        repository_path: str,
        symbol_or_path: str,
        depth: int = 2,
        *,
        include_external: bool = True,
    ) -> DependencyAnalysisResponse:
        repository = self._repository(repository_path)
        payload = self._require_index(repository)
        level = self._level(repository)
        edges = [
            DependencyEdge.model_validate(item)
            for item in payload.get("dependencies", [])
        ]
        providers = ["local"]
        local_count = len(edges)
        contributions: dict[Capability, int] = {"repository_map": local_count}
        if (
            include_external
            and level == "context_graph"
            and self._provider_state(repository, "potpie") == "indexed"
        ):
            providers.append("potpie")
            contributions["context_graph"] = 0
            try:
                _, potpie_edges = self.potpie.resolve(
                    repository, f"Analyze dependencies for {symbol_or_path}"
                )
                edges = self._deduplicate_edges([*edges, *potpie_edges])
                contributions["context_graph"] = len(potpie_edges)
            except Exception:
                pass
        needle = symbol_or_path.casefold()
        selected: list[DependencyEdge] = []
        impacted: set[str] = set()
        frontier = deque([(symbol_or_path, 0)])
        visited: set[str] = set()
        while frontier:
            current, depth_level = frontier.popleft()
            normalized = current.casefold()
            if normalized in visited or depth_level >= depth:
                continue
            visited.add(normalized)
            for edge in edges:
                if (
                    normalized in edge.source.casefold()
                    or normalized in edge.target.casefold()
                ):
                    if edge not in selected:
                        selected.append(edge)
                    for candidate in (edge.source, edge.target):
                        if candidate.endswith(tuple(_SOURCE_SUFFIXES)):
                            impacted.add(candidate)
                    frontier.append((edge.source, depth_level + 1))
                    frontier.append((edge.target, depth_level + 1))
        if not selected:
            selected = [
                edge
                for edge in edges
                if needle in edge.source.casefold() or needle in edge.target.casefold()
            ]
        return DependencyAnalysisResponse(
            edges=selected,
            impacted_files=sorted(impacted),
            providers_used=providers,
            capabilities_used=list(contributions),
            capability_contributions=contributions,
            index_level=level,
        )

    def analyze_diff(self, request: DiffAnalysisRequest) -> DiffAnalysisResponse:
        changed = sorted(
            {
                line[6:].strip()
                for line in request.diff.splitlines()
                if line.startswith("+++ b/")
            }
        )
        all_edges: list[DependencyEdge] = []
        impacted: set[str] = set(changed)
        for path in changed:
            result = self.analyze_dependencies(request.repository_path, path, depth=3)
            all_edges.extend(result.edges)
            impacted.update(result.impacted_files)
        return DiffAnalysisResponse(
            changed_files=changed,
            impacted_files=sorted(impacted - set(changed)),
            relationships=self._deduplicate_edges(all_edges),
            capabilities_used=["repository_map"],
            capability_contributions={"repository_map": len(all_edges)},
            index_level=self._level(self._repository(request.repository_path)),
        )

    def get_repository_context(
        self, request: RepositoryContextRequest
    ) -> RepositoryContextResponse:
        repository = self._repository(request.repository_path)
        payload = self._require_index(repository)
        level = self._level(repository)
        search = self.search_code(
            RepositoryQuery(
                repository_path=str(repository),
                query=request.task,
                limit=request.limit,
            )
        )
        matches = list(search.matches)
        relationships: list[DependencyEdge] = []
        providers = list(search.providers_used)
        contributions = dict(search.capability_contributions)
        if (
            level == "context_graph"
            and self._provider_state(repository, "potpie") == "indexed"
        ):
            providers.append("potpie")
            contributions["context_graph"] = 0
            try:
                potpie_matches, potpie_edges = self.potpie.resolve(
                    repository, request.task
                )
                matches = self._deduplicate_matches(
                    [*matches, *potpie_matches], request.limit
                )
                relationships.extend(potpie_edges)
                contributions["context_graph"] = len(potpie_matches) + len(potpie_edges)
            except Exception:
                pass

        relevant_files = list(dict.fromkeys(match.path for match in matches))
        for path in relevant_files[:10]:
            relationships.extend(
                self.analyze_dependencies(
                    str(repository), path, depth=2, include_external=False
                ).edges
            )
        relationships = self._deduplicate_edges(relationships)[: request.limit]

        indexed_files = set(payload.get("files", []))
        for edge in relationships:
            if len(relevant_files) >= request.limit:
                break
            for path in (edge.source, edge.target):
                if (
                    path in indexed_files
                    and not self._is_test_path(path)
                    and path not in relevant_files
                ):
                    relevant_files.append(path)
                    if len(relevant_files) >= request.limit:
                        break
        symbols = [
            CodeSymbol.model_validate(item)
            for item in payload.get("symbols", [])
            if item.get("path") in relevant_files
        ][: request.limit]

        relevant_set = set(relevant_files)
        indexed_relationships = [
            DependencyEdge.model_validate(item)
            for item in payload.get("dependencies", [])
        ]
        test_terms = self._terms(
            " ".join([request.task, *relevant_files, *(item.name for item in symbols)])
        )
        tests = [
            path
            for path in payload.get("files", [])
            if self._is_test_path(path)
            and (
                self._score(path, test_terms)
                or any(
                    edge.source == path and edge.target in relevant_set
                    for edge in indexed_relationships
                )
            )
        ][:10]
        summary = (
            f"Prepared {len(relevant_files)} files, {len(symbols)} symbols, "
            f"and {len(relationships)} relationships from "
            f"{len(contributions)} capability layers."
        )
        return RepositoryContextResponse(
            task=request.task,
            repository_path=str(repository),
            relevant_files=relevant_files,
            symbols=symbols,
            relationships=relationships,
            tests=tests,
            matches=matches,
            providers_used=list(dict.fromkeys(providers)),
            capabilities_used=list(contributions),
            capability_contributions=contributions,
            index_level=level,
            summary=summary,
        )

    def graph(
        self,
        repository_path: str,
        *,
        node_id: str | None = None,
        limit: int = 200,
    ) -> IntelligenceGraphResponse:
        repository = self._repository(repository_path)
        self._require_index(repository)
        if self._level(repository) != "context_graph":
            raise RuntimeError("The complete code intelligence level is not enabled")
        if self._provider_state(repository, "potpie") != "indexed":
            raise RuntimeError("The repository context graph is not indexed")
        return self.potpie.graph(repository, node_id=node_id, limit=limit)

    def _require_index(self, repository: Path) -> dict[str, Any]:
        if not self._is_enabled(repository):
            raise RuntimeError(
                "Repository Intelligence is disabled for this repository"
            )
        payload = self._load(repository)
        if payload is None:
            raise RuntimeError(
                "Repository index is not built; enable Repository Intelligence "
                "and click Build Index"
            )
        return payload

    def _source_files(self, repository: Path):
        maximum = int(os.getenv("OH_REPOSITORY_INTELLIGENCE_MAX_FILES", "10000"))
        count = 0
        for path in repository.rglob("*"):
            if count >= maximum:
                break
            if not path.is_file() or path.suffix.lower() not in _SOURCE_SUFFIXES:
                continue
            if _IGNORED_PARTS.intersection(path.relative_to(repository).parts):
                continue
            count += 1
            yield path

    def _analyze_file(
        self, repository: Path, path: Path
    ) -> tuple[list[CodeSymbol], list[DependencyEdge]]:
        relative = path.relative_to(repository).as_posix()
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return [], []
        symbols: list[CodeSymbol] = []
        dependencies: list[DependencyEdge] = []
        if path.suffix.lower() == ".py":
            try:
                tree = ast.parse(content)
                for node in ast.walk(tree):
                    if isinstance(
                        node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
                    ):
                        symbols.append(
                            CodeSymbol(
                                name=node.name,
                                kind=(
                                    "class"
                                    if isinstance(node, ast.ClassDef)
                                    else "function"
                                ),
                                path=relative,
                                line=node.lineno,
                            )
                        )
                    elif isinstance(node, ast.Import):
                        dependencies.extend(
                            DependencyEdge(source=relative, target=alias.name)
                            for alias in node.names
                        )
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        dependencies.append(
                            DependencyEdge(source=relative, target=node.module)
                        )
                return symbols, dependencies
            except SyntaxError:
                pass
        for match in _GENERIC_SYMBOL_RE.finditer(content):
            symbols.append(
                CodeSymbol(
                    name=match.group(1),
                    kind="symbol",
                    path=relative,
                    line=content.count("\n", 0, match.start()) + 1,
                )
            )
        for match in _IMPORT_RE.finditer(content):
            target = next((group for group in match.groups() if group), None)
            if target:
                dependencies.append(DependencyEdge(source=relative, target=target))
        return symbols, dependencies

    @staticmethod
    def _terms(value: str) -> set[str]:
        return {
            term.casefold() for term in re.findall(r"[\w.$/-]+", value) if len(term) > 1
        }

    @staticmethod
    def _score(value: str, terms: set[str]) -> float:
        if not terms:
            return 0.0
        folded = value.casefold()
        hits = sum(term in folded for term in terms)
        return hits / len(terms)

    @staticmethod
    def _deduplicate_matches(matches: list[CodeMatch], limit: int) -> list[CodeMatch]:
        selected: dict[tuple[str, int | None, str | None], CodeMatch] = {}
        for match in sorted(matches, key=lambda item: item.score, reverse=True):
            selected.setdefault((match.path, match.line, match.symbol), match)
        return list(selected.values())[:limit]

    @staticmethod
    def _deduplicate_edges(edges: list[DependencyEdge]) -> list[DependencyEdge]:
        selected: dict[tuple[str, str, str, str], DependencyEdge] = {}
        for edge in edges:
            selected.setdefault(
                (edge.source, edge.target, edge.relation, edge.provider), edge
            )
        return list(selected.values())

    @staticmethod
    def _is_test_path(path: str) -> bool:
        lowered = path.casefold()
        return (
            "/test" in lowered
            or lowered.startswith("test")
            or ".test." in lowered
            or ".spec." in lowered
        )
