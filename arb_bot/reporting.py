"""Reporting: counts/classification over pipeline decisions (human + JSON)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from .domain.enums import DecisionState
from .domain.models import OpportunityDecision, PipelineRunSummary


def count_by_state(decisions: Iterable[OpportunityDecision]) -> dict[str, int]:
    return dict(sorted(Counter(d.state.value for d in decisions).items()))


def provenance_counts(decisions: Iterable[OpportunityDecision]) -> dict[str, int]:
    return dict(sorted(Counter(d.provenance.value for d in decisions).items()))


def render_human(summary: PipelineRunSummary) -> str:
    lines = [
        f"run: {summary.run_label}",
        f"config_digest: {summary.config_digest}",
        f"execution_mode: {summary.execution_mode} (no signing/broadcast path exists)",
        "decision counts:",
    ]
    for state in DecisionState:
        count = summary.counts_by_state.get(state.value, 0)
        lines.append(f"  {state.value:26} {count}")
    kinds = {
        venue.kind.value
        for d in summary.decisions
        if d.candidate is not None
        for venue in (d.candidate.route.buy_venue, d.candidate.route.sell_venue)
    }
    if kinds:
        lines.append("venue kinds: " + ", ".join(sorted(kinds)))
    if "v3_spot_approx" in kinds:
        lines.append(
            "WARNING: v3_spot_approx venues are near-tick approximations; "
            "quotes and sizing inherit approximation error "
            "(exact live sizing requires on-chain QuoterV2)."
        )
    if summary.simulation_counts:
        lines.append("simulation outcomes (fixture/anvil labelled; not realized profit):")
        for status, count in sorted(summary.simulation_counts.items()):
            lines.append(f"  SIM:{status:15} {count}")
    lines.append(f"total decisions: {len(summary.decisions)}")
    lines.append(
        "note: fixture/mock labels are simulation only — never live profit, "
        "never successful execution evidence."
    )
    return "\n".join(lines)


def summary_json(summary: PipelineRunSummary) -> dict:
    """Machine-readable summary with counts recomputed from decisions."""
    data = summary.to_dict()
    recomputed = count_by_state(summary.decisions)
    if recomputed != summary.counts_by_state:
        raise ValueError(f"counts mismatch: stored={summary.counts_by_state} recomputed={recomputed}")
    data["provenance_summary"] = provenance_counts(summary.decisions)
    data["simulation_counts"] = dict(summary.simulation_counts)
    return data


__all__ = ["count_by_state", "provenance_counts", "render_human", "summary_json"]
