# 0007. Observe and controlled capture

- Status: Accepted
- Effective: 0.0.1 (88fff86)
- Requirements: DEC-02, TXN-02, CAT-01

## Decision

Observe mode never changes host behavior: capture problems are counted in `Review.health` and passed to `on_health`. Controlled mode records a durable `call.started` intent before dispatch and commits the call's observations with its `call.ended` marker atomically. No session, or an intent that cannot be recorded, stops the call before it runs. A host error or cancellation ends the call with that status. A crash after dispatch leaves an unresolved intent that reports flag and `Session.reconcile` closes; nothing is redispatched automatically.

## Consequences

Controlled mode costs two local commits per call, made synchronously on the caller's thread or event loop. To be measured in the first gate B benchmark.

## Tests

`tests/test_controlled.py`
