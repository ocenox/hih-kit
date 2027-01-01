"""Storage of the todos.

HIH:
    intent: Encapsulates where and in which format todos are stored.
    adr: ADR-0003 Persistence only through TodoRepository
    boundary: Only this module knows file formats; services use only TodoRepository.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Protocol

from .models import Todo


class TodoRepository(Protocol):
    """Interface of the storage.

    @hih intent: Contract between services and storage; services see only these methods.
    @hih adr: ADR-0003
    """

    def all(self) -> list[Todo]:
        """@hih intent: Returns all todos of the user."""
        ...

    def save(self, todo: Todo) -> None:
        """@hih intent: Creates a todo or overwrites the one with the same ID."""
        ...


class JsonFileTodoRepository:
    """Storage as a JSON file.

    @hih intent: Stores todos in one JSON file per user.
    @hih adr: ADR-0003
    """

    def __init__(self, path: Path):
        self._path = path

    def all(self) -> list[Todo]:
        """@hih intent: Reads all todos from the file; a missing file means no todos."""
        if not self._path.exists():
            return []
        rows = json.loads(self._path.read_text(encoding="utf-8"))
        return [_from_row(r) for r in rows]

    def save(self, todo: Todo) -> None:
        """@hih intent: Writes a todo back and replaces an existing entry with the same ID."""
        todos = {t.id: t for t in self.all()}
        todos[todo.id] = todo
        self._path.write_text(json.dumps([_to_row(t) for t in todos.values()]), encoding="utf-8")


def _to_row(todo: Todo) -> dict:
    return {
        "id": todo.id,
        "title": todo.title,
        "due": todo.due.isoformat() if todo.due else None,
        "completed_at": todo.completed_at.isoformat() if todo.completed_at else None,
    }


def _from_row(row: dict) -> Todo:
    parse = datetime.fromisoformat
    return Todo(
        row["id"],
        row["title"],
        parse(row["due"]) if row["due"] else None,
        parse(row["completed_at"]) if row["completed_at"] else None,
    )
