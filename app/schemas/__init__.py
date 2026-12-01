# Re-export core Pydantic request and response schemas so routers and tests can import contracts from app.schemas.
from .user import UserCreate, UserResponse, UserLogin, Token, TokenData
from .dataset import DatasetCreate, DatasetResponse, ImportJobResponse, ValidationIssueResponse
from .course_record import CourseRecordResponse, CourseRecordFilter
from .analysis import AnalysisRunCreate, AnalysisRunResponse, CourseAnalysisResponse
from .recommendation import RecommendationResponse, RecommendationEvidenceResponse
from .scenario import ScenarioCreate, ScenarioResponse, ScenarioResultResponse
from .audit import AuditEventResponse

# Declare the explicit public API surface of the schemas package for clean package-level imports.
__all__ = [
    "UserCreate", "UserResponse", "UserLogin", "Token", "TokenData",
    "DatasetCreate", "DatasetResponse", "ImportJobResponse", "ValidationIssueResponse",
    "CourseRecordResponse", "CourseRecordFilter",
    "AnalysisRunCreate", "AnalysisRunResponse", "CourseAnalysisResponse",
    "RecommendationResponse", "RecommendationEvidenceResponse",
    "ScenarioCreate", "ScenarioResponse", "ScenarioResultResponse",
    "AuditEventResponse",
]
