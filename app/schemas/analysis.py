# Import Pydantic BaseModel and standard typing helpers to define request/response contracts for demand analysis.
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime


# Validate input payloads when launching a new demand analysis run (FR-04).
# Optional threshold overrides allow planners to tune sensitivity without mutating global defaults.
class AnalysisRunCreate(BaseModel):
    dataset_id: int
    name: Optional[str] = None
    is_baseline: bool = False
    high_utilization_threshold: Optional[float] = None
    low_utilization_threshold: Optional[float] = None
    full_capacity_threshold: Optional[float] = None
    frequently_full_threshold: Optional[float] = None
    increasing_demand_slope: Optional[float] = None
    min_terms_for_trend: Optional[int] = None


# Serialize persisted AnalysisRun ORM records into structured API responses with full traceability metadata (DR-03).
class AnalysisRunResponse(BaseModel):
    id: int
    name: Optional[str]
    dataset_id: int
    run_by_id: Optional[int]
    started_at: datetime
    completed_at: Optional[datetime]
    status: str
    method_version: str
    courses_analyzed: int
    is_baseline: bool
    parameters_json: Optional[str] = None
    error_message: Optional[str] = None

    # Enable direct Pydantic serialization from SQLAlchemy ORM model attributes.
    model_config = {"from_attributes": True}


# Serialize per-course demand metrics, regression trends, unmet demand, and limitation flags for dashboard rendering.
class CourseAnalysisResponse(BaseModel):
    id: int
    analysis_run_id: int
    course_id: str
    course_name: Optional[str]
    avg_enrollment: Optional[float]
    avg_capacity: Optional[float]
    avg_utilization_pct: Optional[float]
    peak_enrollment: Optional[int]
    min_enrollment: Optional[int]
    total_sections: int
    terms_offered: int
    terms_list: Optional[str]
    full_capacity_count: Optional[int]
    full_capacity_rate: Optional[float]
    demand_trend: Optional[str]
    demand_trend_score: Optional[float]
    trend_r_squared: Optional[float]
    has_unmet_demand_data: bool
    avg_unmet_demand: Optional[float]
    total_unmet_demand: Optional[int]
    insufficient_data: bool
    limitations_json: Optional[str]
    evidence_json: Optional[str]

    # Enable direct Pydantic serialization from SQLAlchemy ORM model attributes.
    model_config = {"from_attributes": True}
