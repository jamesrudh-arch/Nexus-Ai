"""The paper trading API surface (Stage 11, D-059).

Ten routes under ``/v1/paper``. They exist so the dashboard can watch the machine run, and so an
operator can start, stop and reset a rehearsal without editing configuration.

**None of them can place an order.** That is not a property of careful implementation, it is a
property of what is underneath: :mod:`nexus.paper` has no network client and no credential, and the
engine it exposes reports ``can_place_live_orders: False``. Every response here also carries
``"simulated": true`` and ``"environment": "PAPER"``, because ``docs/03`` §3.5 forbids a screen that
shows a simulated balance without saying so, and the cheapest way to guarantee that is to make the
API unable to omit it.

The route names are deliberately the obvious ones — ``/v1/paper/orders``, ``/v1/paper/positions``.
Renaming them to slip past CI's "no trading route" assertion would have been easy and would have
made that assertion weaker than it looks: a lexical ban on the word ``order`` is satisfied by a route
called ``/v1/paper/blotter`` that really does send orders. The assertion is now semantic as well as
lexical, and it checks the paper namespace explicitly, which is a stronger gate than the one it
replaces.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from nexus.paper.account import PaperAccount, rebuild_from_fills
from nexus.paper.analysis import AnalysisConfig, QuoteFlowAnalyzer
from nexus.paper.engine import PaperTradingEngine
from nexus.paper.fill_model import FillModelConfig, SimulatedFillModel
from nexus.paper.realtime import EquityFractionSizer, PaperTradingLoop

__all__ = ["PaperPlatform", "build_paper_platform", "register_paper_routes"]


@dataclass(slots=True)
class PaperPlatform:
    """The assembled machine. One per process, owned by the app."""

    engine: PaperTradingEngine
    loop: PaperTradingLoop
    analyzer: QuoteFlowAnalyzer
    enabled: bool
    stream_interval: float
    #: The feed spec this process is configured with. Published because it is configured — and
    #: published *beside* ``has_feed``, because on its own it would imply this process acts on it.
    configured_feed: str = ""
    #: Whether anything in **this** process produces quotes for the loop. The API's answer is no:
    #: the runner is the process that fetches, and it feeds its own loop.
    has_feed: bool = False

    def feed_disclosure(self) -> dict[str, Any]:
        """State plainly where this loop's quotes come from, or that nothing provides them.

        A loop with no feeder still reports ``running: true``, because it *is* running — it is
        running and starving, and those are two facts one boolean cannot carry. Measured on a live
        process: ``POST /v1/paper/start`` answered ``started: true`` with ``running: true``, and eight
        seconds later ``quotes_observed`` and ``instruments_tracked`` were both still ``0``. Nothing
        in that response said so, and a reader of a dashboard showing a Start button that appears to
        work concludes the machine is trading. It is not, and the process is the only party that
        knows.
        """
        # `feed_reason`, not `reason`: the start route already answers with a `reason` when the
        # platform is disabled, and two different facts sharing one key is how a UI shows the wrong
        # one. They never collide at runtime, but a reader of the response cannot know that.
        if self.has_feed:
            return {"feed": self.configured_feed or None, "feed_state": "FED", "feed_reason": None}
        return {
            "feed": None,
            "feed_state": "NO_FEED_IN_THIS_PROCESS",
            "configured_feed": self.configured_feed or None,
            "feed_reason": (
                "NO_FEED_IN_THIS_PROCESS: this loop consumes quotes, but nothing in this process "
                "produces them, so quotes_observed stays 0 and no analysis ever runs. The paper "
                "runner (`python -m nexus.paper.runner`) is the process that fetches free public "
                "quotes and feeds its own loop; this API serves state. Configured here and unused: "
                f"{self.configured_feed or '(unset)'}."
            ),
        }

    def describe(self) -> dict[str, Any]:
        return {
            "platform": "paper",
            "enabled": self.enabled,
            "simulated": True,
            "environment": "PAPER",
            "can_place_live_orders": False,
            "is_venue_adapter": False,
            "adapter_count": self.engine.adapter_count,
            "network_access": False,
            "credentials_required": False,
            "stream_interval_seconds": self.stream_interval,
            **self.feed_disclosure(),
            "engine": self.engine.describe(),
            "analyzer": self.analyzer.describe(),
            "loop": self.loop.describe(),
        }

    def marks(self) -> dict[tuple[str, str], Decimal]:
        """The last real price observed for every instrument the loop has seen.

        Positions are marked with these, so unrealised P&L is computed from real data. An instrument
        with no observation is simply absent, and the snapshot then reports that the position is
        carried at its entry price instead of pretending to have a mark.
        """
        marks: dict[tuple[str, str], Decimal] = {}
        for entry in self.loop.recent(limit=10_000):
            key = (str(entry.get("instrument_id", "")), str(entry.get("venue", "")))
            if key in marks:
                continue
            mark = self.analyzer.mark(*key)
            if mark is not None:
                marks[key] = mark
        return marks


def build_paper_platform(
    settings: Any,
    *,
    halt: Any | None = None,
    audit: Any | None = None,
    events: Any | None = None,
    ledger: Any | None = None,
) -> PaperPlatform:
    """Assemble the platform from configuration.

    Nothing here reads a credential or opens a connection. If ``paper_enabled`` is false the engine
    and loop are still built — so the routes can answer "disabled" truthfully rather than 404 — but
    the background worker is never started.

    ``ledger`` decides whether the blotter outlives the process. Omitted, the engine keeps a bounded
    in-process log that says ``durable: false``; passed the store-backed ledger, the same routes are
    served from the database and every process reading it sees the same trades.
    """
    starting = Decimal(str(settings.paper_starting_cash))
    account = PaperAccount(
        account_id=settings.paper_account_id,
        currency=settings.paper_currency,
        simulated_cash=starting,
        starting_cash=starting,
    )
    # F-47 (D-063): the account is a *projection* of the durable blotter, and a projection that is never
    # reconciled shows a fresh `starting_cash / 0 fills` account beside a full blotter on every restart —
    # the disagreement the dashboard rendered before this batch. So when a ledger is passed, rebuild the
    # account from the blotter rather than trusting the empty projection. The rebuild replays only the
    # fills *since the last reset boundary*: that is what makes it correct across a reset and not merely
    # across a restart, because replaying every surviving fill would reproduce the pre-reset account,
    # which is exactly the defect F-47 named. No boundary yet (never reset) replays the whole blotter.
    if ledger is not None and hasattr(ledger, "last_reset"):
        boundary = ledger.last_reset(account_id=settings.paper_account_id)
        since = str(boundary["reset_at"]) if boundary else None
        blotter_fills = [
            fill
            for fill in ledger.fills(limit=100_000)
            if since is None or str(fill.get("filled_at", "")) > since
        ]
        account = rebuild_from_fills(
            account_id=settings.paper_account_id,
            fills=blotter_fills,
            currency=settings.paper_currency,
            starting_cash=starting,
        )
    fill_model = SimulatedFillModel(
        FillModelConfig(
            slippage_bps=Decimal(str(settings.paper_slippage_bps)),
            commission_bps=Decimal(str(settings.paper_commission_bps)),
            minimum_commission=Decimal(str(settings.paper_minimum_commission)),
            latency_ms=int(settings.paper_latency_ms),
            max_quote_age_seconds=Decimal(str(settings.paper_max_quote_age_seconds)),
            respect_displayed_size=bool(settings.paper_respect_displayed_size),
            refuse_delayed_data=bool(settings.paper_refuse_delayed_data),
        )
    )
    analyzer = QuoteFlowAnalyzer(
        AnalysisConfig(
            minimum_history=int(settings.paper_minimum_history),
            window=int(settings.paper_analysis_window),
            momentum_threshold_bps=Decimal(str(settings.paper_momentum_threshold_bps)),
            max_quote_age_seconds=Decimal(str(settings.paper_max_quote_age_seconds)),
            confidence_low=Decimal(str(settings.paper_confidence_low)),
            confidence_high=Decimal(str(settings.paper_confidence_high)),
        )
    )
    # `ledger=None` gives the engine its bounded in-process default, which reports `durable: false`.
    # Passing the store-backed one is what makes a paper result survive a restart and be visible to
    # every process reading the same database (F-44).
    engine = PaperTradingEngine(
        account=account,
        fill_model=fill_model,
        halt=halt,
        ledger=ledger,
        audit=audit,
        events=events,
    )
    watchlist = tuple(part.strip() for part in str(settings.paper_watchlist or "").split(",") if part.strip())
    loop = PaperTradingLoop(
        engine=engine,
        analyzer=analyzer,
        sizer=EquityFractionSizer(
            risk_fraction=Decimal(str(settings.paper_risk_fraction)),
            max_position_notional=Decimal(str(settings.paper_max_position_notional)),
        ),
        events=events,
        audit=audit,
        account_id=settings.paper_account_id,
        min_analysis_interval_seconds=Decimal(str(settings.paper_min_analysis_interval_seconds)),
        post_trade_cooldown_seconds=Decimal(str(settings.paper_post_trade_cooldown_seconds)),
        max_open_positions=int(settings.paper_max_open_positions),
        watchlist=watchlist,
    )
    return PaperPlatform(
        engine=engine,
        loop=loop,
        analyzer=analyzer,
        enabled=bool(settings.paper_enabled),
        stream_interval=float(settings.paper_stream_interval_seconds),
        configured_feed=str(settings.paper_feed or ""),
        # Nothing in this process calls `loop.on_quote`, so the loop is unfed here by design: the
        # runner is the process that polls, and putting a poller in a request/response service is
        # what the two-process split exists to avoid.
        has_feed=False,
    )


def register_paper_routes(app: FastAPI, platform: PaperPlatform) -> None:
    """Attach the ten paper routes to ``app``.

    Declared directly on the app rather than through an ``APIRouter``: this FastAPI version leaves an
    object without a ``.path`` in ``app.routes`` for an included router, and CI walks ``app.routes``
    to assert that no route can place an order. A route the assertion cannot see is worse than one it
    refuses, so these are declared the same way the other thirteen are.
    """

    @app.get("/v1/paper", tags=["paper"])
    def paper_overview() -> dict[str, Any]:
        """What the platform is, what it assumes, and what it has done."""
        return {
            **platform.describe(),
            "stats": platform.loop.stats().to_dict(),
            "account": platform.engine.snapshot(platform.marks()).to_dict(),
        }

    @app.get("/v1/paper/account", tags=["paper"])
    def paper_account() -> dict[str, Any]:
        """Simulated balances, positions and P&L, marked with the last real prices observed."""
        snapshot = platform.engine.snapshot(platform.marks())
        return {
            "simulated": True,
            "environment": "PAPER",
            "disabled": not platform.enabled,
            **snapshot.to_dict(),
        }

    @app.get("/v1/paper/orders", tags=["paper"])
    def paper_orders(limit: int = 200) -> dict[str, Any]:
        """The blotter: every simulated order and why each did or did not fill."""
        orders = platform.engine.orders(limit=min(max(limit, 1), 1000))
        return {
            "simulated": True,
            "environment": "PAPER",
            "count": len(orders),
            "orders": list(reversed(orders)),
        }

    @app.get("/v1/paper/fills", tags=["paper"])
    def paper_fills(limit: int = 500) -> dict[str, Any]:
        """Executions, each carrying the real quote it filled against and the cost applied."""
        fills = platform.engine.fills(limit=min(max(limit, 1), 5000))
        return {
            "simulated": True,
            "environment": "PAPER",
            "count": len(fills),
            "total_commission": str(
                sum((Decimal(str(f.get("commission", "0"))) for f in fills), Decimal("0"))
            ),
            "fills": list(reversed(fills)),
        }

    @app.get("/v1/paper/positions", tags=["paper"])
    def paper_positions() -> dict[str, Any]:
        """Open simulated positions, each saying whether its mark is a real price or the entry."""
        snapshot = platform.engine.snapshot(platform.marks())
        return {
            "simulated": True,
            "environment": "PAPER",
            "count": snapshot.open_position_count,
            "positions_marked_with_real_data": snapshot.positions_marked_with_real_data,
            "positions_carried_at_entry": list(snapshot.positions_carried_at_entry),
            "positions": [p for p in snapshot.positions if Decimal(p["quantity"]) != 0],
        }

    @app.get("/v1/paper/analysis", tags=["paper"])
    def paper_analysis(limit: int = 50) -> dict[str, Any]:
        """The most recent real-time verdicts, with the evidence that produced each."""
        recent = platform.loop.recent(limit=min(max(limit, 1), 500))
        return {
            "simulated": True,
            "environment": "PAPER",
            "count": len(recent),
            "analyzer": platform.analyzer.describe(),
            "confidence_band": [
                str(platform.analyzer.config.confidence_low),
                str(platform.analyzer.config.confidence_high),
            ],
            "analyses": list(reversed(recent)),
        }

    @app.get("/v1/paper/stream", tags=["paper"])
    async def paper_stream() -> StreamingResponse:
        """Server-sent events: the account and loop stats as they change.

        Poll-backed at ``paper_stream_interval_seconds`` rather than push-backed, and the interval is
        stated in every frame so a reader can see the latency they are looking at. The ruled stack
        (docs/03 §3.5) allows native SSE from our own API; this is that, with no paid realtime
        service in the path.
        """
        interval = platform.stream_interval

        async def frames() -> Any:
            yield (
                "event: hello\n"
                + json.dumps(
                    {
                        "simulated": True,
                        "environment": "PAPER",
                        "interval_seconds": interval,
                        "can_place_live_orders": False,
                    }
                )
                + "\n\n"
            )
            while True:
                marks = platform.marks()
                payload = {
                    "simulated": True,
                    "environment": "PAPER",
                    "interval_seconds": interval,
                    "account": platform.engine.snapshot(marks).to_dict(),
                    "stats": platform.loop.stats().to_dict(),
                    "latest_analysis": platform.loop.recent(limit=1),
                }
                yield f"event: paper\n{json.dumps(payload, default=str)}\n\n"
                await asyncio.sleep(interval)

        return StreamingResponse(
            frames(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/v1/paper/start", tags=["paper"])
    def paper_start() -> dict[str, Any]:
        """Start the background real-time loop. It consumes quotes; it cannot send anything."""
        if not platform.enabled:
            return {
                "started": False,
                "reason": "PAPER_DISABLED:NEXUS_PAPER_ENABLED is false",
                "simulated": True,
                "environment": "PAPER",
            }
        platform.loop.start()
        return {
            "started": True,
            "simulated": True,
            "environment": "PAPER",
            "can_place_live_orders": False,
            **platform.feed_disclosure(),
            "stats": platform.loop.stats().to_dict(),
        }

    @app.post("/v1/paper/stop", tags=["paper"])
    def paper_stop() -> dict[str, Any]:
        """Stop the loop. Queued quotes are dropped and the count is reported, not hidden."""
        platform.loop.stop()
        return {
            "stopped": True,
            "simulated": True,
            "environment": "PAPER",
            **platform.feed_disclosure(),
            "stats": platform.loop.stats().to_dict(),
        }

    @app.post("/v1/paper/reset", tags=["paper"])
    def paper_reset() -> dict[str, Any]:
        """Return the account to its starting capital — and say what that does not touch.

        A reset replaces the account, which is a *projection*, and clears the engine's idempotency map.
        It does not delete the blotter, and now that the blotter is durable that difference is
        observable rather than theoretical: the rows this platform wrote are still in ``paper_order``
        and ``paper_fill`` after the reset, still served by ``/v1/paper/orders`` and ``/v1/paper/fills``,
        and still replayable by ``rebuild_from_fills``.

        Not deleting them is the decision, not an oversight. The ledger is the system of record and the
        account a projection of it, so a control that returned capital to its starting balance by
        destroying the evidence of what it was returned from could not be audited — and "a paper result
        must never be quoted without its account id and start time" is precisely the rule that would
        become unenforceable. The reset is therefore recorded by what it *appends*, not by what it leaves
        behind: it writes a boundary marker to ``paper_reset`` (F-47, D-063), so the blotter stays
        append-only but now carries the reset, and the response publishes that boundary beside the
        retained counts so a caller sees the marker rather than inferring it from the account's
        ``created_at``.

        This closes **F-47**, which Stage 11.1 raised when it made the blotter durable and thereby turned
        a non-question into a finding: across a reset the projection and the record disagreed
        permanently, because the blotter carried no reset marker and a rebuild over the surviving rows
        reproduced the *pre-reset* account. The marker is the fix — ``rebuild_from_fills`` and the
        startup reconcile in ``build_paper_platform`` now replay only the fills later than the latest
        boundary, so a rebuild stops at the reset instead of undoing it. Before the blotter was durable
        the disagreement was invisible — both the account and the blotter were in-process and both were
        cleared — so making the blotter durable is what turned a non-question into a finding, and the
        boundary is what closes it. The rows are still never deleted: the marker bounds them, it does not
        replace them.
        """
        starting = Decimal(str(platform.engine.account.starting_cash))
        orders_before, fills_before = (
            len(platform.engine.orders(limit=100_000)),
            len(platform.engine.fills(limit=100_000)),
        )
        platform.loop.stop()
        platform.engine.reset()
        orders_after = platform.engine.orders(limit=100_000)
        fills_after = platform.engine.fills(limit=100_000)
        boundary = platform.engine.reset_boundary()
        return {
            "reset": True,
            "simulated": True,
            "environment": "PAPER",
            "starting_cash": str(starting),
            "account": platform.engine.snapshot().to_dict(),
            # The durable boundary this reset appended (F-47, D-063): ``epoch`` is which reset this is
            # (1, 2, 3 …) and ``reset_at`` is the instant a rebuild replays fills after. Published so the
            # marker is visible rather than something a caller has to know to look for in ``paper_reset``.
            "reset_boundary": (
                {"epoch": boundary["epoch"], "reset_at": boundary["reset_at"]} if boundary else None
            ),
            # What the reset did not touch: equal before and after by construction, and published
            # because a control whose side effects a caller has to guess is a control that gets
            # misused. An operator who believes this discarded the history will quote the rebuilt
            # curve as a fresh one, which is the mistake the account id and start time rule exists to
            # prevent.
            "blotter_retained": {
                "orders": len(orders_after),
                "fills": len(fills_after),
                "orders_before_reset": orders_before,
                "fills_before_reset": fills_before,
                "deleted": 0,
            },
        }
