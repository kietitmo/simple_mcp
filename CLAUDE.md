# MCP Todo Server

A learning MCP Server in Python that manages a todo list via SQLite. Uses all 3 MCP primitives: Tools, Resources, Prompts.

## Tech Stack

- Python 3.11+, `uv` as package manager
- MCP SDK: `mcp[cli]` — use `FastMCP` high-level API exclusively
- Database: SQLite via `sqlite3` stdlib (no ORM)
- Transport: stdio (default)

## Commands

```bash
uv run src/todo_server/server.py    # Run server
mcp dev src/todo_server/server.py   # MCP Inspector (test UI)
uv run pytest tests/                # Run tests
```

## Project Structure

```
mcp-todo-server/
├── CLAUDE.md
├── pyproject.toml
├── src/todo_server/
│   ├── __init__.py
│   ├── server.py       # FastMCP server — tools, resources, prompts
│   └── database.py     # TodoDatabase class — all SQLite CRUD
├── tests/
│   └── test_database.py
└── todo.db             # Auto-created at runtime, gitignored
```

## Database Schema

```sql
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    completed BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

`database.py` exports a single `TodoDatabase` class. Constructor takes `db_path: str` defaulting to `"todo.db"`. All methods return dicts or lists of dicts — no raw tuples. Use `sqlite3.Row` row factory.

## Server Design (`server.py`)

Initialize FastMCP:
```python
from mcp.server.fastmcp import FastMCP
mcp = FastMCP("todo")
```

### Tools (4 total)

| Tool            | Params                              | Returns           |
|-----------------|-------------------------------------|-------------------|
| `add_todo`      | `title: str`                        | Confirmation + id |
| `list_todos`    | `show_completed: bool = False`      | Formatted list    |
| `complete_todo` | `todo_id: int`                      | Confirmation      |
| `delete_todo`   | `todo_id: int`                      | Confirmation      |

- Every tool function MUST have a descriptive docstring — FastMCP uses it as tool description for LLM
- Every param MUST have type hints — FastMCP generates inputSchema from them
- Return `str` — human-readable messages, not JSON
- On error (e.g. todo_id not found), return error message string. NEVER raise exceptions from tool functions.

### Resources (2 total)

| URI                      | Description                    |
|--------------------------|--------------------------------|
| `todo://summary`         | Stats: total, done, pending    |
| `todo://item/{todo_id}`  | Detail of a single todo item   |

### Prompts (2 total)

| Prompt                     | Params              | Purpose                                   |
|----------------------------|----------------------|-------------------------------------------|
| `daily_summary`            | none                 | Asks LLM to analyze tasks and prioritize  |
| `add_tasks_from_meeting`   | `meeting_notes: str` | Asks LLM to extract action items and call `add_todo` |

## Code Rules

- NEVER use `print()` — stdout is the JSON-RPC transport. Use `logging` with `stderr` or `print(..., file=sys.stderr)`.
- Keep `database.py` independent of MCP — pure SQLite logic, no MCP imports.
- `server.py` imports `TodoDatabase` and wires it to MCP decorators.
- Use `with` context manager for all SQLite connections.
- DB path: use `os.path.join(os.path.dirname(__file__), "../../todo.db")` so it resolves relative to project root regardless of cwd.

## Claude Desktop Config

```json
{
  "mcpServers": {
    "todo": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/mcp-todo-server", "run", "src/todo_server/server.py"]
    }
  }
}
```

Config file location: `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows).