"""Paged staging, export packages, capabilities, executors, validators and plugins (INV-04, CAT-03,
EXT-02, EXT-04, test T16)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import lacunary as ly
from lacunary.adapters.interchange import project
from lacunary.application import (
    InventoryPage,
    PackageIncomplete,
    PluginInfo,
    Plugins,
    PluginTimeout,
    StagingError,
    UntrustedPlugin,
    read_package,
    replay_package,
    trusted_names,
)
from lacunary.domain import ErrorCode, Rejected
from lacunary.engine import summarize
from lacunary.providers import LocalExport
from tests.test_sdk import S1, SCOPE, counter_ids
from tests.test_spans import EXPORT


@pytest.fixture
def export(tmp_path: Path) -> LocalExport:
    path = tmp_path / "export.json"
    path.write_text(json.dumps(EXPORT))
    return LocalExport.load(path)


@pytest.fixture
def review() -> Iterator[ly.Review]:
    handle = ly.configure("sqlite:///:memory:", ids=counter_ids())
    yield handle
    handle.close()


def test_paged_refresh_publishes_the_whole_inventory_atomically(
    review: ly.Review, export: LocalExport
) -> None:
    with review.session(SCOPE, actor="a") as run:
        run.refresh(export, "S1", page_size=1)
        state = review.ledger.state(SCOPE)
    assert state.snapshot == "S1"
    assert state.manifest == export.manifest()


class Broken:
    """Wraps a provider and damages one page."""

    def __init__(self, inner: LocalExport, damage: Any, page: int = 2) -> None:
        self.inner, self.damage, self.page = inner, damage, page

    def describe(self) -> Any:
        return self.inner.describe()

    def list_page(self, watermark: str, cursor: str | None, limit: int) -> InventoryPage:
        page = self.inner.list_page(watermark, cursor, limit)
        return self.damage(page) if page.number == self.page else page


@pytest.mark.parametrize(
    ("damage", "page", "problem"),
    [
        (lambda p: replace(p, number=3), 2, "expected page 2"),
        (lambda p: replace(p, cursor="9"), 2, "does not continue"),
        (lambda p: replace(p, watermark="other"), 2, "watermark changed"),
        (lambda p: replace(p, policy_digest="x"), 2, "policy digest changed"),
        (lambda p: replace(p, units=p.units[:1]), 1, "counts"),
        (lambda p: replace(p, documents=(replace(p.documents[0], rev="z"),)), 1, "not enumerated"),
    ],
)
def test_a_damaged_page_abandons_the_refresh_and_keeps_the_old_snapshot(
    review: ly.Review, export: LocalExport, damage: Any, page: int, problem: str
) -> None:
    with review.session(SCOPE, actor="a") as run:
        run.publish(export.manifest(), "S0")
        with pytest.raises(StagingError, match=problem):
            run.refresh(Broken(export, damage, page), "S1", page_size=1)
        state = review.ledger.state(SCOPE)
        report = run.report()
    assert state.snapshot == "S0"  # nothing was inferred deleted or replaced
    assert state.stale_inventory is not None
    assert report["labels"][0].startswith("stale inventory: the last refresh failed")


def test_a_successful_refresh_clears_the_freshness_warning(
    review: ly.Review, export: LocalExport
) -> None:
    with review.session(SCOPE, actor="a") as run:
        run.publish(export.manifest(), "S0")
        with pytest.raises(StagingError):
            run.refresh(Broken(export, lambda p: replace(p, number=7)), "S1", page_size=1)
        run.refresh(export, "S1", page_size=1)
    assert review.ledger.state(SCOPE).stale_inventory is None


def _worked_case(review: ly.Review) -> None:
    from tests.test_sdk import S2

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        run.record_retrieval(["U1", "U2", "U3a"])
        run.record_delivery(["U1", "U2"], ["U3a"])
        run.record_assessment("K1", ["U1"])
        run.record_delivery(["U3a"])
        run.record_assessment("K2", ["U2", "U3a"])
        run.publish(S2, "S2")


def test_t16_a_package_reconstructs_the_session_offline(review: ly.Review, tmp_path: Path) -> None:
    _worked_case(review)
    with review.session(SCOPE, actor="a") as run:
        directory = run.export_package(tmp_path / "package")
    original = review.ledger.state(SCOPE)
    rebuilt = replay_package(directory)
    assert project(rebuilt) == project(original)
    assert summarize(rebuilt).questions == summarize(original).questions
    assert len(list((directory / "blobs").iterdir())) == 2  # one blob per manifest
    body = (directory / "events.jsonl").read_text()
    assert '"blob": "sha256:' in body and '"documents"' not in body


def test_t16_a_missing_manifest_blob_stops_at_the_last_valid_position(
    review: ly.Review, tmp_path: Path
) -> None:
    _worked_case(review)
    with review.session(SCOPE, actor="a") as run:
        directory = run.export_package(tmp_path / "package")
    rows = [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()]
    manifests = [r for r in rows if r["body"]["event_type"] == "manifest.published"]
    digest = manifests[1]["body"]["payload"]["blob"].removeprefix("sha256:")
    (directory / "blobs" / f"{digest}.json").unlink()
    with pytest.raises(PackageIncomplete) as stopped:
        read_package(directory)
    assert stopped.value.code is ErrorCode.MISSING_INPUT
    assert stopped.value.position == manifests[1]["seq"] - 1


def test_a_tampered_package_record_is_refused(review: ly.Review, tmp_path: Path) -> None:
    _worked_case(review)
    with review.session(SCOPE, actor="a") as run:
        directory = run.export_package(tmp_path / "package")
    lines = (directory / "events.jsonl").read_text().splitlines()
    target = next(i for i, line in enumerate(lines) if '"retrieval.recorded"' in line)
    lines[target] = lines[target].replace('"U1"', '"U2"', 1)
    (directory / "events.jsonl").write_text("\n".join(lines) + "\n")
    with pytest.raises(PackageIncomplete, match="does not match its digest") as stopped:
        read_package(directory)
    assert stopped.value.position == target


def test_exports_need_an_explicit_empty_directory(review: ly.Review, tmp_path: Path) -> None:
    _worked_case(review)
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "keep.txt").write_text("x")
    with review.session(SCOPE, actor="a") as run, pytest.raises(FileExistsError):
        run.export_package(tmp_path / "busy")


def test_capabilities_follow_what_the_host_wired(review: ly.Review) -> None:
    caps = review.capabilities(SCOPE)
    assert not (caps.activity or caps.delivery or caps.objective_coverage or caps.execution)

    @review.retrieve(refs=lambda r: r)
    def search() -> list[str]:
        return []

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
    caps = review.capabilities(SCOPE)
    assert caps.activity and caps.percentages and not caps.delivery
    assert "no executor: next actions are recommendations only" in caps.notes


def test_without_an_executor_next_actions_are_recommendations(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        gap = run.next_action().gap
        assert gap is not None
        with pytest.raises(ly.CaptureError, match="NO_EXECUTOR"):
            run.execute(gap)


def test_an_executor_acts_on_the_gap_it_is_given() -> None:
    seen: list[tuple[str, int]] = []

    class Fetcher:
        def execute(self, gap: Any, position: int) -> str:
            seen.append((gap.id, position))
            return "delivered"

    handle = ly.configure("sqlite:///:memory:", executor=Fetcher())
    with handle.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        gap = run.next_action().gap
        position = handle.ledger.state(SCOPE).head
        assert gap is not None and run.execute(gap) == "delivered"
    assert seen == [("K2", position)]
    assert handle.capabilities(SCOPE).execution
    handle.close()


def test_validators_refuse_answers_and_keep_the_reasons() -> None:
    class NeedsConclusion:
        def validate(self, state: Any, fact: Any) -> list[str]:
            return [] if fact.conclusion else ["house rule: every answer names its conclusion"]

    handle = ly.configure("sqlite:///:memory:", validators=[NeedsConclusion()])
    with handle.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        run.record_delivery(["U1"])
        with pytest.raises(Rejected, match="house rule"):
            run.record_assessment("K1", ["U1"])
        run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion="row-7")))
    assert handle.ledger.store.rejections(SCOPE)[-1]["detail"].startswith("house rule")
    handle.close()


class _Point:
    def __init__(self, obj: Any) -> None:
        self.obj = obj

    def load(self) -> Any:
        return self.obj


class _Ranker:
    lacunary_plugin = PluginInfo("house-ranker", "1.2.0", frozenset({"Ranker"}))


def test_only_locally_named_plugins_load() -> None:
    plugins = Plugins(trusted=["house-ranker"], discover=lambda: {
        "house-ranker": _Point(_Ranker), "stranger": _Point(_Ranker)
    })  # fmt: skip
    assert plugins.available() == ["house-ranker", "stranger"]
    assert plugins.load("house-ranker") is _Ranker
    assert plugins.loaded["house-ranker"].version == "1.2.0"
    with pytest.raises(UntrustedPlugin):
        plugins.load("stranger")
    with pytest.raises(UntrustedPlugin, match="network"):
        trusted_names(["house-ranker"], source="network")
    assert trusted_names(["house-ranker"], source="local") == ("house-ranker",)


def test_plugins_must_describe_themselves() -> None:
    plugins = Plugins(trusted=["bare"], discover=lambda: {"bare": _Point(object())})
    with pytest.raises(ValueError, match="PluginInfo"):
        plugins.load("bare")


def test_plugin_calls_are_bounded_in_time() -> None:
    plugins = Plugins(trusted=[], timeout=0.05)
    assert plugins.call("quick", lambda: 7) == 7
    with pytest.raises(PluginTimeout):
        plugins.call("slow", time.sleep, 1)
    with pytest.raises(ZeroDivisionError):
        plugins.call("broken", lambda: 1 / 0)
    assert (plugins.timeouts, plugins.failures) == (1, 1)
    review = ly.configure("sqlite:///:memory:")
    assert review.health_report(SCOPE, plugins)["plugins"]["timeouts"] == 1
    review.close()
