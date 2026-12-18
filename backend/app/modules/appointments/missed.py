"""The ``mark-missed`` job (F-08-T3; STUB): stores Scheduled appointments past their cut-off as Missed.
Called only by the command line (``python -m app.cli mark-missed``)."""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session


@dataclass
class OrganisationResult:
    organisation_id: int
    code: str
    checked: int = 0
    marked: int = 0
    failed: str | None = None


@dataclass
class RunResult:
    in_progress: bool = False
    dry_run: bool = False
    organisations: list[OrganisationResult] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(o.failed for o in self.organisations)


def try_lock(db: Session) -> bool:
    """STUB."""
    return True


def run(db: Session, now: datetime | None = None, *, dry_run: bool = False) -> RunResult:
    """STUB."""
    return RunResult(dry_run=dry_run)


def _mark_organisation(db: Session, organisation_id: int, now: datetime) -> tuple[int, int]:
    """STUB."""
    return 0, 0
