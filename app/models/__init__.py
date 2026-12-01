# Centralize all SQLAlchemy ORM model imports so every table and relationship is registered
# on Base.metadata prior to schema creation, migrations, or cross-model relationship resolution.
# Import all models to ensure they are registered with SQLAlchemy's metadata
from .user import User
from .dataset import Dataset, ImportJob, ValidationIssue
from .course_record import CourseRecord
from .analysis import AnalysisRun, CourseAnalysis
from .recommendation import Recommendation, RecommendationEvidence
from .scenario import Scenario, ScenarioResult
from .audit import AuditEvent
from .student_schedule import StudentSchedule

# Declare the public model exports for clean package-level imports across ACS routers and services.
__all__ = [
    "User",
    "Dataset", "ImportJob", "ValidationIssue",
    "CourseRecord",
    "AnalysisRun", "CourseAnalysis",
    "Recommendation", "RecommendationEvidence",
    "Scenario", "ScenarioResult",
    "AuditEvent",
    "StudentSchedule",
]
