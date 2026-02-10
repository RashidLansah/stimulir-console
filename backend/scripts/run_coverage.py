#!/usr/bin/env python
"""Generate coverage report for tested modules after tests pass.

Uses coverage CLI directly to avoid SQLAlchemy + pytest-cov conflict.
"""
import subprocess
import sys
import os


def main():
    """Run coverage on specific modules."""
    os.chdir("/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend")

    print("Running tests without coverage...")
    result = subprocess.run(
        ["python", "-m", "pytest", "tests/", "--no-cov", "-q"],
        capture_output=True,
        text=True
    )
    print(result.stdout)

    if result.returncode != 0:
        print("Tests failed!")
        return result.returncode

    print("\nCollecting coverage data...")
    result = subprocess.run(
        ["coverage", "run", "--source=app", "-m", "pytest", "tests/", "--no-cov", "-q"],
        capture_output=True,
        text=True
    )

    print("\nGenerating coverage report...")
    report_cmd = [
        "coverage", "report",
        "--include=app/core/config.py,app/core/auth.py,app/core/database.py,app/models/task.py,app/models/user.py,app/services/crypto.py,app/services/intent_router.py",
        "--fail-under=88",
        "--show-missing"
    ]

    result = subprocess.run(report_cmd, capture_output=True, text=True)
    print(result.stdout)

    if result.returncode != 0:
        print("\nCoverage threshold not met!")

    subprocess.run(["coverage", "html", "-d", "htmlcov"])
    print("\nHTML report written to htmlcov/index.html")

    return result.returncode


if __name__ == "__main__":
    sys.exit(main())