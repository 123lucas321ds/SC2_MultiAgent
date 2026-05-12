---
skill_name: build
version: 0.1.0
description: Static tool allowlist for build proposal flow (proposal + pre-validation only).
allowlist: ["botai_can_afford", "botai_find_placement", "botai_select_build_worker", "botai_can_place_single", "botai_read_tech_requirement_progress", "botai_read_already_pending", "legacy_building_read_structure_status", "legacy_building_find_placement_candidate", "legacy_worker_select_idle_worker"]
optional_tools: []
denied_tools: ["legacy_building_reserve_position", "legacy_building_issue_build_structure", "legacy_worker_assign_build_task", "botai_build", "unit_cmd_build", "legacy_building_verify_structure_started", "botai_read_worker_en_route_to_build", "verify_scv_route_vs_constructing", "botai_expand_now", "legacy_building_detect_orphaned_construction", "legacy_worker_track_build_travel_state"]
notes: Build skill is proposal-only. Execution and post-verification must run in arbitration/execution/verification stages.
---

# Build Skill (Tool List)

This allowlist is intentionally narrowed to proposal and pre-check tools.
