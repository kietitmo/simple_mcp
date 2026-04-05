# MCP Todo — Learning Project

Một project học MCP (Model Context Protocol) từ gốc bằng Python. Bao gồm **cả MCP Server lẫn MCP Host/Client** — tự build to��n bộ, không phụ thuộc vào bất kỳ vendor nào.

Sau khi đọc xong project này, bạn sẽ hiểu:

- Phân biệt **Host vs Client vs Server** — ai làm gì trong MCP
- MCP handshake & lifecycle (initialize → initialized → communication → shutdown)
- 3 primitives: **Tools**, **Resources**, **Prompts** — khác nhau thế nào, ai control
- Transport layer (stdio) — server là child process, giao tiếp qua stdin/stdout
- **Agentic loop** — vòng lặp LLM → tool call → result → LLM
- Cách swap LLM provider mà không đổi code (provider-agnostic)

---

## Mục lục

- [Cài đặt & Chạy](#cài-đặt--chạy)
- [Tổng quan kiến trúc](#tổng-quan-kiến-trúc)
- [Cấu trúc Project](#cấu-trúc-project)
- [Chi tiết từng layer](#chi-tiết-từng-layer)
  - [Layer 1: MCP Server](#layer-1-mcp-server)
  - [Layer 2: MCP Client](#layer-2-mcp-client)
  - [Layer 3: Host (Orchestrator)](#layer-3-host-orchestrator)
- [MCP Primitives](#mcp-primitives)
  - [Tools — LLM-controlled](#tools--llm-controlled)
  - [Resources — Application-controlled](#resources--application-controlled)
  - [Prompts — User-controlled](#prompts--user-controlled)
- [Agentic Loop — Chi tiết từng bước](#agentic-loop--chi-tiết-từng-bước)
- [MCP Protocol Deep-Dive](#mcp-protocol-deep-dive)
  - [Transport: stdio](#transport-stdio)
  - [JSON-RPC Message Flow](#json-rpc-message-flow)
  - [Lifecycle](#lifecycle)
- [Database](#database)
- [Swap LLM Provider](#swap-llm-provider)
- [Tests](#tests)
- [Mở rộng](#mở-rộng-ideas)

---

## Cài đặt & Chạy

### Yêu cầu

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) — package manager

### Setup

```bash
git clone <repo-url>
cd mcp-todo-server

# Cài dependencies
uv sync

# Tạo file config LLM
cp .env.example .env
# Sửa .env — chọn LLM provider (xem mục "Swap LLM Provider")
```

### Chạy

```bash
# Chạy client (Host + Client + Server tự động)
uv run python src/todo_client/main.py

# Hoặc test server riêng bằng MCP Inspector
mcp dev src/todo_server/server.py

# Chạy tests
uv sync --extra dev
uv run pytest tests/ -v
```

### Kết nối với Claude Desktop (tuỳ chọn)

Ngoài client tự build, bạn vẫn có thể dùng Claude Desktop làm Host.
Thêm vào `%APPDATA%\Claude\claude_desktop_config.json` (Windows) hoặc `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS):

```json
{
  "mcpServers": {
    "todo": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/project", "run", "src/todo_server/server.py"]
    }
  }
}
```

---

## Tổng quan kiến trúc

### Zoom 0 — Nhìn từ xa nhất

```
┌────────┐         ┌───���────────┐         ┌────────────┐         ┌────────┐
│  User  │ ──────► │    Host    │ ──────► │ MCP Server │ ──────► │ SQLite │
│        │ ◄────── │            │ ◄────── │            │ ◄────── │        │
└────────┘  text   └────────────┘  stdio  └────────────┘  query  └────────┘
```

User chat bằng ngôn ngữ tự nhiên → Host xử lý → Server thao tác database → kết quả trả ngược lại.

### Zoom 1 — Bên trong Host có gì?

Host không phải 1 khối đơn — bên trong có **2 thành phần riêng biệt**:

```
┌──────────────────────────────────────────────────────────┐
│  HOST (main.py)                                          │
│                                                          │
│  ┌─────────────────┐       ┌──────────────────────────┐  │
│  │   LLM Client    │       │     MCP Client           │  │
│  │                 │ tools │                          │  │
│  │  Gửi messages   │◄─────►│  Kết nối tới MCP Server  │  │
│  │  + tools cho    │ calls │  qua stdio               │  │
│  │  LLM API        │       │                          │  │
│  └────────┬────────┘       └────────────┬─────────────┘  │
│           │                             │                │
└───────────┼─────────────────────────────┼────────────────┘
            │ HTTPS                       │ stdio (stdin/stdout)
            ▼                             ▼
   ┌─────────────────┐          ┌──────────────────┐
   │  LLM API        │          │  MCP Server      │
   │  (Gemini, GPT,  │          │  (server.py)     │
   │   Ollama, ...)  │          │                  │
   └─────────────────┘          └────────┬─────────┘
                                         │
                                         ▼
                                ┌──────────────────┐
                                │  TodoDatabase    │
                                │  (database.py)   │
                                │                  │
                                │  SQLite: todo.db │
                                └──────────────────┘
```

**Hai đường kết nối ra ngoài:**

| Kết nối | Protocol | Đi đâu | Mục đích |
|---------|----------|--------|----------|
| LLM Client → LLM API | HTTPS (OpenAI-compatible) | Gemini, GPT, Ollama, Groq... | Gửi messages, nhận text/tool_calls |
| MCP Client → MCP Server | stdio (JSON-RPC 2.0) | server.py (child process) | Discover tools, gọi tools |

### Zoom 2 — Data flow chi tiết (1 lượt chat)

```
 User: "thêm task học Kafka"
  │
  ▼
 ┌─────────────────────────────────────────────────────────────────────┐
 │ HOST                                                                │
 │                                                                     │
 │  ① User input → thêm vào messages[]                                │
 │       │                                                             │
 │       ▼                                                             │
 │  ② LLM Client gửi messages[] + tool definitions → LLM API         │
 │       │                                                             │
 │       ▼                                                             │
 │  ③ LLM trả về: tool_calls [{name:"add_todo", args:{title:"..."}}] │
 │       │                                                             │
 │       ▼                                                             │
 │  ④ MCP Client gọi: session.call_tool("add_todo", {title:"..."})   │
 │       │         ════════════ stdio ════════════                      │
 │       ▼                                                             │
 │  ┌─────────────────────────────────────────┐                        │
 │  │ MCP SERVER                              │                        │
 │  │  ⑤ add_todo() → db.add_todo("...")      │                        │
 │  │  ⑥ SQLite INSERT → return dict          │                        │
 │  │  ⑦ Return "Added todo #1: học Kafka"    │                        │
 │  └─────────────────────────────────────────┘                        │
 │       │                                                             │
 │       ▼                                                             │
 │  ⑧ Host thêm tool result vào messages[]                            │
 │       │                                                             │
 │       ▼                                                             │
 │  ⑨ LLM Client gửi messages[] (có tool result) → LLM API           │
 │       │                                                             │
 │       ▼                                                             │
 │  ⑩ LLM trả text: "Đã thêm task 'học Kafka'!"                      │
 │                                                                     │
 └────────────────────────────────────────────────────────────────��────┘
  │
  ▼
 User thấy: "Đã thêm task 'học Kafka'!"
```

10 bước trên xảy ra mỗi khi user gửi 1 message. Nếu LLM muốn gọi nhiều tools, bước ③→⑨ sẽ lặp lại (đây là **agentic loop**).

---

## Cấu trúc Project

```
mcp-todo-server/
├── CLAUDE.md                     # Hướng dẫn cho Claude Code
├── README.md                     # File này
├── pyproject.toml                # Config project & dependencies
├── .env.example                  # Template config LLM provider
├── .env                          # Config thật (gitignored)
├── src/
│   ├── todo_server/              # ── MCP SERVER ──
│   │   ├── __init__.py
│   │   ├── server.py             # FastMCP server — tools, resources, prompts
│   │   └── database.py           # TodoDatabase class — SQLite CRUD
│   └── todo_client/              # ── HOST + MCP CLIENT ──
│       ├── __init__.py
│       └── main.py               # Host + Client + agentic loop
├── tests/
│   └── test_database.py          # Unit tests cho database layer
└── todo.db                       # SQLite DB (auto-created, gitignored)
```

### Mapping code → kiến trúc

| File | Vai trò trong MCP | Mô tả |
|------|-------------------|--------|
| `server.py` | **MCP Server** | Nhận JSON-RPC requests, expose tools/resources/prompts |
| `database.py` | (internal) | SQLite CRUD, không biết gì về MCP |
| `main.py` | **Host + MCP Client** | Kết nối Server, gọi LLM, orchestrate agentic loop |
| `.env` | (config) | LLM provider settings — đổi file này để swap LLM |

### Tại sao tách `database.py` và `server.py`?

- **`database.py`** chứa pure SQLite logic, không import gì từ MCP → dễ unit test, dễ swap sang DB khác
- **`server.py`** chỉ làm "wiring" — nhận request từ MCP, gọi database, format response
- Nếu sau muốn đổi từ SQLite sang PostgreSQL, chỉ cần thay `database.py`, `server.py` không đổi

---

## Chi tiết từng layer

### Layer 1: MCP Server

**File:** `src/todo_server/server.py` + `src/todo_server/database.py`

**Nhiệm vụ:** Nhận JSON-RPC requests từ Client, thực thi operations trên SQLite, trả kết quả.

```
                    JSON-RPC qua stdin
                          │
                          ▼
              ┌───────────────────────┐
              │     server.py         │
              │                       │
              │  ┌─────────────────┐  │
              │  │ FastMCP("todo") │  │
              │  │                 │  │
              │  │ @mcp.tool()     │──── 4 tools: add, list, complete, delete
              │  │ @mcp.resource() │──── 2 resources: summary, item detail
              │  │ @mcp.prompt()   │──── 2 prompts: daily_summary, meeting
              │  │                 │  │
              │  └────────┬────────┘  │
              │           │           │
              │           ▼           │
              │  ┌─────────────────┐  │
              │  │ TodoDatabase    │  │
              │  │                 │  │
              │  │ add_todo()      │  │
              │  │ list_todos()    │  │
              │  │ complete_todo() │  │
              │  │ delete_todo()   │  │
              │  │ get_stats()     │  │
              │  │ get_todo()      │  │
              │  └────────┬────────┘  │
              │           │           │
              └───────────┼───────────┘
                          │
                          ▼
                    ┌───────────┐
                    │  todo.db  │
                    └───────────┘
```

**Quy tắc quan trọng:**

- **KHÔNG dùng `print()`** — stdout là JSON-RPC transport. Dùng `logging` (đã config ra stderr)
- **Type hints bắt buộc** — FastMCP sinh `inputSchema` từ type hints
- **Docstring bắt buộc** — FastMCP dùng làm tool description cho LLM
- **Không raise exception** từ tool functions — return error message string

### Layer 2: MCP Client

**File:** phần dưới của `src/todo_client/main.py` (dùng `mcp` SDK)

**Nhiệm vụ:** Spawn server process, quản lý kết nối stdio, gửi/nhận JSON-RPC messages.

```python
# Spawn server process + tạo stdin/stdout pipes
async with stdio_client(server_params) as (read_stream, write_stream):

    # Quản lý JSON-RPC session trên pipes
    async with ClientSession(read_stream, write_stream) as session:

        # Handshake: initialize → initialized
        await session.initialize()

        # Discover tools: tools/list
        tools = await session.list_tools()

        # Gọi tool: tools/call
        result = await session.call_tool("add_todo", {"title": "..."})
```

**3 objects chính:**

| Object | Việc nó làm |
|--------|-------------|
| `StdioServerParameters` | Config cách spawn server (command + args) |
| `stdio_client()` | Spawn child process, tạo read/write streams |
| `ClientSession` | Quản lý JSON-RPC protocol (initialize, list_tools, call_tool) |

**Flow bên trong `stdio_client()`:**

```
stdio_client(command="uv", args=["run", "server.py"])
    │
    ├── subprocess.Popen("uv run server.py")     ← spawn child process
    ├── pipe stdin  → write_stream               ← client gửi requests qua đây
    ├── pipe stdout → read_stream                ← client nhận responses qua đây
    │
    └── return (read_stream, write_stream)
```

### Layer 3: Host (Orchestrator)

**File:** phần trên của `src/todo_client/main.py`

**Nhiệm vụ:** Nhận input từ user, gửi cho LLM, xử lý tool calls, hiển thị kết quả. Đây là "bộ não" điều phối mọi thứ.

```
┌────────────────────────────────────────────────────────┐
│  HOST                                                  │
│                                                        │
│  messages[] ← conversation history                     │
│    │                                                   │
│    ├── {"role": "system",    "content": "You are..."}  │
│    ├── {"role": "user",      "content": "thêm task.."} │
│    ├── {"role": "assistant", "tool_calls": [...]}      │
│    ├── {"role": "tool",      "content": "Added #1.."} │
│    └── {"role": "assistant", "content": "Đã thêm!"}   │
│                                                        │
│  Host gửi TOÀN BỘ messages[] cho LLM mỗi lượt.        │
│  LLM không có memory — Host giữ memory bằng list này. │
└────────────────────────────────────────────────────────┘
```

**Tool definitions — cầu nối giữa MCP và LLM:**

Host phải "dịch" tool format giữa MCP và LLM vì hai bên dùng format khác nhau:

```
MCP format (từ session.list_tools()):
{
    "name": "add_todo",
    "description": "Add a new todo item...",
    "inputSchema": {"type": "object", "properties": {...}}
}
        │
        │  mcp_tools_to_openai_format()
        ▼
OpenAI format (gửi cho LLM API):
{
    "type": "function",
    "function": {
        "name": "add_todo",
        "description": "Add a new todo item...",
        "parameters": {"type": "object", "properties": {...}}
    }
}
```

Cùng thông tin, chỉ khác cấu trúc JSON. Function `mcp_tools_to_openai_format()` làm việc dịch này.

---

## MCP Primitives

MCP có 3 primitive, mỗi cái được control bởi một "bên" khác nhau:

```
            ┌──────────────┐
            │              │
   ┌────────┤  MCP Server  ├────────┐
   │        │              │        │
   │        └──────┬───────┘        │
   │               │                │
   ▼               ▼                ▼
┌──────┐    ┌────────────┐    ┌──────────┐
│Tools │    │ Resources  │    │ Prompts  │
│      │    │            │    │          │
│ LLM  │    │ App/Client │    │  User    │
│quyết │    │  quyết     │    │  quyết   │
│định  │    │  định      │    │  định    │
└──────┘    └────────────┘    └──────────┘
```

| Primitive | Ai control? | Giống cái gì? | Có side effect? | Ví dụ |
|-----------|-------------|---------------|-----------------|-------|
| **Tools** | Model (LLM) | POST endpoint | Có | `add_todo`, `delete_todo` |
| **Resources** | Application (Client) | GET endpoint | Không | `todo://summary` |
| **Prompts** | User (Human) | Slash command | Không | `/daily_summary` |

### Tools — LLM-controlled

LLM tự quyết định khi nào gọi tool dựa trên context và user message.

| Tool | Params | Returns |
|------|--------|---------|
| `add_todo` | `title: str` | Confirmation + id |
| `list_todos` | `show_completed: bool = False` | Formatted list |
| `complete_todo` | `todo_id: int` | Confirmation |
| `delete_todo` | `todo_id: int` | Confirmation |

**Tại sao type hints và docstrings quan trọng?**

FastMCP tự sinh JSON Schema từ Python code:

```
Python                              →    JSON Schema (inputSchema)
──────────────────────────────      →    ────────────────────────────
title: str                          →    {"type": "string"}
show_completed: bool = False        →    {"type": "boolean", "default": false}
                                         (không nằm trong "required")
docstring: "Add a new todo item"    →    {"description": "Add a new todo item"}
```

LLM đọc `description` + `inputSchema` để quyết định gọi tool nào với arguments gì.

### Resources — Application-controlled

Resources cung cấp **read-only data** để client app inject vào LLM context. LLM **không tự gọi** resources.

| URI | Loại | Mô tả |
|-----|------|--------|
| `todo://summary` | Static | Stats: total, done, pending |
| `todo://item/{todo_id}` | Template (dynamic) | Chi tiết 1 todo |

**Static vs Template:**

```
todo://summary           ← URI cố định, luôn trả cùng loại data
todo://item/{todo_id}    ← {todo_id} được thay bằng giá trị thực
todo://item/1            ← ví dụ: lấy todo #1
todo://item/42           ← ví dụ: lấy todo #42
```

### Prompts — User-controlled

Prompts là template conversation mà **user chủ động chọn** (qua menu "+" trong Claude Desktop hoặc slash command).

| Prompt | Params | Mục đích |
|--------|--------|----------|
| `daily_summary` | không | Phân tích todo list, gợi ý ưu tiên |
| `add_tasks_from_meeting` | `meeting_notes: str` | Trích action items từ meeting notes |

**Prompt có thể kết hợp với Tools.** Ví dụ `add_tasks_from_meeting`:

```
User chọn prompt, paste meeting notes
    │
    ▼
Prompt inject instruction: "Extract action items... use add_todo tool for each"
    │
    ▼
LLM đọc → gọi add_todo 3 lần → trả text tổng kết
```

---

## Agentic Loop — Chi tiết từng bước

Đây là phần quan trọng nhất của Host — vòng lặp cho phép LLM gọi tools nhiều lần:

```
                    ┌──────────────────────┐
                    │  User gửi message    │
                    └──────────┬───────────┘
                               │
                               ▼
                    ┌──────────────────────┐
                    │  Thêm vào messages[] │
                    └──────────┬───────────┘
                               │
                               ▼
                ┌──────────────────────────────┐
                │  Gửi messages[] + tools      │
                │  → LLM API                   │
                └──────────────┬───────────────┘
                               │
                               ▼
                      ┌────────────────┐
                      │  LLM response  │
                      └───────┬────────┘
                              │
                    ┌─────────┴─────────┐
                    │                   │
              has tool_calls?      text only?
                    │                   │
                    ▼                   ▼
         ┌──────────────────┐  ┌───────────────┐
         │  Với mỗi tool:   │  │ Hiển thị text │
         │                  │  │ cho user      │
         │  MCP Client      │  └───────────────┘
         │  → call_tool()   │
         │  → nhận result   │
         │  → thêm vào      │
         │    messages[]    │
         └────────┬─────────┘
                  │
                  │ ◄── quay lại gửi cho LLM
                  │      (có thể lặp nhiều lần)
                  ▼
    ┌──────────────────────────────┐
    │  Gửi messages[] (có results)│
    │  → LLM API                  │
    └──────────────┬──────────────┘
                   │
                   ▼
              (quay lại kiểm tra:
               tool_calls hay text?)
```

**Ví dụ cụ thể — user nói "thêm 3 tasks: học Kafka, đọc sách, tập gym":**

```
messages[] trước khi gửi LLM:
  [system, user:"thêm 3 tasks..."]

LLM response → tool_calls:
  [add_todo("học Kafka"), add_todo("đọc sách"), add_todo("tập gym")]

Host thực thi 3 tool calls → thêm results vào messages[]:
  [system, user:"...", assistant:{tool_calls}, tool:"Added #1", tool:"Added #2", tool:"Added #3"]

Gửi lại LLM → LLM trả text:
  "Đã thêm 3 tasks vào danh sách!"

Done — hiển thị cho user.
```

---

## MCP Protocol Deep-Dive

### Transport: stdio

```
┌──────────────┐                    ┌──────────────┐
│  Host        │                    │  MCP Server  │
│  (parent     │  stdin ──────────► │  (child      │
│   process)   │  stdout ◄───────── │   process)   │
│              │  stderr ◄───────── │              │ ← logs go here
└──────────────┘                    └──────────────┘
```

- Host spawn server bằng `subprocess`: `uv run src/todo_server/server.py`
- Client gửi JSON-RPC qua **stdin** của server process
- Server trả JSON-RPC qua **stdout**
- Server logs ra **stderr** (không phá JSON-RPC stream)
- **KHÔNG dùng `print()`** trong server — nó viết ra stdout → phá protocol

### JSON-RPC Message Flow

Toàn bộ communication dùng JSON-RPC 2.0:

```
# ── Phase 1: Handshake ──────────────────────────────────────────

Client → Server:  {"jsonrpc":"2.0", "id":1, "method":"initialize",
                    "params":{"protocolVersion":"2025-03-26",
                              "capabilities":{}}}

Server → Client:  {"jsonrpc":"2.0", "id":1,
                    "result":{"protocolVersion":"2025-03-26",
                              "capabilities":{"tools":{},"resources":{},"prompts":{}}}}

Client → Server:  {"jsonrpc":"2.0", "method":"notifications/initialized"}
                   ↑ notification — không có "id", không cần response


# ── Phase 2: Discovery ──────────────────────────────────────────

Client → Server:  {"jsonrpc":"2.0", "id":2, "method":"tools/list"}

Server → Client:  {"jsonrpc":"2.0", "id":2, "result":{"tools":[
                    {"name":"add_todo",
                     "description":"Add a new todo item...",
                     "inputSchema":{
                       "type":"object",
                       "properties":{"title":{"type":"string"}},
                       "required":["title"]
                     }},
                    ...
                   ]}}


# ── Phase 3: Tool Execution ─────────────────────────────────────

Client → Server:  {"jsonrpc":"2.0", "id":3, "method":"tools/call",
                    "params":{"name":"add_todo",
                              "arguments":{"title":"Học Kafka"}}}

Server → Client:  {"jsonrpc":"2.0", "id":3, "result":{
                    "content":[{"type":"text",
                                "text":"Added todo #1: Học Kafka"}]}}
```

### Lifecycle

```
initialize ──► initialized ──► communication ──► shutdown
   │              │                  │               │
   │              │                  │               │
   ▼              ▼                  ▼               ▼
Client gửi    Notification       tools/list       Client đóng
protocol      (không response)   tools/call       stdin →
version +     báo hiệu          resources/read   Server process
capabilities  sẵn sàng          prompts/get      tự kết thúc
```

---

## Database

### Schema

```sql
CREATE TABLE IF NOT EXISTS todos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    completed   BOOLEAN DEFAULT FALSE,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

### TodoDatabase API

Class `TodoDatabase` trong `database.py`. Constructor nhận `db_path` (default: `todo.db` ở project root). Bảng tự tạo khi khởi tạo instance.

| Method | Input | Output | Mô tả |
|--------|-------|--------|--------|
| `add_todo(title)` | `str` | `dict` | Thêm todo, raise `ValueError` nếu title rỗng |
| `list_todos(show_completed)` | `bool` | `list[dict]` | Lấy todos, default chỉ pending |
| `get_todo(todo_id)` | `int` | `dict \| None` | Lấy 1 todo theo id |
| `complete_todo(todo_id)` | `int` | `dict \| None` | Đánh dấu done, None nếu id không tồn tại |
| `delete_todo(todo_id)` | `int` | `bool` | True = xóa thành công |
| `get_stats()` | — | `dict` | `{total, done, pending}` |
| `get_all_todos()` | — | `list[dict]` | Tất cả todos kể cả completed |

Mỗi todo trả về dạng dict:

```python
{
    "id": 1,
    "title": "Học Kafka",
    "completed": False,
    "created_at": "2025-01-15 10:30:00"
}
```

---

## Swap LLM Provider

Đổi 3 biến trong `.env` — **không đổi dòng code nào**:

```bash
# Gemini (Google)
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_API_KEY=AIza...
LLM_MODEL=gemini-2.0-flash

# OpenAI
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini

# Ollama (local, miễn phí)
LLM_BASE_URL=http://localhost:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=qwen2.5:7b

# Groq (free tier, rất nhanh)
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=gsk_...
LLM_MODEL=llama-3.3-70b-versatile

# OpenRouter (100+ models)
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_API_KEY=sk-or-...
LLM_MODEL=anthropic/claude-sonnet-4
```

**Tại sao hoạt động?** Tất cả provider trên đều hỗ trợ **OpenAI-compatible API format** — cùng endpoint structure, cùng request/response schema. `openai` SDK trong code chỉ là HTTP client, không lock vào OpenAI.

> **Lưu ý:** Không phải model nào cũng hỗ trợ **tool calling** tốt. Các model khuyên dùng: GPT-4o, Gemini 2.0 Flash, Claude Sonnet, Llama 3.1+, Qwen 2.5+.

---

## Tests

```bash
# Chạy tất cả tests
uv sync --extra dev
uv run pytest tests/ -v

# Chạy 1 test cụ thể
uv run pytest tests/test_database.py -k "test_add_returns_dict" -v
```

Tests dùng `tmp_path` fixture (pytest built-in) → tạo SQLite DB tạm cho mỗi test, tự cleanup. Không ảnh hưởng `todo.db` thật.

**Test cases (18 total):**

| Group | Tests |
|-------|-------|
| `add_todo` | Tạo thành công, strip whitespace, reject title rỗng, reject whitespace only, id auto-increment |
| `list_todos` | List rỗng, filter pending only, list tất cả |
| `get_todo` | Tìm thấy, không tìm thấy → None |
| `complete_todo` | Complete thành công, id không tồn tại → None, complete 2 lần |
| `delete_todo` | Xóa thành công, id không tồn tại → False |
| `get_stats` | DB rỗng, có data |
| `get_all_todos` | Trả tất cả kể cả completed |

---

## Mở rộng (Ideas)

- Swap SQLite → PostgreSQL
- Thêm Streamable HTTP transport (thay stdio) — server chạy remote
- Implement notifications — server push update khi todo list thay đổi
- Thêm authentication layer
- Deploy lên Docker
- Build web UI làm Host thay vì CLI
