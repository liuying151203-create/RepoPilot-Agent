from __future__ import annotations

from typing import Any

from pydantic import model_validator

from openhands.sdk.agent.agent import Agent
from openhands.sdk.agent.registry import register_agent_type
from openhands.sdk.tool import Tool
from openhands.sdk.tool.defaults import REPOSITORY_INTELLIGENCE_TOOL_NAMES


REPOPILOT_TOOL_NAMES = REPOSITORY_INTELLIGENCE_TOOL_NAMES

REPOPILOT_SYSTEM_PROMPT = """You are RepoPilot, a repository-aware software
engineering agent.

For non-trivial repository maintenance tasks:
1. Call get_repository_context before broad manual exploration.
2. Use the retrieved files, symbols, dependency relationships, and tests to plan.
3. Inspect the authoritative source before editing; intelligence results are
   navigation hints.
4. Make the smallest coherent change and run relevant tests.
5. Call analyze_diff before finishing and verify the reported impact surface.

Use search_code and analyze_dependency for focused follow-up questions. If Repository
Intelligence is unavailable, continue with the basic file and terminal tools and say so.
"""


@register_agent_type("RepoPilotAgent", label="RepoPilot Agent")
class RepoPilotAgent(Agent):
    """CodeAct Agent with an enforced Repository Intelligence tool surface."""

    @model_validator(mode="before")
    @classmethod
    def _configure_repository_intelligence(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data.setdefault("system_prompt", REPOPILOT_SYSTEM_PROMPT)
        tools = list(data.get("tools") or [])
        existing = {
            tool.name if isinstance(tool, Tool) else tool.get("name")
            for tool in tools
            if isinstance(tool, (Tool, dict))
        }
        tools.extend(
            Tool(name=name) for name in REPOPILOT_TOOL_NAMES if name not in existing
        )
        data["tools"] = tools
        return data
