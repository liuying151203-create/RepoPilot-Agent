from __future__ import annotations

from typing import TYPE_CHECKING

from openhands.sdk.agent.agent import Agent
from openhands.sdk.agent.base import AgentBase
from openhands.sdk.agent.minimal_agent import MinimalAgent
from openhands.sdk.agent.registry import (
    AgentType,
    list_agent_types,
    register_agent_type,
    resolve_agent_type,
)
from openhands.sdk.agent.repopilot_agent import RepoPilotAgent


if TYPE_CHECKING:
    from openhands.sdk.agent.acp_agent import ACPAgent


# Keep ACPAgent lazy because importing it also loads its subprocess integration.
# Settings-selectable in-process Agent implementations are imported above so
# they are available to both the registry and persisted-kind deserialization.
def __getattr__(name: str):
    if name == "ACPAgent":
        from openhands.sdk.agent.acp_agent import ACPAgent

        return ACPAgent
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "Agent",
    "AgentBase",
    "AgentType",
    "ACPAgent",
    "MinimalAgent",
    "RepoPilotAgent",
    "list_agent_types",
    "register_agent_type",
    "resolve_agent_type",
]
