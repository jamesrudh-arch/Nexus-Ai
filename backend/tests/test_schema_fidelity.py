"""Schema fidelity: the applied SQLite schema against the portable PostgreSQL target (F-15, L-A).

`migrations/*.sql` is the PostgreSQL promotion target and `store/schema.py` is what actually runs. The
target's own header calls the second a "mirror" of the first, and before Stage 8.1 nothing checked that
claim: no test read the `.sql` files, and the runner applies `schema.MIGRATIONS`, so the target is
executed by neither the app nor the suite. It had drifted in both directions — an entire table
(`venue_instrument_mapping`) existed only in the target, and columns the app really writes
(`halt_event.cancel_working_orders`, `audit_ref` on six tables) existed only in the applied schema.

This module compares the two and fails on divergence. Three things about it are deliberate:

**The comparison is against the live post-migration schema, not the SQL text.** Parsing `schema.py`
statically also picks up migration 0004's staging tables (`dossier_0004`) and the superseded
pre-rebuild `dossier` definition, reporting divergences that do not exist once the migrations run.

**Legitimate translations are an explicit map, not a shrug.** SQLite has no `TIMESTAMPTZ`, `JSONB`,
`BOOLEAN` or `TEXT[]`, and this schema stores every numeric as `TEXT` so `Decimal` values survive
without becoming floats. Those are conventions with reasons, so they are written down where a reader
can argue with them — which is what makes the remaining differences readable as defects.

**Table-level constraints are matched as grammar, not as prefixes.** A first version of this diff
excluded lines starting with `"CHECK"` and so silently dropped the column named `checksum`, reporting a
divergence that did not exist. An audit that produces false positives gets its findings acted on, which
is worse than no audit; the keyword must be followed by a space or a paren, as SQL requires.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from nexus.audit.log import AuditLog, SqliteAuditStore
from nexus.store.migrations import MigrationRunner
from nexus.store.operational import SqliteOperationalStore
from nexus.store.schema import MIGRATIONS, SCHEMA_MIGRATIONS_DDL

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"

#: SQLite type affinity has no equivalent for several PostgreSQL types, and this schema makes two
#: further choices of its own. Each entry is a translation the two schemas are allowed to disagree
#: about; anything not listed here is a divergence and fails.
TYPE_TRANSLATIONS: dict[str, str] = {
    "TIMESTAMPTZ": "TEXT",  # SQLite has no timezone-aware type; the app writes ISO-8601 UTC strings
    "DATE": "TEXT",
    "JSONB": "TEXT",  # canonical JSON text; `dumps_canonical` is the writer
    "BOOLEAN": "INTEGER",  # SQLite stores booleans as 0/1
    "TEXT[]": "TEXT",  # arrays become JSON text; `_json_list` is the writer
    "BIGINT": "INTEGER",
    # Every numeric column in this schema is TEXT, not an oversight: SQLite's NUMERIC affinity stores a
    # REAL — a float — and the house rule is that Decimals travel as strings so no precision is lost.
    # 26 columns across 8 tables do this today, and 19 across 7 did before migration 0004 added
    # `venue_instrument_mapping`'s seven; the count is re-derived from both DDLs by the comparison in
    # this module rather than trusted from this comment, because three copies of "19 across 8" went
    # stale in exactly that way. `memory_item.confidence` is one of them and stays one.
    "NUMERIC": "TEXT",
}

#: Columns one side declares and the other legitimately does not, each with the reason. Same
#: discipline as ``EXEMPT_TABLES`` and ``TYPE_TRANSLATIONS``: a divergence written down where a
#: reader can argue with it, and pinned below so the list cannot grow silently.
EXEMPT_COLUMNS: dict[str, str] = {
    "row_order": (
        "PostgreSQL-only, added at F-31: the insertion-order surrogate a server needs because it has "
        "no rowid. ctid is a physical address that moves under VACUUM, and core.ids.new_id embeds a "
        "random uuid4, so the primary keys are not monotonic and cannot stand in. Seven queries in "
        "store/operational.py order by rowid: one is halt history, which boot recovery derives state "
        "from, and two are the paper blotter's, whose insertion order is what rebuild_from_fills "
        "replays an account from — so the ordering has to be faithful rather than merely "
        "deterministic. "
        "store/pg.py rewrites rowid to this column when the catalog declares it and refuses when it "
        "does not."
    ),
}

#: Tables one side has and the other legitimately does not, each with the reason.
EXEMPT_TABLES: dict[str, str] = {
    # Created by `SqliteAuditStore` from `audit/log.py`, not by a migration, because the audit store is
    # constructed before migrations run — migration 0003's `requires="audit_log"` depends on that order.
    # It is compared separately in `test_audit_log_agrees_with_its_own_mirror_claim`.
    "audit_log": "created by audit/log.py, not by a migration",
}

_CONSTRAINT_PREFIXES = (
    "CONSTRAINT ",
    "PRIMARY KEY",
    "FOREIGN KEY",
    "UNIQUE (",
    "UNIQUE(",
    "CHECK (",
    "CHECK(",
)


def _postgres_ddl() -> str:
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    assert files, f"no .sql files under {MIGRATIONS_DIR}"
    return "\n".join(path.read_text() for path in files)


def _column_lines(body: str) -> list[str]:
    """Column definitions only. Table-level constraints are matched as grammar, not as prefixes."""
    out = []
    for raw in body.splitlines():
        line = raw.split("--")[0].strip().rstrip(",")
        if not line:
            continue
        if any(line.upper().startswith(prefix) for prefix in _CONSTRAINT_PREFIXES):
            continue
        out.append(line)
    return out


def _declared_type(line: str) -> str:
    """The column's declared type, normalised: precision dropped, `GENERATED … IDENTITY` seen as BIGINT."""
    if "IDENTITY" in line.upper():
        return "BIGINT"
    parts = line.split()
    return parts[1].split("(")[0].upper() if len(parts) > 1 else ""


def _parse_columns(body: str) -> dict[str, dict[str, Any]]:
    cols: dict[str, dict[str, Any]] = {}
    for line in _column_lines(body):
        name = line.split()[0]
        fk = re.search(r"REFERENCES\s+(\w+)\s*\((\w+)\)", line, re.IGNORECASE)
        cols[name] = {
            "type": _declared_type(line),
            "notnull": "NOT NULL" in line.upper(),
            "fk": fk.group(1) if fk else None,
        }
    return cols


def parse_postgres(text: str) -> dict[str, dict[str, dict[str, Any]]]:
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for match in re.finditer(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);", text, re.S):
        out[match.group(1)] = _parse_columns(match.group(2))
    return out


def live_sqlite(tmp_path: Path) -> sqlite3.Connection:
    """Build the database the way the app does: audit store first, then bookkeeping, then migrations."""
    path = tmp_path / "nexus.db"
    audit = AuditLog(SqliteAuditStore(path))
    store = SqliteOperationalStore(path, audit=audit)
    assert store.migrations is not None
    assert store.migrations.skipped == (), [s.reason for s in store.migrations.skipped]
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA_MIGRATIONS_DDL)
    MigrationRunner(conn, audit=audit).run()
    return conn


def applied_statements(sql: str) -> list[str]:
    """The statements a migration actually applies, with its own comment prose stripped first.

    This is **not** what ``Migration.statements`` counts, and the difference is F-27. That property splits
    the SQL on ``";"`` and keeps every non-empty part, so a semicolon inside a ``--`` comment is counted as
    a statement: ``0004_memory_fidelity`` records **15** and applies **13**, and
    ``0003_audit_append_only`` records **4** for **two** triggers, because a trigger body is one statement
    with semicolons inside it. The number is bookkeeping — stored in ``schema_migrations`` and served by
    the API — so nothing misbehaves, but a reader who takes it as "how many statements ran" is wrong by two
    on 0004 and by two on 0003, and ``test_the_runner_records_what_it_applied`` pins the inflated values.

    Stripping the comment lines before splitting is the honest count for an ``ALTER``-shaped migration. It
    is still wrong for a trigger body, which is why this helper is used only where the migrations are
    ``ALTER``/``CREATE`` and the difference is stated rather than hidden.
    """
    code = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    return [part.strip() for part in code.split(";") if part.strip()]


def read_sqlite(conn: sqlite3.Connection) -> dict[str, dict[str, dict[str, Any]]]:
    out: dict[str, dict[str, dict[str, Any]]] = {}
    names = [
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    for name in names:
        cols: dict[str, dict[str, Any]] = {}
        for row in conn.execute(f"PRAGMA table_info({name})"):  # noqa: S608
            cols[str(row[1])] = {"type": str(row[2]).upper(), "notnull": bool(row[3]), "fk": None}
        for row in conn.execute(f"PRAGMA foreign_key_list({name})"):  # noqa: S608
            cols[str(row[3])]["fk"] = str(row[2])
        out[name] = cols
    return out


def _translated(pg_type: str) -> str:
    return TYPE_TRANSLATIONS.get(pg_type, pg_type)


class TestSchemaFidelity:
    """The two schemas must declare the same tables, columns, nullability and foreign keys."""

    def test_the_same_tables_are_declared(self, tmp_path: Path) -> None:
        pg = parse_postgres(_postgres_ddl())
        lt = read_sqlite(live_sqlite(tmp_path))
        for name in EXEMPT_TABLES:
            pg.pop(name, None)
            lt.pop(name, None)
        assert set(pg) - set(lt) == set(), (
            "tables declared in the PostgreSQL target but absent from the applied SQLite schema; "
            "`venue_instrument_mapping` was exactly this before migration 0004, which left the four "
            "venue mappings Stage 7.3 seeded nowhere to be projected"
        )
        assert set(lt) - set(pg) == set(), (
            "tables in the applied SQLite schema with no PostgreSQL counterpart, so a promotion would "
            "silently lose them; `halt_event.cancel_working_orders` and `audit_ref` on six tables were "
            "exactly this before the target was corrected"
        )

    def test_every_table_declares_the_same_columns(self, tmp_path: Path) -> None:
        pg = parse_postgres(_postgres_ddl())
        lt = read_sqlite(live_sqlite(tmp_path))
        problems: list[str] = []
        for name in sorted(set(pg) & set(lt) - set(EXEMPT_TABLES)):
            missing = sorted(set(pg[name]) - set(lt[name]) - set(EXEMPT_COLUMNS))
            extra = sorted(set(lt[name]) - set(pg[name]))
            if missing:
                problems.append(f"{name}: only in the target -> {missing}")
            if extra:
                problems.append(f"{name}: only in SQLite -> {extra}")
        assert problems == [], "\n".join(problems)

    def test_foreign_keys_agree(self, tmp_path: Path) -> None:
        """`dossier.instrument_id` was declared in the target and absent from SQLite, so the one link a
        dossier has to the instrument it is about could not be enforced even in principle."""
        pg = parse_postgres(_postgres_ddl())
        lt = read_sqlite(live_sqlite(tmp_path))
        problems: list[str] = []
        for name in sorted(set(pg) & set(lt) - set(EXEMPT_TABLES)):
            for col in sorted(set(pg[name]) & set(lt[name])):
                if pg[name][col]["fk"] != lt[name][col]["fk"]:
                    problems.append(
                        f"{name}.{col}: target references {pg[name][col]['fk']!r}, "
                        f"SQLite references {lt[name][col]['fk']!r}"
                    )
        assert problems == [], "\n".join(problems)

    def test_nullability_agrees(self, tmp_path: Path) -> None:
        pg = parse_postgres(_postgres_ddl())
        lt = read_sqlite(live_sqlite(tmp_path))
        problems: list[str] = []
        for name in sorted(set(pg) & set(lt) - set(EXEMPT_TABLES)):
            for col in sorted(set(pg[name]) & set(lt[name])):
                if pg[name][col]["notnull"] != lt[name][col]["notnull"]:
                    problems.append(
                        f"{name}.{col}: target NOT NULL={pg[name][col]['notnull']}, "
                        f"SQLite NOT NULL={lt[name][col]['notnull']}"
                    )
        assert problems == [], "\n".join(problems)

    def test_types_agree_once_the_declared_translations_are_applied(self, tmp_path: Path) -> None:
        pg = parse_postgres(_postgres_ddl())
        lt = read_sqlite(live_sqlite(tmp_path))
        problems: list[str] = []
        for name in sorted(set(pg) & set(lt) - set(EXEMPT_TABLES)):
            for col in sorted(set(pg[name]) & set(lt[name])):
                want = _translated(pg[name][col]["type"])
                got = lt[name][col]["type"]
                if want != got:
                    problems.append(
                        f"{name}.{col}: target {pg[name][col]['type']} -> expected {want}, SQLite has {got}"
                    )
        assert problems == [], (
            "a type disagreement that is not one of the documented translations:\n" + "\n".join(problems)
        )

    def test_every_exempt_column_is_declared_and_only_where_the_reason_says(self, tmp_path: Path) -> None:
        """An exemption that stops being needed is a lie about the schema, so it is checked both ways.

        ``row_order`` must exist in the target on exactly the six tables whose queries order by
        rowid, and must not have spread to any other table. A column exempted but absent would mean
        the reason no longer describes the schema; one present but unexempted would fail the test
        above. This is the same discipline as the type map's coverage test.
        """
        pg = parse_postgres(_postgres_ddl())
        lt = read_sqlite(live_sqlite(tmp_path))
        declared_in = sorted(name for name, cols in pg.items() if "row_order" in cols)
        assert declared_in == [
            "decision",
            "execution_result",
            "halt_event",
            "orders",
            # Stage 11.1's paper blotter: `paper_orders()` and `paper_fills()` return "the last N in
            # insertion order", and that ordering is what `rebuild_from_fills` replays an account
            # from, so a server with no rowid has to carry a faithful surrogate for it.
            "paper_fill",
            "paper_order",
        ], (
            f"row_order must sit on exactly the six tables store/operational.py orders by rowid, "
            f"found on {declared_in}"
        )
        for name in declared_in:
            assert "row_order" not in lt[name], f"{name} grew a row_order in SQLite, where rowid exists"
        for column, reason in EXEMPT_COLUMNS.items():
            assert reason.strip(), f"{column} is exempted without a written reason"
            assert any(column in cols for cols in pg.values()), (
                f"{column} is exempted but the target no longer declares it; remove the exemption"
            )

    def test_the_translation_map_covers_every_type_the_target_declares(self) -> None:
        """A type the target starts using must be added to the map on purpose, not absorbed silently."""
        pg = parse_postgres(_postgres_ddl())
        declared = {c["type"] for table in pg.values() for c in table.values()}
        known = set(TYPE_TRANSLATIONS) | {"TEXT", "INTEGER"}
        assert declared - known == set(), (
            f"the PostgreSQL target declares types this test has no rule for: {sorted(declared - known)}"
        )

    def test_audit_log_agrees_with_its_own_mirror_claim(self, tmp_path: Path) -> None:
        """`SqliteAuditStore` says its schema "mirrors the PostgreSQL migration so promotion is a copy,
        not a rewrite". That claim is checkable, so it is checked."""
        pg = parse_postgres(_postgres_ddl())["audit_log"]
        lt = read_sqlite(live_sqlite(tmp_path))["audit_log"]
        assert set(pg) == set(lt), (
            f"audit_log columns differ: target only {sorted(set(pg) - set(lt))}, "
            f"SQLite only {sorted(set(lt) - set(pg))}"
        )


class TestMigration0004:
    """What the rebuild actually does, including to rows that already exist."""

    def test_it_applies_after_0002_and_is_reported(self, tmp_path: Path) -> None:
        path = tmp_path / "nexus.db"
        audit = AuditLog(SqliteAuditStore(path))
        store = SqliteOperationalStore(path, audit=audit)
        report = store.migrations
        assert report is not None
        assert [item.version for item in report.applied] == [m.version for m in MIGRATIONS]
        assert "0004_memory_fidelity" in [item.version for item in report.applied]

    #: Every applied checksum, pinned. `MigrationRunner` refuses a migration whose checksum has moved,
    #: but only for a database that already applied it — a fresh checkout, a CI runner and a new host
    #: apply whatever the file says. This list is what makes "forward-only" checkable offline: adding to
    #: it is normal, changing a line already in it means history was edited.
    CHECKSUMS = {
        "0001_operational": "fcfd79161c830f40a94f474c8b67569bcdbf285eaa478f69ff9d9778a9cba528",
        "0002_memory": "5e7fafd0673e0a60711bc3c9429a7c9c9bfb2884dba48a645c56cc8957840d12",
        "0003_audit_append_only": "1e9ec5a5d9154d0af95f229aa05d4677045892eda2a39b890de2d929d40ee26b",
        "0004_memory_fidelity": "4c7368d407bb1f180a79bcce3044d8a6f97e9eb7b677cc40c35932a66ca22bb6",
        "0005_memory_beliefs": "4520e5b5e259eb4c868b70d1bfdc5ebdbac58f32d7083ea00cc4e980ac789c28",
        "0006_memory_expiry": "f54eecd2c3f6c2c633223a6c531d63be50bc4d1867f3815a2ce8b1821c43fedb",
        # Measured from the migration itself rather than retyped: `Migration.checksum` is sha256 of
        # its own SQL, so this line is what 0007 hashes to and any edit to that SQL moves it. Adding
        # the line is the normal case the comment above describes; editing one already here is not.
        "0007_paper_ledger": "7d24b50142906f2ea399c11432470795ccd86aff3e32052ac42c9da56947e82b",
        # 0008 is the F-47 reset boundary (D-063), added by the fix-all batch. New, so adding its line
        # is the normal case; its comment prose is deliberately semicolon-free so its statement count is
        # the 3 it actually applies rather than an inflated one — F-27's defect, which D-056 ruled not
        # to fix in the counter, is simply not repeated here.
        "0008_paper_reset": "6c93f61b74390662429b64bd78a917f70c7e1f8dadfe7cce80bfdbe277982a77",
        # 0009 is F-24's confidence band (D-057 ruling 2), the two endpoints confidence_low and
        # confidence_high. New, so adding its line is the normal case, and its comment prose is
        # semicolon-free on the same F-27 discipline 0008 follows, so its recorded statement count is the
        # 2 ALTERs it actually applies. The shape was ruled; what the existing confidence column becomes
        # beside the band is §12.2's third question, asked on the board and not settled by this migration.
        "0009_memory_confidence_band": "edcc27d792c5e9c2baa3953cb7b2e31bd743a9662c688c4dd62aea23484b7de3",
    }

    def test_no_applied_migration_was_edited(self) -> None:
        by_version = {m.version: m.checksum for m in MIGRATIONS}
        assert by_version == self.CHECKSUMS, (
            "the set of migrations or one of their checksums changed; the runner refuses a moved "
            "checksum for any database that already applied it, so this is either an edit to history "
            "or a new migration this list has not been told about"
        )

    def test_the_runner_records_what_it_applied(self, tmp_path: Path) -> None:
        """The bookkeeping row is what makes a refusal possible at all, and the target never declared
        the table, so a PostgreSQL deploy following the `.sql` files could not have recorded anything."""
        conn = live_sqlite(tmp_path)
        rows = dict(conn.execute("SELECT version, checksum FROM schema_migrations").fetchall())
        assert rows == {m.version: m.checksum for m in MIGRATIONS}
        counts = dict(conn.execute("SELECT version, statements FROM schema_migrations").fetchall())
        assert counts["0004_memory_fidelity"] == 15, "0004 rebuilds two tables and creates one"
        assert counts["0005_memory_beliefs"] == 4, "0005 is four ADD COLUMNs and nothing else"
        assert counts["0006_memory_expiry"] == 1, "0006 is one ADD COLUMN and nothing else"
        # 0009 is two ADD COLUMNs and nothing else, and the count is honest because its comment prose
        # carries no semicolons — F-27's defect (a `;` in a comment counted as a statement) not repeated.
        assert counts["0009_memory_confidence_band"] == 2, "0009 is two ADD COLUMNs and nothing else"

    def test_the_rebuild_preserves_existing_rows(self, tmp_path: Path) -> None:
        """Both tables are empty today, but a migration that is only safe on an empty table will be run
        against a non-empty one someday. Build the pre-0004 schema, write rows, then rebuild."""
        conn = sqlite3.connect(tmp_path / "rebuild.db")
        conn.executescript("CREATE TABLE audit_log (seq INTEGER PRIMARY KEY);")
        for migration in MIGRATIONS:
            if migration.version == "0004_memory_fidelity":
                break
            conn.executescript(migration.sql)
        stamp = "2026-11-26T15:00:00+00:00"
        conn.execute(
            "INSERT INTO dossier (dossier_id, instrument_id, venue, created_at, updated_at, stance, "
            "sufficiency, summary) VALUES (?,?,?,?,?,?,?,?)",
            ("DOS-1", "INS-1", "OKX", stamp, stamp, "ABSTAIN", "INSUFFICIENT", "kept"),
        )
        conn.execute(
            "INSERT INTO memory_item (memory_id, kind, scope, subject, body, created_at, confidence) "
            "VALUES (?,?,?,?,?,?,?)",
            ("MEM-1", "OBSERVATION", "GLOBAL", "BTC", "kept", stamp, "0.25"),
        )
        conn.commit()

        before = conn.execute("SELECT count(*) FROM dossier").fetchone()[0]
        assert before == 1, "the pre-0004 schema should hold the row this test just wrote"

        sql = next(m.sql for m in MIGRATIONS if m.version == "0004_memory_fidelity")
        conn.executescript(sql)

        row = conn.execute(
            "SELECT dossier_id, instrument_id, venue, stance, sufficiency, summary FROM dossier"
        ).fetchone()
        assert row == ("DOS-1", "INS-1", "OKX", "ABSTAIN", "INSUFFICIENT", "kept")
        mem = conn.execute("SELECT memory_id, kind, body, confidence FROM memory_item").fetchone()
        assert mem == ("MEM-1", "OBSERVATION", "kept", "0.25")
        indexes = {r[1] for r in conn.execute("PRAGMA index_list(dossier)")}
        assert "ix_dossier_created" in indexes, "the rebuild must recreate the index it dropped"


class TestMigration0005:
    """F-18's three columns and `evidence_ref.contradicts`, added without rebuilding anything.

    0004 needed a create-copy-drop-rename because SQLite refuses `ALTER COLUMN ... TYPE` and
    `ADD CONSTRAINT`; 0005 needs neither, because all four of its changes are `ADD COLUMN`, which
    `docs/15` §5.3 executed rather than assumed. What is asserted here is therefore not only that the
    columns arrive but that they arrive *additively* — an existing row keeps every value it had — and
    that the columns which were **not** ruled into this batch are genuinely absent.
    """

    def test_it_applies_after_0004_and_is_reported(self, tmp_path: Path) -> None:
        path = tmp_path / "nexus.db"
        audit = AuditLog(SqliteAuditStore(path))
        store = SqliteOperationalStore(path, audit=audit)
        report = store.migrations
        assert report is not None
        assert [item.version for item in report.applied] == [m.version for m in MIGRATIONS]
        assert "0005_memory_beliefs" in [item.version for item in report.applied]
        assert store.migrations.skipped == (), [s.reason for s in store.migrations.skipped]
        store.close()

    def test_it_adds_exactly_the_columns_the_ruling_named(self, tmp_path: Path) -> None:
        """Three on `memory_item`, one on `evidence_ref`, and nothing else.

        D-051's ruling 2 named the cheap half as three `ADD COLUMN`s on `memory_item` (`valid_from`,
        `valid_until`, `change_conditions`) plus `contradicts` on `evidence_ref`, and D-053's ruling 4
        repeated it verbatim. `docs/15` §5.3 also lists `expires_at` as cheap and F-18's second gap asks
        for one, but it is not one of the three, so it is not here — and this assertion is what makes its
        absence a decision somebody can argue with rather than an oversight nobody noticed.
        """
        conn = live_sqlite(tmp_path)
        memory = {row[1] for row in conn.execute("PRAGMA table_info(memory_item)")}
        evidence = {row[1] for row in conn.execute("PRAGMA table_info(evidence_ref)")}
        assert {"valid_from", "valid_until", "change_conditions"} <= memory
        assert "contradicts" in evidence

        # Re-aimed by Stage 8.7, not deleted. This assertion used to say the table has no expiry column,
        # which was F-18's second gap staying open; migration 0006 closes it, so what is still true — and
        # what this test is *about* — is that **0005** added no expiry. The subject is the migration, not
        # the table, and a test named for a ruling's scope has to keep asserting that scope after the next
        # batch widens the table. `TestMigration0006` below owns the column now.
        beliefs = next(m.sql for m in MIGRATIONS if m.version == "0005_memory_beliefs")
        applied = applied_statements(beliefs)
        assert applied == [
            "ALTER TABLE memory_item ADD COLUMN valid_from TEXT",
            "ALTER TABLE memory_item ADD COLUMN valid_until TEXT",
            "ALTER TABLE memory_item ADD COLUMN change_conditions TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE evidence_ref ADD COLUMN contradicts TEXT REFERENCES evidence_ref (evidence_id)",
        ], applied
        # Asserted against the *statements*, not the SQL text: 0005's comment names `expires_at` in its
        # list of what it deliberately did not add, so a grep of the text reads that disclosure as the
        # column arriving. The comment is the reason this test existed; it is not the thing under test.
        assert not any("expires_at" in statement for statement in applied)
        assert {"expires_on", "ttl", "ttl_seconds", "valid_for_seconds"} & memory == set(), (
            "0006 added `expires_at` and nothing else: a second expiry spelling would be two names for one "
            "clock, which is what F-14 spent a batch separating"
        )
        # F-24: a band is an interval on the confidence axis, so it is two columns, and neither was ruled
        # into THIS batch (0005). Re-aimed by Stage 8.8, not deleted: migration 0009 now adds the band, so
        # what is still true — and what this test is *about* — is that **0005** added no band column. The
        # subject is the migration's scope, not the live table, exactly as the expires_at assertion above
        # was re-aimed by 8.7 when 0006 arrived. Asserted against the *statements* rather than the table,
        # because the table legitimately carries the band after 0009; `TestMigration0009` below owns it now.
        assert not any(
            band_name in statement
            for statement in applied
            for band_name in (
                "confidence_low",
                "confidence_high",
                "confidence_min",
                "confidence_max",
                "confidence_band",
            )
        ), "0005 added the time axis and the contradicts link, not the confidence band; 0009 is the band"

    def test_it_is_additive_and_an_existing_row_keeps_every_value(self, tmp_path: Path) -> None:
        """Build the pre-0005 schema, write a row, then apply 0005 on top of it.

        There are no such rows today — nothing had ever written to this table — but 0004's rebuild test
        makes the same argument and it holds here too: a migration that is only safe on an empty table is
        a migration that will be run against a non-empty one someday.
        """
        conn = sqlite3.connect(tmp_path / "additive.db")
        conn.executescript("CREATE TABLE audit_log (seq INTEGER PRIMARY KEY);")
        for migration in MIGRATIONS:
            if migration.version == "0005_memory_beliefs":
                break
            conn.executescript(migration.sql)
        stamp = "2026-11-27T15:00:00+00:00"
        conn.execute(
            "INSERT INTO memory_item (memory_id, kind, scope, subject, body, created_at, confidence, "
            "cited_by) VALUES (?,?,?,?,?,?,?,?)",
            ("MEM-1", "BELIEF", "GLOBAL", "BTC", "kept", stamp, "0.25", '["DEC-1"]'),
        )
        conn.execute(
            "INSERT INTO evidence_ref (evidence_id, source, kind, observed_at, retrieved_at) "
            "VALUES (?,?,?,?,?)",
            ("EV-1", "okx", "DATA", stamp, stamp),
        )
        conn.commit()

        sql = next(m.sql for m in MIGRATIONS if m.version == "0005_memory_beliefs")
        conn.executescript(sql)

        row = conn.execute(
            "SELECT memory_id, kind, scope, subject, body, created_at, confidence, cited_by, valid_from, "
            "valid_until, change_conditions FROM memory_item"
        ).fetchone()
        assert row == ("MEM-1", "BELIEF", "GLOBAL", "BTC", "kept", stamp, "0.25", '["DEC-1"]', None, None, "")
        ev = conn.execute("SELECT evidence_id, source, contradicts FROM evidence_ref").fetchone()
        assert ev == ("EV-1", "okx", None)
        indexes = {r[1] for r in conn.execute("PRAGMA index_list(memory_item)")}
        assert {"ix_memory_kind", "ix_memory_created"} <= indexes, "ADD COLUMN must not drop an index"

    def test_the_new_foreign_key_is_declared(self, tmp_path: Path) -> None:
        """Declared, and still not enforced — `PRAGMA foreign_keys` is off, and the writer refuses instead.

        A self-referencing foreign key added by `ADD COLUMN` is the shape `docs/15` §5.3 executed, and
        `PRAGMA foreign_key_list` is the only thing that reports it, so this is where the claim is checked
        rather than in prose.
        """
        conn = live_sqlite(tmp_path)
        links = {row[3]: (row[2], row[4]) for row in conn.execute("PRAGMA foreign_key_list(evidence_ref)")}
        # Both of this table's foreign keys, and the reason the second is asserted beside the first: they
        # are declared identically and treated differently. A dangling `contradicts` is refused by
        # `record_evidence`; a dangling `dossier_id` is refused by nothing, which is F-25 (`docs/15` §12) —
        # an asymmetry this batch records rather than fixes, because changing an approved writer's contract
        # is not what D-053's ruling 4 authorised.
        assert links == {
            "contradicts": ("evidence_ref", "evidence_id"),
            "dossier_id": ("dossier", "dossier_id"),
        }, links
        conn.execute(
            "INSERT INTO evidence_ref (evidence_id, source, kind, observed_at, retrieved_at, contradicts) "
            "VALUES ('EV-1','okx','DATA','2026-11-27T15:00:00+00:00','2026-11-27T15:00:00+00:00','EV-NOPE')"
        )
        conn.commit()
        assert conn.execute("SELECT contradicts FROM evidence_ref").fetchone()[0] == "EV-NOPE", (
            "SQLite accepted a dangling parent, which is why the refusal lives in record_evidence and not "
            "here: a foreign key that is declared and not enforced protects nobody on its own"
        )

    def test_0004s_check_on_confidence_survives_it(self, tmp_path: Path) -> None:
        """`ADD COLUMN` does not rebuild, so an earlier migration's constraint is still there afterwards.

        Worth pinning because the alternative would have been a rebuild, and a rebuild that forgot to
        re-declare the CHECK would have removed the only thing making `confidence` numeric — silently, and
        in the migration whose stated purpose was to add columns.
        """
        conn = live_sqlite(tmp_path)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO memory_item (memory_id, body, created_at, confidence) "
                "VALUES ('MEM-JUNK','b','2026-11-27T15:00:00+00:00','not-a-number')"
            )
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at, confidence, valid_from, "
            "change_conditions) VALUES ('MEM-OK','b','2026-11-27T15:00:00+00:00','0.25',"
            "'2026-11-27T15:00:00+00:00','a funding flip')"
        )
        conn.commit()

    def test_the_target_declares_the_same_four_and_not_as_alterations(self) -> None:
        """The PostgreSQL target states the end state and SQLite walks to it (R-1: a promotion is a copy).

        That is why the four columns are inside `0002_memory.sql`'s `CREATE TABLE`s and there is no
        `0005_*.sql` full of `ALTER`s: `parse_postgres` reads table declarations, and a promotion follows
        the files, so the target has to describe the schema a fresh Postgres should end up with. 0004 set
        the precedent — its shape is declared in the target too, and only SQLite needed the rebuild.
        """
        pg = parse_postgres(_postgres_ddl())
        assert {"valid_from", "valid_until", "change_conditions", "expires_at"} <= set(pg["memory_item"])
        assert "contradicts" in pg["evidence_ref"]
        assert pg["memory_item"]["valid_from"]["type"] == "TIMESTAMPTZ"
        assert pg["memory_item"]["valid_until"]["type"] == "TIMESTAMPTZ"
        assert pg["memory_item"]["change_conditions"]["notnull"] is True
        assert pg["evidence_ref"]["contradicts"]["fk"] == "evidence_ref"
        assert pg["evidence_ref"]["contradicts"]["notnull"] is False
        altering = [
            path.name
            for path in sorted(MIGRATIONS_DIR.glob("*.sql"))
            if "ALTER TABLE memory_item" in path.read_text()
        ]
        assert altering == [], altering


class TestMigration0006:
    """F-18's second gap: one `expires_at` on `memory_item`, and nothing acting on it.

    D-054's ruling 4 ordered this column and D-055's ruling 4 scoped it to `memory_item` alone, on the
    distinction the migration's own comment carries: `valid_until` says until when a claim holds *in the
    world*, while an expiry says when *this system* should stop serving the row. So what is asserted here is
    not only that the column arrives but that it arrives **alone** — one statement, one table, one column —
    and that the ruling's second half holds too: no reader filters on it, no index was built for it, and the
    PostgreSQL target declares it inline rather than in an ALTER file the fidelity gate cannot see.
    """

    def test_it_applies_after_0005_and_is_reported(self, tmp_path: Path) -> None:
        path = tmp_path / "nexus.db"
        audit = AuditLog(SqliteAuditStore(path))
        store = SqliteOperationalStore(path, audit=audit)
        report = store.migrations
        assert report is not None
        assert [item.version for item in report.applied] == [m.version for m in MIGRATIONS]
        assert [item.version for item in report.applied][-4:] == [
            "0006_memory_expiry",
            # 0007 lands after 0006 even though its subject is the trading path rather than memory, 0008
            # (the F-47 reset boundary) lands after 0007, and 0009 (F-24's confidence band, a memory
            # concern) lands after 0008 — all for the same reason: forward-only ordering is a property of
            # the log, not of the subject matter, so none can be inserted earlier than one already applied.
            # Widened from the last three to the last four by 8.8, not re-aimed away from 0006: the test's
            # subject is still that 0006 applied and precedes every migration after it.
            "0007_paper_ledger",
            "0008_paper_reset",
            "0009_memory_confidence_band",
        ], "0006 precedes 0007 precedes 0008 precedes 0009, and forward-only means none can move earlier"
        assert report.skipped == (), [s.reason for s in report.skipped]
        store.close()

    def test_it_adds_exactly_one_column_to_exactly_one_table(self, tmp_path: Path) -> None:
        """`evidence_ref` does not gain one, and that absence is the ruling rather than an oversight.

        D-055's ruling 4 named `memory_item` only: evidence is about when the world said something, so its
        freshness is already two columns and a `data_status`, and a third clock on the table whose two
        clocks Stage 8.4 spent a batch separating would be the wrong kind of company.
        """
        conn = live_sqlite(tmp_path)
        memory = {row[1] for row in conn.execute("PRAGMA table_info(memory_item)")}
        evidence = {row[1] for row in conn.execute("PRAGMA table_info(evidence_ref)")}
        dossier = {row[1] for row in conn.execute("PRAGMA table_info(dossier)")}
        assert "expires_at" in memory
        assert "expires_at" not in evidence, "ruling 4 scoped the column to memory_item"
        assert "expires_at" not in dossier
        migration = next(m for m in MIGRATIONS if m.version == "0006_memory_expiry")
        assert applied_statements(migration.sql) == ["ALTER TABLE memory_item ADD COLUMN expires_at TEXT"]
        # And here the two counts agree, because 0006's comment carries no semicolons — deliberately, so
        # this batch does not add to F-27's tally. That is a constraint on the comment's punctuation rather
        # than on its content, which is exactly why F-27 is recorded instead of worked around silently.
        assert migration.statements == 1

    def test_the_column_is_nullable_with_no_default_and_no_check(self, tmp_path: Path) -> None:
        """`NULL` means "no expiry was stated", which is not the same claim as "never expires".

        A default would collapse the two, and a `CHECK` would put the rule in the schema where the writer
        cannot see it — 0005's reasoning for the three columns it added, which is why the refusal for a
        naive datetime lives in `intelligence/memory.py` instead.
        """
        conn = live_sqlite(tmp_path)
        info = {row[1]: row for row in conn.execute("PRAGMA table_info(memory_item)")}
        column = info["expires_at"]
        assert column[2] == "TEXT", column
        assert column[3] == 0, "not NOT NULL: an OBSERVATION has no expiry and needs none"
        assert column[4] is None, f"no default, so an unstated expiry stays NULL: {column[4]!r}"
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at) VALUES ('MEM-NOEXPIRY','b',?)",
            ("2026-11-28T15:00:00+00:00",),
        )
        conn.commit()
        assert conn.execute("SELECT expires_at FROM memory_item").fetchone()[0] is None

    def test_it_is_additive_and_an_existing_row_keeps_every_value(self, tmp_path: Path) -> None:
        """Build the pre-0006 schema, write a row, apply 0006, and read the row back unchanged."""
        conn = sqlite3.connect(tmp_path / "additive.db")
        conn.executescript("CREATE TABLE audit_log (seq INTEGER PRIMARY KEY);")
        for migration in MIGRATIONS:
            if migration.version == "0006_memory_expiry":
                break
            conn.executescript(migration.sql)
        stamp = "2026-11-27T15:00:00+00:00"
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at, confidence, valid_from, valid_until, "
            "change_conditions) VALUES (?,?,?,?,?,?,?)",
            ("MEM-1", "kept", stamp, "0.25", stamp, stamp, "a funding flip"),
        )
        conn.commit()
        before = {row[1] for row in conn.execute("PRAGMA table_info(memory_item)")}
        assert "expires_at" not in before, "the pre-0006 schema is what F-18's second gap was about"

        conn.executescript(next(m.sql for m in MIGRATIONS if m.version == "0006_memory_expiry"))

        row = conn.execute(
            "SELECT memory_id, body, created_at, confidence, valid_from, valid_until, change_conditions, "
            "expires_at FROM memory_item"
        ).fetchone()
        assert row == ("MEM-1", "kept", stamp, "0.25", stamp, stamp, "a funding flip", None)
        assert {r[1] for r in conn.execute("PRAGMA table_info(memory_item)")} == before | {"expires_at"}

    def test_0004s_check_on_confidence_survives_it(self, tmp_path: Path) -> None:
        """The second `ADD COLUMN` migration in a row, and the constraint 0004 added is still there.

        Worth pinning twice rather than once: 0005 proved an append does not drop a `CHECK`, and a reader
        who trusts that proof for 0006 is trusting an induction. This is the base case for the new one.
        """
        conn = live_sqlite(tmp_path)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO memory_item (memory_id, body, created_at, confidence, expires_at) "
                "VALUES ('MEM-JUNK','b','2026-11-28T15:00:00+00:00','not-a-number',NULL)"
            )
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at, confidence, expires_at) "
            "VALUES ('MEM-OK','b','2026-11-28T15:00:00+00:00','0.25','2027-01-01T00:00:00+00:00')"
        )
        conn.commit()
        assert conn.execute("SELECT expires_at FROM memory_item").fetchone()[0] == (
            "2027-01-01T00:00:00+00:00"
        )

    def test_no_index_was_built_for_a_column_nothing_queries(self, tmp_path: Path) -> None:
        """An index with no reader behind it is machinery nobody reads — D-052's ruling 4, and 0005's own
        reason for declining an index on `valid_until`. `memory_items()` still scans and says so."""
        conn = live_sqlite(tmp_path)
        indexes = {r[1] for r in conn.execute("PRAGMA index_list(memory_item)")}
        assert indexes == {"ix_memory_kind", "ix_memory_created", "sqlite_autoindex_memory_item_1"}, indexes
        assert not any("expir" in name for name in indexes), indexes
        sql = next(m.sql for m in MIGRATIONS if m.version == "0006_memory_expiry")
        assert "CREATE INDEX" not in sql

    def test_the_target_declares_it_inline_and_not_as_an_alteration(self) -> None:
        """Same reason as 0005's four: `parse_postgres` reads `CREATE TABLE` only, so an ALTER-only target
        would be invisible to the fidelity gate — the columns would exist in SQLite and be unasserted in the
        mirror, which is F-15."""
        pg = parse_postgres(_postgres_ddl())
        assert pg["memory_item"]["expires_at"]["type"] == "TIMESTAMPTZ"
        assert pg["memory_item"]["expires_at"]["notnull"] is False
        assert "expires_at" not in pg["evidence_ref"]
        altering = [
            path.name
            for path in sorted(MIGRATIONS_DIR.glob("*.sql"))
            if "ALTER TABLE memory_item" in path.read_text()
        ]
        assert altering == [], altering

    def test_nothing_in_the_store_filters_on_it(self) -> None:
        """The ruling's second half: stored, and acted on by nothing.

        `memory_items()` still serves every row, because a `WHERE expires_at > now()` in the store would be
        an expiry **policy** — decided in a query, invisible to a caller, and hiding rows a reader has no
        way to ask for. `docs/10` §3.2's V1–V3 gates finalise at Stage 11 and are what would consume it.
        """
        source = Path(__file__).resolve().parents[1] / "src" / "nexus" / "store" / "operational.py"
        text = source.read_text(encoding="utf-8")
        # rindex, not index: the Protocol at the top of the module declares `memory_items` too, and its
        # declaration has no docstring to split on. The implementation is the last one.
        method = text[text.rindex("def memory_items(") : text.rindex("def get_memory_item(")]
        # The docstring names the column, on purpose: it is where the decision not to filter is written
        # down. What must not name it is the code after the docstring, which is the query.
        code = method.split('"""', 2)[2]
        assert "expires_at" not in code, (
            "the query must not mention the column; the docstring may, and does, to say why not"
        )
        assert "WHERE expires_at" not in code
        assert code.count("?") == 3, "kind, scope and limit are still the only three parameters"
        # The whole-module grep is deliberately *not* asserted: the docstring above the query names
        # `WHERE expires_at > now()` in order to say why there is no such clause, so a grep of the file
        # fails against the sentence that documents the decision. Same shape as the assertion 8.6 had to
        # strengthen — text that mentions a thing is not text that does it.


class TestMigration0009:
    """F-24's confidence band: two endpoints on `memory_item`, beside the point and not replacing it.

    D-057's ruling 2 settled the shape as two columns, `confidence_low` + `confidence_high`, on §10.2's
    measurement that two endpoints are strictly more expressive than a width under `NUMERIC(6,5)` — a width
    is a magnitude and inherits the one-digit-before-the-point ceiling, so `-9.9 … 9.9` is two endpoints and
    not a width of `19.8`. So what is asserted here is that the two endpoints arrive, that they are the shape
    ruled and not a width or a min/max pair, that they carry the same numeric `CHECK` 0004 put on
    `confidence` (the fidelity guard for the `NUMERIC`→`TEXT` translation), and that the *ordering* is the
    writer's rather than a cross-column `CHECK`, on 8.5's `valid_until <= valid_from` precedent. What is
    **not** asserted, because §12.2 says 8.8 must ask it rather than decide it, is anything about what
    `confidence` becomes beside the band: the point is left exactly as every prior migration left it, and the
    third question is on this batch's board.
    """

    def test_it_applies_after_0008_and_is_reported(self, tmp_path: Path) -> None:
        path = tmp_path / "nexus.db"
        audit = AuditLog(SqliteAuditStore(path))
        store = SqliteOperationalStore(path, audit=audit)
        report = store.migrations
        assert report is not None
        assert [item.version for item in report.applied] == [m.version for m in MIGRATIONS]
        assert [item.version for item in report.applied][-3:] == [
            "0007_paper_ledger",
            "0008_paper_reset",
            # 0009 lands last even though its subject is memory rather than paper, for the reason 0006's
            # test gives: forward-only ordering is a property of the log, not of the subject matter.
            "0009_memory_confidence_band",
        ], "0009 is the latest applied migration, and forward-only means none can be inserted earlier"
        assert report.skipped == (), [s.reason for s in report.skipped]
        store.close()

    def test_it_adds_exactly_the_two_endpoints_the_ruling_named(self, tmp_path: Path) -> None:
        """Two on `memory_item` and neither on any other table; the shape ruling 2 chose and not another.

        §10.2 measured three shapes and ruling 2 chose two endpoints. A single `confidence_width` needed a
        second ruling about half- versus full-width and inherits the magnitude ceiling; a distribution is not
        expressible in `NUMERIC(6,5)` at all. Pinning the two endpoint names — and the absence of every
        spelling of the other shapes — stops a later reader inferring a width column was ruled, or renaming
        an endpoint and calling it the same band.
        """
        conn = live_sqlite(tmp_path)
        memory = {row[1] for row in conn.execute("PRAGMA table_info(memory_item)")}
        evidence = {row[1] for row in conn.execute("PRAGMA table_info(evidence_ref)")}
        dossier = {row[1] for row in conn.execute("PRAGMA table_info(dossier)")}
        assert {"confidence_low", "confidence_high"} <= memory
        assert not {"confidence_low", "confidence_high"} & evidence, "the band is on memory_item alone"
        assert not {"confidence_low", "confidence_high"} & dossier
        assert not {"confidence_width", "confidence_min", "confidence_max", "confidence_band"} & memory, (
            "the shapes ruling 2 did not choose are genuinely absent, so the band cannot be mistaken for one"
        )
        migration = next(m for m in MIGRATIONS if m.version == "0009_memory_confidence_band")
        applied = [" ".join(statement.split()) for statement in applied_statements(migration.sql)]
        assert len(applied) == 2, applied
        assert applied[0].startswith("ALTER TABLE memory_item ADD COLUMN confidence_low TEXT")
        assert applied[1].startswith("ALTER TABLE memory_item ADD COLUMN confidence_high TEXT")
        assert "CHECK (confidence_low IS NULL" in applied[0], "the low bound carries the numeric CHECK"
        assert "CHECK (confidence_high IS NULL" in applied[1], "the high bound carries the numeric CHECK"
        # And the two counts agree, because 0009's comment carries no semicolons — deliberately, on the
        # F-27 discipline 0008 follows, so this batch adds nothing to the inflated tally.
        assert migration.statements == 2

    def test_the_bounds_are_nullable_and_carry_the_same_numeric_check_as_confidence(
        self, tmp_path: Path
    ) -> None:
        """`TEXT`, nullable, no default, and the `CHECK` 0004 put on `confidence` — mirrored, not reinvented.

        The portable target declares `NUMERIC(6,5)` for both bounds and this schema stores every numeric as
        `TEXT` so a Decimal survives as its exact string, so the `CHECK` is what makes the `TEXT` column
        numeric the way the target's type does. It is the same guard `confidence` carries, with the column
        name substituted, because the three confidence-axis values are one declared type and should not be
        guarded three different ways. `NULL` means "no bound was stated", which is not "the band is the whole
        axis", and no default collapses the two.
        """
        conn = live_sqlite(tmp_path)
        info = {row[1]: row for row in conn.execute("PRAGMA table_info(memory_item)")}
        for name in ("confidence_low", "confidence_high"):
            column = info[name]
            assert column[2] == "TEXT", column
            assert column[3] == 0, f"{name} is not NOT NULL: an OBSERVATION has no band and needs none"
            assert column[4] is None, f"{name} has no default, so an unstated bound stays NULL: {column[4]!r}"
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO memory_item (memory_id, body, created_at, confidence_low) "
                "VALUES ('MEM-JUNK','b','2026-11-28T15:00:00+00:00','not-a-number')"
            )
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at, confidence_low, confidence_high) "
            "VALUES ('MEM-OK','b','2026-11-28T15:00:00+00:00','-9.9','9.99999')"
        )
        conn.commit()
        row = conn.execute("SELECT confidence_low, confidence_high FROM memory_item").fetchone()
        assert row == ("-9.9", "9.99999"), "unbounded on D-054, re-confirmed for the band by §12.2"

    def test_it_is_additive_and_an_existing_row_keeps_every_value(self, tmp_path: Path) -> None:
        """Build the pre-0009 schema, write a row with a confidence point, apply 0009, read it back.

        The point is what §12.2's third question is about, so this is the assertion that the migration does
        **not** decide it: an existing row's `confidence` is byte-identical after the band arrives and the two
        new columns are `NULL` on it. No row's meaning changed, which is what makes this the reversible half.
        """
        conn = sqlite3.connect(tmp_path / "additive.db")
        conn.executescript("CREATE TABLE audit_log (seq INTEGER PRIMARY KEY);")
        for migration in MIGRATIONS:
            if migration.version == "0009_memory_confidence_band":
                break
            conn.executescript(migration.sql)
        stamp = "2026-11-27T15:00:00+00:00"
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at, confidence, valid_from, valid_until, "
            "change_conditions, expires_at) VALUES (?,?,?,?,?,?,?,?)",
            ("MEM-1", "kept", stamp, "0.25", stamp, stamp, "a funding flip", None),
        )
        conn.commit()
        before = {row[1] for row in conn.execute("PRAGMA table_info(memory_item)")}
        assert not {"confidence_low", "confidence_high"} & before, "the pre-0009 schema is F-24's gap"

        conn.executescript(next(m.sql for m in MIGRATIONS if m.version == "0009_memory_confidence_band"))

        row = conn.execute(
            "SELECT memory_id, body, confidence, confidence_low, confidence_high, valid_from, valid_until, "
            "change_conditions FROM memory_item"
        ).fetchone()
        assert row == ("MEM-1", "kept", "0.25", None, None, stamp, stamp, "a funding flip")
        assert {r[1] for r in conn.execute("PRAGMA table_info(memory_item)")} == before | {
            "confidence_low",
            "confidence_high",
        }

    def test_0004s_check_on_confidence_survives_it(self, tmp_path: Path) -> None:
        """The third `ADD COLUMN` migration on `memory_item` in a row, and confidence's `CHECK` still fires.

        0005 proved an append does not drop a `CHECK` and 0006 proved it again; this is the base case for the
        third, because an induction trusted across three migrations is worth one direct check each time.
        """
        conn = live_sqlite(tmp_path)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO memory_item (memory_id, body, created_at, confidence) "
                "VALUES ('MEM-JUNK','b','2026-11-28T15:00:00+00:00','not-a-number')"
            )
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at, confidence, confidence_low, "
            "confidence_high) VALUES ('MEM-OK','b','2026-11-28T15:00:00+00:00','0.25','0.1','0.9')"
        )
        conn.commit()
        assert conn.execute("SELECT confidence FROM memory_item").fetchone()[0] == "0.25"

    def test_no_index_was_built_for_a_column_nothing_queries(self, tmp_path: Path) -> None:
        """An index with no reader behind it is machinery nobody reads — 0005's reason for `valid_until`,
        0006's for `expires_at`, and the same here: nothing queries by band yet, so `memory_items()` scans."""
        conn = live_sqlite(tmp_path)
        indexes = {r[1] for r in conn.execute("PRAGMA index_list(memory_item)")}
        assert indexes == {"ix_memory_kind", "ix_memory_created", "sqlite_autoindex_memory_item_1"}, indexes
        assert not any("confidence" in name for name in indexes), indexes
        sql = next(m.sql for m in MIGRATIONS if m.version == "0009_memory_confidence_band")
        assert "CREATE INDEX" not in sql

    def test_the_target_declares_the_two_endpoints_inline_and_not_as_alterations(self) -> None:
        """Same reason as 0005's four and 0006's one: `parse_postgres` reads `CREATE TABLE` only, so an
        ALTER-only target would be invisible to the fidelity gate — F-15. The target states the end state."""
        pg = parse_postgres(_postgres_ddl())
        for name in ("confidence_low", "confidence_high"):
            assert pg["memory_item"][name]["type"] == "NUMERIC", pg["memory_item"][name]
            assert pg["memory_item"][name]["notnull"] is False
        assert pg["memory_item"]["confidence"]["type"] == "NUMERIC", "the point keeps its own type"
        assert "confidence_low" not in pg["evidence_ref"]
        altering = [
            path.name
            for path in sorted(MIGRATIONS_DIR.glob("*.sql"))
            if "ALTER TABLE memory_item" in path.read_text()
        ]
        assert altering == [], altering

    def test_the_ordering_is_the_writers_rule_and_not_a_cross_column_check(self, tmp_path: Path) -> None:
        """The schema permits an inverted band; the writer refuses it. That division is the point.

        8.5 put `valid_until <= valid_from` in the writer rather than a `CHECK`, and §12.2 puts the band's
        ordering on the same precedent: a relationship between two columns is the writer's to refuse, so a
        caller is told which two values disagreed rather than handed a constraint violation with nothing named
        in it. A raw `INSERT` of an inverted band is therefore *accepted* by SQLite — each `CHECK` guards its
        own column's numeric-ness, not the pair's order — and `record_memory_item` is what refuses it, which
        `tests/test_memory_writer.py` pins. Asserting the schema permits it stops a later reader "fixing" the
        writer by adding a cross-column `CHECK` and silently moving the refusal into the database.
        """
        conn = live_sqlite(tmp_path)
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at, confidence_low, confidence_high) "
            "VALUES ('MEM-INVERTED','b','2026-11-28T15:00:00+00:00','0.8','0.3')"
        )
        conn.commit()
        row = conn.execute("SELECT confidence_low, confidence_high FROM memory_item").fetchone()
        assert row == ("0.8", "0.3"), "the schema stores an inverted band; only the writer refuses it"
        sql = next(m.sql for m in MIGRATIONS if m.version == "0009_memory_confidence_band")
        applied = [" ".join(statement.split()) for statement in applied_statements(sql)]
        assert "confidence_high" not in applied[0], "the low bound's CHECK names only itself, not the pair"
        assert "confidence_low" not in applied[1], "the high bound's CHECK names only itself, not the pair"


class TestConfidenceConstraint:
    """`memory_item.confidence` stays TEXT and gains a CHECK. Both halves are deliberate."""

    @staticmethod
    def _conn(tmp_path: Path) -> sqlite3.Connection:
        return live_sqlite(tmp_path)

    @pytest.mark.parametrize("value", ["0.5", "0.12345", "1", "0", "0.00000", "1e-9", "0.00001"])
    def test_a_numeric_confidence_is_accepted(self, tmp_path: Path, value: str) -> None:
        conn = self._conn(tmp_path)
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at, confidence) VALUES (?,?,?,?)",
            (f"M-{value}", "b", "2026-11-26T15:00:00+00:00", value),
        )

    @pytest.mark.parametrize("value", ["not-a-number", "", "abc123", "high"])
    def test_junk_is_rejected(self, tmp_path: Path, value: str) -> None:
        """Before 0004 all four were accepted, and `ORDER BY confidence` then put `'99999999'` above
        `'0.5'` because the column sorted lexicographically."""
        conn = self._conn(tmp_path)
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            conn.execute(
                "INSERT INTO memory_item (memory_id, body, created_at, confidence) VALUES (?,?,?,?)",
                (f"M-{value or 'empty'}", "b", "2026-11-26T15:00:00+00:00", value),
            )

    def test_null_is_allowed(self, tmp_path: Path) -> None:
        """An unquantified belief is honest; a fabricated number is not. NULL is the record of the first."""
        conn = self._conn(tmp_path)
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at, confidence) VALUES (?,?,?,NULL)",
            ("M-unknown", "b", "2026-11-26T15:00:00+00:00"),
        )

    @staticmethod
    def _orderings(conn: sqlite3.Connection, values: tuple[str, ...]) -> tuple[list[str], list[str]]:
        stamp = "2026-11-26T15:00:00+00:00"
        conn.execute("DELETE FROM memory_item")
        for value in values:
            conn.execute(
                "INSERT INTO memory_item (memory_id, body, created_at, confidence) VALUES (?,?,?,?)",
                (f"M-{value}", "b", stamp, value),
            )
        plain = [r[0] for r in conn.execute("SELECT confidence FROM memory_item ORDER BY confidence")]
        cast = [
            r[0] for r in conn.execute("SELECT confidence FROM memory_item ORDER BY CAST(confidence AS REAL)")
        ]
        return plain, cast

    def test_ordering_by_cast_is_numeric(self, tmp_path: Path) -> None:
        conn = self._conn(tmp_path)
        plain, cast = self._orderings(conn, ("0.5", "0.05", "0.9", "0.12345"))
        assert cast == ["0.05", "0.12345", "0.5", "0.9"]
        assert plain == cast

    def test_the_two_orderings_agree_inside_the_range_a_probability_can_occupy(self, tmp_path: Path) -> None:
        """Measured, not assumed — and it corrects a claim this batch first wrote down. For values in
        [0,1), TEXT ordering and ``CAST`` ordering **coincide**, including the prefix tie ``"0.5"``
        against ``"0.50"``. An earlier draft of this batch asserted that a bare ``ORDER BY confidence``
        is lexicographic and therefore wrong; the probe says that is false for the only range a
        confidence value may legitimately occupy. The two diverge at ten and above — which the CHECK
        permits, and which is what the next test records."""
        conn = self._conn(tmp_path)
        assert self._orderings(conn, ("0.5", "0.50", "0.45")) == (
            ["0.45", "0.5", "0.50"],
            ["0.45", "0.5", "0.50"],
        )
        plain, cast = self._orderings(conn, ("9", "12", "1"))
        assert plain == ["1", "12", "9"], "TEXT ordering, which is not numeric"
        assert cast == ["1", "9", "12"], "and the ordering a reader of confidence actually wants"

    @pytest.mark.parametrize("value", ["12", "-0.5", "99999999", "1.0", "0.5abc", "1e-9"])
    def test_the_check_does_not_bound_the_range_and_that_is_recorded(
        self, tmp_path: Path, value: str
    ) -> None:
        """The CHECK asks whether the value casts to a nonzero number, not whether it is a probability.
        So ``confidence = '99999999'`` and ``'-0.5'`` are accepted by the database, and ``'0.5abc'``
        casts to 0.5. Pinned as a limitation rather than quietly fixed: bounding the range is the
        stage-10 writer's job, and a constraint that pretended to bound it would be worse than one that
        says it does not."""
        conn = self._conn(tmp_path)
        conn.execute(
            "INSERT INTO memory_item (memory_id, body, created_at, confidence) VALUES (?,?,?,?)",
            (f"M-{value}", "b", "2026-11-26T15:00:00+00:00", value),
        )
        assert conn.execute("SELECT count(*) FROM memory_item").fetchone()[0] == 1

    def test_the_column_stays_text_on_purpose(self, tmp_path: Path) -> None:
        """Pinned so the choice is argued rather than discovered. The PostgreSQL target says
        NUMERIC(6,5); SQLite's NUMERIC affinity would store a REAL, i.e. a float, and all 28 numeric
        columns across 8 tables in this schema are TEXT precisely so Decimals survive as strings (19
        across 7 before 0004 added `venue_instrument_mapping`, and 26 before 8.8's confidence band added
        `confidence_low` and `confidence_high`). Changing this one column would make it the only
        float-backed numeric column in the applied schema.
        """
        conn = self._conn(tmp_path)
        kinds = {r[1]: r[2] for r in conn.execute("PRAGMA table_info(memory_item)")}
        assert kinds["confidence"] == "TEXT"
        # and the same convention holds for the numeric columns the operational tables carry
        orders = {r[1]: r[2] for r in conn.execute("PRAGMA table_info(orders)")}
        assert orders["average_price"] == "TEXT"


class TestDossierForeignKey:
    """Restored by 0004. Declared is not the same as enforced, and both halves are asserted."""

    def test_it_is_declared(self, tmp_path: Path) -> None:
        conn = live_sqlite(tmp_path)
        fks = list(conn.execute("PRAGMA foreign_key_list(dossier)"))
        assert [(r[2], r[3], r[4]) for r in fks] == [("instrument", "instrument_id", "instrument_id")]

    def test_it_is_enforced_when_the_pragma_is_on(self, tmp_path: Path) -> None:
        """The point of declaring it: the constraint becomes enforceable the moment the pragma is set,
        which it was not before 0004 when the column carried no REFERENCES at all."""
        conn = sqlite3.connect(tmp_path / "pragma.db", isolation_level=None)
        conn.executescript("CREATE TABLE audit_log (seq INTEGER PRIMARY KEY);")
        for migration in MIGRATIONS:
            conn.executescript(migration.sql)
        conn.execute("PRAGMA foreign_keys = ON")
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        stamp = "2026-11-26T15:00:00+00:00"
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY constraint failed"):
            conn.execute(
                "INSERT INTO dossier (dossier_id, instrument_id, created_at, updated_at) "
                "VALUES ('DOS-GHOST', 'INS-NEVER-EXISTED', ?, ?)",
                (stamp, stamp),
            )
        conn.execute(
            "INSERT INTO instrument (instrument_id, canonical_symbol, created_at, updated_at) "
            "VALUES ('INS-1', 'BTC/USDT', ?, ?)",
            (stamp, stamp),
        )
        conn.execute(
            "INSERT INTO dossier (dossier_id, instrument_id, created_at, updated_at) "
            "VALUES ('DOS-1', 'INS-1', ?, ?)",
            (stamp, stamp),
        )

    def test_it_is_not_enforced_by_default_and_that_is_recorded(self, tmp_path: Path) -> None:
        """`docs/13` §2.5: the pragma is off because boot recovery re-projects in chain order, which is
        not always parent-first, and a hard FK failure mid-recovery would be worse than the
        inconsistency it prevents. This test pins that the limitation is real rather than assumed —
        and that 0004 moved `dossier.instrument_id` inside it instead of leaving it outside."""
        conn = live_sqlite(tmp_path)
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 0
        conn.execute(
            "INSERT INTO dossier (dossier_id, instrument_id, created_at, updated_at) "
            "VALUES ('DOS-GHOST', 'INS-NEVER-EXISTED', ?, ?)",
            ("2026-11-26T15:00:00+00:00", "2026-11-26T15:00:00+00:00"),
        )
