"""
Neon PostgreSQL Live Data & Health API endpoints.
Exposes live connectivity checks, CSUSB relational catalog/section queries,
data-quality flags, and on-demand dataset sync directly from the Group 5 Neon branch.
"""
import csv
import io
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models.user import User
from app.services.import_service import ImportService
from app.services.analysis_service import AnalysisService
from app.services.recommendation_service import RecommendationService
from app.services.audit_service import AuditService
from app.api.deps import get_current_user, can_import_data

router = APIRouter(prefix="/api/neon", tags=["neon"])


# Return 503 on Postgres-only routes when running against the local SQLite fallback
def _require_postgres(db: Session) -> None:
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect != "postgresql":
        raise HTTPException(
            status_code=503,
            detail="Neon PostgreSQL backend is not active. Configure DATABASE_URL in .env to connect to Neon.",
        )


# Public diagnostic check for Neon reachability and active table row counts
@router.get("/health")
def neon_health(db: Session = Depends(get_db)):
    """Check live Neon PostgreSQL connectivity and return active table row counts."""
    dialect = db.bind.dialect.name if db.bind is not None else "unknown"
    is_neon = dialect == "postgresql" and "neon.tech" in settings.DATABASE_URL

    if dialect != "postgresql":
        return {
            "connected": True,
            "backend": dialect,
            "is_neon": False,
            "status": "local_fallback",
            "message": "Running on local SQLite fallback; set Neon DATABASE_URL in .env for cloud PostgreSQL.",
        }

    # Pull server metadata and row counts across both ACS and CSUSB Neon tables
    info = db.execute(text("SELECT current_database(), current_user, version()")).fetchone()
    counts = db.execute(
        text(
            """
            SELECT
                (SELECT COUNT(*) FROM users) AS users,
                (SELECT COUNT(*) FROM datasets) AS datasets,
                (SELECT COUNT(*) FROM course_records) AS course_records,
                (SELECT COUNT(*) FROM analysis_runs) AS analysis_runs,
                (SELECT COUNT(*) FROM course_analyses) AS course_analyses,
                (SELECT COUNT(*) FROM recommendations) AS recommendations,
                (SELECT COUNT(*) FROM course) AS neon_courses,
                (SELECT COUNT(*) FROM course_section) AS neon_sections,
                (SELECT COUNT(*) FROM section_enrollment) AS neon_enrollments,
                (SELECT COUNT(*) FROM academic_term) AS neon_terms,
                (SELECT COUNT(*) FROM instructor) AS neon_instructors,
                (SELECT COUNT(*) FROM student_course_need) AS neon_student_needs,
                (SELECT COUNT(*) FROM acs_data_quality_flags) AS neon_quality_flags
            """
        )
    ).mappings().first()

    return {
        "connected": True,
        "backend": "postgresql",
        "is_neon": is_neon,
        "status": "healthy",
        "database": info[0],
        "user": info[1],
        "postgres_version": info[2].split(" on ")[0] if info and info[2] else None,
        "counts": dict(counts) if counts else {},
    }


@router.get("/courses")
def list_neon_courses(
    search: Optional[str] = Query(None, description="Filter by course_id or course_title"),
    limit: int = Query(default=150, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch live CSUSB course catalog rows directly from Neon PostgreSQL."""
    _require_postgres(db)
    if search:
        rows = db.execute(
            text(
                """
                SELECT course_id, course_title, department, units, prerequisites, in_catalog
                FROM course
                WHERE course_id ILIKE :q OR course_title ILIKE :q
                ORDER BY course_id
                LIMIT :limit
                """
            ),
            {"q": f"%{search.strip()}%", "limit": limit},
        ).mappings().all()
    else:
        rows = db.execute(
            text(
                """
                SELECT course_id, course_title, department, units, prerequisites, in_catalog
                FROM course
                ORDER BY course_id
                LIMIT :limit
                """
            ),
            {"limit": limit},
        ).mappings().all()

    return {"total": len(rows), "items": [dict(r) for r in rows]}


# Joins Neon's normalized course, term, enrollment, and instructor tables with optional filters
@router.get("/sections")
def list_neon_sections(
    course_id: Optional[str] = Query(None),
    term_code: Optional[str] = Query(None),
    modality: Optional[str] = Query(None),
    limit: int = Query(default=100, ge=1, le=2000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch live joined CSUSB course sections and enrollment counts from Neon PostgreSQL."""
    _require_postgres(db)
    rows = db.execute(
        text(
            """
            SELECT
                cs.section_id,
                c.course_id,
                c.course_title,
                cs.section_number,
                t.term_code,
                t.term_year,
                t.term_type,
                cs.meeting_days,
                cs.meeting_time,
                cs.modality,
                cs.campus,
                COALESCE(se.enrollment_count, 0) AS enrollment_count,
                COALESCE(se.enrollment_capacity, 0) AS enrollment_capacity,
                COALESCE(se.waitlist_count, 0) AS waitlist_count,
                COALESCE(i.instructor_name, 'Staff') AS instructor_name
            FROM course_section cs
            JOIN course c ON cs.course_id = c.course_id
            JOIN academic_term t ON cs.term_id = t.term_id
            LEFT JOIN section_enrollment se ON cs.section_id = se.section_id
            LEFT JOIN instructor i ON cs.instructor_1_id = i.instructor_id
            WHERE (:course_id IS NULL OR c.course_id ILIKE :course_pattern)
              AND (:term_code IS NULL OR t.term_code ILIKE :term_pattern)
              AND (:modality IS NULL OR cs.modality ILIKE :modality_pattern)
            ORDER BY t.term_year DESC, t.term_code, c.course_id, cs.section_number
            LIMIT :limit
            """
        ),
        {
            "course_id": course_id,
            "course_pattern": f"%{course_id.strip()}%" if course_id else None,
            "term_code": term_code,
            "term_pattern": f"%{term_code.strip()}%" if term_code else None,
            "modality": modality,
            "modality_pattern": f"%{modality.strip()}%" if modality else None,
            "limit": limit,
        },
    ).mappings().all()

    return {"total": len(rows), "items": [dict(r) for r in rows]}


@router.get("/data-quality-flags")
def list_neon_data_quality_flags(
    course_id: Optional[str] = Query(None),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch live data-quality flags from Neon's acs_data_quality_flags view."""
    _require_postgres(db)
    rows = db.execute(
        text(
            """
            SELECT term_code, class_number, course_id, issue, detail, section_number, section_id
            FROM acs_data_quality_flags
            WHERE (:course_id IS NULL OR course_id ILIKE :course_pattern)
            ORDER BY term_code DESC, course_id
            LIMIT :limit
            """
        ),
        {
            "course_id": course_id,
            "course_pattern": f"%{course_id.strip()}%" if course_id else None,
            "limit": limit,
        },
    ).mappings().all()

    return {"total": len(rows), "items": [dict(r) for r in rows]}


# Pulls live Neon sections into an ACS dataset, runs analysis, and refreshes recommendations (scheduler/admin only)
@router.post("/sync")
def sync_neon_sections_to_acs(
    dataset_name: str = Query(default="Neon CSUSB Live Sync"),
    db: Session = Depends(get_db),
    current_user: User = Depends(can_import_data),
):
    """Sync live CSUSB sections from Neon relational tables into ACS datasets & run demand analysis."""
    _require_postgres(db)
    rows = db.execute(
        text(
            """
            SELECT
                c.course_id,
                c.course_title AS course_name,
                cs.section_number AS section_id,
                (t.term_type || ' ' || t.term_year::text) AS term,
                t.term_year AS year,
                t.term_type AS semester,
                COALESCE(cs.meeting_days, 'TBA') AS days,
                COALESCE(cs.meeting_time, 'TBA') AS times,
                COALESCE(cs.modality, 'In-Person') AS modality,
                COALESCE(cs.campus, 'San Bernardino') AS campus,
                COALESCE(se.enrollment_count, 0) AS enrollment,
                COALESCE(se.enrollment_capacity, 30) AS capacity,
                (COALESCE(se.enrollment_count, 0) + COALESCE(se.waitlist_count, 0)) AS attempted_enrollment,
                COALESCE(se.waitlist_count, 0) AS unmet_demand
            FROM course_section cs
            JOIN course c ON cs.course_id = c.course_id
            JOIN academic_term t ON cs.term_id = t.term_id
            LEFT JOIN section_enrollment se ON cs.section_id = se.section_id
            ORDER BY t.term_year ASC, t.term_code, c.course_id, cs.section_number
            """
        )
    ).mappings().all()

    if not rows:
        raise HTTPException(status_code=404, detail="No course_section records found in Neon.")

    # Route live rows through ImportService via an in-memory CSV so validation matches manual uploads
    buf = io.StringIO()
    fieldnames = [
        "course_id", "course_name", "section_id", "term", "year", "semester",
        "days", "times", "modality", "campus", "enrollment", "capacity",
        "attempted_enrollment", "unmet_demand",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for r in rows:
        writer.writerow(dict(r))

    dataset, job = ImportService(db).import_csv(
        file_content=buf.getvalue().encode("utf-8"),
        dataset_name=dataset_name,
        source_filename="neon_live_sync.csv",
        user=current_user,
        is_synthetic=False,
        description="Live synchronized CSUSB course sections from Neon PostgreSQL relational schema.",
    )

    run = AnalysisService(db).run_analysis(
        dataset_id=dataset.id,
        user=current_user,
        name=f"{dataset_name} Analysis",
        is_baseline=False,
    )
    recs = RecommendationService(db).generate_recommendations(run.id)

    AuditService(db).log(
        "neon.sync",
        actor=current_user,
        entity_type="Dataset",
        entity_id=dataset.id,
        detail=f"Synced {job.valid_rows} live sections from Neon into dataset {dataset.id} (run {run.id}, {len(recs)} recs)",
    )

    return {
        "dataset_id": dataset.id,
        "analysis_run_id": run.id,
        "total_rows": job.total_rows,
        "valid_rows": job.valid_rows,
        "error_rows": job.error_rows,
        "courses_analyzed": run.courses_analyzed,
        "recommendations_generated": len(recs),
    }
