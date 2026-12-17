"""Read the current application's database, read-only (F-05-T01; PRD #36 req. 1; REQ-MIG-101).

``SourceReader`` is the one way the migration reads a source. It offers only what a run needs:
the table list with row counts, a table's columns, a table's rows for named columns, and the
distinct values of one column with their counts. Every statement it sends is a ``SELECT`` it built
itself (``_BuiltSelect``); identifiers come from the source's own catalogue and are bracket-quoted,
and no value is ever placed in the SQL text. Anything else is refused (``ReaderRefused``).

- ``OdbcReader``: Microsoft SQL Server through pyodbc, imported only inside it
  (``requirements-migration.txt``), so the API, CI and the tests never import it. The connection
  string comes from the ``migrate`` command (``MIGRATION_SOURCE_ODBC``); it is never logged,
  stored or echoed in an error.
- ``SqliteReader``: a ``sqlite3`` file, for the invented source of the tests only.
"""

from collections.abc import Callable, Iterator, Sequence
from typing import Any

SELECT_ONLY = "The source reader sends only SELECT statements it built itself."


class ReaderRefused(Exception):
    """A statement, table or column the reader does not allow."""


class SourceUnavailable(Exception):
    """The source could not be opened; the message holds the driver's error class only."""


class _BuiltSelect:
    """A statement built by a reader; only its own reader runs it."""

    __slots__ = ("owner", "sql", "params")

    def __init__(self, owner: "SourceReader", sql: str, params: tuple[Any, ...] = ()) -> None:
        self.owner = owner
        self.sql = sql
        self.params = params


def quote(identifier: str) -> str:
    """Bracket-quote an identifier taken from the source's catalogue (SQL Server and SQLite)."""
    if not identifier or "]" in identifier or "\x00" in identifier:
        raise ReaderRefused("The source has a table or column name the reader cannot quote.")
    return f"[{identifier}]"


class SourceReader:
    """The interface every source reader offers. ``selects`` records each (table, columns) read."""

    def __init__(self) -> None:
        self.selects: list[tuple[str, tuple[str, ...]]] = []
        self._tables: dict[str, int] | None = None
        self._columns: dict[str, list[str]] = {}

    # Catalogue statements, one per source kind.
    def _tables_sql(self) -> str:
        raise NotImplementedError

    def _columns_sql(self) -> str:
        raise NotImplementedError

    def _cursor_execute(self, sql: str, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        raise NotImplementedError

    def _cursor_iter(self, sql: str, params: tuple[Any, ...]) -> Iterator[tuple[Any, ...]]:
        yield from self._cursor_execute(sql, params)

    def check_read_only(self) -> bool:
        """True when the source cannot be written through this connection."""
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    # The guard: only statements this reader built.
    def _build(self, sql: str, params: tuple[Any, ...] = ()) -> _BuiltSelect:
        return _BuiltSelect(self, sql, params)

    def _check(self, statement: object) -> _BuiltSelect:
        if (
            not isinstance(statement, _BuiltSelect)
            or statement.owner is not self
            or not statement.sql.lstrip().upper().startswith("SELECT ")
        ):
            raise ReaderRefused(SELECT_ONLY)
        return statement

    def _execute(self, statement: object) -> list[tuple[Any, ...]]:
        built = self._check(statement)
        return self._cursor_execute(built.sql, built.params)

    def _iterate(self, statement: object) -> Iterator[tuple[Any, ...]]:
        built = self._check(statement)
        yield from self._cursor_iter(built.sql, built.params)

    # What a run reads.
    def tables(self) -> dict[str, int]:
        """Every base table with its exact row count."""
        if self._tables is None:
            names = [r[0] for r in self._execute(self._build(self._tables_sql()))]
            self._tables = {
                name: int(self._execute(self._build(f"SELECT COUNT(*) FROM {quote(name)}"))[0][0])  # noqa: S608
                for name in names
            }
        return dict(self._tables)

    def _table(self, table: str) -> str:
        names = {t.lower(): t for t in self.tables()}
        found = names.get(table.lower())
        if found is None:
            raise ReaderRefused("The source has no such table.")
        return found

    def columns(self, table: str) -> list[str]:
        name = self._table(table)
        if name not in self._columns:
            rows = self._execute(self._build(self._columns_sql(), (name,)))
            self._columns[name] = [r[0] for r in rows]
        return list(self._columns[name])

    def _column_names(self, table: str, columns: Sequence[str]) -> list[str]:
        known = {c.lower(): c for c in self.columns(table)}
        found = []
        for column in columns:
            name = known.get(column.lower())
            if name is None:
                raise ReaderRefused("The source table has no such column.")
            found.append(name)
        if not found:
            raise ReaderRefused("A read names at least one column.")
        return found

    def rows(self, table: str, columns: Sequence[str]) -> Iterator[dict[str, Any]]:
        """The rows of ``table`` with only ``columns``, as dictionaries."""
        name = self._table(table)
        names = self._column_names(name, columns)
        self.selects.append((name, tuple(names)))
        # Identifiers from the source's catalogue, bracket-quoted; no value in the text.
        sql = f"SELECT {', '.join(quote(c) for c in names)} FROM {quote(name)}"  # noqa: S608
        for row in self._iterate(self._build(sql)):
            yield dict(zip(names, row, strict=True))

    def distinct(self, table: str, column: str) -> list[tuple[Any, int]]:
        """The distinct values of one column with the number of rows carrying each."""
        name = self._table(table)
        (col,) = self._column_names(name, [column])
        self.selects.append((name, (f"DISTINCT {col}",)))
        sql = f"SELECT {quote(col)}, COUNT(*) FROM {quote(name)} GROUP BY {quote(col)}"  # noqa: S608
        return [(r[0], int(r[1])) for r in self._execute(self._build(sql))]


# Tables and views this login may write, change or take over (INSERT, UPDATE, DELETE, ALTER, CONTROL
# or TAKE OWNERSHIP), plus the schemas holding them on which it holds INSERT, UPDATE, DELETE, ALTER
# or CONTROL (review F1: grants on a schema or a table do not show at the database level). Fixed
# text only: no value of the source is placed in it.
_OBJECT = "HAS_PERMS_BY_NAME(QUOTENAME(t.TABLE_SCHEMA) + '.' + QUOTENAME(t.TABLE_NAME), 'OBJECT', "
_SCHEMA = "HAS_PERMS_BY_NAME(QUOTENAME(s.TABLE_SCHEMA), 'SCHEMA', "
_GRANTS_SQL = (
    "SELECT (SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES t"  # noqa: S608 (module constants only)
    " WHERE t.TABLE_TYPE IN ('BASE TABLE', 'VIEW')"
    f" AND ({_OBJECT}'INSERT') = 1 OR {_OBJECT}'UPDATE') = 1 OR {_OBJECT}'DELETE') = 1"
    f" OR {_OBJECT}'ALTER') = 1 OR {_OBJECT}'CONTROL') = 1 OR {_OBJECT}'TAKE OWNERSHIP') = 1))"
    " + (SELECT COUNT(*) FROM (SELECT DISTINCT TABLE_SCHEMA FROM INFORMATION_SCHEMA.TABLES) s"
    f" WHERE {_SCHEMA}'INSERT') = 1 OR {_SCHEMA}'UPDATE') = 1 OR {_SCHEMA}'DELETE') = 1"
    f" OR {_SCHEMA}'ALTER') = 1 OR {_SCHEMA}'CONTROL') = 1)"
)


class OdbcReader(SourceReader):
    """SQL Server through ODBC, read-only (``ApplicationIntent=ReadOnly``; never commits)."""

    def __init__(self, connection_string: str, *, connect: Callable[..., Any] | None = None) -> None:
        super().__init__()
        if "applicationintent" not in connection_string.lower():
            connection_string = connection_string.rstrip(";") + ";ApplicationIntent=ReadOnly"
        if connect is None:
            import pyodbc

            connect = pyodbc.connect
        try:
            self._conn = connect(connection_string, autocommit=False, readonly=True)
        except Exception as exc:  # the driver's text can quote the connection string
            raise SourceUnavailable(f"Could not connect to the source ({type(exc).__name__}).") from None

    def _tables_sql(self) -> str:
        return (
            "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_TYPE = 'BASE TABLE' ORDER BY TABLE_NAME"
        )

    def _columns_sql(self) -> str:
        return (
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_NAME = ? ORDER BY ORDINAL_POSITION"
        )

    def _cursor_execute(self, sql: str, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        cursor = self._conn.cursor()
        try:
            cursor.execute(sql, *params)
            return [tuple(r) for r in cursor.fetchall()]
        finally:
            cursor.close()

    def _cursor_iter(self, sql: str, params: tuple[Any, ...]) -> Iterator[tuple[Any, ...]]:
        cursor = self._conn.cursor()
        try:
            cursor.execute(sql, *params)
            while batch := cursor.fetchmany(500):
                for r in batch:
                    yield tuple(r)
        finally:
            cursor.close()

    def check_read_only(self) -> bool:
        """The database is READ_ONLY, or this login can write nowhere in it: no INSERT, UPDATE,
        DELETE or ALTER on the database, no write role, and (since permissions granted lower down
        do not show at the database level) no INSERT, UPDATE, DELETE, ALTER, CONTROL or TAKE OWNERSHIP
        on any table or view, nor INSERT, UPDATE, DELETE, ALTER or CONTROL on a schema that holds
        one."""
        (updateability,) = self._execute(
            self._build("SELECT CAST(DATABASEPROPERTYEX(DB_NAME(), 'Updateability') AS nvarchar(20))")
        )[0]
        if str(updateability).upper() == "READ_ONLY":
            return True
        (writable,) = self._execute(
            self._build(
                "SELECT COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'INSERT'), 0)"
                " + COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'UPDATE'), 0)"
                " + COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'DELETE'), 0)"
                " + COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'ALTER'), 0)"
                " + COALESCE(IS_ROLEMEMBER('db_datawriter'), 0)"
                " + COALESCE(IS_ROLEMEMBER('db_owner'), 0)"
            )
        )[0]
        if int(writable or 0) != 0:
            return False
        (granted,) = self._execute(self._build(_GRANTS_SQL))[0]
        return int(granted or 0) == 0

    def close(self) -> None:
        try:
            self._conn.rollback()
        finally:
            self._conn.close()


class SqliteReader(SourceReader):
    """An invented source in a ``sqlite3`` file (tests only). Opened read-only unless
    ``read_only=False``, which a test uses to stand for a writable source."""

    def __init__(self, path: str, *, read_only: bool = True) -> None:
        import sqlite3

        super().__init__()
        self._read_only = read_only
        mode = "ro" if read_only else "rw"
        self._conn = sqlite3.connect(f"file:{path}?mode={mode}", uri=True)

    def _tables_sql(self) -> str:
        return "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"

    def _columns_sql(self) -> str:
        return "SELECT name FROM pragma_table_info(?) ORDER BY cid"

    def _cursor_execute(self, sql: str, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        return [tuple(r) for r in self._conn.execute(sql, params).fetchall()]

    def check_read_only(self) -> bool:
        return self._read_only

    def close(self) -> None:
        self._conn.close()
