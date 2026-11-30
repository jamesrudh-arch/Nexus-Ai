"""The A-08 verification engine — V1, V2 and V3, the three gates intelligence clears to reach execution.

``docs/12`` §1.3's A-08 is the law: intelligence reaches execution *only* through these gates. These
tests pin the three things the law requires and a build could quietly get wrong:

* **V1 reads the stage-10 meter.** A candidate backed by an ``INSUFFICIENT`` dossier does not pass, and
  a high confidence does not rescue it (A-02: confidence is never a satisfied requirement).
* **V2 routes to paper and never consults live authority.** An environment that could place a live order
  is refused rather than asked (D-059 §3), and the risk engine's verdict is respected, not overridden.
* **V3 builds the intent only from real inputs.** No price, no stop, no expiry, no actionable verb → no
  intent. A FAIL at any gate ends the candidate with a reason code and produces nothing downstream.

The quote and the risk engine are stubs on purpose: the risk engine has its own suite and V2's job is to
call it and obey it, not to re-derive position sizing. The store, the audit chain and the three
intelligence writers are real, because the gates read what those writers actually wrote.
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
from nexus.execution.verification import (
    SUFFICIENT_DATA_STATUSES,
    CandidateVerification,
    GateVerdict,
    VerificationEngine,
    VerificationStage,
)
from nexus.instruments.projection import project_master
from nexus.instruments.registry import InstrumentRegistry
from nexus.instruments.seed import seed_master
from nexus.intelligence.dossier import SUFFICIENCY_SUFFICIENT, open_dossier
from nexus.intelligence.evidence import record_evidence
from nexus.intelligence.thesis import record_thesis
from nexus.store.operational import SqliteOperationalStore
from nexus.store.writeahead import PROJECTABLE

MOMENT = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
BTC_PERP = "INS-BTC-USDT-USDT"
SUMMARY = "Perp basis widening into the US session; watching for a funding flip."
UNCERTAINTY = "Sixty seconds of ticker data only, so the regime is unknown."
BASIS = "one okx ticker and one order-book snapshot, both LIVE"
TARGET = "V1 evidence and data sufficiency for a research case, not for a trade"


# -- stubs the gates are pointed at -----------------------------------------


@dataclass(frozen=True)
class StubQuote:
    """A real top-of-book observation. ``mid`` is what V3 sizes against; an empty quote has none."""

    bid: Decimal | None = Decimal("99")
    ask: Decimal | None = Decimal("101")
    last: Decimal | None = Decimal("100")

    @property
    def mid(self) -> Decimal | None:
        if self.bid is not None and self.ask is not None:
            return (self.bid + self.ask) / 2
        return None


EMPTY_QUOTE = StubQuote(bid=None, ask=None, last=None)


@dataclass(frozen=True)
class StubSizing:
    """What the risk engine returns. V2 reads ``approved``, ``quantity`` and ``reasons`` off it."""

    approved: bool
    quantity: Decimal = Decimal("0")
    reasons: tuple[str, ...] = ()

    def to_audit_payload(self) -> dict[str, Any]:
        return {"approved": self.approved, "quantity": str(self.quantity), "reasons": list(self.reasons)}


class StubRiskEngine:
    """Records that it was called and hands back a fixed verdict, so V2's obedience is what is tested."""

    def __init__(self, result: StubSizing) -> None:
        self._result = result
        self.calls: list[tuple[Any, Any]] = []

    def evaluate(self, request: Any, portfolio: Any) -> StubSizing:
        self.calls.append((request, portfolio))
        return self._result


APPROVED = StubSizing(approved=True, quantity=Decimal("0.5"))
PORTFOLIO = object()  # a sentinel: V2 only checks a portfolio was supplied, the stub ignores it


# -- booting a real store with a real candidate behind it --------------------


def _durable(tmp_path: Path) -> tuple[AuditLog, SqliteOperationalStore]:
    path = tmp_path / "nexus.db"
    audit = AuditLog(SqliteAuditStore(path))
    return audit, SqliteOperationalStore(path, audit=audit)


def _booted(tmp_path: Path) -> tuple[AuditLog, SqliteOperationalStore]:
    audit, store = _durable(tmp_path)
    registry = InstrumentRegistry()
    seed_master(registry)
    project_master(registry, audit=audit, store=store)
    return audit, store


def _candidate(
    tmp_path: Path,
    *,
    sufficiency: str = SUFFICIENCY_SUFFICIENT,
    data_status: DataStatus = DataStatus.LIVE,
    confidence: str | None = "0.9",
    verb: DecisionVerb = DecisionVerb.ABSTAIN,
    with_evidence: bool = True,
) -> tuple[AuditLog, SqliteOperationalStore, str]:
    """Record a real dossier, a real piece of evidence citing it, and a real thesis citing the evidence.

    Returns the audit, the store and the ``decision_id`` of the candidate. The thesis is recorded at
    ``ABSTAIN`` because the writer refuses the execution verbs — the action is proposed to the gates,
    never stored on the decision row (A-08 + J-04).
    """
    audit, store = _booted(tmp_path)
    dossier = open_dossier(
        audit=audit,
        store=store,
        summary=SUMMARY,
        uncertainty=UNCERTAINTY,
        instrument_id=BTC_PERP,
        venue="OKX",
        sufficiency=sufficiency,
        sufficiency_basis=BASIS if sufficiency != "INSUFFICIENT" else "",
        sufficiency_target=TARGET if sufficiency != "INSUFFICIENT" else "",
    )
    evidence_refs: tuple[str, ...] = ()
    if with_evidence:
        evidence = record_evidence(
            audit=audit,
            store=store,
            source="okx.ticker",
            observed_at=MOMENT,
            retrieved_at=MOMENT,
            data_status=data_status,
            locator="https://www.okx.com/api/v5/market/ticker",
            dossier_id=dossier.dossier_id,
            payload={"bid": "99", "ask": "101"},
        )
        evidence_refs = (str(evidence.evidence_id),)
    thesis = record_thesis(
        audit=audit,
        store=store,
        rationale=SUMMARY,
        instrument_id=BTC_PERP,
        venue="OKX",
        verb=verb,
        # ABSTAIN is a complete outcome, not an error state, so the writer asks what it is complete
        # ABOUT: the research case is done and proposes no trade signal (J-04). The action the gates
        # verify is proposed beside this row, never stored on it.
        reason_codes=("RESEARCH_COMPLETE",),
        evidence_refs=evidence_refs,
        confidence=confidence,
    )
    return audit, store, thesis.decision_id


def _engine(
    store: SqliteOperationalStore,
    *,
    audit: AuditLog | None = None,
    environment: Any = EnvironmentState.PAPER,
    risk_engine: Any | None = None,
) -> VerificationEngine:
    return VerificationEngine(
        store=store,
        audit=audit,
        environment=environment,
        risk_engine=risk_engine if risk_engine is not None else StubRiskEngine(APPROVED),
    )


def _verify(
    engine: VerificationEngine,
    decision_id: str,
    *,
    verb: DecisionVerb = DecisionVerb.ACCEPT,
    side: str = "LONG",
    quote: Any = None,
    portfolio: Any = PORTFOLIO,
    protective_stop: Decimal | None = Decimal("95"),
    expires_at: str | None = "2026-11-28T13:00:00+00:00",
) -> CandidateVerification:
    return engine.verify(
        decision_id,
        verb=verb,
        side=side,
        quote=StubQuote() if quote is None else quote,
        portfolio=portfolio,
        protective_stop=protective_stop,
        exit_plan="stop at 95, take profit at 110",
        expires_at=expires_at,
        now=MOMENT,
    )


# -- the vocabulary the gates speak ------------------------------------------


class TestTheGatesAreTheThreeDocs10Names:
    def test_the_three_stages_are_v1_v2_v3_in_order(self) -> None:
        assert [stage.value for stage in VerificationStage] == ["V1", "V2", "V3"]

    def test_sufficient_data_statuses_admit_live_and_delayed_only(self) -> None:
        assert frozenset({"LIVE", "DELAYED"}) == SUFFICIENT_DATA_STATUSES
        assert DataStatus.STALE.value not in SUFFICIENT_DATA_STATUSES
        assert DataStatus.UNAVAILABLE.value not in SUFFICIENT_DATA_STATUSES
        assert DataStatus.FAULT.value not in SUFFICIENT_DATA_STATUSES


# -- a candidate that clears all three ---------------------------------------


class TestACandidateThatClearsAllThreeBecomesAnIntent:
    def test_all_three_pass_and_an_intent_is_built(self, tmp_path: Path) -> None:
        audit, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store), decision_id)
        assert result.passed is True
        assert result.stages_run == (VerificationStage.V1, VerificationStage.V2, VerificationStage.V3)
        assert result.reason_codes == ()
        assert result.intent is not None

    def test_the_intent_is_stamped_paper_and_carries_the_action(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        intent = _verify(_engine(store), decision_id).intent
        assert intent is not None
        assert intent.environment == "PAPER"
        assert intent.decision_id == decision_id
        assert intent.instrument_id == BTC_PERP
        assert intent.venue == "OKX"
        assert intent.side == "LONG"
        assert intent.quantity == Decimal("0.5"), "the sized quantity V2 approved, not a number invented here"

    def test_the_intent_carries_the_approval_binding_fields_docs03_5_requires(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        intent = _verify(_engine(store), decision_id).intent
        assert intent is not None
        # worst-case loss is the risk the stop bounds: quantity × |entry − stop| = 0.5 × |100 − 95|.
        assert intent.max_loss_usd == Decimal("2.50")
        assert intent.protective_stop == Decimal("95")
        assert intent.expires_at == "2026-11-28T13:00:00+00:00"
        assert intent.exit_plan == "stop at 95, take profit at 110"
        assert intent.evidence_summary == SUMMARY, "the thesis rationale is why the candidate exists"
        assert intent.idempotency_key == f"verify:{decision_id}"

    def test_the_result_carries_the_confidence_beside_the_verdict_without_letting_it_decide(
        self, tmp_path: Path
    ) -> None:
        _, store, decision_id = _candidate(tmp_path, confidence="0.99")
        result = _verify(_engine(store), decision_id)
        assert result.confidence == Decimal("0.99"), "carried for observability (A-02), never consulted"
        assert result.passed is True

    def test_the_intent_digest_is_stable_so_an_approval_can_bind_to_it(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        first = _verify(_engine(store), decision_id).intent
        assert first is not None
        assert first.digest() == first.digest()
        assert len(first.digest()) == 64


# -- V1: evidence & data sufficiency -----------------------------------------


class TestV1ReadsTheStage10MeterAndTheEvidenceStatus:
    def test_an_insufficient_dossier_fails_v1(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path, sufficiency="INSUFFICIENT")
        result = _verify(_engine(store), decision_id)
        assert result.passed is False
        assert result.stages_run == (VerificationStage.V1,), "a V1 fail ends the candidate; V2 never runs"
        assert any("EVIDENCE_INSUFFICIENT" in code for code in result.reason_codes)
        assert result.intent is None

    def test_a_high_confidence_does_not_rescue_an_insufficient_dossier(self, tmp_path: Path) -> None:
        """A-02: confidence is never a satisfied requirement. The most confident candidate in the world
        still fails V1 on an INSUFFICIENT meter, and the result carries the confidence to prove the gate
        ignored it rather than never seeing it."""
        _, store, decision_id = _candidate(tmp_path, sufficiency="INSUFFICIENT", confidence="0.99999")
        result = _verify(_engine(store), decision_id)
        assert result.passed is False
        assert result.confidence == Decimal("0.99999")
        assert any("EVIDENCE_INSUFFICIENT" in code for code in result.reason_codes)

    @pytest.mark.parametrize("status", [DataStatus.STALE, DataStatus.UNAVAILABLE, DataStatus.FAULT])
    def test_evidence_that_is_not_live_or_delayed_fails_v1(self, tmp_path: Path, status: DataStatus) -> None:
        _, store, decision_id = _candidate(tmp_path, data_status=status)
        result = _verify(_engine(store), decision_id)
        assert result.passed is False
        assert result.stages_run == (VerificationStage.V1,)
        assert any(status.value in code for code in result.reason_codes)

    def test_delayed_evidence_is_admitted(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path, data_status=DataStatus.DELAYED)
        assert _verify(_engine(store), decision_id).passed is True

    def test_a_candidate_citing_no_evidence_fails_v1(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path, with_evidence=False)
        result = _verify(_engine(store), decision_id)
        assert result.passed is False
        assert any("cites no evidence" in code for code in result.reason_codes)

    def test_v1_records_what_it_read_in_its_checks(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        v1 = _verify(_engine(store), decision_id).stages[0]
        assert v1.stage is VerificationStage.V1
        assert v1.checks["dossier_sufficiency"] and "SUFFICIENT" in v1.checks["dossier_sufficiency"].values()
        assert set(v1.checks["evidence_status"].values()) == {"LIVE"}


# -- V2: risk & mandate compliance -------------------------------------------


class TestV2RoutesToPaperAndObeysTheRiskEngine:
    @pytest.mark.parametrize("state", [EnvironmentState.PILOT, EnvironmentState.LIVE])
    def test_a_live_capable_environment_is_refused_not_asked(
        self, tmp_path: Path, state: EnvironmentState
    ) -> None:
        """D-059 §3 + docs/10 §3.2: the paper path never consults LiveAuthority. An environment that
        could place a live order is refused outright, and live authority stays DENIED."""
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store, environment=state), decision_id)
        assert result.passed is False
        assert result.stages_run == (VerificationStage.V1, VerificationStage.V2)
        assert any("LIVE_TRADING_DISABLED" in code for code in result.reason_codes)
        assert result.intent is None

    def test_a_disabled_environment_cannot_trade(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store, environment=EnvironmentState.DISABLED), decision_id)
        assert result.passed is False
        assert any("ENVIRONMENT_NOT_AUTHORIZED" in code for code in result.reason_codes)

    def test_shadow_routes_to_paper_and_passes(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store, environment=EnvironmentState.SHADOW), decision_id)
        assert result.passed is True
        assert result.intent is not None
        assert result.intent.environment == "PAPER", "SHADOW routes the approval to paper execution"

    def test_the_risk_engine_is_called_with_the_entry_and_the_stop(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        risk = StubRiskEngine(APPROVED)
        _verify(_engine(store, risk_engine=risk), decision_id)
        assert len(risk.calls) == 1
        request, portfolio = risk.calls[0]
        assert portfolio is PORTFOLIO
        assert Decimal(str(request.entry_price)) == Decimal("100"), "the real mid, never a synthesised price"
        assert Decimal(str(request.stop_price)) == Decimal("95")

    def test_a_risk_engine_that_does_not_approve_ends_the_candidate(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        refused = StubSizing(approved=False, reasons=("RISK_PER_TRADE_EXCEEDED:over the per-trade limit",))
        result = _verify(_engine(store, risk_engine=StubRiskEngine(refused)), decision_id)
        assert result.passed is False
        assert result.stages_run == (VerificationStage.V1, VerificationStage.V2)
        assert "RISK_PER_TRADE_EXCEEDED:over the per-trade limit" in result.reason_codes
        assert result.intent is None

    def test_a_high_confidence_does_not_override_a_failed_risk_check(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path, confidence="0.99999")
        refused = StubSizing(approved=False, reasons=("CONCENTRATION_EXCEEDED:too big for the book",))
        result = _verify(_engine(store, risk_engine=StubRiskEngine(refused)), decision_id)
        assert result.passed is False
        assert result.confidence == Decimal("0.99999")

    def test_no_portfolio_snapshot_fails_v2(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store), decision_id, portfolio=None)
        assert result.passed is False
        assert any("no portfolio snapshot" in code.lower() for code in result.reason_codes)

    def test_no_protective_stop_cannot_be_sized_and_fails_v2(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store), decision_id, protective_stop=None)
        assert result.passed is False
        assert any("SIZING_UNDETERMINED" in code for code in result.reason_codes)

    def test_a_risk_engine_that_approves_zero_quantity_fails_v2(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        zero = StubSizing(approved=True, quantity=Decimal("0"))
        result = _verify(_engine(store, risk_engine=StubRiskEngine(zero)), decision_id)
        assert result.passed is False
        assert any("approved no quantity" in code for code in result.reason_codes)


# -- V3: execution safety ----------------------------------------------------


class TestV3BuildsAnIntentOnlyFromRealInputs:
    def test_no_real_price_ends_the_candidate_and_builds_no_intent(self, tmp_path: Path) -> None:
        """D-059 §1: the platform never manufactures a price. A quote with nothing real to read ends the
        candidate rather than executing against an invented number. It ends at V2, because sizing needs a
        real entry price; V3's own price guard is the defence in depth behind it, and an intent is never
        built either way."""
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store), decision_id, quote=EMPTY_QUOTE)
        assert result.passed is False
        assert result.intent is None
        assert any("SIZING_UNDETERMINED" in code or "price" in code.lower() for code in result.reason_codes)

    @pytest.mark.parametrize(
        "verb", [DecisionVerb.ABSTAIN, DecisionVerb.WAIT, DecisionVerb.REJECT, DecisionVerb.ESCALATE]
    )
    def test_a_non_actionable_verb_proposes_no_trade(self, tmp_path: Path, verb: DecisionVerb) -> None:
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store), decision_id, verb=verb)
        assert result.passed is False
        assert any("NOT_ACTIONABLE" in code for code in result.reason_codes)

    @pytest.mark.parametrize("side", ["", "BUY", "longish", "FLAT"])
    def test_a_side_that_is_neither_long_nor_short_fails_v3(self, tmp_path: Path, side: str) -> None:
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store), decision_id, side=side)
        assert result.passed is False
        assert any("neither LONG nor SHORT" in code for code in result.reason_codes)

    def test_no_expiry_fails_v3(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store), decision_id, expires_at=None)
        assert result.passed is False
        assert any("no expiry" in code for code in result.reason_codes)

    def test_a_short_side_is_carried_onto_the_intent(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        intent = _verify(_engine(store), decision_id, verb=DecisionVerb.ACCEPT, side="SHORT").intent
        assert intent is not None
        assert intent.side == "SHORT"


# -- the gates short-circuit and end the candidate ---------------------------


class TestAFailEndsTheCandidateAndRunsNothingDownstream:
    def test_a_v1_fail_runs_only_v1(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path, sufficiency="INSUFFICIENT")
        result = _verify(_engine(store), decision_id)
        assert result.stages_run == (VerificationStage.V1,)
        assert result.failed_stage is not None and result.failed_stage.stage is VerificationStage.V1

    def test_a_v2_fail_runs_v1_then_v2_and_not_v3(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        refused = StubSizing(approved=False, reasons=("LEVERAGE_EXCEEDED:over the cap",))
        result = _verify(_engine(store, risk_engine=StubRiskEngine(refused)), decision_id)
        assert result.stages_run == (VerificationStage.V1, VerificationStage.V2)
        assert result.failed_stage is not None and result.failed_stage.stage is VerificationStage.V2

    def test_a_failed_candidate_never_carries_an_intent(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path, sufficiency="INSUFFICIENT")
        assert _verify(_engine(store), decision_id).intent is None

    def test_reason_codes_are_deduplicated_and_ordered(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path, data_status=DataStatus.STALE)
        result = _verify(_engine(store), decision_id)
        assert len(result.reason_codes) == len(set(result.reason_codes))

    def test_an_unknown_decision_id_ends_at_v1_with_no_thesis(self, tmp_path: Path) -> None:
        _, store, _ = _candidate(tmp_path)
        result = _verify(_engine(store), "DEC-does-not-exist")
        assert result.passed is False
        assert result.stages_run == (VerificationStage.V1,)
        assert any("no thesis recorded" in code for code in result.reason_codes)
        assert result.intent is None


# -- the verdict is a governance record --------------------------------------


class TestTheVerdictIsAuditedButNotProjected:
    def test_a_verification_lands_in_the_audit_chain(self, tmp_path: Path) -> None:
        audit, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store, audit=audit), decision_id)
        assert result.audit_ref is not None
        events = [record.event_type for record in audit.records()]
        assert "verification.completed" in events

    def test_the_audit_payload_names_the_candidate_the_outcome_and_the_stages(self, tmp_path: Path) -> None:
        audit, store, decision_id = _candidate(tmp_path)
        _verify(_engine(store, audit=audit), decision_id)
        record = next(r for r in audit.records() if r.event_type == "verification.completed")
        assert record.payload["decision_id"] == decision_id
        assert record.payload["passed"] is True
        assert record.payload["stages_run"] == ["V1", "V2", "V3"]
        assert record.payload["environment"] == "PAPER"

    def test_a_failed_verification_is_audited_too(self, tmp_path: Path) -> None:
        audit, store, decision_id = _candidate(tmp_path, sufficiency="INSUFFICIENT")
        _verify(_engine(store, audit=audit), decision_id)
        record = next(r for r in audit.records() if r.event_type == "verification.completed")
        assert record.payload["passed"] is False
        assert record.payload["intent_id"] is None

    def test_verification_is_audit_only_and_needed_no_migration(self) -> None:
        """The verdict is a governance record, not an operational projection: ``verification.completed``
        is deliberately absent from PROJECTABLE, so it lands in the chain beside ``execution.refused``
        without a projection target or a schema change."""
        assert "verification.completed" not in PROJECTABLE
        assert "decision.recorded" in PROJECTABLE, "the candidate is projected; the verdict is not"

    def test_no_audit_means_no_audit_ref_but_still_a_verdict(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store, audit=None), decision_id)
        assert result.audit_ref is None
        assert result.passed is True


# -- the result and verdict serialise ----------------------------------------


class TestTheVerdictSerialises:
    def test_a_gate_verdict_round_trips_to_a_dict(self) -> None:
        verdict = GateVerdict(VerificationStage.V1, False, ("EVIDENCE_INSUFFICIENT:dossier X",), {"a": 1})
        as_dict = verdict.to_dict()
        assert as_dict == {
            "stage": "V1",
            "passed": False,
            "reason_codes": ["EVIDENCE_INSUFFICIENT:dossier X"],
            "checks": {"a": 1},
        }

    def test_the_result_dict_carries_the_intent_by_id_and_digest_not_in_full(self, tmp_path: Path) -> None:
        _, store, decision_id = _candidate(tmp_path)
        result = _verify(_engine(store), decision_id)
        as_dict = result.to_dict()
        assert as_dict["passed"] is True
        assert as_dict["intent_id"] and as_dict["intent_digest"]
        assert "quantity" not in as_dict, "the full intent is persisted separately, not duplicated here"

    def test_the_audit_payload_secret_scans_clean(self, tmp_path: Path) -> None:
        """The chain refuses secret material on append, so a payload that scanned dirty would never land;
        asserting it here pins that the verdict carries no credential-shaped field."""
        _, store, decision_id = _candidate(tmp_path)
        payload = _verify(_engine(store), decision_id).to_audit_payload()
        assert set(payload) == {
            "decision_id",
            "passed",
            "stages_run",
            "reason_codes",
            "environment",
            "intent_id",
            "intent_digest",
            "at",
        }
