from pathlib import Path

from evaluation.models import EvaluationReport, EvaluationResult
from evaluation.runner import EvaluationRunner


def _result(agent: str, success: bool, tokens: int) -> EvaluationResult:
    return EvaluationResult(
        task_id="task-1",
        agent=agent,
        success=success,
        tests_passed=success,
        execution_status="finished",
        duration_seconds=2.0,
        prompt_tokens=tokens,
        completion_tokens=10,
        tool_calls=3,
        cost=0.1,
    )


def test_report_aggregates_agent_metrics() -> None:
    report = EvaluationReport.from_results(
        [_result("CodeActAgent", False, 90), _result("RepoPilotAgent", True, 40)]
    )

    repopilot = next(
        summary for summary in report.summaries if summary.agent == "RepoPilotAgent"
    )
    assert repopilot.success_rate == 1.0
    assert repopilot.average_tokens == 50
    assert "| RepoPilotAgent | 1 | 100.0%" in report.to_markdown()


def test_load_tasks_reports_jsonl_line(tmp_path: Path) -> None:
    tasks = tmp_path / "tasks.jsonl"
    tasks.write_text(
        '{"task_id":"one","repository":".","prompt":"fix",'
        '"test_command":["pytest","-q"]}\n',
        encoding="utf-8",
    )

    loaded = EvaluationRunner.load_tasks(tasks)

    assert loaded[0].task_id == "one"
    assert loaded[0].test_command == ["pytest", "-q"]


def test_example_tasks_reference_runnable_fixture() -> None:
    task_file = Path("evaluation/tasks.example.jsonl")

    tasks = EvaluationRunner.load_tasks(task_file)

    assert len(tasks) == 1
    assert tasks[0].repository.is_dir()
    assert (tasks[0].repository / "test_orders.py").is_file()
