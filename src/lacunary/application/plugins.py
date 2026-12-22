"""Trusted plugins (EXT-04).

Plugins are installed packages that expose an entry point in the `lacunary.plugins` group and a
`lacunary_plugin` attribute describing themselves. A plugin loads only if its name appears in
local configuration; configuration received over a network may not name executable hooks at
all. Every call is bounded in time and its outcome logged with the plugin's version. Whatever a
plugin proposes is validated again by the ledger like any other input.

Calls run in a worker thread so a slow plugin cannot stall the host past its timeout. A thread
cannot be killed, so a plugin that may crash or exhaust memory should run in its own process
behind a port instead.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from typing import Any, Protocol, TypeVar

GROUP = "lacunary.plugins"
log = logging.getLogger("lacunary.plugins")
log.addHandler(logging.NullHandler())

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class PluginInfo:
    name: str
    version: str
    provides: frozenset[str]  # port names, such as "Ranker" or "AssessmentValidator"


class Loadable(Protocol):
    """What discovery yields per plugin name: an installed entry point, or anything loadable."""

    def load(self) -> Any: ...


class UntrustedPlugin(PermissionError):
    pass


class PluginTimeout(TimeoutError):
    pass


def trusted_names(names: Iterable[str], source: str) -> tuple[str, ...]:
    """Plugin names from configuration. Only local configuration may name them."""
    names = tuple(names)
    if names and source != "local":
        raise UntrustedPlugin(
            f"configuration from {source} may not name executable plugins: {', '.join(names)}"
        )
    return names


class Plugins:
    def __init__(
        self,
        trusted: Iterable[str] = (),
        timeout: float = 5.0,
        discover: Callable[[], Mapping[str, Loadable]] | None = None,
    ) -> None:
        self.trusted = frozenset(trusted)
        self.timeout = timeout
        self._discover = discover or _installed
        self.loaded: dict[str, PluginInfo] = {}
        self.timeouts = 0
        self.failures = 0

    def available(self) -> list[str]:
        return sorted(self._discover())

    def load(self, name: str) -> Any:
        if name not in self.trusted:
            raise UntrustedPlugin(f"{name} is not named in local configuration")
        point = self._discover().get(name)
        if point is None:
            raise LookupError(f"no installed plugin named {name} in {GROUP}")
        plugin = point.load()
        info = getattr(plugin, "lacunary_plugin", None)
        if not isinstance(info, PluginInfo) or info.name != name:
            raise ValueError(f"{name} does not describe itself with a matching PluginInfo")
        self.loaded[name] = info
        log.info("loaded plugin %s %s providing %s", name, info.version, sorted(info.provides))
        return plugin

    def call(self, name: str, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Run one plugin call within the timeout, logging version and outcome."""
        version = self.loaded[name].version if name in self.loaded else "unregistered"
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"lacunary-plugin-{name}")
        future = pool.submit(fn, *args, **kwargs)
        try:
            result = future.result(timeout=self.timeout)
        except FutureTimeout:
            self.timeouts += 1
            log.warning("plugin %s %s timed out after %ss", name, version, self.timeout)
            raise PluginTimeout(f"{name} did not answer within {self.timeout}s") from None
        except Exception as exc:
            self.failures += 1
            log.warning("plugin %s %s failed: %s", name, version, type(exc).__name__)
            raise
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        log.info("plugin %s %s ok", name, version)
        return result


def _installed() -> dict[str, EntryPoint]:
    return {point.name: point for point in entry_points(group=GROUP)}
