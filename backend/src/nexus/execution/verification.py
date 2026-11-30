"""The A-08 verification engine — the three gates intelligence must clear to reach execution.

``docs/12`` §1.3's **A-08** is the law this module exists to enforce: *intelligence reaches execution
only through the verification engine's three gates*. ``docs/10`` §3.2 names the three and reserves
their definitions for Stage 11 — **V1 evidence & data sufficiency**, **V2 risk & mandate
compliance**, **V3 execution safety** — and states the two rules that shape them: *any FAIL ends the
candidate with a reason code*, and *confidence never overrides a failed stage* (which is ``docs/12``
§1.3's **A-02** again: no gate is satisfied by a confidence value). This module is those definitions.

It is the bridge the paper platform was built without. Stage 11's loop (``paper/realtime.py``) turns
an analyzer's verdict straight into a ``TradeIntent`` and hands it to the engine — which is the one
path A-08 forbids, and the reason the four intelligence writers (``open_dossier``, ``record_evidence``,
``record_memory_item``, ``record_thesis``) have nothing downstream of them. A candidate is verified
here instead: V1 reads the stage-10 sufficiency meter (``intelligence/dossier.py``'s closed
vocabulary) and the cited evidence's ``data_status``; V2 sizes the risk against the portfolio and
checks the mandate; V3 confirms a real price exists and the intent is complete and safe — and only a
candidate that clears all three becomes a ``TradeIntent``.

Two boundaries are not decoration and are asserted rather than documented.

**The thesis row never carries the action.** ``record_thesis`` refuses the three execution verbs
(``ACCEPT``, ``REDUCE``, ``EXIT``) because ``docs/03`` J-04's exit condition is *research completion
≠ trade signal*: a recorded thesis is a research case whose stance is ``ABSTAIN``, ``WAIT``,
``REJECT`` or ``ESCALATE``. The proposed action's verb therefore arrives on the *candidate*, beside
the research case that backs it, and the gates are what turn the pair into an intent. A verifier that
read the action off the decision row would be reading a column the writer is ruled never to fill.

**The paper path routes to paper and never consults live authority.** ``docs/10`` §3.2: *environment
SHADOW routes any approval to paper execution; live authority DENIED until the owner authorises*, and
D-059 §3: the paper platform *never consults ``LiveAuthority``*. So V2's mandate check refuses an
environment that could place a live order (``PILOT``/``LIVE``) rather than asking whether it may, and
the intent it builds is stamped ``environment="PAPER"``. Running the gates confers no live authority.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from nexus.core.environment import EnvironmentState, can_place_live_order
from nexus.core.errors import RejectReason
from nexus.core.ids import iso_utc, new_id, utc_now
from nexus.data.freshness import DataStatus
from nexus.domain.decision import DecisionVerb
from nexus.execution.intent import TradeIntent
from nexus.intelligence.dossier import SUFFICIENCY_SUFFICIENT, sufficiency_of

__all__ = [
    "SUFFICIENT_DATA_STATUSES",
    "CandidateVerification",
    "GateVerdict",
    "VerificationEngine",
    "VerificationStage",
]

#: The data statuses that count as *sufficient* for V1. ``LIVE`` is the bar; ``DELAYED`` is admitted
#: because a delayed-but-real observation is still evidence, whereas ``STALE``, ``UNAVAILABLE`` and
#: ``FAULT`` are not — a judgement resting on them is resting on nothing the system can stand behind.
SUFFICIENT_DATA_STATUSES: frozenset[str] = frozenset({DataStatus.LIVE.value, DataStatus.DELAYED.value})

#: The verbs that propose an action the gates can expand into an intent. The thesis writer refuses all
#: three (A-08 + J-04); they live on the candidate, never on the decision row.
_ACTIONABLE_VERBS: frozenset[DecisionVerb] = frozenset(
    {DecisionVerb.ACCEPT, DecisionVerb.REDUCE, DecisionVerb.EXIT}
)


class VerificationStage(StrEnum):
    """The three gates, in the order ``docs/10`` §3.2 specifies."""

    V1 = "V1"  # evidence & data sufficiency
    V2 = "V2"  # risk & mandate compliance
    V3 = "V3"  # execution safety


@dataclass(frozen=True, slots=True)
class GateVerdict:
    """One gate's outcome. ``passed`` False carries the reason codes that ended the candidate."""

    stage: VerificationStage
    passed: bool
    reason_codes: tuple[str, ...] = ()
    checks: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage.value,
            "passed": self.passed,
            "reason_codes": list(self.reason_codes),
            "checks": dict(self.checks),
        }


@dataclass(frozen=True, slots=True)
class CandidateVerification:
    """What running the three gates on one candidate produced.

    ``intent`` is non-``None`` only when all three gates passed: a FAIL ends the candidate with a
    reason code and never produces an intent, which is the whole of A-08 — intelligence does not reach
    execution except through here, and "through" means out the other side with a verified intent.
    """

    decision_id: str
    passed: bool
    stages: tuple[GateVerdict, ...]
    reason_codes: tuple[str, ...]
    intent: TradeIntent | None
    environment: str
    confidence: Decimal | None = None
    audit_ref: str | None = None
    at: str = field(default_factory=lambda: iso_utc(utc_now()))

    @property
    def failed_stage(self) -> GateVerdict | None:
        """The first gate that failed, or ``None`` if the candidate passed."""
        return next((stage for stage in self.stages if not stage.passed), None)

    @property
    def stages_run(self) -> tuple[VerificationStage, ...]:
        return tuple(stage.stage for stage in self.stages)

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "passed": self.passed,
            "stages": [stage.to_dict() for stage in self.stages],
            "stages_run": [stage.value for stage in self.stages_run],
            "reason_codes": list(self.reason_codes),
            "environment": self.environment,
            "confidence": None if self.confidence is None else str(self.confidence),
            "intent_id": None if self.intent is None else self.intent.intent_id,
            "intent_digest": None if self.intent is None else self.intent.digest(),
            "audit_ref": self.audit_ref,
            "at": self.at,
        }

    def to_audit_payload(self) -> dict[str, Any]:
        """The governance record of one verification. Carries no secret material and no full intent —
        the intent is persisted separately (``intent.created``) and cited here by id and digest, so the
        chain records the *decision to verify* without duplicating the order it produced."""
        return {
            "decision_id": self.decision_id,
            "passed": self.passed,
            "stages_run": [stage.value for stage in self.stages_run],
            "reason_codes": list(self.reason_codes),
            "environment": self.environment,
            "intent_id": None if self.intent is None else self.intent.intent_id,
            "intent_digest": None if self.intent is None else self.intent.digest(),
            "at": self.at,
        }


def _quote_price(quote: Any) -> Decimal | None:
    """The real price a candidate would execute against, or ``None`` if the quote carries none.

    Never synthesised (D-059 §1: the platform *executes against real observed quotes and never
    manufactures a price*). Prefers the mid, falls back to the last, then to the midpoint of a
    two-sided book — and returns ``None`` rather than guessing when there is nothing real to read.
    """
    if quote is None:
        return None
    mid = getattr(quote, "mid", None)
    if mid is not None:
        mid_dec = mid if isinstance(mid, Decimal) else Decimal(str(mid))
        if mid_dec > 0:
            return mid_dec
    last = getattr(quote, "last", None)
    if last is not None:
        last_dec = last if isinstance(last, Decimal) else Decimal(str(last))
        if last_dec > 0:
            return last_dec
    bid = getattr(quote, "bid", None)
    ask = getattr(quote, "ask", None)
    if bid is not None and ask is not None:
        bid_dec = bid if isinstance(bid, Decimal) else Decimal(str(bid))
        ask_dec = ask if isinstance(ask, Decimal) else Decimal(str(ask))
        if bid_dec > 0 and ask_dec > 0:
            return (bid_dec + ask_dec) / 2
    return None


def _resolve_environment(environment: Any) -> EnvironmentState:
    """Coerce a setting, int or string to the ``EnvironmentState`` ladder. ``DISABLED`` on anything
    unreadable, which is the ladder's own rule for an unknown state — the safe side."""
    if isinstance(environment, EnvironmentState):
        return environment
    if isinstance(environment, int):
        try:
            return EnvironmentState(environment)
        except ValueError:
            return EnvironmentState.DISABLED
    if isinstance(environment, str):
        try:
            return EnvironmentState[environment.strip().upper()]
        except KeyError:
            return EnvironmentState.DISABLED
    return EnvironmentState.DISABLED


class VerificationEngine:
    """Runs V1, V2 and V3 over a candidate thesis and the action it proposes.

    The engine holds the store it reads the research case from and the risk engine it sizes against;
    the per-candidate market context (the live quote, the portfolio snapshot, the protective stop and
    the expiry) arrives on :meth:`verify`, because it is what the loop knows at the moment the
    candidate is proposed and not what the engine can hold. Gates run in order and **short-circuit**:
    a FAIL ends the candidate, so a later gate whose inputs depend on an earlier gate passing (V3 needs
    V2's sized quantity) is not run against inputs that do not exist. Every reason code is collected
    onto the result, and the audit record names the stage that ended it.
    """

    def __init__(
        self,
        *,
        store: Any,
        environment: Any = EnvironmentState.PAPER,
        risk_engine: Any | None = None,
        audit: Any | None = None,
        account_id: str = "PAPER",
        actor: str = "VERIFICATION",
    ) -> None:
        self._store = store
        self._environment = _resolve_environment(environment)
        self._risk = risk_engine
        self._audit = audit
        self._account_id = account_id
        self._actor = actor

    @property
    def environment(self) -> EnvironmentState:
        return self._environment

    def verify(
        self,
        decision_id: str,
        *,
        verb: DecisionVerb | str,
        side: str,
        quote: Any,
        mark: Decimal | None = None,
        portfolio: Any | None = None,
        protective_stop: Decimal | None = None,
        take_profit: Decimal | None = None,
        exit_plan: str = "",
        expires_at: str | None = None,
        now: datetime | None = None,
    ) -> CandidateVerification:
        """Verify one candidate. Returns the outcome; records it to the audit chain when one is held.

        ``decision_id`` is the recorded thesis the candidate is backed by — V1 reads *its* evidence and
        *its* dossier's sufficiency meter. ``verb`` and ``side`` are the proposed action, which the
        thesis row is ruled never to carry. ``quote`` is the real top-of-book the candidate would
        execute against and ``mark`` the real last price; neither is synthesised here.
        """
        moment = now or utc_now()
        candidate = self._store.get_decision(decision_id)
        confidence = self._candidate_confidence(candidate)

        if candidate is None:
            no_thesis = GateVerdict(
                VerificationStage.V1,
                False,
                (f"{RejectReason.INSTRUMENT_UNKNOWN.value}:no thesis recorded for {decision_id}",),
                {"candidate": None},
            )
            return self._record(self._fail(decision_id, (no_thesis,), confidence=confidence, at=moment))

        resolved_verb = verb if isinstance(verb, DecisionVerb) else DecisionVerb(str(verb).upper())

        # -- V1: evidence & data sufficiency --------------------------------
        v1 = self._v1_evidence_and_data(candidate, moment)
        if not v1.passed:
            return self._record(self._fail(decision_id, (v1,), confidence=confidence, at=moment))

        # -- V2: risk & mandate compliance ----------------------------------
        v2, quantity = self._v2_risk_and_mandate(
            candidate,
            quote=quote,
            portfolio=portfolio,
            protective_stop=protective_stop,
        )
        if not v2.passed:
            return self._record(self._fail(decision_id, (v1, v2), confidence=confidence, at=moment))

        # -- V3: execution safety, and the intent it builds ------------------
        v3, intent = self._v3_execution_safety(
            candidate,
            verb=resolved_verb,
            side=side,
            quote=quote,
            quantity=quantity,
            protective_stop=protective_stop,
            take_profit=take_profit,
            exit_plan=exit_plan,
            expires_at=expires_at,
            mark=mark,
        )
        if not v3.passed:
            return self._record(self._fail(decision_id, (v1, v2, v3), confidence=confidence, at=moment))

        result = CandidateVerification(
            decision_id=decision_id,
            passed=True,
            stages=(v1, v2, v3),
            reason_codes=(),
            intent=intent,
            environment=EnvironmentState.PAPER.name,
            confidence=confidence,
            at=iso_utc(moment),
        )
        return self._record(result)

    # -- the three gates ----------------------------------------------------

    def _v1_evidence_and_data(self, candidate: dict[str, Any], moment: datetime) -> GateVerdict:
        """V1 — evidence & data sufficiency. Reads the stage-10 meter and the cited evidence's status.

        This is where the sufficiency meter ``docs/19`` derived and stage 10.2 closed is *read*: a
        candidate backed by a dossier whose judgement is ``INSUFFICIENT`` has not got the knowledge to
        act, and V1 says so. A-02 is the reason confidence is never consulted here — a candidate can be
        arbitrarily confident and still fail V1, because confidence is not evidence.
        """
        reasons: list[str] = []
        evidence_refs: tuple[str, ...] = tuple(candidate.get("evidence_refs") or ())
        checks: dict[str, Any] = {"evidence_refs": list(evidence_refs)}

        if not evidence_refs:
            reasons.append(
                f"{RejectReason.DATA_UNAVAILABLE.value}:the candidate cites no evidence, so there is "
                "nothing to judge sufficiency against"
            )
            return GateVerdict(VerificationStage.V1, False, tuple(reasons), checks)

        # The data half: every cited observation must be a status the system will stand behind.
        statuses: dict[str, str] = {}
        dossier_ids: set[str] = set()
        for ref in evidence_refs:
            row = self._store.get_evidence_ref(ref)
            if row is None:
                statuses[ref] = "MISSING"
                reasons.append(
                    f"{RejectReason.DATA_UNAVAILABLE.value}:cited evidence {ref} is not in the store"
                )
                continue
            status = str(row.get("data_status") or DataStatus.UNAVAILABLE.value)
            statuses[ref] = status
            if status not in SUFFICIENT_DATA_STATUSES:
                reason = (
                    RejectReason.DATA_STALE.value
                    if status == DataStatus.STALE.value
                    else RejectReason.DATA_UNAVAILABLE.value
                )
                reasons.append(f"{reason}:evidence {ref} is {status}, not sufficient to act on")
            dossier_id = row.get("dossier_id")
            if dossier_id:
                dossier_ids.add(str(dossier_id))
        checks["evidence_status"] = statuses

        # The evidence half: the dossier's sufficiency meter must read SUFFICIENT.
        if not dossier_ids:
            reasons.append(
                f"{RejectReason.DATA_UNAVAILABLE.value}:the cited evidence opens no dossier, so the "
                "sufficiency meter has nothing to read"
            )
        else:
            meters: dict[str, str] = {}
            for dossier_id in sorted(dossier_ids):
                dossier = self._store.get_dossier(dossier_id)
                if dossier is None:
                    meters[dossier_id] = "MISSING"
                    reasons.append(
                        f"{RejectReason.DATA_UNAVAILABLE.value}:dossier {dossier_id} is not in the store"
                    )
                    continue
                judgement = str(sufficiency_of(dossier).get("sufficiency") or "")
                meters[dossier_id] = judgement
                if judgement != SUFFICIENCY_SUFFICIENT:
                    reasons.append(
                        f"EVIDENCE_INSUFFICIENT:dossier {dossier_id} reads {judgement or 'INSUFFICIENT'}; "
                        "the stage-10 meter is not SUFFICIENT, so the knowledge to act is not there"
                    )
            checks["dossier_sufficiency"] = meters

        checks["evaluated_at"] = iso_utc(moment)
        passed = not reasons
        return GateVerdict(VerificationStage.V1, passed, tuple(reasons), checks)

    def _v2_risk_and_mandate(
        self,
        candidate: dict[str, Any],
        *,
        quote: Any,
        portfolio: Any | None,
        protective_stop: Decimal | None,
    ) -> tuple[GateVerdict, Decimal]:
        """V2 — risk & mandate compliance. Sizes the risk and checks the environment routes to paper.

        The mandate half is D-059 §3 and ``docs/10`` §3.2 made into a check: an environment that could
        place a live order is *refused* rather than asked, because the paper path never consults
        ``LiveAuthority`` and a GRANTED from here would mean nothing about live trading. The risk half
        is the risk engine's own verdict; the sized quantity it returns is what V3 builds the intent
        with, so a candidate that cannot be sized within limits never reaches execution.
        """
        reasons: list[str] = []
        checks: dict[str, Any] = {"environment": self._environment.name}

        # Mandate: the paper verification path routes to paper execution and refuses a live-capable
        # environment outright. DISABLED is refused too — a system that is off cannot trade.
        if can_place_live_order(self._environment):
            reasons.append(
                f"{RejectReason.LIVE_TRADING_DISABLED.value}:the paper verification path routes to paper "
                f"execution only; environment {self._environment.name} could place a live order and live "
                "authority is DENIED until the owner authorises it"
            )
        elif self._environment is EnvironmentState.DISABLED:
            reasons.append(
                f"{RejectReason.ENVIRONMENT_NOT_AUTHORIZED.value}:environment DISABLED cannot trade; "
                "SHADOW or PAPER routes a candidate to paper execution"
            )
        checks["routes_to_paper"] = self._environment in (
            EnvironmentState.SHADOW,
            EnvironmentState.PAPER,
        )

        # Risk: size the candidate against the portfolio. Without a risk engine, a portfolio or a
        # protective stop there is nothing to size against, and an unsized candidate is not compliant.
        quantity = Decimal("0")
        entry = _quote_price(quote)
        if self._risk is None:
            reasons.append(
                f"{RejectReason.SIZING_UNDETERMINED.value}:no risk engine held, so the candidate cannot "
                "be sized against the mandate's limits"
            )
        elif portfolio is None:
            reasons.append(
                f"{RejectReason.DATA_UNAVAILABLE.value}:no portfolio snapshot supplied, so risk cannot be "
                "measured against what the account already holds"
            )
        elif entry is None or protective_stop is None:
            reasons.append(
                f"{RejectReason.SIZING_UNDETERMINED.value}:entry price or protective stop missing, so the "
                "risk per unit is undetermined"
            )
        else:
            from nexus.risk.engine import PositionSizeRequest

            request = PositionSizeRequest(
                instrument_id=str(candidate.get("instrument_id") or ""),
                venue=str(candidate.get("venue") or ""),
                side="LONG",  # the risk is the same magnitude either side; the engine sizes distance
                entry_price=entry,
                stop_price=protective_stop,
                quote_currency="USD",
            )
            sizing = self._risk.evaluate(request, portfolio)
            checks["risk"] = sizing.to_audit_payload() if hasattr(sizing, "to_audit_payload") else {}
            if not getattr(sizing, "approved", False):
                sizing_reasons = tuple(getattr(sizing, "reasons", ()) or ())
                reasons.extend(
                    sizing_reasons
                    or (
                        f"{RejectReason.RISK_PER_TRADE_EXCEEDED.value}:"
                        "the risk engine did not approve a size",
                    )
                )
            else:
                quantity = Decimal(str(getattr(sizing, "quantity", Decimal("0"))))
                if quantity <= 0:
                    reasons.append(
                        f"{RejectReason.SIZING_UNDETERMINED.value}:the risk engine approved no quantity"
                    )

        passed = not reasons
        return GateVerdict(VerificationStage.V2, passed, tuple(reasons), checks), quantity

    def _v3_execution_safety(
        self,
        candidate: dict[str, Any],
        *,
        verb: DecisionVerb,
        side: str,
        quote: Any,
        quantity: Decimal,
        protective_stop: Decimal | None,
        take_profit: Decimal | None,
        exit_plan: str,
        expires_at: str | None,
        mark: Decimal | None,
    ) -> tuple[GateVerdict, TradeIntent | None]:
        """V3 — execution safety. Confirms the candidate is safe to execute and builds the intent.

        This is the last gate and the only one that produces an artifact: a real price to execute
        against (never synthesised, D-059 §1), an actionable verb, a resolvable side, a positive sized
        quantity, a protective stop that bounds the worst-case loss, and an expiry so a candidate cannot
        be filled against a judgement that has gone stale. ``docs/03`` §5's approval-binding fields are
        what the intent must carry, because Stage 4 approval binds to that immutable intent — so a
        candidate missing one of them is not safely executable and V3 ends it. The fill model's own
        staleness refusal inside the engine is defence in depth behind this, not a substitute for it.
        """
        reasons: list[str] = []
        checks: dict[str, Any] = {}

        if verb not in _ACTIONABLE_VERBS:
            reasons.append(
                f"NOT_ACTIONABLE:verb {verb.value} proposes no trade; only ACCEPT, REDUCE and EXIT reach "
                "execution, and the thesis writer refuses all three so the action lives on the candidate"
            )

        resolved_side = str(side or "").strip().upper()
        if resolved_side not in ("LONG", "SHORT"):
            reasons.append(
                f"{RejectReason.SIZING_UNDETERMINED.value}:side {side!r} is neither LONG nor SHORT"
            )

        price = _quote_price(quote)
        if price is None:
            reasons.append(
                f"{RejectReason.DATA_UNAVAILABLE.value}:no real price to execute against; the platform "
                "never manufactures one (D-059 §1)"
            )
        if quantity <= 0:
            reasons.append(
                f"{RejectReason.SIZING_UNDETERMINED.value}:no positive quantity survived V2, so there is "
                "nothing safe to send"
            )
        if protective_stop is None:
            reasons.append(
                f"{RejectReason.SIZING_UNDETERMINED.value}:no protective stop, so the worst-case loss is "
                "unbounded and the intent is not safely executable"
            )
        if not expires_at:
            reasons.append(
                f"{RejectReason.APPROVAL_EXPIRED.value}:no expiry, so the candidate could be filled "
                "against a judgement that has gone stale"
            )

        checks.update(
            {
                "verb": verb.value,
                "side": resolved_side,
                "price": None if price is None else str(price),
                "quantity": str(quantity),
                "protective_stop": None if protective_stop is None else str(protective_stop),
                "expires_at": expires_at,
                "mark": None if mark is None else str(mark),
            }
        )

        if reasons or price is None or protective_stop is None:
            return GateVerdict(VerificationStage.V3, False, tuple(reasons), checks), None

        # docs/03 §5's worst-case loss: what the position loses if it walks to the protective stop, which
        # is the risk the sizing put on this candidate. Carried on the intent so the approval UI shows
        # exactly what is at risk and nothing downstream has to recompute it from the stop distance.
        max_loss_usd = (quantity * abs(price - protective_stop)).quantize(Decimal("0.01"))

        intent = TradeIntent(
            intent_id=new_id("INT"),
            decision_id=str(candidate.get("decision_id") or ""),
            instrument_id=str(candidate.get("instrument_id") or ""),
            venue=str(candidate.get("venue") or ""),
            account_id=self._account_id,
            side=resolved_side,
            order_type="MARKET",
            quantity=quantity,
            entry_price=price,
            protective_stop=protective_stop,
            take_profit=take_profit,
            max_loss_usd=max_loss_usd,
            quote_currency="USD",
            strategy_id=candidate.get("strategy_id"),
            model_id=candidate.get("model_id"),
            evidence_summary=str(candidate.get("rationale") or ""),
            counter_case=", ".join(candidate.get("counter_evidence_refs") or ()),
            exit_plan=exit_plan,
            idempotency_key=f"verify:{candidate.get('decision_id')}",
            expires_at=expires_at,
            # The intent declares its own environment, so a verified paper intent can never be mistaken
            # for a live one downstream — not even by a reader looking at the ledger row alone.
            environment=EnvironmentState.PAPER.name,
        )
        checks["intent_id"] = intent.intent_id
        checks["intent_digest"] = intent.digest()
        return GateVerdict(VerificationStage.V3, True, (), checks), intent

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _candidate_confidence(candidate: dict[str, Any] | None) -> Decimal | None:
        """The candidate's confidence, carried on the result for observability and never consulted by a
        gate. A-02: it is recorded beside the verdict so a reader can see that a confident candidate
        still failed, which is the point — confidence is not a satisfied requirement."""
        if candidate is None:
            return None
        raw = candidate.get("confidence")
        if raw is None:
            return None
        return Decimal(str(raw))

    def _fail(
        self,
        decision_id: str,
        stages: tuple[GateVerdict, ...],
        *,
        confidence: Decimal | None = None,
        at: datetime,
    ) -> CandidateVerification:
        """End a candidate on its first FAIL. ``stages`` are the verdicts that ran, in order, the last
        of which is the one that failed; the reason codes are their union, de-duplicated and ordered, so
        a candidate ends carrying every reason the gates that ran found."""
        reasons: list[str] = []
        for verdict in stages:
            reasons.extend(verdict.reason_codes)
        return CandidateVerification(
            decision_id=decision_id,
            passed=False,
            stages=stages,
            reason_codes=tuple(dict.fromkeys(reasons)),
            intent=None,
            environment=EnvironmentState.PAPER.name,
            confidence=confidence,
            at=iso_utc(at),
        )

    def _record(self, result: CandidateVerification) -> CandidateVerification:
        """Append the governance record of one verification and return the result with its audit_ref set.

        Audit-only: ``verification.completed`` is deliberately not in ``store.writeahead.PROJECTABLE``,
        so it lands in the chain beside ``execution.refused`` and ``paper.executed`` without needing a
        projection target or a migration. The chain is the governance log (F-46/D-061); the verified
        intent is persisted separately by whoever acts on this result.
        """
        if self._audit is None:
            return result
        entry = self._audit.record("verification.completed", result.to_audit_payload(), actor=self._actor)
        audit_ref = getattr(entry, "record_id", None)
        if audit_ref is None:
            return result
        return CandidateVerification(
            decision_id=result.decision_id,
            passed=result.passed,
            stages=result.stages,
            reason_codes=result.reason_codes,
            intent=result.intent,
            environment=result.environment,
            confidence=result.confidence,
            audit_ref=str(audit_ref),
            at=result.at,
        )
