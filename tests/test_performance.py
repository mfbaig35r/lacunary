"""Measurement and the changes it led to (PER-01, PER-02, PER-03, test T31)."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from lacunary import bench
from lacunary.application import Ledger
from lacunary.application import ledger as ledger_module
from lacunary.domain.phases import Phases, phase
from lacunary.engine import rank
from lacunary.engine.checkpoint import ENGINE, snapshot
from lacunary.stores import Checkpoint, SqliteStore
from lacunary.stores.sqlite import StreamWriter
from tests.test_ledger import SCOPE, _load

TINY = replace(bench.PROFILES["tiny"], operations=10)


def test_phases_are_exclusive_and_free_when_idle() -> None:
    recorder = Phases()
    with phase("commit"):  # no recorder active: nothing measured, nothing raised
        pass
    with recorder.recording(), phase("commit"):
        time.sleep(0.01)
        with phase("serialization"):
            time.sleep(0.1)
    seconds = recorder.snapshot()
    assert seconds["serialization"] >= 0.1
    # Counted twice, commit would hold at least 0.11 s; the margin absorbs a busy machine.
    assert 0.01 <= seconds["commit"] < 0.08


@settings(max_examples=60, deadline=None)
@given(st.integers(0, 6), st.integers(1, 12))
def test_a_limited_ranking_is_a_prefix_of_the_full_one(cut: int, limit: int) -> None:
    profile = replace(bench.PROFILES["tiny"], units=80, questions=30, units_per_document=8)
    ledger = Ledger(SqliteStore(":memory:"))
    facts = bench._Facts()
    ledger.submit(bench.SCOPE, "p", [facts.publish(bench.manifest(profile))])
    for i in range(cut):
        refs = [f"u{j}" for j in range(i * 9, i * 9 + 9)]
        ledger.submit(bench.SCOPE, f"d{i}", [facts.delivery(refs)])
    state = ledger.state(bench.SCOPE)
    full, limited = rank(state), rank(state, limit=limit)
    assert limited.actionable == full.actionable[:limit]
    assert limited.blocked == full.blocked


def test_a_wrong_but_well_formed_checkpoint_fails_verification(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "review.db")
    ledger = Ledger(store)
    _load(ledger)
    earlier = ledger.state(SCOPE, as_of=4)
    head = store.head(SCOPE)
    store.save_checkpoint(  # as an operator could: an older state filed under the head
        SCOPE,
        Checkpoint(head.head, ENGINE, head.digest, snapshot(replace(earlier), ledger.policy)),
        "2026-12-22T00:00:00+00:00",
    )
    result = Ledger(store).verify(SCOPE)
    assert result.level == "failed"
    assert any("checkpoint at" in p for p in result.problems)
    store.close()


def test_the_harness_reports_every_scenario_with_its_method() -> None:
    result = bench.run(TINY, date="2026-12-22")
    assert set(result["results"]) == set(bench.SCENARIOS)
    assert result["environment"]["durability"]["synchronous"] == "FULL"
    assert result["profile"]["seed"] == bench.PROFILES["tiny"].seed
    observed = result["results"]["observe_20"]
    assert set(observed) == {"disabled", "observe", "controlled"}
    assert observed["observe"]["operations"] == TINY.operations * TINY.repetitions
    assert len(observed["observe"]["samples_ms"]) == observed["observe"]["operations"]
    assert observed["disabled"]["phases_ms_per_operation"]["commit"] == 0
    replay = result["results"]["replay"]
    assert replay["checkpoint_restore"]["loaded"].startswith("checkpoint")
    assert replay["full_replay"]["peak_rss_bytes"] > 0 and result["bytes_per_unit"] > 0
    with pytest.raises(ValueError, match="five measured repetitions"):
        bench.run(replace(TINY, repetitions=3))


@pytest.fixture(scope="module")
def baseline() -> dict[str, Any]:
    return bench.run(TINY, scenarios=["controlled_100"])


def test_t31_slow_storage_is_attributed_to_commit(
    baseline: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = StreamWriter.save_command

    def slow(self: StreamWriter, *args: Any) -> None:
        time.sleep(0.004)  # a slow disk under the write
        real(self, *args)

    monkeypatch.setattr(StreamWriter, "save_command", slow)
    [finding] = bench.compare(baseline, bench.run(TINY, scenarios=["controlled_100"]))
    assert finding["phase"] == "commit" and finding["added_ms_per_operation"] > 3


def test_t31_a_heavy_projection_is_attributed_to_projection(
    baseline: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = vars(ledger_module)["apply_batch"]

    def heavy(*args: Any, **kwargs: Any) -> Any:
        deadline = time.perf_counter() + 0.004
        while time.perf_counter() < deadline:  # CPU-bound, not sleeping
            pass
        return real(*args, **kwargs)

    monkeypatch.setattr(ledger_module, "apply_batch", heavy)
    [finding] = bench.compare(baseline, bench.run(TINY, scenarios=["controlled_100"]))
    assert finding["phase"] == "projection" and finding["added_ms_per_operation"] > 3


def test_the_benchmark_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from lacunary.cli import main

    first, second = tmp_path / "first.json", tmp_path / "second.json"
    args = ["benchmark", "--profile", "tiny", "--scenario", "burst"]
    assert main([*args, "--out", str(first)]) == 0
    assert main([*args, "--out", str(second), "--baseline", str(first)]) == 0
    compared = json.loads(second.read_text())["compared_with"]["findings"]
    assert [f["scenario"] for f in compared] == ["burst"]
    capsys.readouterr()
    assert main([*args, "--repetitions", "2"]) == 2
    assert "five measured repetitions" in json.loads(capsys.readouterr().out)["error"]


def test_a_store_holding_the_earlier_full_projection_still_verifies(tmp_path: Path) -> None:
    import sqlite3

    from lacunary.application import projection
    from lacunary.domain.codec import canonical

    store = SqliteStore(tmp_path / "review.db")
    ledger = Ledger(store)
    _load(ledger)
    full = canonical(projection(ledger.state(SCOPE))).decode()
    store.close()
    with sqlite3.connect(tmp_path / "review.db") as raw:  # as the previous release wrote it
        raw.execute("UPDATE streams SET projection = ?", (full,))
    store = SqliteStore(tmp_path / "review.db")
    assert Ledger(store).verify(SCOPE).level == "local"
    with sqlite3.connect(tmp_path / "review.db") as raw:
        raw.execute("UPDATE streams SET projection = replace(projection, '\"next\":', '\"nxt\":')")
    assert Ledger(store).verify(SCOPE).level == "failed"
    store.close()
