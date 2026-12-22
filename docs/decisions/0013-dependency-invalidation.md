# 0013. Three ways an answer reopens, each with a reason path

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (this change)
- Requirements: DEP-01, DEP-02, MOD-03, INV-01

## Decision

On each snapshot change a current answer reopens when (1) its question's definition changed, including its required unit versions; (2) its subject is a declared family and a member was revised, added, removed, supplied or withdrawn, unless a reviewed dependency rule for that document leaves the question out; or (3) it relied on an answer that reopened, left scope or was superseded, followed transitively. A family change with no rule reopens every answer about the family: the reach is unknown, so the engine is conservative. Every reopening keeps codes and a step-by-step path. An upstream answer must be current and belong to another question when cited, which keeps the graph acyclic.

Each assessment stores typed edges to its units, deliveries, objective, subject, family members as document@revision, missing family members and upstream answers. A reverse index maps each answer to the answers that relied on it.

## Rationale

A host that has reviewed an amendment's reach can say so precisely, either by naming new unit versions in the affected questions or with a rule. A host that has not gets a safe default instead of silent credit.

## Consequences

Families are opt-in. Without declared families only definition changes and upstream links reopen answers, which is the worked case's behavior. Policy versions are not yet edges because the engine has no policy input. Rules apply to the snapshot transition that publishes them; they are not carried forward.

## Tests

`tests/test_dependencies.py::test_t10_reviewed_rule_reopens_only_the_named_answer_and_its_descendants`, `tests/test_dependencies.py::test_t10_without_a_rule_the_whole_family_is_reassessed`, `tests/test_dependencies.py::test_superseding_an_answer_reopens_what_relied_on_it`, `tests/test_dependencies.py::test_upstream_must_be_a_current_answer_to_another_question`
