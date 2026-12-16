"""Master tables, one per master (tech spec #25 §Contracts; REQ-DM-001 to REQ-DM-006)."""

from app.modules.masters.models.billing import CorporateDiscount, GstRate, ReferralAgent, TaxRate
from app.modules.masters.models.clinical import (
    ClinicalField,
    DiagnosisKeyword,
    DocumentType,
    Investigation,
    InvestigationCategory,
)
from app.modules.masters.models.lists import (
    AppointmentType,
    BillCategory,
    EnquirySource,
    Gender,
    PaymentMode,
    PurchaseType,
)
from app.modules.masters.models.pharmacy import (
    City,
    Country,
    GenericName,
    ItemBrand,
    ItemCategory,
    Medicine,
    Place,
    Shelf,
    State,
    Supplier,
    Unit,
)

__all__ = [
    "AppointmentType",
    "BillCategory",
    "City",
    "ClinicalField",
    "CorporateDiscount",
    "Country",
    "DiagnosisKeyword",
    "DocumentType",
    "EnquirySource",
    "Gender",
    "GenericName",
    "GstRate",
    "Investigation",
    "InvestigationCategory",
    "ItemBrand",
    "ItemCategory",
    "Medicine",
    "PaymentMode",
    "Place",
    "PurchaseType",
    "ReferralAgent",
    "Shelf",
    "State",
    "Supplier",
    "TaxRate",
    "Unit",
]
