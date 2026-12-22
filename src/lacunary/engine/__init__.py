"""The coverage engine: pure transitions and read-only queries over a scope's state.

No network, SQL, clocks or implicit randomness. A native engine must satisfy the same contract.
"""

from lacunary.engine.checkpoint import IncompatibleCheckpoint, restore, snapshot
from lacunary.engine.policy import DEFAULT_POLICY, Policy
from lacunary.engine.queries import (
    explain,
    inventory,
    latest_delivery,
    next_action,
    objective_coverage,
    rank,
    status,
    summarize,
)
from lacunary.engine.ranking import Ranker, WeightedRanker
from lacunary.engine.state import ReviewState
from lacunary.engine.transitions import Applied, apply_batch
from lacunary.engine.views import filter_gaps, restrict, run_view

__all__ = [
    "DEFAULT_POLICY",
    "Applied",
    "IncompatibleCheckpoint",
    "Policy",
    "Ranker",
    "ReviewState",
    "WeightedRanker",
    "apply_batch",
    "explain",
    "filter_gaps",
    "inventory",
    "latest_delivery",
    "next_action",
    "objective_coverage",
    "rank",
    "restore",
    "restrict",
    "run_view",
    "snapshot",
    "status",
    "summarize",
]
