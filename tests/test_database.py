"""Unit tests cho TodoDatabase.

Mỗi test dùng tmp_path fixture (pytest built-in) → tạo DB tạm,
tự cleanup sau khi test xong. Không ảnh hưởng todo.db thật.
"""

import pytest

from todo_server.database import TodoDatabase


@pytest.fixture()
def db(tmp_path) -> TodoDatabase:
    """Tạo TodoDatabase với file tạm."""
    db_path = str(tmp_path / "test_todo.db")
    return TodoDatabase(db_path=db_path)


# ── add_todo ─────────────────────────────────────────────────────


class TestAddTodo:
    def test_add_returns_dict_with_correct_fields(self, db: TodoDatabase) -> None:
        todo = db.add_todo("Learn MCP")

        assert todo["id"] == 1
        assert todo["title"] == "Learn MCP"
        assert todo["completed"] is False
        assert "created_at" in todo

    def test_add_strips_whitespace(self, db: TodoDatabase) -> None:
        todo = db.add_todo("  Learn MCP  ")
        assert todo["title"] == "Learn MCP"

    def test_add_empty_title_raises(self, db: TodoDatabase) -> None:
        with pytest.raises(ValueError, match="Title cannot be empty"):
            db.add_todo("")

    def test_add_whitespace_only_raises(self, db: TodoDatabase) -> None:
        with pytest.raises(ValueError, match="Title cannot be empty"):
            db.add_todo("   ")

    def test_add_multiple_increments_id(self, db: TodoDatabase) -> None:
        t1 = db.add_todo("Task 1")
        t2 = db.add_todo("Task 2")
        assert t2["id"] == t1["id"] + 1


# ── list_todos ───────────────────────────────────────────────────


class TestListTodos:
    def test_empty_list(self, db: TodoDatabase) -> None:
        assert db.list_todos() == []

    def test_list_pending_only(self, db: TodoDatabase) -> None:
        db.add_todo("Task 1")
        db.add_todo("Task 2")
        db.complete_todo(1)

        # Default: chỉ lấy pending
        pending = db.list_todos(show_completed=False)
        assert len(pending) == 1
        assert pending[0]["title"] == "Task 2"

    def test_list_all_including_completed(self, db: TodoDatabase) -> None:
        db.add_todo("Task 1")
        db.add_todo("Task 2")
        db.complete_todo(1)

        all_todos = db.list_todos(show_completed=True)
        assert len(all_todos) == 2


# ── get_todo ─────────────────────────────────────────────────────


class TestGetTodo:
    def test_get_existing(self, db: TodoDatabase) -> None:
        db.add_todo("Learn MCP")
        todo = db.get_todo(1)

        assert todo is not None
        assert todo["title"] == "Learn MCP"

    def test_get_nonexistent_returns_none(self, db: TodoDatabase) -> None:
        assert db.get_todo(999) is None


# ── complete_todo ────────────────────────────────────────────────


class TestCompleteTodo:
    def test_complete_existing(self, db: TodoDatabase) -> None:
        db.add_todo("Learn MCP")
        result = db.complete_todo(1)

        assert result is not None
        assert result["completed"] is True

    def test_complete_nonexistent_returns_none(self, db: TodoDatabase) -> None:
        assert db.complete_todo(999) is None

    def test_complete_already_completed(self, db: TodoDatabase) -> None:
        """Complete 1 todo 2 lần → vẫn ok, không lỗi."""
        db.add_todo("Learn MCP")
        db.complete_todo(1)
        result = db.complete_todo(1)

        assert result is not None
        assert result["completed"] is True


# ── delete_todo ──────────────────────────────────────────────────


class TestDeleteTodo:
    def test_delete_existing(self, db: TodoDatabase) -> None:
        db.add_todo("Learn MCP")
        assert db.delete_todo(1) is True
        # Verify đã xóa
        assert db.get_todo(1) is None

    def test_delete_nonexistent_returns_false(self, db: TodoDatabase) -> None:
        assert db.delete_todo(999) is False


# ── get_stats ────────────────────────────────────────────────────


class TestGetStats:
    def test_stats_empty(self, db: TodoDatabase) -> None:
        stats = db.get_stats()
        assert stats == {"total": 0, "done": 0, "pending": 0}

    def test_stats_with_data(self, db: TodoDatabase) -> None:
        db.add_todo("Task 1")
        db.add_todo("Task 2")
        db.add_todo("Task 3")
        db.complete_todo(1)

        stats = db.get_stats()
        assert stats == {"total": 3, "done": 1, "pending": 2}


# ── get_all_todos ────────────────────────────────────────────────


class TestGetAllTodos:
    def test_returns_all_including_completed(self, db: TodoDatabase) -> None:
        db.add_todo("Task 1")
        db.add_todo("Task 2")
        db.complete_todo(1)

        all_todos = db.get_all_todos()
        assert len(all_todos) == 2
