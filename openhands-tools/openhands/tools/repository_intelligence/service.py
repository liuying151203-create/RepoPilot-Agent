from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openhands.tools.repository_intelligence.adapters import (
    PotpieAdapter,
    SourcebotAdapter,
)
from openhands.tools.repository_intelligence.models import (
    BuildIndexRequest,
    CodeMatch,
    CodeSymbol,
    DependencyAnalysisResponse,
    DependencyEdge,
    DiffAnalysisRequest,
    DiffAnalysisResponse,
    ProviderStatus,
    RepositoryContextRequest,
    RepositoryContextResponse,
    RepositoryIndexStatus,
    RepositoryIntelligenceToggleRequest,
    RepositoryQuery,
    SearchCodeResponse,
)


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


class RepositoryIntelligenceService:
    def __init__(self, storage_dir: Path | None = None) -> None:
        configured = os.getenv("OH_REPOSITORY_INTELLIGENCE_DIR")
        self.storage_dir = Path(
            configured or storage_dir or Path.cwd() / "storage" / "project_index"
        ).resolve()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.sourcebot = SourcebotAdapter()
        self.potpie = PotpieAdapter()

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

    def _is_enabled(self, repository: Path) -> bool:
        path = self._state_path(repository)
        if not path.is_file():
            return False
        return bool(json.loads(path.read_text(encoding="utf-8")).get("enabled"))

    def _save_enabled(self, repository: Path, enabled: bool) -> None:
        path = self._state_path(repository)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"enabled": enabled}), encoding="utf-8")
        temporary.replace(path)

    def set_enabled(
        self, request: RepositoryIntelligenceToggleRequest
    ) -> RepositoryIndexStatus:
        repository = self._repository(request.repository_path)
        self._save_enabled(repository, request.enabled)
        return self.status(str(repository))

    def status(self, repository_path: str) -> RepositoryIndexStatus:
        repository = self._repository(repository_path)
        payload = self._load(repository)
        providers = [
            ProviderStatus(
                name="local",
                configured=True,
                available=True,
                detail="built-in symbol and dependency index",
            ),
            self.sourcebot.status(),
            self.potpie.status(repository),
        ]
        if payload is None:
            return RepositoryIndexStatus(
                repository_path=str(repository),
                repository_name=repository.name,
                enabled=self._is_enabled(repository),
                providers=providers,
            )
        return RepositoryIndexStatus(
            repository_path=str(repository),
            repository_name=repository.name,
            enabled=self._is_enabled(repository),
            state="indexed",
            file_count=len(payload.get("files", [])),
            symbol_count=len(payload.get("symbols", [])),
            relationship_count=len(payload.get("dependencies", [])),
            graph_ready=bool(payload.get("dependencies")),
            updated_at=datetime.fromisoformat(payload["updated_at"]),
            providers=providers,
        )

    def build_index(self, request: BuildIndexRequest) -> RepositoryIndexStatus:
        repository = self._repository(request.repository_path)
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

        providers: list[ProviderStatus] = [
            ProviderStatus(
                name="local",
                configured=True,
                available=True,
                detail="symbol and dependency metadata built",
            )
        ]
        if "sourcebot" in request.providers:
            providers.append(self.sourcebot.refresh_repository(repository.name))
        if "potpie" in request.providers:
            providers.append(self.potpie.ensure_repository(repository))

        updated_at = datetime.now(UTC)
        self._save_enabled(repository, True)
        self._save(
            repository,
            {
                "schema_version": 1,
                "repository_path": str(repository),
                "updated_at": updated_at.isoformat(),
                "files": files,
                "symbols": symbols,
                "dependencies": dependencies,
            },
        )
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
        )

    def search_code(self, request: RepositoryQuery) -> SearchCodeResponse:
        repository = self._repository(request.repository_path)
        payload = self._require_index(repository)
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

        providers = ["local"]
        if self.sourcebot.configured:
            try:
                ranked.extend(
                    self.sourcebot.search(request.query, repository.name, request.limit)
                )
                providers.append("sourcebot")
            except Exception:
                pass
        return SearchCodeResponse(
            matches=self._deduplicate_matches(ranked, request.limit),
            providers_used=providers,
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
        edges = [
            DependencyEdge.model_validate(item)
            for item in payload.get("dependencies", [])
        ]
        providers = ["local"]
        if include_external:
            try:
                _, potpie_edges = self.potpie.resolve(
                    repository, f"Analyze dependencies for {symbol_or_path}"
                )
                edges = self._deduplicate_edges([*edges, *potpie_edges])
                providers.append("potpie")
            except Exception:
                pass
        needle = symbol_or_path.casefold()
        selected: list[DependencyEdge] = []
        impacted: set[str] = set()
        frontier = deque([(symbol_or_path, 0)])
        visited: set[str] = set()
        while frontier:
            current, level = frontier.popleft()
            normalized = current.casefold()
            if normalized in visited or level >= depth:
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
                    frontier.append((edge.source, level + 1))
                    frontier.append((edge.target, level + 1))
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
        )

    def get_repository_context(
        self, request: RepositoryContextRequest
    ) -> RepositoryContextResponse:
        repository = self._repository(request.repository_path)
        payload = self._require_index(repository)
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
        try:
            potpie_matches, potpie_edges = self.potpie.resolve(repository, request.task)
            matches = self._deduplicate_matches(
                [*matches, *potpie_matches], request.limit
            )
            relationships.extend(potpie_edges)
            providers.append("potpie")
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
            f"Retrieved {len(relevant_files)} files, {len(symbols)} symbols, "
            f"and {len(relationships)} relationships using {', '.join(providers)}."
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
            summary=summary,
        )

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
