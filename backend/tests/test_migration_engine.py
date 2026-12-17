"""F-05-T1 (task #38): source reader, table and column checks, migration tables, run engine and the
``migrate`` command (PRD #36 req. 1, 2, 3, 4, 6, 7 (mechanism), 11, 12; AC1 to AC5).

Every source is an invented ``sqlite3`` copy of the old table structure (tests/migration/fake_source);
no test connects to SQL Server or to any copy of the current application's data.
"""

import json
import logging
import re
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, inspect, select, text

from app.core.permissions import DEFAULT_ROLES, MODULE_TITLES, PERMISSIONS
from app.models.registry import Base
from app.modules.audit.models import AuditLog
from app.modules.masters.models import Gender
from app.modules.migration import columns as colreg
from app.modules.migration import engine, inventory
from app.modules.migration.command import ENV_VAR, run_command
from app.modules.migration.models import LegacyRecord, MigrationMap, MigrationRun, MigrationValueMap
from app.modules.migration.source import OdbcReader, ReaderRefused, SourceUnavailable
from app.modules.migration.value_maps import ValueMapKind, build_value_map, resolve_value
from tests.migration import fake_source

PRD = Path(__file__).resolve().parents[2] / "Docs" / "MASTER-PRD.md"
CONN = "Driver={Invented Driver};Server=SENTINEL-CONN-5521;Uid=invented;Pwd=SENTINEL-CONN-5521"


@pytest.fixture
def source(tmp_path):
    return fake_source.build(tmp_path / "source.db")


def _run(db, world, path, *, kind="trial", sections=None, read_only=True, **kw):
    readers: list[Any] = []

    def factory():
        r = fake_source.reader(path, read_only=read_only)
        readers.append(r)
        return r

    run = engine.run_migration(
        db,
        organisation_id=world.organisation.id,
        operator_id=world.users["admin"].id,
        kind=kind,
        reader_factory=factory,
        sections=sections,
        **kw,
    )
    return run, readers


def _table_counts(db) -> dict[str, int]:
    return {
        t.name: db.scalar(select(func.count()).select_from(t))
        for t in Base.metadata.sorted_tables
        if t.name != "migration_run"
    }


def _gender_section(name="Invented Gender X", legacy_id=1):
    def load(ctx):
        engine.upsert_by_legacy(ctx, Gender, "Tbl_InventedGender", legacy_id, {"name": name})

    return engine.Section("invented genders", load)


# --- AC1: table inventory -------------------------------------------------------------------


def _a4() -> tuple[list[tuple[str, str]], list[str], int]:
    body = PRD.read_text(encoding="utf-8")
    a4 = body[body.index("### A.4") :]
    data = re.findall(r"^\| (\S+) \| [\d,]+ \| .+? \| (9\.1[34]\.\d+) \|$", a4, re.M)
    empty = re.search(r"#### Empty tables \((\d+)\)\n\n.*?: (.*?)\.\n", a4, re.S)
    assert empty
    framework = int(re.search(r"#### Sign-in framework tables \((\d+)\)", a4).group(1))
    return data, empty.group(2).split(", "), framework


def test_registry_equals_appendix_a4():
    data, empty, framework = _a4()
    assert [(n, s) for n, s in inventory.DATA_TABLES] == data
    assert list(inventory.EMPTY_TABLES) == empty
    assert len(inventory.FRAMEWORK_TABLES) == framework == 11
    assert all(t.startswith(inventory.FRAMEWORK_PREFIX) for t in inventory.FRAMEWORK_TABLES)
    assert len(data) == 65 and len(empty) == 54
    assert len(inventory.REGISTRY) == 130


def test_unmapped_table_with_rows_stops_before_anything_is_loaded(db, world, tmp_path):
    path = fake_source.build(
        tmp_path / "s.db", extra_tables={"tbl_InventedExtra": [{"id": 1}, {"id": 2}, {"id": 3}]}
    )
    called = []
    run, _ = _run(db, world, path, sections=[engine.Section("x", lambda ctx: called.append(1))])
    assert run.status == "stopped"
    assert "tbl_InventedExtra" in run.stop_reason and "3" in run.stop_reason
    assert called == []
    assert db.scalar(select(func.count()).select_from(LegacyRecord)) == 0
    assert run.inventory["tables"]["tbl_InventedExtra"]["class"] == "unmapped"


def test_unmapped_table_without_rows_does_not_stop(db, world, tmp_path):
    path = fake_source.build(tmp_path / "s.db", extra_tables={"tbl_InventedEmpty": []})
    run, _ = _run(db, world, path)
    assert run.status == "succeeded", run.stop_reason


def test_empty_table_that_has_rows_stops(db, world, tmp_path):
    path = fake_source.build(tmp_path / "s.db", empty_rows={"tbl_Booking": 2})
    run, _ = _run(db, world, path)
    assert run.status == "stopped"
    assert "tbl_Booking" in run.stop_reason


def test_framework_table_with_rows_does_not_stop(db, world, source):
    run, readers = _run(db, world, source)
    assert run.status == "succeeded", run.stop_reason
    assert run.inventory["tables"]["aspnet_SchemaVersions"] == {"rows": 1, "class": "framework"}
    assert not any(t.lower().startswith("aspnet_") for t, _ in readers[0].selects)


def test_registry_table_missing_from_source_is_reported_not_a_stop(db, world, tmp_path):
    path = fake_source.build(tmp_path / "s.db", drop=("Tbl_Godown",))
    run, _ = _run(db, world, path)
    assert run.status == "succeeded"
    assert "Tbl_Godown" in run.inventory["missing"]


def test_table_names_compare_without_regard_to_case(db, world, tmp_path):
    rows = {"TBL_DEPARTMENT": fake_source.ROWS["Tbl_Department"]}
    path = fake_source.build(tmp_path / "s.db", rows=rows, drop=("Tbl_Department",))
    run, _ = _run(db, world, path)
    assert run.status == "succeeded", run.stop_reason


# --- AC2: column dispositions ----------------------------------------------------------------


def test_every_a1_table_has_dispositions_and_a_key():
    a1 = [n for n, s in inventory.DATA_TABLES if s.startswith("9.13.")]
    assert sorted(colreg.COLUMNS, key=str.lower) == sorted(a1, key=str.lower)
    for table, cols in colreg.COLUMNS.items():
        lower = [c.lower() for c in cols]
        assert len(lower) == len(set(lower)), table
        key = colreg.KEYS[table]
        assert key and all(k.lower() in lower for k in key), table
    assert colreg.COLUMNS["tbl_Login"]["password"].kind == "secret"
    assert colreg.COLUMNS["Tbl_ApiSettings"]["apikey"].kind == "secret"


def test_column_without_disposition_stops_naming_table_and_column(db, world, tmp_path):
    hospital = [{**fake_source.ROWS["tbl_Hospital"][0], "inventedcolumn": "x"}]
    path = fake_source.build(tmp_path / "s.db", rows={"tbl_Hospital": hospital})
    called = []
    run, _ = _run(db, world, path, sections=[engine.Section("x", lambda ctx: called.append(1))])
    assert run.status == "stopped"
    assert "tbl_Hospital.inventedcolumn" in run.stop_reason
    assert called == []
    assert db.scalar(select(func.count()).select_from(LegacyRecord)) == 0


def test_history_table_columns_are_not_checked_by_f05(db, world, tmp_path):
    patients = [{**fake_source.ROWS["Tbl_Patient"][0], "inventedhistorycolumn": "x"}]
    path = fake_source.build(tmp_path / "s.db", rows={"Tbl_Patient": patients})
    run, _ = _run(db, world, path)
    assert run.status == "succeeded", run.stop_reason


def test_registry_column_absent_from_source_is_accepted(db, world, tmp_path):
    login = [{k: v for k, v in fake_source.ROWS["tbl_Login"][0].items() if k != "password"}]
    path = fake_source.build(tmp_path / "s.db", rows={"tbl_Login": login})
    run, _ = _run(db, world, path)
    assert run.status == "succeeded", run.stop_reason


# --- AC3: dry run, stopped run, one run at a time ---------------------------------------------


def test_dry_run_leaves_only_its_run_record(db, world, source):
    before = _table_counts(db)
    audit_before = db.scalar(select(func.max(AuditLog.id))) or 0
    run, _ = _run(db, world, source, kind="dry", sections=[*engine.SECTIONS, _gender_section()])
    assert run.status == "rolled_back"
    after = _table_counts(db)
    changed = {t: (before[t], after[t]) for t in before if before[t] != after[t] and t != "audit_log"}
    assert changed == {}
    new_audit = db.scalars(select(AuditLog).where(AuditLog.id > audit_before)).all()
    assert new_audit and {a.table_name for a in new_audit} == {"migration_run"}
    # The report survives: counts of what the dry run did.
    assert run.counts["tables"]["Tbl_InventedGender"]["added"] == 1
    assert run.counts["tables"]["tbl_Hospital"]["archived"] == 1
    assert db.get(MigrationRun, run.id) is not None


def test_stop_in_the_middle_of_a_section_keeps_nothing(db, world, source):
    def stop(ctx):
        raise engine.RunStopped("invented stop in Tbl_InventedGender")

    before = _table_counts(db)
    run, _ = _run(
        db, world, source, sections=[*engine.SECTIONS, _gender_section(), engine.Section("s", stop)]
    )
    assert run.status == "stopped"
    assert run.stop_reason == "invented stop in Tbl_InventedGender"
    after = _table_counts(db)
    assert {t for t in before if before[t] != after[t]} <= {"audit_log"}
    assert run.finished_at is not None


@pytest.fixture
def other_connection(engine):
    conn = engine.connect()
    try:
        yield conn
    finally:
        conn.close()


def test_second_concurrent_run_for_the_organisation_is_refused(db, world, source, other_connection):
    org_id = world.organisation.id
    other_connection.execute(
        text("SELECT pg_advisory_lock(:ns, :org)"), {"ns": engine.LOCK_NAMESPACE, "org": org_id}
    )
    try:
        runs_before = db.scalar(select(func.count()).select_from(MigrationRun))
        with pytest.raises(engine.RunRefused):
            _run(db, world, source)
        assert db.scalar(select(func.count()).select_from(MigrationRun)) == runs_before
    finally:
        other_connection.execute(
            text("SELECT pg_advisory_unlock(:ns, :org)"), {"ns": engine.LOCK_NAMESPACE, "org": org_id}
        )
    run, _ = _run(db, world, source)
    assert run.status == "succeeded"


# --- AC4: the command, the reader and what reaches output ------------------------------------


def _command(db, world, path, *, username=None, environ=None, read_only=True, **kw):
    seen: list[str] = []

    def factory(connection_string):
        seen.append(connection_string)
        return fake_source.reader(path, read_only=read_only)

    code, lines = run_command(
        db,
        kind=kw.pop("kind", "trial"),
        organisation_code=world.organisation.code,
        operator_username=username or world.users["admin"].username,
        environ={ENV_VAR: CONN} if environ is None else environ,
        reader_factory=factory,
        **kw,
    )
    return code, lines, seen


def _runs(db) -> int:
    return db.scalar(select(func.count()).select_from(MigrationRun))


def test_command_refuses_without_the_source_variable(db, world, source):
    code, lines, seen = _command(db, world, source, environ={})
    assert code != 0 and seen == [] and _runs(db) == 0
    assert any(ENV_VAR in line for line in lines)
    code, lines, seen = _command(db, world, source, environ={ENV_VAR: "   "})
    assert code != 0 and seen == [] and _runs(db) == 0


def test_command_refuses_an_operator_without_migration_manage(db, world, source):
    desk = next(u for k, u in world.users.items() if k.startswith("desk_"))
    code, lines, seen = _command(db, world, source, username=desk.username)
    assert code != 0 and seen == [] and _runs(db) == 0
    code, lines, seen = _command(db, world, source, username="invented.nobody")
    assert code != 0 and seen == [] and _runs(db) == 0


def test_command_refuses_an_operator_of_another_organisation(db, world, other_world, source):
    code, _, seen = _command(db, world, source, username=other_world.users["admin"].username)
    assert code != 0 and seen == [] and _runs(db) == 0


def test_command_refuses_a_writable_source(db, world, source):
    code, lines, seen = _command(db, world, source, read_only=False)
    assert code != 0 and seen == [CONN]
    run = db.scalars(select(MigrationRun)).one()
    assert run.status == "stopped" and "writable" in run.stop_reason
    assert db.scalar(select(func.count()).select_from(LegacyRecord)) == 0


def test_final_run_needs_confirmation(db, world, source):
    code, lines, seen = _command(db, world, source, kind="final")
    assert code != 0 and seen == [] and _runs(db) == 0
    code, lines, seen = _command(db, world, source, kind="final", confirm_final=True)
    assert code == 0, lines


def test_command_runs_and_never_shows_the_connection_string(db, world, source, caplog):
    caplog.set_level(logging.DEBUG)
    code, lines, seen = _command(db, world, source, source_label="Invented copy 1")
    assert code == 0, lines
    assert seen == [CONN]
    run = db.scalars(select(MigrationRun)).one()
    assert run.status == "succeeded" and run.source_label == "Invented copy 1"
    stored = json.dumps([run.inventory, run.counts, run.issues, run.stop_reason, run.source_label])
    audit = json.dumps(
        [[a.after, a.before, a.description] for a in db.scalars(select(AuditLog))], default=str
    )
    for where in ("\n".join(lines), caplog.text, stored, audit):
        assert "SENTINEL-CONN-5521" not in where
        assert "Invented Skin Studio" not in where  # counts only (REQ-MIG-110)
    assert any("tbl_Hospital" in line for line in lines)


def test_connection_failure_names_only_the_error_class(db, world):
    def failing(connection_string, **kw):
        raise RuntimeError(f"login failed for {connection_string}")

    with pytest.raises(SourceUnavailable) as caught:
        OdbcReader(CONN, connect=failing)
    assert "SENTINEL-CONN-5521" not in str(caught.value)
    assert "RuntimeError" in str(caught.value)


def test_command_reports_a_connection_failure_without_the_string(db, world, caplog):
    def factory(connection_string):
        return OdbcReader(connection_string, connect=lambda *a, **k: (_ for _ in ()).throw(OSError(CONN)))

    code, lines = run_command(
        db,
        kind="trial",
        organisation_code=world.organisation.code,
        operator_username=world.users["admin"].username,
        environ={ENV_VAR: CONN},
        reader_factory=factory,
    )
    assert code != 0
    run = db.scalars(select(MigrationRun)).one()
    assert run.status == "stopped" and "OSError" in run.stop_reason
    assert "SENTINEL-CONN-5521" not in "\n".join(lines) + caplog.text + run.stop_reason


def test_reader_refuses_anything_but_a_select_it_built(source, tmp_path):
    reader = fake_source.reader(source)
    other = fake_source.reader(source)
    with pytest.raises(ReaderRefused):
        reader._execute("DELETE FROM [tbl_Hospital]")
    with pytest.raises(ReaderRefused):
        reader._execute(other._build("SELECT 1"))
    with pytest.raises(ReaderRefused):
        reader._execute(reader._build("DELETE FROM [tbl_Hospital]"))
    with pytest.raises(ReaderRefused):
        list(reader.rows("tbl_NoSuchTable", ["id"]))
    with pytest.raises(ReaderRefused):
        list(reader.rows("tbl_Hospital", ["projectname] FROM [tbl_Login]; --"]))
    with pytest.raises(ReaderRefused):
        list(reader.rows("tbl_Hospital", []))
    assert reader.tables()["tbl_Hospital"] == 1
    assert [r["projectid"] for r in reader.rows("TBL_HOSPITAL", ["PROJECTID"])] == [1]
    assert reader.selects == [("tbl_Hospital", ("projectid",))]
    reader.close()
    other.close()


class _StubCursor:
    def __init__(self, conn):
        self.conn = conn
        self.result: list[tuple[Any, ...]] = []

    def execute(self, sql, *params):
        self.conn.statements.append((sql, params))
        self.result = self.conn.answer(sql)

    def fetchall(self):
        return self.result

    def fetchmany(self, n):
        out, self.result = self.result[:n], self.result[n:]
        return out

    def close(self):
        pass


class _StubConnection:
    """Stands for a SQL Server login. ``writable``: write permission at the database level;
    ``schema_grants`` / ``table_grants``: schemas or tables (and views) on which the login was
    granted ``schema_permission`` / ``table_permission``. The grant count is answered only when the
    reader's statement asks about that securable class with that permission."""

    def __init__(
        self,
        updateability="READ_WRITE",
        writable=0,
        schema_grants=0,
        table_grants=0,
        schema_permission="INSERT",
        table_permission="INSERT",
    ):
        self.statements: list[tuple[str, tuple[Any, ...]]] = []
        self.updateability, self.writable = updateability, writable
        self.schema_grants, self.table_grants = schema_grants, table_grants
        self.schema_permission, self.table_permission = schema_permission, table_permission
        self.committed = False

    def answer(self, sql):
        if "'OBJECT'" in sql or "'SCHEMA'" in sql:
            asks_table = f"'OBJECT', '{self.table_permission}')" in sql
            asks_schema = f"'SCHEMA', '{self.schema_permission}')" in sql
            granted = (self.table_grants if asks_table else 0) + (self.schema_grants if asks_schema else 0)
            return [(granted,)]
        if "INFORMATION_SCHEMA.TABLES" in sql:
            return [("tbl_Hospital",)]
        if sql.startswith("SELECT COUNT(*)"):
            return [(1,)]
        if "INFORMATION_SCHEMA.COLUMNS" in sql:
            return [("projectid",), ("projectname",)]
        if "Updateability" in sql:
            return [(self.updateability,)]
        if "HAS_PERMS_BY_NAME" in sql:
            return [(self.writable,)]
        return [(1, "Invented")]

    def cursor(self):
        return _StubCursor(self)

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


def test_odbc_reader_sql_text_and_read_only_check():
    calls = []

    def connect(conn_str, **kw):
        calls.append((conn_str, kw))
        return stub

    stub = _StubConnection(updateability="READ_ONLY")
    reader = OdbcReader("Driver={Invented};Server=x", connect=connect)
    assert "ApplicationIntent=ReadOnly" in calls[0][0] and calls[0][1].get("readonly") is True
    assert reader.check_read_only() is True
    assert list(reader.rows("tbl_hospital", ["projectid", "projectname"])) == [
        {"projectid": 1, "projectname": "Invented"}
    ]
    sqls = [s for s, _ in stub.statements]
    assert "SELECT [projectid], [projectname] FROM [tbl_Hospital]" in sqls
    assert all(s.startswith("SELECT ") for s in sqls)
    assert ("tbl_Hospital",) in [p for s, p in stub.statements if "COLUMNS" in s]
    reader.close()
    assert stub.committed is False

    stub = _StubConnection(updateability="READ_WRITE", writable=1)
    assert OdbcReader("Driver={Invented}", connect=connect).check_read_only() is False
    # A read-write database is accepted only when the login can write nowhere: not at the
    # database level, not on a schema, not on a table or view.
    stub = _StubConnection(updateability="READ_WRITE")
    assert OdbcReader("Driver={Invented}", connect=connect).check_read_only() is True
    grants = [s for s, _ in stub.statements if "'OBJECT'" in s]
    assert len(grants) == 1 and "'SCHEMA'" in grants[0] and grants[0].startswith("SELECT ")


# Grants that let a login change or take over a table or view (review F1, correction 2): ALTER
# (change its definition, disable its triggers), CONTROL (every permission on it) and TAKE OWNERSHIP
# (become its owner, then write it), besides INSERT, UPDATE and DELETE.
OBJECT_GRANTS = ("INSERT", "UPDATE", "DELETE", "ALTER", "CONTROL", "TAKE OWNERSHIP")
SCHEMA_GRANTS = ("INSERT", "UPDATE", "DELETE", "ALTER", "CONTROL")


@pytest.mark.parametrize(
    "grant",
    [
        {"schema_grants": 1},
        {"table_grants": 1},
        {"table_grants": 3, "schema_grants": 1},
        *({"table_grants": 1, "table_permission": p} for p in OBJECT_GRANTS),
        *({"schema_grants": 1, "schema_permission": p} for p in SCHEMA_GRANTS),
    ],
)
def test_odbc_reader_refuses_a_login_with_schema_or_table_write_grants(grant):
    stub = _StubConnection(updateability="READ_WRITE", writable=0, **grant)
    assert OdbcReader("Driver={Invented}", connect=lambda *a, **k: stub).check_read_only() is False
    # The database itself being READ_ONLY makes any grant harmless.
    stub = _StubConnection(updateability="READ_ONLY", writable=0, **grant)
    assert OdbcReader("Driver={Invented}", connect=lambda *a, **k: stub).check_read_only() is True


@pytest.mark.parametrize(
    "grant",
    [
        {"schema_grants": 1},
        {"table_grants": 1},
        {"table_grants": 1, "table_permission": "ALTER"},
        {"table_grants": 1, "table_permission": "CONTROL"},
        {"table_grants": 1, "table_permission": "TAKE OWNERSHIP"},
    ],
)
def test_run_stops_against_a_source_with_schema_or_table_write_grants(db, world, grant):
    stub = _StubConnection(updateability="READ_WRITE", writable=0, **grant)
    code, lines = run_command(
        db,
        kind="trial",
        organisation_code=world.organisation.code,
        operator_username=world.users["admin"].username,
        environ={ENV_VAR: CONN},
        reader_factory=lambda conn: OdbcReader(conn, connect=lambda *a, **k: stub),
    )
    assert code != 0
    run = db.scalars(select(MigrationRun)).one()
    assert run.status == "stopped" and "writable" in run.stop_reason
    assert run.inventory is None
    assert db.scalar(select(func.count()).select_from(LegacyRecord)) == 0
    assert not any("tbl_Hospital" in s and "COUNT" in s for s, _ in stub.statements)


def test_unique_violation_is_reported_by_constraint_name_only(db, world, source, caplog):
    caplog.set_level(logging.DEBUG)

    def load(ctx):
        engine.upsert_by_legacy(ctx, Gender, "Tbl_InventedGender", 1, {"name": "Invented Duplicate 4417"})
        engine.upsert_by_legacy(ctx, Gender, "Tbl_InventedGender", 2, {"name": "Invented Duplicate 4417"})

    run, _ = _run(db, world, source, sections=[engine.Section("dup", load)])
    assert run.status == "failed"
    assert "uq_gender_name" in run.stop_reason
    stored = json.dumps([run.stop_reason, run.counts, run.issues])
    assert "Invented Duplicate 4417" not in stored + caplog.text
    assert db.scalar(select(func.count()).select_from(Gender).where(Gender.name.like("Invented Dup%"))) == 0


def test_secret_columns_are_never_selected_or_archived_by_a_trial(db, world, source, caplog):
    caplog.set_level(logging.DEBUG)
    run, readers = _run(db, world, source)
    assert run.status == "succeeded"
    selected = {(t.lower(), c.lower()) for t, cols in readers[0].selects for c in cols}
    assert ("tbl_login", "password") not in selected and ("tbl_apisettings", "apikey") not in selected
    records = db.scalars(select(LegacyRecord)).all()
    login = next(r for r in records if r.legacy_table == "tbl_Login")
    assert (
        login.legacy_id == "7" and "password" not in login.data and login.data["username"] == "invented.user"
    )
    api = next(r for r in records if r.legacy_table == "Tbl_ApiSettings")
    assert "apikey" not in api.data
    dump = json.dumps([r.data for r in records]) + json.dumps([run.counts, run.issues]) + caplog.text
    assert fake_source.PASSWORD_SENTINEL not in dump and fake_source.API_KEY_SENTINEL not in dump


def test_run_is_audited_by_event(db, world, source):
    run, _ = _run(db, world, source)
    event = db.scalars(
        select(AuditLog).where(AuditLog.action == "migration.run", AuditLog.record_id == str(run.id))
    ).one()
    assert event.user_id == world.users["admin"].id
    assert event.organisation_id == world.organisation.id
    assert event.after["kind"] == "trial" and event.after["status"] == "succeeded"


# --- AC5: upsert by legacy key ----------------------------------------------------------------


def test_migration_map_and_legacy_record_upsert_by_legacy_key(db, world, source):
    first, _ = _run(db, world, source, sections=[*engine.SECTIONS, _gender_section()])
    assert first.counts["tables"]["Tbl_InventedGender"]["added"] == 1
    gender = db.scalars(select(Gender).where(Gender.legacy_table == "Tbl_InventedGender")).one()
    assert (gender.legacy_source, gender.legacy_id, gender.is_active) == ("medica360", "1", True)
    maps = db.scalars(select(MigrationMap)).all()
    assert [(m.legacy_table, m.legacy_key, m.target_table, m.target_id) for m in maps] == [
        ("Tbl_InventedGender", "1", "gender", gender.id)
    ]
    records = db.scalar(select(func.count()).select_from(LegacyRecord))
    assert records == sum(len(v) for k, v in fake_source.ROWS.items() if colreg.COLUMNS.get(k))

    second, _ = _run(db, world, source, sections=[*engine.SECTIONS, _gender_section()])
    assert second.counts["tables"]["Tbl_InventedGender"] == {"unchanged": 1}
    assert second.counts["tables"]["tbl_Hospital"]["archived_unchanged"] == 1
    assert db.scalar(select(func.count()).select_from(LegacyRecord)) == records
    assert db.scalar(select(func.count()).select_from(MigrationMap)) == 1
    assert second.masters_changed is False
    assert engine.resolve_in(db, world.organisation.id, "Tbl_InventedGender", 1, "gender") == gender.id

    third, _ = _run(db, world, source, sections=[*engine.SECTIONS, _gender_section(name="Invented Gender Y")])
    assert third.counts["tables"]["Tbl_InventedGender"] == {"updated": 1}
    assert third.masters_changed is True
    db.refresh(gender)
    assert gender.name == "Invented Gender Y"
    assert db.scalar(select(func.count()).select_from(Gender).where(Gender.legacy_table.isnot(None))) == 1
    assert db.scalars(select(MigrationMap)).one().last_run_id == third.id


def test_a_changed_source_row_updates_its_legacy_record(db, world, tmp_path):
    path = fake_source.build(tmp_path / "a.db")
    _run(db, world, path)
    changed = [{**fake_source.ROWS["Tbl_Department"][0], "department": "Invented Renamed"}]
    path2 = fake_source.build(tmp_path / "b.db", rows={"Tbl_Department": changed})
    run, _ = _run(db, world, path2)
    assert run.counts["tables"]["Tbl_Department"]["archived_updated"] == 1
    rec = db.scalars(
        select(LegacyRecord).where(
            LegacyRecord.legacy_table == "Tbl_Department", LegacyRecord.legacy_id == "1"
        )
    ).one()
    assert rec.data["department"] == "Invented Renamed" and rec.run_id == run.id


def test_legacy_master_is_created_inactive_once(db, world, source):
    made = []

    def load(ctx):
        made.append(
            engine.ensure_legacy_master(ctx, Gender, "Tbl_InventedGender", "G9", {"name": "Invented Gone"})
        )

    run, _ = _run(db, world, source, sections=[engine.Section("legacy", load)])
    assert made[0].is_active is False
    assert run.issues == [
        {
            "table": "Tbl_InventedGender",
            "legacy_id": "G9",
            "target_table": "gender",
            "target_id": made[0].id,
            "rule": "legacy_master_created",
            "field": None,
        }
    ]
    _run(db, world, source, sections=[engine.Section("legacy", load)])
    assert made[1].id == made[0].id


def test_migration_tables_exist(engine):  # the pytest fixture: the test database
    names = set(inspect(engine).get_table_names())
    assert {
        "migration_run",
        "migration_map",
        "migration_value_map",
        "legacy_record",
        "master_review_signoff",
    } <= names


# --- Value maps (mechanism, on one invented kind) ----------------------------------------------

GENDER_KIND = ValueMapKind(
    code="gender",
    sources=(("Tbl_Patient", "gender"),),
    target_model=Gender,
    empty_as="Not stated",
)


def test_value_map_reads_distinct_values_proposes_and_resolves(db, world, source):
    male = Gender(organisation_id=world.organisation.id, name="MALE", is_active=True)
    db.add(male)
    db.flush()
    results: dict[str, Any] = {}

    def load(ctx):
        results["counts"] = build_value_map(ctx, GENDER_KIND)
        results["female"] = resolve_value(ctx, "gender", " FEMALE")
        results["empty"] = resolve_value(ctx, "gender", None)

    run, readers = _run(db, world, source, sections=[engine.Section("vm", load)])
    assert run.status == "succeeded", run.stop_reason
    assert [s for s in readers[0].selects if s[0] == "Tbl_Patient"] == [("Tbl_Patient", ("DISTINCT gender",))]
    maps = {m.old_value_key: m for m in db.scalars(select(MigrationValueMap))}
    assert set(maps) == {"female", "male", "", "invented other"}
    assert maps["female"].row_count == 2 and maps["male"].row_count == 2
    assert (maps["male"].target_id, maps["male"].proposed_by) == (male.id, "rule")
    female = db.get(Gender, maps["female"].target_id)
    assert female.name == "Female" and maps["female"].proposed_by == "created"
    assert db.get(Gender, maps[""].target_id).name == "Not stated"
    assert maps["female"].source == "Tbl_Patient.gender" and maps["female"].target_table == "gender"
    assert results["female"] == female.id and results["empty"] == maps[""].target_id
    assert run.counts["value_maps"]["gender"] == {"values": 4, "proposed": 1, "created": 3}
    assert run.masters_changed is True

    # The clinic reviews one value; a later run keeps its choice and only refreshes the count.
    other = maps["invented other"]
    other.target_id, other.reviewed_at, other.reviewed_by = male.id, run.finished_at, world.users["admin"].id
    db.flush()
    second, _ = _run(db, world, source, sections=[engine.Section("vm", load)])
    db.refresh(other)
    assert other.target_id == male.id and other.proposed_by == "created"
    assert db.scalar(select(func.count()).select_from(MigrationValueMap)) == 4
    assert second.counts["value_maps"]["gender"] == {"values": 4, "unchanged": 4}
    assert second.masters_changed is False


# --- Permissions and the command line ---------------------------------------------------------


def test_migration_permissions_are_declared():
    assert PERMISSIONS["migration.view"][0] == "migration"
    assert PERMISSIONS["migration.manage"][0] == "migration"
    assert set(DEFAULT_ROLES["migration.view"]) == {"admin", "manager"}
    assert DEFAULT_ROLES["migration.manage"] == ("admin",)
    assert MODULE_TITLES["migration"] == "Migration"


def test_cli_migrate_refuses_without_the_variable_before_touching_the_database(monkeypatch, capsys):
    from app import cli

    monkeypatch.delenv(ENV_VAR, raising=False)
    monkeypatch.setattr(cli, "get_sessionmaker", lambda: pytest.fail("the database was opened"))
    code = cli.main(["migrate", "--kind", "trial", "--organisation", "ORGA", "--operator", "invented"])
    assert code != 0
    assert ENV_VAR in capsys.readouterr().out
