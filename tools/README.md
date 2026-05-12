# Tools Phase 1

This folder contains the Phase 1 foundation for tool inventory and metadata loading.

## Structure

- `schemas.py`: typed metadata model (`ToolSpec`, `ToolManifest`, enums).
- `registry.py`: manifest loader and in-memory registry.
- `executor.py`: lightweight executor stub with allowlist hook.
- `manifests/*.json`: tool inventory grouped by tool type.
- `validate_manifests.py`: quick integrity and inventory statistics check.

## Execution Contract (Phase 8.1)

Each manifest now supports `execution_defaults`, and each tool can optionally override with an `execution` block.

- `execution_mode`: `sync | async | thread_bridge`
- `concurrency_group`: `query | verify | action | knowledge`
- `timeout_ms`: positive integer timeout
- `retry_policy`: `{ max_retries, backoff_ms, retry_on[] }`
- `idempotent`: boolean

## Executor Policy (Phase 8.3)

`ToolExecutor.execute_many_async(...)` supports batch policy controls:

- `max_parallel`: global parallel ceiling
- `skill_parallel_limits`: per-group ceiling from skill context
- `instance_parallel_limits`: per-group ceiling from instance context
- `cancel_on_fatal`: cancel pending calls when first failure appears
- `partial_success`: when `False`, stop and skip following requests after failure

## Observability (Phase 8.5)

Tool executor emits runtime metrics through `MetricsService` when available:

- call-level: `tool.call.total`, `tool.call.success.count`, `tool.call.failure.count`, `tool.call.timeout.count`, `tool.call.duration_ms`
- batch-level: `tool.batch.total`, `tool.batch.success_tool_calls`, `tool.batch.failed_tool_calls`, `tool.batch.duration_ms`
- events: `tool.call.failed`, `tool.batch.completed`

## Validation

From project root:

```powershell
python -m tools.validate_manifests
```

Or:

```powershell
python tools\validate_manifests.py
```

## Current Inventory Groups

- `game_basic_query_tools.json`
- `unit_info_query_tools.json`
- `static_knowledge_query_tools.json` (`status=partial`, Neo4j-backed static knowledge query tools)
- `primitive_action_tools.json`
- `composite_action_tools.json`
- `verification_tools.json`
