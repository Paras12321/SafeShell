<<<<<<< HEAD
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
=======
"""
executor.py

Command execution layer for SafeShell.

ONLY place that actually executes a command. Runs AFTER
CommandGateway + trust_engine. Does NOT re-implement safety itself.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

_SAFESHELL_ROOT = Path(__file__).resolve().parents[2]
if str(_SAFESHELL_ROOT) not in sys.path:
    sys.path.insert(0, str(_SAFESHELL_ROOT))

from src.gateway.command_gateway import CommandGateway
from src.trust.trust_engine import evaluate, record_outcome
from src.trust.user_profile import get_user_profile
from src.audit.audit_logger import log_command


def assess_command(raw_command: str, role: str, user_id: str = "default") -> dict:
    """Compatibility wrapper used by the Textual TUI.

    Returns a dict shaped like the CLI expects during analyze/execute flows,
    including the parsed command, risk analysis, and final trust decision.
    """
    gateway = CommandGateway()
    profile = get_user_profile(role)

    result = gateway.process(raw_command)
    if result["status"] == "error":
        return {
            "status": "error",
            "raw_command": raw_command,
            "message": result.get("message", "Unable to analyze command."),
            "error_type": result.get("error_type", "analysis_error"),
        }

    parsed_command = result["parsed_command"]
    analysis = result["analysis"]
    decision = evaluate(raw_command, role, user_id, analysis, parsed_command)

    assessment = {
        "status": "ready",
        "raw_command": raw_command,
        "parsed_command": parsed_command,
        "analysis": analysis,
        "decision": decision,
        "role": role,
        "user_id": user_id,
        "profile": profile,
    }

    if decision.get("final_action") == "BLOCK":
        assessment["status"] = "blocked"

    return assessment


def execute_assessment(assessment: dict, approved: bool = False) -> dict:
    """Execute a previously-assessed command, honoring confirm/block decisions."""
    if not assessment or assessment.get("status") == "error":
        return {
            "status": "error",
            "message": assessment.get("message", "Command could not be assessed.") if assessment else "No assessment available.",
        }

    raw_command = assessment["raw_command"]
    decision = assessment.get("decision", {})
    final_action = decision.get("final_action", "BLOCK")

    if final_action == "BLOCK":
        message = decision.get("reason", "Command blocked by safety policy.")
        record_outcome(assessment.get("user_id", "default"), assessment["parsed_command"], "BLOCKED", assessment["analysis"].get("final_risk", "?"))
        log_command(raw_command, assessment.get("role", "developer"), assessment.get("profile", {}).get("risk_level", "unknown"), "BLOCKED", message)
        return {"status": "blocked", "message": message}

    if final_action == "CONFIRM" and not approved:
        message = decision.get("reason", "Confirmation required to execute this command.")
        return {"status": "confirmation_required", "message": message}

    try:
        result = subprocess.run(shlex.split(raw_command), capture_output=True, text=True)
        outcome = "ALLOWED" if result.returncode == 0 else "FAILED"
        record_outcome(assessment.get("user_id", "default"), assessment["parsed_command"], outcome, assessment["analysis"].get("final_risk", "?"))
        log_command(raw_command, assessment.get("role", "developer"), assessment.get("profile", {}).get("risk_level", "unknown"), outcome, "Executed via assessment workflow")
        return {
            "status": "executed",
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "message": "Command executed successfully." if result.returncode == 0 else "Command executed with a non-zero exit code.",
        }
    except Exception as exc:
        log_command(raw_command, assessment.get("role", "developer"), assessment.get("profile", {}).get("risk_level", "unknown"), "ERROR", str(exc))
        return {"status": "error", "message": str(exc)}


def execute_command(raw_command: str, role: str, user_id: str = "default", dry_run: bool = False) -> None:
    gateway = CommandGateway()
    profile = get_user_profile(role)
    print(f"User: {profile['name']}")

    result = gateway.process(raw_command)
    if result["status"] == "error":
        print(f"PARSE ERROR [{result['error_type']}]: {result['message']}")
        log_command(raw_command, role, profile["risk_level"], "ERROR", result["message"])
        return

    parsed_command = result["parsed_command"]
    analysis = result["analysis"]
    print(f"Risk: {analysis.get('final_risk','?').upper()} | Action: {analysis.get('action','?')}")
    print(f"Explanation: {analysis.get('explanation','-')}")

    decision = evaluate(raw_command, role, user_id, analysis, parsed_command)
    print(f"Decision: {decision['final_action']} -- {decision['reason']}")

    final_action = decision["final_action"]

    if final_action == "BLOCK":
        log_command(raw_command, role, profile["risk_level"], "BLOCKED", decision["reason"])
        record_outcome(user_id, parsed_command, "BLOCKED", analysis.get("final_risk","?"))
        return

    if final_action == "CONFIRM" and not decision["skip_confirmation"] and not dry_run:
        approval = input("Proceed anyway? (yes/no): ")
        if approval.strip().lower() != "yes":
            print("Rejected by user.")
            log_command(raw_command, role, profile["risk_level"], "REJECTED", "User declined")
            record_outcome(user_id, parsed_command, "REJECTED", analysis.get("final_risk","?"))
            return

    if dry_run:
        print(f"[DRY RUN] Would execute: {raw_command}")
        print(f"[DRY RUN] Decision: {final_action} -- command NOT actually run")
        log_command(raw_command, role, profile["risk_level"], "DRY_RUN", decision["reason"])
        record_outcome(user_id, parsed_command, "DRY_RUN", analysis.get("final_risk","?"))
        return

    _run(raw_command, role, profile["risk_level"], user_id, parsed_command, analysis)


def _run(raw_command, role, risk_level, user_id, parsed_command, analysis) -> None:
    try:
        result = subprocess.run(shlex.split(raw_command), capture_output=True, text=True)
        print(result.stdout)
        if result.stderr:
            print(result.stderr)
        log_command(raw_command, role, risk_level, "ALLOWED", "Executed successfully")
        record_outcome(user_id, parsed_command, "ALLOWED", analysis.get("final_risk","?"))
    except Exception as exc:
        print("Execution error:", exc)
        log_command(raw_command, role, risk_level, "ERROR", str(exc))


if __name__ == "__main__":
    role_input = input("Enter user role (normal/developer/admin): ")
    user_id_input = input("Enter user id: ")
    command_input = input("Enter command: ")
    dry_run_input = input("Dry run? (yes/no): ").strip().lower() == "yes"
    execute_command(command_input, role_input, user_id_input, dry_run=dry_run_input)
>>>>>>> upstream/main
