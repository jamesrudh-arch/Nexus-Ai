"""The durable paper blotter (Stage 11.1, D-060 ruling Q-7, closing F-44).

`InMemoryPaperLedger` was the only implementation of `nexus.paper.engine.PaperLedger`, and F-44 recorded
what that cost: a restart of the paper runner lost the blotter, so `rebuild_from_fills` could not
reproduce the account, and a paper result was inspectable only while its process lived. The larger
consequence was that the runner and the API were two independent paper machines sharing their archived
quotes and nothing else — a dashboard reading `/v1/paper` could not show what the runner had done,
because the runner's trades were in the runner's memory. One ledger behind one protocol makes them one
machine with two processes, which is what the two-process split in `paper/runner.py` always assumed.

**This class holds no SQL.** Every statement lives in `SqlOperationalStore`, beside the other 37 methods
and shared by both drivers, because a second copy of the statements is a second thing to drift — the
failure mode `tests/test_schema_fidelity.py` was written to police after the SQLite schema and
`migrations/*.sql` diverged in both directions. What is here is the protocol adaptation and nothing
else: `record_*` takes the engine's dict, `orders`/`fills` return a list of them, and `describe` tells
the truth about durability so a dashboard can stop rendering "not durable".

**Unbounded on purpose.** The in-memory ledger caps itself at 5,000 orders and 20,000 fills because a
process has to hold them; a database does not, and pruning a blotter destroys the ability to replay it,
which is the only thing a rehearsal is for. The measured cost is small and bounded by the loop rather
than by the schema: the post-trade cooldown caps a single instrument at 1,440 simulated trades a day,
so at roughly half a kilobyte a row this is under a megabyte a day per instrument. If that ever needs
pruning, D-024's tiered retention is the mechanism and the owner's ruling is what would authorise it —
not a `LIMIT` in a reader that silently truncates history.
"""

from __future__ import annotations

from typing import Any

__all__ = ["SqlPaperLedger"]


class SqlPaperLedger:
    """Paper orders and fills in the operational store, durable across restarts and across processes.

    Thread-safety and durability come from the store: it holds one connection guarded by a lock,
    commits per write, and re-opens a dropped connection without re-running the statement that failed
    (F-42). Reimplementing any of that here would produce a second, differently-wrong copy.
    """

    def __init__(self, store: Any) -> None:
        self._store = store

    @property
    def store(self) -> Any:
        return self._store

    def record_order(self, order: dict[str, Any]) -> None:
        self._store.record_paper_order(order)

    def record_fill(self, fill: dict[str, Any]) -> None:
        self._store.record_paper_fill(fill)

    def orders(self, *, limit: int = 200) -> list[dict[str, Any]]:
        return list(self._store.paper_orders(limit=limit))

    def fills(self, *, limit: int = 500) -> list[dict[str, Any]]:
        return list(self._store.paper_fills(limit=limit))

    def record_reset(self, marker: dict[str, Any]) -> None:
        """Append a reset boundary to the blotter (F-47). The marker is a row, never an edit."""
        self._store.record_paper_reset(marker)

    def last_reset(self, *, account_id: str) -> dict[str, Any] | None:
        """The latest reset boundary for this account, or ``None`` if it has never been reset."""
        marker = self._store.last_paper_reset(account_id=account_id)
        return dict(marker) if marker is not None else None

    def describe(self) -> dict[str, Any]:
        """What this ledger is, in the shape `InMemoryPaperLedger.describe` established.

        `durable` is the field a dashboard renders, and it is the one that was `false` before: the same
        engine, the same routes and the same screen now survive a restart, and the response says so
        rather than leaving a reader to infer it from the absence of a warning.

        **It is derived, not asserted, because the honest answer is sometimes still `false`.** This
        class is a SQL ledger, but the store it wraps is opened from `database_url` and CI sets
        `NEXUS_AUDIT_BACKEND=memory`, which makes every store in the process `:memory:` — a SQLite
        database that is destroyed when the connection closes. Claiming `durable: true` there would be
        the same defect F-45 was about, one layer down: a response that says the blotter survives when
        a reader can prove with one restart that it does not. So the flag follows the store's own path.
        """
        path = str(getattr(self._store, "path", "") or "")
        orders, fills = self._store.paper_counts()
        return {
            "backend": "sql",
            "engine": str(getattr(self._store, "engine", "unknown")),
            "durable": path != "" and path != ":memory:",
            "path": path,
            "orders": orders,
            "fills": fills,
        }
