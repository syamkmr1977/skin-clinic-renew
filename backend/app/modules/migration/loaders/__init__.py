"""The master loaders, one module per Appendix A.1 section (F-05-T04; tech spec #36 §Architecture).

``LOAD_ORDER`` is the one list of sections a run executes by default, in the order of REQ-MIG-109
(masters part). T2 adds the organisation, access and doctor sections; T3 adds the rest.
"""

from app.modules.migration.engine import SECTIONS, Section

LOAD_ORDER: list[Section] = [*SECTIONS]
