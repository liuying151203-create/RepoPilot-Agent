from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from evaluation.models import EvaluationReport, EvaluationResult, EvaluationTask
from openhands.sdk import LLM, Conversation
from openhands.sdk.agent import resolve_agent_type
from openhands.sdk.event import ActionEvent
from openhands.tools.preset.default import get_default_tools
from openhands.tools.repository_intelligence.models import (
    BuildIndexRequest,
    IntelligenceProvider,
)
from openhands.tools.repository_intelligence.service import (
    RepositoryIntelligenceService,
)


class EvaluationRunner:
    def __init__(
        self,
        llm: LLM,
        agents: list[str] | None = None,
        intelligence_providers: list[IntelligenceProvider] | None = None,
    ) -> None:
        self.llm = llm
        self.agents = agents or ["CodeActAgent", "RepoPilotAgent"]
        self.intelligence_providers = intelligence_providers or ["local"]

    @staticmethod
    def load_tasks(path: Path) -> list[EvaluationTask]:
        tasks = []
        for line_number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if not line.strip():
                continue
            try:
                task = EvaluationTask.model_validate_json(line)
                if not task.repository.is_absolute():
                    task = task.model_copy(
                        update={"repository": path.parent / task.repository}
                    )
                tasks.append(task)
            except ValueError as exc:
                raise ValueError(
                    f"Invalid task at {path}:{line_number}: {exc}"
                ) from exc
        return tasks

    def run(self, tasks: list[EvaluationTask]) -> EvaluationReport:
        results = [
            self._run_one(task, agent) for task in tasks for agent in self.agents
        ]
        return EvaluationReport.from_results(results)

    def _run_one(self, task: EvaluationTask, agent_name: str) -> EvaluationResult:
        started = time.monotonic()
        prefix = f"repopilot-eval-{task.task_id}-"
        with tempfile.TemporaryDirectory(prefix=prefix) as tmp:
            temporary_root = Path(tmp)
            source = task.repository.expanduser().resolve()
            if not source.is_dir():
                return self._error_result(
                    task, agent_name, started, f"Repository not found: {source}"
                )
            workspace = temporary_root / source.name
            shutil.copytree(
                source,
                workspace,
                ignore=shutil.ignore_patterns(
                    ".venv", "node_modules", "storage", "__pycache__"
                ),
            )

            index_dir = temporary_root / "project-index"
            with self._intelligence_storage(index_dir):
                if agent_name == "RepoPilotAgent":
                    RepositoryIntelligenceService(index_dir).build_index(
                        BuildIndexRequest(
                            repository_path=str(workspace),
                            providers=self.intelligence_providers,
                        )
                    )

                agent_class = resolve_agent_type(agent_name)
                agent = agent_class(
                    llm=self.llm.model_copy(update={"usage_id": "agent"}),
                    tools=get_default_tools(enable_browser=False),
                )
                conversation = Conversation(agent=agent, workspace=str(workspace))
                error = None
                try:
                    conversation.send_message(task.prompt)
                    conversation.run()
                except Exception as exc:
                    error = str(exc)

                test_exit_code = None
                test_output = ""
                try:
                    test_result = subprocess.run(
                        task.test_command,
                        cwd=workspace,
                        capture_output=True,
                        text=True,
                        timeout=600,
                        check=False,
                    )
                    test_exit_code = test_result.returncode
                    test_output = test_result.stdout + test_result.stderr
                except subprocess.TimeoutExpired as exc:
                    test_output = f"Test command timed out after {exc.timeout} seconds"
                except OSError as exc:
                    test_output = f"Test command failed to start: {exc}"
                metrics = conversation.conversation_stats.get_combined_metrics()
                usage = metrics.accumulated_token_usage
                execution_status = conversation.state.execution_status.value
                tool_calls = sum(
                    isinstance(event, ActionEvent)
                    for event in conversation.state.events
                )
                conversation.close()
            tests_passed = test_exit_code == 0
            return EvaluationResult(
                task_id=task.task_id,
                agent=agent_name,
                success=tests_passed and execution_status == "finished" and not error,
                tests_passed=tests_passed,
                execution_status=execution_status,
                duration_seconds=time.monotonic() - started,
                prompt_tokens=usage.prompt_tokens if usage else 0,
                completion_tokens=usage.completion_tokens if usage else 0,
                cost=metrics.accumulated_cost,
                tool_calls=tool_calls,
                test_exit_code=test_exit_code,
                test_output=test_output[-8000:],
                error=error,
            )

    @staticmethod
    @contextmanager
    def _intelligence_storage(path: Path) -> Iterator[None]:
        key = "OH_REPOSITORY_INTELLIGENCE_DIR"
        previous = os.environ.get(key)
        os.environ[key] = str(path)
        try:
            yield
        finally:
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous

    @staticmethod
    def _error_result(
        task: EvaluationTask, agent: str, started: float, error: str
    ) -> EvaluationResult:
        return EvaluationResult(
            task_id=task.task_id,
            agent=agent,
            success=False,
            tests_passed=False,
            execution_status="error",
            duration_seconds=time.monotonic() - started,
            error=error,
        )

    @staticmethod
    def write_report(report: EvaluationReport, output: Path) -> None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        output.with_suffix(".md").write_text(report.to_markdown(), encoding="utf-8")
