"""Shared diagnostic models and subprocess execution helpers for tool adapters."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Diagnostic:
    """Structured error/warning extracted from an EDA or CAD tool."""

    severity: str  # "error" | "warning" | "info"
    stage: str  # "lint" | "sim" | "synth" | "sta" | "erc" | "drc" | "spice" | "cad3d"
    code: str
    message: str
    file: str = ""
    line: int | None = None
    suggestion: str = ""


@dataclass
class VerificationResult:
    """Standardized output of any verification adapter."""

    tool_name: str
    stage: str
    mode: str  # "eda_binary" | "static_preflight"
    passed: bool
    tool_available: bool = True
    return_code: int = 0
    diagnostics: list[Diagnostic] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    raw_log: str = ""

    @property
    def error_count(self) -> int:
        return sum(1 for d in self.diagnostics if d.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for d in self.diagnostics if d.severity == "warning")


def find_tool(binary_name: str) -> str | None:
    """Locate an executable on PATH without spawning a shell."""
    return shutil.which(binary_name)


def run_tool_command(
    args: list[str], cwd: Path | None = None, timeout_s: int = 60
) -> tuple[int, str]:
    """Run an external EDA/CAD binary safely with captured combined output."""
    proc = subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    return proc.returncode, proc.stdout
