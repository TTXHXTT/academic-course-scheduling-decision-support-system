"""
Data import and validation tests.
SRS Reference: FR-01, DR-01, DR-02
"""
# Import pytest, ImportService, and dataset enums to test CSV ingestion and validation directly against SQLite.
import pytest
from app.services.import_service import ImportService
from app.models.dataset import DatasetStatus, IssueSeverity

# Reusable byte-encoded CSV fixtures covering valid datasets, missing required fields, invalid ranges/types,
# over-capacity warnings, duplicates, missing columns, empty files, and mixed valid/invalid rows.
VALID_CSV = b"""course_id,course_name,section_id,term,year,semester,days,times,modality,campus,enrollment,capacity,attempted_enrollment,unmet_demand,major,student_level
CS-101,Intro to CS,01,Fall 2023,2023,Fall,MWF,09:00-09:50,In-Person,San Bernardino,25,30,28,3,Computer Science,Freshman
CS-101,Intro to CS,02,Spring 2024,2024,Spring,TR,10:00-11:15,In-Person,San Bernardino,28,30,31,3,Computer Science,Freshman
MATH-200,Calculus,01,Fall 2023,2023,Fall,MWF,11:00-11:50,Online,San Bernardino,20,40,,,Mathematics,Sophomore
"""

MISSING_COURSE_ID_CSV = b"""course_id,course_name,section_id,term,year,semester,days,times,modality,campus,enrollment,capacity,attempted_enrollment,unmet_demand,major,student_level
,Missing Course,01,Fall 2023,2023,Fall,MWF,09:00-09:50,In-Person,SB,20,30,,,CS,Freshman
"""

NEGATIVE_ENROLLMENT_CSV = b"""course_id,course_name,section_id,term,year,semester,days,times,modality,campus,enrollment,capacity,attempted_enrollment,unmet_demand,major,student_level
CS-101,Test,01,Fall 2023,2023,Fall,MWF,09:00,In-Person,SB,-10,30,,,CS,Junior
"""

ENROLLMENT_EXCEEDS_CAPACITY_CSV = b"""course_id,course_name,section_id,term,year,semester,days,times,modality,campus,enrollment,capacity,attempted_enrollment,unmet_demand,major,student_level
CS-101,Test,01,Fall 2023,2023,Fall,MWF,09:00,In-Person,SB,35,30,,,CS,Junior
"""

EMPTY_CSV = b""
HEADER_ONLY_CSV = b"course_id,course_name,section_id,term,year,semester,days,times,modality,campus,enrollment,capacity,attempted_enrollment,unmet_demand,major,student_level\n"

DUPLICATE_CSV = b"""course_id,course_name,section_id,term,year,semester,days,times,modality,campus,enrollment,capacity,attempted_enrollment,unmet_demand,major,student_level
CS-101,Test,01,Fall 2023,2023,Fall,MWF,09:00,In-Person,SB,20,30,,,CS,Junior
CS-101,Test,01,Fall 2023,2023,Fall,MWF,09:00,In-Person,SB,20,30,,,CS,Junior
"""

INVALID_NUMERIC_CSV = b"""course_id,course_name,section_id,term,year,semester,days,times,modality,campus,enrollment,capacity,attempted_enrollment,unmet_demand,major,student_level
CS-101,Test,01,Fall 2023,2023,Fall,MWF,09:00,In-Person,SB,abc,xyz,,,CS,Junior
"""

MISSING_COLUMNS_CSV = b"""course_id,enrollment
CS-101,25
"""

PARTIAL_VALID_CSV = b"""course_id,course_name,section_id,term,year,semester,days,times,modality,campus,enrollment,capacity,attempted_enrollment,unmet_demand,major,student_level
CS-101,Good,01,Fall 2023,2023,Fall,MWF,09:00,In-Person,SB,25,30,,,CS,Junior
,Bad,02,Fall 2023,2023,Fall,MWF,09:00,In-Person,SB,20,30,,,CS,Junior
"""


# Verify happy-path CSV ingestion, row counting, and strict None-vs-zero semantics for optional fields.
class TestValidCSVImport:
    # Confirm all rows in a clean CSV are persisted and the import job completes with zero errors.
    def test_imports_all_rows(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(VALID_CSV, "Test", "test.csv")
        assert job.status == "completed"
        assert job.total_rows == 3
        assert job.valid_rows == 3
        assert job.error_rows == 0

    # Confirm clean input generates no error-severity ValidationIssue records.
    def test_no_errors(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(VALID_CSV, "Test", "test.csv")
        errors = [i for i in job.validation_issues if i.severity == IssueSeverity.error]
        assert len(errors) == 0

    # Confirm blank optional demand fields are stored as None rather than 0 so analytics never misreport missing data.
    def test_optional_fields_are_none_not_zero(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(VALID_CSV, "Test", "test.csv")
        from app.models.course_record import CourseRecord
        record = db_session.query(CourseRecord).filter(
            CourseRecord.dataset_id == dataset.id, CourseRecord.course_id == "MATH-200"
        ).first()
        assert record is not None
        assert record.attempted_enrollment is None  # blank, NOT 0
        assert record.unmet_demand is None          # blank, NOT 0


# Verify DR-01 required field enforcement when mandatory columns contain blank values.
class TestMissingRequiredFields:
    # Confirm a blank course_id raises a VAL-002 error issue and increments error_rows.
    def test_missing_course_id_is_error(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(MISSING_COURSE_ID_CSV, "Test", "test.csv")
        assert job.error_rows >= 1
        codes = [i.issue_code for i in job.validation_issues if i.severity == IssueSeverity.error]
        assert "VAL-002" in codes

    # Confirm rows missing a required course_id are excluded from valid CourseRecord persistence.
    def test_missing_course_id_row_excluded(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(MISSING_COURSE_ID_CSV, "Test", "test.csv")
        assert job.valid_rows == 0


# Verify numeric parsing, range checks, and warning-vs-error classification under DR-02.
class TestInvalidValues:
    # Confirm negative enrollment triggers a hard VAL-004 range error.
    def test_negative_enrollment_error(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(NEGATIVE_ENROLLMENT_CSV, "Test", "test.csv")
        codes = [i.issue_code for i in job.validation_issues if i.severity == IssueSeverity.error]
        assert "VAL-004" in codes

    # Confirm non-numeric enrollment/capacity values trigger a VAL-010 type error.
    def test_invalid_numeric_error(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(INVALID_NUMERIC_CSV, "Test", "test.csv")
        codes = [i.issue_code for i in job.validation_issues if i.severity == IssueSeverity.error]
        assert "VAL-010" in codes

    # Confirm enrollment exceeding capacity logs a VAL-006 warning while still retaining the valid row.
    def test_enrollment_exceeds_capacity_is_warning_not_error(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(ENROLLMENT_EXCEEDS_CAPACITY_CSV, "Test", "test.csv")
        codes = [i.issue_code for i in job.validation_issues if i.severity == IssueSeverity.warning]
        assert "VAL-006" in codes
        assert job.valid_rows == 1  # Record retained


# Verify structural edge cases and the DR-02 guarantee that rejected records are never silently dropped.
class TestEdgeCases:
    # Confirm empty CSV uploads complete safely with zero rows and an explicit validation issue.
    def test_empty_file(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(EMPTY_CSV, "Test", "test.csv")
        assert job.total_rows == 0
        assert len(job.validation_issues) > 0

    # Confirm a header-only CSV produces zero total and valid rows without crashing.
    def test_header_only(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(HEADER_ONLY_CSV, "Test", "test.csv")
        assert job.total_rows == 0
        assert job.valid_rows == 0

    # Confirm duplicate (course_id, term, section_id) rows emit a VAL-008 warning.
    def test_duplicate_detected(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(DUPLICATE_CSV, "Test", "test.csv")
        codes = [i.issue_code for i in job.validation_issues if i.severity == IssueSeverity.warning]
        assert "VAL-008" in codes

    # Confirm CSVs lacking mandatory DR-01 headers fail immediately with VAL-001.
    def test_missing_columns_fails(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(MISSING_COLUMNS_CSV, "Test", "test.csv")
        codes = [i.issue_code for i in job.validation_issues if i.severity == IssueSeverity.error]
        assert "VAL-001" in codes

    # Confirm partially valid files still import good rows while recording errors for invalid rows.
    def test_partial_dataset_valid_rows_imported(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(PARTIAL_VALID_CSV, "Test", "test.csv")
        assert job.valid_rows == 1
        assert job.error_rows >= 1

    # Confirm every rejected row is accounted for by at least one recorded error issue (DR-02 no silent loss).
    def test_no_silent_loss_of_rejected_records(self, db_session):
        service = ImportService(db_session)
        dataset, job = service.import_csv(PARTIAL_VALID_CSV, "Test", "test.csv")
        rejected = job.total_rows - job.valid_rows
        errors = len([i for i in job.validation_issues if i.severity == IssueSeverity.error])
        assert errors >= rejected
