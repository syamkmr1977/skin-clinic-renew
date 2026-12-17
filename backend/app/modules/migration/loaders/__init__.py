"""The master loaders, one module per Appendix A.1 section (F-05-T04; tech spec #36 §Architecture).

``LOAD_ORDER`` is the one list of sections a run executes by default, in the order of REQ-MIG-109
(masters part): every row archived, then organisation and branches -> departments -> roles ->
(T3: starting values and value maps, tax and GST, referral, corporate, enquiry, clinical, pharmacy,
suppliers and places, treatments) -> doctors and timings -> users -> (T3: number series) ->
settings. A later section may rely on the maps an earlier one wrote (``resolve``).
"""

from app.modules.migration.engine import SECTIONS, Section
from app.modules.migration.loaders import access, doctors, organisation

LOAD_ORDER: list[Section] = [
    *SECTIONS,
    *organisation.SECTIONS,
    *access.SECTIONS,
    *doctors.SECTIONS,
    access.USERS,
    organisation.SETTINGS,
]
