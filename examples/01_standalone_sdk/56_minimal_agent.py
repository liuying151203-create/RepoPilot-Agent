"""A small, drop-in Agent implementation built on the OpenHands SDK protocol.

The production Agent handles many edge cases. MinimalAgent keeps the SDK's state,
event, tool, and confirmation contracts, but reduces the decision loop to:
prepare messages, call the LLM, run tools, or return text.
"""

import os

from openhands.sdk import LLM, Conversation, Tool
from openhands.sdk.agent.agent import Agent
from openhands.sdk.agent.utils import (
    amake_llm_completion,
    aprepare_llm_messages,
    make_llm_completion,
    prepare_llm_messages,
)
from openhands.sdk.conversation import (
    ConversationCallbackType,
    ConversationState,
    ConversationTokenCallbackType,
    LocalConversation,
)
from openhands.sdk.conversation.state import ConversationExecutionStatus
from openhands.sdk.event import Condensation, MessageEvent
from openhands.tools.file_editor import FileEditorTool
from openhands.tools.terminal import TerminalTool


MINIMAL_SYSTEM_PROMPT = """You are a concise software engineering agent.
Use the available tools when you need to inspect or change the workspace.
When the task is complete, either call the finish tool or answer the user directly.
"""


class MinimalAgent(Agent):
    """A compact Agent policy that reuses the SDK's runtime contracts."""

    def step(
        self,
        conversation: LocalConversation,
        on_event: ConversationCallbackType,
        on_token: ConversationTokenCallbackType | None = None,
    ) -> None:
        state = conversation.state

        pending_actions = ConversationState.get_unmatched_actions(state.active_branch())
        if pending_actions:
            self._execute_actions(conversation, pending_actions, on_event)
            return

        prepared = prepare_llm_messages(
            state.view,
            condenser=self.condenser,
            llm=self.llm,
        )
        if isinstance(prepared, Condensation):
            on_event(prepared)
            return

        response = make_llm_completion(
            self.llm,
            prepared,
            tools=list(self.tools_map.values()),
            on_token=on_token,
            call_context=conversation.get_llm_call_context(),
        )
        message = response.message

        if message.tool_calls:
            self._handle_tool_calls(
                message,
                response,
                conversation,
                state,
                on_event,
            )
            return

        on_event(
            MessageEvent(
                source="agent",
                llm_message=message,
                llm_response_id=response.id,
            )
        )
        state.execution_status = ConversationExecutionStatus.FINISHED

    async def astep(
        self,
        conversation: LocalConversation,
        on_event: ConversationCallbackType,
        on_token: ConversationTokenCallbackType | None = None,
    ) -> None:
        state = conversation.state

        pending_actions = ConversationState.get_unmatched_actions(state.active_branch())
        if pending_actions:
            await self._aexecute_actions(conversation, pending_actions, on_event)
            return

        prepared = await aprepare_llm_messages(
            state.view,
            condenser=self.condenser,
            llm=self.llm,
        )
        if isinstance(prepared, Condensation):
            on_event(prepared)
            return

        response = await amake_llm_completion(
            self.llm,
            prepared,
            tools=list(self.tools_map.values()),
            on_token=on_token,
            call_context=conversation.get_llm_call_context(),
        )
        message = response.message

        if message.tool_calls:
            await self._ahandle_tool_calls(
                message,
                response,
                conversation,
                state,
                on_event,
            )
            return

        on_event(
            MessageEvent(
                source="agent",
                llm_message=message,
                llm_response_id=response.id,
            )
        )
        state.execution_status = ConversationExecutionStatus.FINISHED


llm = LLM(
    model=os.getenv("LLM_MODEL", "gpt-5.5"),
    api_key=os.getenv("LLM_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL"),
)

agent = MinimalAgent(
    llm=llm,
    system_prompt=MINIMAL_SYSTEM_PROMPT,
    tools=[
        Tool(name=TerminalTool.name),
        Tool(name=FileEditorTool.name),
    ],
)
conversation = Conversation(agent=agent, workspace=os.getcwd())
conversation.send_message(
    os.getenv(
        "AGENT_TASK",
        "Inspect the top-level project files and briefly describe this repository. "
        "Do not modify any files.",
    )
)
conversation.run()

print(f"EXAMPLE_COST: {llm.metrics.accumulated_cost}")
