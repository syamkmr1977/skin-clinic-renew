"""Lock-out guard under concurrency (Verify repair R2; F-02-T03; PRD req. 9).

Two guarded changes in one organisation that each leave the other's administrator in place must
not both commit (write-skew under READ COMMITTED). The guard locks the organisation row, so the
second change waits for the first and then sees its result.

Unlike the other tests this one needs two real transactions, so its data is committed to the test
database (audit off, so nothing append-only is written) and deleted again at the end. All names
are invented.
"""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.core.errors import Conflict
from app.core.permissions import PERMISSIONS
from app.devdata.synthetic import Synthetic
from app.modules.access.guard import ADMIN_CODES, admin_must_remain
from app.modules.access.models import AppUser, Permission, Role, RolePermission, UserBranch, UserRole
from app.modules.audit.models import AuditLog
from app.modules.org.models import Organisation
from tests.conftest import PASSWORD

WAIT_SECONDS = 5.0


def _session(engine) -> Session:
    session = Session(bind=engine, expire_on_commit=False)
    session.info["audit_disabled"] = True
    session.execute(text("SET lock_timeout = '10s'"))  # nothing in this test can hang
    return session


@contextmanager
def _committed_organisation(engine) -> Iterator[tuple[int, int, int]]:
    """An organisation with two administrators, A and B, committed; removed afterwards."""
    setup = _session(engine)
    added_codes: list[str] = []
    org_id: int | None = None
    try:
        existing = set(setup.scalars(select(Permission.code).where(Permission.code.in_(ADMIN_CODES))))
        for code in ADMIN_CODES:
            if code not in existing:
                module, description = PERMISSIONS[code]
                setup.add(Permission(code=code, module=module, description=description))
                added_codes.append(code)
        setup.flush()
        gen = Synthetic(setup, seed=99)
        org = gen.organisation("LOCKX")
        org_id = org.id
        role = gen.role(org, "invented_lock_admin", list(ADMIN_CODES))
        a = gen.user(org, "lockx.admina", PASSWORD, roles=[role], branches=[], all_branches=True)
        b = gen.user(org, "lockx.adminb", PASSWORD, roles=[role], branches=[], all_branches=True)
        setup.commit()
        yield org_id, a.id, b.id
    finally:
        setup.rollback()
        if org_id is not None:
            assert setup.scalar(select(AuditLog.id).where(AuditLog.organisation_id == org_id)) is None
            for model in (UserRole, UserBranch, RolePermission, Role, AppUser):
                setup.execute(delete(model).where(model.organisation_id == org_id))
            setup.execute(delete(Organisation).where(Organisation.id == org_id))
        if added_codes:
            setup.execute(delete(Permission).where(Permission.code.in_(added_codes)))
        setup.commit()
        setup.close()


def _waits_on_a_lock(engine, pid: int) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    with engine.connect() as watcher:
        while time.monotonic() < deadline:
            kind = watcher.execute(
                text("SELECT wait_event_type FROM pg_stat_activity WHERE pid = :pid"), {"pid": pid}
            ).scalar()
            if kind == "Lock":
                return True
            watcher.rollback()
            time.sleep(0.05)
    return False


def test_concurrent_guarded_changes_cannot_both_remove_an_administrator(engine):
    with _committed_organisation(engine) as (org_id, admin_a, admin_b):
        first, second = _session(engine), _session(engine)
        outcome: dict[str, str] = {}
        worker: threading.Thread | None = None
        try:
            second_pid = second.scalar(text("SELECT pg_backend_pid()"))
            second.rollback()

            # Session 1 blocks admin B inside a guarded change: A still remains, so it passes.
            with admin_must_remain(first, org_id):
                first.get_one(AppUser, admin_b).is_blocked = True
            # ... and keeps its transaction open.

            def block_a() -> None:
                try:
                    with admin_must_remain(second, org_id):
                        second.get_one(AppUser, admin_a).is_blocked = True
                    second.commit()
                    outcome["result"] = "committed"
                except Conflict as exc:
                    second.rollback()
                    outcome["result"] = exc.code
                except Exception as exc:  # a lock timeout or anything else: reported below
                    second.rollback()
                    outcome["result"] = repr(exc)

            worker = threading.Thread(target=block_a, daemon=True)
            worker.start()
            waited = _waits_on_a_lock(engine, second_pid)
            assert waited, f"the second guarded change did not wait for the first: {outcome}"
            assert worker.is_alive()

            first.commit()
            worker.join(15)
            assert not worker.is_alive(), "the second guarded change never finished"
            assert outcome["result"] == "last_administrator"

            with Session(bind=engine) as check:
                assert check.get_one(AppUser, admin_b).is_blocked is True
                assert check.get_one(AppUser, admin_a).is_blocked is False
        finally:
            first.rollback()
            if worker is not None:
                worker.join(15)
            second.rollback()
            first.close()
            second.close()
