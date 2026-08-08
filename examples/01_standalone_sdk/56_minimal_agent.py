"""Run the compact Agent decision loop through the standard SDK protocol."""

import os

from openhands.sdk import LLM, Conversation, MinimalAgent, Tool
from openhands.tools.file_editor import FileEditorTool
from openhands.tools.terminal import TerminalTool


llm = LLM(
    model=os.getenv("LLM_MODEL", "gpt-5.5"),
    api_key=os.getenv("LLM_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL"),
)

agent = MinimalAgent(
    llm=llm,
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
