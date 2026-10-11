import os
import sys
from typing import Annotated

from dotenv import load_dotenv
from langchain_core.messages import AnyMessage
from langchain_openai import ChatOpenAI
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from typing_extensions import TypedDict

from app.tools import (
    discover_repository,
    repository_overview,
    analyze_python_files,
    analyze_repository,
    verify_finding,
    propose_patch,
    apply_patch,
    verify_patch,
    read_file,
    search_code,
    git_status,
    git_log,
    run_tests,
)


load_dotenv()


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


llm = ChatOpenAI(
    model="openrouter/free",
    base_url="https://openrouter.ai/api/v1",
    api_key=os.getenv("OPENROUTER_API_KEY"),
)

tools = [
    discover_repository,
    repository_overview,
    analyze_python_files,
    analyze_repository,
    verify_finding,
    propose_patch,
    apply_patch,
    verify_patch,
    read_file,
    search_code,
    git_status,
    git_log,
    run_tests,
]

llm_with_tools = llm.bind_tools(tools)


def agent_node(state: AgentState):
    """
    Ask the LLM what to do next.
    """

    print("\n[AGENT] Thinking...")

    system_message = {
        "role": "system",
        "content": (
            "You are an AI software engineering assistant. "
            "You analyze software repositories using the tools provided. "
            "Use tools when you need repository information. "
            "Treat tool results beginning with 'Error:' as failures, not "
            "successful findings. Do not repeat a failed tool call with "
            "identical arguments. If a tool fails, try a different relevant "
            "approach only when there is a reasonable way to investigate "
            "further; otherwise explain the limitation. Never claim a test "
            "passed unless the test output supports that conclusion. "
            "Do not invent information that you have not verified."
        ),
    }

    response = llm_with_tools.invoke(
        [system_message] + state["messages"]
    )

    if response.tool_calls:
        print(
            "[AGENT] Requested tools: "
            + ", ".join(call["name"] for call in response.tool_calls)
        )
    else:
        print("[AGENT] No more tools needed.")

    return {
        "messages": [response]
    }


tools_node = ToolNode(
    tools,
    handle_tool_errors=True,
)


graph = StateGraph(AgentState)

graph.add_node("agent", agent_node)
graph.add_node("tools", tools_node)

graph.add_edge(START, "agent")

graph.add_conditional_edges(
    "agent",
    tools_condition,
)

graph.add_edge("tools", "agent")

app = graph.compile()


def main():
    if len(sys.argv) != 2:
        print("Usage: python main.py <repository_path>")
        sys.exit(1)

    repository_path = sys.argv[1]

    if not os.path.isdir(repository_path):
        print(f"Error: repository does not exist: {repository_path}")
        sys.exit(1)

    user_request = input("\nWhat do you want the AI Engineering Agent to do?\n> ")

    try:
        result = app.invoke(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            f"Repository: {os.path.abspath(repository_path)}\n\n"
                            f"Request: {user_request}"
                        ),
                    }
                ]
            },
            config={"recursion_limit": 12},
        )
    except GraphRecursionError:
        print(
            "The agent stopped because it reached its execution limit. "
            "Check for repeated tool errors or reduce the task scope."
        )
        return

    final_message = result["messages"][-1]

    print("\n" + "=" * 60)
    print("AI ENGINEERING AGENT")
    print("=" * 60)
    print()
    print(final_message.content)


if __name__ == "__main__":
    main()