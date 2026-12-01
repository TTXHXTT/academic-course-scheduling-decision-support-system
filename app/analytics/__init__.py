# Re-exports the primary analytics classes so callers can import them directly from `app.analytics`.
# This keeps the pure analytics engine decoupled from web/database layers and simplifies unit testing.
# ACS Analytics Engine - independently testable per SRS FR-04
from .demand_engine import DemandEngine
from .metrics import CourseMetrics
from .rules import RecommendationRules

# Declares the explicit public API surface exposed when importing from `app.analytics`.
# Defining __all__ prevents internal helper modules from leaking into wildcard imports.
__all__ = ["DemandEngine", "CourseMetrics", "RecommendationRules"]
