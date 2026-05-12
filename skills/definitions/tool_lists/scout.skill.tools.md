---
skill_name: scout
version: 0.1.0
description: Static tool allowlist for scout flow.
allowlist: ["botai_read_start_location", "botai_read_enemy_start_locations", "botai_read_expansion_locations_list", "botai_is_visible", "botai_in_map_bounds", "botai_in_pathing_grid", "legacy_combat_read_enemy_threat_snapshot", "legacy_combat_select_combat_units", "units_filter_idle", "units_select_closest_n", "unit_read_position", "unit_read_visibility_state", "unit_cmd_move", "unit_cmd_patrol", "unit_cmd_stop"]
optional_tools: ["botai_get_terrain_height", "botai_get_terrain_z_height", "botai_check_alert"]
denied_tools: []
notes: Scouting should prioritize low-cost observation actions over combat engagement.
---

# Scout Skill (Tool List)

Scout skill keeps movement and observation tools together for bounded exploration.
