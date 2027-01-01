"""Schema validation against hih-spec (JSON Schema draft 2020-12)."""

from __future__ import annotations

from functools import cache

from jsonschema import Draft202012Validator

from . import spec


@cache
def validator(schema_name: str) -> Draft202012Validator:
    return Draft202012Validator(spec.schemas()[schema_name], registry=spec.registry())


def errors(schema_name: str, doc) -> list[str]:
    """Human-readable violations, empty if valid."""
    found = sorted(validator(schema_name).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in found]


def is_valid(schema_name: str, doc) -> bool:
    return validator(schema_name).is_valid(doc)


def validate(schema_name: str, doc) -> list[str]:
    return errors(schema_name, doc)
