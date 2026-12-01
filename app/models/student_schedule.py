"""
Student schedule model - stores courses added to a student's personal schedule.
"""
# Import UTC datetime utilities and SQLAlchemy ORM types for student schedule persistence.
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from sqlalchemy.orm import relationship

from app.core.database import Base


# Define the StudentSchedule ORM model linking a student user to a selected historical or offered CourseRecord.
# Enables students to build, view, and update personal class schedules inside the ACS student portal.
class StudentSchedule(Base):
    """
    Represents a class section added by a student to their schedule.
    Stores relationship to CourseRecord so full class details are available.
    """
    __tablename__ = "student_schedules"

    # Primary key, cascading foreign keys to users and course_records, student ID, status, grade mode, and metadata.
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id = Column(String(9), nullable=False, index=True)
    course_record_id = Column(Integer, ForeignKey("course_records.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(20), default="Enrolled", nullable=False)
    grade_mode = Column(String(30), default="Letter Grade", nullable=True)
    notes = Column(String(255), nullable=True)
    added_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    # Connect each schedule entry to its owning student User and referenced CourseRecord section details.
    # Relationships
    student = relationship("User", back_populates="student_schedules")
    course_record = relationship("CourseRecord")

    # Provide a concise string representation for debugging schedule operations.
    def __repr__(self):
        return f"<StudentSchedule student={self.student_id} course_record_id={self.course_record_id}>"
