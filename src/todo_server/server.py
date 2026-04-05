"""MCP Todo Server — manages a todo list via SQLite.

Uses FastMCP to expose:
- 4 Tools: add_todo, list_todos, complete_todo, delete_todo
- 2 Resources: todo://summary, todo://item/{todo_id}
- 2 Prompts: daily_summary, add_tasks_from_meeting

IMPORTANT: Never use print() — stdout is the JSON-RPC transport.
"""

import json
import logging
import sys

from mcp.server.fastmcp import FastMCP

from todo_server.database import TodoDatabase

# Logging → stderr only (stdout = JSON-RPC stream)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("todo_server")

# ── Initialize ───────────────────────────────────────────────────

mcp = FastMCP("todo")
db = TodoDatabase()

logger.info("Todo MCP Server initialized")

# ── Tools (4) ────────────────────────────────────────────────────
# Model-controlled: LLM quyết định khi nào gọi tool.
# Mỗi tool return str — human-readable message.
# Không raise exception — return error message string.


@mcp.tool()
def add_todo(title: str) -> str:
    """Add a new todo item to the list.

    Args:
        title: The task description to add.
    """
    try:
        todo = db.add_todo(title)
        logger.info(f"Added todo #{todo['id']}: {todo['title']}")
        return f"Added todo #{todo['id']}: {todo['title']}"
    except ValueError as e:
        return f"Error: {e}"


@mcp.tool()
def list_todos(show_completed: bool = False) -> str:
    """List all todo items. By default only shows pending tasks.

    Args:
        show_completed: If True, include completed tasks in the list.
    """
    todos = db.list_todos(show_completed=show_completed)

    if not todos:
        return "No todos found." if not show_completed else "No todos found (including completed)."

    lines: list[str] = []
    for todo in todos:
        status = "x" if todo["completed"] else " "
        lines.append(f"[{status}] #{todo['id']}: {todo['title']}")

    header = "All todos:" if show_completed else "Pending todos:"
    return f"{header}\n" + "\n".join(lines)


@mcp.tool()
def complete_todo(todo_id: int) -> str:
    """Mark a todo item as completed.

    Args:
        todo_id: The ID of the todo to mark as done.
    """
    todo = db.complete_todo(todo_id)
    if todo is None:
        return f"Error: Todo #{todo_id} not found."
    logger.info(f"Completed todo #{todo_id}")
    return f"Completed todo #{todo_id}: {todo['title']}"


@mcp.tool()
def delete_todo(todo_id: int) -> str:
    """Delete a todo item permanently.

    Args:
        todo_id: The ID of the todo to delete.
    """
    deleted = db.delete_todo(todo_id)
    if not deleted:
        return f"Error: Todo #{todo_id} not found."
    logger.info(f"Deleted todo #{todo_id}")
    return f"Deleted todo #{todo_id}."


# ── Resources (2) ────────────────────────────────────────────────
# Application-controlled: client app fetch data, inject vào LLM context.
# Read-only, không có side effect.


@mcp.resource("todo://summary")
def get_todo_summary() -> str:
    """Current todo list summary with statistics."""
    stats = db.get_stats()
    return (
        f"Todo Summary:\n"
        f"  Total:   {stats['total']}\n"
        f"  Done:    {stats['done']}\n"
        f"  Pending: {stats['pending']}"
    )


@mcp.resource("todo://item/{todo_id}")
def get_todo_detail(todo_id: int) -> str:
    """Detail of a specific todo item."""
    todo = db.get_todo(todo_id)
    if todo is None:
        return json.dumps({"error": f"Todo #{todo_id} not found"})
    return json.dumps(todo, default=str)


# ── Prompts (2) ──────────────────────────────────────────────────
# User-controlled: user chủ động chọn prompt (slash command / menu).
# Trả về template text, LLM dùng để bắt đầu conversation.


@mcp.prompt()
def daily_summary() -> str:
    """Generate a daily task summary and suggest priorities."""
    todos = db.get_all_todos()

    if not todos:
        todo_text = "(No tasks yet)"
    else:
        todo_text = "\n".join(
            f"- [{'x' if t['completed'] else ' '}] {t['title']}"
            for t in todos
        )

    return (
        f"Here are my current tasks:\n"
        f"{todo_text}\n\n"
        f"Please analyze these tasks and:\n"
        f"1. Summarize my progress today\n"
        f"2. Suggest which tasks I should prioritize\n"
        f"3. Identify any tasks that might be blocked or need attention"
    )


@mcp.prompt()
def add_tasks_from_meeting(meeting_notes: str) -> str:
    """Extract action items from meeting notes and add them as todos.

    Args:
        meeting_notes: Raw text of meeting notes to parse.
    """
    return (
        f"Extract all action items from these meeting notes "
        f"and add them as todo items:\n\n"
        f"{meeting_notes}\n\n"
        f"For each action item, use the add_todo tool to create a new task."
    )


# ── Entry point ──────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run()  # Default: stdio transport
