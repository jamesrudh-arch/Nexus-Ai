-- NEXUS paper trading ledger (Stage 11.1, PostgreSQL target)
-- Mirror of migration 0007_paper_ledger in nexus/store/schema.py (SQLite), which is the one applied by
-- the runner today. Declared here on the same terms as every other table in this directory: the
-- PostgreSQL target states the end state, the SQLite side walks to it through a numbered migration, and
-- `tests/test_schema_fidelity.py` fails if the two diverge anywhere that is not written down.
--
-- These are the paper platform's blotter, and F-44 is why they exist. `InMemoryPaperLedger` was the only
-- implementation, so a restart lost the fills — and because `rebuild_from_fills` reconstructs the account
-- from them, it lost the ability to say what the machine had done at all. The larger consequence was that
-- the runner and the API were two independent paper machines sharing their archived quotes and nothing
-- else: a dashboard reading `/v1/paper` could not show the runner's trades, because the runner's trades
-- were in the runner's memory. One ledger, two processes, one blotter.
--
-- **Why not the `orders` and `fills` tables this file already declares.** Those belong to the live
-- trading path: they carry `venue_order_id`, `venue_trade_id`, `is_maker` and `funding_quote`, and they
-- reference `trade_intent`, which the paper path never writes. Neither has a `simulated` column, so a
-- simulated order stored among real ones could not be distinguished from them by any query — and a
-- blotter that can be misread as live is worse than no blotter. Every row here carries `simulated` and
-- `environment`, so the label survives a raw SELECT by whoever writes the next query.
--
-- **Why TEXT rather than NUMERIC and TIMESTAMPTZ, against this schema's own convention.** The contract of
-- `PaperLedger` is that `orders()` and `fills()` return what `record_order` and `record_fill` were given:
-- the engine's payload is already the exact decimal string form (`to_audit_payload`,
-- `SimulatedFill.to_dict`), and `rebuild_from_fills` parses those strings back into Decimals. NUMERIC
-- would drop trailing zeros — F-38, still open — so a quantity recorded as 1.50000000 could come back as
-- 1.5 and fail a byte-identical comparison against the audit record that recorded it. TIMESTAMPTZ would
-- hand back a different representation of the time than the one written. Storing the payload verbatim
-- keeps these two tables out of F-38's reach, which is worth more here than consistency with a convention
-- that exists to serve queries this table is never asked: nothing aggregates a blotter, it is replayed.
--
-- No foreign key from paper_fill.order_id to paper_order. Both engines would declare it identically, so
-- this is not the SQLite/PostgreSQL divergence F-35 records — it is that this server enforces what the
-- default engine does not (`PRAGMA foreign_keys` is 0 in the live SQLite store), so the guarantee would
-- differ by deployment for a log table whose rows are written by one writer in one call and are never
-- updated or deleted independently. The writer keeps the pair together; the schema does not pretend to a
-- guarantee only one engine would honour.
--
-- `row_order` is the insertion-order surrogate every table in this file carries, because a server has no
-- `rowid`: `ctid` moves under VACUUM and these primary keys embed a random uuid4, so they are not
-- monotonic. `store/pg.py` rewrites the shared `ORDER BY rowid` to this column when the catalog declares
-- it, and refuses when it does not. The ledger's read contract is "the last N in insertion order", which
-- is exactly the ordering `rebuild_from_fills` depends on to reproduce an account.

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
    simulated         BOOLEAN NOT NULL DEFAULT TRUE,
    environment       TEXT NOT NULL DEFAULT 'PAPER',
    at                TEXT NOT NULL,
    row_order         BIGINT GENERATED ALWAYS AS IDENTITY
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
    simulated            BOOLEAN NOT NULL DEFAULT TRUE,
    filled_at            TEXT NOT NULL,
    row_order            BIGINT GENERATED ALWAYS AS IDENTITY
);
CREATE INDEX IF NOT EXISTS ix_paper_fill_order ON paper_fill (order_id);
CREATE INDEX IF NOT EXISTS ix_paper_fill_at    ON paper_fill (filled_at DESC);

-- The reset boundary (migration 0008_paper_reset, F-47, D-063). A reset replaces the account, which is
-- a projection, and appends nothing to the blotter, which is the record, so across a reset the two
-- disagreed permanently and rebuild_from_fills reproduced the pre-reset account. This table is the
-- durable marker that makes the boundary explicit: a reset appends one row, and a rebuild replays only
-- the fills whose filled_at is later than the latest reset_at. It is declared on the same terms as the
-- two tables above — every value TEXT so a recorded decimal or timestamp comes back byte-identical —
-- with one deliberate difference: no row_order. last_paper_reset orders by epoch, a real monotonic
-- column, not by insertion order, so this table needs no rowid surrogate and stays out of the six
-- tables store/operational.py orders by rowid that tests/test_schema_fidelity.py pins row_order to.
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
