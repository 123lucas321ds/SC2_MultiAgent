---
skill_name: train
version: 0.1.0
description: Static tool allowlist for train flow.
allowlist: ["botai_can_afford", "botai_can_feed", "botai_read_already_pending", "botai_get_available_abilities", "legacy_producer_read_queue_state", "legacy_producer_read_production_slots", "legacy_producer_check_prerequisites", "legacy_producer_enqueue_training", "botai_train", "unit_cmd_train", "legacy_producer_estimate_queue_eta", "legacy_producer_collect_blockers"]
optional_tools: ["legacy_producer_cancel_training", "legacy_worker_rebalance_workers", "botai_distribute_workers"]
denied_tools: []
notes: Keep this allowlist compact to reduce context and avoid irrelevant actions.
---

# Train Skill (Tool List)

Train skill focuses on production queue and train-command related tools only.
