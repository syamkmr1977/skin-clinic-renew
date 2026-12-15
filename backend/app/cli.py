"""Command-line tools.

    python -m app.cli sync-permissions
    python -m app.cli bootstrap --org-code REN --org-name "..." --branch-code TVM --branch-name "..." \
        --username admin --full-name "..."          (password typed at a prompt, never an argument)
    python -m app.cli seed-synthetic --org-code DEMO   (development and test only; invented data)
    python -m app.cli backup                           (database and files into BACKUP_DIR; F-01-T09)
"""

import argparse
import getpass
import sys

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.permissions import PERMISSIONS
from app.core.security import check_password_strength, hash_password
from app.core.settings_stub import get_setting
from app.models import registry  # noqa: F401
from app.modules.access.models import AppUser, Permission, Role, RolePermission, UserBranch, UserRole
from app.modules.audit import service as _audit  # noqa: F401
from app.modules.org.models import Branch, Organisation


def _ask_password() -> str:
    min_len = int(get_setting("security.password_min_length"))
    while True:
        first = getpass.getpass("Password for the administrator: ")
        problem = check_password_strength(first, min_length=min_len)
        if problem:
            print(problem)
            continue
        if getpass.getpass("Type it again: ") != first:
            print("The two entries differ.")
            continue
        return first


def cmd_sync_permissions(_: argparse.Namespace) -> int:
    from app.devdata.synthetic import sync_permissions

    with get_sessionmaker()() as db:
        n = sync_permissions(db)
        db.commit()
    print(f"{n} permissions in the registry")
    return 0


def cmd_bootstrap(args: argparse.Namespace) -> int:
    from app.devdata.synthetic import sync_permissions

    with get_sessionmaker()() as db:
        if db.query(Organisation).filter_by(code=args.org_code).first():
            print(f"Organisation {args.org_code} already exists; nothing done.")
            return 1
        password = _ask_password()
        sync_permissions(db)
        org = Organisation(code=args.org_code, name=args.org_name)
        db.add(org)
        db.flush()
        branch = Branch(organisation_id=org.id, code=args.branch_code, name=args.branch_name)
        role = Role(
            organisation_id=org.id, code="admin", name="Administrator", description="Every permission"
        )
        db.add_all([branch, role])
        db.flush()
        for perm in db.query(Permission).filter(Permission.is_active.is_(True)):
            db.add(RolePermission(organisation_id=org.id, role_id=role.id, permission_id=perm.id))
        user = AppUser(
            organisation_id=org.id,
            username=args.username,
            full_name=args.full_name,
            password_hash=hash_password(password),
            all_branches=True,
        )
        db.add(user)
        db.flush()
        db.add(UserRole(organisation_id=org.id, user_id=user.id, role_id=role.id))
        db.add(UserBranch(organisation_id=org.id, user_id=user.id, branch_id=branch.id, is_default=True))
        db.commit()
    print(
        f"Created organisation {args.org_code}, branch {args.branch_code} and administrator {args.username} "
        f"with {len(PERMISSIONS)} permissions."
    )
    return 0


def cmd_seed_synthetic(args: argparse.Namespace) -> int:
    from app.devdata.synthetic import Synthetic

    if get_settings().ENVIRONMENT not in ("development", "test"):
        print("Refused: synthetic data is only for development and test databases.")
        return 2
    password = _ask_password()
    with get_sessionmaker()() as db:
        world = Synthetic(db).world(args.org_code, password=password, branch_count=args.branches)
        db.commit()
        print("Users:", ", ".join(u.username for u in world.users.values()))
    return 0


def cmd_backup(_: argparse.Namespace) -> int:
    from app.ops.backup import BackupError, run_backup

    try:
        result = run_backup()
    except BackupError as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1
    m = result.manifest
    print(f"Backup set {result.path}")
    print(f"  database {m['database']} at revision {m['alembic_revision']}, dump sha256 {m['dump_sha256']}")
    print(f"  {len(m['tables'])} tables, {sum(m['tables'].values())} rows:")
    for table, count in m["tables"].items():
        print(f"    {table}: {count}")
    print(f"  {len(m['files'])} files, {sum(f['size'] for f in m['files'])} bytes")
    for removed in result.removed_sets:
        print(f"  removed older set {removed.name}")
    for removed in result.removed_partials:
        print(f"  removed unfinished {removed.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sync-permissions").set_defaults(func=cmd_sync_permissions)
    b = sub.add_parser("bootstrap")
    for name in ("org-code", "org-name", "branch-code", "branch-name", "username", "full-name"):
        b.add_argument(f"--{name}", required=True)
    b.set_defaults(func=cmd_bootstrap)
    s = sub.add_parser("seed-synthetic")
    s.add_argument("--org-code", default="DEMO")
    s.add_argument("--branches", type=int, default=2)
    s.set_defaults(func=cmd_seed_synthetic)
    sub.add_parser("backup").set_defaults(func=cmd_backup)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
