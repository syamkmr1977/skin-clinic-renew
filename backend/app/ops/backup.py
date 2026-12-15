"""Backup of the database and the private file storage (F-01-T09 part a; PRD req. 12; REQ-NFR-009).

A backup writes one dated set, BACKUP_DIR/<UTC yyyymmdd-hhmmss>/, first as <name>.partial and
renamed only when complete:

    database.dump    pg_dump --format=custom --no-owner --no-privileges
    files/           a copy of FILE_STORAGE_DIR
    manifest.json    what the set holds (format_version 1; read by restore and restore-check)

The dump and the manifest describe one snapshot: one connection opens a REPEATABLE READ, READ ONLY
transaction, exports its snapshot, reads every table's row count and the Alembic revision inside it,
and pg_dump runs with --snapshot while the transaction stays open. Writes are not paused. The file
entries are taken from the copied files themselves.

After a complete set, sets beyond the setting backup.keep_sets are removed oldest first, and
.partial folders older than one day are removed. Nothing here prints or stores row contents: only
counts and checksums (inv#7, inv#8).

TEMPORARY BRIDGE (until F-23): the file storage is read directly as a local folder; the
object-storage driver will be backed up by its provider.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess  # noqa: S404 - runs the PostgreSQL client programs with fixed arguments
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, create_engine, make_url, text
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.db import _normalise
from app.core.settings_stub import get_setting

FORMAT_VERSION = 1
APPLICATION_NAME = "renew-backup"
SET_FORMAT = "%Y%m%d-%H%M%S"
SET_NAME = re.compile(r"^\d{8}-\d{6}$")
PARTIAL_SUFFIX = ".partial"
PARTIAL_MAX_AGE = timedelta(days=1)
DUMP_NAME = "database.dump"
FILES_DIR = "files"
MANIFEST_NAME = "manifest.json"

_TABLES_SQL = text(
    "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
    "AND n.nspname NOT LIKE 'pg\\_%' ORDER BY 1, 2"
)


class BackupError(RuntimeError):
    """The backup did not complete; no complete set was written by this run."""


@dataclass
class BackupResult:
    path: Path
    manifest: dict[str, Any]
    removed_sets: list[Path] = field(default_factory=list)
    removed_partials: list[Path] = field(default_factory=list)


def pg_program(name: str, pg_bin_dir: str) -> str:
    """Full path of a PostgreSQL client program, from PG_BIN_DIR or (when empty) PATH."""
    found = shutil.which(name, path=pg_bin_dir) if pg_bin_dir else shutil.which(name)
    if not found:
        raise BackupError(f"{name} not found in {pg_bin_dir or 'PATH'}; set PG_BIN_DIR")
    return found


def libpq_target(database_uri: str) -> tuple[str, dict[str, str]]:
    """A libpq connection address without the password, and the environment that carries it."""
    url = make_url(_normalise(database_uri))
    env = dict(os.environ)
    if url.password is not None:
        env["PGPASSWORD"] = str(url.password)
    plain = url.set(drivername="postgresql", password=None)
    return plain.render_as_string(hide_password=False), env


def pg_dump_command(pg_dump: str, conninfo: str, snapshot: str, output: Path) -> list[str]:
    return [
        pg_dump,
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        f"--snapshot={snapshot}",
        f"--file={output}",
        f"--dbname={conninfo}",
    ]


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run(cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)  # noqa: S603


def _table_counts(conn: Connection) -> dict[str, int]:
    quote = conn.dialect.identifier_preparer.quote
    counts: dict[str, int] = {}
    for schema, table in conn.execute(_TABLES_SQL).all():
        name = table if schema == "public" else f"{schema}.{table}"
        sql = f"SELECT count(*) FROM {quote(schema)}.{quote(table)}"  # noqa: S608 - quoted catalogue names
        counts[name] = int(conn.execute(text(sql)).scalar_one())
    return counts


def _alembic_revision(conn: Connection) -> str | None:
    if conn.execute(text("SELECT to_regclass('public.alembic_version')")).scalar_one() is None:
        return None
    revisions = sorted(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
    return ",".join(revisions) or None


def _dump_in_one_snapshot(
    database_uri: str,
    pg_dump: str,
    output: Path,
    after_snapshot: Callable[[], None] | None,
) -> dict[str, Any]:
    """Run pg_dump on an exported snapshot and read the manifest's database facts inside it."""
    conninfo, env = libpq_target(database_uri)
    engine = create_engine(
        _normalise(database_uri),
        poolclass=NullPool,  # the connection really closes when the backup ends
        connect_args={"options": "-c timezone=UTC", "application_name": APPLICATION_NAME},
    )
    try:
        with engine.connect() as conn:
            conn.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True)
            trans = conn.begin()
            try:
                snapshot = str(conn.execute(text("SELECT pg_export_snapshot()")).scalar_one())
                isolation = conn.execute(text("SHOW transaction_isolation")).scalar_one()
                read_only = conn.execute(text("SHOW transaction_read_only")).scalar_one()
                if isolation != "repeatable read" or read_only != "on":
                    raise BackupError(f"snapshot transaction is {isolation}, read only {read_only}")
                if after_snapshot is not None:
                    after_snapshot()
                facts: dict[str, Any] = {
                    "database": conn.execute(text("SELECT current_database()")).scalar_one(),
                    "server_version": conn.execute(text("SHOW server_version")).scalar_one(),
                    "alembic_revision": _alembic_revision(conn),
                    "tables": _table_counts(conn),
                }
                done = _run(pg_dump_command(pg_dump, conninfo, snapshot, output), env)
                if done.returncode != 0:
                    detail = (done.stderr or "").strip().splitlines()[-3:]
                    raise BackupError(f"pg_dump exited with code {done.returncode}: {' | '.join(detail)}")
            finally:
                trans.rollback()  # read-only: nothing to commit; closes the snapshot in every outcome
    finally:
        engine.dispose()
    return facts


def _copy_files(source: Path, target: Path) -> list[dict[str, Any]]:
    if source.is_dir():
        shutil.copytree(source, target)
    else:
        target.mkdir()
    entries = [
        {"path": p.relative_to(target).as_posix(), "size": p.stat().st_size, "sha256": sha256_of(p)}
        for p in sorted(target.rglob("*"))
        if p.is_file()
    ]
    return entries


def _set_time(name: str) -> datetime:
    return datetime.strptime(name, SET_FORMAT).replace(tzinfo=UTC)


def apply_retention(backup_dir: Path, keep_sets: int, now: datetime) -> tuple[list[Path], list[Path]]:
    """Remove complete sets beyond keep_sets (oldest first) and .partial folders older than a day."""
    if keep_sets < 1:
        raise BackupError(f"backup.keep_sets must be at least 1, not {keep_sets}")
    folders = [p for p in backup_dir.iterdir() if p.is_dir()]
    complete = sorted((p for p in folders if SET_NAME.match(p.name)), key=lambda p: p.name)
    removed_sets = complete[: max(0, len(complete) - keep_sets)]
    removed_partials = [
        p
        for p in folders
        if p.name.endswith(PARTIAL_SUFFIX)
        and SET_NAME.match(p.name[: -len(PARTIAL_SUFFIX)])
        and now - _set_time(p.name[: -len(PARTIAL_SUFFIX)]) > PARTIAL_MAX_AGE
    ]
    for path in [*removed_sets, *removed_partials]:
        shutil.rmtree(path)
    return removed_sets, sorted(removed_partials)


def run_backup(
    *,
    now: datetime | None = None,
    after_snapshot: Callable[[], None] | None = None,
) -> BackupResult:
    """Write one complete backup set, then apply retention. Raises BackupError on any failure.

    after_snapshot is a test hook, called after the snapshot is exported and before anything is
    read from it or pg_dump starts.
    """
    settings = get_settings()
    when = (now or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    keep_sets = int(get_setting("backup.keep_sets"))
    backup_dir = Path(settings.BACKUP_DIR)
    files_dir = Path(settings.FILE_STORAGE_DIR)
    pg_dump = pg_program("pg_dump", settings.PG_BIN_DIR)

    name = when.strftime(SET_FORMAT)
    final = backup_dir / name
    partial = backup_dir / f"{name}{PARTIAL_SUFFIX}"
    if final.exists() or partial.exists():
        raise BackupError(f"backup set {name} already exists")
    backup_dir.mkdir(parents=True, exist_ok=True)
    partial.mkdir()

    try:
        version = _run([pg_dump, "--version"])
        if version.returncode != 0:
            raise BackupError("pg_dump --version failed")
        dump = partial / DUMP_NAME
        facts = _dump_in_one_snapshot(settings.SQLALCHEMY_DATABASE_URI, pg_dump, dump, after_snapshot)
        file_entries = _copy_files(files_dir, partial / FILES_DIR)
        manifest: dict[str, Any] = {
            "format_version": FORMAT_VERSION,
            "created_at": when.isoformat(),
            "database": facts["database"],
            "server_version": facts["server_version"],
            "pg_dump_version": version.stdout.strip(),
            "alembic_revision": facts["alembic_revision"],
            "dump_sha256": sha256_of(dump),
            "tables": facts["tables"],
            "files": file_entries,
        }
        (partial / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        partial.rename(final)
    except BackupError:
        raise
    except Exception as exc:  # any other failure: the .partial folder stays, no set is created
        raise BackupError(f"{type(exc).__name__}: {exc}") from exc

    removed_sets, removed_partials = apply_retention(backup_dir, keep_sets, when)
    return BackupResult(final, manifest, removed_sets, removed_partials)
