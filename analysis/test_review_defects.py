"""Acceptance tests for review defects CR-01, CR-02, CR-04. Run: python3 -I test_fixes.py"""
from metrics import SectionData, compute_demand_trend, compute_course_metrics

def sec(term, enr, cap, year=None):
    return SectionData(course_id="X", term=term, year=year, enrollment=enr, capacity=cap)

fails = []
def check(name, got, want):
    ok = got == want
    print(("PASS  " if ok else "FAIL  ") + name)
    print(f"        got {got!r}, expected {want!r}")
    if not ok: fails.append(name)

# CR-01: demand grows by adding sections. 30 -> 58 -> 86 students over 1, 2, 3 sections.
s1 = [sec("Fall 2023", 30, 40),
      sec("Fall 2024", 29, 40), sec("Fall 2024", 29, 40),
      sec("Fall 2025", 29, 40), sec("Fall 2025", 29, 40), sec("Fall 2025", 28, 40)]
trend, slope, _ = compute_demand_trend(s1)
check("CR-01 trend label", trend, "INCREASING")
check("CR-01 slope ~ +28/term", round(slope), 28)

# CR-02: full every past term, plus a future term already scheduled at zero.
s2 = [sec("Fall 2023", 40, 40), sec("Fall 2024", 40, 40),
      sec("Fall 2025", 40, 40), sec("Fall 2026", 40, 40),
      sec("Spring 2027", 0, 40)]
trend2, slope2, _ = compute_demand_trend(s2)
check("CR-02 future term ignored", trend2, "STABLE")
m2 = compute_course_metrics("X", s2)
check("CR-02 utilization unaffected", round(m2.avg_utilization_pct, 1), 100.0)
check("CR-02 past-term utilization", round(m2.utilization_by_term["Fall 2025"], 1), 100.0)

# CR-02b: full-capacity rate must ignore the future term too.
check("CR-02 full-capacity rate", round(m2.full_capacity_rate, 2), 1.0)

# CR-04: per-term utilization must be weighted, not an average of percentages.
s3 = [sec("Fall 2025", 10, 10), sec("Fall 2025", 10, 100)]
m3 = compute_course_metrics("X", s3)
check("CR-04 per-term utilization", round(m3.utilization_by_term["Fall 2025"], 1), 18.2)

# CR-05 regression: academic term order.
s4 = [sec("Fall 2025", 10, 20), sec("Winter 2025", 10, 20),
      sec("Summer 2025", 10, 20), sec("Spring 2025", 10, 20)]
m4 = compute_course_metrics("X", s4)
check("CR-05 term order", m4.terms_list,
      ["Winter 2025", "Spring 2025", "Summer 2025", "Fall 2025"])

print()
print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
