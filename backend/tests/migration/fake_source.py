"""An invented copy of the current application's table structure (F-05-T08; tech spec #36 §Testing).

A ``sqlite3`` file with the table names of Master PRD Appendix A.4 and, for the tables the tests
fill, column names from Appendix A.1. Every row is invented: names like "Invented Clinic 1",
sentinel values for the secrets (``SENTINEL-PW-7731``, ``SENTINEL-KEY-2290``). Nothing comes from
the current application or its database. ``SqliteReader`` records every column list it serves.
"""

import sqlite3
from pathlib import Path
from typing import Any

from app.modules.migration.inventory import DATA_TABLES, EMPTY_TABLES
from app.modules.migration.source import SqliteReader

PASSWORD_SENTINEL = "SENTINEL-PW-7731"
PASSWORD_SENTINEL_2 = "SENTINEL-PW-8842"
API_KEY_SENTINEL = "SENTINEL-KEY-2290"

# Invented rows of a few A.1 tables (column names from Appendix A.1).
ROWS: dict[str, list[dict[str, Any]]] = {
    "tbl_Hospital": [
        {
            "projectid": 1,
            "projectname": "Invented Skin Studio",
            "photopath": "invented/logo.png",
            "projecttype": "Skin clinic",
            "branchcode": "INV",
            "address": "1 Invented Street",
            "billheader": "Invented header line 1",
            "billheader1": "Invented header line 2",
            "billyearprefix": "2026-27",
            "pharmacyseperatebillseries": "Yes",
            "pharmacygststatus": "No",
            "paymentheadmandatory": "No",
            "idate": "2020-01-01",
            "storageingb": 5,
        }
    ],
    "Tbl_Department": [
        {"id": 1, "department": "Invented Dermatology", "paymentheadstatus": 1},
        {"id": 2, "department": "Invented Pharmacy", "paymentheadstatus": 0},
    ],
    # 9.13.3: user types become roles; "Admin" and "Doctor" match seeded roles, the third does not.
    "tbl_Usertype": [
        {"utypeid": 1, "utype": "Admin"},
        {"utypeid": 2, "utype": "Doctor"},
        {"utypeid": 3, "utype": "Invented Desk Role"},
    ],
    "tbl_Login": [
        {
            "uid": 7,
            "username": "invented.user",
            "name": "Invented User",
            "usertype": 1,
            "status": "Active",
            "photopath": "",
            "lastlog": "2026-01-02 10:00:00",
            "docid": 0,
            "docname": "",
            "branchid": 1,
            "employeestatus": "No",
            "empid": "",
            "password": PASSWORD_SENTINEL,
        },
        {
            "uid": 8,
            "username": "invented.doctor",
            "name": "Invented Doctor One",
            "usertype": 2,
            "status": "Active",
            "photopath": "",
            "lastlog": "1900-01-01 00:00:00",
            "docid": 1,
            "docname": "Invented Doctor One",
            "branchid": 1,
            "employeestatus": "Yes",
            "empid": "E-INV-8",
            "password": PASSWORD_SENTINEL_2,
        },
        {
            "uid": 9,
            "username": "invented.desk",
            "name": "Invented Desk",
            "usertype": 3,
            "status": "Inactive",
            "photopath": "",
            "lastlog": "",
            "docid": 0,
            "docname": "",
            "branchid": 1,
            "employeestatus": "No",
            "empid": "",
            "password": "",
        },
    ],
    # 9.13.5: the second doctor's fee breaks a rule (negative), so it is loaded inactive and listed.
    "Tbl_Doctor": [
        {
            "id": 1,
            "docname": "Invented Doctor One",
            "designation": "Invented Consultant",
            "department": 1,
            "consultationcharge": "500.00",
            "freeconsdays": 7,
            "regfees": "100.50",
            "regduration": 365,
            "conscomsn": "10.5",
            "procecomsn": "5",
            "photopath": "",
            "addedby": 7,
            "addedon": "2025-05-01 09:30:00",
            "branchid": 1,
        },
        {
            "id": 2,
            "docname": "Invented Doctor Two",
            "designation": "",
            "department": 2,
            "consultationcharge": "-5.00",
            "freeconsdays": 0,
            "regfees": "0",
            "regduration": 0,
            "conscomsn": "0",
            "procecomsn": "0",
            "photopath": "",
            "addedby": 7,
            "addedon": "2025-05-02 09:30:00",
            "branchid": 1,
        },
    ],
    "Tbl_AppointmentSettings": [
        {
            "id": 1,
            "docid": 1,
            "day": "Monday",
            "starttime": "1900-01-01 10:00:00",
            "endtime": "1900-01-01 13:00:00",
            "duration": 15,
            "branchid": 1,
        },
        {
            "id": 2,
            "docid": 1,
            "day": "Thursday",
            "starttime": "16:00",
            "endtime": "18:30",
            "duration": 20,
            "branchid": 1,
        },
    ],
    "Tbl_GSTper": [
        {"id": 1, "gstpercent": "12.00", "status": "Active"},
        {"id": 2, "gstpercent": "18.00", "status": "Active"},
    ],
    "Tbl_ApiSettings": [
        {
            "id": 1,
            "type": "Invented provider",
            "apiurl": "https://invented.example",
            "enable": 0,
            "apikey": API_KEY_SENTINEL,
        }
    ],
    # A history table (F-22): only the gender column is read, for the value map.
    "Tbl_Patient": [
        {"id": i, "gender": g, "pname": f"Invented Patient {i}"}
        for i, g in enumerate(["Female", " female ", "Male", "", "Invented other", "Male"], start=1)
    ],
    "aspnet_SchemaVersions": [{"Feature": "common", "CompatibleSchemaVersion": "1"}],
}


def build(
    path: Path,
    *,
    rows: dict[str, list[dict[str, Any]]] | None = None,
    extra_tables: dict[str, list[dict[str, Any]]] | None = None,
    drop: tuple[str, ...] = (),
    empty_rows: dict[str, int] | None = None,
) -> Path:
    """Write the invented source to ``path``. ``rows`` replaces the default rows of a table,
    ``extra_tables`` adds tables outside A.4, ``drop`` leaves registry tables out and
    ``empty_rows`` puts n rows into a table A.4 lists as empty."""
    data = {**ROWS, **(rows or {}), **(extra_tables or {})}
    con = sqlite3.connect(path)
    try:
        names = [n for n, _ in DATA_TABLES] + list(EMPTY_TABLES) + ["aspnet_SchemaVersions", "aspnet_Users"]
        names += [n for n in data if n not in names]
        for name in names:
            if name in drop:
                continue
            table_rows = data.get(name, [])
            columns = list(table_rows[0]) if table_rows else ["id"]
            con.execute(f"CREATE TABLE [{name}] ({', '.join(f'[{c}]' for c in columns)})")
            for row in table_rows:
                con.execute(
                    f"INSERT INTO [{name}] VALUES ({', '.join('?' for _ in columns)})",  # noqa: S608 invented names
                    [row.get(c) for c in columns],
                )
            for i in range((empty_rows or {}).get(name, 0)):
                con.execute(f"INSERT INTO [{name}] ([id]) VALUES (?)", (i + 1,))  # noqa: S608 invented names
        con.commit()
    finally:
        con.close()
    return path


def reader(path: Path, *, read_only: bool = True) -> SqliteReader:
    return SqliteReader(str(path), read_only=read_only)
