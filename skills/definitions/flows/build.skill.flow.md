---
skill_name: build
version: 0.1.0
description: Build-task proposal flow: generate reference build commands and pre-validate only.
task_types: ["expand", "construct_structure", "tech_progression"]
recommended_steps: ["query_resource_and_prerequisite_state", "query_worker_and_placement_candidates", "generate_reference_build_commands", "run_pre_validation_checks", "emit_build_proposal_summary"]
validation_rules: ["resource_is_sufficient", "placement_is_valid", "worker_assignment_is_valid", "no_known_slot_or_position_conflict", "proposal_contains_no_direct_execution"]
termination_conditions: ["reference_build_plan_ready_for_arbitration", "blocked_with_sufficient_evidence", "max_react_rounds_reached", "max_tool_calls_reached"]
output_schema: {"type":"object","required":["task_id","proposed_actions","actions_taken","validation_results","final_status","summary"]}
---

# Build Skill (Flow)

This skill only prepares build proposals and pre-validation evidence.

It does not execute commands and does not perform post-execution verification.
Execution and complex verification are handled by arbitration/execution/verification stages.
