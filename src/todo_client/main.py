"""MCP Todo Client — Host + Client kết nối tới MCP Server.

File này chứa toàn bộ logic:
1. MCP Client: kết nối tới server.py qua stdio, discover tools, gọi tools
2. LLM: gửi messages + tool definitions tới bất kỳ OpenAI-compatible API
3. Host: orchestrate vòng lặp User → LLM → Tool → LLM → Response

Chạy: uv run python src/todo_client/main.py
Config LLM: tạo file .env từ .env.example
"""

import asyncio
import json
import os
import sys

from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openai import OpenAI, APIError

# ── Config ───────────────────────────────────────────────────────
# Load .env file nếu có. Nếu không có, dùng default (Ollama local).

load_dotenv()

LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
LLM_API_KEY: str = os.getenv("LLM_API_KEY", "ollama")
LLM_MODEL: str = os.getenv("LLM_MODEL", "qwen2.5:7b")

# Đường dẫn tới project root — để chạy uv đúng directory
PROJECT_ROOT: str = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..")
)


# ── Helper: Convert MCP tools → OpenAI format ───────────────────
# MCP SDK trả tools dạng riêng. OpenAI API cần format khác.
# Function này "dịch" giữa 2 format.

def mcp_tools_to_openai_format(mcp_tools: list) -> list[dict]:
    """Convert danh sách MCP tools sang OpenAI function calling format.

    MCP tool format:
        {name: "add_todo", description: "...", inputSchema: {type: "object", ...}}

    OpenAI tool format:
        {type: "function", function: {name: "add_todo", description: "...", parameters: {...}}}

    Hai format này chứa cùng thông tin, chỉ khác cấu trúc JSON.
    """
    openai_tools: list[dict] = []
    for tool in mcp_tools:
        openai_tools.append({
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description or "",
                "parameters": tool.inputSchema,
            },
        })
    return openai_tools


# ── Main: Host + Client + Agentic Loop ──────────────────────────

async def main() -> None:
    # ════════════════════════════════════════════════════════════
    # STEP 1: Khởi tạo LLM client
    # ════════════════════════════════════════════════════════════
    # openai.OpenAI() chỉ là HTTP client — không lock vào OpenAI.
    # Đổi base_url để dùng Ollama, Groq, OpenRouter, v.v.
    llm = OpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY)

    print(f"LLM: {LLM_MODEL} @ {LLM_BASE_URL}")

    # ════════════════════════════════════════════════════════════
    # STEP 2: Kết nối MCP Client → MCP Server
    # ════════════════════════════════════════════════════════════
    # StdioServerParameters cho biết cách spawn server process.
    # stdio_client() spawn process, tạo stdin/stdout pipes.
    # ClientSession quản lý JSON-RPC protocol trên pipes đó.
    server_params = StdioServerParameters(
        command="uv",
        args=["--directory", PROJECT_ROOT, "run", "src/todo_server/server.py"],
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:

            # ════════════════════════════════════════════════════
            # STEP 3: MCP Handshake (initialize → initialized)
            # ════════════════════════════════════════════════════
            # Client gửi "initialize" → Server trả capabilities
            # Client gửi "notifications/initialized" → sẵn sàng
            await session.initialize()

            # ════════════════════════════════════════════════════
            # STEP 4: Discover tools (tools/list)
            # ════════════════════════════════════════════════════
            # Client hỏi server: "bạn có tools gì?"
            # Server trả: danh sách tools với name, description, inputSchema
            tools_result = await session.list_tools()
            openai_tools = mcp_tools_to_openai_format(tools_result.tools)

            print(f"MCP Server connected. {len(openai_tools)} tools available:")
            for tool in tools_result.tools:
                print(f"  - {tool.name}: {tool.description}")
            print()
            print("Type 'quit' to exit.")
            print("-" * 50)

            # ════════════════════════════════════════════════════
            # STEP 5: Chat loop
            # ════════════════════════════════════════════════════
            # messages = lịch sử conversation, gửi cho LLM mỗi lượt
            messages: list[dict] = [
                {
                    "role": "system",
                    "content": (
                        "You are a helpful todo assistant. "
                        "Use the available tools to manage the user's todo list. "
                        "Always respond in the same language the user uses."
                    ),
                }
            ]

            while True:
                # Đọc input từ user
                try:
                    user_input = input("\nYou: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print("\nGoodbye!")
                    break

                if not user_input:
                    continue
                if user_input.lower() in ("quit", "exit", "q"):
                    print("Goodbye!")
                    break

                messages.append({"role": "user", "content": user_input})

                # ════════════════════════════════════════════════
                # STEP 6: Gửi messages + tools cho LLM
                # ════════════════════════════════════════════════
                # LLM nhận: conversation history + danh sách tools available
                # LLM trả về: text response HOẶC tool_calls (hoặc cả hai)
                try:
                    response = llm.chat.completions.create(
                        model=LLM_MODEL,
                        messages=messages,
                        tools=openai_tools,
                    )
                except APIError as e:
                    # Lỗi từ LLM API (rate limit, auth, server error...)
                    # Xóa message vừa append để user có thể thử lại
                    messages.pop()
                    print(f"\n[LLM Error: {e.message}]")
                    continue

                assistant_message = response.choices[0].message

                # ════════════════════════════════════════════════
                # STEP 7: Agentic loop — xử lý tool calls
                # ════════════════════════════════════════════════
                # Nếu LLM muốn gọi tool → thực thi → gửi kết quả lại
                # Lặp cho tới khi LLM trả text thuần (không còn tool_calls)
                #
                # Ví dụ: user nói "thêm 3 tasks" → LLM có thể gọi
                # add_todo 3 lần trước khi trả text cuối cùng.
                while assistant_message.tool_calls:
                    # Thêm message của LLM (chứa tool_calls) vào history
                    messages.append(_message_to_dict(assistant_message))

                    # Thực thi từng tool call
                    for tool_call in assistant_message.tool_calls:
                        tool_name: str = tool_call.function.name
                        tool_args: dict = json.loads(tool_call.function.arguments)

                        print(f"  [Tool: {tool_name}({tool_args})]")

                        # Gọi MCP Server qua Client session
                        result = await session.call_tool(tool_name, tool_args)
                        tool_result_text: str = result.content[0].text

                        print(f"  [Result: {tool_result_text}]")

                        # Thêm tool result vào history
                        # tool_call_id để LLM biết result này ứng với call nào
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": tool_result_text,
                        })

                    # Gửi tool results lại cho LLM để nó tiếp tục
                    try:
                        response = llm.chat.completions.create(
                            model=LLM_MODEL,
                            messages=messages,
                            tools=openai_tools,
                        )
                    except APIError as e:
                        print(f"\n[LLM Error: {e.message}]")
                        break
                    assistant_message = response.choices[0].message

                # ════════════════════════════════════════════════
                # STEP 8: Hiển thị text response cuối cùng
                # ════════════════════════════════════════════════
                final_text: str = assistant_message.content or "(no response)"
                messages.append({"role": "assistant", "content": final_text})
                print(f"\nAssistant: {final_text}")


def _message_to_dict(message) -> dict:
    """Convert OpenAI ChatCompletionMessage → dict cho messages list.

    Cần vì message object có tool_calls dạng object, nhưng
    messages list cần dạng dict để serialize.
    """
    msg: dict = {"role": "assistant", "content": message.content}
    if message.tool_calls:
        msg["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in message.tool_calls
        ]
    return msg


# ── Entry point ──────────────────────────────────────────────────

if __name__ == "__main__":
    asyncio.run(main())
