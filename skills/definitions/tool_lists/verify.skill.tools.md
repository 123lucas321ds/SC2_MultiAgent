---
skill_name: verify
version: 0.1.0
description: Static tool allowlist for verify flow.
allowlist: ["unit_read_order_state", "unit_read_position", "unit_read_visibility_state", "unit_check_target_in_range", "legacy_worker_verify_worker_order", "legacy_worker_track_build_travel_state", "legacy_building_verify_structure_started", "legacy_building_detect_orphaned_construction", "legacy_producer_collect_blockers", "legacy_combat_verify_combat_orders", "botai_read_worker_en_route_to_build", "botai_read_structures_without_construction_scvs", "verify_scv_build_order_phase", "verify_scv_route_vs_constructing"]
optional_tools: ["botai_read_step_time", "botai_check_alert"]
denied_tools: []
notes: This skill should never issue action tools; it is verification-only.
---

# Verify Skill (Tool List)

Verify skill only exposes observation and diagnosis tools.
