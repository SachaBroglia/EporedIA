"""Generate a unified Markdown test report from JUnit XML files."""

import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

REPORTS = {
    "Backend — Pytest": "pytest.xml",
    "Database — PostgreSQL": "postgres.xml",
    "Frontend — Vitest": "vitest.xml",
    "Browser — Playwright": "playwright.xml",
}


def read_report(path: Path) -> Counter[str]:
    """Read test results from a JUnit XML report."""

    root = ET.parse(path).getroot()
    counts: Counter[str] = Counter()

    for case in root.iter("testcase"):
        counts["total"] += 1

        if case.find("failure") is not None or case.find("error") is not None:
            counts["failed"] += 1
        elif case.find("skipped") is not None:
            counts["skipped"] += 1
        else:
            counts["passed"] += 1

    if not counts["total"]:
        raise ValueError("Empty test report")

    return counts


def main() -> int:
    """Generate the combined test summary."""

    if len(sys.argv) != 2:
        print("Usage: python test_summary.py REPORT_DIRECTORY")
        return 1

    directory = Path(sys.argv[1])
    totals: Counter[str] = Counter()
    incomplete = False

    print("## EporedIA — Automated Test Report")
    print()
    print("| Test Suite | Passed | Failed | Skipped | Total |")
    print("|---|---:|---:|---:|---:|")

    for name, filename in REPORTS.items():
        try:
            counts = read_report(directory / filename)
        except (OSError, ET.ParseError, ValueError):
            print(f"| {name} | N/A | N/A | N/A | N/A |")
            incomplete = True
            continue

        totals.update(counts)

        print(
            f"| {name} | {counts['passed']} | "
            f"{counts['failed']} | {counts['skipped']} | "
            f"{counts['total']} |"
        )

    print(
        f"| **Total** | **{totals['passed']}** | "
        f"**{totals['failed']}** | **{totals['skipped']}** | "
        f"**{totals['total']}** |"
    )

    print()

    if incomplete:
        print("⚠️ **Incomplete report. Some results are unavailable.**")
        return 1

    if totals["failed"]:
        print("❌ **Some tests failed.**")
        return 1

    if totals["skipped"]:
        print("⚠️ **No failures, but some tests were skipped.**")
    else:
        print("✅ **All tests passed.**")

    return 0


if __name__ == "__main__":
    sys.exit(main())
