"""The screenshot reader again, with LangChain's @tool, to compare with screenshots.py. The app doesn't use this file.

Run it from the backend folder. It asks for your Gemini key and saves nothing:
    uv run --with langchain --with langchain-google-genai python examples/langchain_tools.py tests/images.jpg
"""

import base64
import json
import os
import sys
from getpass import getpass
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.tools import ToolException
from langchain_google_genai import ChatGoogleGenerativeAI

from portfolio_tracker import market
from portfolio_tracker.screenshots import (
    SETTINGS,
    AddPositions,
    AddTrades,
    Found,
    LookAgain,
    ReportProblem,
    _add_positions,
    _add_trades,
    _report_problem,
)

found = Found()


# The simple form: the name, the docstring and the type hints become the tool's description.
@tool
def find_symbol(name: str) -> str:
    """Look up the Yahoo Finance ticker of a company, fund or index by its name."""
    return json.dumps(market.search(name) or "Nothing found")


@tool
def report_problem(reason: str) -> str:
    """Tell the user about a part of the screenshot that can't be read with certainty: blurry, cut off or covered.

    Use it once for each problem, and say which line and which figures. Still hand over that line, with null for every figure
    you are not certain of. Don't use it for something the screenshot simply doesn't show, such as a fee.
    """
    return str(_report_problem(ReportProblem(reason=reason), found))


# The strict form: args_schema reuses the app's Pydantic classes, so the same checks apply.
@tool(args_schema=AddTrades)
def add_trades(**values: Any) -> str:
    """Hand over the completed trades in the screenshot, in the order shown."""
    try:
        return str(_add_trades(AddTrades(**values), found))
    except LookAgain as e:
        raise ToolException(str(e)) from e


@tool(args_schema=AddPositions)
def add_positions(**values: Any) -> str:
    """Hand over the current holdings in the screenshot, in the order shown."""
    try:
        return str(_add_positions(AddPositions(**values), found))
    except LookAgain as e:
        raise ToolException(str(e)) from e


for t in (add_trades, add_positions):
    t.handle_tool_error = True  # send the message back to the model instead of stopping


def main() -> None:
    picture = base64.b64encode(Path(sys.argv[1]).read_bytes()).decode()
    key = os.environ.get("GEMINI_API_KEY") or getpass("Gemini key (hidden as you type): ")
    llm = ChatGoogleGenerativeAI(model=SETTINGS.models[0].name, google_api_key=key, max_retries=1)
    agent = create_agent(
        llm, tools=[find_symbol, report_problem, add_trades, add_positions]
    )  # this one line replaces our own loop
    content = [{"type": "image", "base64": picture, "mime_type": "image/jpeg"}, {"type": "text", "text": SETTINGS.prompt}]

    # recursion_limit counts model and tool steps, so 12 is about 6 rounds.
    question = {"messages": [{"role": "user", "content": content}]}
    for step in agent.stream(question, {"recursion_limit": 12}, stream_mode="updates"):
        for update in step.values():
            for message in update["messages"]:
                for call in getattr(message, "tool_calls", []):
                    print("GEMINI ASKS ", call["name"], json.dumps(call["args"])[:300])
                if message.type == "tool":
                    print("TOOL ANSWERS", message.name, str(message.content)[:300])
    print("\nFOUND", json.dumps(found.result(), indent=2))


if __name__ == "__main__":
    main()
