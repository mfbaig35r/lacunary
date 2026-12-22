# 0026. At the impact bound, hold answers for review

- Status: Accepted
- Effective: 0.0.1 (this change)
- Requirements: DEP-03
- Supersedes: the impact-bound paragraph of 0018

## Decision

When tracing what a change affects would exceed `policy.max_impact`, the answers the traversal reached reopen as before, because they are known to be affected. Every other answer still current is held: it stops counting, its question is blocked with the `review_impact` operation, and no new answer to it is accepted. The planner treats held questions as blocked work, so a review with nothing else to do stops with `ONLY_BLOCKED_WORK`: the request for review the specification asks for.

A reviewer resolves a hold with `impact.reviewed` (`Session.review_impact`), which needs administer permission, takes its actor from the session and carries a rationale. It must place every answer held for that cause exactly once: kept answers count again, reopened ones become stale with `IMPACT_BOUND` and a `dependency.changed` is derived for each. If a later snapshot changes a held question, its answer leaves the hold and reopens for that change, so a reviewer can never keep an answer to a question that is no longer the same; a held question that leaves the review scope leaves the hold.

`impact.reviewed` is not in the specification's fact catalog. It is the smallest fact that lets a reviewer answer the request for review before gate C's review surface exists.

## Consequences

Reaching the bound no longer floods the review with stale answers to re-derive; it stops for a person instead. Holds are logical state and are checkpointed.

## Tests

`tests/test_semantics.py::test_impact_beyond_the_bound_blocks_and_requests_review`, `tests/test_semantics.py::test_a_review_must_place_every_held_answer_once`, `tests/test_semantics.py::test_a_review_keeps_or_reopens_each_held_answer`, `tests/test_semantics.py::test_a_later_change_to_a_held_question_reopens_it`
