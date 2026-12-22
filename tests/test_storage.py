"""SQLite durability behavior: write-ahead logging, reader isolation, WAL checkpoints (DB-01),
and the gap fields that tell a reviewer how much work is left (GAP-02)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from lacunary.application import Ledger
from lacunary.domain import Provenance, Scope
from lacunary.engine import rank
from lacunary.stores import SqliteStore
from tests.support import EVENTS, decode, state_at

SCOPE = Scope("demo", "synthetic", "portfolio")


def test_file_stores_use_write_ahead_logging(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "review.db")
    assert store.journal_mode() == "wal"
    store.close()


def test_readers_see_only_committed_positions(tmp_path: Path) -> None:
    db = tmp_path / "review.db"
    writer_store, reader = SqliteStore(db), SqliteStore(db)
    with writer_store.write(SCOPE) as writer:
        writer.append(
            [decode(EVENTS[0])], "cmd-1", "2026-12-21T00:00:00+00:00", provenance=Provenance()
        )
        assert reader.head(SCOPE).head == 0  # the open transaction is invisible
    assert reader.head(SCOPE).head == 1
    writer_store.close()
    reader.close()


def test_wal_checkpoint_keeps_the_ledger_intact(tmp_path: Path) -> None:
    db = tmp_path / "review.db"
    store = SqliteStore(db)
    ledger = Ledger(store)
    for event in EVENTS:
        ledger.submit(SCOPE, event["event_id"], [replace(decode(event), seq=0)])
    wal = Path(f"{db}-wal")
    assert wal.stat().st_size > 0
    store.compact()
    assert wal.stat().st_size == 0
    store.close()
    reopened = Ledger(SqliteStore(db))
    assert reopened.verify(SCOPE).level == "local"
    assert reopened.state(SCOPE).head == len(EVENTS) + 1  # and the amendment's dependency.changed


def test_gaps_say_how_urgent_and_how_much_work() -> None:
    after_amendment = {g.id: g for g in (*rank(state_at(7)).actionable, *rank(state_at(7)).blocked)}
    assert (after_amendment["K2"].urgency, after_amendment["K2"].estimated_work) == ("reopened", 2)
    assert (after_amendment["K3"].urgency, after_amendment["K3"].estimated_work) == (
        "blocked",
        None,
    )
    ready = rank(state_at(5)).actionable[0]
    assert (ready.id, ready.urgency, ready.estimated_work) == ("K2", "open", 1)
