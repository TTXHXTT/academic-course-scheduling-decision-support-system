"""
Pydantic schemas for student class scheduling.
"""
# Import typing helpers, datetime, and Pydantic BaseModel for student portal schedule endpoints.
from typing import Optional, List
from datetime import datetime
from pydantic import BaseModel


# Validate payloads when a student adds a course section to their personal schedule with optional grade mode and notes.
class AddClassRequest(BaseModel):
    course_record_id: int
    grade_mode: Optional[str] = "Letter Grade"
    status: Optional[str] = "Enrolled"
    notes: Optional[str] = None


# Validate partial updates when a student modifies an existing scheduled section, status, grade mode, or notes.
class ModifyScheduleRequest(BaseModel):
    course_record_id: Optional[int] = None
    grade_mode: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None


# Serialize browseable course section metadata from CourseRecord for the student class catalog view.
class ClassInfoResponse(BaseModel):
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
    major: Optional[str] = None
    student_level: Optional[str] = None

    # Enable direct Pydantic serialization from SQLAlchemy CourseRecord ORM instances.
    model_config = {"from_attributes": True}


# Represent a single enrolled/planned schedule entry joined with its underlying CourseRecord meeting and seat details.
class StudentScheduleItem(BaseModel):
    schedule_id: int
    course_record_id: int
    course_id: str
    course_name: Optional[str] = None
    section_id: Optional[str] = None
    term: str
    days: Optional[str] = None
    times: Optional[str] = None
    modality: Optional[str] = None
    campus: Optional[str] = None
    enrollment: Optional[int] = None
    capacity: Optional[int] = None
    status: str
    grade_mode: Optional[str] = "Letter Grade"
    notes: Optional[str] = None
    added_at: datetime


# Envelope returning a student's identity summary, total class/unit counts, and full list of scheduled classes.
class StudentScheduleListResponse(BaseModel):
    student_id: Optional[str] = None
    student_name: str
    student_email: str
    total_classes: int
    total_units: Optional[int] = None
    classes: List[StudentScheduleItem]
