"""Polished Textual interface for SafeShell's policy-enforced executor."""

from __future__ import annotations

import getpass
import os
from typing import Any, Dict

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, RichLog, Static

from src.execution.executor import assess_command, execute_assessment

_RISK_COLOR = {"low": "green", "medium": "yellow", "high": "red", "critical": "bold red"}
_ACTION_COLOR = {"ALLOW": "green", "WARN": "yellow", "WARN_CONFIRM": "red", "BLOCK": "bold red"}


class Panel(Vertical):
    """Reusable titled panel used by the workspace."""

    title = "Panel"
    body_id = "panel-body"

    def compose(self) -> ComposeResult:
        yield Static(self.title, classes="panel-title")
        yield Static("No data yet.", id=self.body_id)

    def show(self, text: str) -> None:
        self.query_one(f"#{self.body_id}", Static).update(text)


class ParsedCommandPanel(Panel):
    title, body_id = "Parsed details", "parsed-body"

    def show_parsed(self, ast: Dict[str, Any]) -> None:
        self.show("\n".join([
            f"Command      {ast.get('command', '-')}",
            f"Arguments    {' '.join(ast.get('args', [])) or '-'}",
            f"Flags        {' '.join(ast.get('flags', [])) or '-'}",
            f"Target       {ast.get('target_path') or '-'}",
            f"Privileges   {'sudo' if ast.get('is_sudo') else 'standard'}",
            f"Pipe target  {ast.get('pipe_to') or '-'}",
        ]))


class AnalysisPanel(Panel):
    title, body_id = "Safety result", "analysis-body"

    def show_analysis(self, analysis: Dict[str, Any]) -> None:
        risk = analysis.get("final_risk", "unknown")
        action = analysis.get("action", "unknown")
        risk_color = _RISK_COLOR.get(risk, "white")
        action_color = _ACTION_COLOR.get(action, "white")
        self.show("\n".join([
            f"Risk        [{risk_color}]{risk.upper()}[/{risk_color}]",
            f"Action      [{action_color}]{action}[/{action_color}]",
            "",
            analysis.get("explanation", "-"),
            "",
            f"Safer option: {analysis.get('suggested_alternative', '-')}",
        ]))


class OutputPanel(Vertical):
    """Scrollable terminal-style output pane."""

    def compose(self) -> ComposeResult:
        yield Static("Command output", classes="panel-title")
        yield RichLog(id="output-log", wrap=True, highlight=False, markup=False)

    def write(self, text: str) -> None:
        self.query_one("#output-log", RichLog).write(text)

    def clear(self) -> None:
        self.query_one("#output-log", RichLog).clear()


class HistoryPanel(Panel):
    title, body_id = "Recent commands", "history-body"

    def show_history(self, history: list[tuple[str, str]]) -> None:
        if not history:
            self.show("No commands executed yet.")
            return
        lines = [f"[{state}] {command}" for command, state in history[-8:][::-1]]
        self.show("\n".join(lines))


class StatusPanel(Static):
    def set_status(self, status: str, detail: str = "") -> None:
        self.update(f"[bold]{status}[/bold]  {detail}".rstrip())


class SafeShellScreen(Screen):
    """Analyze, apply internal policy, confirm when needed, then execute."""

    BINDINGS = [
        ("ctrl+enter", "execute", "Run"),
        ("ctrl+l", "clear_output", "Clear output"),
        ("ctrl+d", "toggle_details", "Details"),
        ("ctrl+k", "focus_command", "Command"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.assessment: Dict[str, Any] | None = None
        self.awaiting_confirmation = False
        self.history: list[tuple[str, str]] = []
        self.history_index: int | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="workspace"):
            yield Static("SAFE COMMAND WORKBENCH", id="hero")
            yield Static("Analyze first. Safe commands run immediately; risky commands are confirmed when needed.", id="subtitle")
            yield Input(placeholder="Enter a Linux command, e.g. pwd", id="command-input")
            with Horizontal(id="actions"):
                yield Button("Analyze", id="analyze-button", variant="primary")
                yield Button("Run", id="execute-button", disabled=True, variant="success")
                yield Button("Details", id="details-button")
                yield Button("Clear output", id="clear-button")
            with Horizontal(classes="result-row"):
                yield AnalysisPanel(id="analysis-panel")
                yield HistoryPanel(id="history-panel")
            yield ParsedCommandPanel(id="parsed-panel")
            yield OutputPanel(id="output-panel")
            yield StatusPanel("READY  Enter a command to begin.", id="status-panel")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#parsed-panel", ParsedCommandPanel).display = False
        self.query_one("#history-panel", HistoryPanel).show_history(self.history)
        self.query_one("#command-input", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        actions = {
            "analyze-button": self._analyze,
            "execute-button": self._execute,
            "details-button": self.action_toggle_details,
            "clear-button": self.action_clear_output,
        }
        action = actions.get(event.button.id)
        if action:
            action()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "command-input":
            self._analyze()

    def on_key(self, event) -> None:
        """Recall local session history while the command field is focused."""
        if not self.history or self.focused is not self.query_one("#command-input", Input):
            return
        if event.key not in {"up", "down"}:
            return
        if self.history_index is None:
            self.history_index = len(self.history)
        if event.key == "up":
            self.history_index = max(0, self.history_index - 1)
        else:
            self.history_index = min(len(self.history), self.history_index + 1)
        command = "" if self.history_index == len(self.history) else self.history[self.history_index][0]
        self.query_one("#command-input", Input).value = command
        event.stop()

    def action_execute(self) -> None:
        self._execute()

    def action_clear_output(self) -> None:
        self.query_one("#output-panel", OutputPanel).clear()
        self.query_one("#status-panel", StatusPanel).set_status("READY", "Output cleared.")

    def action_toggle_details(self) -> None:
        panel = self.query_one("#parsed-panel", ParsedCommandPanel)
        panel.display = not panel.display

    def action_focus_command(self) -> None:
        self.query_one("#command-input", Input).focus()

    def _analyze(self) -> None:
        status = self.query_one("#status-panel", StatusPanel)
        execute_button = self.query_one("#execute-button", Button)
        role = os.environ.get("SAFESHELL_ROLE", "developer")
        raw_command = self.query_one("#command-input", Input).value
        status.set_status("ANALYZING", "Checking command safety…")
        execute_button.disabled = True
        execute_button.label = "Run"
        self.awaiting_confirmation = False
        self.history_index = None
        self.assessment = assess_command(raw_command, role, getpass.getuser())

        if self.assessment["status"] == "error":
            self.query_one("#analysis-panel", AnalysisPanel).show(
                f"[bold red]Unable to analyze[/bold red]\n{self.assessment.get('message', 'Invalid command')}"
            )
            status.set_status("ERROR", self.assessment.get("message", "Invalid command"))
            return

        self.query_one("#analysis-panel", AnalysisPanel).show_analysis(self.assessment["analysis"])
        self.query_one("#parsed-panel", ParsedCommandPanel).show_parsed(self.assessment["parsed_command"])
        blocked = self.assessment["decision"]["final_action"] == "BLOCK"
        execute_button.disabled = blocked
        status.set_status("BLOCKED" if blocked else "READY", "Command is blocked by safety policy." if blocked else "Ready to run.")

    def _execute(self) -> None:
        if not self.assessment or self.assessment.get("status") != "ready":
            return
        status = self.query_one("#status-panel", StatusPanel)
        output = self.query_one("#output-panel", OutputPanel)
        button = self.query_one("#execute-button", Button)
        decision = self.assessment["decision"]

        if decision["final_action"] == "CONFIRM" and not decision["skip_confirmation"] and not self.awaiting_confirmation:
            self.awaiting_confirmation = True
            button.label = "Confirm & run"
            status.set_status("CONFIRM", "Click Run again to confirm execution.")
            return

        status.set_status("RUNNING", "Execution will stop automatically after 30 seconds.")
        button.disabled = True
        result = execute_assessment(self.assessment, approved=self.awaiting_confirmation)
        command = self.assessment["raw_command"]
        if result["status"] == "executed":
            output.write(f"$ {command}\nexit code: {result['returncode']}")
            if result["stdout"]:
                output.write(result["stdout"].rstrip())
            if result["stderr"]:
                output.write(f"stderr:\n{result['stderr'].rstrip()}")
            self._add_history(command, "ran" if result["returncode"] == 0 else "failed")
            status.set_status("COMPLETE", "Command completed and outcome recorded.")
        else:
            output.write(result.get("message", "Command was not executed."))
            self._add_history(command, "blocked" if result["status"] == "blocked" else "not run")
            status.set_status(result["status"].upper(), result.get("message", ""))

    def _add_history(self, command: str, state: str) -> None:
        self.history.append((command, state))
        self.query_one("#history-panel", HistoryPanel).show_history(self.history)


class SafeShellApp(App):
    TITLE = "SafeShell"
    CSS = """
    Screen { background: $surface; }
    #workspace { padding: 1 3; }
    #hero { color: $accent; text-style: bold; height: 1; }
    #subtitle { color: $text-muted; margin-bottom: 1; }
    #command-input { margin: 1 0; }
    #actions { height: auto; }
    #actions Button { margin-right: 1; }
    .result-row { height: auto; margin-top: 1; }
    AnalysisPanel, HistoryPanel, ParsedCommandPanel, OutputPanel {
        border: round $primary; padding: 1 2; height: auto; margin-right: 1;
    }
    AnalysisPanel { width: 2fr; border: round $secondary; }
    HistoryPanel { width: 1fr; }
    ParsedCommandPanel { margin-top: 1; }
    OutputPanel { margin-top: 1; border: round $success; height: 14; }
    #output-log { height: 1fr; background: $panel; }
    .panel-title { text-style: bold; color: $text-muted; padding-bottom: 1; }
    #status-panel { margin-top: 1; padding: 0 1; color: $text-muted; }
    """

    def on_mount(self) -> None:
        self.push_screen(SafeShellScreen())


def run() -> None:
    SafeShellApp().run()


if __name__ == "__main__":
    run()
