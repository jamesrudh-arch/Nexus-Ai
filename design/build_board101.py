"""Stage 10.1 board — knowledge sufficiency: the meter, the bar, and the vocabulary.

This is a research-and-measurement board, not a build board, because `docs/16` §12.3 is explicit that no
document defines the meter, the bar, or the vocabulary of what the dossier is sufficient **for**, and that
stage 10 therefore *opens with a derivation and a question of its own, recorded now rather than invented
later*. §2–§4 are the derivation; §6 is the question. Nothing here is decided and nothing is built — the
whole backend diff this batch carries is one gap text re-aimed to post-8.8 reality and the test that pinned
its stale reading (§5), which is batch activity of the kind 8.8 recorded, not a finding.

Every transcript here was captured from `backend/.venv/bin/python` runs against a database booted the way
the tests boot one (a single file holding both stores, so all nine migrations apply), or from `git diff`,
and embedded by the generator that built this file rather than typed into it: a transcript that is
transcribed is a transcript that can be improved. Captures: `backend/_cap10.py` (BLOCKS A–D) and the
working-tree `git diff` of the gap #8 re-aim.

Run:  cd backend && .venv/bin/python ../design/build_board101.py
"""

from __future__ import annotations

import html
import pathlib

from build_board71 import CSS as CSS71
from build_specimen import fonts_css

HERE = pathlib.Path(__file__).resolve().parent
CSS = CSS71 + """
.ba { border: 1px solid var(--color-border-subtle); border-radius: var(--radius-card);
  overflow: hidden; margin-top: 12px; }
.ba .hd { font-family: var(--font-family-mono); font-size: var(--font-size-caption);
  letter-spacing: .08em; padding: 6px 12px; background: var(--color-surface-elevated);
  color: var(--color-text-muted); border-bottom: 1px solid var(--color-border-subtle); }
.ba pre { margin: 0; padding: 10px 12px; font-family: var(--font-family-mono);
  font-size: var(--font-size-data); line-height: 1.65; white-space: pre-wrap;
  color: var(--color-text-secondary); font-variant-numeric: tabular-nums; }
.no { color: var(--color-feedback-negative-text); }
.ok { color: var(--color-feedback-positive-text); }
.warn { color: var(--color-feedback-caution-text, #b26a00); }
.card { background: var(--color-surface-panel); border: 1px solid var(--color-border-subtle);
        border-radius: var(--radius-card); padding: var(--space-panel); }
.card table { width: 100%; }
.rec { border-left: 3px solid var(--color-feedback-positive-text, #2e7d32); padding-left: 10px; }
"""


def rows(items: list[tuple[str, ...]]) -> str:
    return "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in items)


def table(head: list[str], body: list[tuple[str, ...]]) -> str:
    return (
        "<table><thead><tr>"
        + "".join(f"<th>{h}</th>" for h in head)
        + "</tr></thead><tbody>"
        + rows(body)
        + "</tbody></table>"
    )


def verbatim(title: str, body: str) -> str:
    return f'<div class="ba"><div class="hd">{title}</div><pre>{html.escape(body.strip())}</pre></div>'


# ---------------------------------------------------------------------------------------------
# Captures, embedded by the generator from backend/_cap10.py (BLOCKS A–D) and the working-tree diff.
# ---------------------------------------------------------------------------------------------
CAP_A = """\
BLOCK_A — what open_dossier accepts and refuses for `sufficiency` (Stage 8.3's contract)
  default (nothing stated)           -> ACCEPTED, stored sufficiency='INSUFFICIENT'
  INSUFFICIENT explicit              -> ACCEPTED, stored sufficiency='INSUFFICIENT'
  a judgement WITH basis + target    -> ACCEPTED, stored sufficiency='SUFFICIENT'
  a judgement with basis only        -> REFUSED: sufficiency='SUFFICIENT' claims a judgement, so it needs both sufficiency_basis (what it
  a judgement with target only       -> REFUSED: sufficiency='SUFFICIENT' claims a judgement, so it needs both sufficiency_basis (what it
  a NUMERIC sufficiency              -> REFUSED: sufficiency must be a judgement, not a number; got '0.85'. docs/12 §1.3's law (A-02+A-08
  a numeric wearing a word           -> ACCEPTED, stored sufficiency='85%'"""

CAP_B = """\
BLOCK_B — sufficiency_of() and the vocabulary the repository declares
  sufficiency_of(row) keys: ['sufficiency', 'sufficiency_basis', 'sufficiency_target']
    sufficiency        = 'SUFFICIENT'
    sufficiency_basis = '3 LIVE venue rows, checksums verify'
    sufficiency_target = 'whether this dossier supports a candidate thesis'…
  the two qualifier keys are pinned as constants: 'sufficiency_basis', 'sufficiency_target'
  the default judgement: 'INSUFFICIENT'
  DOSSIER_VOCABULARIES['sufficiency']['values'] = None  <- none declared anywhere
  read sites in src/: app.py:647 (the dossier route) is the ONLY reader; nothing computes it"""

CAP_C = """\
BLOCK_C — what a sufficiency basis could be computed FROM today (measured, not assumed)
  evidence rows on the dossier: 5
  data_status distribution: {'LIVE': 3, 'STALE': 1, 'DELAYED': 1}
  recorded `contradicts` links: 1  (the linking half 8.5 built)
  checksums verify per row: served by the view as evidence_checksums_verify
  -- what does NOT exist for a basis to read --
  quant result with run id: NONE computed in src/ (gap #6)
  contradiction DETECTION (two rows that disagree, never linked): NONE (gap #1 residue)
  contradiction VERDICT (which side is wrong): NONE — A-02/A-08 forbids confidence deciding it
  freshness re-evaluated against the current clock: NONE — data_status is frozen at write (gap #5)
  research depth Tier 0–4: NO column, and no tier defined anywhere (gap #4)"""

CAP_D = """\
BLOCK_D — gap #8 ('beliefs with confidence band') measured against the live schema
  memory_item columns: ['memory_id', 'kind', 'scope', 'subject', 'body', 'created_at', 'superseded_by',
                        'cited_by', 'confidence', 'payload', 'audit_ref', 'valid_from', 'valid_until',
                        'change_conditions', 'expires_at', 'confidence_low', 'confidence_high']
  confidence_low present? True   confidence_high present? True
  -> the band F-24 named EXISTS (migration 0009, Stage 8.8); F-24 is CLOSED (D-064).
  the only reader of sufficiency in src/ is app.py:647; there is no memory_item route at all,
  so a belief and its band are recordable (memory.recorded) and not readable over HTTP."""

CAP_GLOSS = """\
grep over tests/ and src/ for sufficiency="…" — the values the tree itself declares
      2 sufficiency='INSUFFICIENT'
  (zero occurrences of any other word: 'SUFFICIENT' in BLOCK_A/B is this batch's probe, not a declared
   value. There is no SUFFICIENCY_SUFFICIENT constant beside SUFFICIENCY_INSUFFICIENT.)"""

DIFF8 = """\
git diff — the whole stage-10.1 backend change: one gap text and the test that pinned its stale reading

backend/src/nexus/api/app.py  (DOSSIER_VIEW_GAPS #8, why_not_servable + deferred_by)
-  "two of the three now exist … The third is not servable anywhere: a 'confidence band' is an interval
-   on the confidence axis and memory_item.confidence is one NUMERIC(6,5) point, so the three new
-   columns do not deliver it … That is F-24, recorded in docs/15 §12 rather than fixed …"
+  "all three now exist … Stage 8.8 added the confidence band F-24 named — confidence_low and
+   confidence_high (migration 0009_memory_confidence_band, D-057's ruling 2) — so the band is no
+   longer the missing third it was when this gap was first recorded. … F-24 is CLOSED (D-064) on the
+   band; what remains unbatched is the route that would serve a memory item"

backend/tests/test_intelligence_routes.py  (the pinning test, re-aimed not deleted)
-  assert "F-24" in beliefs["why_not_servable"], (
-      "the band is the half the three new columns do not deliver — they are on the time axis — …")
+  assert "F-24" in beliefs["why_not_servable"], (
+      "the band was the half the three columns did not deliver, …")
+  assert "CLOSED" in beliefs["why_not_servable"] and "D-064" in beliefs["why_not_servable"], (…)
+  assert "not servable anywhere" not in beliefs["why_not_servable"], (…)

  2 files changed, 35 insertions(+), 17 deletions(-)   ·   no migration, no checksum moves"""

STAGE_MAP = """\
design/build_board52.py — P2, the only stage map in the repository (step 2 is this batch)

P2 = [
    ("Candidate thesis",     "intelligence dossier (stage 9) · evidence set + uncertainty · ABSTAIN is the default record"),
    ("Knowledge sufficiency","stage 10 · does the dossier meet the sufficiency bar for this instrument/session? planned"),
    ("Verification gates",   "stage 11 · three gates between thesis and execution (A-08) · planned"),
]
Steps 2–3 are drawn dashed until stages 10 and 11 deliver them, under docs/12 §1.3's A-02 (confidence
never a satisfied requirement) and A-08 (intelligence reaches execution only through the three gates)."""

SCOPE_AUTH = """\
docs/16 §12.3 — the scope authority, quoted in full because it is why this batch is a question

Stage 10's own scope is not defined by any document. The stage map names it "Knowledge sufficiency ·
stage 10 · does the dossier meet the sufficiency bar for this instrument/session?" and docs/15 §6's L-E
says sufficiency "stays a string until stage 10 defines the meter". No document defines the meter, the
bar, or the vocabulary of what it is sufficient for. So stage 10 opens with a derivation and a question
of its own, recorded now rather than invented later — which is F-18's gap 4 and two of the nine
DOSSIER_VIEW_GAPS D-051 deferred to it by name, and one more (disposition with reason code) whose
remedy §10.4 notes is now reachable but not built."""

LAW_LE = """\
docs/15 §6 L-E — the law this batch reads, and the line it draws between stage 10 and stage 11

L-E — dossier writer: create a dossier with stance=ABSTAIN and sufficiency carried with its basis and
its target as pinned payload keys. … Its sufficiency must stay a string until Stage 10 defines the
meter — but it must be a string that says what it is sufficient for.

docs/10 §3.2 (the consumer): V1 is "evidence & data sufficiency"; the gate definitions finalise at
Stage 11; any FAIL ends the candidate with a reason code; confidence never overrides a failed stage.

  -> the METER (the instrument: vocabulary + contract) is stage 10's;
     the BAR (the setting: what passes V1 for this instrument/session) is stage 11's."""

REFUSAL = """\
src/nexus/intelligence/dossier.py — the refusal that points forward to this batch

  raise ValueError(
      "sufficiency must be a judgement, not a number; got '0.85'. docs/12 §1.3's law (A-02+A-08) is "
      "that no gate can be satisfied by a confidence value … the meter stage 10 defines will read "
      "this string, not the other way round.")

  -> the meter reads the judgement; the judgement is never derived from a confidence."""

VOCAB = """\
src/nexus/api/app.py — DOSSIER_VOCABULARIES, the route's own self-description, served beside the gaps

  "sufficiency": {
      "values": None,
      "source": "none declared anywhere — the meter stage 10 defines will read this string …",
  }
  "stance": {"values": ["ACCEPT","REJECT","WAIT","REDUCE","EXIT","ESCALATE","ABSTAIN"],
             "enforced_by": "the writer …"}

  -> stance lists seven declared verbs and names what enforces them; sufficiency lists nothing."""

RULING = """\
D-065 — both questions ruled at their single marked recommendation

  Q1 = (a)  the sufficiency vocabulary becomes a CLOSED BINARY JUDGEMENT: INSUFFICIENT (which claims
            nothing) plus ONE sufficient word, the writer refusing every other string — which closes the
            measured '85%' leak for the right reason (not a declared judgement, rather than not a number).
            The ruling settles the SHAPE and leaves one input open — the positive word — exactly as D-057
            ruling 2 settled the band's shape and left "what becomes of confidence" for 8.8 to ask.
            docs/19 §6.3 recommends SUFFICIENT (antonym of the declared default, root of the column name);
            stage 10.2 builds once it is confirmed.

  Q2 = (a)  the Tier 0–4 research-depth ladder is DEFERRED TO STAGE 11, where docs/10 §3.2 finalises the
            gate definitions. Stage 10 records it undefined and invents nothing; the rail's tier legend waits.

  no code changed — git diff d1463ad HEAD -- backend/ is empty; a ruling record quotes what the build
  produces rather than pre-empting it (D-064's precedent). Gate re-ran on the unchanged tree:
  1,727 passed / 2 skipped / 0 failed · mypy strict 75 · ruff + format 110.

  consequences recorded, not applied: DOSSIER_VIEW_GAPS #7 (deferred_by: stage 10) is discharged into
  stage 10.2; #4 (deferred_by: None) is re-deferred to Stage 11. The bar stays Stage 11's; gaps #1 and #9
  are untouched; F-18 stays NARROWED (gap 4 ruled in shape, not built); no finding minted — F-48 stays next."""


# ---------------------------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------------------------
def scope_table() -> str:
    return table(
        ["#", "In scope for stage 10", "Where it is named", "What measurement found (§2)"],
        [
            ("1", "The <b>knowledge-sufficiency meter</b> (F-18's gap 4)",
             "<span class='mono'>DOSSIER_VIEW_GAPS</span> #7, <span class='mono'>deferred_by: \"stage 10\"</span>; "
             "<span class='mono'>docs/15</span> §6 L-E",
             "one declared value (<span class='mono'>INSUFFICIENT</span>), vocabulary open, "
             "<span class='mono'>values=None</span>"),
            ("2", "<b>Contradictions</b> — detect and verdict halves",
             "<span class='mono'>DOSSIER_VIEW_GAPS</span> #1, deferred by D-051 to stage 10 by name",
             "linking half served since 8.5; detect unbuilt; verdict <b class='no'>barred by A-02+A-08</b>"),
            ("3", "<b>Beliefs with confidence band</b>",
             "<span class='mono'>DOSSIER_VIEW_GAPS</span> #8, deferred by D-051 to stage 10 by name",
             "band exists (8.8), F-24 <b class='ok'>CLOSED</b> (D-064); no <span class='mono'>memory_item</span> route"),
            ("4", "<b>Disposition with reason code</b>",
             "<span class='mono'>DOSSIER_VIEW_GAPS</span> #9; remedy reachable per <span class='mono'>docs/16</span> §10.4",
             "cause unchanged (no reason-code column); join to <span class='mono'>DecisionRecord</span> reachable, unbuilt"),
        ],
    )


def shape_table() -> str:
    return table(
        ["The meter's shape — forced, not chosen", "Grounded in"],
        [
            ("Not a number, not a confidence threshold; the meter <b>reads</b> the judgement string",
             "A-02+A-08 (<span class='mono'>docs/12</span> §1.3); the <span class='mono'>dossier.py</span> refusal"),
            ("A judgement carried with a <b>basis</b> (what it rests on) and a <b>target</b> (what it is sufficient for)",
             "Stage 8.3's pinned keys; <span class='mono'>docs/15</span> §6 L-E; <span class='mono'>docs/10</span> §3.1 rail"),
            ("Default <span class='mono'>INSUFFICIENT</span>, which <b>claims nothing</b>",
             "schema default + the writer's <i>“needs neither, because it claims nothing”</i>"),
            ("Read by <b>V1</b> at Stage 11; any FAIL ends the candidate; confidence never overrides a gate",
             "<span class='mono'>docs/10</span> §3.2"),
        ],
    )


def vocab_gap_table() -> str:
    return table(
        ["Referenced by the documents", "Defined by them", "Consequence"],
        [
            ("Sufficiency <b>values</b> — <span class='mono'>docs/15</span> §6 L-E, the route's own "
             "<span class='mono'>values=None</span>",
             "<b class='no'>none</b> — one value declared (<span class='mono'>INSUFFICIENT</span>), every other "
             "non-numeric string accepted as “a judgement”",
             "<span class='mono'>'85%'</span> is <b class='no'>ACCEPTED</b>: an open string cannot refuse a number "
             "wearing a word, so it cannot be a meter"),
            ("<b>Tier 0–4</b> research depth — <span class='mono'>docs/03</span> §7, the "
             "<span class='mono'>docs/10</span> §3.1 “tier legend”",
             "<b class='no'>zero definitions</b> across four references; <span class='mono'>docs/02</span>:420 uses "
             "“Tier 4” inconsistently (abstain as a tier)",
             "defining the ladder now would invent the one thing this batch is chartered not to invent"),
            ("The <b>bar</b> — what makes a dossier sufficient for a candidate thesis this session",
             "<b class='warn'>reserved</b> — <span class='mono'>docs/10</span> §3.2 finalises gate definitions at Stage 11",
             "not stage 10's to set; §6 does <b>not</b> ask for it"),
        ],
    )


def q1_table() -> str:
    return table(
        ["Q1 — what closes the sufficiency judgement vocabulary?", "Grounding"],
        [
            ("<div class='rec'><b>(a) Binary — <span class='mono'>INSUFFICIENT</span> plus one sufficient word "
             "the owner names, enforced by the writer, refusing every other string.</b> <b class='ok'>Recommend.</b></div>",
             "the tree already splits <i>claims nothing</i> from <i>claims a judgement</i>; naming the positive word "
             "closes the <span class='mono'>'85%'</span> leak for the right reason; the bar stays Stage 11's"),
            ("(b) A graded scale — the owner names N levels between insufficient and sufficient",
             "more expressive, but no document grounds a middle level, so every level beyond two is invented here"),
            ("(c) The Tier 0–4 ladder <i>as</i> the sufficiency values (couples Q1 to Q2)",
             "conflates <i>how deep the research went</i> with <i>is it enough for the target</i>; the ladder is undefined"),
            ("(d) Fix only the contract now, leave the value-set entirely to Stage 11",
             "honours §3.2's deferral but reads L-E's “until stage 10 defines the meter” as defining nothing, and "
             "leaves the <span class='mono'>'85%'</span> leak open"),
        ],
    )


def q2_table() -> str:
    return table(
        ["Q2 — what becomes of the Tier 0–4 research-depth ladder?", "Grounding"],
        [
            ("<div class='rec'><b>(a) Defer to Stage 11, where <span class='mono'>docs/10</span> §3.2 finalises the "
             "gate definitions; stage 10 records the ladder undefined and invents nothing.</b> "
             "<b class='ok'>Recommend.</b></div>",
             "defined nowhere, used inconsistently in <span class='mono'>docs/02</span>, and §3.2 already puts gate "
             "definitions at Stage 11"),
            ("(b) Define the tiers now — the owner supplies or approves a meaning for each of Tier 0–4",
             "builds the rail's legend against real tiers, but the meanings come from the owner, not the documents"),
            ("(c) Drop the ladder — sufficiency is the judgement vocabulary alone; re-aim the rail's “tier legend” "
             "to legend the judgement vocabulary",
             "removes an undefined scale rather than inventing it; the rail still gets a legend"),
            ("(d) The ladder <i>is</i> the sufficiency scale — same as Q1(c), decided from this side",
             "one axis for depth and sufficiency; inherits Q1(c)'s conflation"),
        ],
    )


def limitation_table() -> str:
    return table(
        ["#", "Limitation of this research"],
        [
            ("1", "<b>Nothing is built.</b> No meter, vocabulary, column, route or migration. The backend diff is the "
                  "gap #8 re-aim and its test (§5). <span class='mono'>MIGRATIONS</span> stays at <b>9</b>; no checksum moves."),
            ("2", "<b>Nothing is decided — superseded by D-065.</b> §6 posed two questions and recommended; the owner has "
                  "ruled both at the marked recommendation (Q1 a, Q2 a). Stage 10.2 (the build) is authorised in <b>shape</b> "
                  "and gated on the one input §6.3 names."),
            ("3", "<b>The positive judgement word is not named here.</b> Q1 (a) recommends a binary vocabulary but leaves the "
                  "sufficient word to the owner — the tree grounds only <span class='mono'>INSUFFICIENT</span>. <i>D-065 selected "
                  "the shape without supplying the word, so it stays open; §6.3 recommends <span class='mono'>SUFFICIENT</span> "
                  "and stage 10.2 builds once it is confirmed.</i>"),
            ("4", "<b>The bar is not touched.</b> What passes V1 for an instrument/session is Stage 11's "
                  "(<span class='mono'>docs/10</span> §3.2); §6 does not ask for it."),
            ("5", "<b>Gaps #1 and #9 are measured, not remedied.</b> #1's detect and verdict halves stay unbuilt (verdict "
                  "barred by A-02+A-08); #9's reachable join stays unwired. Neither is closed."),
            ("6", "<b>The <span class='mono'>'85%'</span> leak is recorded, not fixed.</b> It is evidence for Q1; "
                  "<span class='mono'>_is_numeric</span> is unchanged here."),
        ],
    )


def main() -> pathlib.Path:
    parts: list[str] = []
    add = parts.append

    add("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>NEXUS &middot; Stage 10.1 &mdash; knowledge sufficiency: the meter, the bar, and the vocabulary</title>"
        f"<style>{fonts_css()}{CSS}</style></head><body><div class='page'>")

    add("<header class='page-head'><p class='eyebrow'>Stage 10 &middot; sub-deliverable 10.1 &middot; "
        "research and measurement &middot; <b class='ok'>ruled D-065 &mdash; Q1 (a), Q2 (a)</b></p>"
        "<h1>Knowledge sufficiency: the meter&rsquo;s shape is grounded, its vocabulary is not</h1>"
        "<p class='lede'><span class='mono'>docs/16</span> §12.3 is explicit that <i>no document defines the "
        "meter, the bar, or the vocabulary of what it is sufficient for</i>, and that stage 10 therefore "
        "<i>opens with a derivation and a question of its own, recorded now rather than invented later</i>. "
        "This board is that opening. §2 measures what exists, §3 derives the shape the documents already "
        "force, §4 names the three things they reference and none defines, and §6 asked &mdash; and "
        "<b class='ok'>D-065 ruled both questions at their marked recommendation</b>: Q1 (a), a closed binary "
        "judgement vocabulary, and Q2 (a), the undefined Tier 0&ndash;4 ladder deferred to Stage 11. "
        "<b>Nothing is built</b> &mdash; the ruling settles the meter&rsquo;s <i>shape</i> and leaves the build "
        "(stage 10.2) to apply it, gated on the one input Q1 (a) left open (the positive word, §6.3 recommends "
        "<span class='mono'>SUFFICIENT</span>). The one change this batch carries &mdash; gap #8&rsquo;s "
        "text re-aimed to the world Stage 8.8 made, and the green test that still asserted the old one "
        "(&sect;5) &mdash; is batch activity of the kind 8.8 recorded, not a finding, so <b>the next finding id "
        "stays F-48</b>.</p></header>")

    # ---- 1 ----
    add("<section><h2>1 &middot; What stage 10 is, and what opens it</h2>"
        + verbatim("design/build_board52.py · P2, the only stage map", STAGE_MAP)
        + verbatim("docs/16 §12.3 · the scope authority", SCOPE_AUTH)
        + "<div class='card'>" + scope_table() + "</div>"
        + "<p>Four named things and no others. Everything else the dossier view cannot serve &mdash; "
        "publication time (#3, unscheduled since 8.4 did not fill it), freshness re-evaluation (#5), quant "
        "result with run id (#6) &mdash; stays out of this batch and is not touched here. This is a "
        "research-and-measurement batch of the kind 8.1 and 9.1 were: it ends by <b>posing</b> §6&rsquo;s "
        "question, and the build awaits the ruling.</p></section>")

    # ---- 2 ----
    add("<section><h2>2 &middot; What was measured, not assumed</h2>"
        "<p>Every block below is a live capture from <span class='mono'>backend/_cap10.py</span> run against "
        "the built tree on this branch, embedded by the generator rather than typed in.</p>"
        "<h3>2.1 &middot; The sufficiency contract Stage 8.3 built &mdash; and the one word it declares</h3>"
        + verbatim("capture · BLOCK A", CAP_A)
        + verbatim("capture · the values the tree itself declares", CAP_GLOSS)
        + "<p>Two facts, and the second is the one the derivation turns on. <b>One:</b> the writer declares "
        "exactly one value &mdash; <span class='mono'>INSUFFICIENT</span>, the default that "
        "<i>&ldquo;claims nothing&rdquo;</i> &mdash; and accepts <b>any</b> other non-numeric string as "
        "&ldquo;a judgement&rdquo; provided it carries a basis and a target. <b>Two:</b> a number wearing a "
        "word slips through. <span class='mono'>_is_numeric</span> is <span class='mono'>float(text)</span> in "
        "a try/except, so <span class='mono'>'0.85'</span> is refused but <span class='mono'>'85%'</span> "
        "raises, returns <span class='mono'>False</span>, and is <b class='no'>accepted</b> &mdash; even though "
        "<span class='mono'>_is_numeric</span>&rsquo;s docstring claims it catches <i>&ldquo;a number wearing a "
        "judgement&rsquo;s name.&rdquo;</i> It catches a number wearing a <i>numeral</i>; it cannot catch one "
        "wearing a <i>word</i>, because there is no closed vocabulary to check the word against.</p>"
        "<h3>2.2 &middot; The one reader, and the vocabulary the route declares</h3>"
        + verbatim("capture · BLOCK B", CAP_B)
        + verbatim("src/nexus/api/app.py · DOSSIER_VOCABULARIES, served beside the gaps", VOCAB)
        + "<p><span class='mono'>dossier.sufficiency</span> is read in exactly one place in "
        "<span class='mono'>src/</span> &mdash; <span class='mono'>app.py:647</span>, inside "
        "<span class='mono'>_dossier_view</span> &mdash; and <b>nothing computes it</b>. The route already says "
        "out loud, in <span class='mono'>DOSSIER_VOCABULARIES</span>, that this batch is where the vocabulary "
        "comes from: <span class='mono'>stance</span> lists seven declared verbs and names what enforces them, "
        "while <span class='mono'>sufficiency</span> lists <span class='mono'>None</span>.</p>"
        "<h3>2.3 &middot; What a basis could read today, and what does not exist</h3>"
        + verbatim("capture · BLOCK C", CAP_C)
        + "<p>The view already serves the raw material a basis would cite &mdash; row count, the "
        "<span class='mono'>DataStatus</span> distribution (a declared enum of five: LIVE, DELAYED, STALE, "
        "UNAVAILABLE, FAULT), per-row <span class='mono'>checksum_ok</span> (the comment there notes it is the "
        "first place an evidence row&rsquo;s integrity is <i>checked</i> rather than merely recorded), and the "
        "contradiction links. The verdict line is a <b>law</b>, not an omission: <span class='mono'>_dossier_view</span> "
        "computes no winner because A-02+A-08 forbid a gate being satisfied by a confidence value. Whatever the "
        "meter becomes, it cannot resolve a contradiction by comparing confidences.</p>"
        "<h3>2.4 &middot; Gap #8 measured against the live schema</h3>"
        + verbatim("capture · BLOCK D", CAP_D)
        + "</section>")

    # ---- 3 ----
    add("<section><h2>3 &middot; The derivation: the shape is forced, the vocabulary is open</h2>"
        + verbatim("src/nexus/intelligence/dossier.py · the refusal that points forward", REFUSAL)
        + verbatim("docs/15 §6 L-E + docs/10 §3.2 · the line between stage 10 and stage 11", LAW_LE)
        + "<div class='card'>" + shape_table() + "</div>"
        + "<p>Two documents pull in different directions and the derivation reconciles them rather than picking "
        "one. L-E says sufficiency <i>&ldquo;stays a string until stage 10 defines the meter&rdquo;</i> &mdash; so "
        "the <b>meter</b> is stage 10&rsquo;s. <span class='mono'>docs/10</span> §3.2 says the V1/V2/V3 gate "
        "<i>&ldquo;definitions finalise at Stage 11&rdquo;</i> &mdash; so the <b>bar</b> is stage 11&rsquo;s. They "
        "are not in conflict once the words are separated: the meter is the <b>instrument</b> (the vocabulary of "
        "judgements, and the contract that a judgement carries a basis and a target); the bar is the "
        "<b>setting</b> (which judgement, on which basis, passes V1 for this instrument/session). Defining the "
        "vocabulary now does not pre-empt the gate, because the gate is the threshold applied to the vocabulary "
        "&mdash; which is why §6 asks about the vocabulary and explicitly does <b>not</b> ask what passes V1.</p>"
        "</section>")

    # ---- 4 ----
    add("<section><h2>4 &middot; What no document defines</h2>"
        "<p>Three things are referenced by the documents and defined by none of them. Each is measured above, "
        "not asserted.</p>"
        "<div class='card'>" + vocab_gap_table() + "</div>"
        + "<p>The first is the crux. <b>A meter whose vocabulary is open is not a meter</b> &mdash; it is a "
        "free-text field with two required qualifiers, and the <span class='mono'>'85%'</span> capture is the "
        "proof: with no closed set, the only thing the writer can refuse is a bare numeral. Closing the "
        "vocabulary is what makes it a meter, and what refuses <span class='mono'>'85%'</span> for the right "
        "reason &mdash; not <i>is a number</i>, but <i>is not a declared judgement</i>. The second cannot be "
        "closed here at all: Tier 0&ndash;4 has four references and zero definitions, and "
        "<span class='mono'>docs/02</span>:420 uses it inconsistently, so defining it would be inventing the one "
        "thing this batch exists to avoid. The third is not stage 10&rsquo;s to close.</p></section>")

    # ---- 5 ----
    add("<section><h2>5 &middot; The gap #8 re-aim &mdash; batch activity, not a finding</h2>"
        "<p>Measuring #8 (§2.4) found its served text, <b>and the test that pins that text</b>, asserting a state "
        "of the world Stage 8.8 ended. The text said the band <i>&ldquo;is not servable anywhere&rdquo;</i> and "
        "that <i>&ldquo;the three new columns do not deliver it,&rdquo;</i> citing F-24 as <i>&ldquo;recorded in "
        "docs/15 §12 rather than fixed&rdquo;</i> &mdash; all true when D-051 deferred the gap and 8.5 landed the "
        "interval, all false once 8.8 landed the band and D-064 closed F-24 on it.</p>"
        "<p>8.8 missed this for a structural reason: it changed <b>no route</b>, and the gap text lives in a route "
        "(<span class='mono'>app.py</span>&rsquo;s <span class='mono'>DOSSIER_VIEW_GAPS</span>). 8.8 re-aimed four "
        "<i>guards</i> whose subject it landed; the gap tuple was not among them. The pinning test went further "
        "&mdash; it <b>asserted</b> the stale reading, so a <b class='no'>green test was contradicting shipped "
        "behaviour</b>. That is the trap this repository names elsewhere (&ldquo;a green test can lie about closed "
        "code&rdquo;), and it is why the re-aim is recorded here rather than left to pass.</p>"
        + verbatim("git diff · the whole stage-10.1 backend change", DIFF8)
        + "<p>Both were re-aimed to what is still true, in the same style 8.8 used and the publication-time and "
        "contradiction gaps used before it &mdash; <b>re-aimed, not deleted</b>. The gap text now says all three "
        "columns exist, that F-24 is <b class='ok'>CLOSED</b> (D-064), and that what remains unbatched is a "
        "<b>route</b> that would serve a memory item &mdash; keeping the substrings other assertions need "
        "(<span class='mono'>memory.recorded</span>, <span class='mono'>no memory_item route</span>, "
        "<span class='mono'>has now landed</span>, <span class='mono'>D-051</span>, "
        "<span class='mono'>stage-10</span>). The test now asserts the closure language and that the text does "
        "<b>not</b> still say <span class='mono'>not servable anywhere</span>, so it cannot silently regress.</p>"
        "<p>This is recorded as <b>batch activity, not a finding</b>, for the same reason 8.8&rsquo;s four re-aims "
        "were: re-aiming stale text whose subject has landed is what a batch does when it touches the artifact, "
        "not a defect with a remedy to schedule. The facts it corrects are already ruled (D-057 r2 landed the "
        "band; D-064 closed F-24), so no new finding is minted and <b>the next finding id stays F-48</b>.</p>"
        "</section>")

    # ---- 6 ----
    add("<section><h2>6 &middot; The question, posed &mdash; and ruled <b class='ok'>D-065</b></h2>"
        "<p>The derivation forces the shape (§3) and exposes the vocabulary gap (§4). What it cannot do is name "
        "the judgement words or define the tier ladder, because neither is grounded anywhere and inventing either "
        "is the overclaim this batch exists to avoid. So stage 10.1 asked &mdash; and the owner ruled both parts "
        "at their single marked recommendation. The ruling is written beside each question rather than into it, "
        "the way <span class='mono'>docs/18</span> keeps a question&rsquo;s ruling under its recommendation.</p>"
        + verbatim("D-065 · the ruling, captured from docs/19 §6 and §6.3", RULING)
        + "<h3>Q1 &middot; what closes the sufficiency judgement vocabulary? &mdash; <b class='ok'>ruled (a)</b></h3>"
        "<div class='card'>" + q1_table() + "</div>"
        "<h3>Q2 &middot; what becomes of the Tier 0&ndash;4 research-depth ladder? &mdash; <b class='ok'>ruled (a)</b></h3>"
        "<div class='card'>" + q2_table() + "</div>"
        + "<p><b>D-065 ruled Q1&nbsp;=&nbsp;(a) and Q2&nbsp;=&nbsp;(a)</b>, both at the marked recommendation. So "
        "stage 10.2 (the build) closes the vocabulary to <b>two declared words</b> and refuses everything else, "
        "leaves the <b>tier ladder</b> and the <b>bar</b> to Stage 11, and the meter becomes a real instrument "
        "without a single invented value &mdash; <b>once the positive word Q1 (a) left open is supplied</b>. The "
        "ruling settles the <i>shape</i> and leaves that one input, exactly as D-057 ruling 2 settled the "
        "band&rsquo;s shape and left &ldquo;what becomes of <span class='mono'>confidence</span>&rdquo; for 8.8 to "
        "ask; <span class='mono'>docs/19</span> §6.3 recommends <span class='mono'>SUFFICIENT</span> &mdash; the "
        "antonym of the declared default and the root of the column&rsquo;s own name &mdash; and the build awaits "
        "its confirmation. The two questions were separable: Q1(c)/Q2(d) would have coupled them, but the ruled "
        "readings do not, so the ladder stays a depth axis Stage 11 may define and the vocabulary stays a "
        "judgement stage 10.2 closes.</p></section>")

    # ---- 7 ----
    add("<section><h2>7 &middot; Limitations of this research</h2>"
        "<div class='card'>" + limitation_table() + "</div></section>")

    add("<footer class='page-foot'><p>Stage 10.1 &middot; <b class='ok'>RESEARCH — RULED (D-065): Q1 (a) a closed "
        "binary judgement vocabulary, Q2 (a) the Tier 0&ndash;4 ladder deferred to Stage 11</b> &middot; the build "
        "(stage 10.2) is authorised in shape and gated on the positive word Q1 (a) left open, "
        "<span class='mono'>docs/19</span> §6.3 recommending <span class='mono'>SUFFICIENT</span> &middot; "
        "scope authority <span class='mono'>docs/16</span> §12.3 (D-057 ruling 4) &middot; "
        "the meter&rsquo;s <b>shape derived</b> from A-02+A-08, L-E and <span class='mono'>docs/10</span> §3.1&ndash;§3.2, "
        "its <b>vocabulary not invented</b> &middot; one value declared "
        "(<span class='mono'>INSUFFICIENT</span>), <span class='mono'>values=None</span>, and "
        "<span class='mono'>'85%'</span> accepted because the vocabulary is open &middot; Tier 0&ndash;4 referenced "
        "<b>four</b> times and defined <b>zero</b> &middot; <b>two questions posed</b> (Q1 the vocabulary, Q2 the "
        "ladder), each with a marked recommendation &middot; <b>nothing built, nothing decided</b> &middot; the "
        "whole backend diff is gap #8&rsquo;s text and its pinning test <b>re-aimed, not deleted</b> &mdash; a green "
        "test that contradicted shipped behaviour since 8.8 &middot; <b>no migration, no checksum moved</b>, "
        "<span class='mono'>MIGRATIONS</span> stays at <b>9</b> &middot; <b>no finding minted</b> &mdash; the next "
        "id stays <b>F-48</b> &middot; gate re-ran green on the two-file diff: <b>1,727 passed / 2 skipped</b>, "
        "mypy strict on <b>75</b>, ruff + format clean on <b>110</b>, the reflowed gap text SHA-identical to "
        "the pre-reflow string</p></footer>")

    add("</div></body></html>")

    out = HERE / "stage10-1-the-sufficiency-meter.html"
    out.write_text("".join(parts))
    return out


if __name__ == "__main__":
    path = main()
    print(f"wrote {path} ({path.stat().st_size // 1024} KB)")
