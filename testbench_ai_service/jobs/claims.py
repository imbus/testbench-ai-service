"""Which roots an agent is running on right now, so a second start can be refused.

An agent that opts in with ``Agent.ONE_RUN_PER_ROOT`` runs at most once at a
time per root (project and tree element). The claim is taken before the
precheck, so two starts a few milliseconds apart cannot both pass it, and it is
held until the run has ended -- however it ends.

The claims live in this process only. The service runs as a single process, and
a restart ends every run anyway (``JobStore.abort_running``), so nothing has to
outlive it.
"""

from dataclasses import dataclass, field

from fastapi import Request

RootKey = tuple[str, str, str]
"""Agent key, project key and the UID or key of the root element."""


@dataclass
class RootClaim:
    """One agent's hold on one root; :meth:`release` gives it back."""

    key: RootKey
    _claims: "RootClaims" = field(repr=False)
    _released: bool = field(default=False, repr=False)

    def release(self) -> None:
        """Give the root back. Safe to call more than once."""
        if not self._released:
            self._released = True
            self._claims._held.discard(self.key)


class RootClaims:
    """The roots held by a running agent in this process."""

    def __init__(self) -> None:
        self._held: set[RootKey] = set()

    def try_claim(self, key: RootKey) -> RootClaim | None:
        """Claim *key*; ``None`` if a run already holds it.

        Synchronous on purpose: with no ``await`` between the check and the
        claim, two requests on the event loop cannot both get the root.
        """
        if key in self._held:
            return None
        self._held.add(key)
        return RootClaim(key, self)

    def held(self) -> set[RootKey]:
        """The roots claimed right now."""
        return set(self._held)


def get_root_claims(request: Request) -> RootClaims:
    """FastAPI dependency: the process's root claims."""
    claims: RootClaims = request.app.state.root_claims
    return claims
