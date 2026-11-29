"""Versioned SQLite schema for operational state (Stage 6, R-1 / D-042).

R-1 declares SQLite (governance + operational state) and Parquet+zstd/DuckDB (time series) the
single-node system of record. This module is the SQLite half of that decision.

The DDL lives in Python rather than in ``.sql`` files for a concrete deployment reason: the core
image is built from ``backend/`` and the repository's ``migrations/`` directory is mounted only
into the (now opt-in) ``db`` service, so a runner that read files from the repo would find nothing
inside the container. Keeping the statements next to the code that applies them means the schema is
always available, and each migration still has a stable version and a SHA-256 checksum that the
runner refuses to see changed after it has been applied.

``backend/migrations/0001_core.sql`` remains the portable PostgreSQL target: same tables, same
columns, ``TIMESTAMPTZ``/``NUMERIC``/``JSONB`` types instead of ``TEXT``. Promotion under trigger
conditions T-1…T-4 is a copy, not a rewrite.

Type mapping (SQLite ← PostgreSQL):

* ``TIMESTAMPTZ`` → ``TEXT`` holding ISO-8601 UTC (``core.ids.iso_utc``).
* ``NUMERIC(28, 12)`` → ``TEXT`` holding ``str(Decimal)`` — never ``REAL`` (L-4).
* ``TEXT[]`` / ``JSONB`` → ``TEXT`` holding canonical JSON (``store.serialise``).

Referential integrity is declared with ``REFERENCES`` but ``PRAGMA foreign_keys`` is deliberately
left off: boot recovery re-projects audit entries in chain order, which is not always parent-first,
and a hard foreign-key failure during recovery would be worse than the inconsistency it prevents.
Writer order and recovery reconcile the relations instead; this is a known, chosen limitation.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

__all__ = ["MIGRATIONS", "Migration", "SCHEMA_MIGRATIONS_DDL"]


@dataclass(frozen=True, slots=True)
class Migration:
    """One numbered, forward-only schema migration.

    ``requires`` names a table that must already exist in *this* database for the migration to
    apply. A migration whose requirement is absent is skipped and reported — never marked applied,
    because a later boot against a durable audit store must still apply it.
    """

    version: str
    description: str
    sql: str
    requires: str | None = None

    @property
    def checksum(self) -> str:
        """SHA-256 of the statement text. Changing an applied migration is refused."""
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()

    @property
    def statements(self) -> int:
        return len([part for part in self.sql.split(";") if part.strip()])


# Both tables are created on every boot rather than by a versioned migration: the runner has to be
# able to read them before it knows which migrations this database has seen.
#
# `schema_migration_skips` exists because a *deferral* and a *bypass* look identical in
# `schema_migrations` — in both cases the version is simply absent. Migration 0003 is legitimately
# skipped on an ephemeral audit backend (there is no audit_log to protect), and since 0004 there is a
# migration behind it, so applying 0004 while 0003 waits would put an applicable migration below an
# applied one. The runner refuses that shape as a hole, and it is right to: the refusal is how a
# permanently bypassed migration gets noticed. What it could not tell apart was a hole from a skip it
# had itself reported one boot earlier. Remembering the skip is what makes the two distinguishable, so
# a deferral stays a deferral instead of becoming an unbootable database.
SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     TEXT PRIMARY KEY,
    checksum    TEXT NOT NULL,
    description TEXT NOT NULL,
    statements  INTEGER NOT NULL,
    applied_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schema_migration_skips (
    version    TEXT PRIMARY KEY,
    reason     TEXT NOT NULL,
    skipped_at TEXT NOT NULL
);
"""

_OPERATIONAL = """
-- ---------------------------------------------------------------- instrument master
CREATE TABLE IF NOT EXISTS instrument (
    instrument_id       TEXT PRIMARY KEY,
    canonical_symbol    TEXT NOT NULL,
    asset_class         TEXT NOT NULL DEFAULT '',
    base_currency       TEXT NOT NULL DEFAULT '',
    quote_currency      TEXT NOT NULL DEFAULT '',
    settlement_currency TEXT NOT NULL DEFAULT '',
    underlying          TEXT,
    expiry              TEXT,
    strike              TEXT,
    option_type         TEXT CHECK (option_type IS NULL OR option_type IN ('CALL', 'PUT')),
    active              INTEGER NOT NULL DEFAULT 0,
    data_status         TEXT NOT NULL DEFAULT 'UNAVAILABLE',
    notes               TEXT NOT NULL DEFAULT '',
    payload             TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

-- ---------------------------------------------------------------- decisions
CREATE TABLE IF NOT EXISTS decision (
    decision_id           TEXT PRIMARY KEY,
    created_at            TEXT NOT NULL,
    updated_at            TEXT NOT NULL,
    state                 TEXT NOT NULL,
    verb                  TEXT NOT NULL,
    instrument_id         TEXT REFERENCES instrument (instrument_id),
    venue                 TEXT,
    strategy_id           TEXT,
    model_id              TEXT,
    horizon               TEXT,
    confidence            TEXT,
    rationale             TEXT NOT NULL DEFAULT '',
    reason_codes          TEXT NOT NULL DEFAULT '[]',
    evidence_refs         TEXT NOT NULL DEFAULT '[]',
    counter_evidence_refs TEXT NOT NULL DEFAULT '[]',
    intent_id             TEXT,
    risk_check            TEXT NOT NULL DEFAULT '{}',
    expires_at            TEXT,
    audit_ref             TEXT
);
CREATE INDEX IF NOT EXISTS ix_decision_created ON decision (created_at DESC);
CREATE INDEX IF NOT EXISTS ix_decision_state   ON decision (state);

-- ---------------------------------------------------------------- intents & approvals
CREATE TABLE IF NOT EXISTS trade_intent (
    intent_id          TEXT PRIMARY KEY,
    decision_id        TEXT REFERENCES decision (decision_id),
    created_at         TEXT NOT NULL,
    expires_at         TEXT,
    environment        TEXT NOT NULL,
    instrument_id      TEXT NOT NULL,
    venue              TEXT NOT NULL,
    account_id         TEXT NOT NULL,
    side               TEXT NOT NULL CHECK (side IN ('LONG', 'SHORT')),
    order_type         TEXT NOT NULL,
    quantity           TEXT NOT NULL,
    limit_price        TEXT,
    stop_price         TEXT,
    protective_stop    TEXT,
    take_profit        TEXT,
    time_in_force      TEXT NOT NULL DEFAULT 'GTC',
    reduce_only        INTEGER NOT NULL DEFAULT 0,
    post_only          INTEGER NOT NULL DEFAULT 0,
    quote_currency     TEXT NOT NULL DEFAULT 'USD',
    max_loss_usd       TEXT,
    estimated_cost_usd TEXT,
    strategy_id        TEXT,
    model_id           TEXT,
    evidence_summary   TEXT NOT NULL DEFAULT '',
    counter_case       TEXT NOT NULL DEFAULT '',
    exit_plan          TEXT NOT NULL DEFAULT '',
    idempotency_key    TEXT NOT NULL UNIQUE,
    digest             TEXT NOT NULL,
    payload            TEXT NOT NULL DEFAULT '{}',
    audit_ref          TEXT
);
CREATE INDEX IF NOT EXISTS ix_intent_created ON trade_intent (created_at DESC);

CREATE TABLE IF NOT EXISTS approval (
    approval_id      TEXT PRIMARY KEY,
    intent_id        TEXT NOT NULL REFERENCES trade_intent (intent_id),
    intent_digest    TEXT NOT NULL,
    approved_by      TEXT NOT NULL,
    approved_at      TEXT NOT NULL,
    expires_at       TEXT,
    scope            TEXT NOT NULL DEFAULT '{}',
    step_up_verified INTEGER NOT NULL DEFAULT 0,
    audit_ref        TEXT
);
CREATE INDEX IF NOT EXISTS ix_approval_intent ON approval (intent_id);

-- ---------------------------------------------------------------- orders & fills
CREATE TABLE IF NOT EXISTS orders (
    order_id        TEXT PRIMARY KEY,
    intent_id       TEXT REFERENCES trade_intent (intent_id),
    venue           TEXT NOT NULL,
    account_id      TEXT NOT NULL,
    venue_order_id  TEXT,
    state           TEXT NOT NULL,
    submitted_at    TEXT,
    updated_at      TEXT NOT NULL,
    filled_qty      TEXT NOT NULL DEFAULT '0',
    average_price   TEXT,
    fees_quote      TEXT NOT NULL DEFAULT '0',
    funding_quote   TEXT NOT NULL DEFAULT '0',
    reject_reason   TEXT,
    idempotency_key TEXT NOT NULL,
    audit_ref       TEXT,
    UNIQUE (venue, account_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_orders_state   ON orders (state);
CREATE INDEX IF NOT EXISTS ix_orders_updated ON orders (updated_at DESC);

CREATE TABLE IF NOT EXISTS fills (
    fill_id        TEXT PRIMARY KEY,
    order_id       TEXT NOT NULL REFERENCES orders (order_id),
    venue          TEXT NOT NULL,
    venue_trade_id TEXT,
    filled_at      TEXT NOT NULL,
    quantity       TEXT NOT NULL,
    price          TEXT NOT NULL,
    fee_quote      TEXT NOT NULL DEFAULT '0',
    fee_currency   TEXT,
    is_maker       INTEGER,
    side           TEXT NOT NULL,
    audit_ref      TEXT
);
CREATE INDEX IF NOT EXISTS ix_fills_order ON fills (order_id);

-- ---------------------------------------------------------------- durable gateway result
-- The gateway's idempotency ledger was in-memory only (finding F-7): a restart lost it, so a
-- replayed intent could be processed a second time. Persisting the result makes the replay
-- refusal survive a restart, which is the whole point of an idempotency key.
CREATE TABLE IF NOT EXISTS execution_result (
    intent_id         TEXT PRIMARY KEY,
    status            TEXT NOT NULL,
    order_id          TEXT,
    order_state       TEXT NOT NULL,
    reasons           TEXT NOT NULL DEFAULT '[]',
    idempotent_replay INTEGER NOT NULL DEFAULT 0,
    at                TEXT NOT NULL,
    audit_ref         TEXT
);

-- ---------------------------------------------------------------- risk & halts
CREATE TABLE IF NOT EXISTS halt_event (
    halt_id              TEXT PRIMARY KEY,
    seq                  INTEGER,
    action               TEXT NOT NULL CHECK (action IN ('ENGAGE', 'RELEASE')),
    scope                TEXT NOT NULL,
    reason               TEXT NOT NULL,
    triggered_by         TEXT NOT NULL,
    incident_id          TEXT,
    at                   TEXT NOT NULL,
    affected_accounts    TEXT NOT NULL DEFAULT '[]',
    affected_instruments TEXT NOT NULL DEFAULT '[]',
    cancel_working_orders INTEGER NOT NULL DEFAULT 1,
    audit_ref            TEXT
);
CREATE INDEX IF NOT EXISTS ix_halt_at ON halt_event (at);

CREATE TABLE IF NOT EXISTS risk_limit_change (
    change_id        TEXT PRIMARY KEY,
    requested_by     TEXT NOT NULL,
    approved_by      TEXT,
    limit_name       TEXT NOT NULL,
    old_value        TEXT,
    new_value        TEXT NOT NULL,
    requested_at     TEXT NOT NULL,
    effective_at     TEXT,
    cooldown_seconds INTEGER NOT NULL DEFAULT 3600,
    status           TEXT NOT NULL DEFAULT 'PENDING',
    audit_ref        TEXT
);

-- ---------------------------------------------------------------- projection bookkeeping
-- One row per audit record that has been projected into the tables above. Boot recovery compares
-- this set against the chain to finish any write that was audited but not projected (law L-2).
CREATE TABLE IF NOT EXISTS op_projection (
    audit_ref    TEXT PRIMARY KEY,
    event_type   TEXT NOT NULL,
    entity_type  TEXT NOT NULL,
    entity_id    TEXT NOT NULL,
    projected_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_projection_entity ON op_projection (entity_type, entity_id);
"""

_MEMORY = """
-- ---------------------------------------------------------------- intelligence memory
-- Schema only, by design: stages 8-10 own the writers. Creating the tables now fixes the shape
-- of persistent memory (provenance is mandatory, an item is immutable once cited) so the
-- intelligence stages cannot invent a store that cannot answer "what was this decision based on".
CREATE TABLE IF NOT EXISTS dossier (
    dossier_id     TEXT PRIMARY KEY,
    instrument_id  TEXT,
    venue          TEXT,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    state          TEXT NOT NULL DEFAULT 'DRAFT',
    summary        TEXT NOT NULL DEFAULT '',
    stance         TEXT NOT NULL DEFAULT 'ABSTAIN',
    uncertainty    TEXT NOT NULL DEFAULT '',
    sufficiency    TEXT NOT NULL DEFAULT 'INSUFFICIENT',
    payload        TEXT NOT NULL DEFAULT '{}',
    audit_ref      TEXT
);
CREATE INDEX IF NOT EXISTS ix_dossier_created ON dossier (created_at DESC);

CREATE TABLE IF NOT EXISTS evidence_ref (
    evidence_id  TEXT PRIMARY KEY,
    dossier_id   TEXT REFERENCES dossier (dossier_id),
    source       TEXT NOT NULL,
    kind         TEXT NOT NULL DEFAULT 'DATA',
    observed_at  TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    data_status  TEXT NOT NULL DEFAULT 'UNAVAILABLE',
    locator      TEXT NOT NULL DEFAULT '',
    checksum     TEXT,
    payload      TEXT NOT NULL DEFAULT '{}',
    audit_ref    TEXT
);
CREATE INDEX IF NOT EXISTS ix_evidence_dossier ON evidence_ref (dossier_id);
CREATE INDEX IF NOT EXISTS ix_evidence_status  ON evidence_ref (data_status);

CREATE TABLE IF NOT EXISTS memory_item (
    memory_id    TEXT PRIMARY KEY,
    kind         TEXT NOT NULL DEFAULT 'OBSERVATION',
    scope        TEXT NOT NULL DEFAULT 'GLOBAL',
    subject      TEXT NOT NULL DEFAULT '',
    body         TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    superseded_by TEXT,
    cited_by     TEXT NOT NULL DEFAULT '[]',
    confidence   TEXT,
    payload      TEXT NOT NULL DEFAULT '{}',
    audit_ref    TEXT
);
CREATE INDEX IF NOT EXISTS ix_memory_kind    ON memory_item (kind);
CREATE INDEX IF NOT EXISTS ix_memory_created ON memory_item (created_at DESC);
"""

_AUDIT_APPEND_ONLY = """
-- Append-only enforcement inside SQLite, mirroring the plpgsql triggers in the PostgreSQL target.
-- Requires audit_log to exist: the audit store is constructed before migrations run (see
-- store.migrations.MigrationRunner for the explicit refusal when it is not).
CREATE TRIGGER IF NOT EXISTS trg_audit_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only: UPDATE is not permitted');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only: DELETE is not permitted');
END;
"""

_MEMORY_FIDELITY = """
-- 0004: make the applied schema faithful to the portable PostgreSQL target, where it was not.
--
-- Found by diffing both DDLs column by column (Stage 8.1, F-15). Two of the three fixes here need a
-- table rebuild because SQLite refuses both `ALTER COLUMN ... TYPE` and `ADD CONSTRAINT` (executed and
-- recorded in `docs/15` §5.3). Both tables are empty today — nothing has ever written to them — but the
-- rebuild copies rows anyway, because a migration that is only safe on an empty table is a migration
-- that will be run against a non-empty one someday.
--
-- Deliberately NOT changed: `confidence` stays TEXT-affinity. The PostgreSQL target says NUMERIC(6,5),
-- but TEXT is this schema's convention for every numeric column — 19 of them across 8 tables — because
-- SQLite's NUMERIC affinity stores a REAL, i.e. a float, and the house rule is that Decimals travel as
-- strings so no precision is lost. Making this one column NUMERIC would make it the only float-backed
-- numeric column in the applied schema and would break that rule. The CHECK below is what actually
-- enforces numeric-ness; ordering must use `CAST(confidence AS REAL)`, which is asserted in
-- tests/test_schema_fidelity.py.
CREATE TABLE IF NOT EXISTS dossier_0004 (
    dossier_id     TEXT PRIMARY KEY,
    instrument_id  TEXT REFERENCES instrument (instrument_id),
    venue          TEXT,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    state          TEXT NOT NULL DEFAULT 'DRAFT',
    summary        TEXT NOT NULL DEFAULT '',
    stance         TEXT NOT NULL DEFAULT 'ABSTAIN',
    uncertainty    TEXT NOT NULL DEFAULT '',
    sufficiency    TEXT NOT NULL DEFAULT 'INSUFFICIENT',
    payload        TEXT NOT NULL DEFAULT '{}',
    audit_ref      TEXT
);
INSERT INTO dossier_0004 (dossier_id, instrument_id, venue, created_at, updated_at, state, summary,
                          stance, uncertainty, sufficiency, payload, audit_ref)
    SELECT dossier_id, instrument_id, venue, created_at, updated_at, state, summary,
           stance, uncertainty, sufficiency, payload, audit_ref FROM dossier;
DROP TABLE dossier;
ALTER TABLE dossier_0004 RENAME TO dossier;
CREATE INDEX IF NOT EXISTS ix_dossier_created ON dossier (created_at DESC);

CREATE TABLE IF NOT EXISTS memory_item_0004 (
    memory_id     TEXT PRIMARY KEY,
    kind          TEXT NOT NULL DEFAULT 'OBSERVATION',
    scope         TEXT NOT NULL DEFAULT 'GLOBAL',
    subject       TEXT NOT NULL DEFAULT '',
    body          TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    superseded_by TEXT,
    cited_by      TEXT NOT NULL DEFAULT '[]',
    confidence    TEXT CHECK (confidence IS NULL OR CAST(confidence AS REAL) <> 0.0
                              OR confidence IN ('0', '0.0', '0.00', '0.000', '0.0000', '0.00000')),
    payload       TEXT NOT NULL DEFAULT '{}',
    audit_ref     TEXT
);
INSERT INTO memory_item_0004 (memory_id, kind, scope, subject, body, created_at, superseded_by,
                              cited_by, confidence, payload, audit_ref)
    SELECT memory_id, kind, scope, subject, body, created_at, superseded_by,
           cited_by, confidence, payload, audit_ref FROM memory_item;
DROP TABLE memory_item;
ALTER TABLE memory_item_0004 RENAME TO memory_item;
CREATE INDEX IF NOT EXISTS ix_memory_kind    ON memory_item (kind);
CREATE INDEX IF NOT EXISTS ix_memory_created ON memory_item (created_at DESC);

-- The third fix is additive: the PostgreSQL target has declared venue_instrument_mapping since
-- 0001_core.sql and the applied schema never had it at all, so the four venue mappings Stage 7.3
-- seeded had nowhere to be projected (F-16). BIGINT GENERATED ALWAYS AS IDENTITY has no SQLite
-- equivalent; INTEGER PRIMARY KEY AUTOINCREMENT is the translation, and NUMERIC(28,12) becomes TEXT
-- for the same precision reason as confidence above.
CREATE TABLE IF NOT EXISTS venue_instrument_mapping (
    mapping_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    instrument_id       TEXT NOT NULL REFERENCES instrument (instrument_id) ON DELETE CASCADE,
    venue               TEXT NOT NULL,
    venue_symbol        TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'UNKNOWN',
    contract_size       TEXT,
    tick_size           TEXT,
    tick_value          TEXT,
    min_order_qty       TEXT,
    max_order_qty       TEXT,
    qty_step            TEXT,
    quote_currency      TEXT,
    settlement_currency TEXT,
    trading_hours       TEXT,
    margin_rate         TEXT,
    fees                TEXT NOT NULL DEFAULT '{}',
    notes               TEXT NOT NULL DEFAULT '',
    certified_at        TEXT,
    audit_ref           TEXT,
    UNIQUE (instrument_id, venue, venue_symbol)
);
CREATE INDEX IF NOT EXISTS ix_mapping_venue ON venue_instrument_mapping (venue, venue_symbol);
"""

_MEMORY_BELIEFS = """
-- 0005: the three columns F-18 asked for and D-051 deferred to this batch, plus the link that lets one
-- evidence row say it contradicts another.
--
-- Found by reading the approved view against the delivered schema (Stage 8.1, F-18, `docs/15` §4). `docs/03`
-- §7 asks the Intelligence Centre to show "beliefs with confidence, validity interval, change conditions",
-- and `docs/10` §3.1 turns the omission into a rule: confidence comes "as a band with validity interval and
-- change conditions", and "a point estimate without them is a defect". `memory_item` had `confidence` and
-- neither of the other two, so the one column it had was the one those sentences call a defect standing
-- alone. The refusal that enforces the sentence lives in `intelligence/memory.py`, not here: a column cannot
-- refuse a row that fills it badly, and these three are nullable because not every memory item is a belief.
--
-- All four are `ADD COLUMN`, which is what `docs/15` §5.3's executed survey makes cheap. SQLite permits a
-- nullable column, a NOT NULL column with a constant default, a self-referencing foreign key and a CHECK on
-- a new column, and refuses only `ALTER COLUMN ... TYPE` and `ADD CONSTRAINT`. Nothing here needs the
-- create-copy-drop-rename rebuild 0004 needed, and no row is copied, because none of the four changes what
-- an existing column means.
--
-- Deliberately NOT added, each with its reason rather than in silence:
--   * `expires_at`. F-18's second gap is that no expiry column exists anywhere, and §5.3 lists it among the
--     cheap additions, but the scope this batch was ruled into is three columns on `memory_item` plus
--     `contradicts` (`docs/15` §11.14 ruling 4, restating D-052's ruling 3) and `expires_at` is not one of
--     the three. `valid_until` is not a substitute: it says until when the claim holds in the world, while
--     an expiry says when this system should stop serving the row, and `docs/10` §3.1's "expiring TTLs" asks
--     for the second. That gap stays open and is recorded as still open.
--   * `confidence_low` and `confidence_high`. `docs/10` §3.1 asks for confidence "as a band" and D-035
--     approved "beliefs as bands". A band is an interval on the confidence axis, and `valid_from` and
--     `valid_until` are on the time axis, so after this migration a belief still carries exactly one
--     number. That is F-24, recorded rather than fixed here, because two more columns are not this
--     batch's ruling either.
--   * an index on `valid_until`. Nothing queries by validity yet, and an index with no reader behind it is
--     machinery nobody reads — the reasoning D-052's ruling 4 used to decline a periodic checksum audit.
--     `memory_items()` therefore scans, and the scan is written down in the store instead of left to be
--     discovered by whoever hits it.
--
-- `contradicts` is the fourth column and the one that is not on `memory_item`. It points at another row of
-- the same table, which SQLite accepts on `ADD COLUMN` (a self-referencing foreign key with a NULL default)
-- and which `PRAGMA foreign_key_list` then reports. Like every foreign key here it is declared and not
-- enforced, so `intelligence/evidence.py` refuses a dangling parent itself. It also joins
-- `CHECKSUMMED_FIELDS`: a stored column outside that tuple is a column that can change undetected, which is
-- F-21, and `tests/test_evidence_writer.py` derives the covered set from this table so the two had to move
-- together.
ALTER TABLE memory_item ADD COLUMN valid_from TEXT;
ALTER TABLE memory_item ADD COLUMN valid_until TEXT;
ALTER TABLE memory_item ADD COLUMN change_conditions TEXT NOT NULL DEFAULT '';
ALTER TABLE evidence_ref ADD COLUMN contradicts TEXT REFERENCES evidence_ref (evidence_id);
"""

_MEMORY_EXPIRY = """
-- 0006: the one column F-18's second gap asked for, which 0005 deliberately left out and named as still
-- open in its own comment, added to the one table `docs/10` §3.1's "expiring TTLs" is about.
--
-- F-18 (Stage 8.1, `docs/15` §4) found four things the approved design requires that neither schema could
-- hold. Migration 0005 closed the first and the third, and wrote down why it was not closing the second:
-- *"no expiry column exists anywhere"*, which `docs/10` §3.1 turns into a control the Intelligence Centre
-- has to render — "memory & knowledge (type tabs, expiring TTLs, corrections as first-class entries)".
-- D-054's ruling 4 ordered this column as batch 8.7, and D-055's ruling 4 re-confirmed it and scoped it
-- to `memory_item` alone.
--
-- `valid_until` is not this column and never was a substitute for it, which is why 0005 could add three
-- time columns and still leave the gap open. `valid_until` says until when a claim holds *in the world*,
-- while `expires_at` says when *this system* should stop serving the row. A belief can hold until 2027 and be
-- expired for our purposes tomorrow, and the disagreement between the two is information rather than a
-- conflict. Collapsing them would repeat F-14's mistake — two clocks that mean different things bound to
-- one column — on a different pair, and F-14 cost a batch to separate the pair it was about.
--
-- `evidence_ref` deliberately does not gain one, and the reason is the same distinction. Its freshness is
-- already two columns (`observed_at`, `retrieved_at`) and a `data_status`, and Stage 8.4 spent a batch
-- separating those two clocks. Evidence is about when the world said something, while an expiry is a
-- policy about serving it, and a third clock on that table would be the wrong kind of company.
--
-- One `ADD COLUMN`: nullable, no default, no CHECK and no index, each with its reason rather than in
-- silence.
--   * Nullable because not every memory item is a belief with a TTL — an OBSERVATION has no expiry and
--     needs none. `NULL` means "no expiry was stated", which is not the same claim as "never expires" and
--     is not resolved into one here, and `validity_of` already keeps that distinction for the interval by
--     deriving `validity_open_ended` instead of defaulting `valid_until` to `created_at`.
--   * No CHECK because the writer validates it (`intelligence/memory.py`), on 0005's reasoning: a column
--     cannot refuse a row that fills it badly, and the rule here is about one value against a clock rather
--     than about a format a CHECK could express.
--   * No index because nothing queries by expiry yet. An index with no reader behind it is machinery nobody
--     reads — the reasoning D-052's ruling 4 used to decline a periodic checksum audit and 0005 used to
--     decline an index on `valid_until`. `memory_items()` therefore still scans, and still says so in its
--     own docstring rather than leaving it to be discovered by whoever hits it.
--
-- Nothing acts on this column, and that is the ruling rather than an omission. No reader filters by it, no
-- route serves it, and no policy decides what an expired item means: D-055's ruling 4 is that the writer
-- stores it and nothing acts on it, because `docs/10` §3.2's V1-V3 verification gates finalise at Stage 11
-- and are what would consume it. A column with no reader is honest about being a column. A filter invented
-- here would be an expiry policy nobody has ruled on, wearing a WHERE clause.
ALTER TABLE memory_item ADD COLUMN expires_at TEXT;
"""

_PAPER_LEDGER = """
-- 0007: the paper trading platform's durable blotter (Stage 11.1, D-060 ruling Q-7, closing F-44).
--
-- F-44 found that `InMemoryPaperLedger` was the only implementation, so a restart of the paper runner
-- lost the blotter: the audit chain kept its record of each simulated trade, but the account could not
-- be rebuilt, because `rebuild_from_fills` needs the fills and the fills lived in the process. The
-- consequence was larger than durability and is the reason these tables exist at all — the runner and
-- the API were two independent paper machines sharing their archived quotes and nothing else, so a
-- dashboard reading the API's `/v1/paper` routes could not show what the runner had done. One ledger
-- behind the `PaperLedger` protocol makes them one machine with two processes.
--
-- **Not the `orders` and `fills` tables, and the reason is not tidiness.** Those are the live trading
-- path's: they carry `venue_order_id`, `venue_trade_id`, `is_maker` and `funding_quote`, and they
-- reference `trade_intent`, which the paper path never writes. Neither has a `simulated` column, so a
-- simulated order stored among real ones could not be told from them by any query — and a blotter that
-- can be misread as live is worse than no blotter. These tables carry `simulated` and `environment` on
-- every row, so the label survives a raw SELECT by whoever writes the next query.
--
-- Every numeric column is TEXT and every timestamp is TEXT, in *both* engines, which departs from the
-- TIMESTAMPTZ convention the rest of the schema follows. The reason is the contract: `orders()` and
-- `fills()` must return what `record_order` and `record_fill` were given, because the engine's payload
-- is already the exact decimal string form (`to_audit_payload` and `SimulatedFill.to_dict`) and
-- `rebuild_from_fills` parses those strings back into Decimals. A TIMESTAMPTZ column would hand back a
-- different representation of the time than the one recorded, and a NUMERIC column would drop trailing
-- zeros — which is F-38, still open, and the reason a paper result recorded as 1.50000000 could come
-- back as 1.5 and fail a byte-identical comparison against the audit chain that recorded it. Storing
-- the payload verbatim keeps this table out of F-38's reach entirely.
--
-- `reasons` is canonical JSON text via `store.serialise.dumps_canonical`, the same encoding every audit
-- digest uses, so a stored payload and an audited payload of the same content are byte-identical.
--
-- No foreign key from `paper_fill.order_id` to `paper_order`. Declaring one would be enforced by
-- PostgreSQL and silently ignored by SQLite, where `PRAGMA foreign_keys` is 0 in the live store — that
-- divergence is F-35, still open, and adding a third instance of it to a log table whose rows are
-- written by one writer in one call and are never updated or deleted independently buys nothing.
CREATE TABLE IF NOT EXISTS paper_order (
    order_id          TEXT PRIMARY KEY,
    account_id        TEXT NOT NULL,
    intent_id         TEXT NOT NULL,
    instrument_id     TEXT NOT NULL,
    venue             TEXT NOT NULL,
    side              TEXT NOT NULL,
    status            TEXT NOT NULL,
    order_state       TEXT NOT NULL,
    quantity          TEXT NOT NULL,
    filled_quantity   TEXT NOT NULL DEFAULT '0',
    average_price     TEXT,
    total_commission  TEXT,
    no_fill_reason    TEXT,
    reasons           TEXT NOT NULL DEFAULT '[]',
    mark              TEXT,
    simulated         INTEGER NOT NULL DEFAULT 1,
    environment       TEXT NOT NULL DEFAULT 'PAPER',
    at                TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_paper_order_at      ON paper_order (at DESC);
CREATE INDEX IF NOT EXISTS ix_paper_order_account ON paper_order (account_id);

CREATE TABLE IF NOT EXISTS paper_fill (
    fill_id              TEXT PRIMARY KEY,
    order_id             TEXT NOT NULL,
    instrument_id        TEXT NOT NULL,
    venue                TEXT NOT NULL,
    side                 TEXT NOT NULL,
    quantity             TEXT NOT NULL,
    price                TEXT NOT NULL,
    commission           TEXT NOT NULL,
    currency             TEXT NOT NULL,
    reference_price      TEXT NOT NULL,
    bid_at_fill          TEXT,
    ask_at_fill          TEXT,
    quote_source         TEXT NOT NULL,
    quote_observed_at    TEXT,
    latency_ms           INTEGER NOT NULL DEFAULT 0,
    slippage_bps_applied TEXT NOT NULL DEFAULT '0',
    simulated            INTEGER NOT NULL DEFAULT 1,
    filled_at            TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_paper_fill_order ON paper_fill (order_id);
CREATE INDEX IF NOT EXISTS ix_paper_fill_at    ON paper_fill (filled_at DESC);
"""

# 0008: a durable reset boundary for the paper blotter (F-47, D-063). The comment prose below carries
# no semicolons on purpose — `Migration.statements` counts semicolons, the defect F-27 records and D-056
# ruled not to fix, so a comment that used them would inflate this migration's own count the way 0003's
# and 0004's are inflated. Written clean, 0008 records 3 and applies 3.
_PAPER_RESET = """
-- 0008: a durable reset boundary for the paper blotter (F-47, D-063).
--
-- F-47: making the blotter durable in 0007 turned a non-question into a finding. The account is a
-- projection and the blotter is the record, so a reset that replaced the projection and appended
-- nothing left the two in permanent disagreement — rebuild_from_fills over the surviving rows
-- reproduced the pre-reset account, and the only thing that said a reset had intervened was the
-- projection's own created_at, which is in-process and dies on restart. Deleting the rows was
-- rejected: a control that returned capital by destroying the evidence of what it returned from
-- could not be audited.
--
-- So the boundary is recorded instead, append-only, in the blotter that is the system of record. A
-- reset appends one paper_reset row, and a rebuild replays only the fills whose filled_at is later
-- than the latest boundary — the inference the finding named, made explicit and durable. No column on
-- paper_order or paper_fill is altered: the record tables stay exactly as 0007 wrote them, and the
-- boundary is a new fact beside them rather than a rewrite of them.
--
-- epoch is a monotonic counter (reset 1, 2, 3) so the boundary is countable and publishable, and it is
-- what last_paper_reset orders by — a real column rather than rowid, so this table needs no row_order
-- surrogate and stays out of the six tables that carry one. The filter itself rides on reset_at
-- against paper_fill.filled_at, both TEXT ISO-UTC and lexicographically ordered, the same
-- representation 0007 stores every timestamp in. starting_cash is TEXT for the same byte-identical
-- decimal reason as the rest of the blotter, so a reset records the capital it returned to verbatim.
CREATE TABLE IF NOT EXISTS paper_reset (
    reset_id      TEXT PRIMARY KEY,
    account_id    TEXT NOT NULL,
    epoch         INTEGER NOT NULL,
    starting_cash TEXT NOT NULL,
    currency      TEXT NOT NULL,
    reset_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_paper_reset_account ON paper_reset (account_id);
CREATE INDEX IF NOT EXISTS ix_paper_reset_at      ON paper_reset (reset_at DESC);
"""

_MEMORY_CONFIDENCE_BAND = """
-- 0009: the confidence band F-24 asked for, whose shape D-057's ruling 2 settled as two endpoints —
-- confidence_low and confidence_high — added beside the confidence point and not in place of it.
--
-- F-24 (Stage 8.1, docs/15 §12) is that a belief carries one confidence number where docs/10 §3.1
-- asks for confidence "as a band", and D-035 approved "beliefs as bands". Migration 0005 named these
-- two columns as what it deliberately did not add, because a band is an interval on the confidence
-- axis while valid_from and valid_until are on the time axis, so after 0005 a belief still carried
-- exactly one number. D-057's ruling 2 authorised this batch and settled the shape as two columns,
-- on §10.2's measurement that two endpoints are strictly more expressive than a width under
-- NUMERIC(6,5): a width is a magnitude and inherits the one-digit-before-the-point ceiling, so a
-- band from -9.9 to 9.9 is expressible as two endpoints and not as a width of 19.8. A width column
-- also needed a second ruling about whether it is half or full, and an unruled ambiguity in a column
-- is what docs/15 §12.8 was opened for.
--
-- Both bounds stay unbounded, which D-054 ruled for confidence and §12.2 re-confirmed for the band
-- rather than re-asking: there is no 0..1 rule, only NUMERIC(6,5)'s own magnitude ceiling and scale.
-- The writer enforces both at the boundary — confidence_text refuses a value PostgreSQL would
-- overflow or silently round — and the CHECK below enforces numeric-ness. A negative bound is
-- accepted, a bound of 9.99999 is accepted, and 10 is refused, the same envelope confidence has had.
--
-- The ordering is enforced in the writer and not in a CHECK here, on 8.5's valid_until <= valid_from
-- precedent: intelligence/memory.py refuses confidence_high at or below confidence_low, INCLUDING
-- equality, because a band whose two ends meet bounds nothing and is the point estimate docs/10 §3.1
-- calls a defect wearing two columns. A cross-column CHECK could express it, but the rule this schema
-- follows is that a relationship between two columns is the writer's to refuse — 0005 put the
-- interval's ordering there too — so a caller is told which two values disagreed rather than handed a
-- constraint violation from the database with nothing named in it.
--
-- The CHECK on each bound mirrors the one 0004 put on confidence, and for the same reason: the
-- portable target declares NUMERIC(6,5) and this schema stores every numeric as TEXT so a Decimal
-- survives as its exact string, so the CHECK is what makes the TEXT column numeric the way the
-- target's type does. It is leaky in exactly the way confidence's is — CAST('0.5abc' AS REAL) is
-- 0.5, so the CHECK admits it — and the writer is the real validator, refusing '0.5abc' because
-- Decimal will not parse it. The PostgreSQL parity test pins that the target declares no such CHECK,
-- so the divergence stays the one 0004 recorded rather than widening: SQLite guards numeric-ness
-- with a CHECK and PostgreSQL with the type, and neither DDL alone shows the whole rule.
--
-- Both are nullable with no default and no index, each on the precedent of the columns 0005 and 0006
-- added. Nullable because not every memory item is a belief with a band — an OBSERVATION has no
-- confidence and needs no interval on the confidence axis — and NULL means "no bound was stated",
-- which is not the claim "the band is the whole axis". No index because nothing queries by band yet,
-- and an index with no reader behind it is machinery nobody reads, the reasoning 0005 used to decline
-- an index on valid_until and 0006 on expires_at. memory_items() therefore still scans, and still
-- says so in its own docstring rather than leaving it to be discovered by whoever hits it.
--
-- What this migration deliberately does NOT decide, because §12.2 is explicit that 8.8 must ask it
-- rather than decide it. Adding the band leaves the existing confidence column exactly as every prior
-- migration and the writer have left it — one independently written point estimate — and changes no
-- existing row's meaning, which is the reversible posture. What confidence BECOMES now that a band
-- sits beside it is a third question with three readings (redundant and left unwritten, the midpoint
-- derived from the two ends, or a third independent claim beside the band), only one of which is
-- irreversible, and it goes to the owner on this batch's board rather than being settled in a
-- migration that can never be taken back. This is the reversible half: it adds two columns and
-- decides nothing about the third.
ALTER TABLE memory_item ADD COLUMN confidence_low TEXT
    CHECK (confidence_low IS NULL OR CAST(confidence_low AS REAL) <> 0.0
           OR confidence_low IN ('0', '0.0', '0.00', '0.000', '0.0000', '0.00000'));
ALTER TABLE memory_item ADD COLUMN confidence_high TEXT
    CHECK (confidence_high IS NULL OR CAST(confidence_high AS REAL) <> 0.0
           OR confidence_high IN ('0', '0.0', '0.00', '0.000', '0.0000', '0.00000'));
"""

MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version="0001_operational",
        description="operational state: instruments, decisions, intents, approvals, orders, "
        "fills, execution results, halt events, limit changes, projection bookkeeping",
        sql=_OPERATIONAL,
    ),
    Migration(
        version="0002_memory",
        description="intelligence memory schema (dossiers, evidence refs, memory items) — "
        "tables only; writers arrive with stages 8-10",
        sql=_MEMORY,
    ),
    Migration(
        version="0003_audit_append_only",
        description="append-only triggers on audit_log (no UPDATE, no DELETE)",
        sql=_AUDIT_APPEND_ONLY,
        requires="audit_log",
    ),
    Migration(
        version="0004_memory_fidelity",
        description="restore dossier's instrument foreign key, constrain memory_item.confidence to a "
        "numeric value, and create venue_instrument_mapping — the three places the applied schema had "
        "diverged from the portable PostgreSQL target (F-15, F-16)",
        sql=_MEMORY_FIDELITY,
        requires="dossier",
    ),
    Migration(
        version="0005_memory_beliefs",
        description="give memory_item the validity interval and change conditions F-18 asked for, and "
        "give evidence_ref a contradicts link — the columns the approved view needs and D-051 deferred "
        "to the batch that writes memory_item",
        sql=_MEMORY_BELIEFS,
        # Both tables this migration alters arrive from 0002 in one executescript, so requiring one of
        # them requires the other. `memory_item` is named because it is the table this batch is about.
        requires="memory_item",
    ),
    Migration(
        version="0006_memory_expiry",
        description="give memory_item the expires_at column F-18's second gap asked for and 0005 "
        "deliberately left out: an expiry is when this system stops serving a row, which valid_until — "
        "until when the claim holds in the world — is not",
        sql=_MEMORY_EXPIRY,
        # `memory_item` arrives from 0002, so naming it is what makes this migration deferrable and
        # *reported* rather than fatal on a backend where the intelligence tables are absent (F-20).
        requires="memory_item",
    ),
    Migration(
        version="0007_paper_ledger",
        description="give the paper trading platform a durable blotter — paper_order and paper_fill, "
        "separate from the live path's orders and fills so a simulated row can never be read as a real "
        "one, and storing every payload verbatim as TEXT so a recorded decimal or timestamp comes back "
        "byte-identical (F-44, D-060 ruling Q-7)",
        sql=_PAPER_LEDGER,
        # Requires nothing: these two tables stand alone, with no foreign key into the trading path or
        # the intelligence tables. A migration that names a requirement it does not have is deferred and
        # *reported* on a backend where that table is absent, which would leave the paper platform
        # without its ledger for a reason it has nothing to do with.
    ),
    Migration(
        version="0008_paper_reset",
        description="give the paper blotter a durable reset boundary — paper_reset, an append-only "
        "marker so a rebuild stops at the last reset instead of reproducing the pre-reset account, and "
        "so the projection can be reconciled from the record at startup (F-47, D-063)",
        sql=_PAPER_RESET,
        # Requires nothing, for the same reason 0007 does: the boundary table stands alone, references
        # the blotter only by convention (reset_at against paper_fill.filled_at) and by no foreign key,
        # so it is never deferred for a table it does not have. It lands after 0007 because forward-only
        # ordering is a property of the log, not of the subject matter.
    ),
    Migration(
        version="0009_memory_confidence_band",
        description="give memory_item the confidence band F-24 asked for and D-057's ruling 2 settled "
        "the shape of — confidence_low and confidence_high, two endpoints added beside the confidence "
        "point, both unbounded and ordered by the writer, with what confidence itself becomes left to "
        "the board rather than decided here (F-24, §12.2)",
        sql=_MEMORY_CONFIDENCE_BAND,
        # `memory_item` arrives from 0002, so naming it is what makes this migration deferrable and
        # *reported* rather than fatal on a backend where the intelligence tables are absent (F-20) —
        # the same reason 0005 and 0006 name it. It lands after 0008 because forward-only ordering is a
        # property of the log, not of the subject matter, and the band is a memory concern that happens
        # to be ruled after the paper batches.
        requires="memory_item",
    ),
)
