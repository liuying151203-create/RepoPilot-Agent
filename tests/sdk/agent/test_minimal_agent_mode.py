import pytest

from openhands.sdk import Conversation, MinimalAgent
from openhands.sdk.conversation.state import ConversationExecutionStatus
from openhands.sdk.event import ActionEvent, MessageEvent, ObservationEvent
from openhands.sdk.llm import Message, MessageToolCall, TextContent
from openhands.sdk.testing import TestLLM


def test_minimal_agent_returns_text_and_persists_concrete_kind() -> None:
    llm = TestLLM.from_messages(
        [Message(role="assistant", content=[TextContent(text="Done")])]
    )
    agent = MinimalAgent(llm=llm, tools=[])
    conversation = Conversation(agent=agent, visualizer=None)

    conversation.send_message("Hello")
    conversation.run()

    assert agent.model_dump()["kind"] == "MinimalAgent"
    assert conversation.state.execution_status is ConversationExecutionStatus.FINISHED
    assert any(
        isinstance(event, MessageEvent)
        and event.source == "agent"
        and event.llm_message.content == [TextContent(text="Done")]
        for event in conversation.state.events
    )


@pytest.mark.asyncio
async def test_minimal_agent_async_executes_tool_then_returns_text() -> None:
    llm = TestLLM.from_messages(
        [
            Message(
                role="assistant",
                content=[],
                tool_calls=[
                    MessageToolCall(
                        id="think-1",
                        name="think",
                        arguments='{"thought": "inspect the task"}',
                        origin="completion",
                    )
                ],
            ),
            Message(role="assistant", content=[TextContent(text="Finished")]),
        ]
    )
    agent = MinimalAgent(llm=llm, tools=[])
    conversation = Conversation(agent=agent, visualizer=None)

    conversation.send_message("Use a tool")
    await conversation.arun()

    assert any(
        isinstance(event, ActionEvent) and event.tool_name == "think"
        for event in conversation.state.events
    )
    assert any(
        isinstance(event, ObservationEvent) and event.tool_name == "think"
        for event in conversation.state.events
    )
    assert conversation.state.execution_status is ConversationExecutionStatus.FINISHED
