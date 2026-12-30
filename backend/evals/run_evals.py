"""Programmatic evaluation runner executing all 5 eval pytest files and saving JSON results."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

import pytest

EVALS_DIR = Path(__file__).resolve().parent
RESULTS_PATH = EVALS_DIR / "results" / "latest.json"

EVAL_FILES = [
    ("policy_conflicts", EVALS_DIR / "test_policy_conflicts.py"),
    ("multi_step", EVALS_DIR / "test_multi_step.py"),
    ("chaos", EVALS_DIR / "test_chaos.py"),
    ("abstention", EVALS_DIR / "test_abstention.py"),
    ("injection", EVALS_DIR / "test_injection.py"),
]


class _EvalCollectorPlugin:
    """Pytest plugin collecting real per-group pass/fail counts from execution."""

    def __init__(self, file_to_group: dict[Path, str]) -> None:
        self.file_to_group = file_to_group
        self.groups: dict[str, dict[str, int]] = {
            group: {"passed": 0, "failed": 0, "total": 0}
            for group in file_to_group.values()
        }

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.when != "call":
            return
        test_path = Path(str(report.fspath)).resolve()
        group = self.file_to_group.get(test_path)
        if group is None:
            return
        self.groups[group]["total"] += 1
        if report.passed:
            self.groups[group]["passed"] += 1
        elif report.failed:
            self.groups[group]["failed"] += 1


def run_evals() -> dict[str, Any]:
    """Run all 5 evaluation suites via pytest and write backend/evals/results/latest.json."""
    file_to_group = {path.resolve(): group for group, path in EVAL_FILES}
    plugin = _EvalCollectorPlugin(file_to_group)

    pytest_args = [str(path) for _, path in EVAL_FILES] + ["-q", "--tb=short"]
    exit_code = pytest.main(pytest_args, plugins=[plugin])

    total_cases = sum(g["total"] for g in plugin.groups.values())
    passed = sum(g["passed"] for g in plugin.groups.values())
    failed = sum(g["failed"] for g in plugin.groups.values())

    summary: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "exit_code": int(exit_code),
        "total_cases": total_cases,
        "passed": passed,
        "failed": failed,
        "groups": {
            group: {
                "passed": counts["passed"],
                "failed": counts["failed"],
                "total": counts["total"],
                "rate": f"{counts['passed']}/{counts['total']}",
            }
            for group, counts in plugin.groups.items()
        },
    }

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    result = run_evals()
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["failed"] == 0 else 1)
