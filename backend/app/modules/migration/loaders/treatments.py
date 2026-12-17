"""Treatments, their rates and categories (A.1 9.13.6; F-05-T04; PRD #36 req. 5; REQ-MIG-002,
REQ-MIG-106; DM-Q-04; tech spec #36 §Architecture, masters table).

- ``tbl_Treatment``: the treatment master, the code kept as ``tid``. ``type`` (Medical or Cosmetic)
  is the clinical type and names the tax rate of that type (9.13.7); it is not the category.
- The category is an added field: a new treatment (or one that still has none) takes the
  ``treatment_category`` value map's target, proposed by keyword; a category the clinic set is
  never overwritten. A new treatment takes its category's defaults (F-04 ``prepare``).
- ``tcost`` is the current rate, effective from the run date. Rates are added, never edited: a
  repeat run whose source rate differs from the rate in force adds a rate from the run date (a rate
  added the same day is corrected instead).
- Deleted treatments: treatments no longer in ``tbl_Treatment`` but named on old procedure lines
  (``Tbl_OPTreatment``) are created inactive from the distinct ``tid``, ``tname``, ``type``,
  ``hsncode`` and ``rate`` of those lines (the most frequent combination per treatment), so the
  history (F-22) links to them. Only those columns are read, as distinct values with counts.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.modules.masters.billing import local_today
from app.modules.masters.framework import FieldDef, _Invalid, coerce
from app.modules.masters.models.billing import TaxRate
from app.modules.masters.models.treatments import CLINICAL_TYPES, ProcedureMaster, ProcedureRate
from app.modules.masters.treatments import rate_on
from app.modules.migration import convert
from app.modules.migration.engine import RunContext, Section, ensure_legacy_master, resolve, upsert_by_legacy
from app.modules.migration.loaders.common import (
    active_values,
    converted,
    current_of,
    read_rows,
    validated,
)
from app.modules.migration.value_maps import normalise, resolve_value

TREATMENT = "tbl_Treatment"
LINES = "Tbl_OPTreatment"
LINE_COLUMNS = ("tid", "tname", "type", "hsncode", "rate")
_AMOUNT = FieldDef("amount", "Amount", "money", required=True, minimum=Decimal(0))


def _tax_rates(ctx: RunContext) -> dict[str, int]:
    """Normalised tax-rate name -> id: a treatment's type names its tax rate (cess types left out)."""
    found: dict[str, int] = {}
    for rate in ctx.db.scalars(
        select(TaxRate)
        .where(TaxRate.organisation_id == ctx.organisation_id, TaxRate.is_cess.is_(False))
        .order_by(TaxRate.is_active.desc(), TaxRate.id)
    ):
        found.setdefault(normalise(rate.name), rate.id)
    return found


def _amount(ctx: RunContext, table: str, key: str, value: Any) -> Decimal | None:
    found = converted(ctx, table, key, "amount", convert.decimal, value)
    if found is None:
        return None
    try:
        amount: Decimal | None = coerce(_AMOUNT, found)
    except _Invalid as exc:
        ctx.issue(table, key, exc.code, field="amount", target_table="procedure_rate")
        return None
    return amount


def _data(
    ctx: RunContext, table: str, key: str, row: dict[str, Any], taxes: dict[str, int]
) -> dict[str, Any]:
    kind = normalise(row.get("type"))
    tax_rate_id = taxes.get(kind)
    if tax_rate_id is None and kind:
        ctx.issue(table, key, "unknown_reference", field="tax_rate_id", target_table="procedure_master")
    duration = converted(ctx, table, key, "duration_minutes", convert.whole, row.get("duration"))
    return {
        "code": str(key),
        "name": convert.text(row.get("tname")),
        "clinical_type": kind or None,
        "tax_rate_id": tax_rate_id,
        "hsn_sac": convert.text(row.get("hsncode")),
        "duration_minutes": None if duration == 0 else duration,  # 0 in the source: not set
    }


def _load_rate(ctx: RunContext, key: str, procedure_id: int, amount: Decimal, today: date) -> None:
    db = ctx.db
    in_force = rate_on(db, procedure_id, today)
    if in_force is not None and in_force.amount == amount:
        ctx.count(TREATMENT, "rate_unchanged")
        return
    if resolve(ctx, TREATMENT, key, "procedure_rate") is None:
        upsert_by_legacy(
            ctx,
            ProcedureRate,
            TREATMENT,
            key,
            {"procedure_master_id": procedure_id, "amount": amount, "effective_from": today},
        )
        return
    same_day = db.scalar(
        select(ProcedureRate).where(
            ProcedureRate.procedure_master_id == procedure_id,
            ProcedureRate.effective_from == today,
            ProcedureRate.is_active.is_(True),
        )
    )
    if same_day is not None:
        same_day.amount = amount
        ctx.count(TREATMENT, "rate_corrected")
    else:
        db.add(
            ProcedureRate(
                organisation_id=ctx.organisation_id,
                procedure_master_id=procedure_id,
                amount=amount,
                effective_from=today,
                is_active=True,
            )
        )
        ctx.count(TREATMENT, "rate_added")
    db.flush()
    ctx.masters_changed = True


def load_treatments(ctx: RunContext) -> None:
    today, taxes = local_today(ctx.db, ctx.organisation_id), _tax_rates(ctx)
    fallbacks = {"clinical_type": CLINICAL_TYPES[0]}
    for key, row in read_rows(ctx, TREATMENT):
        data = _data(ctx, TREATMENT, key, row, taxes)
        current = current_of(ctx, ProcedureMaster, TREATMENT, key)
        if current is None or current.treatment_category_id is None:
            category = resolve_value(ctx, "treatment_category", row.get("tname"))
            if category is not None:
                data["treatment_category_id"] = category
        values, ok = validated(
            ctx, "treatments", data, current=current, table=TREATMENT, key=key, fallbacks=fallbacks
        )
        amount = _amount(ctx, TREATMENT, key, row.get("tcost"))
        if amount is None:
            ok = False
        treatment, _ = upsert_by_legacy(
            ctx, ProcedureMaster, TREATMENT, key, {**values, **active_values(current, ok)}
        )
        if amount is not None:
            _load_rate(ctx, key, treatment.id, amount, today)
    _load_deleted(ctx, today, taxes, fallbacks)


def _load_deleted(ctx: RunContext, today: date, taxes: dict[str, int], fallbacks: dict[str, Any]) -> None:
    present = {t.lower(): t for t in ctx.reader.tables()}
    table = present.get(LINES.lower())
    if table is None:
        return
    columns = {c.lower(): c for c in ctx.reader.columns(table)}
    missing = [c for c in LINE_COLUMNS if c not in columns]
    if missing:
        for column in missing:
            ctx.issue(LINES, None, "source_column_missing", field=column)
        return
    best: dict[str, tuple[int, dict[str, Any]]] = {}
    for line, count in ctx.reader.distinct_rows(table, [columns[c] for c in LINE_COLUMNS]):
        row = {k.lower(): v for k, v in line.items()}
        tid = convert.text(row.get("tid"))
        if tid is None or tid == "0" or len(tid) > 64:
            continue
        if tid not in best or count > best[tid][0]:
            best[tid] = (count, row)
    for tid, (_, row) in sorted(best.items()):
        if resolve(ctx, TREATMENT, tid, "procedure_master") is not None:
            continue  # a treatment of tbl_Treatment, or one built by an earlier run
        data = _data(ctx, LINES, tid, row, taxes)
        values, _ = validated(
            ctx, "treatments", data, current=None, table=LINES, key=tid, fallbacks=fallbacks
        )
        treatment = ensure_legacy_master(ctx, ProcedureMaster, TREATMENT, tid, values)
        amount = _amount(ctx, LINES, tid, row.get("rate"))
        if amount is not None:
            _load_rate(ctx, tid, treatment.id, amount, today)


SECTION = Section("treatments", load_treatments)
