from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field


class EvaluationTask(BaseModel):
    task_id: str = Field(min_length=1)
    repository: Path
    prompt: str = Field(min_length=1)
    test_command: list[str] = Field(min_length=1)


class EvaluationResult(BaseModel):
    task_id: str
    agent: str
    success: bool
    tests_passed: bool
    execution_status: str
    duration_seconds: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost: float = 0.0
    tool_calls: int = 0
    test_exit_code: int | None = None
    test_output: str = ""
    error: str | None = None

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class AgentSummary(BaseModel):
    agent: str
    task_count: int
    success_rate: float
    test_pass_rate: float
    average_tokens: float
    average_tool_calls: float
    average_duration_seconds: float
    total_cost: float


class EvaluationReport(BaseModel):
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    results: list[EvaluationResult] = Field(default_factory=list)
    summaries: list[AgentSummary] = Field(default_factory=list)

    @classmethod
    def from_results(cls, results: list[EvaluationResult]) -> EvaluationReport:
        grouped: dict[str, list[EvaluationResult]] = {}
        for result in results:
            grouped.setdefault(result.agent, []).append(result)

        summaries = []
        for agent, agent_results in grouped.items():
            count = len(agent_results)
            summaries.append(
                AgentSummary(
                    agent=agent,
                    task_count=count,
                    success_rate=sum(item.success for item in agent_results) / count,
                    test_pass_rate=(
                        sum(item.tests_passed for item in agent_results) / count
                    ),
                    average_tokens=(
                        sum(item.total_tokens for item in agent_results) / count
                    ),
                    average_tool_calls=(
                        sum(item.tool_calls for item in agent_results) / count
                    ),
                    average_duration_seconds=(
                        sum(item.duration_seconds for item in agent_results) / count
                    ),
                    total_cost=sum(item.cost for item in agent_results),
                )
            )
        return cls(results=results, summaries=summaries)

    def to_markdown(self) -> str:
        lines = [
            "# RepoPilot Evaluation Report",
            "",
            "| Agent | Tasks | Success | Tests | Avg Tokens | Avg Tools | "
            "Avg Time | Cost |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for summary in self.summaries:
            lines.append(
                f"| {summary.agent} | {summary.task_count} | "
                f"{summary.success_rate:.1%} | {summary.test_pass_rate:.1%} | "
                f"{summary.average_tokens:.0f} | "
                f"{summary.average_tool_calls:.1f} | "
                f"{summary.average_duration_seconds:.1f}s | "
                f"${summary.total_cost:.4f} |"
            )
        lines.extend(
            [
                "",
                "## Task Results",
                "",
                "| Task | Agent | Success | Tests | Tokens | Tools | Time |",
                "| --- | --- | --- | --- | ---: | ---: | ---: |",
            ]
        )
        for result in self.results:
            lines.append(
                f"| {result.task_id} | {result.agent} | "
                f"{'yes' if result.success else 'no'} | "
                f"{'pass' if result.tests_passed else 'fail'} | "
                f"{result.total_tokens} | {result.tool_calls} | "
                f"{result.duration_seconds:.1f}s |"
            )
        return "\n".join(lines) + "\n"
