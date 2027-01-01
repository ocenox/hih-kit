# Example: greenfield-todo

Small Python todo service that shows a complete HIH pass in local mode.

| Artifact | Content |
|---|---|
| `.hih/adl/` | ADR-0001 (replaced by ADR-0003), ADR-0002 "Times are always in UTC internally" (from the lesson), ADR-0003 "Persistence only through TodoRepository" |
| `hih/HIH-sg5g2f/` | "Highlight overdue todos": approved in phase 2, implemented, **falsified** in phase 4 (F-1: comparison with local server time) |
| `.hih/lessons/LL-erb9at.yaml` | Lesson on the falsification; the correction is ADR-0002 |
| `hih/HIH-119ha0/` | Successor with ADR-0002: question from the Coding Agent and answer in the thread, implemented, **confirmed** |
| `src/todo/` | Code with `@hih` annotations (docstring section `HIH:` and canonical lines), level 2 |

```
../../.venv/bin/hih status
../../.venv/bin/hih lint                    # level 2, no findings
../../.venv/bin/hih lint --hih HIH-119ha0   # expected annotations of the confirmed HIH
../../.venv/bin/hih show HIH-sg5g2f --thread
PYTHONPATH=src ../../.venv/bin/pytest -q tests
```
