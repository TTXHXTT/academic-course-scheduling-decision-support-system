"""
Course record model - stores historical academic data.
Implements DR-01: all required academic fields.
Field semantics documented to avoid misinterpretation of missing data as zero.
"""
# Import UTC timestamp helpers and SQLAlchemy ORM types for storing normalized historical course records.
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Float, DateTime, Text, ForeignKey, Boolean
from sqlalchemy.orm import relationship

from app.core.database import Base


# Define the CourseRecord ORM model representing one historical course section offering in a specific term (DR-01).
# Keeping nullable numeric columns and raw CSV snapshots prevents missing data distortion and guarantees DR-03 traceability.
class CourseRecord(Base):
    """
    One row represents one course section offering in one academic term.
    All optional numeric fields use NULL (not 0) for missing data.
    Enrollment > capacity is stored as-is with a validation warning.
    """
    __tablename__ = "course_records"

    # Surrogate primary key for uniquely referencing each imported section record.
    id = Column(Integer, primary_key=True, index=True)

    # Associate each record with its parent dataset and import job for full lineage tracking.
    # Source references (DR-03 traceability)
    dataset_id = Column(Integer, ForeignKey("datasets.id"), nullable=False, index=True)
    import_job_id = Column(Integer, ForeignKey("import_jobs.id"), nullable=True)

    # Identify the course catalog code, human-readable title, and section number for grouping and filtering.
    # Course identification (DR-01)
    course_id = Column(String(50), nullable=False, index=True)  # e.g. "CS-3500"
    course_name = Column(String(255), nullable=True)
    section_id = Column(String(50), nullable=True)  # e.g. "001", "80"

    # Store raw term label alongside parsed year and semester components to support chronological trend sorting.
    # Term information (DR-01)
    term = Column(String(50), nullable=False, index=True)  # e.g. "Fall 2023"
    year = Column(Integer, nullable=True)
    semester = Column(String(20), nullable=True)  # Fall, Spring, Summer, Winter

    # Capture meeting pattern, delivery modality, and campus attributes used in schedule browsing and modality analysis.
    # Scheduling information (DR-01)
    days = Column(String(50), nullable=True)   # e.g. "MWF", "TR"
    times = Column(String(100), nullable=True) # e.g. "09:00-10:15"
    modality = Column(String(50), nullable=True, index=True)  # In-Person, Online, Hybrid
    campus = Column(String(100), nullable=True)

    # Store enrollment, capacity, and demand metrics using NULL for missing values so analytics remain unbiased.
    # Enrollment data (DR-01) - NULL means unknown, 0 means actually zero
    enrollment = Column(Integer, nullable=True)
    capacity = Column(Integer, nullable=True)
    attempted_enrollment = Column(Integer, nullable=True)  # students who tried to enroll
    unmet_demand = Column(Integer, nullable=True)          # attempted - enrolled
    student_demand = Column(Integer, nullable=True)        # explicit demand field if provided

    # Record optional student major and academic level attributes for cohort-based filtering.
    # Student information (DR-01)
    major = Column(String(100), nullable=True, index=True)
    student_level = Column(String(50), nullable=True)  # Freshman, Sophomore, Junior, Senior, Graduate

    # Track validation outcome flags so invalid records are excluded from analytics without losing audit visibility.
    # Flags
    has_warnings = Column(Boolean, default=False)
    excluded_from_analysis = Column(Boolean, default=False)  # True if record has errors

    # Preserve the original CSV row JSON and ingestion timestamp to support end-to-end data auditing.
    # Raw data preservation (DR-03)
    raw_row_json = Column(Text, nullable=True)  # JSON of original CSV row for traceability

    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    # Connect this course record to its owning dataset, import job, and any recommendation evidence citing it.
    # Relationships
    dataset = relationship("Dataset", back_populates="course_records")
    import_job = relationship("ImportJob", back_populates="course_records")
    recommendation_evidence = relationship("RecommendationEvidence", back_populates="course_record")

    # Provide a concise string representation for debugging and ORM inspection.
    def __repr__(self):
        return f"<CourseRecord id={self.id} course_id={self.course_id} term={self.term}>"
