"""FastAPI application factory.

Endpoints (Phase 2):
  GET  /healthz          liveness
  GET  /readyz           readiness (audit store writable, config valid)
  GET  /v1/status        environment, halt, live authority, phase gate — the truth view
  GET  /v1/audit/verify  hash-chain verification result and head
  GET  /metrics          Prometheus exposition
  POST /v1/halt          engage emergency halt (owner-authenticated)
  POST /v1/halt/release  release halt (owner-authenticated, step-up)

Endpoints added in Phase 3 (market data + instrument master):
  GET  /v1/instruments              the canonical master with per-venue certification states
  GET  /v1/instruments/coverage     what is proven ready, and what is missing
  GET  /v1/instruments/{id}/session whether that instrument should be trading right now
  GET  /v1/data/coverage            what the archive actually holds, per resolution tier

The Phase 3 routes are **read-only**. There is still no endpoint that can place, amend or
cancel an order, and none that accepts a venue credential.

Owner authentication is a bearer token resolved through the secrets provider; no secret is
ever accepted as a query parameter or logged.
"""

from __future__ import annotations

import hmac
import re
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from nexus import DATA_SOURCES, PHASE_GATE, __phase__, __version__
from nexus.audit.log import AuditLog
from nexus.core.config import Settings, get_settings
from nexus.core.environment import EnvironmentState
from nexus.core.errors import NexusError, RejectReason
from nexus.core.ids import iso_utc, utc_now
from nexus.domain.decision import DecisionVerb
from nexus.execution.halt import HaltManager, HaltScope
from nexus.instruments.projection import MasterProjection, project_master
from nexus.instruments.registry import InstrumentRegistry, UnknownInstrument, coverage_report
from nexus.instruments.seed import seed_master
from nexus.instruments.sessions import MarketCalendar
from nexus.intelligence.dossier import (
    DOSSIER_EVENT_TYPE,
    SUFFICIENCY_VALUES,
    VENUE_MAPS_INSTRUMENT_KEY,
    sufficiency_of,
)
from nexus.intelligence.evidence import verify_evidence_checksum
from nexus.observability.metrics import (
    observe_api_request,
    render_metrics,
    set_environment_state,
    set_halt_active,
)
from nexus.risk.authority import evaluate_authority
from nexus.secrets.provider import SecretNotFoundError, get_secret_provider
from nexus.store.recovery import (
    BootRecoveryReport,
    indeterminate_halt_state,
    recover,
)

# Starlette removed the public ``RequestResponseEndpoint`` alias, so the middleware
# callable is typed locally. Keeping it explicit preserves strict-mypy coverage of the
# request-counting middleware without depending on a private symbol.
RequestResponseEndpoint = Callable[[Request], Awaitable[Response]]


class HaltRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=200)
    scope: HaltScope = HaltScope.NEW_ENTRIES
    affected_accounts: tuple[str, ...] = ()
    affected_instruments: tuple[str, ...] = ()


class HaltReleaseRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


def _require_owner(authorization: str | None = Header(default=None)) -> str:
    """Validate the owner bearer token in constant time. 401 on any mismatch."""
    provider = get_secret_provider()
    try:
        expected = provider.get("owner/api-token")
    except SecretNotFoundError:
        # No token configured: refuse rather than allow unauthenticated control actions.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="owner authentication is not configured; control endpoints are disabled",
        ) from None
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
    supplied = authorization.split(" ", 1)[1].strip()
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token")
    return "OWNER"


def create_app(
    *,
    settings: Settings | None = None,
    audit: AuditLog | None = None,
    halt: HaltManager | None = None,
    registry: InstrumentRegistry | None = None,
    calendar: MarketCalendar | None = None,
    archive: Any = None,
    store: Any = None,
    seed: bool = True,
) -> FastAPI:
    """Build the API with explicit dependencies (testable, no global state required).

    ``archive`` is optional: with no archive the Phase 3 routes report that nothing has been
    stored yet rather than an empty dataset, because "no archive" and "archive holds nothing"
    are different facts. That answer is honest; it invents nothing.

    ``registry`` is optional too, and since Stage 7.3 (lever L-C) an absent registry is **seeded**
    rather than left empty: :func:`nexus.instruments.seed.seed_master` writes down the instruments
    whose live evidence exists, each at the rank that evidence supports and no higher, so the
    coverage routes report what has actually been proven instead of ``total=0`` (finding F-3).
    Pass ``seed=False`` to boot an empty master. An **injected** registry is never seeded — what a
    caller built is what the app serves, so a test fixture stays a test fixture.

    Since Stage 8.2 (lever L-B) a seeded master is also **projected** into the system of record, and for
    the same reason it is the only thing that gets projected: the app owns what it seeded. Before this,
    the three seeded instruments existed only in the registry — ``/v1/status`` reported
    ``instrument_master.count = 3`` beside ``persistence.counts.instrument = 0``, because the projector
    for ``instrument.registered`` existed and nothing emitted the event (finding F-16). The projection is
    idempotent at every boot and appends to the audit chain only for an instrument that actually
    changed, so a restart does not grow the chain by three records. An injected registry is not
    projected, exactly as it is not seeded — a test fixture stays a test fixture.
    """
    cfg = settings or get_settings()
    audit_log = audit or AuditLog(store=_default_store(cfg))
    op_store = store if store is not None else _default_operational_store(cfg, audit_log)

    # Stage 6 boot sequence (laws L-1, L-2, L-6): verify the chain, finish audited writes whose
    # projection never landed, re-derive the halt, resolve orders left non-terminal.
    recovery, boot_error = _boot_recovery(audit_log, op_store)
    restored = recovery.halt_state if recovery is not None else None
    if boot_error is not None:
        # Nothing derived from an untrusted chain can be believed — including the absence of a
        # halt. Fail closed into the kill switch instead of serving (L-6).
        restored = indeterminate_halt_state(
            f"boot recovery could not complete ({boot_error.reason.value}): failing closed"
        )
    halt_manager = halt or HaltManager(audit=audit_log, store=op_store, restored_state=restored)
    if halt is not None and restored is not None and restored.active and not halt_manager.active:
        # An injected manager must still honour a durable halt: re-engage at the recovered scope.
        halt_manager.engage(
            scope=restored.scope,
            reason=restored.reason or "boot recovery: durable halt re-applied",
            triggered_by=restored.triggered_by,
            affected_accounts=restored.affected_accounts,
            affected_instruments=restored.affected_instruments,
        )
    master_projection: MasterProjection | None = None
    if registry is None:
        instrument_registry = InstrumentRegistry()
        if seed:
            # Idempotent, offline and recorded: every rung it claims carries the evidence label
            # naming the runs that proved it, and nothing seeded here becomes active (D-002).
            seed_master(instrument_registry)
            # A boot that cannot write the master into the system of record does not serve: the
            # intelligence memory references instruments by id, and a row pointing at an instrument the
            # store has never held is the failure migration 0004's foreign key exists to refuse.
            master_projection = project_master(instrument_registry, audit=audit_log, store=op_store)
    else:
        instrument_registry = registry
    market_calendar = calendar or MarketCalendar()

    app = FastAPI(
        title="NEXUS Core API",
        version=__version__,
        summary="Phase 3 core + market data. Live trading disabled; no venue adapters.",
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    app.state.settings = cfg
    app.state.audit = audit_log
    app.state.halt = halt_manager
    app.state.registry = instrument_registry
    app.state.calendar = market_calendar
    app.state.archive = archive
    app.state.store = op_store
    app.state.master_projection = master_projection
    app.state.recovery = recovery
    app.state.boot_error = boot_error

    # Stage 11: the paper trading platform (D-059). Built here so it shares the one halt manager —
    # an operator who stops the system stops the rehearsal too — and the one audit log, so a
    # simulated trade is recorded in the same chain as everything else and cannot be quietly edited
    # out of history. It has no network client and no credential, and it is not registered with the
    # execution gateway, so PHASE_GATE's `venue_adapters` and `order_capability` stay False.
    from nexus.api.paper import build_paper_platform, register_paper_routes

    # `events=None`: create_app wires no event bus, so the platform publishes to the audit log only.
    # Saying so beats a lookup that guesses at a name.
    #
    # The ledger is the store-backed one, so the blotter outlives this process and is the same blotter
    # the standalone runner writes (F-44). The `hasattr` guard is not decoration: `create_app` accepts
    # an injected store, and a test double that implements the operational surface without the four
    # paper methods would otherwise fail at the first simulated trade rather than at construction.
    # Degrading to the in-process ledger reports `durable: false` truthfully instead of crashing.
    from nexus.store.paper import SqlPaperLedger

    paper_ledger = SqlPaperLedger(op_store) if hasattr(op_store, "record_paper_order") else None
    paper_platform = build_paper_platform(
        cfg, halt=halt_manager, audit=audit_log, events=None, ledger=paper_ledger
    )
    app.state.paper = paper_platform
    register_paper_routes(app, paper_platform)

    @app.middleware("http")
    async def _count_requests(request: Request, call_next: RequestResponseEndpoint) -> Response:
        response: Response = await call_next(request)
        observe_api_request(request.url.path, response.status_code)
        return response

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, Any]:
        return {"status": "ok", "phase": __phase__, "time": iso_utc(utc_now())}

    @app.get("/readyz", tags=["ops"])
    def readyz() -> JSONResponse:
        problems: list[str] = []
        try:
            audit_log.record("health.readiness_probe", {"at": iso_utc(utc_now())})
        except Exception as exc:  # noqa: BLE001 - readiness must report, not raise
            problems.append(f"audit store unwritable: {type(exc).__name__}")
        if boot_error is not None:
            problems.append(f"boot recovery refused: {boot_error.reason.value}")
        if recovery is not None:
            if recovery.halt_indeterminate:
                problems.append("halt state indeterminate at boot: failing closed")
            if recovery.orders_marked_unknown:
                problems.append(
                    f"{len(recovery.orders_marked_unknown)} order(s) UNKNOWN pending reconciliation"
                )
        if cfg.environment not in set(EnvironmentState):
            problems.append("environment state invalid")
        ready = not problems
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"ready": ready, "problems": problems, "environment": cfg.environment.name},
        )

    @app.get("/v1/status", tags=["status"])
    def get_status() -> dict[str, Any]:
        authority = evaluate_authority(
            cfg,
            halt_active=halt_manager.state.blocks_new_entries(),
            kill_switch_active=halt_manager.state.blocks_all_trading(),
            phase_gate_complete=False,  # Phase 2: Phases 0-9 are not complete
            venue_live_verified=False,
            mandate_active=False,
        )
        set_environment_state(int(cfg.environment))
        set_halt_active(halt_manager.state.scope.value, halt_manager.state.active)
        return {
            "app": {"name": cfg.app_name, "version": __version__, "phase": __phase__},
            "phase_gate": PHASE_GATE,
            "environment": cfg.environment.name,
            "time_utc": iso_utc(utc_now()),
            "halt": halt_manager.state.to_dict(),
            "live_authority": authority.to_dict(),
            # Published beside live_authority on purpose: the two answers look similar and mean
            # opposite things, and a dashboard that showed one without the other would invite the
            # reader to confuse a rehearsal with an authorisation.
            "paper": {
                "enabled": paper_platform.enabled,
                "simulated": True,
                "environment": "PAPER",
                "can_place_live_orders": False,
                "is_venue_adapter": False,
                "stats": paper_platform.loop.stats().to_dict(),
            },
            "risk_limits_provisional": True,  # O-002: exact numbers pending Risk Policy
            "cost_constraint": "D-019 zero-cost: free tools/APIs/data only",
            "alert_channels": {
                "in_app": cfg.alerts.in_app_enabled,
                "telegram": cfg.alerts.telegram_enabled,
                "web_push": cfg.alerts.webpush_enabled,
                "email": cfg.alerts.email_enabled,
                "sms": False,  # BLOCKED by D-019 (O-006)
                "whatsapp": False,  # BLOCKED by D-019 (O-006)
            },
            "venue_adapters": [],  # trading adapters: none exist in Phase 3
            "market_data_sources": {
                "enabled": bool(DATA_SOURCES),
                "sources": list(DATA_SOURCES),
                "authenticated": False,
                "read_only": True,
                "order_capable": False,
                "cost_usd": 0,
            },
            "instrument_master": {
                "count": len(instrument_registry),
                "active": len(instrument_registry.active()),
                # How many of them the system of record actually holds. This pair is the observable
                # F-16 was found by (3 beside 0); reporting only the registry side would have left the
                # fix invisible in the one place the defect was visible.
                "projected": _projected_instruments(op_store),
            },
            "archive": {"configured": archive is not None},
            "persistence": _persistence_status(op_store, recovery, boot_error),
        }

    @app.get("/v1/audit/verify", tags=["audit"])
    def verify_audit() -> dict[str, Any]:
        breaks = audit_log.verify()
        return {
            "records": audit_log.length,
            "chain_head": audit_log.chain_head,
            "intact": not breaks,
            "breaks": [{"seq": b.seq, "record_id": b.record_id, "reason": b.reason} for b in breaks],
        }

    @app.post("/v1/halt", tags=["control"], status_code=status.HTTP_200_OK)
    def engage_halt(
        payload: HaltRequest,
        owner: str = Depends(_require_owner),
    ) -> dict[str, Any]:
        state = halt_manager.engage(
            scope=payload.scope,
            reason=payload.reason,
            triggered_by=owner,
            affected_accounts=payload.affected_accounts,
            affected_instruments=payload.affected_instruments,
        )
        return {"engaged": True, "halt": state.to_dict()}

    @app.post("/v1/halt/release", tags=["control"])
    def release_halt(
        payload: HaltReleaseRequest,
        owner: str = Depends(_require_owner),
    ) -> dict[str, Any]:
        state = halt_manager.release(reason=payload.reason, released_by=owner)
        return {"released": True, "halt": state.to_dict()}

    @app.get("/v1/instruments", tags=["instruments"])
    def list_instruments() -> dict[str, Any]:
        """The canonical master: one economic instrument, many venue representations."""
        return instrument_registry.snapshot().to_dict()

    @app.get("/v1/instruments/coverage", tags=["instruments"])
    def instrument_coverage() -> dict[str, Any]:
        """What is proven ready for research / paper / live, and what is still missing.

        Readiness follows certification, never enthusiasm: an instrument appears under
        ``ready_for_live`` only when a venue mapping has reached LIVE_VERIFIED.
        """
        report = coverage_report(instrument_registry)
        return {
            **report.to_dict(),
            "live_trading_enabled": False,  # Phase 3: structurally impossible
            "note": "readiness_for_live describes certification only; live authority is DENIED",
        }

    @app.get("/v1/instruments/{instrument_id}/session", tags=["instruments"])
    def instrument_session(instrument_id: str, exchange: str | None = None) -> dict[str, Any]:
        """Whether this instrument should be trading right now, and how sure we are.

        ``confidence`` matters as much as ``is_open``: a PARTIAL answer means the weekday rule
        is known but the holiday list is not, so weekend/holiday silence is expected while a
        midweek gap is not.
        """
        try:
            instrument = instrument_registry.require(instrument_id)
        except UnknownInstrument:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"unknown instrument: {instrument_id}",
            ) from None
        resolved_exchange = exchange or (instrument.mappings[0].venue.value if instrument.mappings else None)
        session = market_calendar.status(
            instrument_id=instrument.instrument_id,
            asset_class=instrument.asset_class,
            exchange=resolved_exchange,
            now=utc_now(),
        )
        return session.to_dict()

    @app.get("/v1/intelligence/dossiers", tags=["intelligence"])
    def list_dossiers(
        instrument_id: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
        evidence: bool = True,
    ) -> dict[str, Any]:
        """The research dossiers, newest first — and what the approved view asks for that cannot be served.

        Read-only by construction: there is no write verb in this module. A dossier is opened by
        :func:`nexus.intelligence.open_dossier`, audited as ``dossier.opened``; the audit chain is the
        record and this serves its projection, so ``served_from`` says so rather than letting a reader
        assume the row is the original.

        ``view_gaps`` is part of the response, not a comment in the source. ``docs/03`` J-04 and
        ``docs/10`` §3.1 fix what the Intelligence Centre's dossier view must show, and several of those
        elements have no column to come from. A route that served what it can and stayed silent about the
        rest would render as complete, which is the failure ``/v1/data/coverage`` was written to avoid
        when it distinguished "no archive" from "archive holds nothing". The same distinction is kept
        here: ``empty`` is not ``None`` when there are no dossiers, and it says why.
        """
        rows = op_store.dossiers(instrument_id=instrument_id, limit=limit)
        dossiers = [_dossier_view(op_store, row, with_evidence=evidence) for row in rows]
        return {
            "count": len(dossiers),
            "dossiers": dossiers,
            "served_from": "operational projection of the audit chain (R-1); the chain is the record",
            "vocabularies": DOSSIER_VOCABULARIES,
            "empty": None if dossiers else _no_dossiers_yet(instrument_id),
            "view_gaps": DOSSIER_VIEW_GAPS,
            "note": (
                "a stance is a research disposition and never a trade signal — docs/03 J-04's exit "
                "condition is 'Research completion ≠ trade signal', and live authority is DENIED"
            ),
        }

    @app.get("/v1/intelligence/dossiers/{dossier_id}", tags=["intelligence"])
    def dossier_detail(dossier_id: str) -> dict[str, Any]:
        """One case, which is what ``docs/03`` J-04 step 1 selects. 404 when the id is unknown.

        A 404 and not an empty 200: an unknown id is a caller error, and answering it with a successful
        empty body would make a typo indistinguishable from a case that was opened and holds nothing.
        """
        row = op_store.get_dossier(dossier_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"unknown dossier: {dossier_id}",
            )
        return {
            "dossier": _dossier_view(op_store, row, with_evidence=True),
            "served_from": "operational projection of the audit chain (R-1); the chain is the record",
            "vocabularies": DOSSIER_VOCABULARIES,
            "view_gaps": DOSSIER_VIEW_GAPS,
        }

    @app.get("/v1/data/coverage", tags=["data"])
    def data_coverage() -> dict[str, Any]:
        """What the first-party archive actually holds — never what was requested.

        Without an archive configured this reports ``configured: false`` rather than an empty
        dataset, because "no archive" and "archive holds nothing" are different facts.
        """
        if archive is None:
            return {
                "configured": False,
                "files": 0,
                "bytes": 0,
                "partitions": {},
                "note": "no archive configured; nothing has been persisted",
            }
        manifest = archive.manifest()
        return {
            "configured": True,
            **manifest,
            "retention_policy": "D-024 tiered: ticks 30d, 1m bars 12mo, 5m/daily indefinite",
            "coverage_is_honest": "partitions list what exists; absence means no data, not a query failure",
        }

    @app.get("/metrics", tags=["ops"], include_in_schema=False)
    def metrics() -> Response:
        return Response(content=render_metrics(), media_type="text/plain; version=0.0.4")

    @app.exception_handler(HTTPException)
    async def _http_exc(_request: Request, exc: HTTPException) -> JSONResponse:
        # Never echo credentials back; details are already written to be safe.
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    audit_log.record(
        "api.app_created",
        {"version": __version__, "phase": __phase__, "environment": cfg.environment.name},
    )
    return app


#: What the approved dossier view asks for that this route cannot serve, and why. Each element names the
#: document that asks for it, so the gap is a recorded fact rather than an absence nobody mentioned.
DOSSIER_VIEW_GAPS: tuple[dict[str, Any], ...] = (
    {
        "element": "contradictions highlighted and linked",
        "asked_by": "docs/10 §3.1 (dossier view); docs/03 J-04 step 4",
        "why_not_servable": (
            "partly served since Stage 8.5, and the part that is not has no column to come from either. "
            "evidence_ref.contradicts now exists (migration 0005_memory_beliefs, F-18's fourth gap), so a "
            "recorded disagreement is linked in both directions inside the chronology — contradicts stored, "
            "contradicted_by derived by a scan of this dossier's own rows — and contradiction_count says how "
            "many distinct pairs the case holds. Three things are still not servable. Nothing *detects* a "
            "disagreement: the column records a claim made by whoever wrote the row, so two sources that "
            "contradict each other and were never linked stay unlinked. The derived reverse direction is "
            "scoped to one dossier, so a contradiction recorded between rows in different cases appears in "
            "neither scan. And nothing decides which side is wrong, which is what 'highlighted' needs beyond "
            "a count: docs/12 §1.3's law (A-02+A-08) is that no gate can be satisfied by a confidence value, "
            "so the higher-confidence row does not win here and no code computes a winner"
        ),
        "deferred_by": "D-051 deferred this gap to the stage-10 memory_item writer, and Stage 8.5 has now "
        "landed and filled the linking half of it. The detection half and the verdict half have no batch "
        "behind them and no ruling",
    },
    {
        "element": "counter-thesis",
        "asked_by": "docs/03 J-04 step 1; docs/10 §3.1",
        "why_not_servable": (
            "no column. dossier.uncertainty is served and is the nearest thing, but 'what is unresolved' "
            "is not 'the case against', and this route does not present one as the other"
        ),
        "deferred_by": None,
    },
    {
        "element": "publication time in the evidence table",
        "asked_by": "docs/03 J-04 step 2 ('source, publication time, observation time')",
        "why_not_servable": (
            "evidence_ref holds observed_at (the venue's stamp) and retrieved_at (our clock at receipt). "
            "A source's own publication moment has no column, so the first of J-04's three times is not "
            "recordable. Stage 8.4 closed F-14 by giving all four adapters a real receipt time, and that "
            "does not reach this gap: a receipt time says when we got it, not when the source published "
            "it, so J-04's first time is exactly as unrecordable as it was"
        ),
        "deferred_by": "D-051 scheduled this gap's batch as Stage 8.4, and 8.4 has now landed without "
        "filling it — its ruling scoped it to F-14's expensive half alone, with no new tables, no new "
        "columns and no writer wiring, so no third timestamp arrived with it. Nothing is scheduled for "
        "this gap now",
    },
    {
        "element": "research depth Tier 0–4",
        "asked_by": "docs/03 §7; docs/10 §3.1 (attention priorities)",
        "why_not_servable": (
            "no column, and no tier is defined anywhere in the repository — four references across docs/ "
            "and zero definitions, with docs/02:420 using 'Tier 4' inconsistently. D-065 (Q2 a) defers the "
            "ladder rather than inventing it, because defining a tier here is the one thing stage 10 is "
            "chartered not to do"
        ),
        "deferred_by": "Stage 11 — D-065 (Q2 a) defers the undefined ladder to where docs/10 §3.2 finalises "
        "the gate definitions; stage 10 records it undefined and invents nothing",
    },
    {
        "element": "freshness",
        "asked_by": "docs/03 J-04 step 4; docs/10 §3.1",
        "why_not_servable": (
            "partly served, and the part that is not matters: each evidence row's data_status is what its "
            "writer was told when the row was recorded, and nothing re-evaluates it against the current "
            "clock. A row recorded LIVE stays LIVE in the projection forever, so serving that column as "
            "'freshness' without this qualification would be misleading"
        ),
        "deferred_by": None,
    },
    {
        "element": "quant result with run id",
        "asked_by": "docs/10 §3.1",
        "why_not_servable": (
            "the run id is served — every dossier and every evidence row carries audit_ref, which is the "
            "link into the audit chain. No quantitative result is computed anywhere in src/, so there is "
            "nothing to attach it to"
        ),
        "deferred_by": None,
    },
    {
        "element": "knowledge-sufficiency meter",
        "asked_by": "docs/10 §3.1 (context rail: 'meter with stated basis and what it is sufficient for')",
        "why_not_servable": (
            "the meter is served and one half of it is not. D-065 (Q1 a) ruled the closed vocabulary and "
            "stage 10.2 built it: sufficiency is a declared judgement (INSUFFICIENT or SUFFICIENT) served "
            "with its basis and its target, so the rail's 'meter with stated basis and what it is sufficient "
            "for' is servable. What is not served is the bar — the threshold that turns a judgement into a "
            "V1 pass or fail — which docs/10 §3.2 reserves for Stage 11, and a judgement a writer asserts "
            "is not yet a reading computed against that bar"
        ),
        "deferred_by": "Stage 11 — the bar (what passes V1); the meter's vocabulary was closed by stage 10.2 "
        "under D-065 (Q1 a)",
    },
    {
        "element": "beliefs with confidence band, validity interval and change conditions",
        "asked_by": "docs/03 §7; docs/10 §3.1",
        "why_not_servable": (
            "all three now exist and none of the three is served here. Stage 8.5 added F-18's valid_from, "
            "valid_until and change_conditions (migration 0005_memory_beliefs) and the writer that fills "
            "them (intelligence/memory.py, audited as memory.recorded); Stage 8.8 added the confidence "
            "band F-24 named — confidence_low and confidence_high (migration 0009_memory_confidence_band, "
            "D-057's ruling 2) — so the band is no longer the missing third it was when this gap was first "
            "recorded. But this route serves dossiers and their evidence only: there is no memory_item "
            "route, so a belief and its band are recordable and not readable over HTTP. F-24 is CLOSED "
            "(D-064) on the band; what remains unbatched is the route that would serve a memory item"
        ),
        "deferred_by": "D-051 deferred this gap to the stage-10 memory_item writer; Stage 8.5 has now landed "
        "the interval and the change conditions and Stage 8.8 has landed the band (F-24, CLOSED by "
        "D-064), so all three columns exist and the writer refuses a confidence that has neither "
        "interval nor conditions. What is still deferred to the stage-10 writer is a route that serves "
        "memory items, which has no batch behind it",
    },
    {
        "element": "disposition with reason code",
        "asked_by": "docs/10 §3.1",
        "why_not_servable": (
            "the disposition is served as stance, but dossier has no reason-code column. Reason codes "
            "live on DecisionRecord, and a dossier is not a decision"
        ),
        "deferred_by": None,
    },
)

#: Which words a dossier's fields are allowed to hold, and where each vocabulary comes from. ``None``
#: means nothing in the repository declares one, which is itself the answer a reader needs.
DOSSIER_VOCABULARIES: dict[str, dict[str, Any]] = {
    "stance": {
        "values": [member.value for member in DecisionVerb],
        "source": "domain/decision.py DecisionVerb — the schema default 'ABSTAIN' is a member, and "
        "docs/03 §7 with docs/10 §3.1 name this vocabulary for the intelligence layer's disposition",
        "enforced_by": "the writer (intelligence/dossier.py); the column is TEXT and the schema does not",
    },
    "sufficiency": {
        "values": list(SUFFICIENCY_VALUES),
        "source": "D-065 ruled the closed vocabulary (Q1 a) and stage 10.2 built it: INSUFFICIENT, which "
        "claims nothing, plus SUFFICIENT, which claims a judgement and needs both a basis and a target. "
        "docs/15 §6's L-E kept it a string until stage 10 defined the meter, and this is that definition; "
        "a numeric value is still refused first, because docs/12 §1.3's law is that no gate can be "
        "satisfied by a confidence value",
        "enforced_by": "the writer (intelligence/dossier.py) refuses a number, then any string outside "
        "SUFFICIENCY_VALUES — which refuses '85%' for being undeclared rather than numeric — and refuses "
        "SUFFICIENT with no basis or no target",
    },
    "state": {
        "values": None,
        "source": "the schema default 'DRAFT' is the only value declared anywhere",
        "enforced_by": "nothing — free text, passed through",
    },
}


def _no_dossiers_yet(instrument_id: str | None) -> dict[str, Any]:
    """What an empty dossier list means, which is not the same as the list being empty."""
    scope = "for this instrument" if instrument_id else "at all"
    return {
        "meaning": f"no dossier has been opened {scope}",
        "writer": f"nexus.intelligence.open_dossier exists since Stage 8.3 and is audited as "
        f"{DOSSIER_EVENT_TYPE}",
        "callers": "none yet — nothing in src/ opens a dossier, which is the same limitation Stage 8.2 "
        "recorded for record_evidence. The writer is built and unwired on purpose: wiring it means "
        "deciding what the system should research, and that is not this batch's ruling",
        "not_a_fault": "the route works and the table exists; an empty list here is an honest empty, the "
        "distinction /v1/data/coverage draws between 'no archive' and 'archive holds nothing'",
    }


def _verified(evidence: tuple[dict[str, Any], ...]) -> list[dict[str, Any]]:
    """Each evidence row with its checksum recomputed. ``None`` in a stored checksum verifies False."""
    return [{"checksum_ok": verify_evidence_checksum(item)} for item in evidence]


def _dossier_view(store: Any, row: dict[str, Any], *, with_evidence: bool) -> dict[str, Any]:
    """One dossier as the view serves it: the columns, the pinned payload keys lifted out, the chronology.

    Evidence is ordered oldest first here even though ``store.evidence_refs`` returns newest first,
    because ``docs/10`` §3.1 asks the dossier view for a *chronology* and a chronology runs forwards.
    """
    payload = row.get("payload")
    body: dict[str, Any] = payload if isinstance(payload, dict) else {}
    sufficiency = sufficiency_of(row)
    evidence = store.evidence_refs(dossier_id=str(row.get("dossier_id")))
    # The reverse of `contradicts`, derived here rather than stored. The column points one way and
    # `evidence_ref` has no back-link, so "which rows contradict this one" is a scan — and the scan is
    # scoped to the dossier being served, which is what this view can honestly show. A contradiction
    # recorded between two rows in *different* dossiers appears in neither scan, which is one of the
    # reasons the gap below stays open after Stage 8.5 rather than closing.
    contradicted_by: dict[str, list[str]] = {}
    pairs: set[tuple[str, str]] = set()
    for item in evidence:
        target = item.get("contradicts")
        if not target:
            continue
        mine = str(item.get("evidence_id"))
        contradicted_by.setdefault(str(target), []).append(mine)
        pair = sorted((mine, str(target)))
        pairs.add((pair[0], pair[1]))
    chronology = [
        {
            "evidence_id": item.get("evidence_id"),
            "source": item.get("source"),
            "kind": item.get("kind"),
            "observed_at": item.get("observed_at"),
            "retrieved_at": item.get("retrieved_at"),
            "observed_at_source": (item.get("payload") or {}).get("observed_at_source"),
            "apparent_latency_seconds": (item.get("payload") or {}).get("apparent_latency_seconds"),
            "data_status": item.get("data_status"),
            "locator": item.get("locator"),
            "checksum": item.get("checksum"),
            # Recomputed here from the row rather than trusted: the checksum covers ten stored fields
            # (F-21 widened it from one to nine, and Stage 8.5 added `contradicts` when migration 0005
            # added the column), so this is the first place in the system where an evidence row's
            # integrity is actually checked instead of merely recorded.
            "checksum_ok": verify_evidence_checksum(item),
            "audit_ref": item.get("audit_ref"),
            # Both directions of a recorded disagreement. `contradicts` is stored; `contradicted_by` is
            # derived by the scan above and is scoped to this dossier. Neither says which side is wrong,
            # and nothing here computes a winner: docs/12 §1.3's law (A-02+A-08) is that no gate can be
            # satisfied by a confidence value, so a higher confidence beside a contradiction is a fact
            # about the row and not a verdict on it.
            "contradicts": item.get("contradicts"),
            "contradicted_by": sorted(contradicted_by.get(str(item.get("evidence_id")), [])),
        }
        for item in sorted(
            evidence, key=lambda item: (str(item.get("retrieved_at")), str(item.get("evidence_id")))
        )
    ]
    return {
        "dossier_id": row.get("dossier_id"),
        "instrument_id": row.get("instrument_id"),
        "venue": row.get("venue"),
        VENUE_MAPS_INSTRUMENT_KEY: body.get(VENUE_MAPS_INSTRUMENT_KEY),
        "state": row.get("state"),
        "stance": row.get("stance"),
        "summary": row.get("summary"),
        "uncertainty": row.get("uncertainty"),
        **sufficiency,
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "audit_ref": row.get("audit_ref"),
        "evidence_count": len(evidence),
        "evidence_checksums_verify": (
            None if not evidence else all(entry["checksum_ok"] for entry in _verified(evidence))
        ),
        # Distinct linked pairs inside this dossier, so a case that holds a disagreement says so once, at
        # the top, rather than only in the row a reader happens to expand. A count is the smallest honest
        # form of the "highlighted" docs/10 §3.1 asks for: it draws attention without deciding anything.
        "contradiction_count": len(pairs),
        "chronology": chronology if with_evidence else None,
        "payload": body,
    }


def _default_operational_store(cfg: Settings, audit_log: AuditLog) -> Any:
    """Operational state, on the same footing as the audit chain (R-1 / D-042).

    R-1 makes SQLite the single-node system of record for governance *and* operational state, with
    market time series in the Parquet archive — so by default this is the same file the audit chain
    lives in. When the caller explicitly chose an ephemeral audit log (``NEXUS_AUDIT_BACKEND=memory``
    or an injected in-memory store) the operational store is ephemeral too: a durable operational
    state next to a volatile record of why it changed would be worse than either choice alone. The
    ordering of those rules and the reasons for each are in ``nexus.store.factory``, which this
    delegates to and the paper runner shares.
    """
    from nexus.store.factory import open_operational_store

    # Delegated rather than restated. `nexus.paper.runner` opens the same store through the same
    # function, so "both processes write one blotter" cannot go false by one of the two derivations
    # being edited — which is how a shared-store claim usually dies: both processes keep starting and
    # keep serving, from different files.
    return open_operational_store(cfg, audit=audit_log)


def _boot_recovery(audit_log: AuditLog, op_store: Any) -> tuple[BootRecoveryReport | None, NexusError | None]:
    """Run boot recovery, converting a refusal into state the endpoints can report honestly."""
    try:
        return recover(audit=audit_log, store=op_store), None
    except NexusError as exc:
        return None, exc


def _projected_instruments(op_store: Any) -> int | str:
    """Instrument rows in the system of record, or the reason there are none to count."""
    try:
        return int(op_store.counts().get("instrument", 0))
    except NexusError as exc:
        return exc.reason.value


def _persistence_status(
    op_store: Any,
    recovery: BootRecoveryReport | None,
    boot_error: NexusError | None,
) -> dict[str, Any]:
    """What the system of record is, and what boot recovery found (A-06: status on the wire)."""
    migrations = getattr(op_store, "migrations", None)
    try:
        counts: dict[str, Any] = op_store.counts()
    except NexusError as exc:
        counts = {"error": exc.reason.value}
    path = getattr(op_store, "path", None)
    return {
        # Asked of the store rather than assumed: hard-coding "sqlite" here made the endpoint claim
        # one engine while publishing another's DSN beside it.
        "engine": getattr(op_store, "engine", "unknown"),
        "role": "system of record for governance + operational state (R-1 / D-042)",
        "time_series": "parquet+zstd archive under the D-024 retention ladder",
        "path": None if path in (None, ":memory:") else str(path),
        "ephemeral": path == ":memory:",
        "migrations": migrations.to_dict() if migrations is not None else None,
        "counts": counts,
        "boot_recovery": recovery.to_dict() if recovery is not None else None,
        "boot_error": None
        if boot_error is None
        else {"reason": boot_error.reason.value, "detail": boot_error.detail},
    }


#: PostgreSQL URL spellings accepted in ``NEXUS_DATABASE_URL``. ``postgres://`` is what several
#: managed platforms hand out and ``postgresql+psycopg://`` is what this repository's own
#: ``.env.example`` advertised before the scheme was refused, so both are normalised to the one
#: spelling psycopg actually parses rather than being passed through to fail.
_POSTGRES_SCHEMES = ("postgresql+psycopg://", "postgresql://", "postgres://")


def _scheme_of(url: str) -> str:
    """The scheme of a database URL and nothing else.

    A refusal is persisted, surfaced in the UI and readable by anyone who can open a dossier, so its
    context has to survive contact with a URL that carries a password. ``url.split(":", 1)[0]`` is
    safe for ``postgresql://user:pw@host/db``, where the scheme always precedes the first colon, and
    unsafe for the keyword form psycopg also accepts — ``host=db password=secret dbname=nexus`` has no
    colon at all, so the whole string, password included, becomes the "scheme". Only a real
    ``scheme://`` prefix is reported; anything else is named as not a URL.
    """
    match = re.match(r"^([A-Za-z][A-Za-z0-9+.\-]*)://", url)
    return match.group(1) if match else "<not-a-url>"


def _postgres_dsn(url: str) -> str | None:
    """psycopg's connection string for a database URL, or ``None`` if it is not a PostgreSQL one.

    The name stays because `tests/test_postgres_store.py` reasons about it by name; the rule itself
    lives in ``nexus.store.factory`` so the paper runner and the API cannot disagree about which
    schemes point at a server.
    """
    from nexus.store.factory import postgres_dsn

    return postgres_dsn(url)


def _default_store(cfg: Settings) -> Any:
    """SQLite audit store under ./data by default; in-memory only when explicitly asked for.

    An unrecognised ``database_url`` scheme is **refused**, not downgraded. The audit log is the
    system's evidence trail: silently substituting an in-memory store discards it on every restart
    while liveness, readiness and every health check keep reporting success. ``NatsEventBus``
    states the house rule for exactly this situation — "events are never silently discarded" — and
    the audit store is held to the same standard.

    This was reachable by following the documented configuration. `.env.example` showed
    ``postgresql+psycopg://...`` as the compose variant while no Postgres store existed, so an
    operator bringing up the stack alongside TimescaleDB got an ephemeral audit log and no error —
    the worst possible outcome for a system whose decisions must be auditable after the fact.
    Choosing memory is what ``NEXUS_AUDIT_BACKEND=memory`` is for, and it is explicit.
    """
    import os

    from nexus.audit.log import InMemoryAuditStore, SqliteAuditStore

    if os.environ.get("NEXUS_AUDIT_BACKEND", "sqlite").lower() == "memory":
        return InMemoryAuditStore()
    url = cfg.database_url
    if url.startswith("sqlite:///"):
        return SqliteAuditStore(url.removeprefix("sqlite:///"))
    dsn = _postgres_dsn(url)
    if dsn is not None:
        # Imported here rather than at module scope so a default install, which has no Postgres
        # driver, never pays for it and never fails on an import it does not need.
        from nexus.store.pg import PostgresError
        from nexus.store.postgres import PostgresAuditStore

        try:
            return PostgresAuditStore(dsn)
        except PostgresError as exc:
            # A missing driver or an unreachable server is a configuration fault, not a runtime
            # one, and it must not be answered by quietly keeping the chain in memory.
            raise NexusError(
                RejectReason.CONFIG_INVALID,
                f"NEXUS_DATABASE_URL selects PostgreSQL but the audit store could not be opened: "
                f"{exc}. Refusing to start rather than keeping the audit log in memory, where it "
                "would be lost on every restart while still reporting healthy.",
                retryable=False,
                context={"scheme": _scheme_of(url)},
            ) from exc
    # Only the scheme goes into the context. A database URL can carry a password, and the refusal
    # is persisted and surfaced in the UI, so nothing past the first colon is safe to keep.
    raise NexusError(
        RejectReason.CONFIG_INVALID,
        "NEXUS_DATABASE_URL names a scheme this build does not implement; sqlite:/// and "
        "postgresql:// are the two it does. Refusing to start rather than keeping the audit log in "
        "memory, where it would be lost on every restart while still reporting healthy. Set "
        "NEXUS_AUDIT_BACKEND=memory to choose an ephemeral audit log explicitly.",
        retryable=False,
        context={"scheme": _scheme_of(url)},
    )
