"""
End-to-End System & Integration Tests (Frontend <-> API <-> Database).
Verifies full vertical slices once HTML/JS frontend assets, FastAPI REST endpoints,
service/analytics engines, and SQL database persistence are wired together.

SRS References: FR-01 through FR-08, DR-01 through DR-03, NFR-01 through NFR-05.
"""
# Standard-library regex and JSON tools plus pytest for end-to-end assertions.
import json
import re
import pytest

# Application ORM models and security helpers for verifying persisted database state.
from app.core.security import hash_password
from app.models.user import User, UserRole
from app.models.dataset import Dataset, ImportJob, ValidationIssue
from app.models.course_record import CourseRecord
from app.models.analysis import AnalysisRun, CourseAnalysis
from app.models.recommendation import Recommendation, RecommendationEvidence
from app.models.scenario import Scenario, ScenarioResult
from app.models.audit import AuditEvent


# Realistic multi-term CSV containing high-demand courses, growing trends,
# low-utilization courses, unmet demand, and one intentionally malformed row
# so the full vertical pipeline exercises every functional & data requirement.
SYSTEM_TEST_CSV = (
    b"course_id,course_name,section_id,term,year,semester,days,times,modality,campus,"
    b"enrollment,capacity,attempted_enrollment,unmet_demand,major,student_level\n"
    b"CSE-2010,Computer Science I,01,Fall 2023,2023,Fall,MW,10:00-11:15,In-Person,San Bernardino,24,30,24,0,CSE,Sophomore\n"
    b"CSE-2010,Computer Science I,01,Spring 2024,2024,Spring,MW,10:00-11:15,In-Person,San Bernardino,28,30,31,3,CSE,Sophomore\n"
    b"CSE-2010,Computer Science I,01,Fall 2024,2024,Fall,MW,10:00-11:15,In-Person,San Bernardino,30,30,37,7,CSE,Sophomore\n"
    b"CSE-2010,Computer Science I,02,Fall 2024,2024,Fall,TR,14:00-15:15,Online,San Bernardino,30,30,35,5,CSE,Sophomore\n"
    b"CSE-4010,Senior Seminar,01,Fall 2023,2023,Fall,TR,16:00-17:15,In-Person,San Bernardino,10,30,10,0,CSE,Senior\n"
    b"CSE-4010,Senior Seminar,01,Spring 2024,2024,Spring,TR,16:00-17:15,In-Person,San Bernardino,9,30,9,0,CSE,Senior\n"
    b"CSE-4010,Senior Seminar,01,Fall 2024,2024,Fall,TR,16:00-17:15,In-Person,San Bernardino,11,30,11,0,CSE,Senior\n"
    b"CSE-9999,Invalid Negative Row,01,Fall 2024,2024,Fall,MW,08:00-09:15,In-Person,San Bernardino,-5,30,0,0,CSE,Graduate\n"
)


# Seeds realistic stakeholder accounts matching SRS Table 2.2 / SPMP Table 4.1
# so end-to-end workflows can exercise role transitions across login sessions.
@pytest.fixture
def system_users(db_session):
    accounts = [
        ("sys_admin@csusb.edu", "System Admin", UserRole.admin),
        ("sys_chair@csusb.edu", "Department Chair", UserRole.department_chair),
        ("sys_scheduler@csusb.edu", "Academic Scheduler", UserRole.academic_scheduler),
        ("sys_coord@csusb.edu", "Program Coordinator", UserRole.program_coordinator),
    ]
    created = {}
    for email, name, role in accounts:
        u = User(
            email=email,
            hashed_password=hash_password("123456"),
            full_name=name,
            role=role,
            is_active=True,
        )
        db_session.add(u)
        created[role.value] = u
    db_session.commit()
    return created


# =============================================================================
# 1. Frontend <-> API Contract & Static Asset Integration Tests
# =============================================================================
class TestFrontendApiContractIntegration:
    """Verifies HTML templates, static assets, and API routes stay wired together."""

    # Confirms every core portal page renders with HTTP 200 and loads shared static assets.
    def test_all_core_frontend_pages_and_static_assets_load(self, test_client):
        core_pages = [
            ("/login", "ACS Portal Sign In"),
            ("/dashboard", "Executive Dashboard"),
            ("/imports", "Historical Academic Data Import"),
            ("/explorer", "Historical Course Explorer"),
            ("/recommendations", "Course-Offering Decision Support"),
            ("/scenarios", "What-If Course Offering Scenarios"),
            ("/audit", "Administrative Audit Trail"),
        ]
        for path, expected_marker in core_pages:
            resp = test_client.get(path)
            assert resp.status_code == 200, f"Frontend page {path} failed with {resp.status_code}"
            assert expected_marker in resp.text
            assert "/static/js/api.js" in resp.text
            assert "/static/css/style.css" in resp.text

        # Verify static assets themselves are served cleanly by FastAPI StaticFiles
        js_resp = test_client.get("/static/js/api.js")
        css_resp = test_client.get("/static/css/style.css")
        assert js_resp.status_code == 200 and "const API =" in js_resp.text
        assert css_resp.status_code == 200 and ".navbar" in css_resp.text

    # Confirms every REST API prefix called by app/static/js/api.js is mounted in FastAPI
    # (prevents 404 regressions caused by route/client drift).
    def test_api_js_endpoints_exist_in_openapi_schema(self, test_client):
        js_text = test_client.get("/static/js/api.js").text
        openapi_paths = set(test_client.get("/openapi.json").json()["paths"].keys())

        # Extract static `/api/...` paths referenced in api.js
        js_endpoints = re.findall(r'["`](/api/[a-zA-Z0-9_/\-${}]+)', js_text)
        assert len(js_endpoints) >= 10

        # Normalize JS query-string suffixes `${qs}` and path placeholders `${id}` into OpenAPI patterns
        for ep in js_endpoints:
            base_ep = ep.split("?")[0]
            base_ep = re.sub(r"\$\{qs\}$", "", base_ep)
            # Convert remaining JS `${...}` path placeholders to regex segment matcher
            pattern = "^" + re.sub(r"\$\{[^}]+\}", r"\\{[^}]+\\}", base_ep) + "/?$"
            matched = any(re.match(pattern, p) for p in openapi_paths)
            assert matched, f"Frontend api.js calls '{base_ep}' which is missing from FastAPI routes!"

    # Verifies the /api/v1/ compatibility middleware rewrites legacy prefixed requests cleanly.
    def test_api_v1_middleware_compatibility(self, test_client, system_users):
        resp = test_client.post(
            "/api/v1/auth/login",
            json={"email": "sys_chair@csusb.edu", "password": "123456"},
        )
        assert resp.status_code == 200
        assert resp.json()["user"]["role"] == "department_chair"


# =============================================================================
# 2. Full End-to-End Multi-Role System Workflow (UI -> Auth -> Import -> DB -> Analytics -> Recs -> Scenarios -> Audit)
# =============================================================================
class TestFullSystemWorkflow:
    """Executes the entire ACS lifecycle across roles with DB persistence assertions at every step."""

    def test_complete_end_to_end_scheduling_decision_lifecycle(
        self, test_client, db_session, system_users
    ):
        # ------------------------------------------------------------------
        # STEP 1: Academic Scheduler authenticates (JWT Bearer + HttpOnly Cookie)
        # ------------------------------------------------------------------
        sched_login = test_client.post(
            "/api/auth/login",
            json={"email": "sys_scheduler@csusb.edu", "password": "123456"},
        )
        assert sched_login.status_code == 200
        sched_token = sched_login.json()["access_token"]
        sched_headers = {"Authorization": f"Bearer {sched_token}"}
        assert "acs_session" in sched_login.cookies

        me_resp = test_client.get("/api/auth/me", headers=sched_headers)
        assert me_resp.status_code == 200
        assert me_resp.json()["role"] == "academic_scheduler"

        # ------------------------------------------------------------------
        # STEP 2 (FR-01 / DR-01 / DR-02): Scheduler imports CSV dataset into DB
        # ------------------------------------------------------------------
        upload_resp = test_client.post(
            "/api/datasets/upload",
            headers=sched_headers,
            files={"file": ("csusb_system.csv", SYSTEM_TEST_CSV, "text/csv")},
            data={"name": "CSUSB System Integration Dataset", "is_synthetic": "true"},
        )
        assert upload_resp.status_code == 200, upload_resp.text
        job = upload_resp.json()
        dataset_id = job["dataset_id"]
        assert job["total_rows"] == 8
        assert job["valid_rows"] == 7
        assert job["error_rows"] == 1

        # Verify database persistence across datasets, import_jobs, course_records, validation_issues
        assert db_session.get(Dataset, dataset_id) is not None
        assert db_session.query(ImportJob).filter_by(dataset_id=dataset_id).count() == 1
        assert db_session.query(CourseRecord).filter_by(dataset_id=dataset_id, excluded_from_analysis=False).count() == 7
        assert db_session.query(ValidationIssue).filter_by(import_job_id=job["import_job_id"]).count() >= 1

        # ------------------------------------------------------------------
        # STEP 3 (FR-02 / FR-03): Explorer query, filter options, trends, and stats
        # ------------------------------------------------------------------
        rec_query = test_client.get(
            f"/api/records?dataset_id={dataset_id}&course_id=CSE-2010&modality=Online",
            headers=sched_headers,
        )
        assert rec_query.status_code == 200
        assert rec_query.json()["total"] == 1
        assert rec_query.json()["items"][0]["section_id"] == "02"

        filter_opts = test_client.get(
            f"/api/records/filter-options?dataset_id={dataset_id}",
            headers=sched_headers,
        )
        assert filter_opts.status_code == 200
        assert "CSE-2010" in filter_opts.json()["courses"]
        assert "Online" in filter_opts.json()["modalities"]

        trends = test_client.get(
            f"/api/records/trends?dataset_id={dataset_id}&course_ids=CSE-2010,CSE-4010",
            headers=sched_headers,
        )
        assert trends.status_code == 200
        trend_courses = trends.json()["courses"]
        assert "CSE-2010" in trend_courses and "CSE-4010" in trend_courses
        assert len(trend_courses["CSE-2010"]["terms"]) == 3  # Fall 2023, Spring 2024, Fall 2024

        stats = test_client.get(
            f"/api/records/stats?dataset_id={dataset_id}",
            headers=sched_headers,
        )
        assert stats.status_code == 200
        assert stats.json()["total_records"] == 7

        # ------------------------------------------------------------------
        # STEP 4 (FR-04): Run Demand Analysis & verify Dashboard Executive KPIs
        # ------------------------------------------------------------------
        run_resp = test_client.post(
            "/api/analysis/run",
            headers=sched_headers,
            json={"dataset_id": dataset_id, "name": "System Baseline Run", "is_baseline": True},
        )
        assert run_resp.status_code == 200, run_resp.text
        run_id = run_resp.json()["id"]
        assert run_resp.json()["status"] == "completed"
        assert run_resp.json()["courses_analyzed"] == 2

        # Verify course_analyses table persisted exact calculations
        analyses = {
            ca.course_id: ca
            for ca in db_session.query(CourseAnalysis).filter_by(analysis_run_id=run_id).all()
        }
        # CSE-2010: (24+28+30+30) / (30*4) * 100 = 112 / 120 * 100 = 93.33%
        assert analyses["CSE-2010"].avg_utilization_pct == pytest.approx(112 / 120 * 100, rel=1e-3)
        assert analyses["CSE-2010"].demand_trend == "INCREASING"
        assert analyses["CSE-2010"].total_unmet_demand == 15  # 0 + 3 + 7 + 5
        # CSE-4010: (10+9+11) / (30*3) * 100 = 30 / 90 * 100 = 33.33%
        assert analyses["CSE-4010"].avg_utilization_pct == pytest.approx(30 / 90 * 100, rel=1e-3)

        # Verify Dashboard / Course Metrics endpoints reflect persisted DB data
        courses_api = test_client.get(f"/api/analysis/{run_id}/courses", headers=sched_headers)
        assert courses_api.status_code == 200
        course_rows = {c["course_id"]: c for c in courses_api.json()}
        assert len(course_rows) == 2
        assert course_rows["CSE-2010"]["avg_utilization_pct"] >= 85.0
        assert course_rows["CSE-4010"]["avg_utilization_pct"] <= 50.0

        # ------------------------------------------------------------------
        # STEP 5 (FR-05 / FR-06): Department Chair reviews & overrides recommendation
        # ------------------------------------------------------------------
        chair_login = test_client.post(
            "/api/auth/login",
            json={"email": "sys_chair@csusb.edu", "password": "123456"},
        )
        assert chair_login.status_code == 200
        chair_headers = {"Authorization": f"Bearer {chair_login.json()['access_token']}"}

        recs_resp = test_client.get(
            f"/api/recommendations?analysis_run_id={run_id}&course_id=CSE-2010",
            headers=chair_headers,
        )
        assert recs_resp.status_code == 200
        recs = recs_resp.json()
        assert len(recs) >= 2  # High utilization, increasing demand, repeatedly full, unmet demand
        target_rec = recs[0]
        assert len(target_rec["evidence"]) >= 1

        # Record administrative override decision with justification
        override_resp = test_client.put(
            f"/api/recommendations/{target_rec['id']}/status",
            headers=chair_headers,
            json={
                "action_status": "MODIFIED",
                "decision_notes": "Will add 1 online section instead of 2 due to room constraints.",
            },
        )
        assert override_resp.status_code == 200
        assert override_resp.json()["action_status"] == "MODIFIED"

        # Verify Recommendation & RecommendationEvidence tables in DB
        assert db_session.query(Recommendation).filter_by(analysis_run_id=run_id).count() >= 3
        assert db_session.query(RecommendationEvidence).count() >= 1

        # ------------------------------------------------------------------
        # STEP 6 (FR-07 / FR-08): Create & inspect What-If Scenario vs Baseline
        # ------------------------------------------------------------------
        scen_resp = test_client.post(
            "/api/scenarios",
            headers=chair_headers,
            json={
                "name": "System Test: Add 1 Section of CSE-2010",
                "description": "Evaluate impact of adding 1 section of 30 seats",
                "baseline_analysis_id": run_id,
                "scenario_type": "add_section",
                "parameters": {"course_id": "CSE-2010", "sections_to_add": 1, "capacity": 30},
            },
        )
        assert scen_resp.status_code == 200, scen_resp.text
        scen_id = scen_resp.json()["id"]

        # Retrieve scenario via GET /api/scenarios/{id} and check DB persistence
        scen_detail = test_client.get(f"/api/scenarios/{scen_id}", headers=chair_headers)
        assert scen_detail.status_code == 200
        cse_proj = next(r for r in scen_detail.json()["results"] if r["course_id"] == "CSE-2010")
        assert cse_proj["baseline_sections"] == 4
        assert cse_proj["scenario_sections"] == 5
        # Enrollment=112, capacity=120 -> 150 => 93.33% -> 74.67%
        assert cse_proj["scenario_utilization_pct"] == pytest.approx(112 / 150 * 100, rel=1e-3)
        assert db_session.get(Scenario, scen_id) is not None
        assert db_session.query(ScenarioResult).filter_by(scenario_id=scen_id).count() == 2

        # Confirm original historical CourseRecord rows were NEVER mutated by scenario
        assert db_session.query(CourseRecord).filter_by(dataset_id=dataset_id, course_id="CSE-2010").count() == 4

        # ------------------------------------------------------------------
        # STEP 7 (DR-03 / NFR-03): Verify complete end-to-end Audit Trail
        # ------------------------------------------------------------------
        audit_resp = test_client.get("/api/audit/", headers=chair_headers)
        assert audit_resp.status_code == 200
        actions = {ev["action"] for ev in audit_resp.json()}
        expected_actions = {
            "user.login",
            "dataset.import",
            "analysis.run",
            "recommendation.override",
            "scenario.created",
        }
        assert expected_actions.issubset(actions), f"Missing audit events: {expected_actions - actions}"
        assert db_session.query(AuditEvent).count() >= len(expected_actions)
