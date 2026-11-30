"""The decision pipeline — the four intelligence writers and the A-08 gates, wired into one chain.

Stage 11's loop turns an analyzer's verdict straight into an intent, which is the one path A-08
forbids, and the reason ``open_dossier``, ``record_evidence``, ``record_memory_item`` and
``record_thesis`` were all built, tested and left uncalled. These tests pin that the pipeline actually
calls them — that one observation writes a real dossier, a real evidence row, a real belief and a real
candidate thesis through the real store, and that the candidate then travels the three gates: a
sufficient one with live data comes back with a verified intent, and an insufficient one comes back
ended with a reason code and no intent. The rows are read back from the store, not from the result,
because a chain that only looks connected in memory while the store stays empty is the defect this
repository keeps finding.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from nexus.audit.log import AuditLog, SqliteAuditStore
from nexus.core.environment import EnvironmentState
from nexus.data.freshness import DataStatus
from nexus.domain.decision import DecisionVerb
from nexus.execution.intent import TradeIntent
from nexus.execution.verification import VerificationEngine, VerificationStage
from nexus.instruments.projection import project_master
from nexus.instruments.registry import InstrumentRegistry
from nexus.instruments.seed import seed_master
from nexus.intelligence.dossier import SUFFICIENCY_INSUFFICIENT, SUFFICIENCY_SUFFICIENT
from nexus.intelligence.pipeline import DecisionPipeline, ProposedCandidate
from nexus.store.operational import SqliteOperationalStore

MOMENT = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
BTC_PERP = "INS-BTC-USDT-USDT"
SUMMARY = "Perp basis widening into the US session; watching for a funding flip."
UNCERTAINTY = "Sixty seconds of ticker data only, so the regime is unknown."
BASIS = "one okx ticker and one order-book snapshot, both LIVE"
TARGET = "V1 evidence and data sufficiency for a research case, not for a trade"
BELIEF = "BTC-PERP basis is widening; momentum favours a long into the US session."
EXPIRY = "2026-11-28T13:00:00+00:00"


@dataclass(frozen=True)
class StubQuote:
    bid: Decimal | None = Decimal("99")
    ask: Decimal | None = Decimal("101")
    last: Decimal | None = Decimal("100")

    @property
    def mid(self) -> Decimal | None:
        if self.bid is not None and self.ask is not None:
            return (self.bid + self.ask) / 2
        return None


@dataclass(frozen=True)
class StubSizing:
    approved: bool
    quantity: Decimal = Decimal("0")
    reasons: tuple[str, ...] = ()

    def to_audit_payload(self) -> dict[str, Any]:
        return {"approved": self.approved, "quantity": str(self.quantity), "reasons": list(self.reasons)}


class StubRiskEngine:
    def __init__(self, result: StubSizing) -> None:
        self._result = result
        self.calls: list[tuple[Any, Any]] = []

    def evaluate(self, request: Any, portfolio: Any) -> StubSizing:
        self.calls.append((request, portfolio))
        return self._result


@dataclass(frozen=True)
class StubGateResult:
    status: DataStatus


class StubDataGate:
    """Stands in for ``DataQualityGate``: hands back a fixed status so the pipeline's use of it is what
    is tested, not the freshness arithmetic the gate has its own suite for."""

    def __init__(self, status: DataStatus) -> None:
        self._status = status
        self.seen: list[Any] = []

    def check_quote(self, quote: Any) -> StubGateResult:
        self.seen.append(quote)
        return StubGateResult(self._status)


APPROVED = StubSizing(approved=True, quantity=Decimal("0.5"))
PORTFOLIO = object()


def _booted(tmp_path: Path) -> tuple[AuditLog, SqliteOperationalStore]:
    path = tmp_path / "nexus.db"
    audit = AuditLog(SqliteAuditStore(path))
    store = SqliteOperationalStore(path, audit=audit)
    registry = InstrumentRegistry()
    seed_master(registry)
    project_master(registry, audit=audit, store=store)
    return audit, store


def _pipeline(
    tmp_path: Path,
    *,
    data_gate: Any | None = None,
    risk: StubSizing = APPROVED,
    environment: Any = EnvironmentState.PAPER,
) -> tuple[AuditLog, SqliteOperationalStore, DecisionPipeline]:
    audit, store = _booted(tmp_path)
    verifier = VerificationEngine(
        store=store,
        audit=audit,
        environment=environment,
        risk_engine=StubRiskEngine(risk),
    )
    return audit, store, DecisionPipeline(audit=audit, store=store, verifier=verifier, data_gate=data_gate)


def _propose(pipeline: DecisionPipeline, **overrides: Any) -> ProposedCandidate:
    base: dict[str, Any] = {
        "instrument_id": BTC_PERP,
        "venue": "OKX",
        "action_verb": DecisionVerb.ACCEPT,
        "side": "LONG",
        "quote": StubQuote(),
        "observed_at": MOMENT,
        "retrieved_at": MOMENT,
        "source": "okx.ticker",
        "locator": "https://www.okx.com/api/v5/market/ticker",
        "rationale": SUMMARY,
        "uncertainty": UNCERTAINTY,
        "sufficiency": SUFFICIENCY_SUFFICIENT,
        "sufficiency_basis": BASIS,
        "sufficiency_target": TARGET,
        "confidence": Decimal("0.9"),
        "belief_body": BELIEF,
        "belief_change_conditions": "a funding flip or a crossed book supersedes this",
        "data_status": DataStatus.LIVE,
        "evidence_payload": {"bid": "99", "ask": "101"},
        "portfolio": PORTFOLIO,
        "protective_stop": Decimal("95"),
        "exit_plan": "stop at 95, take profit at 110",
        "expires_at": EXPIRY,
        "now": MOMENT,
    }
    base.update(overrides)
    return pipeline.propose(**base)


# -- the chain writes real rows ----------------------------------------------


class TestTheChainWritesRealRowsThroughTheRealWriters:
    def test_one_observation_writes_a_dossier_evidence_belief_and_thesis(self, tmp_path: Path) -> None:
        _, store, pipeline = _pipeline(tmp_path)
        proposed = _propose(pipeline)
        assert store.get_dossier(proposed.dossier_id) is not None
        assert store.get_evidence_ref(proposed.evidence_id) is not None
        assert proposed.memory_id is not None and store.get_memory_item(proposed.memory_id) is not None
        assert store.get_decision(proposed.decision_id) is not None

    def test_the_evidence_is_cited_into_the_dossier_it_was_recorded_against(self, tmp_path: Path) -> None:
        _, store, pipeline = _pipeline(tmp_path)
        proposed = _propose(pipeline)
        evidence = store.get_evidence_ref(proposed.evidence_id)
        assert evidence is not None
        assert evidence["dossier_id"] == proposed.dossier_id

    def test_the_thesis_cites_the_evidence_the_observation_produced(self, tmp_path: Path) -> None:
        _, store, pipeline = _pipeline(tmp_path)
        proposed = _propose(pipeline)
        decision = store.get_decision(proposed.decision_id)
        assert decision is not None
        assert proposed.evidence_id in decision["evidence_refs"]

    def test_the_belief_cites_the_evidence_and_carries_its_interval_and_conditions(
        self, tmp_path: Path
    ) -> None:
        """docs/10 §3.1: a point estimate without its validity interval, change conditions and
        provenance is a defect. The belief the pipeline records carries all three, so it is not one."""
        _, store, pipeline = _pipeline(tmp_path)
        proposed = _propose(pipeline)
        assert proposed.memory_id is not None
        belief = store.get_memory_item(proposed.memory_id)
        assert belief is not None
        # Provenance is a pinned payload key, not a column (intelligence/memory.py's EVIDENCE_IDS_KEY).
        assert proposed.evidence_id in belief["payload"]["evidence_ids"]
        assert belief["change_conditions"], "a belief states what would change it"
        assert belief["valid_from"], "and when it started holding"

    def test_the_thesis_is_recorded_at_abstain_never_at_an_execution_verb(self, tmp_path: Path) -> None:
        """A-08 + J-04: the thesis writer refuses ACCEPT/REDUCE/EXIT, so the research case is recorded
        at ABSTAIN and the action is proposed to the gates beside it. The row never carries the trade."""
        _, store, pipeline = _pipeline(tmp_path)
        proposed = _propose(pipeline, action_verb=DecisionVerb.ACCEPT)
        decision = store.get_decision(proposed.decision_id)
        assert decision is not None
        assert decision["verb"] == DecisionVerb.ABSTAIN.value
        assert "RESEARCH_COMPLETE" in decision["reason_codes"]

    def test_a_candidate_with_no_belief_still_travels_the_rest_of_the_chain(self, tmp_path: Path) -> None:
        _, store, pipeline = _pipeline(tmp_path)
        proposed = _propose(pipeline, belief_body="")
        assert proposed.memory_id is None
        assert store.get_dossier(proposed.dossier_id) is not None
        assert store.get_decision(proposed.decision_id) is not None


# -- the candidate travels the gates -----------------------------------------


class TestTheCandidateTravelsTheThreeGates:
    def test_a_sufficient_candidate_with_live_data_comes_back_verified(self, tmp_path: Path) -> None:
        _, _, pipeline = _pipeline(tmp_path)
        proposed = _propose(pipeline)
        assert proposed.passed is True
        assert proposed.verification.stages_run == (
            VerificationStage.V1,
            VerificationStage.V2,
            VerificationStage.V3,
        )
        assert isinstance(proposed.intent, TradeIntent)

    def test_the_verified_intent_is_stamped_paper_and_bound_to_the_candidate(self, tmp_path: Path) -> None:
        _, _, pipeline = _pipeline(tmp_path)
        intent = _propose(pipeline).intent
        assert intent is not None
        assert intent.environment == "PAPER"
        assert intent.instrument_id == BTC_PERP
        assert intent.venue == "OKX"
        assert intent.quantity == Decimal("0.5"), "the size V2's risk engine approved"

    def test_an_insufficient_dossier_is_written_then_ended_by_v1(self, tmp_path: Path) -> None:
        """The chain still writes the research case — a candidate that fails a gate is a recorded
        outcome, not a discarded one — and V1 ends it because the stage-10 meter reads INSUFFICIENT."""
        _, store, pipeline = _pipeline(tmp_path)
        proposed = _propose(
            pipeline,
            sufficiency=SUFFICIENCY_INSUFFICIENT,
            sufficiency_basis="",
            sufficiency_target="",
        )
        assert store.get_dossier(proposed.dossier_id) is not None, "the dossier is written first"
        assert proposed.passed is False
        assert proposed.verification.stages_run == (VerificationStage.V1,)
        assert any("EVIDENCE_INSUFFICIENT" in code for code in proposed.reason_codes)
        assert proposed.intent is None

    def test_stale_data_is_written_then_ended_by_v1(self, tmp_path: Path) -> None:
        _, store, pipeline = _pipeline(tmp_path)
        proposed = _propose(pipeline, data_status=DataStatus.STALE)
        evidence = store.get_evidence_ref(proposed.evidence_id)
        assert evidence is not None and evidence["data_status"] == DataStatus.STALE.value
        assert proposed.passed is False
        assert any(DataStatus.STALE.value in code for code in proposed.reason_codes)

    def test_a_risk_engine_that_refuses_ends_the_candidate_at_v2(self, tmp_path: Path) -> None:
        refused = StubSizing(approved=False, reasons=("RISK_PER_TRADE_EXCEEDED:over the per-trade limit",))
        _, _, pipeline = _pipeline(tmp_path, risk=refused)
        proposed = _propose(pipeline)
        assert proposed.passed is False
        assert proposed.verification.stages_run == (VerificationStage.V1, VerificationStage.V2)
        assert proposed.intent is None

    def test_a_live_capable_environment_is_refused_by_the_mandate_check(self, tmp_path: Path) -> None:
        _, _, pipeline = _pipeline(tmp_path, environment=EnvironmentState.LIVE)
        proposed = _propose(pipeline)
        assert proposed.passed is False
        assert any("LIVE_TRADING_DISABLED" in code for code in proposed.reason_codes)

    def test_confidence_is_recorded_on_the_thesis_but_never_rescues_a_failed_gate(
        self, tmp_path: Path
    ) -> None:
        """A-02: the most confident candidate still fails on an INSUFFICIENT meter, and the confidence it
        carried is on the row a reader can read, which is the point — the gate ignored it, did not miss it."""
        _, store, pipeline = _pipeline(tmp_path)
        proposed = _propose(pipeline, sufficiency=SUFFICIENCY_INSUFFICIENT, confidence=Decimal("0.99999"))
        decision = store.get_decision(proposed.decision_id)
        assert decision is not None and decision["confidence"] == pytest.approx(0.99999)
        assert proposed.passed is False


# -- the data status comes from the freshness gate ---------------------------


class TestTheEvidenceCarriesTheStatusTheDataActuallyHas:
    def test_the_freshness_gate_decides_the_status_when_one_is_held(self, tmp_path: Path) -> None:
        _, store, pipeline = _pipeline(tmp_path, data_gate=StubDataGate(DataStatus.DELAYED))
        # The caller states LIVE, but the gate assesses the quote as DELAYED and the gate wins: the
        # evidence carries what the data is, not what the caller hoped.
        proposed = _propose(pipeline, data_status=DataStatus.LIVE)
        evidence = store.get_evidence_ref(proposed.evidence_id)
        assert evidence is not None and evidence["data_status"] == DataStatus.DELAYED.value
        assert proposed.data_status == DataStatus.DELAYED.value

    def test_the_stated_status_is_used_when_no_gate_is_held(self, tmp_path: Path) -> None:
        _, store, pipeline = _pipeline(tmp_path, data_gate=None)
        proposed = _propose(pipeline, data_status=DataStatus.LIVE)
        evidence = store.get_evidence_ref(proposed.evidence_id)
        assert evidence is not None and evidence["data_status"] == DataStatus.LIVE.value

    def test_an_unassessed_observation_defaults_to_unavailable_and_fails_v1(self, tmp_path: Path) -> None:
        """No gate and no stated status is not assumed live: the evidence writer's own default is
        UNAVAILABLE, the safe side, and V1 ends a candidate whose only evidence is unavailable."""
        _, store, pipeline = _pipeline(tmp_path, data_gate=None)
        proposed = _propose(pipeline, data_status=None)
        evidence = store.get_evidence_ref(proposed.evidence_id)
        assert evidence is not None and evidence["data_status"] == DataStatus.UNAVAILABLE.value
        assert proposed.passed is False

    def test_a_gate_that_raises_falls_back_to_the_stated_status_rather_than_guessing(
        self, tmp_path: Path
    ) -> None:
        class BrokenGate:
            def check_quote(self, quote: Any) -> Any:
                raise RuntimeError(f"the gate cannot assess {quote!r}")

        _, store, pipeline = _pipeline(tmp_path, data_gate=BrokenGate())
        proposed = _propose(pipeline, data_status=DataStatus.LIVE)
        evidence = store.get_evidence_ref(proposed.evidence_id)
        assert evidence is not None and evidence["data_status"] == DataStatus.LIVE.value


# -- the pipeline composes the chain and leaves execution to the caller -------


class TestThePipelineRecordsAndVerifiesButDoesNotExecute:
    def test_the_pipeline_holds_no_engine_so_it_cannot_fill_an_order(self, tmp_path: Path) -> None:
        _, _, pipeline = _pipeline(tmp_path)
        assert not hasattr(pipeline, "run"), "execution stays with whoever owns the engine and its blotter"
        assert not hasattr(pipeline, "_engine")

    def test_a_verified_intent_is_handed_back_for_the_caller_to_run(self, tmp_path: Path) -> None:
        _, _, pipeline = _pipeline(tmp_path)
        proposed = _propose(pipeline)
        assert proposed.intent is not None
        assert proposed.intent.digest(), "the intent is complete enough to bind an approval to"

    def test_two_observations_produce_two_distinct_candidates(self, tmp_path: Path) -> None:
        _, _, pipeline = _pipeline(tmp_path)
        first = _propose(pipeline)
        second = _propose(pipeline, observed_at=MOMENT.replace(second=30))
        assert first.decision_id != second.decision_id
        assert first.dossier_id != second.dossier_id

    def test_the_result_serialises_with_the_rows_it_wrote_and_the_verdict(self, tmp_path: Path) -> None:
        _, _, pipeline = _pipeline(tmp_path)
        as_dict = _propose(pipeline).to_dict()
        assert as_dict["passed"] is True
        assert as_dict["dossier_id"] and as_dict["evidence_id"] and as_dict["decision_id"]
        assert as_dict["memory_id"]
        assert as_dict["data_status"] == DataStatus.LIVE.value
        assert as_dict["intent_id"]


# -- the chain is audited end to end -----------------------------------------


class TestTheWholeChainLandsInTheAuditChain:
    def test_every_writer_and_the_verdict_audited_one_observation(self, tmp_path: Path) -> None:
        audit, _, pipeline = _pipeline(tmp_path)
        _propose(pipeline)
        events = [record.event_type for record in audit.records()]
        for expected in (
            "dossier.opened",
            "evidence.recorded",
            "memory.recorded",
            "decision.recorded",
            "verification.completed",
        ):
            assert expected in events, f"the chain audited {events} and {expected} is missing"
