"""Authorization for the embedded profile (SEC-02). Deny by default: the store's owner may do
everything; anyone else needs an explicit grant. Permissions are checked again on every operation,
and reads by a principal who may not see some documents are computed over the authorized subset."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from lacunary.domain import Scope


class Action(StrEnum):
    READ = "read"  # coverage, gaps, explanations, reports
    RECORD = "record"  # observations and answers
    ISSUE_WORK = "issue_work"  # next_action and planning loops
    EXPORT = "export"  # export packages and files
    ADMINISTER = "administer"  # inventory publication and adjudication


class Forbidden(PermissionError):
    def __init__(self, principal: str, action: Action, scope: Scope) -> None:
        super().__init__(f"{principal} may not {action} in this scope")
        self.principal = principal
        self.action = action


class Authorizer(Protocol):
    def allows(self, principal: str, action: Action, scope: Scope) -> bool: ...

    def hidden_documents(self, principal: str, scope: Scope) -> frozenset[str]: ...


@dataclass(frozen=True)
class OwnerAuthorizer:
    """The default: the owner has every action and sees every document; other principals get
    only what `grants` gives them and never see `hidden` documents."""

    owner: str
    grants: Mapping[str, frozenset[Action]] = field(default_factory=dict)
    hidden: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def allows(self, principal: str, action: Action, scope: Scope) -> bool:
        return principal == self.owner or action in self.grants.get(principal, frozenset())

    def hidden_documents(self, principal: str, scope: Scope) -> frozenset[str]:
        return frozenset() if principal == self.owner else self.hidden.get(principal, frozenset())
