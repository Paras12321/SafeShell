import sys
import unittest
from pathlib import Path

_SAFESHELL_ROOT = Path(__file__).resolve().parents[1]
if str(_SAFESHELL_ROOT) not in sys.path:
    sys.path.insert(0, str(_SAFESHELL_ROOT))

from src.execution.executor import execute_assessment


class TestExecuteAssessment(unittest.TestCase):
    def test_confirmation_is_reported_before_execution(self):
        assessment = {
            "status": "ready",
            "raw_command": "echo should-not-run",
            "decision": {
                "final_action": "CONFIRM",
                "reason": "Approval is required.",
            },
            "parsed_command": {},
            "analysis": {},
        }

        result = execute_assessment(assessment)

        self.assertEqual(result["status"], "confirmation_required")
        self.assertEqual(result["message"], "Approval is required.")


if __name__ == "__main__":
    unittest.main()
