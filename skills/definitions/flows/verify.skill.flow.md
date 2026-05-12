---
skill_name: verify
version: 0.1.0
description: Verification flow to confirm action acceptance and classify failures.
task_types: ["verify_execution", "diagnose_command_failure", "post_action_audit"]
recommended_steps: ["collect_expected_action_signatures", "query_current_orders_and_state_changes", "run_verification_tool_checks", "classify_status_and_root_cause", "emit_structured_verification_summary"]
validation_rules: ["verification_window_elapsed", "evidence_is_sufficient_for_status_classification", "failure_root_cause_is_explicit_or_marked_unknown"]
termination_conditions: ["all_actions_classified", "insufficient_evidence_detected_with_recommendation", "max_react_rounds_reached", "max_tool_calls_reached"]
output_schema: {"type":"object","required":["task_id","status_matrix","root_causes","recommendation","final_status"]}
---

# Verify Skill (Flow)

Verify skill is strictly for post-action verification and diagnosis.
