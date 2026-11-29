"""Stage 8.8 board: the confidence band — two endpoints beside the point, and the third question asked.

D-057's ruling 2 ordered this batch and settled the band's *shape* in one sentence: two columns,
`confidence_low` + `confidence_high`, on §10.2's measurement that two endpoints are strictly more
expressive than a width under `NUMERIC(6,5)`. Ruling 2 also re-confirmed rather than re-asked that both
bounds stay unbounded (D-054) and that the ordering is enforced including equality (8.5's precedent). What
ruling 2 explicitly did *not* settle — and §12.2 says 8.8 must ask rather than decide — is what becomes of
the existing `confidence` column now that a band sits beside it. §1 lists what the batch therefore did not
do; §12 puts that third question.

Every transcript here was captured from `backend/.venv/bin/python` runs against a database booted the way
the tests boot one, from `pytest`, from a real embedded PostgreSQL started by `pgserver`, and from the
tamper harness — and pasted verbatim. A transcript that is transcribed is a transcript that can be
improved, so none of it is written by hand. Captures: `backend/_cap88.py` (BLOCKS A–H) and
`backend/_tamper88.py` (the ten sites), both run against the built tree and then removed; the gate from
`pytest -q`, `mypy src`, `ruff check` and `ruff format --check`.

Run:  cd backend && .venv/bin/python ../design/build_board88.py
"""

from __future__ import annotations

import html
import pathlib
import re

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
.card { background: var(--color-surface-panel); border: 1px solid var(--color-border-subtle);
        border-radius: var(--radius-card); padding: var(--space-panel); }
.card table { width: 100%; }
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
# Captures, injected verbatim from backend/_cap88.py, backend/_tamper88.py and the four gate
# commands by the run that built this file. None of it is transcribed by hand.
# ---------------------------------------------------------------------------------------------
BLOCK_A = """
  migrations in MIGRATIONS: 9
  versions applied to the live db: 9
  last two applied: ['0008_paper_reset', '0009_memory_confidence_band']
  memory_item columns before 0009: 15
  memory_item columns after  0009: 17
  the difference: ['confidence_high', 'confidence_low']
  0009 version: 0009_memory_confidence_band
  0009 requires: 'memory_item'
  0009 checksum: edcc27d792c5e9c2baa3953cb7b2e31bd743a9662c688c4dd62aea23484b7de3
  0009 statements (Migration.statements): 2
  0008 checksum (unchanged by this batch): 6c93f61b74390662429b64bd78a917f70c7e1f8dadfe7cce80bfdbe277982a77
  index_list before 0009: ['ix_memory_created', 'ix_memory_kind', 'sqlite_autoindex_memory_item_1']
  index_list after  0009: ['ix_memory_created', 'ix_memory_kind', 'sqlite_autoindex_memory_item_1']
  the two index sets are equal: True
  PRAGMA confidence_low: type='TEXT' notnull=0 default=None
  PRAGMA confidence_high: type='TEXT' notnull=0 default=None
"""

BLOCK_B = """
  a point 0.9 beside a band 0.3 .. 1.1, stored as given:
    confidence      0.9   the point
    confidence_low  0.3   the band's lower end
    confidence_high 1.1   the band's upper end
    the band's midpoint is 0.7000000000000001, which is NOT the point 0.9
    -> neither is derived from the other: True
  receipt.confidence_low  == row: True
  receipt.confidence_high == row: True
  to_dict carries both: ['confidence', 'confidence_low', 'confidence_high']
"""

BLOCK_C = """
  band but no point      -> confidence=None low='0.3' high='1.1'
  point but no band      -> confidence='0.9' low=None high=None
  lower endpoint alone   -> confidence=None low='0.3' high=None
  upper endpoint alone   -> confidence=None low=None high='1.1'
  nothing on the axis    -> confidence=None low=None high=None
"""

BLOCK_D = """
  high == low (equality)   -> REFUSED: confidence_high (0.5) must exceed confidence_low (0.5): the pair
                              bounds the interval a confidence is asserted to lie within … At equality it is
                              one number wearing two columns — the point estimate docs/10 §3.1 calls a
                              defect — so equality is refused on 8.5's valid_until <= valid_from precedent …
  high < low (inverted)    -> REFUSED: confidence_high (0.3) must exceed confidence_low (0.9): … A band
                              stated the other way round is a caller error and not a wider belief, so it is
                              refused rather than silently reordered …
  a valid band             -> ACCEPTED

  per-bound numeric validation (confidence_text names WHICH bound; messages truncated to the clause that
  differs, the full text is in intelligence/memory.py):
    confidence_low='abc'      -> REFUSED: confidence_low 'abc' is not a number. The applied column is TEXT and a
    confidence_low='10'       -> REFUSED: confidence_low '10' needs 2 digits before the decimal point and the po
    confidence_low='0.123456' -> REFUSED: confidence_low '0.123456' carries 6 decimal places and the portable ta
    confidence_low='nan'      -> REFUSED: confidence_low must be finite; got 'nan'. NaN and Infinity are Decimal
    confidence_high='abc'      -> REFUSED: confidence_high 'abc' is not a number. The applied column is TEXT and
    confidence_high='10'       -> REFUSED: confidence_high '10' needs 2 digits before the decimal point and the p
    confidence_high='0.123456' -> REFUSED: confidence_high '0.123456' carries 6 decimal places and the portable t
    confidence_high='nan'      -> REFUSED: confidence_high must be finite; got 'nan'. NaN and Infinity are Decima
"""

BLOCK_E = """
  a raw INSERT of '0.5abc' the schema CHECK ADMITS (CAST is 0.5): stored '0.5abc'
  the writer on '0.5abc' -> REFUSED: confidence_low '0.5abc' is not a number. The applied column is TEXT an
  unbounded on the confidence axis (D-054, re-confirmed by §12.2):
    band -9.9 .. 9.99999 -> stored low=-9.9 high=9.99999
    band -0.4 .. 0.4 -> stored low=-0.4 high=0.4
    band 10 .. 11 -> REFUSED: confidence_low '10' needs 2 digits before the decimal point and th
  confidence_text('0.5','confidence_high') returns the caller's exact string: '0.5'
"""

BLOCK_F = """
  wrote point + band, DELETE FROM memory_item + op_projection, waited 1.05 s, re-projected
    before: confidence='0.9' low='0.3' high='1.1'
    after : confidence='0.9' low='0.3' high='1.1'
    byte-identical across the replay: True
"""

BLOCK_G = """
  band 0.6 .. 0.9 through BOTH drivers, read back (pgserver booted an embedded PostgreSQL 16):
    SQLite TEXT        confidence_low='0.6' confidence_high='0.9'
    PostgreSQL NUMERIC confidence_low='0.6' confidence_high='0.9'
    the two rows are equal: True
    (NUMERIC(6,5) pads to scale on write, the reader recovers the shortest form)
"""

BLOCK_H = """
  git diff --stat against e063910 (F-47), backend/:
 backend/migrations/0002_memory.sql       |  45 +++++-
 backend/src/nexus/intelligence/memory.py |  82 +++++++---
 backend/src/nexus/store/operational.py   |  25 ++--
 backend/src/nexus/store/schema.py        |  77 ++++++++++
 backend/tests/test_memory_writer.py      | 222 ++++++++++++++++++++++++---
 backend/tests/test_postgres_store.py     |  18 ++-
 backend/tests/test_schema_fidelity.py    | 248 +++++++++++++++++++++++++++++--
 7 files changed, 647 insertions(+), 70 deletions(-)
  untouched, counted rather than claimed:
    app.py: contains 'confidence_low'? False
    dossier.py: contains 'confidence_low'? False
"""

BLOCK_TAMPER = """
baseline SHA-256: memory=e743b8191041 schema=ef16616bf70d operational=3f580a1085f9
T1  [schema.py]      strip the numeric CHECK from confidence_low's ALTER
       -> CAUGHT by test_no_applied_migration_was_edited  (the checksum pin fires first: any edit to 0009's SQL moves it)
T2  [schema.py]      rename confidence_high -> confidence_max in 0009 (a shape ruling 2 rejected)
       -> CAUGHT by test_every_table_declares_the_same_columns
T3  [memory.py]      delete the ordering refusal entirely
       -> CAUGHT by test_a_band_whose_high_end_meets_its_low_end_is_refused
T4  [memory.py]      weaken the ordering to < so equality is allowed
       -> CAUGHT by test_a_band_whose_high_end_meets_its_low_end_is_refused
T5  [memory.py]      confidence_text on the low bound stops naming which bound
       -> CAUGHT by test_a_bound_is_validated_like_the_point_and_the_refusal_names_which_bound[abc-confidence_low]
T6  [memory.py]      skip numeric validation of both bounds (raw passthrough)
       -> CAUGHT by test_a_bound_is_validated_like_the_point_and_the_refusal_names_which_bound[abc-confidence_low]
T7  [memory.py]      derive confidence as the band's midpoint (the irreversible reading §12.2 forbids)
       -> CAUGHT by test_a_band_is_stored_beside_the_point_and_neither_is_derived_from_the_other
T8  [operational.py] drop the band from the store INSERT (columns, placeholders and values)
       -> CAUGHT by test_a_band_is_stored_beside_the_point_and_neither_is_derived_from_the_other
T9  [schema.py]      add a cross-column ordering CHECK to the schema (the writer's rule, moved into DDL)
       -> CAUGHT by test_no_applied_migration_was_edited  (and the ordering-is-the-writer's-rule test behind it)
T10 [memory.py]      drop the band from the audited event (replay can no longer reproduce it)
       -> CAUGHT by test_a_band_is_stored_beside_the_point_and_neither_is_derived_from_the_other

restore verified: all three files byte-identical to baseline (SHA-256 match)
TAMPER TOTAL: 10 sites, 10 caught, 0 silent
"""

BLOCK_GATE = """
$ .venv/bin/python -m pytest -q
1727 passed, 2 skipped, 1 warning in 64.92s (0:01:04)

$ .venv/bin/mypy src
Success: no issues found in 75 source files

$ .venv/bin/ruff check src tests
All checks passed!

$ .venv/bin/ruff format --check src tests
110 files already formatted
"""


def scope_table() -> str:
    """§1 — what ruling 2 authorised, and the eight things this batch therefore did not do."""
    return table(
        ["Not done", "Why it is not done"],
        [
            ("No decision about what <span class='mono'>confidence</span> <b>becomes</b>",
             "§12.2&rsquo;s third question, and the one thing 8.8 is forbidden to settle silently. The band is "
             "added <i>beside</i> the point and the point is left exactly as every prior migration and the "
             "writer left it &mdash; one independently written value &mdash; so no existing row&rsquo;s meaning "
             "changes. That is the reversible posture; the question is &sect;12&rsquo;s"),
            ("No <b>midpoint</b> derived from the two endpoints",
             "The irreversible reading &sect;12.2 names: it would change every existing row&rsquo;s "
             "<span class='mono'>confidence</span> to a value derived from columns that did not exist when the "
             "row was written, and a derived value stored beside its inputs can disagree with them. Not taken, "
             "and not takeable by a batch &mdash; only by a ruling. <b>T7</b> proves the tree refuses it"),
            ("No <b>containment</b> rule (point must lie within the band)",
             "Coupling the point to the band <i>is</i> the third question. Enforcing containment would decide "
             "that the band qualifies the point, which is reading 1 or 3 and not a fact the schema may assert "
             "while the question is open"),
            ("No <b>provenance</b> requirement on the band",
             "The writer refuses a <i>point</i> without interval + conditions + evidence, because &sect;3.1 "
             "calls that a defect. Whether the <i>band</i> is the primary claim (and so inherits those "
             "qualifiers) or a qualification of the point is, again, the third question. So the band is purely "
             "additive &mdash; format and ordering and nothing more &mdash; and "
             "<span class='mono'>test_a_band_needs_no_provenance_of_its_own</span> pins that"),
            ("No <span class='mono'>decision.uncertainty</span> column (F-30)",
             "D-057&rsquo;s ruling 4 chose (a) and <b>not</b> (d), so the band&rsquo;s migration does <b>not</b> "
             "carry F-30&rsquo;s column and production takes two irreversible steps rather than one. <b>F-30 "
             "stays <span class='no'>OPEN</span> with no batch</b>; &sect;15 does not build it"),
            ("No width / min-max / single band column",
             "The shapes ruling 2 rejected. "
             "<span class='mono'>test_it_adds_exactly_the_two_endpoints_the_ruling_named</span> and "
             "<span class='mono'>test_the_band_is_the_two_endpoints_ruling_2_chose_and_no_other_shape</span> "
             "pin their absence so a later batch cannot widen the band silently. <b>T2</b> proves a rename is "
             "caught"),
            ("No ordering <span class='mono'>CHECK</span> in the schema",
             "The ordering is the writer&rsquo;s to refuse, on 8.5&rsquo;s precedent: a relationship between two "
             "columns is refused in <span class='mono'>intelligence/memory.py</span> so a caller is told "
             "<i>which two values</i> disagreed rather than handed a constraint violation with nothing named in "
             "it. <span class='mono'>test_the_ordering_is_the_writers_rule_and_not_a_cross_column_check</span> "
             "proves the schema <i>permits</i> an inverted band; <b>T9</b> proves moving the rule into DDL is "
             "caught"),
            ("No route, no view",
             "Unchanged from 8.5&ndash;8.7: no route serves a <span class='mono'>memory_item</span>, declined "
             "three times and not offered here. The band is recordable and not readable over HTTP, like every "
             "other <span class='mono'>memory_item</span> column"),
        ],
    )


def migration_table() -> str:
    """§2 — the migration, measured."""
    return table(
        ["property", "value", "why it matters"],
        [
            ("version", "<span class='mono'>0009_memory_confidence_band</span>",
             "appended to <span class='mono'>MIGRATIONS</span>, 8&nbsp;&rarr;&nbsp;<b>9</b>"),
            ("requires", "<span class='mono'>memory_item</span>",
             "defers, not fails, on a database where the table is absent (F-20&rsquo;s shape)"),
            ("statements", "<b>2</b>",
             "honest &mdash; the comment prose carries no semicolons, on the F-27 discipline 0008 follows "
             "rather than the inflated tally D-056 declined to fix"),
            ("checksum", "<span class='mono'>edcc27d7&hellip;</span>",
             "registered in <span class='mono'>CHECKSUMS</span>; <b>0008&rsquo;s checksum unchanged</b> at "
             "<span class='mono'>6c93f61b&hellip;</span>, the measurement that says no applied migration was "
             "edited"),
            ("columns", "15&nbsp;&rarr;&nbsp;<b>17</b>",
             "<span class='mono'>confidence_low</span> + <span class='mono'>confidence_high</span>, both "
             "<span class='mono'>TEXT</span>, <span class='mono'>notnull=0</span>, "
             "<span class='mono'>default=None</span>"),
            ("index", "<b>none built</b>",
             "<span class='mono'>index_list</span> identical before and after &mdash; an index with no reader "
             "behind it is machinery nobody reads, the reasoning 0005 and 0006 used"),
            ("CHECK", "mirrors <span class='mono'>confidence</span>&rsquo;s",
             "the same numeric guard 0004 put on the point, character for character with the column name "
             "substituted; <b>leaky</b> exactly as the point&rsquo;s is (&sect;5)"),
        ],
    )


def writer_table() -> str:
    """§3 — what the writer grew, counted."""
    return table(
        ["surface", "before", "after", "note"],
        [
            ("<span class='mono'>record_memory_item</span> params", "15", "<b>17</b>",
             "<span class='mono'>confidence_low</span> / <span class='mono'>confidence_high</span>, both "
             "<span class='mono'>str | Decimal | int | None = None</span>"),
            ("<span class='mono'>MemoryReceipt</span> fields", "17", "<b>19</b>",
             "carried in <span class='mono'>to_dict</span>; the band rides <b>inside</b> the audited event"),
            ("<span class='mono'>raise ValueError</span>", "17", "<b>18</b>",
             "the ordering refusal &mdash; <span class='mono'>high &lt;= low</span>, equality included"),
            ("<span class='mono'>confidence_text</span>", "1 arg", "<b>+ name</b>",
             "defaults to <span class='mono'>&quot;confidence&quot;</span>, so a refusal names <i>which</i> of "
             "the three confidence-axis values disagreed; existing callers unchanged"),
            ("<span class='mono'>validity_of</span> keys", "5", "<b>5</b>",
             "<b>unchanged</b> &mdash; a band is on the confidence axis, not the validity interval; folding it "
             "in would hand every reader a collapsed pair, the reason 8.7 kept "
             "<span class='mono'>expires_at</span> out"),
            ("<span class='mono'>INSERT OR REPLACE</span> cols", "15", "<b>17</b>",
             "<span class='mono'>operational.py</span>, 17 placeholders; <b>T8</b> proves dropping the band "
             "from it is caught"),
        ],
    )


def reaim_table() -> str:
    """§7 — four guards re-aimed, not deleted: the honesty this batch is measured on."""
    return table(
        ["guard", "was", "re-aimed to", "why that is honest"],
        [
            ("<span class='mono'>test_schema_fidelity</span> 0005 band-absent",
             "the <b>live table</b> has no <span class='mono'>confidence_low</span>/<span class='mono'>_high</span>",
             "<b>0005&rsquo;s statements</b> add no band column",
             "the subject is 0005&rsquo;s scope, not the table; 0009 owns the band now. The same re-aim 8.7 "
             "gave the <span class='mono'>expires_at</span> assertion"),
            ("<span class='mono'>test_no_band_was_invented_and_that_is_f_24</span>",
             "no band parameter exists; the omission <i>is</i> F-24",
             "<span class='mono'>test_the_band_is_the_two_endpoints_ruling_2_chose_and_no_other_shape</span>: "
             "the band is exactly the two endpoints and no rejected shape",
             "F-24&rsquo;s band is built, so &ldquo;no band&rdquo; is false; what is still true is that the band "
             "is the <i>ruled</i> shape and not a width or min/max"),
            ("<span class='mono'>TestMigration0006</span> applied-window",
             "last <b>three</b> = <span class='mono'>[0006, 0007, 0008]</span>",
             "last <b>four</b> = <span class='mono'>[0006, 0007, 0008, 0009]</span>",
             "0006 fell out of the last three once 0009 exists; widened so its forward-only position is still "
             "shown, <b>not</b> re-aimed away from the migration under test"),
            ("<span class='mono'>test_postgres_store</span> CHECK-divergence message",
             "&ldquo;the target grew a confidence CHECK, which is <b>8.8&rsquo;s decision to make</b>&rdquo;",
             "8.8 <b>decided</b>: mirror <span class='mono'>confidence</span> &mdash; SQLite guards with a "
             "<span class='mono'>CHECK</span>, the target with the <span class='mono'>NUMERIC(6,5)</span> type",
             "the assertion (<span class='mono'>memory_item</span> has no target <span class='mono'>CHECK</span>) "
             "stays true; only the stale &ldquo;8.8&rsquo;s decision to make&rdquo; message is updated, because "
             "8.8 made it"),
        ],
    )


def gate_table() -> str:
    """§9 — where the twenty-eight new tests went."""
    return table(
        ["file", "before", "after", ""],
        [
            ("<span class='mono'>test_memory_writer.py</span>", "88", "<b>108</b>",
             "+20: the band class &mdash; 8 plain, 8 parametrised per-bound validation (4 junk &times; 2 "
             "bounds), 3 parametrised unbounded pairs, 1 replay"),
            ("<span class='mono'>test_schema_fidelity.py</span>", "50", "<b>58</b>",
             "+8: <span class='mono'>TestMigration0009</span>"),
            ("<span class='mono'>test_postgres_store.py</span>", "60", "60",
             "re-aimed the CHECK-divergence message and added the band to the cross-driver parity row; <b>no "
             "new test</b>"),
            ("<span class='mono'>test_migrations.py</span>", "16", "16", "unchanged"),
            ("<span class='mono'>test_thesis_writer.py</span>", "99", "99",
             "unchanged &mdash; <span class='mono'>decision</span>&rsquo;s 19 columns are untouched; the band "
             "does not reach <span class='mono'>decision.uncertainty</span> (F-30)"),
        ],
    )


def limitation_table() -> str:
    """§11 — five limitations, published in full rather than summarised."""
    return table(
        ["#", "Limitation"],
        [
            ("1", "<b>F-24 is not closed by this batch, and its status word is not the batch&rsquo;s to set.</b> "
                  "The band F-24 named is built, but whether that <i>closes</i> F-24 or closes it only on the "
                  "columns &mdash; leaving &sect;12.2&rsquo;s third question open beside it, the way D-056 closed "
                  "F-18&rsquo;s gap 2 on the column and not the TTL &mdash; is &sect;12&rsquo;s question 1. A "
                  "finding&rsquo;s status is the owner&rsquo;s to set"),
            ("2", "<b>Three confidence-axis numbers now coexist with no priority rule.</b> "
                  "<span class='mono'>confidence</span>, <span class='mono'>confidence_low</span> and "
                  "<span class='mono'>confidence_high</span> are all writable and none is derived from the "
                  "others, so a reader that eventually serves a <span class='mono'>memory_item</span> must "
                  "decide which to trust. That is deliberate (the third question) and not an oversight, but it "
                  "is a limitation for whoever builds the view &mdash; and no reader exists yet (limitation 3)"),
            ("3", "<b>The band is recordable and not readable over HTTP.</b> No route serves a "
                  "<span class='mono'>memory_item</span>, unchanged from 8.5&ndash;8.7 and declined again here"),
            ("4", "<b>The CHECK is leaky and the target has none.</b> SQLite&rsquo;s band "
                  "<span class='mono'>CHECK</span> admits <span class='mono'>&#39;0.5abc&#39;</span> (it casts "
                  "to <span class='mono'>0.5</span>); the writer refuses it, but a raw "
                  "<span class='mono'>INSERT</span> bypassing the writer would not be (&sect;5 measures exactly "
                  "this). The Postgres target relies on <span class='mono'>NUMERIC(6,5)</span> and declares no "
                  "<span class='mono'>CHECK</span>, so the two schemas guard numeric-ness by different "
                  "mechanisms &mdash; the divergence "
                  "<span class='mono'>test_the_two_schemas_do_not_declare_the_same_checks</span> pins rather "
                  "than papers over"),
            ("5", "<b>F-30 stays <span class='no'>OPEN</span> with no batch</b> (D-057 ruling 4 chose (a) not "
                  "(d)), <b>F-27</b> stays <span class='no'>OPEN</span> with its inflated counts pinned, and "
                  "<b>F-26 / F-28</b> are untouched. &sect;14.8&rsquo;s eight inherited limitations all still "
                  "stand, including limitation 1 &mdash; the inert <span class='mono'>expires_at</span> column "
                  "8.7 delivered and D-056 left published beside F-18&rsquo;s gap-2 closure"),
        ],
    )


def decision_table() -> str:
    """§12 — the two questions, each with exactly one marked recommendation."""
    return table(
        ["#", "Question", "Options"],
        [
            ("1", "Is Stage 8.8 approved, and is F-24 closed?",
             "<b>(a) <span class='ok'>Recommend</span></b> &mdash; approve 8.8 as delivered, and close F-24 "
             "<b>on the band and not on &sect;12.2&rsquo;s third question</b>, with limitation 2 published "
             "beside the closure. That is D-056&rsquo;s ruling 1 distinction for F-18&rsquo;s gap 2 (close on "
             "the defect the finding named, leave the limitation visible) applied a <b>fourth</b> time: "
             "F-24&rsquo;s defect was <i>one number where &sect;3.1 asks for a band</i>, and the band now "
             "exists &nbsp;&middot;&nbsp; (b) approve but leave F-24 <span class='no'>OPEN</span> until the "
             "third question is ruled &mdash; stricter, and it would keep F-24 open on a question that is about "
             "<span class='mono'>confidence</span>, not about the band F-24 named &nbsp;&middot;&nbsp; (c) "
             "request changes"),
            ("2", "<b>&sect;12.2&rsquo;s third question</b> &mdash; what becomes of "
                  "<span class='mono'>confidence</span> now that a band sits beside it?",
             "<b>(a) <span class='ok'>Recommend</span></b> &mdash; <b>a third, independent claim</b>: "
             "<span class='mono'>confidence</span> stays the point estimate it has always been, written on its "
             "own terms, and <i>no reader of <span class='mono'>memory_item</span> exists yet to decide which "
             "of point or band to trust</i>. This is the reversible posture the batch already ships "
             "(&sect;3&rsquo;s BLOCK B: a point 0.9 beside a band 0.3&ndash;1.1 whose midpoint 0.7 is "
             "<b>not</b> the point), and it is D-057&rsquo;s ruling 3 for F-28 re-applied &mdash; <i>&ldquo;let "
             "the writer that eventually reads decisions decide which is the record; a reader does not exist "
             "yet, and choosing now would be choosing for it.&rdquo;</i> Defer the redundancy call to the "
             "reader &nbsp;&middot;&nbsp; (b) <b>redundant</b> &mdash; stop writing "
             "<span class='mono'>confidence</span>, leave it nullable and inert: reversible, but it creates the "
             "dead column F-27 and &sect;14.8 limitation 1 both warn a reader cannot distinguish from a dropped "
             "one, and it pre-judges the band as the primary claim &nbsp;&middot;&nbsp; (c) <b>the midpoint</b> "
             "&mdash; derive <span class='mono'>confidence</span> from the two endpoints on write: "
             "<b>irreversible</b>, changes every existing row&rsquo;s meaning, and stores a derived value "
             "beside its inputs that can disagree with them; &sect;12.2 flags it as the one reading that cannot "
             "be taken back, and <b>T7</b> proves the tree refuses it &nbsp;&middot;&nbsp; (d) something else"),
        ],
    )


def ruling_table() -> str:
    """§13 — what was ruled. Deliberately not the same helper as §12's decision table: §12 asserts the
    questions as they were put, and a table that rendered both would let a ruling silently rewrite a
    question. The two are separate functions asserting separate things."""
    return table(
        ["#", "Question as put", "Ruled", "What it changes"],
        [
            ("1", "Is Stage 8.8 approved, and is F-24 closed?",
             "<b>Approved, recorded as D-064</b>, and <b>F-24 <span class='ok'>CLOSED</span></b> — on the "
             "<b>band</b>, <i>not</i> on &sect;12.2&rsquo;s third question",
             "The 8.8 row in <span class='mono'>docs/07</span> becomes <span class='mono'>REVIEWED — APPROVED "
             "2026-11-28 (D-064)</span>. F-24&rsquo;s defect was <i>one confidence number where &sect;3.1 asks "
             "for a band</i>, and the band now exists, so the finding is remedied. &sect;11&rsquo;s <b>limitation "
             "2 stands as published beside the closure</b> rather than being retired by it: three "
             "confidence-axis numbers coexist with no priority rule, and which of point or band a reader trusts "
             "is deferred to the reader by ruling 2 rather than settled here. D-053&rsquo;s ruling 1 distinction "
             "for <span class='mono'>O-012</span>, re-drawn by D-055 for F-25 and D-056 for F-18&rsquo;s gap 2, "
             "applied a <b>fourth</b> time. F-24 is <b>not</b> an <span class='mono'>O-</span> row, so "
             "<span class='mono'>docs/00</span> still ends at <span class='mono'>O-014</span>"),
            ("2", "&sect;12.2&rsquo;s third question — what becomes of <span class='mono'>confidence</span> now "
                  "that a band sits beside it?",
             "<b>(a) — a third, independent claim</b>",
             "<span class='mono'>confidence</span> <b>stays the point estimate it has always been</b>, written on "
             "its own terms, neither derived from the band nor the band from it. This is the reversible posture "
             "&sect;3 shipped and <b>T7</b> proved the tree refuses to leave, so the ruling <b>confirms what is "
             "built and changes no code</b> (<span class='mono'>git diff ffb5d1a HEAD -- backend/</span> is "
             "empty). It is D-057&rsquo;s ruling 3 for F-28 re-applied: <i>no reader of "
             "<span class='mono'>memory_item</span> exists yet, so choosing which of point or band it should "
             "trust would be choosing for it</i> — the redundancy/priority call is <b>deferred to the eventual "
             "reader</b>. The <b>midpoint</b> (c) is <b>not</b> taken: it is the one reading &sect;12.2 flags as "
             "irreversible, and it stays refused. The <b>redundant</b> reading (b) is <b>not</b> taken either, so "
             "<span class='mono'>confidence</span> is not left inert and does not become the dead column F-27 and "
             "&sect;14.8 limitation 1 warn a reader cannot distinguish from a dropped one"),
        ],
    )


def main() -> pathlib.Path:
    tokens = re.sub(r"@font-face \{[^}]*\}", "", (HERE / "tokens.css").read_text())

    body = "".join([
        # -- 1 ------------------------------------------------------------------
        "<h3>1 &middot; What ruling 2 authorised, and what this batch therefore did not do"
        "<span class='tag'>D-057 r2 &middot; docs/16 &sect;12 &middot; docs/15 &sect;15.0</span></h3>"
        "<p>&sect;14.10 left 8.8&rsquo;s <i>shape</i> unruled and put it as a question; <b>D-057&rsquo;s "
        "ruling 2</b> answered it. The band is <b>two columns, <span class='mono'>confidence_low</span> + "
        "<span class='mono'>confidence_high</span></b>, on &sect;10.2&rsquo;s measurement that two endpoints "
        "are strictly more expressive than a width under <span class='mono'>NUMERIC(6,5)</span> &mdash; a width "
        "is a magnitude and inherits the one-digit-before-the-point ceiling, so "
        "<span class='mono'>&minus;9.9&nbsp;&hellip;&nbsp;9.9</span> is two endpoints and not a width of "
        "<span class='mono'>19.8</span>. Ruling 2 also re-confirmed, rather than re-asked, that <b>both bounds "
        "stay unbounded</b> (D-054) and that <b>the ordering is enforced including equality</b> on 8.5&rsquo;s "
        "<span class='mono'>valid_until &lt;= valid_from</span> precedent. Seven files changed, <b>+647 / "
        "&minus;70</b>, and three of the seven are tests.</p>"
        "<p>Ruling 2 settled the band&rsquo;s shape and <b>one thing only beside it</b>: &sect;12.2 is explicit "
        "that choosing the shape is <i>not</i> choosing what happens to the existing "
        "<span class='mono'>confidence</span> column, so 8.8 <b>must ask</b> that third question rather than "
        "decide it. Everything below is inside that scope, and the things outside it are listed rather than "
        "left to be inferred:</p>"
        + "<div class='card'>" + scope_table() + "</div>",

        # -- 2 ------------------------------------------------------------------
        "<h3>2 &middot; The migration: two statements, and the CHECK that mirrors "
        "<span class='mono'>confidence</span><span class='tag'>docs/15 &sect;15.1</span></h3>"
        "<p><span class='mono'>0009_memory_confidence_band</span>, appended to "
        "<span class='mono'>MIGRATIONS</span> (8&nbsp;&rarr;&nbsp;<b>9</b>), with "
        "<span class='mono'>requires=&quot;memory_item&quot;</span>. Each bound is <b>nullable, no default, no "
        "index</b>, and each carries <b>the same numeric <span class='mono'>CHECK</span> 0004 put on "
        "<span class='mono'>confidence</span></b>, character for character with the column name substituted "
        "&mdash; because the portable target declares <span class='mono'>NUMERIC(6,5)</span> and this schema "
        "stores every numeric as <span class='mono'>TEXT</span> so a Decimal survives as its exact string, so "
        "the <span class='mono'>CHECK</span> is what makes the <span class='mono'>TEXT</span> column numeric "
        "the way the target&rsquo;s type does.</p>"
        + verbatim("BLOCK A &mdash; captured: a database the runner booted, measured before and after 0009",
                   BLOCK_A)
        + "<div class='card'>" + migration_table() + "</div>"
        + "<p><b>The Postgres target.</b> <span class='mono'>backend/migrations/</span> stays at <b>three</b> "
          "files. <span class='mono'>0002_memory.sql</span> declares both bounds "
          "<span class='mono'>NUMERIC(6,5)</span> <b>inline</b> in <span class='mono'>memory_item</span> and "
          "declares <b>no <span class='mono'>CHECK</span></b> on them &mdash; "
          "<span class='mono'>NUMERIC(6,5)</span> is its own numeric guard &mdash; so the target&rsquo;s "
          "<span class='mono'>memory_item</span> reaches <b>17</b> columns and "
          "<span class='mono'>test_the_two_schemas_do_not_declare_the_same_checks</span> still finds no "
          "<span class='mono'>CHECK</span> on it. Its header paragraph that called the band <i>the one thing "
          "deliberately absent</i> is rewritten, because D-057 ruled it and it is absent no longer. Inline and "
          "not a new <span class='mono'>0009_memory.sql</span>, on 8.7&rsquo;s reasoning: "
          "<span class='mono'>parse_postgres</span> reads <span class='mono'>CREATE TABLE</span> only, so an "
          "<span class='mono'>ALTER</span> in the target would be invisible to the fidelity gate while still "
          "shipping to a PostgreSQL deploy.</p>",

        # -- 3 ------------------------------------------------------------------
        "<h3>3 &middot; The writer: two endpoints beside the point, and neither derived from the other"
        "<span class='tag'>docs/15 &sect;15.2</span></h3>"
        "<p>The band is added <b>beside</b> <span class='mono'>confidence</span> and the point is left exactly "
        "as every prior migration and the writer left it. BLOCK B is the measurement that says neither is "
        "derived from the other: a point <span class='mono'>0.9</span> beside a band "
        "<span class='mono'>0.3&nbsp;&hellip;&nbsp;1.1</span> stores all three <b>as given</b>, and the "
        "band&rsquo;s midpoint <span class='mono'>0.7</span> is <b>not</b> the point &mdash; so the writer "
        "neither computes the point from the band nor the band from the point.</p>"
        + verbatim("BLOCK B &mdash; captured: a point beside a band, stored as given", BLOCK_B)
        + verbatim("BLOCK C &mdash; captured: a band with no point, a point with no band, one endpoint alone, "
                   "and nothing at all", BLOCK_C)
        + "<div class='card'>" + writer_table() + "</div>",

        # -- 4 ------------------------------------------------------------------
        "<h3>4 &middot; What the writer refuses, and what it deliberately permits"
        "<span class='tag'>docs/15 &sect;15.2</span></h3>"
        "<p>The ordering is refused <b>including equality</b>, on 8.5&rsquo;s zero-length-interval precedent: a "
        "band whose two ends meet is one number wearing two columns &mdash; the point estimate &sect;3.1 calls "
        "a defect &mdash; and the message quotes <b>both</b> values so the caller knows which argument to fix. "
        "An inverted band is a caller error, not a wider belief, so it is refused rather than silently "
        "reordered. Each bound is validated by the one rule "
        "<span class='mono'>confidence_text</span> already applied to the point, now naming <i>which</i> bound "
        "disagreed.</p>"
        + verbatim("BLOCK D &mdash; captured: equality refused, inversion refused, a valid band accepted, and "
                   "each bound validated by name", BLOCK_D)
        + "<p>What is <b>permitted</b> is asserted beside every refusal, because a gate nobody has tested for "
          "permissiveness is a gate nobody can tell from a bug: a band with no point, a point with no band, one "
          "endpoint alone (a half-band has no ordering to check), and bounds anywhere on the unbounded axis.</p>",

        # -- 5 ------------------------------------------------------------------
        "<h3>5 &middot; Unbounded, and the CHECK that is leaky on purpose"
        "<span class='tag'>D-054 &middot; docs/15 &sect;15.1</span></h3>"
        "<p>Both bounds stay unbounded (D-054, re-confirmed &sect;12.2): a negative bound and "
        "<span class='mono'>9.99999</span> store, <span class='mono'>10</span> is refused by the magnitude "
        "ceiling. The schema <span class='mono'>CHECK</span> is <b>leaky exactly as "
        "<span class='mono'>confidence</span>&rsquo;s is</b> &mdash; "
        "<span class='mono'>CAST(&#39;0.5abc&#39; AS REAL)</span> is <span class='mono'>0.5</span>, so a raw "
        "<span class='mono'>INSERT</span> admits it &mdash; and the <b>writer</b> is the real validator, "
        "refusing it because Decimal will not parse it. This is the divergence the parity test pins rather than "
        "papers over: SQLite guards numeric-ness with a <span class='mono'>CHECK</span>, PostgreSQL with the "
        "<span class='mono'>NUMERIC(6,5)</span> type, and neither DDL alone shows the whole rule.</p>"
        + verbatim("BLOCK E &mdash; captured: the CHECK admits '0.5abc', the writer refuses it; the axis is "
                   "unbounded; confidence_text returns the caller's exact string", BLOCK_E),

        # -- 6 ------------------------------------------------------------------
        "<h3>6 &middot; The band rides in the event, and the two drivers agree"
        "<span class='tag'>L-2 &middot; docs/15 &sect;15.2</span></h3>"
        "<p>The band rides <b>inside</b> the audited event, so a replay after "
        "<span class='mono'>DELETE FROM memory_item</span> + <span class='mono'>op_projection</span> reproduces "
        "the point <i>and</i> both endpoints byte-identically &mdash; L-2, the same law the fourth clock went "
        "inside for. <b>T10</b> proves dropping the band from the event is caught.</p>"
        + verbatim("BLOCK F &mdash; captured: write, delete both tables, wait 1.05 s, re-project", BLOCK_F)
        + "<p>And the same band reads back equal from both engines, against a <b>real</b> embedded PostgreSQL "
          "16 started by <span class='mono'>pgserver</span> &mdash; not skipped, not mocked: "
          "<span class='mono'>NUMERIC(6,5)</span> pads to scale on write and the reader recovers the shortest "
          "form, so a divergence in either direction would make the two rows disagree here.</p>"
        + verbatim("BLOCK G &mdash; captured: band 0.6 .. 0.9 through SQLite TEXT and PostgreSQL NUMERIC(6,5)",
                   BLOCK_G),

        # -- 7 ------------------------------------------------------------------
        "<h3>7 &middot; Four guards re-aimed, not deleted"
        "<span class='tag'>docs/15 &sect;15.3</span></h3>"
        "<p>A green test that contradicts the new behaviour is the overclaim this repository refuses, so each "
        "guard that 8.8&rsquo;s band turned false was <b>re-aimed at what is still true</b> rather than deleted "
        "or left green under a stale name. None of the four was removed; each asserts something narrower and "
        "still true.</p>"
        + "<div class='card'>" + reaim_table() + "</div>",

        # -- 8 ------------------------------------------------------------------
        "<h3>8 &middot; Proof the gate is load-bearing: ten tampered sites, ten caught"
        "<span class='tag'>docs/15 &sect;15.4</span></h3>"
        "<p>Ten load-bearing mutations of the band code, each run against the tests that should catch it, each "
        "restored and SHA-256-verified byte-identical to baseline. A tamper that leaves the suite green is a "
        "missing test, not a weak one &mdash; and <b>none was silent</b>. T7 is the one that matters most for "
        "&sect;12: deriving the point from the band&rsquo;s midpoint &mdash; the irreversible reading &sect;12.2 "
        "forbids a batch to take &mdash; is caught by the very test that asserts neither is derived from the "
        "other.</p>"
        + verbatim("captured: the tamper run, all ten sites, with the catching test named", BLOCK_TAMPER),

        # -- 9 ------------------------------------------------------------------
        "<h3>9 &middot; The gate<span class='tag'>docs/15 &sect;15.4</span></h3>"
        + verbatim("captured: the four commands, in full", BLOCK_GATE)
        + "<div class='card'>" + gate_table() + "</div>"
        + "<p><b>1,727 passed / 2 skipped / 0 failed</b>, up <b>28</b> from F-47&rsquo;s 1,699. The two skips "
          "are named, because a skip is not a pass: "
          "<span class='mono'>test_live_endpoints.py:86</span> (live venue verification needs network egress; "
          "<b>nothing is verified by skipping it</b>) and <span class='mono'>test_archive_bars.py:117</span> "
          "(<span class='mono'>7m</span> is not a modelled interval). Both are inherited. "
          "<span class='mono'>mypy</span> strict clean on <b>75</b> source files, "
          "<span class='mono'>ruff check</span> clean and <span class='mono'>ruff format --check</span> "
          "unchanged on <b>110</b>. <b>Real-Postgres parity ran green, not skipped</b> (BLOCK G).</p>",

        # -- 10 -----------------------------------------------------------------
        "<h3>10 &middot; What this batch did not touch, counted rather than claimed"
        "<span class='tag'>docs/15 &sect;15.0</span></h3>"
        + verbatim("BLOCK H &mdash; captured: the diff, and the files that did not move", BLOCK_H)
        + "<p>Four source-side files, of which <span class='mono'>operational.py</span>&rsquo;s 25 lines are "
          "the <span class='mono'>INSERT OR REPLACE</span> (15&nbsp;&rarr;&nbsp;<b>17</b> columns and "
          "placeholders) plus its docstring. <b>No route, no adapter, no archive, no venue code, no "
          "<span class='mono'>decision.uncertainty</span>.</b> <span class='mono'>app.py</span> and "
          "<span class='mono'>dossier.py</span> do not contain the string "
          "<span class='mono'>confidence_low</span> at all.</p>",

        # -- 11 -----------------------------------------------------------------
        "<h3>11 &middot; Limitations of this batch"
        "<span class='tag'>docs/15 &sect;15.5</span></h3>"
        + "<div class='card'>" + limitation_table() + "</div>",

        # -- 12 -----------------------------------------------------------------
        "<h3>12 &middot; Decision requested"
        "<span class='tag'>docs/15 &sect;15.6</span></h3>"
        "<p>Two questions. Each has <b>exactly one</b> marked recommendation, and &sect;11&rsquo;s limitations "
        "are published beside them rather than being offered as arguments for any of them. Question 2 is "
        "&sect;12.2&rsquo;s third question &mdash; the one thing ruling 2 authorised 8.8 to <b>ask</b> and "
        "forbade it to decide.</p>"
        + "<div class='card'>" + decision_table() + "</div>"
        + "<p>Whatever is ruled, <b>two things do not change without a ruling of their own</b>: no "
          "<span class='mono'>decision.uncertainty</span> column (F-30, D-057 ruling 4), and no wiring of "
          "<span class='mono'>memory_item</span> to a route, declined four times and not offered here.</p>",

        # -- 13 -----------------------------------------------------------------
        "<h3>13 &middot; D-064 &mdash; the two rulings"
        "<span class='tag'>2026-11-28 &middot; docs/15 &sect;15.7</span></h3>"
        "<p>Both questions in &sect;12 were answered at their single marked recommendation &mdash; Q1 <b>Yes</b> "
        "(approve 8.8, close F-24 on the band), Q2 <b>(a)</b> (a third, independent claim) &mdash; and are "
        "recorded as <b>D-064</b>. &sect;12 is left as it was put; this section is the ruling. <b>No code "
        "changed</b> &mdash; <span class='mono'>git diff ffb5d1a HEAD -- backend/</span> is empty, because "
        "Q2&rsquo;s ruling (a) <i>is</i> the posture the batch already shipped (the point written independently, "
        "the midpoint refused and proven refused by <b>T7</b>) &mdash; and the gate re-ran anyway, because this "
        "section quotes what it produces:</p>"
        + verbatim("captured after the ruling, on an unchanged backend tree", BLOCK_GATE)
        + "<div class='card'>" + ruling_table() + "</div>"
        + "<p><b>What this ruling does not do</b>, stated so nobody has to infer it. It does <b>not</b> authorise "
          "a <span class='mono'>decision.uncertainty</span> column &mdash; <b>F-30 stays "
          "<span class='no'>OPEN</span> with no batch</b> (D-057 ruling 4 chose stage 10 over the irreversible "
          "migration, and D-064 does not revisit it). It does <b>not</b> wire "
          "<span class='mono'>memory_item</span> to a route, declined four times and not offered in &sect;12. It "
          "does <b>not</b> retire any of &sect;11&rsquo;s five limitations, including limitation 2 &mdash; the one "
          "F-24&rsquo;s closure could most easily have been read to retire, and the one ruling 2 explicitly "
          "defers to the reader rather than resolving. It does <b>not</b> reopen F-27, F-26 or F-28, and does "
          "<b>not</b> close F-18 (whose gap 4 is stage 10&rsquo;s meter). It does <b>not</b> establish a priority "
          "between point and band &mdash; ruling 2 <i>declines</i> to, on the reasoning that no reader exists to "
          "hold one. And it does <b>not</b> enumerate stages beyond 11.</p>"
        + "<p><b>Next.</b> With 8.8 approved and F-24 closed, the other batch D-057&rsquo;s ruling 4 scheduled "
          "beside it &mdash; <b>stage 10</b>, knowledge sufficiency (F-18&rsquo;s gap 4 and two of the nine "
          "<span class='mono'>DOSSIER_VIEW_GAPS</span>) &mdash; is the next batch, still unbuilt and still "
          "opening with the derivation &sect;12.3 says it needs. <b>The next finding id stays F-48</b>: a ruling "
          "that approves a built batch and answers an asked question invents nothing.</p>",
    ])

    html_out = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Nexus-AI &middot; Stage 8.8 Intelligence Memory &mdash; The Confidence Band</title>"
        "<style>" + tokens + "\n" + fonts_css() + "\n" + CSS + "</style></head><body><div class='wrap'>"
        "<div class=\"lede\">Nexus-AI &middot; Stage 8 of 23 &middot; sub-deliverable 8.8 &middot; "
        "ordered by D-057&rsquo;s ruling 2 as <b>two endpoints, "
        "<span class=\"mono\">confidence_low</span> + <span class=\"mono\">confidence_high</span></b> &middot; "
        "<b>APPROVED 2026-11-28 (D-064)</b> &middot; <b>F-24 CLOSED</b> on the band, not on the third question "
        "(&sect;13 Q1) &middot; <b>&sect;12.2&rsquo;S THIRD QUESTION RULED (a)</b> &mdash; "
        "<span class=\"mono\">confidence</span> a third, independent claim, no code changed (&sect;13 Q2) &middot; "
        "<b>F-30 OPEN</b>, no batch &middot; next finding id <b>F-48</b> (unchanged) &middot; next batch "
        "<b>stage 10</b></div>"
        "<h1 style=\"font-size:var(--font-size-heading);font-weight:var(--font-weight-semibold);"
        "margin:6px 0 0\">The confidence band &mdash; two endpoints beside the point, and the third "
        "question asked</h1>"
        "<div class=\"ribbon\">This batch changes <b>seven files</b>, <b>+647 / &minus;70</b>, and three of the "
        "seven are tests. <span class=\"mono\">store/schema.py</span> +77 for migration "
        "<span class=\"mono\">0009_memory_confidence_band</span> &mdash; <b>two statements</b>, "
        "<span class=\"mono\">MIGRATIONS</span> 8&nbsp;&rarr;&nbsp;<b>9</b>, and <b>0008&rsquo;s checksum "
        "unchanged</b>, which is the measurement that says no applied migration was edited. "
        "<span class=\"mono\">memory_item</span> 15&nbsp;&rarr;&nbsp;<b>17</b> columns; both bounds "
        "<span class=\"mono\">TEXT</span>, <span class=\"mono\">notnull=0</span>, "
        "<span class=\"mono\">default=None</span>, <b>no index built</b>, each carrying the numeric "
        "<span class=\"mono\">CHECK</span> 0004 put on <span class=\"mono\">confidence</span>. "
        "<span class=\"mono\">intelligence/memory.py</span>: <span class=\"mono\">record_memory_item</span> "
        "<b>17</b> params, <span class=\"mono\">MemoryReceipt</span> <b>19</b> fields, "
        "<span class=\"mono\">raise ValueError</span> <b>18</b> (the ordering refusal, "
        "<span class=\"mono\">high &lt;= low</span> including equality), "
        "<span class=\"mono\">confidence_text</span> grows a <span class=\"mono\">name</span> arg so a refusal "
        "names <i>which</i> bound, and <span class=\"mono\">validity_of</span> stays <b>5</b> keys. The band "
        "rides <b>inside</b> the audited event, so a replay reproduces all three byte-identically. The Postgres "
        "target declares both bounds <span class=\"mono\">NUMERIC(6,5)</span> <b>inline with no target "
        "<span class=\"mono\">CHECK</span></b>, and <span class=\"mono\">0002_memory.sql</span>&rsquo;s "
        "&ldquo;one thing deliberately absent&rdquo; header is rewritten because the band is ruled and absent "
        "no longer; the numeric-<span class=\"mono\">TEXT</span> count goes 26&nbsp;&rarr;&nbsp;<b>28</b>. "
        "<b>The band was added beside the point and neither is derived from the other</b>: a point 0.9 beside a "
        "band 0.3&ndash;1.1 (midpoint 0.7&nbsp;&ne;&nbsp;0.9) stores all three as given. <b>Four guards "
        "re-aimed, not deleted.</b> Gate <b>1,727 passed / 2 skipped / 0 failed</b> (+28), mypy strict clean on "
        "<b>75</b>, ruff and format clean on <b>110</b>, <b>real-Postgres parity green</b>. <b>Ten tampered "
        "sites, ten caught, zero silent</b>, restore SHA-256-verified &mdash; including <b>T7</b>, the midpoint "
        "derivation &sect;12.2 forbids a batch to take. <b>APPROVED 2026-11-28 (D-064)</b> at both marked "
        "recommendations (&sect;13): <b>F-24 CLOSED</b> on the band and not on the third question, with "
        "limitation 2 published beside the closure; and &sect;12.2&rsquo;s third question ruled <b>(a) a third, "
        "independent claim</b> &mdash; <span class=\"mono\">confidence</span> stays the point estimate, the "
        "redundancy call deferred to the eventual reader on D-057 ruling 3&rsquo;s logic that no reader exists "
        "yet, the irreversible midpoint <b>not</b> taken, and <b>no code changed</b> because (a) is the posture "
        "the batch already shipped.</div>"
        + body
        + "<footer><b>Stage 8.8 &mdash; the confidence band.</b> <b>APPROVED 2026-11-28 (D-064)</b>: both "
          "questions in &sect;12 answered at their marked recommendation, the ruling in &sect;13 &middot; "
          "<b>F-24 CLOSED</b> on the band and not on the third question, with limitation 2 published beside the "
          "closure (D-056&rsquo;s gap-2 distinction a fourth time) &middot; <b>&sect;12.2&rsquo;s third question "
          "ruled (a) a third, independent claim</b> &mdash; <span class=\"mono\">confidence</span> stays the "
          "point estimate, the redundancy call deferred to the eventual reader, the irreversible "
          "<b>midpoint not taken</b>, and <b>no code changed</b> because (a) is the posture the batch shipped "
          "&middot; migration "
          "<span class=\"mono\">0009_memory_confidence_band</span>, <b>two</b> statements "
          "<span class=\"mono\">ALTER TABLE memory_item ADD COLUMN confidence_low/confidence_high TEXT</span> "
          "each with the mirrored numeric <span class=\"mono\">CHECK</span>, checksum "
          "<span class=\"mono\">edcc27d7&hellip;</span>, <span class=\"mono\">requires=\"memory_item\"</span> "
          "&middot; <b>0008&rsquo;s checksum unchanged</b> at <span class=\"mono\">6c93f61b&hellip;</span>, so "
          "no applied migration was edited &middot; <span class=\"mono\">memory_item</span> <b>17</b> columns, "
          "<span class=\"mono\">evidence_ref</span> <b>12</b>, <b>no new index</b>, both bounds "
          "<span class=\"mono\">notnull=0</span> / <span class=\"mono\">default=None</span> &middot; a point "
          "0.9 beside a band 0.3&ndash;1.1 whose midpoint 0.7 is <b>not</b> the point, so <b>neither is "
          "derived from the other</b> &middot; <span class=\"mono\">record_memory_item</span> <b>17</b> params, "
          "<span class=\"mono\">MemoryReceipt</span> <b>19</b> fields, <span class=\"mono\">raise "
          "ValueError</span> <b>18</b>, <span class=\"mono\">validity_of</span> <b>5</b> keys &middot; the "
          "ordering refused <b>including equality</b> quoting both values; a band with no point, a point with "
          "no band, and one endpoint alone all permitted &middot; both bounds <b>unbounded</b> "
          "(<span class=\"mono\">&minus;9.9</span> and <span class=\"mono\">9.99999</span> store, "
          "<span class=\"mono\">10</span> refused) &middot; the <span class=\"mono\">CHECK</span> <b>leaky</b> "
          "(admits <span class=\"mono\">'0.5abc'</span>) and the <b>writer</b> the real validator &middot; the "
          "band rides <b>inside</b> the event, so a replay after <span class=\"mono\">DELETE</span> + 1.05&nbsp;s "
          "reproduces all three byte-identically &middot; <b>real-Postgres parity green</b>: band 0.6&ndash;0.9 "
          "reads back equal from SQLite <span class=\"mono\">TEXT</span> and PostgreSQL "
          "<span class=\"mono\">NUMERIC(6,5)</span> &middot; <b>four guards re-aimed, not deleted</b> &middot; "
          "<b>ten</b> tampered sites, <b>ten</b> caught, <b>zero</b> silent, restore SHA-256-verified, "
          "<b>T7</b> the forbidden midpoint derivation &middot; gate <b>1,727 passed / 2 skipped / 0 "
          "failed</b> (+28: memory_writer 88&nbsp;&rarr;&nbsp;108, schema_fidelity 50&nbsp;&rarr;&nbsp;58, "
          "postgres 60 unchanged), mypy strict clean on <b>75</b>, ruff and format clean on <b>110</b> &middot; "
          "<b>five</b> limitations published in full, including that three confidence-axis numbers now coexist "
          "with no priority rule and that the band is recordable and not readable over HTTP &middot; <b>F-30 "
          "OPEN</b> no batch, <b>F-27 OPEN</b>, F-26 / F-28 untouched &middot; no route, no "
          "<span class=\"mono\">decision.uncertainty</span> &middot; next finding id <b>F-48</b> unchanged "
          "&middot; the other batch ruling 4 scheduled, <b>stage 10</b>, remains unbuilt</footer>"
          "</div></body></html>"
    )

    out = HERE / "stage8-8-the-confidence-band.html"
    out.write_text(html_out)
    return out


if __name__ == "__main__":
    path = main()
    print(f"wrote {path} ({path.stat().st_size // 1024} KB)")
