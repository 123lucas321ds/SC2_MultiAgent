from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from state.control_lease_store import ControlLeaseStore
from state.decision_journal import MainAgentDecisionJournal
from state.event_bus import Event, EventBus
from state.reservation_store import ReservationStore
from state.snapshot import Snapshot
from state.task_board import TaskBoard
from state.world_state_store import WorldStateStore


@dataclass
class InstanceStateHub:
    """
    Instance-level state aggregation layer.

    P2 goal:
    - Keep runtime wiring centralized so `GameInstance` does not manually juggle
      independent state stores.
    """

    instance_id: str
    task_board: TaskBoard = field(default_factory=TaskBoard)
    reservation_store: ReservationStore = field(default_factory=ReservationStore)
    event_bus: EventBus = field(default_factory=EventBus)
    world_state_store: WorldStateStore = field(default_factory=WorldStateStore)
    control_lease_store: ControlLeaseStore = field(default_factory=ControlLeaseStore)
    main_agent_decision_journal: MainAgentDecisionJournal = field(default_factory=MainAgentDecisionJournal)

    def publish(self, event_type: str, payload: Mapping[str, Any]) -> None:
        self.event_bus.publish(Event(event_type=event_type, payload=dict(payload)))

    def record_snapshot(self, cycle: int, payload: Mapping[str, Any]) -> Snapshot:
        snapshot = Snapshot(instance_id=self.instance_id, cycle=cycle, payload=dict(payload))
        self.world_state_store.put(snapshot)
        self.publish(
            event_type="snapshot.updated",
            payload={"instance_id": self.instance_id, "cycle": cycle},
        )
        return snapshot

    def latest_snapshot(self) -> Snapshot | None:
        return self.world_state_store.get_latest(self.instance_id)
