---
id: ADR-0001
title: Todos as a JSON file, access directly in the service
status: superseded
date: '2026-09-02'
scope: [backend, persistence]
superseded_by: ADR-0003
deciders: [arch.anton]
---

# ADR-0001: Todos as a JSON file, access directly in the service

## Context

One file per user is enough for the first prototype.

## Decision

`TodoService` reads and writes `todos.json` itself.

## Consequences

Quick to build, but service and storage format are coupled. Replaced by ADR-0003.
