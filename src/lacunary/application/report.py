"""The local review report: JSON-ready data and its Markdown rendering (UI-01, MET-04).

Every number is an exact pair from the committed ledger. Percentages are derived for display only
and are withheld when the denominator is empty or no inventory has been published.
"""

from __future__ import annotations

from typing import Any

from lacunary.application.ledger import Verification
from lacunary.domain import (
    Completeness,
    Coverage,
    Gap,
    Inventory,
    ParseState,
    Ratio,
    Status,
    Transition,
)
from lacunary.domain.codec import encode_scope
from lacunary.engine import (
    DEFAULT_POLICY,
    Policy,
    ReviewState,
    explain,
    next_action,
    objective_coverage,
    rank,
    summarize,
)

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


METRICS_REVISION = "metrics/1"
REPORT_VERSION = "report/1"


def build_report(
    state: ReviewState,
    verification: Verification,
    *,
    gap_limit: int = 20,
    policy: Policy = DEFAULT_POLICY,
    generated_at: str | None = None,
    as_of: int | None = None,
    actor: str | None = None,
    own_run: str | None = None,
) -> dict[str, Any]:
    """`actor` narrows the answer listings to one actor; coverage always counts every actor.
    `own_run` is the reporting session's run, which is not flagged as incomplete."""
    summary = summarize(state)
    ranked = rank(state)
    action = next_action(state)
    stock = summary.inventory
    withheld = _withheld(stock)
    limitations = [
        "Delivery is measured at the model boundary only.",
        "Local verification detects accidental corruption, not deliberate rewriting of the file.",
    ]
    if stock is None:
        limitations.insert(0, "No inventory has been published: activity only, no percentages.")
    else:
        limitations[:0] = _inventory_limitations(stock)
    if state.open_calls:
        limitations.append(
            f"{len(state.open_calls)} controlled calls have no recorded outcome. Reconcile them "
            "before relying on this report."
        )
    if state.degraded:
        limitations.insert(
            0,
            f"Capture is degraded: {len(state.degraded)} unreconciled markers. Activity went "
            "unrecorded, so coverage may be understated until they are reconciled.",
        )
    if summary.unmapped_spans:
        limitations.append(
            f"{summary.unmapped_spans} observed byte ranges matched no canonical unit and are "
            "not counted."
        )
    if summary.unbound_refs:
        limitations.append(
            f"{summary.unbound_refs} references were observed before any inventory and are "
            "excluded from coverage."
        )
    other_runs = sorted(r for r in state.open_runs if r != own_run)
    if other_runs:
        limitations.append(
            f"{len(other_runs)} other runs have no end marker: they are still running or "
            "stopped without closing, and their work may be incomplete."
        )
    counts = {str(s): 0 for s in Status}
    for status in summary.statuses.values():
        counts[str(status)] += 1

    def shown(assessment_id: str) -> bool:
        return actor is None or state.assessments[assessment_id].actor == actor

    return {
        "scope": None if summary.scope is None else encode_scope(summary.scope),
        "snapshot": summary.snapshot,
        "seq": summary.seq,
        "method": METHOD,
        "labels": _labels(state, stock, as_of),
        "basis": {
            "policy": policy.revision,
            "metrics": METRICS_REVISION,
            "boundary": policy.boundary,
            "actors": "all actors" if actor is None else f"answers by {actor}",
            "ranker": "default",
            "order": "highest risk weight first, then most required units undelivered, then ID",
            "generated_at": generated_at,
            "blocked": counts[str(Status.BLOCKED)],
            "stale": counts[str(Status.STALE)],
        },
        "last_plan": None
        if state.last_plan is None
        else {
            "started_seq": state.last_plan.started_seq,
            "recorded_seq": state.last_plan.seq,
            "policy": state.last_plan.policy,
            "gaps": list(state.last_plan.gaps),
            "steps": state.last_plan.steps,
            "stop_reason": state.last_plan.stop_reason,
        },
        "coverage": {
            name: _coverage(getattr(summary, name), withheld)
            for name in ("retrieved", "selected", "delivered", "analyzed", "questions")
        },
        "statuses": counts,
        "current": [
            {
                "question": key,
                "assessment": assessment_id,
                "cites": [c.unit for c in state.assessments[assessment_id].evidence],
                "actor": state.assessments[assessment_id].actor,
                "role": state.assessments[assessment_id].role,
                "adverse": state.assessments[assessment_id].adverse,
            }
            for key, assessment_id in sorted(summary.current.items())
            if shown(assessment_id)
        ],
        "stale": [_gap(g) for g in ranked.actionable if g.status is Status.STALE],
        "blocked": [_gap(g) for g in ranked.blocked],
        "next_action": _gap(action.gap) if action.gap else None,
        "stop_reason": action.stop_reason,
        "gaps": [_gap(g) for g in ranked.actionable[:gap_limit]],
        "activity": summary.activity,
        "unbound_refs": summary.unbound_refs,
        "inventory": None if stock is None else _inventory(stock),
        "last_change": _transition(summary.transition),
        "objectives": [
            {
                "objective": o.objective,
                "units": list(o.units),
                "coverage": {
                    name: _coverage(getattr(o, name), withheld)
                    for name in ("retrieved", "selected", "delivered", "analyzed", "questions")
                },
                "mapping": o.mapping,
                "mapping_complete": o.mapping_complete,
            }
            for o in objective_coverage(state).values()
        ],
        "adverse_open_remediation": list(summary.adverse),
        "denominator": _denominator(state, stock),
        "exclusions": {
            "documents": 0 if stock is None else len(stock.excluded),
            "inapplicable_questions": 0 if stock is None else len(stock.inapplicable),
            "references_before_inventory": summary.unbound_refs,
            "unmapped_byte_ranges": summary.unmapped_spans,
            "outside_this_view": "withheld" if state.restricted else "none",
        },
        "issues": {
            "adverse_findings": len(summary.adverse),
            "conflicting_answers": len(state.conflicts),
            "stale": counts[str(Status.STALE)],
            "blocked": counts[str(Status.BLOCKED)],
            "open_degradations": len(state.degraded),
            "unresolved_calls": len(state.open_calls),
            "unconfirmed_deliveries": len(state.claimed),
            "held_for_impact_review": len(state.held),
            "incomplete_runs": len(other_runs),
        },
        "cost": {
            "calls": {k: v for k, v in summary.activity.items() if k.startswith("calls_")},
            "spend": "not recorded: the ledger counts calls; hosts report spend",
        },
        "capture": {
            "open_degradations": [
                {"event": eid, "reason": d.reason, "missing": list(d.missing), "seq": d.seq}
                for eid, d in state.degraded.items()
            ],
        },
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
        f"Policy {report['basis']['policy']}, {report['basis']['metrics']}, delivery at the "
        f"{report['basis']['boundary']} boundary, {report['basis']['actors']}"
        + (
            f", generated {report['basis']['generated_at']}."
            if report["basis"]["generated_at"]
            else "."
        ),
        "",
        *([f"**View: {'; '.join(report['labels'])}.**", ""] if report["labels"] else []),
        *_inventory_line(report["inventory"]),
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
    change = report["last_change"]
    if change and change["from_snapshot"]:
        lines += ["", f"## Changes from {change['from_snapshot']} to {change['to_snapshot']}", ""]
        for label in ("revised", "added", "removed"):
            if change[f"documents_{label}"]:
                lines.append(f"- Documents {label}: {', '.join(change[f'documents_{label}'])}")
        lines.append(
            f"- Units {change['units_before']} to {change['units_after']}, questions "
            f"{change['questions_before']} to {change['questions_after']}"
        )
        reopened = ", ".join(change["reopened"]) or "none"
        lines.append(f"- Answers reopened: {reopened}")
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
            + (f" ({a['role']} {a['actor']})" if a["actor"] else "")
            + (", issue found, remediation open" if a["adverse"] else "")
            for a in report["current"]
        ]
    if len(report["objectives"]) > 1:
        lines += ["", "## By objective", "", "| Objective | Delivered | Questions | Mapping |"]
        lines.append("| --- | --- | --- | --- |")
        for o in report["objectives"]:
            lines.append(
                f"| {o['objective']} | {_cell(o['coverage']['delivered']['count'])} | "
                f"{_cell(o['coverage']['questions']['count'])} | "
                f"{'complete' if o['mapping_complete'] else 'incomplete'} |"
            )
    plan = report["last_plan"]
    if plan:
        lines += [
            "",
            f"Last planning loop: {plan['steps']} steps from sequence {plan['started_seq']} "
            f"({', '.join(plan['gaps']) or 'no gaps'}), stopped: {plan['stop_reason']}.",
        ]
    if report["capture"]["open_degradations"]:
        lines += ["", "## Capture problems awaiting reconciliation", ""]
        lines += [
            f"- {d['event']} at sequence {d['seq']}: {d['reason']}"
            for d in report["capture"]["open_degradations"]
        ]
    if report["unresolved_calls"]:
        lines += ["", "## Unresolved calls", ""]
        lines += [
            f"- {c['call_id']}: {c['operation']} {c['target']} started at sequence {c['seq']}, "
            "outcome unknown"
            for c in report["unresolved_calls"]
        ]
    denominator = report["denominator"]
    issues = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in report["issues"].items() if n)
    excluded = report["exclusions"]
    calls = report["cost"]["calls"]
    lines += [
        "",
        "## Denominator, exclusions and issues",
        "",
        f"- Denominator: {denominator['health']}"
        + (f" ({'; '.join(denominator['reasons'])})" if denominator["reasons"] else ""),
        f"- Excluded: {excluded['documents']} documents, {excluded['inapplicable_questions']} "
        f"inapplicable questions, {excluded['references_before_inventory']} references before "
        f"any inventory, {excluded['unmapped_byte_ranges']} unmapped byte ranges; material "
        f"outside this view: {excluded['outside_this_view']}",
        f"- Issues: {issues or 'none'}",
        f"- Calls: {calls.get('calls_started', 0)} started, {calls.get('calls_ended', 0)} ended; "
        f"spend {report['cost']['spend']}",
        f"- Order: {report['basis']['order']} ({report['basis']['ranker']})",
    ]
    for evaluation in report.get("evaluations", []):
        result = evaluation["result"]
        lines += ["", "## Offline evaluation", "", evaluation["label"], ""]
        lines.append(
            f"Catch rate {result['catch_rate']['pair'][0]}/{result['catch_rate']['pair'][1]}, "
            f"precision {result['precision']['pair'][0]}/{result['precision']['pair'][1]}, "
            f"{result['sample']['abstentions']} abstentions."
        )
    lines += ["", "## Limitations", ""]
    lines += [f"- {item}" for item in report["limitations"]]
    lines += ["", "## Method", "", report["method"], "", f"_{report['notice']}_", ""]
    return "\n".join(lines)


def _inventory_line(inventory: dict[str, Any] | None) -> list[str]:
    if inventory is None:
        return []
    docs = inventory["supplied_documents"]
    missing = len(inventory["expected_missing"])
    return [
        f"Inventory {inventory['completeness']}: {docs['total']} supplied documents "
        f"({docs['parsed']} parsed, {docs['partial']} partial, {docs['unparsed']} unreadable, "
        f"{docs['excluded']} excluded); {missing} expected but missing.",
        "",
    ]


def _labels(state: ReviewState, stock: Inventory | None, as_of: int | None) -> list[str]:
    """What kind of view this is, stated before any number (MET-05)."""
    labels = []
    if as_of is not None:
        labels.append(f"historical view as of sequence {as_of}")
    if state.restricted:
        labels.append("authorized subset: material outside this view is excluded")
    if stock is not None and stock.completeness is not Completeness.COMPLETE:
        labels.append(f"provisional: inventory enumeration is {stock.completeness}")
    if state.stale_inventory is not None:
        labels.append(
            f"stale inventory: the last refresh failed ({state.stale_inventory.reason}); "
            "showing the previous snapshot"
        )
    if state.degraded:
        labels.append("provisional: capture is degraded")
    if state.open_calls:
        labels.append("provisional: controlled calls without outcome")
    if state.conflicts:
        labels.append("provisional: conflicting answers await adjudication")
    if state.held:
        labels.append(
            f"provisional: {_plural(len(state.held), 'answer is', 'answers are')} held for "
            "impact review"
        )
    return labels


def _denominator(state: ReviewState, stock: Inventory | None) -> dict[str, Any]:
    """Whether the denominator can be trusted, and why not when it cannot."""
    reasons = []
    if stock is None:
        reasons.append("no inventory published")
    else:
        if stock.completeness is not Completeness.COMPLETE:
            reasons.append(f"enumeration is {stock.completeness}")
        if stock.expected_missing:
            missing = len(stock.expected_missing)
            reasons.append(f"{_plural(missing, 'expected document', 'expected documents')} missing")
        unread = stock.documents.get("unparsed", 0) + stock.documents.get("partial", 0)
        if unread:
            reasons.append(f"{_plural(unread, 'document', 'documents')} unreadable or partly read")
        if stock.excluded_weight_unknown:
            unknown = stock.excluded_weight_unknown
            reasons.append(f"{_plural(unknown, 'exclusion', 'exclusions')} of unknown weight")
    if state.stale_inventory is not None:
        reasons.append("the last inventory refresh failed")
    health = "none" if stock is None else "healthy" if not reasons else "qualified"
    return {"health": health, "reasons": reasons}


def attach_evaluation(report: dict[str, Any], scorecard: dict[str, Any]) -> dict[str, Any]:
    """Add an offline evaluation result to a report, labeled as such. Refused unless it names
    its labeled benchmark set, sample size, scoring revision and date: an unlabeled matter has
    no catch rate (UI-01, VAL-03)."""
    required = ("corpus", "corpus_revision", "sample", "scoring_revision", "date")
    missing = [k for k in required if not scorecard.get(k)]
    if missing:
        raise ValueError(f"an evaluation result needs {', '.join(missing)} to be shown")
    sample = scorecard["sample"]
    entry = {
        "label": (
            f"Labeled benchmark {scorecard['corpus']} revision {scorecard['corpus_revision']}, "
            f"{sample['positives']} planted issues and {sample['negatives']} controls, scored "
            f"{scorecard['date']} with {scorecard['scoring_revision']}. Not a catch rate for "
            "this matter."
        ),
        "result": scorecard,
    }
    return {**report, "evaluations": [*report.get("evaluations", []), entry]}


def _withheld(stock: Inventory | None) -> str | None:
    """Why global percentages cannot be shown, if they cannot (INV-02)."""
    if stock is None:
        return "no inventory published"
    if stock.completeness is not Completeness.COMPLETE:
        return f"inventory enumeration is {stock.completeness}"
    return None


def _inventory_limitations(stock: Inventory) -> list[str]:
    notes = []
    if stock.completeness is not Completeness.COMPLETE:
        notes.append(
            f"Inventory enumeration is {stock.completeness}: pairs count known items only and "
            "no percentage is given."
        )
    for candidate in stock.unenumerated:
        notes.append(f"Not enumerated: {candidate}.")
    unreadable = stock.documents.get(str(ParseState.UNPARSED), 0)
    if unreadable:
        notes.append(
            f"{_plural(unreadable, 'supplied document is', 'supplied documents are')} "
            "unreadable and contribute no units."
        )
    for doc, regions in stock.partial_regions.items():
        notes.append(f"{doc} is partially parsed; unmapped: {', '.join(regions) or 'unknown'}.")
    for x in stock.excluded:
        weight = "unknown weight" if x.weight is None else f"weight {x.weight}"
        expiry = f", expires {x.expires}" if x.expires else ""
        notes.append(
            f"{x.document} is excluded from review: {x.reason} ({x.actor}, {x.decided_at}, "
            f"{weight}{expiry})."
        )
    if stock.expected_missing:
        missing = ", ".join(e.id for e in stock.expected_missing)
        notes.append(f"Expected but not supplied: {missing}.")
    if stock.undecided:
        notes.append(f"Applicability undecided, so blocked: {', '.join(stock.undecided)}.")
    if stock.inapplicable:
        notes.append(
            f"Ruled inapplicable and outside the denominator: {', '.join(stock.inapplicable)}."
        )
    return notes


def _transition(change: Transition | None) -> dict[str, Any] | None:
    if change is None:
        return None
    return {
        "from_snapshot": change.from_snapshot,
        "to_snapshot": change.to_snapshot,
        "seq": change.seq,
        "documents_revised": list(change.documents_revised),
        "documents_added": list(change.documents_added),
        "documents_removed": list(change.documents_removed),
        "units_before": change.units_before,
        "units_after": change.units_after,
        "questions_before": change.questions_before,
        "questions_after": change.questions_after,
        "reopened": list(change.reopened),
    }


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _inventory(stock: Inventory) -> dict[str, Any]:
    return {
        "completeness": str(stock.completeness),
        "watermark": stock.watermark,
        "supplied_documents": {
            **stock.documents,
            "excluded": len(stock.excluded),
            "total": sum(stock.documents.values()) + len(stock.excluded),
        },
        "partial_regions": {k: list(v) for k, v in stock.partial_regions.items()},
        "excluded": [
            {
                "document": x.document,
                "reason": x.reason,
                "actor": x.actor,
                "decided_at": x.decided_at,
                "expires": x.expires,
                "weight": x.weight,
            }
            for x in stock.excluded
        ],
        "excluded_weight": {
            "known": stock.excluded_weight,
            "unknown_count": stock.excluded_weight_unknown,
        },
        "expected_missing": [
            {"id": e.id, "description": e.description} for e in stock.expected_missing
        ],
        "inapplicable_questions": dict(stock.inapplicable),
        "undecided_questions": list(stock.undecided),
        "unenumerated": list(stock.unenumerated),
    }


def _coverage(coverage: Coverage, withheld: str | None) -> dict[str, Any]:
    return {"count": _ratio(coverage.count, withheld), "weight": _ratio(coverage.weight, withheld)}


def _ratio(ratio: Ratio, withheld: str | None) -> dict[str, Any]:
    percent = None if withheld else ratio.percent()
    reason = withheld
    if withheld is None and percent is None:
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
        "urgency": gap.urgency,
        "estimated_work": gap.estimated_work,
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
