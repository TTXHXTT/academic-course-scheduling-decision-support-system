"""
Acceptance & Regression Tests for the Four Correctness Bugs.
Ensures previously identified correctness defects cannot regress across future PRs.

Covered Correctness Bugs:
  Bug 1 (FR-05 / FR-06): Recommendations API payload shape, field alignment,
      filtering, administrative override persistence (PUT /status), and audit trail.
  Bug 2 (FR-07 / FR-08): What-If Scenario type/parameter aliases, multi-section
      additions, simulated disclaimers, and historical baseline immutability.
  Bug 3 (FR-04 / DR-02 / NFR-04): Analytics calculation integrity (seat-weighted
      utilization vs. unweighted mean, zero-capacity safety, None vs. 0 enrollment,
      unmet demand never inferred, and zero silent row loss on CSV import).
  Bug 4 (NFR-01): JWT subject resolution across numeric IDs, campus emails, and
      9-digit student IDs without 500 crashes, plus strict RBAC enforcement.
"""
# Standard-library JSON parser and pytest test framework imports for regression assertions.
import json
import pytest

# Imports application models, security helpers, and analytics primitives under test.
from app.core.security import create_access_token, hash_password
from app.models.user import User, UserRole
from app.models.course_record import CourseRecord
from app.models.analysis import CourseAnalysis
from app.models.recommendation import Recommendation
from app.models.audit import AuditEvent
from app.analytics.demand_engine import DemandEngine, AnalysisParameters
from app.analytics.metrics import (
    SectionData,
    compute_section_utilization,
    compute_weighted_utilization,
    compute_unmet_demand,
)


# Seeds a realistic multi-term dataset and executes baseline analysis + recommendations
# so acceptance tests exercise the complete live FastAPI + SQLAlchemy stack.
def _seed_dataset_and_analysis(test_client, headers):
    csv_bytes = (
        b"course_id,course_name,section_id,term,year,semester,days,times,modality,campus,"
        b"enrollment,capacity,attempted_enrollment,unmet_demand,major,student_level\n"
        b"CSE-2010,Computer Science I,01,Fall 2024,2024,Fall,MW,10:00-11:15,In-Person,San Bernardino,30,30,36,6,CSE,Sophomore\n"
        b"CSE-2010,Computer Science I,02,Spring 2025,2025,Spring,TR,13:00-14:15,In-Person,San Bernardino,29,30,34,4,CSE,Sophomore\n"
        b"CSE-2010,Computer Science I,01,Fall 2025,2025,Fall,MW,10:00-11:15,In-Person,San Bernardino,30,30,38,8,CSE,Sophomore\n"
        b"CSE-4500,Special Topics,01,Fall 2024,2024,Fall,TR,16:00-17:15,Online,San Bernardino,8,30,8,0,CSE,Senior\n"
        b"CSE-4500,Special Topics,01,Spring 2025,2025,Spring,TR,16:00-17:15,Online,San Bernardino,9,30,9,0,CSE,Senior\n"
    )
    upload = test_client.post(
        "/api/datasets/upload",
        headers=headers,
        files={"file": ("acceptance.csv", csv_bytes, "text/csv")},
        data={"name": "AcceptanceBaseline", "is_synthetic": "true"},
    )
    assert upload.status_code == 200, upload.text
    dataset_id = upload.json()["dataset_id"]

    run = test_client.post(
        "/api/analysis/run",
        headers=headers,
        json={"dataset_id": dataset_id, "name": "Acceptance Run", "is_baseline": True},
    )
    assert run.status_code == 200, run.text
    return dataset_id, run.json()["id"]


# =============================================================================
# ACCEPTANCE BUG 1: Recommendations API Contract & FR-06 Override Persistence
# =============================================================================
class TestBug1RecommendationsAndOverrides:
    """Prevents regression of broken recommendation loading and missing FR-06 overrides."""

    # Verifies GET /api/recommendations returns a JSON array with live schema fields
    # and supports both canonical and legacy alias query filters.
    def test_recommendations_returns_list_with_required_fields_and_filters(
        self, test_client, auth_headers_scheduler
    ):
        _, run_id = _seed_dataset_and_analysis(test_client, auth_headers_scheduler)

        resp = test_client.get(
            f"/api/recommendations?analysis_run_id={run_id}",
            headers=auth_headers_scheduler,
        )
        assert resp.status_code == 200
        recs = resp.json()
        assert isinstance(recs, list), "Recommendations API must return a JSON list"
        assert len(recs) > 0, "Expected recommendations for high-demand & low-utilization courses"

        # Every recommendation must expose the fields consumed by recommendations.html
        required_keys = {
            "id", "course_id", "category", "category_label", "priority",
            "title", "explanation", "rule_applied", "action_status",
            "decision_notes", "evidence",
        }
        for rec in recs:
            assert required_keys.issubset(rec.keys())
            assert rec["action_status"] == "PENDING"

        # Filtering by course_id and priority must narrow results accurately
        cse_recs = test_client.get(
            f"/api/recommendations?analysis_run_id={run_id}&course_id=CSE-2010&priority=high",
            headers=auth_headers_scheduler,
        )
        assert cse_recs.status_code == 200
        assert len(cse_recs.json()) >= 1
        assert all(r["course_id"] == "CSE-2010" and r["priority"] == "high" for r in cse_recs.json())

    # Verifies PUT /api/recommendations/{id}/status persists administrative overrides
    # (ACCEPTED/REJECTED/MODIFIED) with justification notes and creates an audit record.
    def test_recommendation_override_persists_and_audits(
        self, test_client, db_session, auth_headers_admin
    ):
        _, run_id = _seed_dataset_and_analysis(test_client, auth_headers_admin)
        recs = test_client.get(
            f"/api/recommendations?analysis_run_id={run_id}",
            headers=auth_headers_admin,
        ).json()
        rec_id = recs[0]["id"]

        note = "Approved 1 additional section for Fall 2026 pending adjunct hire."
        put_resp = test_client.put(
            f"/api/recommendations/{rec_id}/status",
            headers=auth_headers_admin,
            json={"action_status": "accepted", "decision_notes": note},
        )
        assert put_resp.status_code == 200, put_resp.text
        updated = put_resp.json()
        assert updated["action_status"] == "ACCEPTED"
        assert updated["decision_notes"] == note
        assert updated["reviewed_by_id"] is not None
        assert updated["reviewed_at"] is not None

        # Verify persistence via independent GET and status filter
        fetched = test_client.get(f"/api/recommendations/{rec_id}", headers=auth_headers_admin)
        assert fetched.status_code == 200
        assert fetched.json()["action_status"] == "ACCEPTED"
        assert fetched.json()["decision_notes"] == note

        filtered = test_client.get(
            f"/api/recommendations?analysis_run_id={run_id}&action_status=ACCEPTED",
            headers=auth_headers_admin,
        )
        assert any(r["id"] == rec_id for r in filtered.json())

        # Verify FR-06 / DR-03 audit trail entry exists in database
        audit_row = (
            db_session.query(AuditEvent)
            .filter(
                AuditEvent.action == "recommendation.override",
                AuditEvent.entity_id == rec_id,
            )
            .first()
        )
        assert audit_row is not None
        assert "ACCEPTED" in (audit_row.detail or "")

    # Verifies recommendations.html binds to live array payloads and updated field names
    # rather than deprecated res.items or recommendation_type properties.
    def test_recommendations_template_uses_live_schema_bindings(self, test_client):
        html = test_client.get("/recommendations").text
        assert "Array.isArray(res)" in html
        assert "category_label" in html
        assert "action_status" in html
        assert "exportRecommendationsCSV" in html


# =============================================================================
# ACCEPTANCE BUG 2: What-If Scenario Aliases, Math & Baseline Immutability
# =============================================================================
class TestBug2WhatIfScenariosAndImmutability:
    """Prevents regression of 422 alias errors, wrong section counts, and baseline mutation."""

    # Verifies add_section honors sections_to_add and section_capacity parameter aliases
    # and computes exact utilization drop without altering original database rows.
    def test_add_multiple_sections_with_alias_params_and_immutability(
        self, test_client, db_session, auth_headers_scheduler
    ):
        dataset_id, run_id = _seed_dataset_and_analysis(test_client, auth_headers_scheduler)

        before_records = (
            db_session.query(CourseRecord)
            .filter(CourseRecord.dataset_id == dataset_id, CourseRecord.course_id == "CSE-2010")
            .count()
        )
        before_analysis = (
            db_session.query(CourseAnalysis)
            .filter(CourseAnalysis.analysis_run_id == run_id, CourseAnalysis.course_id == "CSE-2010")
            .first()
        )
        before_util = before_analysis.avg_utilization_pct

        # Submit scenario using UI parameter aliases (sections_to_add, section_capacity)
        resp = test_client.post(
            "/api/scenarios",
            headers=auth_headers_scheduler,
            json={
                "name": "Add 2 Sections of CSE-2010",
                "description": "Verify multi-section addition lowers utilization",
                "baseline_analysis_id": run_id,
                "scenario_type": "add_section",
                "parameters": {
                    "course_id": "CSE-2010",
                    "sections_to_add": 2,
                    "section_capacity": 30,
                },
            },
        )
        assert resp.status_code == 200, resp.text
        scen = resp.json()
        assert scen["status"] == "completed"

        affected = [r for r in scen["results"] if r["course_id"] == "CSE-2010"]
        assert len(affected) == 1
        row = affected[0]
        assert row["is_affected"] is True
        assert row["baseline_sections"] == 3
        assert row["scenario_sections"] == 5  # 3 original + 2 added
        # Enrollment = 30+29+30 = 89; capacity = 90 -> 150; util = 89/150*100 = 59.333%
        assert abs(row["baseline_utilization_pct"] - (89 / 90 * 100)) < 0.05
        assert abs(row["scenario_utilization_pct"] - (89 / 150 * 100)) < 0.05

        # Confirm explicit simulation marker and warning disclaimers
        sim_val = json.loads(row["scenario_value_json"])
        warnings = json.loads(row["warnings_json"])
        assert sim_val["is_simulated"] is True
        assert any("SIMULATED RESULTS" in w for w in warnings)

        # Confirm original historical CourseRecord and baseline CourseAnalysis are untouched
        db_session.expire_all()
        after_records = (
            db_session.query(CourseRecord)
            .filter(CourseRecord.dataset_id == dataset_id, CourseRecord.course_id == "CSE-2010")
            .count()
        )
        after_analysis = (
            db_session.query(CourseAnalysis)
            .filter(CourseAnalysis.analysis_run_id == run_id, CourseAnalysis.course_id == "CSE-2010")
            .first()
        )
        assert after_records == before_records
        assert after_analysis.avg_utilization_pct == before_util

    # Verifies UI scenario type aliases (adjust_capacity, cancel_section) and demand_increase
    # parameter alias (increase_percentage) all succeed instead of returning 422.
    def test_scenario_type_and_parameter_aliases_accepted(
        self, test_client, auth_headers_scheduler
    ):
        _, run_id = _seed_dataset_and_analysis(test_client, auth_headers_scheduler)

        # Alias 1: adjust_capacity -> change_capacity
        cap_resp = test_client.post(
            "/api/scenarios",
            headers=auth_headers_scheduler,
            json={
                "name": "Expand Capacity Alias",
                "baseline_analysis_id": run_id,
                "scenario_type": "adjust_capacity",
                "parameters": {"course_id": "CSE-2010", "section_capacity": 45},
            },
        )
        assert cap_resp.status_code == 200, cap_resp.text
        cap_row = next(r for r in cap_resp.json()["results"] if r["course_id"] == "CSE-2010")
        assert cap_row["scenario_capacity"] == 45
        assert cap_row["scenario_utilization_pct"] < cap_row["baseline_utilization_pct"]

        # Alias 2: cancel_section -> limit_sections
        lim_resp = test_client.post(
            "/api/scenarios",
            headers=auth_headers_scheduler,
            json={
                "name": "Consolidate Sections Alias",
                "baseline_analysis_id": run_id,
                "scenario_type": "cancel_section",
                "parameters": {"course_id": "CSE-2010", "max_sections": 1},
            },
        )
        assert lim_resp.status_code == 200, lim_resp.text
        lim_row = next(r for r in lim_resp.json()["results"] if r["course_id"] == "CSE-2010")
        assert lim_row["scenario_sections"] == 1

        # Alias 3: demand_increase with increase_percentage
        inc_resp = test_client.post(
            "/api/scenarios",
            headers=auth_headers_scheduler,
            json={
                "name": "20% Demand Growth Alias",
                "baseline_analysis_id": run_id,
                "scenario_type": "demand_increase",
                "parameters": {"course_id": "CSE-4500", "increase_percentage": 20},
            },
        )
        assert inc_resp.status_code == 200, inc_resp.text
        inc_row = next(r for r in inc_resp.json()["results"] if r["course_id"] == "CSE-4500")
        assert inc_row["scenario_utilization_pct"] > inc_row["baseline_utilization_pct"]


# =============================================================================
# ACCEPTANCE BUG 3: Analytics Mathematical & Data-Quality Integrity
# =============================================================================
class TestBug3AnalyticsAndDataQualityIntegrity:
    """Prevents regression of weighted utilization, zero-capacity, null-vs-zero, and import loss bugs."""

    # Verifies aggregate utilization uses seat-weighted sum(enrollment)/sum(capacity)*100
    # rather than naive unweighted average of section percentages.
    def test_weighted_utilization_not_unweighted_mean(self):
        sections = [
            SectionData("CSE-3100", "Fall 2024", 2024, enrollment=10, capacity=10),   # 100%
            SectionData("CSE-3100", "Fall 2024", 2024, enrollment=50, capacity=100),  # 50%
        ]
        weighted = compute_weighted_utilization(sections)
        # Weighted: (10+50)/(10+100)*100 = 54.545...% (unweighted bug would be 75.0%)
        assert weighted == pytest.approx(60 / 110 * 100, rel=1e-4)
        assert abs(weighted - 75.0) > 10.0

    # Verifies zero/negative capacity returns None (never ZeroDivisionError or bogus 0%),
    # None enrollment is never coerced to 0, and unmet demand is never inferred from enrollment alone.
    def test_zero_capacity_null_enrollment_and_unmet_demand_guards(self):
        assert compute_section_utilization(25, 0) is None
        assert compute_section_utilization(25, -5) is None
        assert compute_section_utilization(None, 30) is None

        sections = [
            SectionData("CSE-3300", "Fall 2024", 2024, enrollment=30, capacity=30),
            SectionData("CSE-3300", "Spring 2025", 2025, enrollment=None, capacity=30),
            SectionData("CSE-3300", "Fall 2025", 2025, enrollment=20, capacity=0),
        ]
        engine = DemandEngine(AnalysisParameters())
        result = engine.analyze(sections)
        metrics = result.course_metrics["CSE-3300"]

        # Only the valid section (30/30) contributes to weighted utilization (100%)
        assert metrics.avg_utilization_pct == pytest.approx(100.0)
        # Missing enrollment (None) must NOT be treated as 0 (avg of [30, 20] = 25.0, not 16.67)
        assert metrics.avg_enrollment == pytest.approx(25.0)
        # Unmet demand must NOT be inferred from enrollment == capacity alone
        has_unmet, total_unmet, avg_unmet = compute_unmet_demand(sections)
        assert has_unmet is False
        assert total_unmet is None
        assert avg_unmet is None

    # Verifies invalid CSV rows are excluded from analytics AND explicitly logged as
    # ValidationIssue records (DR-02: zero silent data loss).
    def test_import_no_silent_data_loss_and_excludes_invalid_rows(
        self, test_client, auth_headers_scheduler
    ):
        mixed_csv = (
            b"course_id,course_name,section_id,term,year,semester,days,times,modality,campus,enrollment,capacity\n"
            b"CSE-1100,Intro CS,01,Fall 2025,2025,Fall,MW,09:00,In-Person,San Bernardino,25,30\n"
            b",Missing Course ID,01,Fall 2025,2025,Fall,MW,09:00,In-Person,San Bernardino,20,30\n"
            b"CSE-1100,Intro CS,02,Fall 2025,2025,Fall,TR,10:00,In-Person,San Bernardino,-4,30\n"
        )
        res = test_client.post(
            "/api/datasets/upload",
            headers=auth_headers_scheduler,
            files={"file": ("mixed.csv", mixed_csv, "text/csv")},
            data={"name": "MixedQuality", "is_synthetic": "true"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["total_rows"] == 3
        assert body["valid_rows"] == 1
        assert body["error_rows"] == 2

        issues = test_client.get(
            f"/api/datasets/{body['dataset_id']}/validation-issues",
            headers=auth_headers_scheduler,
        )
        assert issues.status_code == 200
        assert len(issues.json()) >= 2


# =============================================================================
# ACCEPTANCE BUG 4: JWT Subject Resolution & Strict RBAC Enforcement
# =============================================================================
class TestBug4JwtSubjectResolutionAndRbac:
    """Prevents regression of ValueError crashes on string JWT subjects and RBAC bypasses."""

    # Verifies get_current_user accepts JWT tokens whose `sub` claim is an integer ID,
    # a campus email address, or a 9-digit student ID, and returns 401 (never 500) on invalid sub.
    def test_jwt_sub_resolves_id_email_student_id_and_rejects_unknown(
        self, test_client, db_session
    ):
        user = User(
            email="chair.bug4@csusb.edu",
            student_id="009876543",
            hashed_password=hash_password("123456"),
            full_name="Dr. Bug Four Chair",
            role=UserRole.department_chair,
            is_active=True,
        )
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)

        # 1. Numeric user ID in `sub`
        tok_id = create_access_token({"sub": str(user.id), "role": user.role.value})
        r1 = test_client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok_id}"})
        assert r1.status_code == 200 and r1.json()["email"] == user.email

        # 2. Email string in `sub` (previously crashed with ValueError: int('chair.bug4@csusb.edu'))
        tok_email = create_access_token({"sub": user.email, "role": user.role.value})
        r2 = test_client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok_email}"})
        assert r2.status_code == 200 and r2.json()["id"] == user.id

        # 3. 9-digit student_id string in `sub`
        tok_sid = create_access_token({"sub": user.student_id, "role": user.role.value})
        r3 = test_client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok_sid}"})
        assert r3.status_code == 200 and r3.json()["id"] == user.id

        # 4. Unknown non-numeric `sub` must cleanly return 401 Unauthorized, NEVER 500
        tok_bad = create_access_token({"sub": "ghost@csusb.edu", "role": "admin"})
        r4 = test_client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok_bad}"})
        assert r4.status_code == 401

    # Verifies role-based access control across all stakeholder roles on privileged endpoints.
    def test_rbac_enforcement_across_roles(self, test_client, db_session):
        roles = {
            "admin": UserRole.admin,
            "chair": UserRole.department_chair,
            "scheduler": UserRole.academic_scheduler,
            "coordinator": UserRole.program_coordinator,
            "student": UserRole.student,
        }
        headers_by_role = {}
        for key, role in roles.items():
            u = User(
                email=f"{key}.rbac@csusb.edu",
                hashed_password=hash_password("123456"),
                full_name=f"RBAC {key}",
                role=role,
                is_active=True,
            )
            db_session.add(u)
            db_session.commit()
            db_session.refresh(u)
            tok = create_access_token({"sub": str(u.id), "role": role.value})
            headers_by_role[key] = {"Authorization": f"Bearer {tok}"}

        csv_payload = b"course_id,term,enrollment,capacity\nCSE-1100,Fall 2025,20,30\n"

        # Upload allowed for admin & scheduler; blocked (403) for coordinator & student
        for forbidden in ("coordinator", "student"):
            r = test_client.post(
                "/api/datasets/upload",
                headers=headers_by_role[forbidden],
                files={"file": ("t.csv", csv_payload, "text/csv")},
                data={"name": f"Block_{forbidden}"},
            )
            assert r.status_code == 403, f"{forbidden} should not be allowed to upload datasets"

        # Audit log allowed for admin & department_chair; blocked (403) for others
        for allowed in ("admin", "chair"):
            assert test_client.get("/api/audit/", headers=headers_by_role[allowed]).status_code == 200
        for forbidden in ("scheduler", "coordinator", "student"):
            assert test_client.get("/api/audit/", headers=headers_by_role[forbidden]).status_code == 403
