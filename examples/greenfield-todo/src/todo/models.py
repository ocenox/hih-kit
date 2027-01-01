"""Data model of the todos.

HIH:
    intent: Domain objects of the todo service, without reference to storage or presentation.
    domain: Tasks/Todo
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass
class Todo:
    """A todo.

    HIH:
        intent: A task of a user with an optional due date.
        invariant: A completed todo always has completed_at.
    """

    id: str
    title: str
    due: datetime | None = None
    completed_at: datetime | None = None

    @property
    def done(self) -> bool:
        """@hih intent: A todo counts as completed as soon as completed_at is set."""
        return self.completed_at is not None
