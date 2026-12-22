# 0019. Owner-default authorization, authorized subsets and signed cursors

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (this change)
- Requirements: SEC-02, MET-05, GAP-04, GAP-05

## Decision

Authorization is a port. The default `OwnerAuthorizer` denies everything to any principal except the store's owner unless a grant names the action (read, record, issue work, export, administer). A session's principal defaults to the store's owner and comes only from host code. Every session operation checks permission again, so a revocation takes effect on the next call.

A principal may be denied documents. Reads are then computed over a restricted copy of the state: those documents' units leave every population, and so does any question that requires one of them, is blocked by one, or is about a family containing one. Totals are recalculated for that subset, the last-change summary is withheld, and reports label the view. A restricted state is never persisted.

Views are current, as-of (any committed position) and run-only (questions answered in that run, with inherited answers listed separately). Reports state the view before any number: historical, authorized subset, or provisional (incomplete inventory, degraded capture, unresolved calls, conflicts).

Gap pages filter by category, subject, objective, status, minimum weight, actor of the last answer and reopen position. Cursors are HMAC-signed with a per-store secret and bound to the query, the authorization view, the policy revision, the snapshot, the position and the ranker; any change makes the cursor stale. Pages default to 20 and cap at 100. Rankers score gaps without touching weights and expose each contribution, their version, scale and tie-break.

## Consequences

The embedded default is safe for a single owner and closed to everyone else; multi-user deployments must supply grants. Counting how many documents are hidden would itself reveal information, so views say only that a subset applies.

## Tests

`tests/test_views.py::test_unknown_principals_are_denied_by_default`, `tests/test_views.py::test_hidden_documents_restrict_every_derived_number`, `tests/test_views.py::test_cursors_page_a_stable_list_and_go_stale`, `tests/test_views.py::test_run_only_coverage_separates_inherited_answers`
