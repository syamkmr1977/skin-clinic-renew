"""Master tables, one per master (tech spec #25 §Contracts; REQ-DM-001 to REQ-DM-006)."""

from app.modules.masters.models.billing import CorporateDiscount, GstRate, ReferralAgent, TaxRate
from app.modules.masters.models.lists import (
    AppointmentType,
    BillCategory,
    EnquirySource,
    Gender,
    PaymentMode,
    PurchaseType,
)

__all__ = [
    "AppointmentType",
    "BillCategory",
    "CorporateDiscount",
    "EnquirySource",
    "Gender",
    "GstRate",
    "PaymentMode",
    "PurchaseType",
    "ReferralAgent",
    "TaxRate",
]
