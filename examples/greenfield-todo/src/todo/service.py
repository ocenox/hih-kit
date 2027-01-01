"""Application logic of the todos.

HIH:
    intent: Use cases around todos: create, complete, determine overdue ones.
    adr: ADR-0003 Persistence only through TodoRepository
"""

import uuid
from datetime import datetime

from .clock import as_utc, utc_now
from .models import Todo
from .repository import TodoRepository


class TodoService:
    """Use cases for todos.

    HIH:
        intent: The only entry point for changes to todos; knows the storage only through TodoRepository.
        boundary: No file access and no json in the service.
    """

    def __init__(self, repository: TodoRepository):
        self._repository = repository

    def add(self, title: str, due: datetime | None = None) -> Todo:
        """Creates a todo.

        HIH:
            intent: Creates an open todo; the due date is normalized to UTC on creation.
            adr: ADR-0002
        """
        todo = Todo(uuid.uuid4().hex[:8], title, as_utc(due) if due else None)
        self._repository.save(todo)
        return todo

    def complete(self, todo_id: str) -> Todo:
        """Completes a todo.

        HIH:
            intent: Marks a todo as completed and records the time.
            invariant: A completed todo always has completed_at.
        """
        todo = next(t for t in self._repository.all() if t.id == todo_id)
        todo.completed_at = utc_now()
        self._repository.save(todo)
        return todo

    def list_overdue(self) -> list[Todo]:
        """Overdue todos.

        HIH:
            intent: Returns open todos whose due date in UTC is before the current time;
                a todo that is due exactly now is not overdue yet.
            adr: ADR-0002 Times are always in UTC internally
            adr: ADR-0003
            invariant: Completed todos are never overdue
            hih: HIH-119ha0 Determine overdue todos in UTC
        """
        now = utc_now()
        return [t for t in self._repository.all() if not t.done and t.due is not None and as_utc(t.due) < now]
