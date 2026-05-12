---
skill_name: scout
version: 0.1.0
description: Scouting flow for enemy location discovery and threat snapshot updates.
task_types: ["scout_enemy", "map_information_refresh", "threat_probe"]
recommended_steps: ["query_map_and_visibility_state", "select_scout_unit_candidates", "issue_safe_scout_movement", "observe_enemy_signals", "summarize_new_intel_and_risks"]
validation_rules: ["scout_unit_is_available", "scout_path_is_playable", "orders_are_within_skill_scope"]
termination_conditions: ["target_area_visited_or_observed", "risk_threshold_exceeded", "max_react_rounds_reached", "max_tool_calls_reached"]
output_schema: {"type":"object","required":["task_id","visited_points","enemy_signals","risk_hints","final_status"]}
---

# Scout Skill (Flow)

Scout skill is used for low-risk observation and intelligence refresh tasks.
