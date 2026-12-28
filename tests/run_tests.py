"""Runs all the tests, four at a time, so that they finish sooner.

Run from the journey-planner folder:  python tests/run_tests.py
"""
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent


# ---------- RUN ONE TEST ----------
def run(name):
    result = subprocess.run([sys.executable, "-m", "unittest", f"test_planner.PlannerTests.{name}"],
                            cwd=HERE, capture_output=True, text=True)
    return name, result


# ---------- RUN ALL ----------
# The long "story" tests start first, so that no long test is left for the end.
if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    from test_planner import PlannerTests
    names = unittest.TestLoader().getTestCaseNames(PlannerTests)
    names.sort(key=lambda name: "story" not in name)
    failed = 0
    with ThreadPoolExecutor(4) as pool:
        for name, result in pool.map(run, names):
            print("ok    " if result.returncode == 0 else "FAILED", name, flush=True)
            if result.returncode:
                failed += 1
                print(result.stderr)
    print(f"\n{len(names) - failed} of {len(names)} tests passed")
    sys.exit(1 if failed else 0)
