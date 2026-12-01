# Import Pydantic BaseModel and typing utilities for recommendation retrieval and human review workflows.
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime


# Serialize an individual piece of historical evidence supporting a recommendation (FR-06).
class RecommendationEvidenceResponse(BaseModel):
    id: int
    evidence_type: str
    term: Optional[str]
    metric_name: Optional[str]
    metric_value: Optional[float]
    description: str

    # Enable direct Pydantic serialization from SQLAlchemy RecommendationEvidence ORM instances.
    model_config = {"from_attributes": True}


# Serialize a course-offering recommendation with its rule rationale, limitations, review status, and nested evidence (FR-05, FR-06).
class RecommendationResponse(BaseModel):
    id: int
    analysis_run_id: int
    course_id: str
    course_name: Optional[str]
    category: str
    category_label: str
    priority: str
    title: str
    explanation: str
    rule_applied: str
    rule_description: Optional[str]
    limitations: Optional[str]
    suggested_followup: Optional[str]
    key_metric_name: Optional[str]
    key_metric_value: Optional[float]
    key_metric_threshold: Optional[float]
    insufficient_evidence: bool
    action_status: str = "PENDING"
    decision_notes: Optional[str] = None
    reviewed_by_id: Optional[int] = None
    reviewed_at: Optional[datetime] = None
    created_at: datetime
    evidence: List[RecommendationEvidenceResponse] = []

    # Enable direct Pydantic serialization from SQLAlchemy Recommendation ORM instances.
    model_config = {"from_attributes": True}


# Validate request payloads when a reviewer accepts, rejects, or modifies a recommendation with decision notes.
class RecommendationStatusUpdate(BaseModel):
    action_status: str
    decision_notes: Optional[str] = None
