from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from openhands.sdk.agent.base import AgentBase


if TYPE_CHECKING:
    from openhands.sdk.agent.agent import Agent


@dataclass(frozen=True, slots=True)
class AgentType:
    """An Agent implementation exposed through persisted settings."""

    name: str
    label: str
    agent_class: type[Agent]


_AGENT_TYPES: dict[str, AgentType] = {}


def register_agent_type(
    name: str,
    *,
    label: str | None = None,
) -> Callable[[type[Agent]], type[Agent]]:
    """Register an ``Agent`` subclass under a persisted settings value.

    Registered modules must be imported during agent-server startup so their
    choices are present in the settings schema and their classes can be created.
    """

    def decorator(agent_class: type[Agent]) -> type[Agent]:
        if not issubclass(agent_class, AgentBase):
            raise TypeError("Registered agent types must inherit from AgentBase")
        if name in _AGENT_TYPES:
            raise ValueError(f"Agent type {name!r} is already registered")
        _AGENT_TYPES[name] = AgentType(
            name=name,
            label=label or name,
            agent_class=agent_class,
        )
        return agent_class

    return decorator


def resolve_agent_type(name: str) -> type[Agent]:
    """Resolve a persisted agent name to its concrete implementation."""

    try:
        return _AGENT_TYPES[name].agent_class
    except KeyError as exc:
        available = ", ".join(_AGENT_TYPES) or "<none>"
        raise ValueError(
            f"Unknown agent type {name!r}. Registered types: {available}"
        ) from exc


def list_agent_types() -> tuple[AgentType, ...]:
    """Return registered settings-visible Agent implementations."""

    return tuple(_AGENT_TYPES.values())
