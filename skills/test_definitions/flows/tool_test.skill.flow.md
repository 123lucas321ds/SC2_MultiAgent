---
skill_name: tool_test
version: 0.1.0
description: Tool testing skill for validating ReadTools and KnowledgeTools call stability.
task_types: ["tool_test", "tool_diagnostics"]
recommended_steps: ["load_test_profile_and_scope", "run_direct_read_tool_cases", "run_chained_read_tool_cases", "run_knowledge_tool_cases", "summarize_results_and_failures"]
validation_rules: ["read_tools_responses_are_structured", "chain_cases_complete_without_crash", "knowledge_tools_are_reported_or_skipped_with_reason"]
termination_conditions: ["all_cases_executed", "fatal_runtime_error_detected"]
output_schema: {"type":"object","required":["summary","results"]}
---

# Tool Test Skill (Flow)

This flow is intended for deterministic tool diagnostics in simulation/real-game harnesses.
