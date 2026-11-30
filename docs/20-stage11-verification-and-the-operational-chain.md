# Stage 11.2–11.4 — the A-08 verification gates, the decision pipeline, and the operational chain

**Status: BUILT — the chain runs end to end in a single process. The two-process production wiring is
recorded as F-48 and awaits a ruling.**

This document records four batches that together close the gap `docs/18` §10.1 left open. Stage 11
built the paper platform and its loop, but the loop turns an analyzer's verdict straight into a
`TradeIntent` (`paper/realtime.py`'s `_trade`) — which is the one path `docs/12` §1.3's **A-08**
forbids (*intelligence reaches execution only through the verification engine's three gates*), and the
reason the four intelligence writers were each built, tested and left uncalled. `docs/10` §3.2 named
the three gates and reserved their definitions for Stage 11; these batches are those definitions, the
chain that feeds them, and the proof the chain runs.

| Batch | What it built | Commit |
|---|---|---|
| 10.2 | The sufficiency meter: `sufficiency` closed to `{INSUFFICIENT, SUFFICIENT}` | `12eb03e` |
| 11.2 | The A-08 verification engine: V1, V2, V3 | `96a7ea2` |
| 11.3 | The decision pipeline: the four writers wired to the gates | `7469514` |
| 11.4 | The operational chain, end to end: observation → fill or gated refusal | `5510f8c` |

---

## 1. Stage 10.2 — the sufficiency meter (D-065 Q1 a, built)

`docs/19` derived the meter's shape and D-065 ruled its vocabulary: a **closed binary judgement**, not
an invented scale. Stage 10.2 builds it.

- `intelligence/dossier.py` gains `SUFFICIENCY_SUFFICIENT = "SUFFICIENT"` and the closed tuple
  `SUFFICIENCY_VALUES = (INSUFFICIENT, SUFFICIENT)`. `open_dossier` refuses any string outside the
  tuple **after** the numeric refusal — which is what closes the `'85%'` leak `docs/19` §2.1 measured:
  `float('85%')` raises, so the numeric guard let it through, and the membership guard refuses it as a
  judgement nobody declared rather than as a number. The positive word is `SUFFICIENT` (`docs/19` §6.3's
  recommendation: the antonym of the declared default, the root of the column's own name); what it is
  sufficient *for* stays in `sufficiency_target`, which is why the old `'SUFFICIENT_FOR_REVIEW'` fixture
  was wrong — it folded the target into the judgement.
- `api/app.py`'s `DOSSIER_VOCABULARIES["sufficiency"]["values"]` now declares the tuple instead of
  `None`; `DOSSIER_VIEW_GAPS` #7 (knowledge-sufficiency meter) is discharged to the vocabulary with the
  **bar** (what passes V1) re-deferred to Stage 11 per `docs/10` §3.2, and gap #4 (research depth
  Tier 0–4) is re-deferred to Stage 11 per D-065 Q2 (a) rather than left unscheduled.
- **No migration**: the column stays `TEXT NOT NULL DEFAULT 'INSUFFICIENT'`; closing the vocabulary is
  writer-enforcement. `MIGRATIONS` stays at **9**.

The tests were **re-aimed, not left green under names that contradict the code** — the writer class is
`TestTheSufficiencyVocabularyIsClosed`, the arbitrary `'SUFFICIENT_FOR_REVIEW'` fixture is now refused
and that refusal is asserted, and the route vocabulary test asserts the declared set.

---

## 2. Stage 11.2 — the A-08 verification engine

`execution/verification.py` is the three gates `docs/10` §3.2 reserved for Stage 11. A candidate is a
recorded thesis (the research case) plus the action it proposes; the gates run in order, **short-circuit
on the first FAIL**, and build a `TradeIntent` only when all three pass. Any FAIL ends the candidate with
a reason code.

- **V1 — evidence & data sufficiency.** Reads the stage-10 meter and the cited evidence's `data_status`.
  A dossier that reads `INSUFFICIENT`, or evidence that is `STALE`/`UNAVAILABLE`/`FAULT`, fails. This is
  where the meter stage 10.2 closed is *read*. **A-02** is why confidence is never consulted here: the
  result carries a candidate's confidence beside its verdict so a reader can see a confident candidate
  still failed, and no gate reads it.
- **V2 — risk & mandate compliance.** Sizes the risk against the portfolio (the risk engine's verdict is
  obeyed, not overridden) and checks the mandate: a live-capable environment (`PILOT`/`LIVE`) is
  **refused rather than asked**, because the paper path never consults `LiveAuthority` (D-059 §3) and
  live authority is DENIED until the owner authorises it; `SHADOW`/`PAPER` route to paper execution.
- **V3 — execution safety.** Builds the intent only from real inputs: a real price (never manufactured,
  D-059 §1), an actionable verb, a resolvable side, a positive sized quantity, a protective stop that
  bounds the worst-case loss, and an expiry. The thesis row never carries the action — `record_thesis`
  refuses `ACCEPT`/`REDUCE`/`EXIT` (J-04) — so the verb arrives on the candidate, beside the research
  case that backs it.

The verdict is audited as `verification.completed`, **deliberately absent from `PROJECTABLE`**, so it
lands in the chain beside `execution.refused` with no projection target and no migration.

---

## 3. Stage 11.3 — the decision pipeline

`intelligence/pipeline.py`'s `DecisionPipeline` is the one caller in `src/nexus` of all four
intelligence writers, and it is the chain A-08 requires. One observation goes in and a *verified
candidate* comes out:

1. **Open a dossier** — the research case, carrying the sufficiency judgement the intelligence layer
   asserts (written here, read by V1).
2. **Record the observation as evidence** — the real quote with the `data_status` the freshness gate gave
   it, cited into the dossier.
3. **Record a belief** — the estimate with its band, validity interval and change conditions, citing the
   evidence (`docs/10` §3.1: a point estimate without them is a defect).
4. **Record a candidate thesis** — at `ABSTAIN` with a reason code, never at an execution verb (J-04).
5. **Verify** — V1/V2/V3. A FAIL ends the candidate with its reason codes.

The pipeline **records and verifies; it does not execute**. Execution stays with whoever owns the engine
and its blotter, so a refusal is as complete an outcome as a fill. The intelligence assertions
(sufficiency and its basis and target, the rationale, the belief) are **inputs, never derivations from
the confidence** — A-02 again.

The wiring **re-aims the guards rather than deleting them**: each "nothing in src calls this writer yet"
test now asserts the pipeline is the *only* caller, so a second path that writes intelligence outside the
gated chain is caught. `intelligence/__init__.py`'s "All four are built and none is wired" and "a gate
this repository has not built yet" are corrected, because a green docstring that contradicts the tree is
the overclaim this repository refuses.

---

## 4. Stage 11.4 — the operational chain, end to end

`tests/test_operational_chain.py` assembles the pieces into the rehearsal the owner asked for and proves
it runs, in a **single process** — the only shape F-46 permits to both trade and write the audit chain
(see §5). A real `QuoteRecord` is driven through the `DecisionPipeline` and, only when the gates verify
it, through the `PaperTradingEngine`:

- A **LIVE, SUFFICIENT** candidate writes all four intelligence rows (read back from the store), clears
  V1/V2/V3, fills 0.5 BTC against the real quote at the ask plus adverse cost, lands one durable blotter
  fill, moves the account, and audits every step — `dossier.opened`, `evidence.recorded`,
  `memory.recorded`, `decision.recorded`, `verification.completed`, `paper.executed` — in the one chain.
- An **INSUFFICIENT** candidate is ended by V1 and **never reaches the engine**: no intent, no fill, no
  position, an empty blotter. This is A-08's whole point, asserted rather than claimed.
- A risk engine that refuses stops at V2 the same way, and the refusal is audited beside the research
  that produced it.

The chain proven here is exactly the one the owner named: **data → intelligence (dossier/evidence/
beliefs) → candidate thesis → sufficiency meter → V1/V2/V3 → paper execution → durable blotter.** The
blotter is the stage-11.1 durable one, so a dashboard reading the same store sees the fills; the
intelligence rows are served by the existing `/v1/intelligence` routes.

---

## 5. F-48 — the two-process production topology has no place that is both fed and chain-writing

**Found while wiring stage 11.4. OPEN. The next finding id is F-49.**

The operational chain writes the audit chain at five points (four writers plus the verdict). F-46
(D-061) established that the **runner process may not append to the audit chain**: two processes may
share a database but may not both write the chain, because `AuditLog` seeds its `HashChain` from the
store at construction and holds `last_hash` and `seq` in memory, so a second writer is refused with
`IntegrityError: UNIQUE constraint failed: audit_log.seq` (measured in `docs/18` §7.7). The API is the
single chain writer. But the API's paper loop is **deliberately unfed** (`docs/18` §7.4: *sharing a
blotter is not sharing a feed*), and `docs/18` §4 argued a live polling loop out of the request/response
service on purpose.

So in the two-process production topology the fed process (the runner) may not write the chain, and the
chain-writing process (the API) is not fed. **There is no process that is both**, which is exactly what
the operational chain needs. Stage 11.4 therefore proves the chain in a **single process**, where one
writer holds the chain and the same process is fed — no collision, F-46 intact.

**Recommendation (grounded, not yet ruled).** Run the operational chain in a **single-process
operational mode**: one process boots the store *and* the audit chain, feeds the loop, runs the pipeline
and the gates, and executes on the paper engine, writing the shared blotter. This is F-46-compliant
because there is one chain writer. The two-process split (fed runner + chain-writing API) stays correct
for the *blotter-only* rehearsal Stage 11 shipped; what it cannot host is the intelligence chain, which
writes the chain. The alternatives — a second chain (violates the single-chain law), the runner writing
the chain (the measured `IntegrityError`), or feeding the API's loop (reintroduces the polling-in-a-
request-service problem §4 rejected) — are each worse. The open question for the owner is whether the
operational chain runs single-process beside the existing two-process blotter rehearsal, or replaces it.

**What F-48 does not block.** The chain is built, wired and proven end to end (§4). The gates enforce
A-08 (an insufficient candidate never executes). The four writers are no longer uncalled. What remains
is *which process hosts the chain in production* — a topology ruling, not a missing capability.

---

## 6. Measurements

| Batch | Gate | mypy | ruff | MIGRATIONS |
|---|---|---|---|---|
| 10.2 | 1,734 passed / 2 skipped (+7) | 75 clean | check + format clean | 9 |
| 11.2 | 1,783 passed / 2 skipped (+49) | 76 clean | 112 files clean | 9 |
| 11.3 | 1,805 passed / 2 skipped (+22) | 77 clean | 114 files clean | 9 |
| 11.4 | 1,811 passed / 2 skipped (+6) | 77 clean | 115 files clean | 9 |

Every batch CI-green on `arena/06913352-nexus-ai` (all five jobs: backend lint·types·tests, secret
scanning, runtime smoke, compose config, container image). No batch added a migration; no checksum moved.

---

## 7. What this document does not claim

1. **No strategy is validated.** The analyzer is still `docs/18` §10.1's momentum-and-imbalance heuristic
   with default parameters. The chain proves the *plumbing* — that a judgement travels the gates and only
   a verified one executes — not that any judgement makes money.
2. **No live market data was analysed.** The sandbox has no venue egress; the quote flow is constructed.
3. **The bar is still Stage 11's to finalise.** V1 reads the meter; *which* judgement passes V1 (the
   threshold `docs/10` §3.2 reserves) is encoded as "the meter must read `SUFFICIENT` and the evidence
   must be live", which is the definition these batches derived from the law, not a number fitted to data.
4. **The two-process production wiring is not done.** F-48 records precisely why and recommends the
   single-process operational mode; the ruling is the owner's.
5. **The dashboard does not yet serve the verification trail.** `docs/10` §3.2's "verified candidate
   queue" and "verification trail with timestamps" chrome is reserved; the verdicts are in the audit
   chain (`verification.completed`) but no route projects them, and `verification.completed` is
   deliberately not in `PROJECTABLE`. The dossiers and the blotter the chain produces *are* served by the
   existing routes.
