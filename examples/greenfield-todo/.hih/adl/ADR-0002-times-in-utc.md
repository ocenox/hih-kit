---
id: ADR-0002
title: Times are always in UTC internally
status: accepted
date: '2026-10-09'
scope: [backend, time]
origin: LL-erb9at
deciders: [arch.anton, petra.po]
---

# ADR-0002: Times are always in UTC internally

## Context

HIH-sg5g2f was falsified: due dates were compared with the local server time (lesson LL-erb9at).

## Decision

Internally, points in time are kept as `datetime` with `tzinfo=UTC` and are created only through
`todo.clock.utc_now()`. Conversion to the user's time zone happens only in the presentation.

## Consequences

No `datetime.now()` without a time zone in the code. HIHs with date or time logic name ADR-0002 in `applied_decisions`.
