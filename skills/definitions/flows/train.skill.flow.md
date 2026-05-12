---
skill_name: train
version: 0.1.0
description: Training flow for unit production and queue control.
task_types: ["train_unit", "balance_army_composition", "macro_production"]
recommended_steps: ["query_supply_resource_and_producer_state", "build_candidate_training_plan", "check_prerequisites_and_pending_queue", "issue_training_commands", "verify_training_acceptance", "emit_structured_summary"]
validation_rules: ["resource_and_supply_are_sufficient", "producer_is_ready_or_idle", "training_plan_respects_priority_constraints"]
termination_conditions: ["required_training_commands_accepted", "blocked_with_sufficient_evidence", "max_react_rounds_reached", "max_tool_calls_reached"]
output_schema: {"type":"object","required":["task_id","plan_candidates","actions_taken","verification","final_status"]}
---

# Train Skill (Flow)

Train skill generates and executes production actions for macro tasks.
