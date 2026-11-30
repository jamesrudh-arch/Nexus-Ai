"""The operational chain, end to end: one observation becomes a paper fill — or a gated refusal.

This is the rehearsal the owner asked for, assembled from the pieces the previous batches built and
run in a *single* process, which is the only shape F-46 permits to both trade and write the audit
chain: two processes may share a database but may not both append to the chain, so the fed runner
writes the blotter and the API keeps the chain, and a process that does the whole chain at once is
the one place a candidate can be researched, verified and executed without a second writer colliding
on ``audit_log.seq``.

The chain asserted here is the one ``docs/12`` §1.3's A-08 requires and the paper platform was built
without: **data** (a real top-of-book observation) → **intelligence** (a dossier, the evidence, a
belief, a candidate thesis — all four writers, all real rows) → the **sufficiency meter** (stage 10.2's
closed vocabulary, written by the pipeline and read by V1) → the **three gates** (V1 evidence and data
sufficiency, V2 risk and mandate, V3 execution safety) → **paper execution** (the engine fills the
verified intent against the real quote) → the **blotter** (the fill is durable and the account moves).

And the negative, which is the whole point of A-08: a candidate whose dossier reads ``INSUFFICIENT``
is ended by V1 and **never reaches the engine** — no intent, no fill, no position, an empty blotter.
Intelligence does not reach execution except through the gates, and this proves the gates stop it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from nexus.audit.log import AuditLog, SqliteAuditStore
from nexus.core.environment import EnvironmentState
from nexus.data.freshness import DataStatus
from nexus.data.records import QuoteRecord
from nexus.domain.decision import DecisionVerb
from nexus.execution.verification import VerificationEngine, VerificationStage
from nexus.instruments.projection import project_master
from nexus.instruments.registry import InstrumentRegistry
from nexus.instruments.seed import seed_master
from nexus.intelligence.dossier import SUFFICIENCY_INSUFFICIENT, SUFFICIENCY_SUFFICIENT
from nexus.intelligence.pipeline import DecisionPipeline
from nexus.paper.account import PaperAccount
from nexus.paper.engine import PaperTradingEngine
from nexus.risk.portfolio import PortfolioSnapshot
from nexus.store.operational import SqliteOperationalStore

MOMENT = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
BTC_PERP = "INS-BTC-USDT-USDT"
EXPIRY = "2026-11-28T12:05:00+00:00"


@dataclass(frozen=True)
class StubSizing:
    approved: bool
    quantity: Decimal = Decimal("0")
    reasons: tuple[str, ...] = ()

    def to_audit_payload(self) -> dict[str, Any]:
        return {"approved": self.approved, "quantity": str(self.quantity), "reasons": list(self.reasons)}


class StubRiskEngine:
    """V2's sizing slot. The risk engine has its own suite; here it approves a fixed size so the chain
    — not the position arithmetic — is what is under test."""

    def __init__(self, result: StubSizing) -> None:
        self._result = result
        self.calls: list[tuple[Any, Any]] = []

    def evaluate(self, request: Any, portfolio: Any) -> StubSizing:
        self.calls.append((request, portfolio))
        return self._result


@dataclass(frozen=True)
class OperationalBot:
    """One process holding the whole chain: the store and audit it writes, the engine it executes on,
    and the pipeline that connects an observation to a verified intent."""

    audit: AuditLog
    store: SqliteOperationalStore
    engine: PaperTradingEngine
    pipeline: DecisionPipeline

    def observe(
        self,
        quote: QuoteRecord,
        *,
        sufficiency: str = SUFFICIENCY_SUFFICIENT,
        action_verb: DecisionVerb = DecisionVerb.ACCEPT,
    ) -> Any:
        """Run one observation through the chain and, only if the gates verify it, execute it."""
        proposed = self.pipeline.propose(
            instrument_id=quote.instrument_id,
            venue=quote.venue,
            action_verb=action_verb,
            side="LONG",
            quote=quote,
            observed_at=quote.observed_at or MOMENT,
            retrieved_at=quote.observed_at or MOMENT,
            source=quote.source,
            locator="https://www.okx.com/api/v5/market/ticker",
            rationale="BTC-PERP basis widening into the US session; momentum favours a long.",
            uncertainty="one minute of ticker data, so the regime is unknown",
            sufficiency=sufficiency,
            sufficiency_basis="one okx ticker, LIVE" if sufficiency == SUFFICIENCY_SUFFICIENT else "",
            sufficiency_target="V1 evidence and data sufficiency for a paper candidate"
            if sufficiency == SUFFICIENCY_SUFFICIENT
            else "",
            confidence=Decimal("0.82"),
            belief_body="BTC-PERP momentum favours a long into the US session.",
            belief_change_conditions="a funding flip or a crossed book supersedes this",
            data_status=DataStatus.LIVE,
            evidence_payload={"bid": str(quote.bid), "ask": str(quote.ask)},
            portfolio=PortfolioSnapshot(
                equity_usd=self.engine.account.equity(),
                cash_available_usd=self.engine.account.simulated_cash,
                source="PAPER",
                complete=True,
            ),
            protective_stop=Decimal("95"),
            exit_plan="protective stop at 95",
            expires_at=EXPIRY,
            now=quote.observed_at or MOMENT,
        )
        if proposed.intent is None:
            return proposed
        # The gates verified the candidate, so the engine's own sizing and data-quality inputs are the
        # verdicts V2 and V1 already returned — passed through rather than recomputed, because a second
        # opinion here would be a gate the verification engine did not run.
        execution = self.engine.run(
            proposed.intent,
            quote=quote,
            mark=quote.last,
            sizing_ok=True,
            data_quality_ok=True,
            now=quote.observed_at or MOMENT,
        )
        return proposed, execution


def _bot(
    tmp_path: Path, *, risk: StubSizing = StubSizing(approved=True, quantity=Decimal("0.5"))
) -> OperationalBot:
    path = tmp_path / "nexus.db"
    audit = AuditLog(SqliteAuditStore(path))
    store = SqliteOperationalStore(path, audit=audit)
    registry = InstrumentRegistry()
    seed_master(registry)
    project_master(registry, audit=audit, store=store)
    engine = PaperTradingEngine(account=PaperAccount(account_id="PAPER-MAIN"), audit=audit)
    verifier = VerificationEngine(
        store=store,
        audit=audit,
        environment=EnvironmentState.PAPER,
        risk_engine=StubRiskEngine(risk),
    )
    pipeline = DecisionPipeline(audit=audit, store=store, verifier=verifier)
    return OperationalBot(audit=audit, store=store, engine=engine, pipeline=pipeline)


def _quote(price: str = "100") -> QuoteRecord:
    last = Decimal(price)
    return QuoteRecord(
        instrument_id=BTC_PERP,
        venue="OKX",
        venue_symbol="BTC-USDT-SWAP",
        bid=last - Decimal("0.5"),
        ask=last + Decimal("0.5"),
        last=last,
        observed_at=MOMENT,
        venue_timestamp=MOMENT,
        source="okx-public",
    )


class TestOneObservationBecomesAPaperFill:
    def test_the_whole_chain_runs_and_the_account_moves(self, tmp_path: Path) -> None:
        bot = _bot(tmp_path)
        proposed, execution = bot.observe(_quote())

        # Intelligence: all four writers produced real rows, readable from the store.
        assert bot.store.get_dossier(proposed.dossier_id) is not None
        assert bot.store.get_evidence_ref(proposed.evidence_id) is not None
        assert proposed.memory_id is not None and bot.store.get_memory_item(proposed.memory_id) is not None
        assert bot.store.get_decision(proposed.decision_id) is not None

        # The gates: all three ran and passed, and produced a verified paper intent.
        assert proposed.passed is True
        assert proposed.verification.stages_run == (
            VerificationStage.V1,
            VerificationStage.V2,
            VerificationStage.V3,
        )
        assert proposed.intent is not None and proposed.intent.environment == "PAPER"

        # Execution: the engine filled the verified intent against the real quote.
        assert not execution.refused
        assert execution.filled_quantity == Decimal("0.5")
        assert execution.simulated is True and execution.environment == "PAPER"

        # Blotter: the fill is durable and the account now holds the position.
        assert len(bot.engine.fills()) == 1
        position = bot.engine.account.position(BTC_PERP, "OKX")
        assert position is not None and position.quantity == Decimal("0.5")

    def test_every_step_landed_in_the_one_audit_chain(self, tmp_path: Path) -> None:
        bot = _bot(tmp_path)
        bot.observe(_quote())
        events = [record.event_type for record in bot.audit.records()]
        for expected in (
            "dossier.opened",
            "evidence.recorded",
            "memory.recorded",
            "decision.recorded",
            "verification.completed",
            "paper.executed",
        ):
            assert expected in events, f"the chain audited {events}; {expected} is missing"

    def test_the_fill_carries_the_real_quote_it_executed_against(self, tmp_path: Path) -> None:
        """D-059 §1: the platform executes against real observed quotes and never manufactures a price,
        and D-059 §6: costs are modelled adversely. A MARKET buy fills at the real ask plus slippage and
        commission — at or above the ask, never at an invented mid and never better than the real book."""
        bot = _bot(tmp_path)
        bot.observe(_quote("100"))
        fill = bot.engine.fills()[0]
        price = Decimal(str(fill["price"]))
        assert Decimal("100.5") <= price <= Decimal("101.5"), "the real ask (100.5) plus adverse cost"
        assert fill["simulated"] is True
        assert Decimal(str(fill["commission"])) > 0, "a fill is never free"


class TestAnInsufficientCandidateNeverReachesExecution:
    def test_v1_ends_it_and_the_engine_is_never_called(self, tmp_path: Path) -> None:
        """A-08's whole point: a candidate the gates fail produces no intent, so there is nothing for the
        engine to run. The blotter stays empty and the account holds nothing — intelligence did not reach
        execution, because the only road there goes through V1, V2 and V3."""
        bot = _bot(tmp_path)
        proposed = bot.observe(_quote(), sufficiency=SUFFICIENCY_INSUFFICIENT)

        # `observe` returns the bare proposal when the gates produced no intent — the engine never ran.
        assert not isinstance(proposed, tuple)
        assert proposed.passed is False
        assert proposed.verification.stages_run == (VerificationStage.V1,)
        assert proposed.intent is None
        assert any("EVIDENCE_INSUFFICIENT" in code for code in proposed.reason_codes)

        # The research case is still recorded — a refused candidate is a durable outcome, not a discard —
        # but nothing executed.
        assert bot.store.get_dossier(proposed.dossier_id) is not None
        assert bot.engine.fills() == []
        assert bot.engine.account.position(BTC_PERP, "OKX") is None

    def test_a_risk_engine_that_refuses_also_stops_before_execution(self, tmp_path: Path) -> None:
        refused = StubSizing(approved=False, reasons=("RISK_PER_TRADE_EXCEEDED:over the per-trade limit",))
        bot = _bot(tmp_path, risk=refused)
        proposed = bot.observe(_quote())
        assert not isinstance(proposed, tuple)
        assert proposed.passed is False
        assert proposed.verification.stages_run == (VerificationStage.V1, VerificationStage.V2)
        assert bot.engine.fills() == []

    def test_the_refusal_is_audited_beside_the_research_that_produced_it(self, tmp_path: Path) -> None:
        bot = _bot(tmp_path)
        bot.observe(_quote(), sufficiency=SUFFICIENCY_INSUFFICIENT)
        events = [record.event_type for record in bot.audit.records()]
        assert "verification.completed" in events
        assert "paper.executed" not in events, "nothing executed, so nothing is blotted"
        verdict = next(r for r in bot.audit.records() if r.event_type == "verification.completed")
        assert verdict.payload["passed"] is False
