---
id: ADR-0003
title: Persistence only through TodoRepository
status: accepted
date: '2026-09-20'
scope: [backend, persistence]
supersedes: [ADR-0001]
deciders: [arch.anton]
---

# ADR-0003: Persistence only through TodoRepository

## Context

Tests and a later switch to SQLite need a replaceable storage (replaces ADR-0001).

## Decision

Services access todos only through the interface `TodoRepository`. Only the respective repository implementation
knows file formats.

## Consequences

`TodoService` gets the repository in the constructor. No `open()` and no `json` outside `repository.py`.
