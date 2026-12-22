"""Check the synthetic projection case. This is a fixture verifier, not a production event reader."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator

BASE = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads((BASE / path).read_text(encoding="utf-8"))


schema = read("contracts/projection.schema.json")
Draft202012Validator.check_schema(schema)
validator = Draft202012Validator(schema)


class Invalid(ValueError):
    pass


def require(condition, code):
    if not condition:
        raise Invalid(code)


def ratio(weights, members):
    eligible = set(weights).intersection(members)
    return {
        "count": [len(eligible), len(weights)],
        "weight": [sum(weights[x] for x in eligible), sum(weights.values())],
    }


def replay(events):
    """Rebuild every prefix from normalized, already authorized inputs."""
    seen, versions, deliveries, answers = {}, {}, {}, {}
    retrieved, full, stale = set(), set(), set()
    results = []
    active = None
    scope = None
    for event in events:
        require(validator.is_valid(event), "SCHEMA")
        if scope is None:
            scope = event["scope"]
        require(scope == event["scope"], "WRONG_SCOPE")
        eid = event["event_id"]
        if eid in seen:
            require(seen[eid] == event, "EVENT_ID_CONFLICT")
            continue
        require(event["seq"] == len(seen) + 1, "SEQUENCE")
        seen[eid] = event
        kind, payload = event["event_type"], event["payload"]
        if kind == "manifest.published":
            active = event["snapshot"]
            documents = {d["id"]: d for d in payload["documents"]}
            units = {u["ref"]: u["weight"] for u in payload["units"]}
            questions = {q["id"]: q for q in payload["questions"]}
            require(len(units) == len(payload["units"]), "DUPLICATE_UNIT")
            require(len(questions) == len(payload["questions"]), "DUPLICATE_QUESTION")
            require(len(documents) == len(payload["documents"]), "DUPLICATE_DOCUMENT")
            for u in payload["units"]:
                ref = u["ref"]
                identity = (u["doc"], u["rev"])
                require(versions.setdefault(ref, identity) == identity, "REUSED_UNIT")
                doc = documents.get(u["doc"])
                require(doc and doc["rev"] == u["rev"] and doc["state"] == "parsed", "BAD_REVISION")
            for q in questions.values():
                require(set(q["requires"]).issubset(units), "UNKNOWN_UNIT")
                require(set(q["blocked_by"]).issubset(documents), "UNKNOWN_DOCUMENT")
            for k, (prior, _) in list(answers.items()):
                current = questions.get(k)
                if not current or any(
                    prior[f] != current[f]
                    for f in ("requires", "objective", "subject", "blocked_by")
                ):
                    del answers[k]
                    if current:
                        stale.add(k)
            stale.intersection_update(questions)
        else:
            require(event["snapshot"] == active, "STALE_SNAPSHOT")
            if kind == "retrieval.recorded":
                require(set(payload["refs"]).issubset(units), "UNKNOWN_UNIT")
                retrieved.update(payload["refs"])
            elif kind == "delivery.recorded":
                confirmed, partial = set(payload["full"]), set(payload["partial"])
                require(not confirmed.intersection(partial), "AMBIGUOUS_SPANS")
                require((confirmed | partial).issubset(units), "UNKNOWN_UNIT")
                full.update(confirmed)
                deliveries[eid] = confirmed
            elif kind == "assessment.recorded":
                k = payload["question"]
                require(k in questions, "UNKNOWN_QUESTION")
                q = questions[k]
                require(not q["blocked_by"], "BLOCKED")
                evidence = payload["evidence"]
                require({e["unit"] for e in evidence} == set(q["requires"]), "INVALID_EVIDENCE")
                for ref in evidence:
                    require(
                        ref["unit"] in deliveries.get(ref["delivery"], set()), "INVALID_EVIDENCE"
                    )
                answers[k] = (q, payload["assessment_id"])
                stale.discard(k)
        analyzed = {ref for q, _ in answers.values() for ref in q["requires"]}
        weights = {k: q["weight"] for k, q in questions.items()}
        blocked = {k: q["blocked_by"] for k, q in questions.items() if q["blocked_by"]}
        todo = set(questions) - set(answers) - set(blocked)
        order = sorted(
            todo, key=lambda k: (-weights[k], -len(set(questions[k]["requires"]) - full), k)
        )
        results.append(
            dict(
                seq=event["seq"],
                snapshot=active,
                retrieved=ratio(units, retrieved),
                delivered=ratio(units, full),
                analyzed=ratio(units, analyzed),
                questions=ratio(weights, answers),
                current={k: a for k, (_, a) in answers.items()},
                stale=sorted(stale),
                actionable=order,
                blocked=blocked,
                next=order[0] if order else None,
            )
        )
    return results


def main():
    events = read("fixtures/amendment.json")
    expected = read("fixtures/expected.json")
    cases = read("fixtures/invalid.json")
    for end in range(1, len(events) + 1):
        prefix = events[:end]
        require(replay(prefix) == expected[:end], f"Wrong projection at prefix {end}")
        require(replay(prefix + [prefix[-1]]) == expected[:end], f"Retry changed prefix {end}")
    for case in cases:
        try:
            replay(events[: case["prefix"]] + [case["mutated_event"]])
        except Invalid as exc:
            require(
                str(exc) == case["error"],
                f"{case['name']} returned {exc} instead of {case['error']}",
            )
        else:
            raise Invalid(f"Invalid input accepted: {case['name']}")
    print(f"PASS: {len(events)} prefixes, {len(events)} exact retries, {len(cases)} invalid cases.")


if __name__ == "__main__":
    main()
