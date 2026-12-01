"""
Dataset, ImportJob, and ValidationIssue models.
Implements FR-01 (import), DR-01 (fields), DR-02 (validation), DR-03 (traceability).
"""
# Import SQLAlchemy ORM types, Python enums, and Base metadata for dataset ingestion and validation tracking.
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, ForeignKey, Enum as SAEnum
from sqlalchemy.orm import relationship
import enum

from app.core.database import Base


# Enumerate lifecycle states of an uploaded dataset so the UI and API can clearly report import readiness.
class DatasetStatus(str, enum.Enum):
    pending = "pending"
    importing = "importing"
    valid = "valid"
    partial = "partial"  # imported with warnings
    failed = "failed"


# Standardize validation issue categories detected during CSV ingestion (DR-02) for structured reporting.
class IssueType(str, enum.Enum):
    missing_required = "missing_required"
    invalid_type = "invalid_type"
    invalid_range = "invalid_range"
    invalid_date = "invalid_date"
    malformed_id = "malformed_id"
    inconsistent_ref = "inconsistent_ref"
    duplicate_record = "duplicate_record"
    enrollment_exceeds_capacity = "enrollment_exceeds_capacity"
    missing_period = "missing_period"
    inconsistent_modality = "inconsistent_modality"
    impossible_value = "impossible_value"
    warning_only = "warning_only"


# Classify validation findings into blocking errors versus non-blocking warnings to control analysis inclusion.
class IssueSeverity(str, enum.Enum):
    error = "error"      # record excluded from analysis
    warning = "warning"  # record included with caveat


# Define the Dataset ORM model as the top-level container for an imported academic dataset (FR-01, DR-03).
# Tracks provenance, row counts, synthetic-data labeling, and overall validation status.
class Dataset(Base):
    __tablename__ = "datasets"

    # Identity, source filename, uploader reference, row-count summaries, status, and synthetic-data flag.
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    source_filename = Column(String(512), nullable=True)
    imported_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    imported_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    row_count = Column(Integer, default=0)
    valid_row_count = Column(Integer, default=0)
    status = Column(SAEnum(DatasetStatus), default=DatasetStatus.pending)
    is_synthetic = Column(Boolean, default=False)  # Always label synthetic data
    notes = Column(Text, nullable=True)

    # Link this dataset to its importing user, import job history, course records, and demand analysis runs.
    # Relationships
    imported_by_user = relationship("User", back_populates="datasets", foreign_keys=[imported_by_id])
    import_jobs = relationship("ImportJob", back_populates="dataset", cascade="all, delete-orphan")
    course_records = relationship("CourseRecord", back_populates="dataset", cascade="all, delete-orphan")
    analysis_runs = relationship("AnalysisRun", back_populates="dataset")

    # Provide a concise string representation for debugging and logs.
    def __repr__(self):
        return f"<Dataset id={self.id} name={self.name} status={self.status}>"


# Define the ImportJob ORM model to record each ingestion attempt and its row-level validation summary.
# Separating ImportJob from Dataset allows clean auditing of errors, warnings, and failure messages per upload.
class ImportJob(Base):
    __tablename__ = "import_jobs"

    # Job identifier, owning dataset key, execution timestamps, status, and aggregate row outcome counters.
    id = Column(Integer, primary_key=True, index=True)
    dataset_id = Column(Integer, ForeignKey("datasets.id"), nullable=False)
    started_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    completed_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(50), default="running")  # running, completed, failed
    total_rows = Column(Integer, default=0)
    valid_rows = Column(Integer, default=0)
    error_rows = Column(Integer, default=0)
    warning_rows = Column(Integer, default=0)
    error_message = Column(Text, nullable=True)

    # Link the import job to its parent dataset, detailed validation issues, and created course records.
    # Relationships
    dataset = relationship("Dataset", back_populates="import_jobs")
    validation_issues = relationship("ValidationIssue", back_populates="import_job", cascade="all, delete-orphan")
    course_records = relationship("CourseRecord", back_populates="import_job")


# Define the ValidationIssue ORM model to persist individual row/field validation findings (DR-02).
# Storing exact row numbers, issue codes, and raw values lets users diagnose and correct source CSV defects.
class ValidationIssue(Base):
    __tablename__ = "validation_issues"

    # Issue identifier, parent import job key, CSV location, structured taxonomy, severity, and offending raw value.
    id = Column(Integer, primary_key=True, index=True)
    import_job_id = Column(Integer, ForeignKey("import_jobs.id"), nullable=False)
    row_number = Column(Integer, nullable=True)  # 1-based row in the CSV
    field_name = Column(String(100), nullable=True)
    issue_type = Column(SAEnum(IssueType), nullable=False)
    issue_code = Column(String(50), nullable=False)  # stable code e.g. VAL-001
    message = Column(Text, nullable=False)
    severity = Column(SAEnum(IssueSeverity), nullable=False)
    record_included = Column(Boolean, default=False)  # is record still used in analysis?
    raw_value = Column(Text, nullable=True)  # the problematic raw value

    # Back-reference to the ImportJob that detected this validation issue.
    # Relationships
    import_job = relationship("ImportJob", back_populates="validation_issues")
