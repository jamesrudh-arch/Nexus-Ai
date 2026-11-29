"""The durable paper blotter: what F-44 cost, what closing it proves, and what it still does not do.

F-44 recorded that ``InMemoryPaperLedger`` was the only implementation of the ``PaperLedger`` protocol.
The cost was concrete rather than theoretical: a restart of the paper runner lost the fills, and because
``rebuild_from_fills`` reconstructs the account *from* the fills, the machine could not say what it had
done. The larger consequence was that the runner and the API were two independent paper machines sharing
their archived quotes and nothing else, so a dashboard reading ``/v1/paper`` could not show what the
runner had traded.

These tests are written against the claims the closure rests on, and each one is a claim a reader could
otherwise only take on trust:

* the blotter survives a restart of the process that wrote it;
* what comes back is **byte-identical** to what was written, not merely equal in value — because
  ``rebuild_from_fills`` parses those strings back into Decimals and a NUMERIC column would drop the
  trailing zeros that make a quantity exact (F-38);
* the account is reproducible from the surviving file alone;
* the API serves the trades this process wrote, which is the half of F-44 that is about visibility
  rather than durability;
* ``durable`` is **derived** from the store's own path, so an ephemeral store still reports ``false`` —
  a SQL ledger pointed at ``:memory:`` is not durable and saying otherwise would be F-45 one layer down;
* the runner and the API resolve one database from one derivation, so the sharing cannot drift;
* the audit chain refuses a second writer, which is why the runner passes ``audit=None`` (F-46).
"""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexus.api.app import create_app
from nexus.audit.chain import verify_chain
from nexus.audit.log import AuditLog, SecretMaterialDetected, SqliteAuditStore
from nexus.core.config import Settings
from nexus.paper.account import PaperAccount, rebuild_from_fills
from nexus.paper.engine import PaperTradingEngine
from nexus.paper.fill_model import FillModelConfig, SimulatedFillModel
from nexus.store.factory import open_operational_store
from nexus.store.operational import SqliteOperationalStore
from nexus.store.paper import SqlPaperLedger
from tests.test_paper_trading import MOMENT, intent, quote

#: Resolved from ``__file__`` rather than from the cwd, because ``tests/conftest.py``'s autouse
#: ``_isolated_cwd`` runs every test in its own tmp directory — a relative ``src/...`` path is not
#: merely fragile here, it is guaranteed to be wrong. Same convention as ``test_repo_hygiene.py``.
BACKEND = Path(__file__).resolve().parents[1]

CASH = Decimal("100000")
MARKS = {("EQ:TEST", "SIM"): Decimal("100.00")}


def build(path: str | Path, *, audit: Any = None) -> tuple[Any, SqlPaperLedger, PaperTradingEngine]:
    """One store, one ledger, one engine — the same three objects a process would construct."""
    store = SqliteOperationalStore(path, audit=audit)
    ledger = SqlPaperLedger(store)
    engine = PaperTradingEngine(
        account=PaperAccount(
            account_id="PAPER-MAIN",
            currency="USD",
            simulated_cash=CASH,
            starting_cash=CASH,
        ),
        fill_model=SimulatedFillModel(FillModelConfig()),
        ledger=ledger,
    )
    return store, ledger, engine


def trade_once(engine: PaperTradingEngine) -> Any:
    """Execute one intent against one real-shaped quote and return the result."""
    return engine.run(intent(), quote=quote(), mark=Decimal("100.00"), now=MOMENT)


class TestTheBlotterSurvivesARestart:
    """The whole point: the process that wrote it is gone and the rows are still there."""

    def test_a_new_process_on_the_same_file_finds_the_trades(self, tmp_path: Path) -> None:
        db = tmp_path / "nexus.db"
        store, ledger, engine = build(db)
        result = trade_once(engine)
        assert result.order_state.value == "FILLED", "the premise: a trade actually happened"
        before = (len(ledger.orders()), len(ledger.fills()))
        store.close()

        # Nothing is carried over but the file: a fresh store, a fresh ledger, a fresh engine.
        store2, ledger2, _ = build(db)
        assert (len(ledger2.orders()), len(ledger2.fills())) == before
        assert before[1] > 0, "a blotter that survived with nothing in it proved nothing"
        store2.close()

    def test_what_comes_back_is_byte_identical_to_what_was_written(self, tmp_path: Path) -> None:
        """Equal in value is not enough: ``rebuild_from_fills`` parses these strings as Decimals.

        A NUMERIC column would store 1.50000000 and hand back 1.5, and a TIMESTAMPTZ column would hand
        back a different representation of the moment than the one recorded. Both would make a paper
        result disagree with the audit record that describes it — F-38, still open, which is why these
        two tables store the payload verbatim as TEXT in *both* engines.
        """
        db = tmp_path / "nexus.db"
        store, ledger, engine = build(db)
        trade_once(engine)
        written_orders, written_fills = list(ledger.orders()), list(ledger.fills())
        store.close()

        store2, ledger2, _ = build(db)
        assert list(ledger2.orders()) == written_orders
        assert list(ledger2.fills()) == written_fills

        fill = written_fills[0]
        # The exact decimal string form survives, including trailing zeros a NUMERIC column would drop.
        assert isinstance(fill["quantity"], str) and isinstance(fill["price"], str)
        assert (
            Decimal(fill["price"])
            == Decimal(fill["reference_price"]) * (1 + Decimal(fill["slippage_bps_applied"]) / Decimal(10000))
            or fill["side"] == "SHORT"
        ), "slippage is applied adversely to the reference price"
        assert fill["simulated"] is True, "the label is a column, so it survives a raw SELECT"
        store2.close()

    def test_the_account_is_reproducible_from_the_surviving_file(self, tmp_path: Path) -> None:
        """The ledger is the system of record and the account a projection of it — so prove it projects.

        This is the assertion F-44's cost turned on: before, a restart could not rebuild the account
        because the fills were gone.
        """
        db = tmp_path / "nexus.db"
        store, ledger, engine = build(db)
        trade_once(engine)
        original = engine.snapshot(marks=MARKS)
        store.close()

        store2, ledger2, engine2 = build(db)
        rebuilt = rebuild_from_fills(
            account_id="PAPER-MAIN",
            fills=ledger2.fills(),
            currency="USD",
            starting_cash=CASH,
        )
        projected = rebuilt.snapshot(marks=MARKS)
        assert projected.equity == original.equity
        assert projected.net_pnl == original.net_pnl
        assert projected.fills_applied == original.fills_applied
        # And the reopened engine's own fresh account is not the projection: it starts flat, which is
        # why rebuilding from the blotter is a step something has to take rather than a free property.
        assert engine2.snapshot(marks=MARKS).fills_applied == 0
        store2.close()

    def test_the_blotter_is_append_only_in_practice_and_never_pruned(self, tmp_path: Path) -> None:
        """No cap, and that is a decision rather than an oversight.

        ``InMemoryPaperLedger`` bounds itself because a process must hold the rows; a database need not,
        and pruning a blotter destroys the ability to replay it, which is the only thing a rehearsal is
        for. Ten trades therefore leave ten rows, not the last N.
        """
        db = tmp_path / "nexus.db"
        store, ledger, engine = build(db)
        for i in range(10):
            engine.run(
                intent(intent_id=f"PPI-{i}"),
                quote=quote(),
                mark=Decimal("100.00"),
                now=MOMENT,
            )
        assert len(ledger.fills()) == 10
        store.close()

        store2, ledger2, _ = build(db)
        assert len(ledger2.fills(limit=1000)) == 10, "nothing was pruned on the way out or back in"
        assert len(ledger2.fills(limit=3)) == 3, "the limit bounds the read, not the table"
        store2.close()


class TestTheApiServesWhatThisProcessWrote:
    """The half of F-44 about visibility: one blotter, two processes, one dashboard."""

    def test_the_paper_routes_return_the_other_process_trades(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Removed rather than ignored: CI sets NEXUS_AUDIT_BACKEND=memory for the whole workflow, and
        # that rule makes every store in the process ephemeral — correctly, and with `durable` reading
        # false. This test is about the deployed configuration, where the settings' file is used.
        monkeypatch.delenv("NEXUS_AUDIT_BACKEND", raising=False)
        db = tmp_path / "nexus.db"
        store, ledger, engine = build(db)
        trade_once(engine)
        written = len(ledger.fills())
        store.close()

        cfg = Settings(database_url=f"sqlite:///{db}", paper_enabled=True)
        with TestClient(create_app(settings=cfg)) as client:
            orders = client.get("/v1/paper/orders").json()
            fills = client.get("/v1/paper/fills").json()
            platform = client.get("/v1/paper").json()

        order_rows = orders["orders"] if isinstance(orders, dict) else orders
        fill_rows = fills["fills"] if isinstance(fills, dict) else fills
        assert len(order_rows) == 1 and len(fill_rows) == written
        assert fill_rows[0]["simulated"] is True
        assert platform["engine"]["ledger"]["durable"] is True
        assert platform["engine"]["ledger"]["fills"] == written

    def test_the_api_platform_is_still_unfed_and_says_so(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("NEXUS_AUDIT_BACKEND", raising=False)
        """Sharing a blotter is not sharing a feed, and the page must not imply otherwise (F-45).

        The API can now *show* the runner's trades. Its own loop still has no feeder in its process,
        which is the deliberate two-process shape — so the disclosure F-45 added stays true and stays
        published beside the newly-durable ledger.
        """
        db = tmp_path / "nexus.db"
        cfg = Settings(database_url=f"sqlite:///{db}", paper_enabled=True)
        with TestClient(create_app(settings=cfg)) as client:
            platform = client.get("/v1/paper").json()
        assert platform["feed_state"] == "NO_FEED_IN_THIS_PROCESS"
        assert platform["engine"]["ledger"]["durable"] is True


class TestDurabilityIsDerivedRatherThanAsserted:
    """A SQL ledger pointed at ``:memory:`` is not durable, and must not claim to be."""

    def test_an_in_memory_store_reports_durable_false(self) -> None:
        ledger = SqlPaperLedger(SqliteOperationalStore(":memory:"))
        described = ledger.describe()
        assert described["backend"] == "sql"
        assert described["durable"] is False, (
            "the class is a SQL ledger, but this store is destroyed when its connection closes; "
            "claiming durability here is the F-45 defect one layer down"
        )
        assert described["path"] == ":memory:"

    def test_a_file_store_reports_durable_true_with_its_path(self, tmp_path: Path) -> None:
        store = SqliteOperationalStore(tmp_path / "nexus.db")
        described = SqlPaperLedger(store).describe()
        assert described["durable"] is True
        assert described["path"] == str(tmp_path / "nexus.db")
        store.close()

    def test_the_ephemeral_audit_backend_makes_the_derivation_say_false(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """CI sets ``NEXUS_AUDIT_BACKEND=memory``, so the flag has to follow that rather than the URL.

        The settings ask for a file; the environment asks for an ephemeral process. A hardcoded
        ``durable: true`` would report the file the settings named and not the store that was opened.
        """
        monkeypatch.setenv("NEXUS_AUDIT_BACKEND", "memory")
        cfg = Settings(database_url=f"sqlite:///{tmp_path / 'nexus.db'}")
        store = open_operational_store(cfg)
        assert store.path == ":memory:"
        assert SqlPaperLedger(store).describe()["durable"] is False
        assert not (tmp_path / "nexus.db").exists(), "no file was created for an ephemeral backend"
        store.close()

    def test_counts_come_from_a_count_and_not_from_fetching_the_blotter(self, tmp_path: Path) -> None:
        """``describe()`` is served on every status read, so its cost must not grow with the history."""
        store, ledger, engine = build(tmp_path / "nexus.db")
        trade_once(engine)
        described = ledger.describe()
        assert (described["orders"], described["fills"]) == (1, 1)
        assert store.paper_counts() == (1, 1)
        store.close()


class TestTheTwoProcessesResolveOneDatabase:
    """The sharing is a property of one derivation, not of two that happen to agree."""

    def test_the_factory_and_the_api_name_the_same_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("NEXUS_AUDIT_BACKEND", raising=False)
        db = tmp_path / "shared.db"
        cfg = Settings(database_url=f"sqlite:///{db}")

        with TestClient(create_app(settings=cfg)) as client:
            persistence = client.get("/v1/status").json()["persistence"]

        runner_store = open_operational_store(cfg)
        assert runner_store.path == persistence["path"] == str(db)
        assert persistence["ephemeral"] is False
        runner_store.close()

    def test_the_runner_module_opens_its_ledger_through_that_factory(self) -> None:
        """A structural check, because the claim is about which function the runner calls.

        If ``run()`` ever grew its own derivation, the two processes could drift onto different files
        while both kept starting, kept reporting healthy and kept serving results — which is how a
        shared-store claim usually dies. Naming the factory in the source is what makes that an edit a
        reviewer sees rather than a bug a deployment finds.
        """
        source = (BACKEND / "src" / "nexus" / "paper" / "runner.py").read_text(encoding="utf-8")
        assert "from nexus.store.factory import open_operational_store" in source
        assert "SqlPaperLedger(store)" in source
        assert "audit=None" not in source or "open_operational_store(settings)" in source, (
            "the store is opened without an audit log, and the reason is F-46"
        )

    def test_the_new_migration_is_applied_on_both_sides_of_the_derivation(self, tmp_path: Path) -> None:
        store = SqliteOperationalStore(tmp_path / "nexus.db")
        applied = [row.version for row in store.migrations.applied] if store.migrations else []
        assert "0007_paper_ledger" in applied
        tables = {
            row[0]
            for row in sqlite3.connect(tmp_path / "nexus.db").execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"paper_order", "paper_fill"} <= tables
        store.close()


class TestTheChainRefusesASecondWriter:
    """F-46, measured rather than reasoned: why the runner passes ``audit=None``."""

    def test_two_audit_logs_booted_together_cannot_both_append(self, tmp_path: Path) -> None:
        db = tmp_path / "audit.db"
        first = AuditLog(SqliteAuditStore(db))
        second = AuditLog(SqliteAuditStore(db))

        first.record("paper.executed", {"order_id": "PO-A"})
        with pytest.raises(sqlite3.IntegrityError, match="audit_log.seq"):
            second.record("paper.executed", {"order_id": "PO-B"})

        # The refusal leaves one record and a chain that still verifies: the constraint protected the
        # history instead of letting two writers each compute a child of the same parent.
        on_disk = SqliteAuditStore(db).read_all()
        assert [record.seq for record in on_disk] == [1]
        assert verify_chain(on_disk) == []

    def test_the_runner_therefore_writes_rows_and_not_chain_entries(self, tmp_path: Path) -> None:
        """The blotter is ordinary rows, so sharing it is safe where sharing the chain is not."""
        db = tmp_path / "nexus.db"
        store, ledger, engine = build(db)  # no audit log, exactly as `run()` opens it
        trade_once(engine)
        assert len(ledger.fills()) == 1
        tables = {
            row[0]
            for row in sqlite3.connect(db).execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "audit_log" not in tables, (
            "this process created no audit log at all, so it cannot have written to one"
        )
        store.close()


class TestTheBlotterIsNotTheLiveTables:
    """A simulated row must never be readable as a real one — the reason these tables exist."""

    def test_the_live_orders_and_fills_tables_stay_empty(self, tmp_path: Path) -> None:
        db = tmp_path / "nexus.db"
        store, _, engine = build(db)
        trade_once(engine)
        conn = sqlite3.connect(db)
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM paper_order").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM paper_fill").fetchone()[0] == 1
        store.close()

    def test_the_live_tables_have_no_simulated_column_to_distinguish_one(self, tmp_path: Path) -> None:
        """The structural fact that makes storing paper rows there unreadable rather than merely untidy.

        Neither live table can say "this was simulated", and both reference ``trade_intent``, which the
        paper path never writes. So a simulated order among real ones could not be told from them by
        any query — and a blotter that can be misread as live is worse than no blotter.
        """
        db = tmp_path / "nexus.db"
        store = SqliteOperationalStore(db)
        conn = sqlite3.connect(db)
        for table in ("orders", "fills"):
            columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}  # noqa: S608
            assert "simulated" not in columns, f"{table} cannot label a row as simulated"
            assert "environment" not in columns, f"{table} cannot label a row's environment"
        for table in ("paper_order", "paper_fill"):
            columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}  # noqa: S608
            assert {"simulated", "instrument_id", "venue", "side"} <= columns
        store.close()

    def test_every_paper_row_carries_its_label(self, tmp_path: Path) -> None:
        store, ledger, engine = build(tmp_path / "nexus.db")
        trade_once(engine)
        for order in ledger.orders():
            assert order["simulated"] is True
            assert order["environment"] == "PAPER"
        for fill in ledger.fills():
            assert fill["simulated"] is True
        store.close()


class TestResetDoesNotDeleteTheRecord:
    """F-47 (D-063): a reset moves the projection, leaves the record alone, and appends a boundary.

    Before Stage 11.1 the disagreement was invisible — the account and the blotter were both in-process
    and both were cleared together. Making the blotter durable turned it into something a test could
    state; the boundary marker is what closes it. These tests now assert that a reset is recorded in the
    blotter, that the marker survives a restart and increments, that a rebuild which respects the
    boundary reproduces the post-reset account rather than the pre-reset one, and that a new process
    reconciles the projection from the record instead of showing a fresh account beside a full blotter.
    The rows are still never deleted — the marker bounds them, it does not prune them — which is the
    alternative this design rejected, because a control that destroyed the evidence of what it returned
    capital from could not be audited.
    """

    def test_the_route_reports_what_it_retained(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("NEXUS_AUDIT_BACKEND", raising=False)
        db = tmp_path / "nexus.db"
        store, ledger, engine = build(db)
        trade_once(engine)
        fills_written = len(ledger.fills())
        store.close()

        cfg = Settings(database_url=f"sqlite:///{db}", paper_enabled=True)
        with TestClient(create_app(settings=cfg)) as client:
            assert len(client.get("/v1/paper/fills").json()["fills"]) == fills_written
            response = client.post("/v1/paper/reset").json()
            after = client.get("/v1/paper/fills").json()["fills"]

        assert response["reset"] is True
        retained = response["blotter_retained"]
        assert retained == {
            "orders": 1,
            "fills": fills_written,
            "orders_before_reset": 1,
            "fills_before_reset": fills_written,
            "deleted": 0,
        }, "the reset deleted nothing and says so in numbers rather than in prose"
        assert len(after) == fills_written, "the blotter is still served after the reset"
        assert Decimal(response["account"]["simulated_cash"]) == CASH, "the projection did move"
        assert response["account"]["fills_applied"] == 0
        # F-47 (D-063): the reset appended a durable boundary marker and the route publishes it, so the
        # marker is visible rather than something a caller has to know to look for in `paper_reset`.
        assert response["reset_boundary"]["epoch"] == 1, "the first reset is epoch 1"
        assert response["reset_boundary"]["reset_at"], "and it carries the instant a rebuild replays after"

    def test_a_reset_writes_a_durable_boundary_and_a_rebuild_stops_at_it(self, tmp_path: Path) -> None:
        """F-47 fixed (D-063): the reset appends a marker, so a rebuild that respects the boundary
        reproduces the *post*-reset account instead of the pre-reset one.

        This test replaced one named ``...reproduces_the_pre_reset_account``, which asserted the
        disagreement was permanent. It was not wrong when written — that was the behaviour Stage 11.1
        shipped — but leaving it green after the boundary landed would have been a test whose name lied
        about the code beside it. The rows are still never deleted: a rebuild over *all* of them still
        reproduces the old account, which is exactly why the boundary has to be read rather than the
        blotter pruned. The marker turns a permanent disagreement into a boundary a rebuild stops at.
        """
        db = tmp_path / "nexus.db"
        store, ledger, engine = build(db)
        trade_once(engine)
        before_reset = engine.snapshot(marks=MARKS)
        engine.reset()
        after_reset = engine.snapshot(marks=MARKS)
        assert after_reset.fills_applied == 0 and after_reset.equity == CASH

        # The boundary is durable and in the record, not inferred from the projection's created_at.
        boundary = ledger.last_reset(account_id="PAPER-MAIN")
        assert boundary is not None, "the reset appended a marker to the blotter"
        assert boundary["epoch"] == 1, "the first reset is epoch 1"
        assert boundary["starting_cash"] == str(CASH), "and records the capital it returned to, verbatim"

        # A rebuild over ALL fills still reproduces the old account — the rows were not deleted.
        rebuilt_all = rebuild_from_fills(
            account_id="PAPER-MAIN", fills=ledger.fills(), currency="USD", starting_cash=CASH
        ).snapshot(marks=MARKS)
        assert rebuilt_all.equity == before_reset.equity, "the blotter still holds the pre-reset fills"

        # A rebuild that STOPS AT the boundary reproduces the reset account: the one fill predates the
        # marker, so nothing survives it and the rebuilt account is the fresh one the reset produced.
        since = [f for f in ledger.fills() if str(f["filled_at"]) > str(boundary["reset_at"])]
        assert since == [], "the pre-reset fill is earlier than the boundary, so it is not replayed"
        rebuilt_since = rebuild_from_fills(
            account_id="PAPER-MAIN", fills=since, currency="USD", starting_cash=CASH
        ).snapshot(marks=MARKS)
        assert rebuilt_since.equity == after_reset.equity, "the boundary lets the rebuild stop at the reset"
        store.close()

    def test_the_boundary_survives_a_restart_and_the_epoch_increments(self, tmp_path: Path) -> None:
        """The marker is in the record, so a new process reads the same boundary and the next reset is
        epoch 2 — the count is durable rather than a number this process happens to remember, which is
        the whole reason the boundary lives in the blotter and not on the in-process projection."""
        db = tmp_path / "nexus.db"
        store, ledger, engine = build(db)
        engine.reset()
        assert ledger.last_reset(account_id="PAPER-MAIN")["epoch"] == 1
        store.close()

        store2, ledger2, engine2 = build(db)
        assert ledger2.last_reset(account_id="PAPER-MAIN")["epoch"] == 1, "the boundary survived the restart"
        engine2.reset()
        assert ledger2.last_reset(account_id="PAPER-MAIN")["epoch"] == 2, "the second reset increments"
        store2.close()

    def test_a_new_process_reconciles_the_projection_from_the_blotter(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """F-47's user-visible half: before, a restart showed a fresh ``100000 / 0 fills`` account beside
        a full blotter, because the projection was never reconciled with the record. Now
        ``build_paper_platform`` rebuilds it from the durable fills, so the account a dashboard renders
        reflects the blotter rather than contradicting it."""
        monkeypatch.delenv("NEXUS_AUDIT_BACKEND", raising=False)
        db = tmp_path / "nexus.db"
        store, ledger, engine = build(db)
        trade_once(engine)
        fills_written = len(ledger.fills())
        expected_cash = engine.snapshot(marks=MARKS).simulated_cash
        assert fills_written > 0 and expected_cash != CASH, "the premise: a trade moved the cash"
        store.close()

        cfg = Settings(database_url=f"sqlite:///{db}", paper_enabled=True)
        with TestClient(create_app(settings=cfg)) as client:
            account = client.get("/v1/paper/account").json()

        assert account["fills_applied"] == fills_written, "the projection reflects the record, not a fresh 0"
        assert Decimal(account["simulated_cash"]) == expected_cash, "and reconciles to the writer's cash"


class TestTheLedgerSatisfiesTheProtocol:
    """The engine talks to a Protocol, so the SQL implementation has to answer the same shape."""

    def test_the_four_protocol_methods_behave_like_the_in_memory_ones(self, tmp_path: Path) -> None:
        from nexus.paper.engine import InMemoryPaperLedger

        db = tmp_path / "nexus.db"
        store, sql_ledger, engine = build(db)
        memory = InMemoryPaperLedger()

        result = trade_once(engine)
        for order in sql_ledger.orders():
            memory.record_order(order)
        for fill in sql_ledger.fills():
            memory.record_fill(fill)

        # Same rows, same order, same payload shape — the caller cannot tell which one it holds.
        assert memory.orders() == sql_ledger.orders()
        assert memory.fills() == sql_ledger.fills()
        assert result.order_state.value == "FILLED"
        store.close()

    def test_a_write_without_an_id_is_refused_rather_than_invented(self, tmp_path: Path) -> None:
        from nexus.store.operational import PersistenceError

        store = SqliteOperationalStore(tmp_path / "nexus.db")
        ledger = SqlPaperLedger(store)
        with pytest.raises(PersistenceError, match="order_id"):
            ledger.record_order({"instrument_id": "EQ:TEST"})
        with pytest.raises(PersistenceError, match="fill_id"):
            ledger.record_fill({"order_id": "PO-1"})
        assert store.paper_counts() == (0, 0), "a refused write left nothing behind"
        store.close()

    def test_a_payload_carrying_a_credential_key_is_refused(self, tmp_path: Path) -> None:
        """``assert_no_secrets`` guards every other writer in the store; the blotter is not exempt.

        The value is deliberately **not** secret-shaped, and that is the point rather than a shortcut.
        `assert_no_secrets` refuses on the *key name* — `audit/log.py`'s `_FORBIDDEN_KEY` matches
        `api[_-]?key`, `token`, `password` and the rest before it ever looks at a value — so a
        credential-shaped literal would prove nothing this does not. It would also fail the build:
        gitleaks' generic-api-key rule fires on a credential-ish key paired with a value of ten or more
        characters and Shannon entropy above 3.5, and the first version of this test used a twelve
        character alphanumeric string whose entropy is 3.585, which is exactly the kind of fabricated
        fixture a scanner cannot distinguish from a real leak. `.gitleaks.toml` allowlists three paths
        and `test_repo_hygiene.py::TestSecretScanningIsNotWeakened` pins that set, so widening it for a
        test that does not need the shape would have reduced coverage to buy nothing. The house pattern
        for the cases that *do* need the shape is to assemble it from fragments — see
        `test_evidence_writer.py`'s `"AKIA" + "A" * 16`.
        """
        store = SqliteOperationalStore(tmp_path / "nexus.db")
        ledger = SqlPaperLedger(store)
        with pytest.raises(SecretMaterialDetected, match="forbidden key"):
            ledger.record_order({"order_id": "PO-1", "api_key": "nope"})
        assert store.paper_counts() == (0, 0), "the refused write left nothing behind"
        store.close()
