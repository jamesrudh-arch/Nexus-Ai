"""One derivation of "which database does this process write", shared by every process (F-44).

`create_app` used to hold this logic privately, and that was fine while the API was the only process
that wrote state. Stage 11 added a second one — `nexus.paper.runner` — and a second copy of the
derivation would have made the blotter's sharing *conditional*: two processes pointed at the same
database only for as long as nobody edited one of the two copies. The claim "the runner and the API
write one blotter" is exactly the kind of claim that goes false silently, because both processes still
start, still report healthy, and still serve results — from different files. So the derivation lives
here and both call it.

**What this module decides, in order:**

1. An explicitly ephemeral audit backend (``NEXUS_AUDIT_BACKEND=memory``, or an injected in-memory
   store) makes the operational store ephemeral too. A durable operational state next to a volatile
   record of why it changed would be worse than either choice alone.
2. ``sqlite:///…`` → the SQLite store on that file.
3. A PostgreSQL scheme → the server-backed store on that DSN.
4. Anything else → in-memory, but only when an audit store was injected for a scheme this build does
   not implement. ``audit.log._default_store`` refuses an unrecognised scheme outright, so this branch
   is unreachable through documented configuration.

**The audit argument is optional on purpose, and the runner leaves it out.** Two processes may
share a database; they may not both append to the audit chain. ``AuditLog`` seeds its
``HashChain`` from the store at construction and then holds ``last_hash`` and ``seq`` in process
memory, so two processes that boot together seed the same ``seq`` — and the second to write is
**refused**, not merged: ``audit_log.seq`` is the primary key in both engines
(``SqliteAuditStore``'s own DDL and ``migrations/0001_core.sql``), and the measured outcome of
a second writer is ``IntegrityError: UNIQUE constraint failed: audit_log.seq``, one record on
disk, chain still verifying. The chain is single-writer by constraint rather than by
convention, which is the strongest form of the guarantee and the reason this process writes
rows and leaves the chain to the API. Recorded as **F-46**.
"""

from __future__ import annotations

import os
from typing import Any

from nexus.store.operational import SqliteOperationalStore

__all__ = ["open_operational_store", "postgres_dsn"]

#: The schemes ``database_url`` may carry for a PostgreSQL target. ``postgresql+psycopg`` is the form
#: SQLAlchemy-style URLs use and the one `.env.example` shows for the compose variant.
_POSTGRES_SCHEMES = ("postgresql://", "postgres://", "postgresql+psycopg://")


def postgres_dsn(url: str) -> str | None:
    """psycopg's connection string for a database URL, or ``None`` if it is not a PostgreSQL one."""
    for scheme in _POSTGRES_SCHEMES:
        if url.startswith(scheme):
            return "postgresql://" + url[len(scheme) :]
    return None


def open_operational_store(settings: Any, *, audit: Any = None) -> Any:
    """Open the operational store ``settings`` asks for, on the same footing as the audit chain (R-1).

    R-1 makes the configured database the single-node system of record for governance *and* operational
    state, with market time series in the Parquet archive — so by default this is the same file the
    audit chain lives in. Passing ``audit`` records each migration as ``migration.applied`` in that
    chain; omitting it applies the same migrations and records none, which is what a process that must
    not become a second chain writer does.
    """
    from nexus.audit.log import InMemoryAuditStore

    ephemeral = os.environ.get("NEXUS_AUDIT_BACKEND", "sqlite").lower() == "memory" or (
        audit is not None and isinstance(getattr(audit, "store", None), InMemoryAuditStore)
    )
    if ephemeral:
        return SqliteOperationalStore(":memory:", audit=audit)

    url = str(getattr(settings, "database_url", "") or "")
    if url.startswith("sqlite:///"):
        return SqliteOperationalStore(url.removeprefix("sqlite:///"), audit=audit)

    dsn = postgres_dsn(url)
    if dsn is not None:
        # Imported here rather than at module scope so a default install, which has no Postgres
        # driver, never pays for it and never fails on an import it does not need.
        from nexus.store.postgres import PostgresOperationalStore

        # When an audit store opened first the schema is already up; bootstrap_schema is idempotent
        # and finds every version recorded. When nothing did, this call applies them.
        return PostgresOperationalStore(dsn, audit=audit)

    # `audit.log._default_store` already refuses a scheme this build does not implement, so this
    # branch is reachable only when an audit store was injected for one. Stay ephemeral rather than
    # invent a file location for it.
    return SqliteOperationalStore(":memory:", audit=audit)
