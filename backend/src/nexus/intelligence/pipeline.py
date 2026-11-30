"""The decision pipeline — the intelligence chain wired to the A-08 gates, end to end.

This is the path ``docs/12`` §1.3's A-08 requires intelligence to take to reach execution, and the one
the paper platform was built without. Stage 11's loop turns an analyzer's verdict straight into a
``TradeIntent`` (``paper/realtime.py``'s ``_trade``), which is why the four intelligence writers —
``open_dossier``, ``record_evidence``, ``record_memory_item``, ``record_thesis`` — have had nothing
downstream of them: every one was built, tested and left uncalled. The pipeline calls all four, in
order, and hands the candidate they produce to the verification engine (``execution/verification.py``)
so that nothing reaches the paper engine except through V1, V2 and V3.

One observation goes in and a *verified candidate* comes out:

1. **Open a dossier** — a research case for the instrument and venue, carrying the sufficiency
   judgement the intelligence layer asserts (``INSUFFICIENT`` claims nothing; ``SUFFICIENT`` needs a
   basis and a target). The stage-10 meter is written here and *read* by V1.
2. **Record the observation as evidence** — the real quote, with the ``data_status`` the freshness gate
   gave it, cited into the dossier so V1 can judge whether the data is sufficient to act on.
3. **Record a belief** — the point estimate with its confidence band, validity interval and change
   conditions, citing the evidence (``docs/10`` §3.1: a point estimate without them is a defect).
4. **Record a candidate thesis** — the research case citing the evidence. It is recorded at ``ABSTAIN``
   with a reason code, never at an execution verb, because ``record_thesis`` refuses ``ACCEPT``/
   ``REDUCE``/``EXIT`` (``docs/03`` J-04: research completion ≠ trade signal). The *action* is proposed
   beside the row and verified by the gates; it is never stored on it.
5. **Verify** — V1 reads the meter and the evidence status, V2 sizes the risk and checks the mandate,
   V3 builds the intent only from real inputs. A FAIL at any gate ends the candidate with a reason code.

The pipeline records and verifies; it does not execute. Handing the verified intent to the paper engine
stays with whoever owns the engine and its blotter (the loop), so the pipeline composes the chain
without taking over the machine — and a refusal is as complete an outcome as a fill, carried back with
the reason codes that ended it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from nexus.core.ids import iso_utc, utc_now
from nexus.data.freshness import DataStatus
from nexus.domain.decision import DecisionVerb
from nexus.execution.intent import TradeIntent
from nexus.execution.verification import CandidateVerification, VerificationEngine
from nexus.intelligence.dossier import SUFFICIENCY_INSUFFICIENT, open_dossier
from nexus.intelligence.evidence import record_evidence
from nexus.intelligence.memory import record_memory_item
from nexus.intelligence.thesis import record_thesis

__all__ = ["DecisionPipeline", "ProposedCandidate"]


@dataclass(frozen=True, slots=True)
class ProposedCandidate:
    """What one observation produced as it travelled the chain: the rows it wrote and the verdict.

    ``verification.intent`` is non-``None`` only when all three gates passed, so ``intent`` is the one
    thing safe to hand to the paper engine — and ``None`` is a complete outcome, not an error: a
    candidate that fails a gate is ended with a reason code, which is what A-08 asks for.
    """

    dossier_id: str
    evidence_id: str
    memory_id: str | None
    decision_id: str
    verification: CandidateVerification
    data_status: str
    at: str = field(default_factory=lambda: iso_utc(utc_now()))

    @property
    def intent(self) -> TradeIntent | None:
        return self.verification.intent

    @property
    def passed(self) -> bool:
        return self.verification.passed

    @property
    def reason_codes(self) -> tuple[str, ...]:
        return self.verification.reason_codes

    def to_dict(self) -> dict[str, Any]:
        return {
            "dossier_id": self.dossier_id,
            "evidence_id": self.evidence_id,
            "memory_id": self.memory_id,
            "decision_id": self.decision_id,
            "data_status": self.data_status,
            "passed": self.passed,
            "reason_codes": list(self.reason_codes),
            "intent_id": None if self.intent is None else self.intent.intent_id,
            "verification": self.verification.to_dict(),
            "at": self.at,
        }


class DecisionPipeline:
    """Composes the four intelligence writers and the verification engine into one callable chain.

    The pipeline holds the collaborators that do not change between candidates — the audit chain, the
    store, the verifier, the freshness gate — and takes the per-observation context on :meth:`propose`.
    It writes real rows through the real writers, so every candidate it proposes is durable, audited and
    readable through the same intelligence routes the dashboard already serves; nothing here is a
    in-memory shortcut that would make the chain look connected while the store stayed empty.
    """

    def __init__(
        self,
        *,
        audit: Any,
        store: Any,
        verifier: VerificationEngine,
        data_gate: Any | None = None,
        actor: str = "PIPELINE",
    ) -> None:
        self._audit = audit
        self._store = store
        self._verifier = verifier
        self._data_gate = data_gate
        self._actor = actor

    def propose(
        self,
        *,
        instrument_id: str,
        venue: str,
        action_verb: DecisionVerb | str,
        side: str,
        quote: Any,
        observed_at: datetime,
        retrieved_at: datetime,
        source: str,
        locator: str = "",
        rationale: str,
        uncertainty: str,
        sufficiency: str = SUFFICIENCY_INSUFFICIENT,
        sufficiency_basis: str = "",
        sufficiency_target: str = "",
        confidence: Decimal | str | None = None,
        belief_body: str = "",
        belief_change_conditions: str = "",
        belief_valid_from: datetime | None = None,
        belief_valid_until: datetime | None = None,
        data_status: DataStatus | str | None = None,
        evidence_payload: dict[str, Any] | None = None,
        mark: Decimal | None = None,
        portfolio: Any | None = None,
        protective_stop: Decimal | None = None,
        take_profit: Decimal | None = None,
        exit_plan: str = "",
        expires_at: str | None = None,
        now: datetime | None = None,
    ) -> ProposedCandidate:
        """Run one observation through the whole chain and return the verified candidate.

        The intelligence assertions (``sufficiency`` and its basis and target, the ``rationale``, the
        ``uncertainty``, the belief) are inputs, not derivations: the pipeline records what the
        intelligence layer judged and never invents a judgement from the confidence, because A-02 is the
        law that a confidence value satisfies no gate. ``data_status`` is taken from the freshness gate
        when one is held and the quote can be assessed, and otherwise must be stated.
        """
        moment = now or utc_now()
        resolved_status = self._resolve_data_status(quote, data_status)

        # 1. The research case. The stage-10 meter is written here; V1 reads it back.
        dossier = open_dossier(
            audit=self._audit,
            store=self._store,
            summary=rationale,
            uncertainty=uncertainty,
            instrument_id=instrument_id,
            venue=venue,
            sufficiency=sufficiency,
            sufficiency_basis=sufficiency_basis,
            sufficiency_target=sufficiency_target,
        )

        # 2. The observation as evidence, cited into the dossier, carrying the status the data has.
        evidence = record_evidence(
            audit=self._audit,
            store=self._store,
            source=source,
            observed_at=observed_at,
            retrieved_at=retrieved_at,
            data_status=resolved_status,
            locator=locator,
            dossier_id=dossier.dossier_id,
            payload=evidence_payload or {},
            actor=self._actor,
        )
        evidence_id = str(evidence.evidence_id)

        # 3. A belief citing the evidence — a point estimate with its band, interval and change
        #    conditions, because docs/10 §3.1 makes a bare point estimate a defect. Optional: a
        #    candidate with no belief stated still travels the rest of the chain.
        memory_id: str | None = None
        if belief_body:
            memory = record_memory_item(
                audit=self._audit,
                store=self._store,
                body=belief_body,
                subject=f"{instrument_id}@{venue}",
                confidence=confidence,
                valid_from=belief_valid_from or observed_at,
                valid_until=belief_valid_until,
                change_conditions=belief_change_conditions or "the next observation supersedes this one",
                evidence_ids=(evidence_id,),
                actor=self._actor,
            )
            memory_id = str(memory.memory_id)

        # 4. The candidate thesis, citing the evidence. Recorded at ABSTAIN with a reason code: the
        #    writer refuses the execution verbs, so the action is proposed to the gates, never stored.
        thesis = record_thesis(
            audit=self._audit,
            store=self._store,
            rationale=rationale,
            instrument_id=instrument_id,
            venue=venue,
            verb=DecisionVerb.ABSTAIN,
            reason_codes=("RESEARCH_COMPLETE",),
            evidence_refs=(evidence_id,),
            confidence=confidence,
            actor=self._actor,
        )

        # 5. The gates. V1 reads what steps 1–2 wrote; V2 sizes and checks the mandate; V3 builds the
        #    intent only from real inputs. A FAIL ends the candidate here, with its reason codes.
        verification = self._verifier.verify(
            thesis.decision_id,
            verb=action_verb,
            side=side,
            quote=quote,
            mark=mark,
            portfolio=portfolio,
            protective_stop=protective_stop,
            take_profit=take_profit,
            exit_plan=exit_plan,
            expires_at=expires_at,
            now=moment,
        )

        return ProposedCandidate(
            dossier_id=dossier.dossier_id,
            evidence_id=evidence_id,
            memory_id=memory_id,
            decision_id=thesis.decision_id,
            verification=verification,
            data_status=str(resolved_status),
            at=iso_utc(moment),
        )

    def _resolve_data_status(self, quote: Any, stated: DataStatus | str | None) -> str:
        """The status the evidence is recorded with: the freshness gate's verdict on the quote when one
        is held, otherwise the status the caller stated, otherwise ``UNAVAILABLE`` — the evidence
        writer's own default, and the safe side, because an unassessed observation is not assumed live."""
        if self._data_gate is not None and quote is not None:
            try:
                result = self._data_gate.check_quote(quote)
            except Exception:  # noqa: BLE001 - a gate that cannot assess the quote falls back, never guesses
                result = None
            status = getattr(result, "status", None)
            if status is not None:
                return status.value if isinstance(status, DataStatus) else str(status)
        if stated is None:
            return DataStatus.UNAVAILABLE.value
        return stated.value if isinstance(stated, DataStatus) else str(stated)
