from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import cast

from evaluation.runner import EvaluationRunner
from openhands.sdk import LLM
from openhands.tools.repository_intelligence.models import (
    IntelligenceProvider,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the RepoPilot evaluation harness")
    parser.add_argument("tasks", type=Path, help="JSONL benchmark task file")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("evaluation/results/report.json"),
    )
    parser.add_argument(
        "--agents",
        nargs="+",
        default=["CodeActAgent", "RepoPilotAgent"],
    )
    parser.add_argument(
        "--providers",
        nargs="+",
        default=["local"],
        choices=["local", "sourcebot", "potpie"],
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit("Set LLM_API_KEY or OPENAI_API_KEY before running evaluation")
    runner = EvaluationRunner(
        llm=LLM(
            model=os.getenv("LLM_MODEL", "gpt-5.5"),
            base_url=os.getenv("LLM_BASE_URL"),
            api_key=api_key,
            usage_id="agent",
        ),
        agents=args.agents,
        intelligence_providers=cast(list[IntelligenceProvider], args.providers),
    )
    report = runner.run(runner.load_tasks(args.tasks))
    runner.write_report(report, args.output)
    print(report.to_markdown())


if __name__ == "__main__":
    main()
