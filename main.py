"""
main.py

Interactive Command Line Interface for SafeShell.

Allows users to analyze Linux commands interactively in real time.
Evaluates command intent, flags, knowledge base facts, FAISS semantic search matches,
and the deterministic safety rules engine to display a detailed verdict.

Usage
-----
Interactive mode:
    python main.py

Single command mode:
    python main.py "sudo rm -rf /etc"
"""

import contextlib
import getpass
import io
import os
import shlex
import shutil
import subprocess
import sys
import textwrap

# Ensure UTF-8 output encoding for Windows terminals
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ANSI color escape codes for terminal formatting
COLOR_RESET = "\033[0m"
COLOR_BOLD = "\033[1m"
COLOR_RED = "\033[91m"
COLOR_YELLOW = "\033[93m"
COLOR_GREEN = "\033[92m"
COLOR_CYAN = "\033[96m"
COLOR_BLUE = "\033[94m"
COLOR_DIM = "\033[2m"


def _terminal_width() -> int:
    """Keep the CLI report readable on both narrow and wide terminals."""
    return max(64, min(shutil.get_terminal_size(fallback=(88, 24)).columns, 100))


def _divider(char: str = "─") -> str:
    return f"{COLOR_BLUE}{char * _terminal_width()}{COLOR_RESET}"


def _label(name: str, value: str) -> str:
    return f"  {COLOR_DIM}{name:<13}{COLOR_RESET}{value}"


def format_risk(risk: str) -> str:
    """Format risk level string with ANSI color coding."""
    risk_upper = risk.upper()
    if risk == "critical":
        return f"{COLOR_BOLD}{COLOR_RED}[CRITICAL]{COLOR_RESET}"
    elif risk == "high":
        return f"{COLOR_BOLD}{COLOR_RED}[HIGH]{COLOR_RESET}"
    elif risk == "medium":
        return f"{COLOR_BOLD}{COLOR_YELLOW}[MEDIUM]{COLOR_RESET}"
    else:
        return f"{COLOR_BOLD}{COLOR_GREEN}[LOW]{COLOR_RESET}"


def format_action(action: str) -> str:
    """Format policy action string with ANSI color coding."""
    if action == "BLOCK":
        return f"{COLOR_BOLD}{COLOR_RED}[BLOCK]{COLOR_RESET}"
    elif action == "WARN_CONFIRM":
        return f"{COLOR_BOLD}{COLOR_RED}[WARN & CONFIRM]{COLOR_RESET}"
    elif action == "WARN":
        return f"{COLOR_BOLD}{COLOR_YELLOW}[WARN]{COLOR_RESET}"
    else:
        return f"{COLOR_BOLD}{COLOR_GREEN}[ALLOW]{COLOR_RESET}"


def print_analysis(result: dict) -> None:
    """Print a compact, terminal-friendly safety result card."""
    cmd = result["raw_command"]
    risk = result["final_risk"]
    action = result["action"]
    rule = result["rule_result"]["matched_rule"]
    explanation = result["explanation"]
    alternative = result["suggested_alternative"]
    matches = result["semantic_matches"]

    wrap_width = max(40, _terminal_width() - 18)
    print("\n" + _divider())
    print(f"{COLOR_BOLD}{COLOR_CYAN}  SAFETY RESULT{COLOR_RESET}")
    print(_label("Command", cmd))
    print(_label("Risk", format_risk(risk)))
    print(_label("Action", format_action(action)))
    print(_label("Matched rule", rule))
    print(f"\n  {COLOR_BOLD}Why{COLOR_RESET}")
    for line in textwrap.wrap(explanation, width=wrap_width):
        print(f"  {line}")
    print(f"\n  {COLOR_BOLD}Safer option{COLOR_RESET}")
    for line in textwrap.wrap(alternative, width=wrap_width):
        print(f"  {line}")

    if matches:
        print(f"\n  {COLOR_DIM}Related command patterns{COLOR_RESET}")
        for idx, m in enumerate(matches[:3], 1):
            print(f"  {idx}. {m['command']:<12s} similarity {m['similarity']:.2f}  risk {m['known_risk']}")
    print(_divider())


def print_banner() -> None:
    print(f"{COLOR_BOLD}{COLOR_CYAN}")
    print(_divider("═"))
    print("  SAFESHELL  ·  COMMAND SAFETY WORKBENCH")
    print(f"{COLOR_RESET}{COLOR_DIM}  Analyze and run commands with policy enforcement.{COLOR_RESET}")
    print(f"{COLOR_DIM}  :help for controls · :quit to exit{COLOR_RESET}")
    print(_divider("═"))


def print_help() -> None:
    print("\n" + _divider())
    print(f"{COLOR_BOLD}  CONTROLS{COLOR_RESET}")
    print("  :help       Show this help")
    print("  :history    Show commands from this session")
    print("  :clear      Clear the terminal")
    print("  :quit       Exit SafeShell")
    print("  Any other input is analyzed; allowed commands run through policy enforcement.")
    print(_divider())


def print_history(history: list[str]) -> None:
    print("\n" + _divider())
    print(f"{COLOR_BOLD}  SESSION HISTORY{COLOR_RESET}")
    if not history:
        print("  No commands entered yet.")
    for index, command in enumerate(history[-12:], start=max(1, len(history) - 11)):
        print(f"  {COLOR_DIM}{index:>2}{COLOR_RESET}  {command}")
    print(_divider())


def print_git_context(raw_command: str) -> None:
    """Show concise Git context only when it is relevant to the user."""
    try:
        tokens = shlex.split(raw_command)
    except ValueError:
        tokens = []
    is_git_command = "git" in tokens[:2]

    try:
        in_repo = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            capture_output=True, text=True, timeout=2, check=False,
        ).stdout.strip() == "true"
    except (OSError, subprocess.TimeoutExpired):
        in_repo = False

    if not in_repo and not is_git_command:
        return

    print(f"\n  {COLOR_DIM}GIT CONTEXT{COLOR_RESET}")
    if not in_repo:
        print("  Not inside a Git repository.")
        return

    def git_output(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], capture_output=True, text=True, timeout=2, check=False,
            ).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return ""

    branch = git_output("branch", "--show-current") or "detached HEAD"
    status = git_output("status", "--short")
    print(f"  Branch       {branch}")
    print(f"  Working tree {'clean' if not status else 'has changes'}")


def assess_for_terminal(raw_command: str) -> dict:
    """Run backend analysis without exposing model/context diagnostics to users."""
    from SafeShell.src.execution.executor import assess_command

    # Model loading, Hugging Face notices, and context collector diagnostics
    # are operational details. The terminal UI renders only its own result.
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return assess_command(
                raw_command,
                os.environ.get("SAFESHELL_ROLE", "developer"),
                getpass.getuser(),
            )
    except Exception:
        return {
            "status": "error",
            "message": "The analysis engine is unavailable. Install the project dependencies and try again.",
        }


def interactive_loop():
    """Run interactive REPL loop for evaluating commands."""
    print_banner()
    history: list[str] = []

    while True:
        try:
            cmd = input(f"{COLOR_BOLD}{COLOR_CYAN}SafeShell{COLOR_RESET} {COLOR_DIM}ready{COLOR_RESET} › ").strip()
            if not cmd:
                continue
            if cmd.lower() in ("exit", "quit", "q", ":quit"):
                print(f"{COLOR_DIM}SafeShell closed.{COLOR_RESET}")
                break
            if cmd == ":help":
                print_help()
                continue
            if cmd == ":history":
                print_history(history)
                continue
            if cmd == ":clear":
                print("\033[2J\033[H", end="")
                print_banner()
                continue

            history.append(cmd)
            assessment = assess_for_terminal(cmd)
            if assessment["status"] == "error":
                print(f"{COLOR_RED}Analysis failed:{COLOR_RESET} {assessment.get('message', 'Unknown error')}")
                continue
            print_analysis(assessment["analysis"])
            print_git_context(cmd)
            execute_cmd(assessment)

        except (KeyboardInterrupt, EOFError):
            print(f"\n{COLOR_DIM}SafeShell closed.{COLOR_RESET}")
            break


def execute_cmd(assessment: dict) -> None:
    """Execute the already assessed command without exposing policy internals."""
    from SafeShell.src.execution.executor import execute_assessment, reject_assessment

    result = execute_assessment(assessment)
    if result["status"] == "confirmation_required":
        confirmation = input(f"{COLOR_YELLOW}This command needs confirmation. Run it? (yes/no): {COLOR_RESET}")
        if confirmation.strip().lower() != "yes":
            reject_assessment(assessment)
            print(f"{COLOR_DIM}Command cancelled.{COLOR_RESET}")
            return
        result = execute_assessment(assessment, approved=True)

    if result["status"] == "executed":
        print(f"\n{COLOR_DIM}COMMAND OUTPUT · exit code {result['returncode']}{COLOR_RESET}")
        if result["stdout"]:
            print(result["stdout"], end="" if result["stdout"].endswith("\n") else "\n")
        if result["stderr"]:
            print(f"{COLOR_YELLOW}stderr:{COLOR_RESET}")
            print(result["stderr"], end="" if result["stderr"].endswith("\n") else "\n")
        return

    print(f"{COLOR_RED}Command not run:{COLOR_RESET} {result.get('message', 'Blocked by safety policy.')}")


def main():
    args = sys.argv[1:]
    execute_mode = False
    
    if args and args[0] in ("-e", "--execute"):
        execute_mode = True
        args = args[1:]
        
    if args:
        raw_cmd = " ".join(args)
        assessment = assess_for_terminal(raw_cmd)
        if assessment["status"] == "error":
            print(f"{COLOR_RED}Analysis failed:{COLOR_RESET} {assessment.get('message', 'Unknown error')}")
            return
        print_analysis(assessment["analysis"])
        print_git_context(raw_cmd)
        if execute_mode:
            execute_cmd(assessment)
    else:
        interactive_loop()


if __name__ == "__main__":
    main()
