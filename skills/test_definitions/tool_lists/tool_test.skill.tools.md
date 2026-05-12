---
skill_name: tool_test
version: 0.1.0
description: Allowlist for deterministic tool testing (ReadTools + KnowledgeTools only).
allowlist: ["botai_read_time", "botai_read_time_formatted", "botai_read_step_time", "botai_read_start_location", "botai_read_enemy_start_locations", "botai_read_owned_expansions", "botai_get_available_abilities", "legacy_worker_read_worker_pool", "legacy_building_read_structure_status", "legacy_producer_read_queue_state", "knowledge_query_unit_profile", "knowledge_query_unit_counters", "knowledge_query_unit_core_fields", "knowledge_search_unit_knowledge"]
optional_tools: []
denied_tools: ["unit_cmd_move", "unit_cmd_attack", "botai_build", "botai_train"]
notes: Identity test agent. Scope is read and knowledge diagnostics only; no action tools.
---

# Tool Test Skill (Tool List)

This allowlist keeps test runs deterministic and safe.
