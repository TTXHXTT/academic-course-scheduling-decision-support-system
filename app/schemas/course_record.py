# Import Pydantic BaseModel and typing primitives for course record browsing, filtering, and trend APIs.
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime


# Serialize an individual historical CourseRecord section alongside its computed capacity utilization percentage.
class CourseRecordResponse(BaseModel):
    id: int
    course_id: str
    course_name: Optional[str] = None
    section_id: Optional[str] = None
    term: str
    year: Optional[int] = None
    semester: Optional[str] = None
    days: Optional[str] = None
    times: Optional[str] = None
    modality: Optional[str] = None
    campus: Optional[str] = None
    enrollment: Optional[int] = None
    capacity: Optional[int] = None
    attempted_enrollment: Optional[int] = None
    unmet_demand: Optional[int] = None
    student_demand: Optional[int] = None
    major: Optional[str] = None
    student_level: Optional[str] = None
    has_warnings: bool = False
    excluded_from_analysis: bool = False
    capacity_utilization: Optional[float] = None

    # Enable direct serialization from SQLAlchemy CourseRecord ORM objects.
    model_config = {"from_attributes": True}


# Wrap paginated CourseRecordResponse slices with total count and page metadata to keep large dataset views responsive.
class PaginatedCourseRecords(BaseModel):
    items: List[CourseRecordResponse]
    total: int
    page: int
    page_size: int


# Represent aggregated section, enrollment, capacity, and demand metrics for a single course in one academic term.
class TermTrend(BaseModel):
    term: str
    year: Optional[int] = None
    semester: Optional[str] = None
    sections: int = 0
    enrollment: int = 0
    capacity: int = 0
    capacity_utilization: Optional[float] = None
    unmet_demand: int = 0
    student_demand: int = 0


# Aggregate chronological TermTrend entries and overall summary statistics for one course to power trend visualizations.
class CourseTrendSummary(BaseModel):
    course_id: str
    course_name: Optional[str] = None
    terms: List[TermTrend] = []
    total_sections: int = 0
    total_enrollment: int = 0
    total_capacity: int = 0
    overall_utilization_pct: Optional[float] = None
    total_unmet_demand: int = 0
    total_student_demand: int = 0
    trend_direction: str = "INSUFFICIENT_DATA"
    trend_slope: Optional[float] = None


# Envelope returning all per-course trend summaries keyed by course_id for a selected dataset.
class CourseTrendsResponse(BaseModel):
    dataset_id: int
    courses: Dict[str, CourseTrendSummary]


# Validate structured query filters and pagination parameters when searching historical course records.
class CourseRecordFilter(BaseModel):
    course_id: Optional[str] = None
    term: Optional[str] = None
    modality: Optional[str] = None
    major: Optional[str] = None
    student_level: Optional[str] = None
    year: Optional[int] = None
    exclude_errors: bool = True
    page: int = 1
    page_size: int = 50
