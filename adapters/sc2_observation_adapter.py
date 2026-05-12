from __future__ import annotations


class SC2ObservationAdapter:
    """Placeholder for mapping SC2 observations into internal world-state schema."""

    def adapt(self, raw_observation: dict) -> dict:
        return dict(raw_observation)
