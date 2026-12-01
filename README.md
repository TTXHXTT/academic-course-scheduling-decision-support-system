# Academic Course Scheduling (ACS) — Decision-Support Prototype

**CSE 6550 — California State University, San Bernardino**  
**Group 5:** Savannah Hebert, Bao Ngo, Brandon Varela, Shraddha Paithankar, Xiangyu Qu

Reference documents in this repo:
- `CSE6550_SRS_v2.0_Requirements_Baseline_Template.pdf` (SRS v2.0)
- `ACS_Group5_SPMP.docx.pdf` (SPMP v1.0)
- `docs/INDEPENDENT_VERIFICATION_REPORT.md` (Independent SQL & QA verification)

---

## What This App Does

ACS is a decision-support web app built for CSUSB department chairs, academic schedulers, and program coordinators. Instead of automatically building a master timetable or assigning faculty, it helps staff answer a practical planning question: **which courses need more (or fewer) sections next term, and why?**

Core workflow:
1. **CSV Import & Validation (`/imports`)** — Upload historical section CSVs. Missing keys, bad numeric values, and over-capacity rows are flagged and saved to `validation_issues` instead of being silently dropped.
2. **Course Explorer & Trends (`/explorer`)** — Search and filter past offerings by course, term, or modality, and compare enrollment and seat utilization across terms.
3. **Demand Analysis Dashboard (`/dashboard`)** — Runs the standalone `app/analytics/` module to calculate seat-weighted utilization, full-capacity frequency, unmet demand, and linear-regression enrollment trends.
4. **Recommendations & Overrides (`/recommendations`)** — Generates rule-based suggestions (add section, investigate bottlenecks, review low utilization) with the underlying metrics attached. Chairs and schedulers can accept, reject, or modify any item with written justification notes and export results to CSV.
5. **What-If Scenarios (`/scenarios`)** — Test adding sections, changing room caps, consolidating sections, or modeling enrollment growth against a baseline run without touching historical records.
6. **Audit Log (`/audit`)** — Tracks logins, imports, analysis runs, recommendation overrides, and scenario creation.
7. **Live Neon PostgreSQL Integration (`/api/neon/*`)** — Connects to our Group 5 Neon cloud database (`neondb`) with live health checks, CSUSB catalog/section endpoints, data-quality flags, and one-click sync.

---

## Scope & Intentional Boundaries

Per the SRS (LIM-01 through LIM-05), ACS is advisory only:
- It does **not** assign faculty or check union workload rules.
- It does **not** allocate physical classrooms or solve campus-wide room conflicts.
- It does **not** write back to PeopleSoft / MyCoyote. Department staff make the final scheduling call.

---

## Project Layout

```text
acs/
├── .github/workflows/     # GitHub Actions CI (pytest, Bandit SAST, pip-audit, secret leak check)
├── app/
│   ├── analytics/         # Standalone demand metrics, OLS trend math, and recommendation rules
│   ├── api/               # FastAPI routers (auth, datasets, records, analysis, recs, scenarios, audit, neon)
│   ├── core/              # .env config, SQLAlchemy engine/session setup, bcrypt + JWT auth
│   ├── models/            # SQLAlchemy ORM tables
│   ├── schemas/           # Pydantic request/response models
│   ├── services/          # Import, analysis, recommendation, scenario, and audit services
│   ├── static/            # Stylesheet and vanilla JS API client
│   ├── templates/         # Jinja2 HTML pages
│   └── main.py            # FastAPI app entry point and HTML view routes
├── data/
│   ├── synthetic/         # Seed CSVs (2025_2026_years_courses.csv, admin.csv, students.csv, validation_fixtures.csv)
│   └── neon_export/       # Snapshot exports from our Neon CSUSB schema
├── docs/
│   └── INDEPENDENT_VERIFICATION_REPORT.md
├── tests/                 # 98 automated tests (unit, import, API, acceptance, independent QA, system integration)
├── seed.py                # Seeds accounts, dataset, baseline analysis, and recommendations
├── requirements.txt
├── docker-compose.yml
├── Dockerfile
└── .env.example
```

---

## Running Locally

### 1. Install dependencies (Python 3.10+)
```bash
pip install -r requirements.txt
```

### 2. Configure the database (optional)
- **Default (zero setup):** runs on local SQLite (`sqlite:///./acs_dev.db`).
- **Neon PostgreSQL:** copy `.env.example` to `.env` and set `DATABASE_URL` to your Neon pooled connection string:
  ```env
  DATABASE_URL=postgresql://<user>:<password>@<host>-pooler.us-west-2.aws.neon.tech/neondb?sslmode=require
  ```
  (`.env` is gitignored so credentials stay local.)

### 3. Seed data and start the server
```bash
python seed.py
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Open **`http://127.0.0.1:8000`** in your browser. Interactive API docs are at **`http://127.0.0.1:8000/docs`**.

---

## Demo Accounts

All seeded accounts use password **`123456`** for straightforward testing:

| Role | Email | Password | What they can do |
|---|---|---|---|
| **Department Chair** | `chair@csusb.edu` | `123456` | View dashboard/trends, review & override recommendations, inspect audit log |
| **Academic Scheduler** | `scheduler@csusb.edu` | `123456` | Upload CSVs, check validation issues, run analyses & what-if scenarios |
| **Program Coordinator** | `coordinator@csusb.edu` | `123456` | Explore course demand, inspect recommendations, run what-if scenarios |
| **System Admin** | `admin@csusb.edu` | `123456` | Full access across imports, users, analyses, Neon sync, and audit logs |

---

## Requirements Traceability (SRS v2.0)

| ID | Summary | Where it lives | Verified by |
|---|---|---|---|
| **FR-01** | Authorized CSV dataset import | `app/services/import_service.py`, `/api/datasets/upload` | `test_import.py`, `test_api.py` |
| **FR-02** | Query & filter by course, term, modality | `app/api/records.py` (`/api/records`) | `test_api.py`, `test_system_integration.py` |
| **FR-03** | Multi-term enrollment & utilization trends | `/api/records/trends`, `explorer.html` | `test_api.py`, `test_system_integration.py` |
| **FR-04** | Demand metrics & linear trend analysis | `app/analytics/metrics.py`, `demand_engine.py` | `test_analytics_engine.py`, `test_independent_verification.py` |
| **FR-05** | Rule-based section recommendations | `app/analytics/rules.py`, `/api/recommendations` | `test_analytics_engine.py`, `test_acceptance_bugs.py` |
| **FR-06** | Supporting evidence & override notes | `PUT /api/recommendations/{id}/status`, `recommendations.html` | `test_acceptance_bugs.py`, `test_system_integration.py` |
| **FR-07** | What-if scenario creation | `app/services/scenario_service.py`, `/api/scenarios` | `test_api.py`, `test_acceptance_bugs.py` |
| **FR-08** | Baseline vs. simulated deltas & CSV export | `scenarios.html`, `recommendations.html` | `test_api.py`, `test_acceptance_bugs.py` |
| **DR-01** | Required historical academic fields | `app/models/course_record.py` | `test_import.py` |
| **DR-02** | Flag bad/missing rows without silent loss | `ImportService` + `ValidationIssue` | `test_import.py`, `test_acceptance_bugs.py` |
| **DR-03** | Immutable provenance & audit log | `AnalysisRun`, `Scenario`, `AuditEvent`, `/api/audit` | `test_api.py`, `test_system_integration.py` |
| **NFR-01** | Auth, bcrypt hashing, JWT & RBAC | `app/core/security.py`, `app/api/deps.py` | `test_api.py`, `test_acceptance_bugs.py` |
| **NFR-02** | Clear tables, text rationales & charts | Jinja2 views + Chart.js | `test_api.py`, `test_system_integration.py` |
| **NFR-03** | Fast indexed queries & in-memory math | Indexed SQLAlchemy models + pure Python engine | `test_api.py` |
| **NFR-04** | Explicit data limitation disclosures | `CourseMetrics.limitations` + UI banners | `test_analytics_engine.py`, `test_import.py` |
| **NFR-05** | Decoupled analytics module | `app/analytics/` (zero web/DB dependencies) | `test_analytics_engine.py` |
| **COM-02** | AI assistance & verification transparency | Documented in project reports & independent QA audit | `docs/INDEPENDENT_VERIFICATION_REPORT.md` |

---

## Testing & CI

Run the full test suite locally:
```bash
pytest -v
```

What is covered (**98 passing tests**):
- `tests/test_analytics_engine.py` — unit tests for weighted utilization, full-capacity rate, regression trends, and unmet demand.
- `tests/test_import.py` — CSV parsing, missing fields, negative values, warnings, and no silent row loss.
- `tests/test_api.py` — authentication, RBAC, dataset upload, analysis, scenarios, and HTML page rendering.
- `tests/test_acceptance_bugs.py` — regression guards for four correctness bugs (recommendation overrides, scenario aliases & immutability, weighted/null-safe analytics, JWT subject resolution & RBAC).
- `tests/test_independent_verification.py` — clean-room raw SQL + standalone OLS checks reconciled against ACS outputs (details in `docs/INDEPENDENT_VERIFICATION_REPORT.md`).
- `tests/test_system_integration.py` — end-to-end Frontend ↔ API ↔ Database vertical-slice workflow.
- `tests/test_student_schedule.py` — backward-compatibility tests for schedule endpoints.

Every pull request automatically runs `pytest`, Bandit static security analysis, `pip-audit`, and a secret-leak check via `.github/workflows/ci.yml`.
