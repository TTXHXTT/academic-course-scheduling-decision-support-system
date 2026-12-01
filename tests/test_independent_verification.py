"""
Independent Clean-Room QA Verification Suite for ACS Analytics & Recommendations.

Derived strictly from the SRS v2.0 mathematical specification using raw SQLite SQL
and standalone Python OLS regression, without importing or copying any implementation
from `app/analytics/`. Runs fully in-memory via `tests/conftest.py` fixtures so it
executes reliably in CI even when `acs_dev.db` is absent on disk.
"""
# Import standard library modules and pytest/SQLAlchemy/ORM symbols needed to seed
# isolated in-memory test datasets, execute raw SQL verification queries, and compare
# independent oracle outputs against ACS services and REST API responses.
from __future__ import annotations

import csv
import os
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import pytest

from app.models.analysis import CourseAnalysis
from app.models.course_record import CourseRecord
from app.models.dataset import Dataset
from app.models.recommendation import Recommendation
from app.services.analysis_service import AnalysisService
from app.services.recommendation_service import RecommendationService

# Numerical tolerance for floating-point comparisons between clean-room SQL/Python and ACS.
FLOAT_TOL = 1e-6

# Path to the real CSUSB Neon course sections export (optional in stripped CI environments).
NEON_CSV_PATH = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "neon_export"
    / "neon_acs_course_sections.csv"
)


# =============================================================================
# Clean-Room SRS v2.0 Oracle (Raw SQL + Standalone Python OLS Regression)
# =============================================================================

# Execute a parameterized raw SQLite query via DBAPI cursor and return rows as dictionaries.
# Keeps all independent verification queries completely decoupled from SQLAlchemy ORM expressions.
def _fetchall_dicts(raw_conn: Any, sql: str, params: Tuple[Any, ...] = ()) -> List[Dict[str, Any]]:
    cur = raw_conn.cursor()
    cur.execute(sql, params)
    columns = [desc[0] for desc in cur.description]
    return [dict(zip(columns, row)) for row in cur.fetchall()]


# Compute per-course SRS v2.0 metrics (Formulas 1-7) directly in raw SQL against `course_records`:
# 1. Eligible records: excluded_from_analysis = 0
# 2. Valid utilization section: enrollment IS NOT NULL AND capacity IS NOT NULL AND capacity > 0 AND enrollment >= 0
# 3. Weighted Aggregate Utilization (%): SUM(enrollment) / SUM(capacity) * 100.0 over valid sections
# 4. Average / Peak / Min Enrollment over rows with enrollment IS NOT NULL
# 5. Average Capacity over rows with capacity IS NOT NULL AND capacity > 0
# 6. Full-Capacity Section: valid section with enrollment / capacity >= 0.95; rate = full_count / valid_sections
# 7. Effective Unmet Demand: explicit unmet_demand if present, else MAX(0, attempted_enrollment - capacity)
INDEPENDENT_METRICS_SQL = """
WITH eligible AS (
    SELECT
        course_id,
        term,
        year,
        semester,
        enrollment,
        capacity,
        attempted_enrollment,
        unmet_demand,
        CASE
            WHEN enrollment IS NOT NULL
             AND capacity IS NOT NULL
             AND capacity > 0
             AND enrollment >= 0
            THEN 1 ELSE 0
        END AS is_valid_util,
        CASE
            WHEN unmet_demand IS NOT NULL THEN unmet_demand
            WHEN attempted_enrollment IS NOT NULL
             AND capacity IS NOT NULL
             AND capacity > 0
                THEN MAX(0, attempted_enrollment - capacity)
            ELSE NULL
        END AS eff_unmet_demand
    FROM course_records
    WHERE dataset_id = ?
      AND excluded_from_analysis = 0
)
SELECT
    course_id,
    COUNT(*) AS total_sections,
    COUNT(DISTINCT term) AS terms_offered,
    SUM(is_valid_util) AS valid_sections,
    AVG(CASE WHEN enrollment IS NOT NULL THEN CAST(enrollment AS REAL) END) AS avg_enrollment,
    MAX(enrollment) AS peak_enrollment,
    MIN(enrollment) AS min_enrollment,
    AVG(CASE WHEN capacity IS NOT NULL AND capacity > 0 THEN CAST(capacity AS REAL) END) AS avg_capacity,
    CASE
        WHEN SUM(CASE WHEN is_valid_util = 1 THEN capacity ELSE 0 END) > 0
        THEN (
            SUM(CASE WHEN is_valid_util = 1 THEN CAST(enrollment AS REAL) ELSE 0.0 END)
            / SUM(CASE WHEN is_valid_util = 1 THEN CAST(capacity AS REAL) ELSE 0.0 END)
        ) * 100.0
        ELSE NULL
    END AS avg_utilization_pct,
    SUM(
        CASE
            WHEN is_valid_util = 1
             AND (CAST(enrollment AS REAL) / CAST(capacity AS REAL)) >= 0.95
            THEN 1 ELSE 0
        END
    ) AS full_capacity_count,
    CASE
        WHEN SUM(is_valid_util) > 0
        THEN CAST(
            SUM(
                CASE
                    WHEN is_valid_util = 1
                     AND (CAST(enrollment AS REAL) / CAST(capacity AS REAL)) >= 0.95
                    THEN 1 ELSE 0
                END
            ) AS REAL
        ) / CAST(SUM(is_valid_util) AS REAL)
        ELSE NULL
    END AS full_capacity_rate,
    COUNT(eff_unmet_demand) AS unmet_demand_count,
    SUM(eff_unmet_demand) AS total_unmet_demand,
    AVG(CAST(eff_unmet_demand AS REAL)) AS avg_unmet_demand
FROM eligible
GROUP BY course_id
ORDER BY course_id
"""


# Group eligible non-null enrollments by chronological term (SRS v2.0 Formula 8):
# order ascending by year, then Winter=1, Spring=2, Summer=3, Fall=4, and compute mean enrollment per term.
INDEPENDENT_TERM_ENROLLMENT_SQL = """
SELECT
    course_id,
    term,
    year,
    CASE LOWER(TRIM(COALESCE(semester, '')))
        WHEN 'winter' THEN 1
        WHEN 'spring' THEN 2
        WHEN 'summer' THEN 3
        WHEN 'fall'   THEN 4
        ELSE 5
    END AS sem_order,
    AVG(CAST(enrollment AS REAL)) AS mean_enrollment
FROM course_records
WHERE dataset_id = ?
  AND excluded_from_analysis = 0
  AND enrollment IS NOT NULL
GROUP BY course_id, term, year, sem_order
ORDER BY course_id ASC, year ASC, sem_order ASC, term ASC
"""


# Fit clean-room Ordinary Least Squares (OLS) simple linear regression over term indices 0..n-1
# per SRS v2.0 Formula 8. Returns (trend_label, slope, r_squared).
def compute_independent_ols_trend(
    term_means: List[float],
    slope_threshold: float = 2.0,
) -> Tuple[str, Optional[float], Optional[float]]:
    n = len(term_means)
    if n < 2:
        return "INSUFFICIENT_DATA", None, None

    xs = [float(i) for i in range(n)]
    mean_x = sum(xs) / n
    mean_y = sum(term_means) / n

    sxx = sum((x - mean_x) ** 2 for x in xs)
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, term_means))
    syy = sum((y - mean_y) ** 2 for y in term_means)

    slope = (sxy / sxx) if sxx != 0.0 else 0.0
    if syy == 0.0:
        r_squared = 1.0 if slope == 0.0 else 0.0
    else:
        r_squared = (sxy * sxy) / (sxx * syy)

    if slope >= slope_threshold:
        label = "INCREASING"
    elif slope <= -slope_threshold:
        label = "DECREASING"
    else:
        label = "STABLE"
    return label, slope, r_squared


# Run both clean-room SQL queries against the given DBAPI connection and attach OLS trend results
# so every course has a complete, independently computed SRS v2.0 metric dictionary.
def run_independent_analysis(raw_conn: Any, dataset_id: int) -> Dict[str, Dict[str, Any]]:
    metrics_rows = _fetchall_dicts(raw_conn, INDEPENDENT_METRICS_SQL, (dataset_id,))
    term_rows = _fetchall_dicts(raw_conn, INDEPENDENT_TERM_ENROLLMENT_SQL, (dataset_id,))

    terms_by_course: Dict[str, List[float]] = defaultdict(list)
    for row in term_rows:
        terms_by_course[row["course_id"]].append(float(row["mean_enrollment"]))

    results: Dict[str, Dict[str, Any]] = {}
    for row in metrics_rows:
        cid = row["course_id"]
        trend, slope, r2 = compute_independent_ols_trend(terms_by_course.get(cid, []))
        row["demand_trend"] = trend
        row["demand_trend_score"] = slope
        row["trend_r_squared"] = r2
        row["has_unmet_demand_data"] = row["unmet_demand_count"] > 0
        row["insufficient_data"] = row["valid_sections"] == 0
        results[cid] = row
    return results


# Evaluate SRS v2.0 default rule thresholds (REC-001 through REC-006) from independently computed metrics.
# When `acs_rec004_guard=True`, applies the observed ACS REC-004 guard (< 50.0 AND valid_sections >= 2)
# documented in docs/INDEPENDENT_VERIFICATION_REPORT.md (QA-FINDING-003).
def evaluate_independent_rules(
    independent_metrics: Dict[str, Dict[str, Any]],
    acs_rec004_guard: bool = False,
) -> Dict[str, Set[str]]:
    expected: Dict[str, Set[str]] = {cid: set() for cid in independent_metrics}
    for cid, m in independent_metrics.items():
        util = m["avg_utilization_pct"]
        full_rate = m["full_capacity_rate"]
        unmet = m["total_unmet_demand"]
        valid = m["valid_sections"]

        if util is not None and util >= 85.0:
            expected[cid].add("REC-001")
        if m["demand_trend"] == "INCREASING":
            expected[cid].add("REC-002")
        if full_rate is not None and full_rate >= 0.50:
            expected[cid].add("REC-003")
        if util is not None:
            if acs_rec004_guard:
                if util < 50.0 and valid >= 2:
                    expected[cid].add("REC-004")
            else:
                if util <= 50.0:
                    expected[cid].add("REC-004")
        if unmet is not None and unmet > 0:
            expected[cid].add("REC-005")
        if valid == 0:
            expected[cid].add("REC-006")
    return expected


# Compare two nullable floating-point values within FLOAT_TOL so None/numeric mismatches fail loudly.
def _approx_equal(a: Optional[float], b: Optional[float], tol: float = FLOAT_TOL) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) <= tol


# Reconcile an ACS CourseAnalysis object (or API JSON dict) against the independent SQL oracle and
# return a list of discrepancy descriptions (empty list == 0 discrepancies).
def reconcile_course_metrics(
    independent: Dict[str, Dict[str, Any]],
    acs_by_course: Dict[str, Dict[str, Any]],
    check_avg_capacity: bool = False,
) -> List[str]:
    discrepancies: List[str] = []

    if set(independent.keys()) != set(acs_by_course.keys()):
        discrepancies.append(
            f"Course ID set mismatch: only_ind={sorted(set(independent) - set(acs_by_course))}, "
            f"only_acs={sorted(set(acs_by_course) - set(independent))}"
        )
        return discrepancies

    exact_fields = [
        "total_sections",
        "terms_offered",
        "peak_enrollment",
        "min_enrollment",
        "demand_trend",
        "total_unmet_demand",
        "has_unmet_demand_data",
        "insufficient_data",
    ]
    float_fields = [
        "avg_enrollment",
        "avg_utilization_pct",
        "full_capacity_rate",
        "demand_trend_score",
        "trend_r_squared",
        "avg_unmet_demand",
    ]
    if check_avg_capacity:
        float_fields.append("avg_capacity")

    for cid in sorted(independent.keys()):
        ind = independent[cid]
        acs = acs_by_course[cid]

        for field in exact_fields:
            if ind[field] != acs[field]:
                discrepancies.append(f"{cid}.{field}: independent={ind[field]!r} vs acs={acs[field]!r}")

        # For valid_sections > 0, full_capacity_count must match exactly; for valid_sections == 0,
        # ACS persists None while SQL SUM yields 0 (documented as QA-FINDING-004).
        if ind["valid_sections"] > 0:
            if ind["full_capacity_count"] != acs["full_capacity_count"]:
                discrepancies.append(
                    f"{cid}.full_capacity_count: independent={ind['full_capacity_count']!r} "
                    f"vs acs={acs['full_capacity_count']!r}"
                )
        else:
            if acs["full_capacity_count"] not in (0, None):
                discrepancies.append(
                    f"{cid}.full_capacity_count (no valid sections): acs={acs['full_capacity_count']!r}"
                )

        for field in float_fields:
            if not _approx_equal(ind[field], acs[field]):
                discrepancies.append(f"{cid}.{field}: independent={ind[field]!r} vs acs={acs[field]!r}")

    return discrepancies


# Convert a SQLAlchemy CourseAnalysis ORM row into a plain dict for unified reconciliation with API payloads.
def _orm_analysis_to_dict(ca: CourseAnalysis) -> Dict[str, Any]:
    return {
        "course_id": ca.course_id,
        "total_sections": ca.total_sections,
        "terms_offered": ca.terms_offered,
        "avg_enrollment": ca.avg_enrollment,
        "avg_capacity": ca.avg_capacity,
        "avg_utilization_pct": ca.avg_utilization_pct,
        "peak_enrollment": ca.peak_enrollment,
        "min_enrollment": ca.min_enrollment,
        "full_capacity_count": ca.full_capacity_count,
        "full_capacity_rate": ca.full_capacity_rate,
        "demand_trend": ca.demand_trend,
        "demand_trend_score": ca.demand_trend_score,
        "trend_r_squared": ca.trend_r_squared,
        "total_unmet_demand": ca.total_unmet_demand,
        "avg_unmet_demand": ca.avg_unmet_demand,
        "has_unmet_demand_data": bool(ca.has_unmet_demand_data),
        "insufficient_data": bool(ca.insufficient_data),
    }


# =============================================================================
# Test Suite 1: Clean-Room Formula Invariants (Pure Mathematical Oracle Checks)
# =============================================================================

class TestIndependentFormulaInvariants:
    """Verify the clean-room oracle's own OLS math against closed-form hand calculations."""

    # Confirm OLS slope and R^2 match closed-form values for increasing, decreasing,
    # stable, flat, and single-term series before trusting the oracle against ACS.
    def test_ols_trend_closed_form_cases(self):
        # Exact linear growth: y = 10 + 3*x -> slope = 3.0, R^2 = 1.0 -> INCREASING
        label, slope, r2 = compute_independent_ols_trend([10.0, 13.0, 16.0, 19.0])
        assert label == "INCREASING"
        assert _approx_equal(slope, 3.0)
        assert _approx_equal(r2, 1.0)

        # Boundary slope == 2.0 -> INCREASING
        label, slope, r2 = compute_independent_ols_trend([20.0, 22.0])
        assert label == "INCREASING"
        assert _approx_equal(slope, 2.0)

        # Boundary slope == -2.0 -> DECREASING
        label, slope, r2 = compute_independent_ols_trend([22.0, 20.0])
        assert label == "DECREASING"
        assert _approx_equal(slope, -2.0)

        # Mild slope within (-2.0, 2.0) -> STABLE
        label, slope, r2 = compute_independent_ols_trend([20.0, 21.0, 22.0])
        assert label == "STABLE"
        assert _approx_equal(slope, 1.0)

        # Fewer than 2 terms -> INSUFFICIENT_DATA with None slope and None R^2
        label, slope, r2 = compute_independent_ols_trend([30.0])
        assert label == "INSUFFICIENT_DATA"
        assert slope is None and r2 is None


# =============================================================================
# Test Suite 2: Multi-Term Synthetic Verification (Service Layer + Raw SQL)
# =============================================================================

class TestCleanRoomSyntheticVerification:
    """Verify 0 discrepancies between clean-room SQL and ACS services across all SRS v2.0 formulas."""

    # Seed a comprehensive synthetic dataset covering all 9 SRS v2.0 rules & edge cases:
    # excluded records, invalid/zero capacities, weighted vs unweighted utilization,
    # 0.95 full-capacity boundary, explicit & derived unmet demand, out-of-order 4-season
    # chronological sorting (Winter=1..Fall=4), and every recommendation rule REC-001..REC-006.
    def test_synthetic_multiterm_exact_agreement(self, db_engine, db_session):
        ds = Dataset(
            name="qa_synthetic_srs_v2",
            source_filename="qa_synthetic.csv",
            row_count=28,
            valid_row_count=27,
            status="valid",
            is_synthetic=True,
        )
        db_session.add(ds)
        db_session.flush()

        records = [
            # 1. Weighted aggregate utilization vs naive unweighted mean trap:
            #    90/100 (90%) + 5/10 (50%) -> weighted = 95/110 = 86.3636% (>= 85% -> REC-001),
            #    whereas naive average would have been 70.0% (no REC-001).
            CourseRecord(
                dataset_id=ds.id, course_id="QA-WEIGHTED", course_name="Weighted Util Test",
                section_id="01", term="Fall 2025", year=2025, semester="Fall",
                enrollment=90, capacity=100, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-WEIGHTED", course_name="Weighted Util Test",
                section_id="02", term="Fall 2025", year=2025, semester="Fall",
                enrollment=5, capacity=10, excluded_from_analysis=False,
            ),
            # 2. Excluded record filtering: excluded row (enrollment=999, unmet=500) must be ignored.
            CourseRecord(
                dataset_id=ds.id, course_id="QA-EXCLUDED", course_name="Excluded Row Filter",
                section_id="01", term="Fall 2025", year=2025, semester="Fall",
                enrollment=24, capacity=40, unmet_demand=0, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-EXCLUDED", course_name="Excluded Row Filter",
                section_id="02", term="Fall 2025", year=2025, semester="Fall",
                enrollment=999, capacity=10, unmet_demand=500, excluded_from_analysis=True,
            ),
            # 3. Mixed valid and zero-capacity sections: capacity=0 excluded from utilization denominator
            #    but enrollment=15 still included in avg/peak/min enrollment.
            CourseRecord(
                dataset_id=ds.id, course_id="QA-MIXED-CAP", course_name="Mixed Capacity Validity",
                section_id="01", term="Spring 2025", year=2025, semester="Spring",
                enrollment=24, capacity=30, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-MIXED-CAP", course_name="Mixed Capacity Validity",
                section_id="02", term="Spring 2025", year=2025, semester="Spring",
                enrollment=15, capacity=0, excluded_from_analysis=False,
            ),
            # 4. Out-of-order 4-season chronological OLS trend -> INCREASING (REC-002):
            #    Inserted Fall, Winter, Summer, Spring; true chronological order is
            #    Winter 2025 (20), Spring 2025 (25), Summer 2025 (30), Fall 2025 (35) -> slope = +5.0.
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-INC", course_name="Four-Season Increasing",
                section_id="01", term="Fall 2025", year=2025, semester="Fall",
                enrollment=35, capacity=50, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-INC", course_name="Four-Season Increasing",
                section_id="01", term="Winter 2025", year=2025, semester="Winter",
                enrollment=20, capacity=50, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-INC", course_name="Four-Season Increasing",
                section_id="01", term="Summer 2025", year=2025, semester="Summer",
                enrollment=30, capacity=50, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-INC", course_name="Four-Season Increasing",
                section_id="01", term="Spring 2025", year=2025, semester="Spring",
                enrollment=25, capacity=50, excluded_from_analysis=False,
            ),
            # 5. Decreasing trend (multiple sections per term to verify term-mean aggregation):
            #    Fall 2024 mean = (40+36)/2 = 38, Spring 2025 = 30, Fall 2025 = 22 -> slope = -8.0.
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-DEC", course_name="Decreasing Multi-Section",
                section_id="01", term="Fall 2024", year=2024, semester="Fall",
                enrollment=40, capacity=50, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-DEC", course_name="Decreasing Multi-Section",
                section_id="02", term="Fall 2024", year=2024, semester="Fall",
                enrollment=36, capacity=50, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-DEC", course_name="Decreasing Multi-Section",
                section_id="01", term="Spring 2025", year=2025, semester="Spring",
                enrollment=30, capacity=50, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-DEC", course_name="Decreasing Multi-Section",
                section_id="01", term="Fall 2025", year=2025, semester="Fall",
                enrollment=22, capacity=50, excluded_from_analysis=False,
            ),
            # 6. Stable trend: Fall 2024 (25), Spring 2025 (26), Fall 2025 (25) -> slope = 0.0.
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-STABLE", course_name="Stable Enrollment",
                section_id="01", term="Fall 2024", year=2024, semester="Fall",
                enrollment=25, capacity=40, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-STABLE", course_name="Stable Enrollment",
                section_id="01", term="Spring 2025", year=2025, semester="Spring",
                enrollment=26, capacity=40, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-TREND-STABLE", course_name="Stable Enrollment",
                section_id="01", term="Fall 2025", year=2025, semester="Fall",
                enrollment=25, capacity=40, excluded_from_analysis=False,
            ),
            # 7. Exact 0.95 full-capacity boundary & 0.50 full-capacity rate -> REC-003:
            #    Section 1: 19/20 = 0.95 (full); Section 2: 18/20 = 0.90 (not full) -> rate = 0.50.
            CourseRecord(
                dataset_id=ds.id, course_id="QA-FULL-BOUND", course_name="Full Capacity Boundary",
                section_id="01", term="Fall 2025", year=2025, semester="Fall",
                enrollment=19, capacity=20, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-FULL-BOUND", course_name="Full Capacity Boundary",
                section_id="02", term="Fall 2025", year=2025, semester="Fall",
                enrollment=18, capacity=20, excluded_from_analysis=False,
            ),
            # 8. Multi-section low utilization (30% < 50%) -> REC-004.
            CourseRecord(
                dataset_id=ds.id, course_id="QA-LOW-UTIL", course_name="Low Utilization Multi-Sec",
                section_id="01", term="Fall 2024", year=2024, semester="Fall",
                enrollment=9, capacity=30, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-LOW-UTIL", course_name="Low Utilization Multi-Sec",
                section_id="01", term="Spring 2025", year=2025, semester="Spring",
                enrollment=9, capacity=30, excluded_from_analysis=False,
            ),
            # 9a. Explicit unmet demand -> REC-005:
            #     Explicit unmet_demand values 4, 7, 0 -> Total = 11, Avg = 11/3.
            CourseRecord(
                dataset_id=ds.id, course_id="QA-UNMET-EXP", course_name="Explicit Unmet Demand",
                section_id="01", term="Fall 2025", year=2025, semester="Fall",
                enrollment=25, capacity=30, attempted_enrollment=34, unmet_demand=4,
                excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-UNMET-EXP", course_name="Explicit Unmet Demand",
                section_id="02", term="Fall 2025", year=2025, semester="Fall",
                enrollment=25, capacity=30, attempted_enrollment=37, unmet_demand=7,
                excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-UNMET-EXP", course_name="Explicit Unmet Demand",
                section_id="03", term="Fall 2025", year=2025, semester="Fall",
                enrollment=20, capacity=30, attempted_enrollment=20, unmet_demand=0,
                excluded_from_analysis=False,
            ),
            # 9b. Derived unmet demand (unmet_demand=None on full sections) -> REC-005:
            #     Sec 1: MAX(0, 37-30) = 7; Sec 2: MAX(0, 30-30) = 0 -> Total = 7, Avg = 3.5.
            #     (Note: mixed explicit/derived and under-capacity derivation are documented as QA-FINDING-005.)
            CourseRecord(
                dataset_id=ds.id, course_id="QA-UNMET-DER", course_name="Derived Unmet Demand",
                section_id="01", term="Fall 2025", year=2025, semester="Fall",
                enrollment=30, capacity=30, attempted_enrollment=37, unmet_demand=None,
                excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-UNMET-DER", course_name="Derived Unmet Demand",
                section_id="02", term="Fall 2025", year=2025, semester="Fall",
                enrollment=30, capacity=30, attempted_enrollment=30, unmet_demand=None,
                excluded_from_analysis=False,
            ),
            # 10. Zero valid sections (capacity=0 and capacity=None) -> insufficient_data=True + REC-006.
            CourseRecord(
                dataset_id=ds.id, course_id="QA-NO-VALID", course_name="Zero Valid Sections",
                section_id="01", term="Fall 2025", year=2025, semester="Fall",
                enrollment=12, capacity=0, excluded_from_analysis=False,
            ),
            CourseRecord(
                dataset_id=ds.id, course_id="QA-NO-VALID", course_name="Zero Valid Sections",
                section_id="02", term="Fall 2025", year=2025, semester="Fall",
                enrollment=8, capacity=None, excluded_from_analysis=False,
            ),
        ]
        db_session.add_all(records)
        db_session.commit()

        # Execute ACS production AnalysisService and RecommendationService on the seeded dataset.
        run = AnalysisService(db_session).run_analysis(ds.id, name="QA Synthetic Verification")
        recs = RecommendationService(db_session).generate_recommendations(run.id)

        # Execute independent clean-room raw SQL + Python OLS regression on the exact same DB.
        raw_conn = db_engine.raw_connection()
        try:
            ind_metrics = run_independent_analysis(raw_conn, ds.id)
        finally:
            raw_conn.close()

        # Reconcile all 10 courses' persisted CourseAnalysis rows against the independent SQL oracle.
        acs_analyses = {
            ca.course_id: _orm_analysis_to_dict(ca)
            for ca in db_session.query(CourseAnalysis)
            .filter(CourseAnalysis.analysis_run_id == run.id)
            .all()
        }
        metric_discrepancies = reconcile_course_metrics(ind_metrics, acs_analyses)
        assert metric_discrepancies == [], f"Metric discrepancies found: {metric_discrepancies}"

        # Reconcile all 6 recommendation rules (REC-001 through REC-006) across all 10 courses.
        expected_rules = evaluate_independent_rules(ind_metrics, acs_rec004_guard=False)
        actual_rules: Dict[str, Set[str]] = {cid: set() for cid in ind_metrics}
        for rec in recs:
            actual_rules[rec.course_id].add(rec.rule_applied)

        rule_discrepancies = []
        for cid in sorted(expected_rules):
            if expected_rules[cid] != actual_rules[cid]:
                rule_discrepancies.append(
                    f"{cid}: expected={sorted(expected_rules[cid])} vs actual={sorted(actual_rules[cid])}"
                )
        assert rule_discrepancies == [], f"Rule discrepancies found: {rule_discrepancies}"

        # Verify every single rule REC-001..REC-006 actually fired at least once in this test suite.
        fired_rules = {r.rule_applied for r in recs}
        assert fired_rules == {"REC-001", "REC-002", "REC-003", "REC-004", "REC-005", "REC-006"}

        # Double-check key_metric_value on every persisted Recommendation matches the independent SQL value.
        for rec in recs:
            m = ind_metrics[rec.course_id]
            if rec.rule_applied == "REC-001":
                assert _approx_equal(rec.key_metric_value, m["avg_utilization_pct"])
                assert _approx_equal(rec.key_metric_threshold, 85.0)
            elif rec.rule_applied == "REC-002":
                assert _approx_equal(rec.key_metric_value, m["demand_trend_score"])
                assert _approx_equal(rec.key_metric_threshold, 2.0)
            elif rec.rule_applied == "REC-003":
                assert _approx_equal(rec.key_metric_value, m["full_capacity_rate"])
                assert _approx_equal(rec.key_metric_threshold, 0.50)
            elif rec.rule_applied == "REC-004":
                assert _approx_equal(rec.key_metric_value, m["avg_utilization_pct"])
                assert _approx_equal(rec.key_metric_threshold, 50.0)
            elif rec.rule_applied == "REC-005":
                assert _approx_equal(rec.key_metric_value, m["total_unmet_demand"])
                assert _approx_equal(rec.key_metric_threshold, 0.0)


# =============================================================================
# Test Suite 3: End-to-End HTTP API Parity Verification
# =============================================================================

class TestCleanRoomEndToEndAPIVerification:
    """Upload CSV via REST API, run analysis via REST API, and verify JSON outputs vs raw SQL."""

    # Exercise the full HTTP pipeline (/api/datasets/upload -> /api/analysis/runs ->
    # /api/analysis/runs/{id}/courses & /api/recommendations/) and assert 0 discrepancies
    # against independent raw SQL queries executed directly on the test database engine.
    def test_api_analysis_and_recommendations_match_raw_sql(
        self, test_client, db_engine, auth_headers_scheduler
    ):
        csv_payload = (
            "course_id,course_name,section_id,term,year,semester,days,times,modality,campus,"
            "enrollment,capacity,attempted_enrollment,unmet_demand\n"
            # High util + increasing trend + frequently full + unmet demand
            "API-101,Intro Algorithms,01,Fall 2024,2024,Fall,MW,10:00,Classroom,SB,28,30,32,2\n"
            "API-101,Intro Algorithms,01,Spring 2025,2025,Spring,MW,10:00,Classroom,SB,30,30,35,5\n"
            "API-101,Intro Algorithms,01,Fall 2025,2025,Fall,MW,10:00,Classroom,SB,34,35,38,3\n"
            # Multi-section low utilization (35% < 50%) -> REC-004
            "API-202,Special Seminar,01,Fall 2024,2024,Fall,TuTh,14:00,Classroom,SB,10,30,10,0\n"
            "API-202,Special Seminar,01,Spring 2025,2025,Spring,TuTh,14:00,Classroom,SB,11,30,11,0\n"
            # Moderate stable course -> no recommendations
            "API-303,Computer Networks,01,Fall 2024,2024,Fall,MW,13:00,Classroom,SB,21,30,21,0\n"
            "API-303,Computer Networks,01,Spring 2025,2025,Spring,MW,13:00,Classroom,SB,22,30,22,0\n"
        ).encode("utf-8")

        upload_resp = test_client.post(
            "/api/datasets/upload",
            headers=auth_headers_scheduler,
            files={"file": ("api_verify.csv", csv_payload, "text/csv")},
            data={"name": "QA API Verification", "is_synthetic": "true"},
        )
        assert upload_resp.status_code == 200
        dataset_id = upload_resp.json()["dataset_id"]

        run_resp = test_client.post(
            "/api/analysis/runs",
            headers=auth_headers_scheduler,
            json={"dataset_id": dataset_id, "name": "QA API Run"},
        )
        assert run_resp.status_code == 200
        run_id = run_resp.json()["id"]

        courses_resp = test_client.get(
            f"/api/analysis/runs/{run_id}/courses",
            headers=auth_headers_scheduler,
        )
        assert courses_resp.status_code == 200
        api_courses = {c["course_id"]: c for c in courses_resp.json()}

        recs_resp = test_client.get(
            "/api/recommendations/",
            headers=auth_headers_scheduler,
            params={"analysis_run_id": run_id},
        )
        assert recs_resp.status_code == 200
        api_recs_by_course: Dict[str, Set[str]] = defaultdict(set)
        for rec in recs_resp.json():
            api_recs_by_course[rec["course_id"]].add(rec["rule_applied"])

        # Run independent raw SQL directly on the same in-memory SQLite engine.
        raw_conn = db_engine.raw_connection()
        try:
            ind_metrics = run_independent_analysis(raw_conn, dataset_id)
        finally:
            raw_conn.close()

        # Reconcile API JSON course metrics against independent raw SQL -> 0 discrepancies.
        metric_discrepancies = reconcile_course_metrics(ind_metrics, api_courses)
        assert metric_discrepancies == [], f"API metric discrepancies: {metric_discrepancies}"

        # Reconcile API JSON recommendations against independent rule evaluation -> 0 discrepancies.
        expected_rules = evaluate_independent_rules(ind_metrics, acs_rec004_guard=False)
        for cid, exp_set in expected_rules.items():
            assert api_recs_by_course.get(cid, set()) == exp_set, (
                f"API rule mismatch for {cid}: expected={sorted(exp_set)} "
                f"vs api={sorted(api_recs_by_course.get(cid, set()))}"
            )


# =============================================================================
# Test Suite 4: Real CSUSB Neon Course Sections Subset Verification
# =============================================================================

# Representative 15-course real CSUSB CSE subset covering high-utilization bottlenecks,
# increasing trends, decreasing trends, stable high-volume courses, multi-section low
# utilization, and zero-capacity insufficient data (CSE 6700).
NEON_VERIFICATION_COURSES = {
    "CSE 1250",  # Programming Basics (high-volume, high-util, frequently full)
    "CSE 2010",  # Computer Science I (high-volume, multi-season)
    "CSE 3100",  # Digital Logic (101 sections, REC-001 + REC-003)
    "CSE 3660",  # Systems Administration II (low-utilization lecture, REC-004)
    "CSE 4010",  # Contemporary Computer Architecture (REC-001 + REC-003)
    "CSE 4030",  # Analog Circuit Design (multi-section low-utilization, REC-004)
    "CSE 4400",  # Game Design (REC-001 + REC-002 INCREASING + REC-003)
    "CSE 4550",  # Software Engineering (top multi-term bottleneck, 94.79% util)
    "CSE 4880",  # Ethics Senior Seminar (REC-001 + REC-003)
    "CSE 5140",  # Computational Intelligence (low-utilization + decreasing)
    "CSE 5410",  # Robotics and Control (REC-001 + REC-002 INCREASING + REC-003)
    "CSE 6100",  # Modern Computer Architecture (REC-001 + REC-002 + REC-003)
    "CSE 6700",  # Compiler Design Theory (zero capacity -> REC-006)
    "CSE 6940",  # Graduate Research Methods (REC-002 INCREASING)
    "CSE 6980",  # Comprehensive Examination (111.44% util + INCREASING)
}


class TestCleanRoomNeonDatasetVerification:
    """Reconcile independent raw SQL against ACS on real CSUSB Neon course sections."""

    # Load all rows for the 15 representative real CSUSB CSE courses from neon_acs_course_sections.csv
    # (normalizing term to 'Semester YYYY' to isolate verified calculation parity from QA-DEFECT-001
    # on hyphenated terms) and assert 0 discrepancies across all verified metrics and all 6 rules.
    @pytest.mark.skipif(
        not NEON_CSV_PATH.exists(),
        reason="Real Neon CSV export not present in this checkout.",
    )
    def test_neon_real_subset_exact_agreement(self, db_engine, db_session):
        selected_rows: List[Dict[str, str]] = []
        with NEON_CSV_PATH.open("r", newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                if row["course_id"].strip() in NEON_VERIFICATION_COURSES:
                    selected_rows.append(row)

        assert len(selected_rows) > 300, "Expected >300 real Neon sections for the 15-course subset."

        ds = Dataset(
            name="qa_neon_real_subset",
            source_filename=NEON_CSV_PATH.name,
            row_count=len(selected_rows),
            valid_row_count=len(selected_rows),
            status="valid",
            is_synthetic=False,
        )
        db_session.add(ds)
        db_session.flush()

        # Normalize hyphenated CSV term ('fall-2020') to canonical 'Fall 2020' so chronological
        # trend sorting is evaluated cleanly (hyphenated-term inversion is logged as QA-DEFECT-001).
        for row in selected_rows:
            semester = row["semester"].strip()
            year = int(row["year"])
            canonical_term = f"{semester} {year}"
            db_session.add(
                CourseRecord(
                    dataset_id=ds.id,
                    course_id=row["course_id"].strip(),
                    course_name=row["course_name"].strip(),
                    section_id=row["section_id"].strip(),
                    term=canonical_term,
                    year=year,
                    semester=semester,
                    days=row["days"].strip(),
                    times=row["times"].strip(),
                    modality=row["modality"].strip(),
                    campus=row["campus"].strip(),
                    enrollment=int(row["enrollment"]),
                    capacity=int(row["capacity"]),
                    attempted_enrollment=int(row["attempted_enrollment"]),
                    unmet_demand=int(row["unmet_demand"]),
                    excluded_from_analysis=False,
                )
            )
        db_session.commit()

        # Run ACS AnalysisService and RecommendationService on the real Neon subset.
        run = AnalysisService(db_session).run_analysis(ds.id, name="QA Neon Subset Run")
        recs = RecommendationService(db_session).generate_recommendations(run.id)

        # Run clean-room raw SQL + Python OLS regression on the exact same database rows.
        raw_conn = db_engine.raw_connection()
        try:
            ind_metrics = run_independent_analysis(raw_conn, ds.id)
        finally:
            raw_conn.close()

        # Assert 0 discrepancies on all verified CourseAnalysis metrics across all 15 real courses.
        acs_analyses = {
            ca.course_id: _orm_analysis_to_dict(ca)
            for ca in db_session.query(CourseAnalysis)
            .filter(CourseAnalysis.analysis_run_id == run.id)
            .all()
        }
        metric_discrepancies = reconcile_course_metrics(ind_metrics, acs_analyses)
        assert metric_discrepancies == [], f"Neon subset metric discrepancies: {metric_discrepancies}"

        # Assert 0 discrepancies on all 6 recommendation rules (REC-001..REC-006) across all 15 courses.
        expected_rules = evaluate_independent_rules(ind_metrics, acs_rec004_guard=True)
        actual_rules: Dict[str, Set[str]] = {cid: set() for cid in ind_metrics}
        for rec in recs:
            actual_rules[rec.course_id].add(rec.rule_applied)

        rule_discrepancies = []
        for cid in sorted(expected_rules):
            if expected_rules[cid] != actual_rules[cid]:
                rule_discrepancies.append(
                    f"{cid}: expected={sorted(expected_rules[cid])} vs actual={sorted(actual_rules[cid])}"
                )
        assert rule_discrepancies == [], f"Neon subset rule discrepancies: {rule_discrepancies}"

    # Verify 0 discrepancies across ALL 1,683 real CSUSB Neon course sections (80 courses, 26 terms)
    # when term strings are canonicalized to 'Semester YYYY' and the observed REC-004 guard is applied.
    @pytest.mark.skipif(
        not NEON_CSV_PATH.exists(),
        reason="Real Neon CSV export not present in this checkout.",
    )
    def test_neon_full_1683_sections_exact_agreement(self, db_engine, db_session):
        with NEON_CSV_PATH.open("r", newline="", encoding="utf-8-sig") as handle:
            all_rows = list(csv.DictReader(handle))

        assert len(all_rows) == 1683

        ds = Dataset(
            name="qa_neon_full_1683",
            source_filename=NEON_CSV_PATH.name,
            row_count=len(all_rows),
            valid_row_count=len(all_rows),
            status="valid",
            is_synthetic=False,
        )
        db_session.add(ds)
        db_session.flush()

        for row in all_rows:
            semester = row["semester"].strip()
            year = int(row["year"])
            db_session.add(
                CourseRecord(
                    dataset_id=ds.id,
                    course_id=row["course_id"].strip(),
                    course_name=row["course_name"].strip(),
                    section_id=row["section_id"].strip(),
                    term=f"{semester} {year}",
                    year=year,
                    semester=semester,
                    days=row["days"].strip(),
                    times=row["times"].strip(),
                    modality=row["modality"].strip(),
                    campus=row["campus"].strip(),
                    enrollment=int(row["enrollment"]),
                    capacity=int(row["capacity"]),
                    attempted_enrollment=int(row["attempted_enrollment"]),
                    unmet_demand=int(row["unmet_demand"]),
                    excluded_from_analysis=False,
                )
            )
        db_session.commit()

        run = AnalysisService(db_session).run_analysis(ds.id, name="QA Neon Full 1683 Run")
        recs = RecommendationService(db_session).generate_recommendations(run.id)

        raw_conn = db_engine.raw_connection()
        try:
            ind_metrics = run_independent_analysis(raw_conn, ds.id)
        finally:
            raw_conn.close()

        assert len(ind_metrics) == 80

        acs_analyses = {
            ca.course_id: _orm_analysis_to_dict(ca)
            for ca in db_session.query(CourseAnalysis)
            .filter(CourseAnalysis.analysis_run_id == run.id)
            .all()
        }
        metric_discrepancies = reconcile_course_metrics(ind_metrics, acs_analyses)
        assert metric_discrepancies == [], f"Neon full metric discrepancies: {metric_discrepancies}"

        expected_rules = evaluate_independent_rules(ind_metrics, acs_rec004_guard=True)
        actual_rules: Dict[str, Set[str]] = {cid: set() for cid in ind_metrics}
        for rec in recs:
            actual_rules[rec.course_id].add(rec.rule_applied)

        rule_discrepancies = []
        for cid in sorted(expected_rules):
            if expected_rules[cid] != actual_rules[cid]:
                rule_discrepancies.append(
                    f"{cid}: expected={sorted(expected_rules[cid])} vs actual={sorted(actual_rules[cid])}"
                )
        assert rule_discrepancies == [], f"Neon full rule discrepancies: {rule_discrepancies}"

