"""Policy-enforced command execution for every SafeShell interface."""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

_SAFESHELL_ROOT = Path(__file__).resolve().parents[2]
if str(_SAFESHELL_ROOT) not in sys.path:
    sys.path.insert(0, str(_SAFESHELL_ROOT))

from src.audit.audit_logger import log_command
from src.trust.trust_engine import evaluate, record_outcome
from src.trust.user_profile import get_user_profile


def assess_command(raw_command: str, role: str, user_id: str = "default") -> Dict[str, Any]:
    """Analyze without executing, then attach the authoritative trust decision."""
    # Import lazily: displaying the TUI and executing an already assessed
    # command should not require loading the optional semantic-search stack.
    from src.gateway.command_gateway import CommandGateway

    profile = get_user_profile(role)
    result = CommandGateway().process(raw_command)
    if result["status"] == "error":
        return {"status": "error", "role": role, "user_id": user_id, "profile": profile, **result}

    parsed_command = result["parsed_command"]
    analysis = result["analysis"]
    decision = evaluate(raw_command, role, user_id, analysis, parsed_command)
    return {
        "status": "ready", "role": role, "user_id": user_id, "profile": profile,
        "raw_command": raw_command, "parsed_command": parsed_command,
        "analysis": analysis, "decision": decision,
    }


def execute_assessment(assessment: Dict[str, Any], approved: bool = False) -> Dict[str, Any]:
    """Run a previously assessed command; no caller can bypass trust policy."""
    if assessment.get("status") != "ready":
        return {"status": "error", "message": "Command has not been successfully assessed."}

    decision = assessment["decision"]
    raw_command = assessment["raw_command"]
    role = assessment["role"]
    profile = assessment["profile"]
    parsed_command = assessment["parsed_command"]
    analysis = assessment["analysis"]

    if decision["final_action"] == "BLOCK":
        log_command(raw_command, role, profile["risk_level"], "BLOCKED", decision["reason"])
        record_outcome(assessment["user_id"], parsed_command, "BLOCKED", analysis.get("final_risk", "?"))
        return {"status": "blocked", "message": decision["reason"]}

    if decision["final_action"] == "CONFIRM" and not decision["skip_confirmation"] and not approved:
        return {"status": "confirmation_required", "message": decision["reason"]}

    try:
        completed = subprocess.run(
            shlex.split(raw_command), capture_output=True, text=True, timeout=30, check=False
        )
    except subprocess.TimeoutExpired:
        message = "Command timed out after 30 seconds."
        log_command(raw_command, role, profile["risk_level"], "ERROR", message)
        return {"status": "error", "message": message}
    except (OSError, ValueError) as exc:
        message = f"Execution error: {exc}"
        log_command(raw_command, role, profile["risk_level"], "ERROR", message)
        return {"status": "error", "message": message}

    log_command(raw_command, role, profile["risk_level"], "ALLOWED", "Executed successfully")
    record_outcome(assessment["user_id"], parsed_command, "ALLOWED", analysis.get("final_risk", "?"))
    return {"status": "executed", "returncode": completed.returncode,
            "stdout": completed.stdout, "stderr": completed.stderr}


def reject_assessment(assessment: Dict[str, Any]) -> Dict[str, Any]:
    """Record a user-declined confirmation without executing the command."""
    if assessment.get("status") != "ready":
        return {"status": "error", "message": "Command has not been successfully assessed."}
    log_command(
        assessment["raw_command"], assessment["role"], assessment["profile"]["risk_level"],
        "REJECTED", "User declined confirmation",
    )
    record_outcome(
        assessment["user_id"], assessment["parsed_command"], "REJECTED",
        assessment["analysis"].get("final_risk", "?"),
    )
    return {"status": "rejected", "message": "Command cancelled by user."}


def execute_command(raw_command: str, role: str, user_id: str = "default") -> Dict[str, Any]:
    """Interactive wrapper around the common policy-enforced path."""
    assessment = assess_command(raw_command, role, user_id)
    if assessment["status"] == "error":
        message = assessment.get("message", "Invalid command")
        print(f"PARSE ERROR [{assessment.get('error_type', 'error')}]: {message}")
        log_command(raw_command, role, assessment["profile"]["risk_level"], "ERROR", message)
        return assessment

    analysis, decision = assessment["analysis"], assessment["decision"]
    print(f"Risk: {analysis.get('final_risk', '?').upper()} | Action: {analysis.get('action', '?')}")
    approved = False
    if decision["final_action"] == "CONFIRM" and not decision["skip_confirmation"]:
        approved = input("Proceed anyway? (yes/no): ").strip().lower() == "yes"
        if not approved:
            log_command(raw_command, role, assessment["profile"]["risk_level"], "REJECTED", "User declined")
            record_outcome(user_id, assessment["parsed_command"], "REJECTED", analysis.get("final_risk", "?"))
            return {"status": "rejected", "message": "Rejected by user."}

    result = execute_assessment(assessment, approved=approved)
    if result["status"] == "executed":
        print(result["stdout"], end="" if result["stdout"].endswith("\n") else "\n")
        if result["stderr"]:
            print(result["stderr"], file=sys.stderr, end="" if result["stderr"].endswith("\n") else "\n")
    else:
        print(result["message"])
    return result


if __name__ == "__main__":
    role_input = input("Enter user role (normal/developer/admin): ")
    user_id_input = input("Enter user id: ")
    command_input = input("Enter command: ")
    execute_command(command_input, role_input, user_id_input)
