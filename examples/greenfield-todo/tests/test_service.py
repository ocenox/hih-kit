from datetime import UTC, datetime, timedelta, timezone

from todo.repository import JsonFileTodoRepository
from todo.service import TodoService


def test_due_today_in_berlin_is_not_overdue(tmp_path):
    service = TodoService(JsonFileTodoRepository(tmp_path / "todos.json"))
    berlin = timezone(timedelta(hours=2))
    service.add("Tax", due=datetime.now(berlin) + timedelta(hours=1))
    service.add("Old", due=datetime(2020, 1, 1, tzinfo=UTC))
    assert [t.title for t in service.list_overdue()] == ["Old"]


def test_completed_is_never_overdue(tmp_path):
    service = TodoService(JsonFileTodoRepository(tmp_path / "todos.json"))
    todo = service.add("Old", due=datetime(2020, 1, 1, tzinfo=UTC))
    service.complete(todo.id)
    assert service.list_overdue() == []
