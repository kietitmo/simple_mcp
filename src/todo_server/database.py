"""SQLite database layer for todo management.

Exports TodoDatabase class — all CRUD operations for the todos table.
Independent of MCP: no MCP imports, pure data access.
"""

import os
import sqlite3
from datetime import datetime


# Default DB path: project root / todo.db
DEFAULT_DB_PATH: str = os.path.join(
    os.path.dirname(__file__), "..", "..", "todo.db"
)


class TodoDatabase:
    """SQLite-backed todo storage.

    Mỗi method tự mở và đóng connection qua context manager.
    Row factory = sqlite3.Row → truy cập column theo tên.
    """

    def __init__(self, db_path: str = DEFAULT_DB_PATH) -> None:
        self.db_path: str = db_path
        self._init_table()

    # ── Private helpers ──────────────────────────────────────────

    def _get_connection(self) -> sqlite3.Connection:
        """Tạo connection mới với Row factory."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_table(self) -> None:
        """Tạo bảng todos nếu chưa tồn tại."""
        with self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS todos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    completed BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict:
        """Convert sqlite3.Row → dict với boolean cho completed."""
        return {
            "id": row["id"],
            "title": row["title"],
            "completed": bool(row["completed"]),
            "created_at": row["created_at"],
        }

    # ── CRUD operations ──────────────────────────────────────────

    def add_todo(self, title: str) -> dict:
        """Thêm todo mới, trả về dict của todo vừa tạo.

        Args:
            title: Nội dung todo (không được rỗng).

        Returns:
            Dict chứa id, title, completed, created_at.

        Raises:
            ValueError: Nếu title rỗng hoặc chỉ có whitespace.
        """
        title = title.strip()
        if not title:
            raise ValueError("Title cannot be empty")

        with self._get_connection() as conn:
            cursor = conn.execute(
                "INSERT INTO todos (title) VALUES (?)",
                (title,),
            )
            todo_id: int = cursor.lastrowid  # type: ignore[assignment]

            row = conn.execute(
                "SELECT * FROM todos WHERE id = ?", (todo_id,)
            ).fetchone()
            return self._row_to_dict(row)

    def list_todos(self, show_completed: bool = False) -> list[dict]:
        """Lấy danh sách todos.

        Args:
            show_completed: True = lấy tất cả, False = chỉ pending.

        Returns:
            List of dicts, sorted by created_at ascending.
        """
        with self._get_connection() as conn:
            if show_completed:
                rows = conn.execute(
                    "SELECT * FROM todos ORDER BY created_at ASC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM todos WHERE completed = FALSE ORDER BY created_at ASC"
                ).fetchall()
            return [self._row_to_dict(row) for row in rows]

    def get_todo(self, todo_id: int) -> dict | None:
        """Lấy chi tiết 1 todo theo id.

        Returns:
            Dict nếu tìm thấy, None nếu không.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM todos WHERE id = ?", (todo_id,)
            ).fetchone()
            if row is None:
                return None
            return self._row_to_dict(row)

    def complete_todo(self, todo_id: int) -> dict | None:
        """Đánh dấu todo hoàn thành.

        Returns:
            Dict của todo đã update, None nếu todo_id không tồn tại.
        """
        with self._get_connection() as conn:
            cursor = conn.execute(
                "UPDATE todos SET completed = TRUE WHERE id = ?",
                (todo_id,),
            )
            if cursor.rowcount == 0:
                return None

            row = conn.execute(
                "SELECT * FROM todos WHERE id = ?", (todo_id,)
            ).fetchone()
            return self._row_to_dict(row)

    def delete_todo(self, todo_id: int) -> bool:
        """Xóa todo theo id.

        Returns:
            True nếu xóa thành công, False nếu todo_id không tồn tại.
        """
        with self._get_connection() as conn:
            cursor = conn.execute(
                "DELETE FROM todos WHERE id = ?", (todo_id,)
            )
            return cursor.rowcount > 0

    def get_stats(self) -> dict:
        """Thống kê: total, done, pending.

        Returns:
            Dict với keys: total, done, pending.
        """
        with self._get_connection() as conn:
            total: int = conn.execute(
                "SELECT COUNT(*) FROM todos"
            ).fetchone()[0]
            done: int = conn.execute(
                "SELECT COUNT(*) FROM todos WHERE completed = TRUE"
            ).fetchone()[0]
            return {
                "total": total,
                "done": done,
                "pending": total - done,
            }

    def get_all_todos(self) -> list[dict]:
        """Lấy tất cả todos (cả completed). Dùng cho prompts."""
        return self.list_todos(show_completed=True)
