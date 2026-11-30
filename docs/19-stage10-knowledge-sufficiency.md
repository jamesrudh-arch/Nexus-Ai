# Stage 10 — Knowledge sufficiency: the meter, the bar, and the vocabulary

**Status: RESEARCH — RULED (D-065); build awaits one input** · Branch `arena/06913352-nexus-ai`
**Scope authority: D-057 ruling 4, restated in `docs/16` §12.3** · **Decision recorded: D-065** · **Findings raised: none — the next finding id stays F-48**
**Question: stage 10.1's own, in §6 below — Q1 ruled (a), Q2 ruled (a)** · **One gap text re-aimed (batch activity, not a finding): `DOSSIER_VIEW_GAPS` #8, the re-aim 8.8 missed**

*This is a research-and-measurement batch, not a build batch — the kind 8.1 and 9.1 were. It opens with a
derivation and a question, recorded now rather than invented later, because `docs/16` §12.3 is explicit that
no document defines the meter, the bar, or the vocabulary of what the dossier is sufficient **for**. §6 posed
the question; **D-065 ruled both parts at their marked recommendation** — Q1 (a), a binary judgement
vocabulary, and Q2 (a), the Tier 0–4 ladder deferred to Stage 11. The rulings are written underneath each
recommendation rather than into it, the way `docs/18` keeps a question's ruling beside its recommendation.
Q1 (a) settles the **shape** of the vocabulary and leaves one input open — the positive judgement word, which
the option said the owner names and this batch will not invent — so the build (stage 10.2) is authorised in
shape and gated on that word, recommended in §6.3.*

---

## 1. What stage 10 is, and what opens it

The only stage map in the repository — `design/build_board52.py`'s P-2 tuple, the intelligence-to-execution
path — puts this batch at step 2:

> **Knowledge sufficiency · stage 10 · does the dossier meet the sufficiency bar for this instrument/session?**

with steps 2–3 drawn **dashed** until stages 10 and 11 deliver them, under `docs/12` §1.3's two laws:

- **A-02** — confidence is never a satisfied requirement;
- **A-08** — intelligence reaches execution only through the verification engine's three gates.

The scope authority is `docs/16` §12.3, quoted in full because it is the whole reason this batch is a
derivation and a question rather than a build:

> **Stage 10's own scope is not defined by any document.** The stage map names it *"Knowledge sufficiency ·
> stage 10 · does the dossier meet the sufficiency bar for this instrument/session?"* and `docs/15` §6's L-E
> says sufficiency *"stays a string until stage 10 defines the meter"*. No document defines the meter, the
> bar, or the vocabulary of what it is sufficient *for*. So stage 10 opens with a derivation and a question
> of its own, recorded now rather than invented later — which is F-18's gap 4 and two of the nine
> `DOSSIER_VIEW_GAPS` D-051 deferred to it by name, and one more (`disposition with reason code`) whose
> remedy §10.4 notes is now reachable but not built.

So the scope is four named things and no others:

| # | In scope | Where it is named |
|---|---|---|
| 1 | The **knowledge-sufficiency meter** (F-18's gap 4) | `DOSSIER_VIEW_GAPS` #7, `deferred_by: "stage 10"`; `docs/15` §6 L-E |
| 2 | **Contradictions** — detect and verdict halves | `DOSSIER_VIEW_GAPS` #1, deferred by D-051 to stage 10 by name |
| 3 | **Beliefs with confidence band** | `DOSSIER_VIEW_GAPS` #8, deferred by D-051 to stage 10 by name |
| 4 | **Disposition with reason code** | `DOSSIER_VIEW_GAPS` #9; remedy reachable per `docs/16` §10.4, not built |

Everything else the dossier view cannot serve — publication time (#3, unscheduled since 8.4 did not fill it),
freshness re-evaluation (#5), quant result with run id (#6) — stays out of this batch and is not touched here.

---

## 2. What was measured, not assumed

Every block below is a live capture from `_cap10.py` run against the built tree on this branch, transcribed
verbatim. A transcript that is written by hand is a transcript that can be improved, so none of this is.

### 2.1 The sufficiency contract Stage 8.3 built — and the one word it declares

`open_dossier`'s sufficiency parameters and the refusals around them (`intelligence/dossier.py`):

```
open_dossier(*, …, sufficiency: str = 'INSUFFICIENT', sufficiency_basis: str = '',
             sufficiency_target: str = '', …)
constants: INSUFFICIENT  sufficiency_basis  sufficiency_target
```

What the writer accepts and refuses (capture, block A):

```
default (nothing stated)           -> ACCEPTED, stored sufficiency='INSUFFICIENT'
INSUFFICIENT explicit              -> ACCEPTED, stored sufficiency='INSUFFICIENT'
a judgement WITH basis + target    -> ACCEPTED, stored sufficiency='SUFFICIENT'
a judgement with basis only        -> REFUSED: sufficiency='SUFFICIENT' claims a judgement, so it needs both …
a judgement with target only       -> REFUSED: sufficiency='SUFFICIENT' claims a judgement, so it needs both …
a NUMERIC sufficiency              -> REFUSED: sufficiency must be a judgement, not a number; got '0.85'. docs/12 §1.3's law (A-02+A-08 …
a numeric wearing a word           -> ACCEPTED, stored sufficiency='85%'
```

Two facts fall out of this, and the second is the one the derivation turns on:

1. **The writer declares exactly one value.** A grep over `tests/` and `src/` for `sufficiency="…"` finds
   **two occurrences, both `'INSUFFICIENT'`** — the default, which the refusal message says *"needs neither
   [basis nor target], because it claims nothing."* There is no `SUFFICIENCY_SUFFICIENT` constant beside
   `SUFFICIENCY_INSUFFICIENT`. The word `'SUFFICIENT'` in the capture above is **this batch's probe**, not a
   value the tree declares; any non-numeric string is accepted as "a judgement" provided it carries a basis
   and a target.
2. **A number wearing a word slips through.** `_is_numeric` is `float(text)` in a try/except, so `'0.85'`
   is refused but `'85%'` raises `ValueError`, returns `False`, and is **accepted** — even though
   `_is_numeric`'s own docstring claims it catches *"a number wearing a judgement's name."* It catches a
   number wearing a *numeral*; it cannot catch a number wearing a *word*, because there is no closed
   vocabulary to check the word against. This is not a bug to fix in isolation; it is the measurement that
   says **an open string cannot be a meter** (§4).

### 2.2 The one reader, and the vocabulary the repository declares

`dossier.sufficiency` is read in exactly **one** place in `src/`: `app.py:647`, inside `_dossier_view`, which
lifts it through `sufficiency_of()` and serves it. **Nothing computes it.** Capture (block B):

```
sufficiency_of(row) keys: ['sufficiency', 'sufficiency_basis', 'sufficiency_target']
the two qualifier keys are pinned as constants: 'sufficiency_basis', 'sufficiency_target'
the default judgement: 'INSUFFICIENT'
DOSSIER_VOCABULARIES['sufficiency']['values'] = None   <- none declared anywhere
read sites in src/: app.py:647 (the dossier route) is the ONLY reader; nothing computes it
```

`DOSSIER_VOCABULARIES` is the route's own self-description, served beside the gaps. For `stance` it lists
seven declared verbs and names the writer that enforces them. For `sufficiency` it lists **`values: None`**
with the source note *"none declared anywhere … the meter stage 10 defines."* The route already says, out
loud, that this batch is where the vocabulary comes from.

### 2.3 What a sufficiency basis could be computed FROM today

The dossier view already serves the raw material a basis would cite (capture, block C — a dossier with five
evidence rows, one recorded contradiction):

```
evidence rows on the dossier: 5
data_status distribution: {'LIVE': 3, 'STALE': 1, 'DELAYED': 1}
recorded `contradicts` links: 1  (the linking half 8.5 built)
checksums verify per row: served by the view as evidence_checksums_verify
```

`DataStatus` is a declared enum of five: **LIVE, DELAYED, STALE, UNAVAILABLE, FAULT**. `_dossier_view`
computes `checksum_ok` per row — the comment there notes it is *"the first place in the system where an
evidence row's integrity is actually checked instead of merely recorded"* — and derives `contradicted_by`
by a scan **scoped to one dossier**. So a basis *could* honestly read: how many rows, their freshness
distribution, whether their checksums verify, and whether any recorded contradiction touches them.

### 2.4 What does NOT exist for a basis to read

The same capture names the absences, each tied to the gap that records it:

```
quant result with run id: NONE computed in src/ (gap #6)
contradiction DETECTION (two rows that disagree, never linked): NONE (gap #1 residue)
contradiction VERDICT (which side is wrong): NONE — A-02/A-08 forbids confidence deciding it
freshness re-evaluated against the current clock: NONE — data_status is frozen at write (gap #5)
research depth Tier 0–4: NO column, and no tier defined anywhere (gap #4)
```

The verdict line is a law, not an omission: `_dossier_view`'s own comment is that *"neither says which side
is wrong, and nothing here computes a winner: docs/12 §1.3's law (A-02+A-08) is that no gate can be
satisfied by a confidence value, so a higher confidence beside a contradiction is a fact about the row and
not a verdict on it."* Whatever the meter becomes, it cannot resolve a contradiction by comparing
confidences. That constrains the derivation before the owner rules.

### 2.5 The two gaps D-051 deferred to stage 10 by name

**#1 — contradictions highlighted and linked.** The **linking** half landed in Stage 8.5: `evidence_ref.contradicts`
exists (migration `0005_memory_beliefs`), is served both directions (`contradicts` stored, `contradicted_by`
derived), and the gap text was re-aimed then to say so. The **detect** half (two rows that disagree but were
never linked) and the **verdict** half (which side is wrong) are not built, and the verdict half is forbidden
by A-02+A-08 from using confidence. So #1 is partly served and partly barred by law — not wholly open.

**#8 — beliefs with confidence band, validity interval and change conditions.** This gap's text was **stale**
when this batch measured it, and re-aiming it is §5 below. The short version: Stage 8.5 landed the interval
and the change conditions, Stage 8.8 landed the **band** (`confidence_low` + `confidence_high`, migration
`0009_memory_confidence_band`, D-057 ruling 2), and D-064 **closed F-24** on that band. All three columns
exist. What remains is that there is **no `memory_item` route** — a belief and its band are recordable
(audited `memory.recorded`) and not readable over HTTP. Capture (block D) confirms the columns are live:

```
memory_item columns: [... 'confidence', ... 'confidence_low', 'confidence_high']
confidence_low present? True   confidence_high present? True
-> the band F-24 named EXISTS (migration 0009, Stage 8.8); F-24 is CLOSED (D-064).
```

### 2.6 Gap #9 — disposition with reason code

`docs/16` §10.4 records that the **cause** is unchanged — *"the disposition is served as stance, but dossier
has no reason-code column. Reason codes live on `DecisionRecord`, and a dossier is not a decision"* — but the
**remedy is now reachable**: Stage 9's `record_thesis` writes reason codes onto a `DecisionRecord`, so a
dossier view *could* join to a decision. §10.4 is explicit that this *"is not built, not wired and not
claimed."* This batch does not build it; it records that the join is reachable and leaves it to the build
batch the ruling authorises.

---

## 3. The derivation: the meter's SHAPE is grounded; its VOCABULARY is not

The point of a derivation is to separate what the documents already force from what they leave open, so the
question in §6 asks only about the open part and invents nothing.

### 3.1 What the shape must be (forced by law and by the built writer)

Four things are already true and a stage-10 meter that contradicted any of them would be re-opening a ruling:

1. **It is not a number, and not a confidence threshold.** A-02+A-08 (`docs/12` §1.3) forbid a gate being
   satisfied by a confidence value; `open_dossier` refuses a numeric sufficiency outright; and the refusal
   text points forward — *"the meter stage 10 defines will read this string, not the other way round."* The
   meter reads the judgement; the judgement is not derived from a confidence.
2. **It is a judgement carried with a basis and a target.** Stage 8.3 enforces `sufficiency_basis` (what it
   rests on) and `sufficiency_target` (what it is sufficient **for**) as pinned payload keys for any value
   that claims a judgement. `docs/15` §6 L-E asks for *"a string that says what it is sufficient for"*;
   `docs/10` §3.1's context rail asks for a *"meter with stated basis and what it is sufficient for."* The
   shape is already the shape the rail wants.
3. **Its default is INSUFFICIENT, and that default claims nothing.** The schema default and the writer's
   *"needs neither, because it claims nothing"* agree. A dossier that has not stated a judgement is
   insufficient by default, not unknown.
4. **It is read by V1 at Stage 11, and any FAIL ends the candidate.** `docs/10` §3.2: V1 is *"evidence & data
   sufficiency,"* the gate definitions **finalise at Stage 11**, any FAIL ends the candidate with a reason
   code, and **confidence never overrides a failed stage**. The meter is an input to V1, not a substitute
   for it.

### 3.2 The line between stage 10 and stage 11

Two documents pull in different directions and the derivation has to reconcile them rather than pick one:

- `docs/15` §6 L-E: sufficiency *"stays a string **until stage 10 defines the meter**."* → the **meter** is
  stage 10's.
- `docs/10` §3.2: the V1/V2/V3 gate *"definitions **finalise at Stage 11**."* → the **bar** is stage 11's.

These are not in conflict once the two words are separated. The **meter** is the instrument — the vocabulary
of judgements, and the contract that a judgement carries a basis and a target. The **bar** is the setting —
*which* judgement, on *which* basis, passes V1 *for this instrument/session*. Stage 10 defines the
instrument; Stage 11 sets it. Defining the vocabulary now does not pre-empt the gate, because the gate is
the threshold applied to the vocabulary, and `docs/10` §3.2 keeps that threshold for Stage 11. This is why
§6 asks about the vocabulary and explicitly does **not** ask what passes V1.

---

## 4. What no document defines — the vocabulary gap

Three things are referenced by the documents and defined by none of them. Each is measured, not asserted.

**The sufficiency values.** `DOSSIER_VOCABULARIES["sufficiency"]["values"]` is `None`, sourced *"none
declared anywhere."* The tree names one value (`INSUFFICIENT`) and treats every other non-numeric string as
"a judgement" needing a basis and a target. There is no declared set of judgement words. The `'85%'` capture
(§2.1) is the consequence: with no closed vocabulary, the only thing the writer can refuse is a bare numeral,
so a number wearing a word is accepted as a judgement. **A meter whose vocabulary is open is not a meter** —
it is a free-text field with two required qualifiers. Closing the vocabulary is what makes it a meter, and
closing it is what refuses `'85%'` for the right reason (not a number, but *not a declared judgement*).

**The Tier 0–4 research-depth ladder.** `docs/03` §7 names *"research depth Tier 0–4"*; `docs/10` §3.1's rail
asks for a *"tier legend"*; `docs/02`:420 says *"quarantine source; abstain (Tier 4)."* A grep over `docs/`
finds **four references and zero definitions** — no line anywhere assigns a meaning to Tier 0, 1, 2, 3 or 4.
The only concrete use (`docs/02`:420) is **inconsistent** with the others: it treats "abstain" as Tier 4,
where `docs/03` §7 treats the tiers as *research depth*, a different axis. `DOSSIER_VIEW_GAPS` #4 records
this plainly: *"no column, and no tier is defined anywhere in the repository."* Defining the ladder now
would be inventing the one thing this batch is chartered not to invent.

**The bar.** What makes a dossier sufficient *for a candidate thesis on this instrument this session* is
nowhere stated, and `docs/10` §3.2 explicitly reserves it: the gate definitions finalise at Stage 11. The bar
is not stage 10's to set, and §6 does not ask for it.

---

## 5. The gap #8 re-aim — batch activity, not a finding

Measuring #8 (§2.5) found its served text, and the test that pins that text, asserting a state of the world
that Stage 8.8 ended. The text said the band *"is not servable anywhere"* and that *"the three new columns do
not deliver it,"* citing F-24 as *"recorded in docs/15 §12 rather than fixed"* — all of which was true when
D-051 deferred the gap and Stage 8.5 landed the interval, and all of which 8.8 made false when it landed the
band and D-064 closed F-24 on it.

8.8 missed this for a structural reason: it changed **no route**, and the gap text lives in a route
(`app.py`'s `DOSSIER_VIEW_GAPS`). 8.8 re-aimed four *guards* whose subject it landed, but the gap tuple was
not among them. The pinning test
(`test_the_gaps_a_ruling_moved_name_the_ruling_and_which_kind_it_was`) went further: it **asserted** the
stale reading — `"F-24" in beliefs["why_not_servable"]` with the message *"the band is the half the three new
columns do not deliver"* — so a **green test was contradicting shipped behaviour**. That is the trap this
repository names elsewhere ("a green test can lie about closed code"), and it is why the re-aim is recorded
here rather than left to pass.

Both were re-aimed to what is still true, in the same style 8.8 used and the publication-time and
contradiction gaps used before it — **re-aimed, not deleted**:

- The gap text now says all three columns exist (8.5 the interval and conditions, 8.8 the band), that F-24 is
  **CLOSED** (D-064), and that what remains unbatched is a **route** that would serve a memory item — keeping
  the substrings other assertions need (`memory.recorded`, `no memory_item route`, `has now landed`, `D-051`,
  `stage-10`).
- The test now asserts the closure language (`CLOSED`, `D-064`) and that the text does **not** still say
  `not servable anywhere`, so it cannot silently regress to the pre-8.8 reading; its docstring records the
  second change of kind.

This is recorded as **batch activity, not a finding**, for the same reason 8.8's four re-aims were: re-aiming
stale text whose subject has landed is what a batch does when it touches the artifact, not a defect with a
remedy to schedule. The facts it corrects are already ruled (D-057 r2 landed the band; D-064 closed F-24), so
no new finding is minted and **the next finding id stays F-48**. The whole stage-10.1 backend diff is this one
gap text and its one test — no meter, no vocabulary, no column, no route.

---

## 6. The question, posed and not decided

The derivation forces the shape (§3) and exposes the vocabulary gap (§4). What it cannot do is name the
judgement words or define the tier ladder, because neither is grounded anywhere and inventing either is the
overclaim this batch exists to avoid. So stage 10.1 asks, and the build awaits the ruling.

### Q1 — what closes the sufficiency judgement vocabulary?

Today the writer names exactly one value (`INSUFFICIENT`, which *"claims nothing"*) and accepts **any** other
non-numeric string as "a judgement" provided it carries a basis and a target — so the vocabulary is open, a
number wearing a word (`'85%'`) is accepted, and `DOSSIER_VOCABULARIES` declares `values: None`. L-E says
stage 10 defines the meter. What closes the vocabulary?

- **(a) A binary judgement — `INSUFFICIENT` plus one sufficient word the owner names — enforced by the
  writer, refusing every other string.** This is the minimal closure the tree already implies: it distinguishes
  *claims nothing* from *claims a judgement*, names the positive judgement (the owner supplies the word — this
  batch will not invent it), and refusing everything else closes the `'85%'` leak for the right reason. The
  **bar** (what passes V1) stays Stage 11's per §3.2. **Recommend (a)** — L-E puts the meter in stage 10, the
  `'85%'` capture proves an open string cannot be a meter, and the binary structure is already in the writer.
- **(b) A graded scale — the owner names N judgement levels** between insufficient and sufficient (e.g. a
  partial or provisional judgement). More expressive, but no document grounds a middle level, so every level
  beyond the two would be invented here.
- **(c) The Tier 0–4 research-depth ladder *as* the sufficiency values**, coupling Q1 to Q2 — sufficiency
  becomes a tier and the bar becomes "tier ≥ N." Conflates *how deep the research went* with *is it enough for
  the target*, and the ladder is undefined (§4).
- **(d) Fix only the contract now** (judgement + basis + target, closed against numeric) **and leave the
  value-set entirely to Stage 11.** Honours §3.2's deferral but reads L-E's *"until stage 10 defines the
  meter"* as defining nothing, and leaves the `'85%'` leak open until Stage 11.

> **Ruled — D-065, Q1 = (a).** The sufficiency vocabulary becomes a **closed binary judgement**: `INSUFFICIENT`
> (which claims nothing) plus **one** sufficient word, enforced by the writer, refusing every other string —
> which closes the `'85%'` leak for the right reason (not *is a number* but *is not a declared judgement*).
> The ruling settles the **shape**, exactly as D-057's ruling 2 settled the band's shape as two columns and
> left "what becomes of `confidence`" for 8.8 to ask. The one input it leaves open is the **positive word**
> itself, which option (a) said the owner names and this batch will not invent; §6.3 records it and recommends
> `SUFFICIENT`. The **bar** (what passes V1) stays Stage 11's per §3.2, untouched by this ruling. The build is
> stage 10.2, gated on the word.

### Q2 — what becomes of the Tier 0–4 research-depth ladder?

`docs/03` §7 and the `docs/10` §3.1 rail reference "Tier 0–4" and a "tier legend"; `docs/02`:420 uses "Tier 4"
inconsistently; **no document defines a single tier** (four references, zero definitions). `DOSSIER_VIEW_GAPS`
#4 records *"no column, and no tier is defined anywhere in the repository."*

- **(a) Defer to Stage 11**, where `docs/10` §3.2 finalises the gate definitions; stage 10 records the ladder
  as undefined and invents nothing, and the rail's "tier legend" waits with it. **Recommend (a)** — the ladder
  is defined nowhere, `docs/02` uses it inconsistently, and §3.2 already puts gate definitions at Stage 11, so
  defining tiers now would invent the one thing this batch is chartered not to invent.
- **(b) Define the tiers now** in stage 10 — the owner supplies or approves a meaning for each of Tier 0–4,
  and the rail's legend is built against them.
- **(c) Drop the ladder** — sufficiency is the judgement vocabulary alone (Q1(a)), and the rail's "tier
  legend" is re-aimed to legend the judgement vocabulary instead of a depth scale that was never defined.
- **(d) The ladder *is* the sufficiency scale** — same as Q1(c), decided from this side.

> **Ruled — D-065, Q2 = (a).** The Tier 0–4 research-depth ladder is **deferred to Stage 11**, where `docs/10`
> §3.2 finalises the gate definitions. Stage 10 records the ladder as undefined and invents nothing, and the
> rail's "tier legend" waits with it. One consequence for the gap list, recorded here and re-aimed by the build
> rather than by this ruling: `DOSSIER_VIEW_GAPS` #4 (`research depth Tier 0–4`) currently carries
> `deferred_by: None`, and Q2 (a) gives it a deferral — **Stage 11** — so stage 10.2 re-aims that text the way
> §5 re-aimed #8. This ruling record changes no `app.py`, on D-064's precedent that a ruling quotes what the
> build produces rather than pre-empting it.

**D-065 ruled Q1 = (a) and Q2 = (a)**, both at their marked recommendation. So stage 10.2 (the build) closes
the sufficiency vocabulary to **two declared words** and refuses everything else, leaves the **tier ladder**
and the **bar** to Stage 11, and the meter becomes a real instrument without a single invented value — once the
positive word Q1 (a) left open is supplied (§6.3).

### 6.3 What D-065 settles, and the one input it leaves open

**Settled.** The sufficiency vocabulary is a **closed binary judgement** (Q1 a) and the **Tier 0–4 ladder is
Stage 11's** (Q2 a). Together these discharge `DOSSIER_VIEW_GAPS` #7 (`knowledge-sufficiency meter`,
`deferred_by: stage 10`) into the stage 10.2 build, and re-defer #4 (`research depth Tier 0–4`) from `None` to
Stage 11. The meter's **shape** is now fully derived *and* ruled: a judgement string, not a number, carried
with a basis and a target, drawn from a closed two-word vocabulary, read by V1 at Stage 11.

**Left open — the positive word.** Q1 (a) is *"INSUFFICIENT plus one sufficient word the owner names,"* and the
ruling selected the shape without naming the word, so stage 10.2 cannot write the closed vocabulary until it is
supplied. This batch will not invent it. The recommendation, grounded rather than chosen:

> **`SUFFICIENT`** — the antonym of the one value the tree declares (`INSUFFICIENT`), the root of the column's
> own name (`dossier.sufficiency`), and the word `docs/15` §6 L-E and `docs/10` §3.1 already use throughout
> (*"what it is sufficient for"*). It is the minimal closure: the writer refuses every string that is neither
> `INSUFFICIENT` nor `SUFFICIENT`, which is what turns the free-text field into a meter and refuses `'85%'`
> because it is not a declared judgement. Confirm `SUFFICIENT`, or name another, and stage 10.2 builds.

**Not settled by D-065, and deliberately so:**

- **The bar.** What passes V1 for an instrument/session stays Stage 11's (`docs/10` §3.2); Q1 (a) closes the
  vocabulary, not the threshold applied to it.
- **The tier ladder's meaning.** Q2 (a) defers it; no tier is defined here.
- **Gaps #1 and #9.** Neither question touches them: #1's detect and verdict halves stay unbuilt (the verdict
  barred by A-02+A-08), and #9's reachable join stays unwired. They are not remedied by this ruling and need
  their own scope.
- **F-18's gap 4.** It is the meter (#7). D-065 rules its **shape**; F-18 stays `NARROWED`, not closed, until
  stage 10.2 builds the meter — a finding's status is the owner's to set on the delivered thing, not on the
  ruling that authorises it.
- **No finding minted.** D-065 answers an asked question and invents nothing, so **the next finding id stays
  F-48** — D-064's reasoning re-applied.

---

## 7. Limitations of this research

1. **Nothing is built.** No meter, no vocabulary, no column, no route, no migration. The backend diff is the
   gap #8 re-aim and its test (§5). `MIGRATIONS` stays at **9**; no checksum moves. *D-065 changes this: it
   authorises stage 10.2 to build, but the building is that batch's, not this one's.*
2. **Nothing is decided — superseded by D-065.** §6 posed two questions and recommended; the owner has now
   ruled both at the marked recommendation (Q1 a, Q2 a). The build batch (stage 10.2) is authorised by that
   ruling in **shape** and gated on the one input §6.3 names, on the same cadence 8.8 and stage 10 were
   scheduled under D-057 ruling 4.
3. **The positive judgement word is not named here.** Q1 (a) recommends a binary vocabulary but leaves the
   sufficient word to the owner, because the tree grounds only `INSUFFICIENT` and naming the other would be
   inventing a value. *D-065 selected the shape without supplying the word, so it stays open; §6.3 recommends
   `SUFFICIENT` on grounding (the antonym of the declared default, the root of the column name) and stage 10.2
   builds once it is confirmed.*
4. **The bar is not touched.** What passes V1 for an instrument/session is Stage 11's (`docs/10` §3.2) and
   §6 does not ask for it. *D-065 Q2 (a) reaffirms this by deferring the tier ladder to Stage 11 alongside it.*
5. **Gaps #1 and #9 are measured, not remedied.** #1's detect and verdict halves stay unbuilt (the verdict
   barred by A-02+A-08 from using confidence); #9's reachable join stays unbuilt and unwired (§2.6). Neither
   is closed by this batch, *and neither is touched by D-065 — they need their own scope.*
6. **The `'85%'` leak is recorded, not fixed.** It is evidence for Q1, and closing it is a consequence of the
   ruling, not an act of this research batch. `_is_numeric` is unchanged here. *D-065 Q1 (a) rules it closed in
   shape — a writer that refuses every string but two declared words refuses `'85%'` because it is neither — and
   stage 10.2 builds that refusal.*
