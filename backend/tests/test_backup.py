"""Backup command (F-01-T09 part a; PRD req. 12; tech spec Testing 1-3, 8 (manifest part) and 9).

pg_dump reads only committed data, so these tests commit invented data from the synthetic generator
through their own session and empty every table again afterwards (the test database holds no
committed rows between tests). PostgreSQL client programs are found through PG_BIN_DIR (empty means
PATH), as in the application.
"""

import hashlib
import importlib
import json
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core import settings_stub
from app.core.config import get_settings
from app.devdata.synthetic import Synthetic
from app.modules.access.models import UserBranch
from app.modules.org.models import Organisation
from tests.conftest import PASSWORD, TEST_URI

SET_NAME = re.compile(r"^\d{8}-\d{6}$")
T0 = datetime(2026, 12, 1, 2, 0, 0, tzinfo=UTC)


def _ops() -> ModuleType:
    # Imported inside the tests so a missing module fails each test, not the collection.
    return importlib.import_module("app.ops.backup")


def _tables(conn) -> list[tuple[str, str]]:
    rows = conn.execute(
        text(
            "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
            "AND n.nspname NOT LIKE 'pg\\_%' ORDER BY 1, 2"
        )
    )
    return [(r[0], r[1]) for r in rows]


def _live_counts(engine) -> dict[str, int]:
    with engine.connect() as conn:
        counts = {}
        for schema, table in _tables(conn):
            name = table if schema == "public" else f"{schema}.{table}"
            sql = f'SELECT count(*) FROM "{schema}"."{table}"'  # noqa: S608 - catalogue names
            counts[name] = conn.execute(text(sql)).scalar_one()
        return counts


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def committed(engine):
    """Invented data committed to the test database; every table emptied again afterwards."""
    with Session(bind=engine, expire_on_commit=False) as s:
        world = Synthetic(s, seed=7).world("BKP", password=PASSWORD, branch_count=2)
        s.commit()
    yield world
    with engine.begin() as conn:
        names = [f'"{sc}"."{t}"' for sc, t in _tables(conn) if t != "alembic_version"]
        conn.execute(text(f"TRUNCATE {', '.join(names)} RESTART IDENTITY CASCADE"))


@pytest.fixture
def stored_files(tmp_path) -> Path:
    root = tmp_path / "storage"
    (root / "1" / "ab").mkdir(parents=True)
    (root / "1" / "ab" / "invented-photo.jpg").write_bytes(b"\xff\xd8 invented image bytes" * 50)
    (root / "2").mkdir()
    (root / "2" / "report.pdf").write_bytes(b"%PDF-1.4 invented report")
    (root / "empty.bin").write_bytes(b"")
    return root


@pytest.fixture
def cli_env(monkeypatch, tmp_path, stored_files):
    backups = tmp_path / "backups"
    monkeypatch.setenv("BACKUP_DIR", str(backups))
    monkeypatch.setenv("FILE_STORAGE_DIR", str(stored_files))
    get_settings.cache_clear()
    yield backups
    get_settings.cache_clear()


def _sets(backups: Path) -> list[str]:
    return sorted(p.name for p in backups.iterdir() if SET_NAME.match(p.name))


def _fail_pg_dump(monkeypatch) -> None:
    """Make the real pg_dump exit non-zero by giving it an option it does not know."""
    ops = _ops()
    real = ops.pg_dump_command

    def failing(*args, **kwargs):
        return [*real(*args, **kwargs), "--no-such-option-for-this-test"]

    monkeypatch.setattr(ops, "pg_dump_command", failing)


# 1 / AC1, AC5 ----------------------------------------------------------------------------------


def test_backup_writes_a_complete_set_matching_the_database_and_files(
    engine, committed, stored_files, cli_env, capsys
):
    from app.cli import main

    assert main(["backup"]) == 0
    out = capsys.readouterr()

    sets = _sets(cli_env)
    assert len(sets) == 1 and not list(cli_env.glob("*.partial"))
    folder = cli_env / sets[0]
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["format_version"] == 1
    assert manifest["database"] == TEST_URI.rsplit("/", 1)[-1]
    assert manifest["server_version"] and manifest["pg_dump_version"].startswith("pg_dump")
    created = datetime.fromisoformat(manifest["created_at"])
    assert created.utcoffset() == timedelta(0) and created.strftime("%Y%m%d-%H%M%S") == sets[0]
    with engine.connect() as conn:
        revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert manifest["alembic_revision"] == revision

    live = _live_counts(engine)
    assert manifest["tables"] == live
    assert live["organisation"] == 1 and live["app_user"] == 3  # the invented data is in the set

    dump = folder / "database.dump"
    assert dump.stat().st_size > 0 and manifest["dump_sha256"] == _sha256(dump)
    assert dump.read_bytes()[:5] == b"PGDMP"  # custom format

    expected = sorted(
        (p.relative_to(stored_files).as_posix(), p.stat().st_size, _sha256(p))
        for p in stored_files.rglob("*")
        if p.is_file()
    )
    assert len(expected) == 3
    assert sorted((e["path"], e["size"], e["sha256"]) for e in manifest["files"]) == expected
    for entry in manifest["files"]:
        copy = folder / "files" / entry["path"]
        assert copy.stat().st_size == entry["size"] and _sha256(copy) == entry["sha256"]

    # AC5: the output shows counts and checksums, never row contents.
    printed = out.out + out.err
    assert manifest["dump_sha256"] in printed
    for user in committed.users.values():
        assert user.username not in printed and user.full_name not in printed
        assert user.mobile not in printed and user.password_hash not in printed
    assert committed.organisation.name not in printed


# 2 / AC2 ---------------------------------------------------------------------------------------


def test_failing_pg_dump_leaves_only_a_partial_folder_and_exits_non_zero(
    committed, cli_env, monkeypatch, capsys
):
    from app.cli import main

    ops = _ops()
    ops.run_backup(now=T0)  # an older complete set that must survive
    _fail_pg_dump(monkeypatch)

    assert main(["backup"]) != 0
    assert _sets(cli_env) == [T0.strftime("%Y%m%d-%H%M%S")]
    partials = list(cli_env.glob("*.partial"))
    assert len(partials) == 1 and not (partials[0] / "manifest.json").exists()
    assert "failed" in capsys.readouterr().err.lower()


def test_failing_pg_dump_raises_from_the_backup_function(committed, cli_env, monkeypatch):
    ops = _ops()
    _fail_pg_dump(monkeypatch)
    with pytest.raises(ops.BackupError):
        ops.run_backup(now=T0)
    assert _sets(cli_env) == []


# 3 / AC3, AC4 ----------------------------------------------------------------------------------


def test_keep_sets_comes_from_the_settings_with_default_14():
    assert settings_stub.get_setting("backup.keep_sets") == 14


def test_fourth_backup_with_keep_three_removes_exactly_the_oldest_set(committed, cli_env, monkeypatch):
    ops = _ops()
    monkeypatch.setitem(settings_stub.DEFAULTS, "backup.keep_sets", 3)
    cli_env.mkdir(parents=True)
    unrelated = cli_env / "notes"
    unrelated.mkdir()
    fresh_partial = cli_env / (T0 + timedelta(hours=5)).strftime("%Y%m%d-%H%M%S.partial")
    fresh_partial.mkdir()
    stale_partial = cli_env / (T0 - timedelta(days=2)).strftime("%Y%m%d-%H%M%S.partial")
    stale_partial.mkdir()

    names = []
    for i in range(3):
        when = T0 + timedelta(hours=i)
        ops.run_backup(now=when)
        names.append(when.strftime("%Y%m%d-%H%M%S"))
    assert _sets(cli_env) == names

    fourth = T0 + timedelta(days=1, hours=3)
    result = ops.run_backup(now=fourth)
    names.append(fourth.strftime("%Y%m%d-%H%M%S"))

    assert _sets(cli_env) == names[1:]
    assert [p.name for p in result.removed_sets] == [names[0]]
    assert unrelated.exists() and fresh_partial.exists()
    assert not stale_partial.exists()  # a .partial older than one day is removed


# 8 / AC7 ---------------------------------------------------------------------------------------


def test_manifest_counts_describe_the_snapshot_not_writes_made_during_the_backup(engine, committed, cli_env):
    ops = _ops()
    before = _live_counts(engine)
    with engine.connect() as conn:
        revision_before = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()

    def write_from_a_second_connection() -> None:
        with Session(bind=engine) as s:
            s.add(Organisation(code="BKW", name="Invented Writes During Backup"))
            s.delete(s.query(UserBranch).first())
            s.commit()

    result = ops.run_backup(now=T0, after_snapshot=write_from_a_second_connection)

    after = _live_counts(engine)
    assert after["organisation"] == before["organisation"] + 1
    assert after["user_branch"] == before["user_branch"] - 1
    assert result.manifest["tables"] == before
    assert result.manifest["alembic_revision"] == revision_before


# 9 / AC8 ---------------------------------------------------------------------------------------


def _backup_connections(engine) -> list[tuple[str, str]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT application_name, coalesce(state, '') FROM pg_stat_activity "
                "WHERE datname = current_database() AND pid <> pg_backend_pid() "
                "AND (application_name = :app OR state LIKE 'idle in transaction%')"
            ),
            {"app": _ops().APPLICATION_NAME},
        )
        return [(r[0], r[1]) for r in rows]


def test_no_backup_connection_is_left_open_after_a_failing_pg_dump(engine, committed, cli_env, monkeypatch):
    ops = _ops()
    seen_during: list[list[tuple[str, str]]] = []
    _fail_pg_dump(monkeypatch)

    with pytest.raises(ops.BackupError):
        ops.run_backup(now=T0, after_snapshot=lambda: seen_during.append(_backup_connections(engine)))

    # The snapshot transaction was really open while the backup ran ...
    assert (ops.APPLICATION_NAME, "idle in transaction") in seen_during[0]
    # ... and nothing of it is left afterwards (a closed backend can take a moment to leave the view).
    deadline = time.monotonic() + 5
    while _backup_connections(engine) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert _backup_connections(engine) == []
