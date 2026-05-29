"""file-changed-validator: on file.modified events, run project tests.

Designed to be called as a cron job handler via BehaviorDispatcher.poll_and_dispatch.
"""

import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_CMD = [sys.executable, "-m", "pytest", "tests/", "-q"]


def handle(event: dict) -> dict:
    """Handle a file.modified event by running project tests.

    Returns a result dict with success status and output.
    """
    path = event.get("payload", {}).get("path", "")
    result = {
        "event_id": event.get("id"),
        "trigger": path,
        "tests_ran": True,
        "passed": False,
        "output": "",
    }

    try:
        proc = subprocess.run(
            TEST_CMD,
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=120,
        )
        result["passed"] = proc.returncode == 0
        result["output"] = proc.stdout[-2000:]  # last 2000 chars
    except subprocess.TimeoutExpired:
        result["passed"] = False
        result["output"] = "Test run timed out after 120s"
    except Exception as exc:
        result["passed"] = False
        result["output"] = str(exc)

    return result
