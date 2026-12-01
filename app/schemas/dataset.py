# Import Pydantic BaseModel, typing utilities, and dataset status/validation enums shared with ORM models.
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime
from app.models.dataset import DatasetStatus, IssueType, IssueSeverity


# Validate metadata supplied when registering a new academic dataset upload (FR-01), including synthetic data labeling.
class DatasetCreate(BaseModel):
    name: str
    description: Optional[str] = None
    is_synthetic: bool = False


# Serialize Dataset ORM records for API list and detail views, exposing row counts, status, and provenance fields.
class DatasetResponse(BaseModel):
    id: int
    name: str
    description: Optional[str]
    source_filename: Optional[str]
    imported_at: datetime
    row_count: int
    valid_row_count: int
    status: DatasetStatus
    is_synthetic: bool
    notes: Optional[str]

    # Enable direct Pydantic serialization from SQLAlchemy Dataset ORM instances.
    model_config = {"from_attributes": True}


# Serialize individual row- and field-level validation errors or warnings (DR-02) for user inspection.
class ValidationIssueResponse(BaseModel):
    id: int
    row_number: Optional[int]
    field_name: Optional[str]
    issue_type: IssueType
    issue_code: str
    message: str
    severity: IssueSeverity
    record_included: bool
    raw_value: Optional[str]

    # Enable direct Pydantic serialization from SQLAlchemy ValidationIssue ORM instances.
    model_config = {"from_attributes": True}


# Serialize an ImportJob execution summary along with its nested validation issues for post-upload reporting.
class ImportJobResponse(BaseModel):
    id: int
    dataset_id: int
    started_at: datetime
    completed_at: Optional[datetime]
    status: str
    total_rows: int
    valid_rows: int
    error_rows: int
    warning_rows: int
    error_message: Optional[str]
    validation_issues: List[ValidationIssueResponse] = []

    # Enable direct Pydantic serialization from SQLAlchemy ImportJob ORM instances.
    model_config = {"from_attributes": True}
