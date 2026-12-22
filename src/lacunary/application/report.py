"""The local review report: JSON-ready data and its Markdown rendering (UI-01, MET-04).

Every number is an exact pair from the committed ledger. Percentages are derived for display only
and are withheld when the denominator is empty or no inventory has been published.
"""

from __future__ import annotations

from typing import Any

from lacunary.application.ledger import Verification
from lacunary.domain import Coverage, Gap, Ratio, Status
from lacunary.domain.codec import encode_scope
from lacunary.engine import ReviewState, explain, next_action, rank, summarize

NOTICE = (
    "Lacunary reports review coverage from recorded evidence. It does not give legal opinions, "
    "certify that any conclusion is correct or sign off a matter."
)
METHOD = (
    "Counts and weights are exact integer pairs over the active snapshot's eligible members. "
    "Percentages round half up to one decimal. Delivery counts only complete units acknowledged "
    "at the model boundary in a single request. A question counts only with a current, "
    "qualifying answer citing every required unit."
)


def build_report(
    state: ReviewState, verification: Verification, *, gap_limit: int = 20
) -> dict[str, Any]:
    summary = summarize(state)
    ranked = rank(state)
    action = next_action(state)
    bound = summary.snapshot is not None
    limitations = [
        "Delivery is measured at the model boundary only.",
        "Local verification detects accidental corruption, not deliberate rewriting of the file.",
    ]
    if not bound:
        limitations.insert(0, "No inventory has been published: activity only, no percentages.")
    if state.open_calls:
        limitations.append(
            f"{len(state.open_calls)} controlled calls have no recorded outcome. Reconcile them "
            "before relying on this report."
        )
    if summary.unbound_refs:
        limitations.append(
            f"{summary.unbound_refs} references were observed before any inventory and are "
            "excluded from coverage."
        )
    counts = {str(s): 0 for s in Status}
    for status in summary.statuses.values():
        counts[str(status)] += 1
    return {
        "scope": None if summary.scope is None else encode_scope(summary.scope),
        "snapshot": summary.snapshot,
        "seq": summary.seq,
        "method": METHOD,
        "coverage": {
            name: _coverage(getattr(summary, name), bound)
            for name in ("retrieved", "delivered", "analyzed", "questions")
        },
        "statuses": counts,
        "current": [
            {
                "question": key,
                "assessment": assessment_id,
                "cites": [c.unit for c in state.assessments[assessment_id].evidence],
            }
            for key, assessment_id in sorted(summary.current.items())
        ],
        "stale": [_gap(g) for g in ranked.actionable if g.status is Status.STALE],
        "blocked": [_gap(g) for g in ranked.blocked],
        "next_action": _gap(action.gap) if action.gap else None,
        "stop_reason": action.stop_reason,
        "gaps": [_gap(g) for g in ranked.actionable[:gap_limit]],
        "activity": summary.activity,
        "unbound_refs": summary.unbound_refs,
        "unresolved_calls": [
            {
                "call_id": c.call_id,
                "operation": c.operation,
                "target": c.target,
                "snapshot": c.snapshot,
                "seq": c.seq,
            }
            for c in state.open_calls.values()
        ],
        "integrity": {
            "level": verification.level,
            "position": verification.position,
            "problems": list(verification.problems),
        },
        "limitations": limitations,
        "notice": NOTICE,
        "history": {key: _history(state, key) for key in sorted(state.questions)},
    }


def render_markdown(report: dict[str, Any]) -> str:
    scope = report["scope"]
    where = "/".join(scope.values()) if scope else "no scope"
    lines = [
        f"# Review coverage: {where}",
        "",
        f"Snapshot {report['snapshot'] or 'none'} at sequence {report['seq']}. "
        f"Integrity: {report['integrity']['level']} through {report['integrity']['position']}.",
        "",
        "## Coverage",
        "",
        "| Measure | Count | Weight |",
        "| --- | --- | --- |",
    ]
    for name, row in report["coverage"].items():
        lines.append(f"| {name.capitalize()} | {_cell(row['count'])} | {_cell(row['weight'])} |")
    statuses = ", ".join(f"{n} {s}" for s, n in report["statuses"].items() if n)
    lines += ["", f"Questions by status: {statuses or 'none'}.", "", "## Next action", ""]
    if report["next_action"]:
        lines.append(f"**{report['next_action']['question']}**: {report['next_action']['reason']}")
    else:
        lines.append(f"No actionable work ({report['stop_reason']}).")
    if report["stale"]:
        lines += ["", "## Reopened", ""]
        lines += [f"- **{g['question']}**: {g['reason']}" for g in report["stale"]]
    if report["blocked"]:
        lines += ["", "## Blocked", ""]
        lines += [f"- **{g['question']}**: {g['reason']}" for g in report["blocked"]]
    if report["gaps"]:
        lines += ["", "## Open questions in order", ""]
        lines += [
            f"{i}. **{g['question']}** (weight {g['weight']}, {g['status']}): {g['reason']}"
            for i, g in enumerate(report["gaps"], start=1)
        ]
    if report["current"]:
        lines += ["", "## Current answers", ""]
        lines += [
            f"- **{a['question']}**: {a['assessment']} citing {', '.join(a['cites'])}"
            for a in report["current"]
        ]
    if report["unresolved_calls"]:
        lines += ["", "## Unresolved calls", ""]
        lines += [
            f"- {c['call_id']}: {c['operation']} {c['target']} started at sequence {c['seq']}, "
            "outcome unknown"
            for c in report["unresolved_calls"]
        ]
    lines += ["", "## Limitations", ""]
    lines += [f"- {item}" for item in report["limitations"]]
    lines += ["", "## Method", "", report["method"], "", f"_{report['notice']}_", ""]
    return "\n".join(lines)


def _coverage(coverage: Coverage, bound: bool) -> dict[str, Any]:
    return {"count": _ratio(coverage.count, bound), "weight": _ratio(coverage.weight, bound)}


def _ratio(ratio: Ratio, bound: bool) -> dict[str, Any]:
    percent = ratio.percent() if bound else None
    reason = None
    if not bound:
        reason = "no inventory published"
    elif percent is None:
        reason = "empty or zero-weight population"
    return {
        "pair": ratio.as_pair(),
        "percent": None if percent is None else str(percent),
        "unavailable": reason,
    }


def _cell(ratio: dict[str, Any]) -> str:
    numerator, denominator = ratio["pair"]
    shown = f"{ratio['percent']}%" if ratio["percent"] is not None else ratio["unavailable"]
    return f"{numerator}/{denominator} ({shown})"


def _gap(gap: Gap) -> dict[str, Any]:
    return {
        "question": gap.question,
        "status": str(gap.status),
        "weight": gap.weight,
        "operation": str(gap.operation),
        "missing_units": list(gap.missing_units),
        "reusable_units": list(gap.reusable_units),
        "blockers": list(gap.blockers),
        "reason": gap.reason,
    }


def _history(state: ReviewState, key: str) -> list[dict[str, Any]]:
    return [
        {
            "assessment": a.assessment_id,
            "seq": a.seq,
            "snapshot": a.snapshot,
            "cites": [c.unit for c in a.evidence],
        }
        for a in explain(state, key).history
    ]
