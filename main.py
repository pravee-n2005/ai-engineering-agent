import os
import json
import subprocess

from dotenv import load_dotenv
from openai import OpenAI


# --------------------------------------------------
# Setup
# --------------------------------------------------

load_dotenv()

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.getenv("OPENROUTER_API_KEY"),
)


# --------------------------------------------------
# TOOL 1: Read a file
# --------------------------------------------------

def read_file(filename):
    """Read a project file, excluding sensitive files."""

    # Never allow the agent to read secrets
    sensitive_files = [
        ".env",
        ".env.local",
        ".env.production",
    ]

    sensitive_extensions = [
        ".pem",
        ".key",
    ]

    basename = os.path.basename(filename)

    if basename in sensitive_files:
        return "Access denied: sensitive file."

    if any(filename.endswith(ext) for ext in sensitive_extensions):
        return "Access denied: sensitive file."

    try:
        with open(
            filename,
            "r",
            encoding="utf-8"
        ) as file:
            return file.read()

    except Exception as e:
        return f"Error reading file: {e}"


# --------------------------------------------------
# TOOL 2: List project files
# --------------------------------------------------

def list_files():
    """List all files in the current project directory."""

    files = []

    for root, dirs, filenames in os.walk("."):

        dirs[:] = [
            d for d in dirs
            if d not in [".venv", ".git"]
        ]

        for filename in filenames:

            # Don't expose sensitive files
            if filename in [
                ".env",
                ".env.local",
                ".env.production",
            ]:
                continue

            files.append(
                os.path.join(root, filename)
            )

    return "\n".join(files)


# --------------------------------------------------
# TOOL 3: Search code
# --------------------------------------------------

def search_code(query):
    """Search for a text string inside project files."""

    results = []

    for root, dirs, filenames in os.walk("."):

        dirs[:] = [
            d for d in dirs
            if d not in [".venv", ".git"]
        ]

        for filename in filenames:

            # Never search sensitive files
            if filename in [
                ".env",
                ".env.local",
                ".env.production",
            ]:
                continue

            path = os.path.join(
                root,
                filename
            )

            try:

                with open(
                    path,
                    "r",
                    encoding="utf-8",
                    errors="ignore"
                ) as file:

                    for line_number, line in enumerate(
                        file,
                        start=1
                    ):

                        if query.lower() in line.lower():

                            results.append(
                                f"{path}:{line_number}: "
                                f"{line.strip()}"
                            )

            except Exception:
                continue

    if not results:
        return (
            f"No matches found for: {query}"
        )

    return "\n".join(results)


# --------------------------------------------------
# TOOL 4: Run tests
# --------------------------------------------------

def run_tests():
    """Run the project's test suite."""

    test_commands = [
        ["pytest"],
        ["python", "-m", "pytest"],
        ["npm", "test"],
    ]

    for command in test_commands:

        try:

            subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=1,
            )

            result = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=30,
            )

            return (
                f"Command: {' '.join(command)}\n\n"
                f"Exit code: {result.returncode}\n\n"
                f"Output:\n{result.stdout}"
            )

        except FileNotFoundError:
            continue

        except subprocess.TimeoutExpired:

            return (
                f"Test command timed out: "
                f"{' '.join(command)}"
            )

        except Exception as e:

            return (
                f"Error running tests: {e}"
            )

    return (
        "No supported test runner was found. "
        "Supported runners: pytest and npm test."
    )


# --------------------------------------------------
# TOOL 5: Controlled terminal commands
# --------------------------------------------------

def run_command(command):
    """
    Run a strictly allowlisted terminal command.
    """

    allowed_commands = {

        "python --version": [
            "python",
            "--version"
        ],

        "git status": [
            "git",
            "status"
        ],

        "git log": [
            "git",
            "log"
        ],

        "git diff": [
            "git",
            "diff"
        ],

        "pip list": [
            "pip",
            "list"
        ],
    }

    if command not in allowed_commands:

        return (
            f"Command not allowed: {command}\n\n"
            f"Allowed commands: "
            f"{', '.join(allowed_commands.keys())}"
        )

    try:

        result = subprocess.run(
            allowed_commands[command],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=30,
        )

        return (
            f"Command: {command}\n\n"
            f"Exit code: {result.returncode}\n\n"
            f"Output:\n{result.stdout}"
        )

    except subprocess.TimeoutExpired:

        return (
            f"Command timed out: {command}"
        )

    except Exception as e:

        return (
            f"Error running command: {e}"
        )


# --------------------------------------------------
# LLM TOOL DEFINITIONS
# --------------------------------------------------

tools = [

    # ----------------------------------------------
    # read_file
    # ----------------------------------------------

    {
        "type": "function",
        "function": {

            "name": "read_file",

            "description": (
                "Read the contents of a non-sensitive "
                "file in the current project."
            ),

            "parameters": {
                "type": "object",

                "properties": {

                    "filename": {
                        "type": "string",
                        "description": (
                            "Path of the project file "
                            "to read."
                        ),
                    }

                },

                "required": [
                    "filename"
                ],
            },
        },
    },


    # ----------------------------------------------
    # list_files
    # ----------------------------------------------

    {
        "type": "function",
        "function": {

            "name": "list_files",

            "description": (
                "List files in the current project. "
                "Sensitive files are excluded."
            ),

            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },


    # ----------------------------------------------
    # search_code
    # ----------------------------------------------

    {
        "type": "function",
        "function": {

            "name": "search_code",

            "description": (
                "Search for a text string inside "
                "non-sensitive project files."
            ),

            "parameters": {
                "type": "object",

                "properties": {

                    "query": {
                        "type": "string",
                        "description": (
                            "Text or keyword to search for."
                        ),
                    }

                },

                "required": [
                    "query"
                ],
            },
        },
    },


    # ----------------------------------------------
    # run_tests
    # ----------------------------------------------

    {
        "type": "function",
        "function": {

            "name": "run_tests",

            "description": (
                "Run the project's test suite using "
                "a supported test runner."
            ),

            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },


    # ----------------------------------------------
    # run_command
    # ----------------------------------------------

    {
        "type": "function",
        "function": {

            "name": "run_command",

            "description": (
                "Run one exact command from the "
                "approved command list."
            ),

            "parameters": {
                "type": "object",

                "properties": {

                    "command": {
                        "type": "string",
                        "description": (
                            "Exact approved command "
                            "to execute."
                        ),
                    }

                },

                "required": [
                    "command"
                ],
            },
        },
    },

]


# --------------------------------------------------
# USER REQUEST
# --------------------------------------------------

messages = [
    {
        "role": "user",
        "content": (
            "Check the Git status of this project "
            "and tell me what files have changed."
        ),
    }
]


# --------------------------------------------------
# AGENT LOOP
# --------------------------------------------------

while True:

    response = client.chat.completions.create(
        model="openrouter/free",
        messages=messages,
        tools=tools,
    )

    message = response.choices[0].message


    # --------------------------------------------------
    # Agent finished
    # --------------------------------------------------

    if not message.tool_calls:

        print("\nFinal answer:")
        print(message.content)

        break


    # --------------------------------------------------
    # Model requested tools
    # --------------------------------------------------

    print("\nModel requested tool(s):")


    # Add assistant message containing tool calls

    messages.append(
        {
            "role": "assistant",

            "content": message.content,

            "tool_calls": [

                {
                    "id": tool_call.id,

                    "type": "function",

                    "function": {
                        "name": tool_call.function.name,
                        "arguments": tool_call.function.arguments,
                    },
                }

                for tool_call in message.tool_calls
            ],
        }
    )


    # --------------------------------------------------
    # Execute requested tools
    # --------------------------------------------------

    for tool_call in message.tool_calls:

        tool_name = tool_call.function.name

        arguments = json.loads(
            tool_call.function.arguments
        )

        print(
            f"\nTool: {tool_name}"
        )

        print(
            f"Arguments: {arguments}"
        )


        # ----------------------------------------------
        # Execute correct tool
        # ----------------------------------------------

        if tool_name == "read_file":

            result = read_file(
                arguments["filename"]
            )

        elif tool_name == "list_files":

            result = list_files()

        elif tool_name == "search_code":

            result = search_code(
                arguments["query"]
            )

        elif tool_name == "run_tests":

            result = run_tests()

        elif tool_name == "run_command":

            result = run_command(
                arguments["command"]
            )

        else:

            result = "Unknown tool."


        # ----------------------------------------------
        # Show tool result
        # ----------------------------------------------

        print("\nTool result:")
        print(result)


        # ----------------------------------------------
        # Send result back to LLM
        # ----------------------------------------------

        messages.append(
            {
                "role": "tool",

                "tool_call_id": tool_call.id,

                "content": result,
            }
        )