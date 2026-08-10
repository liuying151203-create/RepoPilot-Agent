from openhands.sdk import LLM, RepoPilotAgent
from openhands.sdk.settings import OpenHandsAgentSettings
from openhands.sdk.tool import Tool


def test_repopilot_agent_adds_intelligence_tools() -> None:
    agent = RepoPilotAgent(
        llm=LLM(model="test-model", usage_id="test"),
        tools=[Tool(name="terminal")],
    )

    names = [tool.name for tool in agent.tools]
    assert names == [
        "terminal",
        "get_repository_context",
        "search_code",
        "analyze_dependency",
        "analyze_diff",
    ]
    assert agent.system_prompt is not None
    assert "Call get_repository_context" in agent.system_prompt


def test_repopilot_agent_is_created_from_persisted_settings_choice() -> None:
    settings = OpenHandsAgentSettings(
        agent="RepoPilotAgent",
        llm=LLM(model="test-model", usage_id="test"),
        tools=[],
    )

    agent = settings.create_agent()

    assert isinstance(agent, RepoPilotAgent)
    assert agent.kind == "RepoPilotAgent"
