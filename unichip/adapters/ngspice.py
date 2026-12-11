"""Analog SPICE netlist verification adapter (`ngspice` + static netlist checker)."""

from __future__ import annotations

from pathlib import Path

from unichip.adapters.base import Diagnostic, VerificationResult, find_tool, run_tool_command


class SpiceStaticChecker:
    """Pure-Python SPICE netlist structural sanity checker."""

    def verify(self, spice_path: Path) -> VerificationResult:
        if not spice_path.exists():
            return VerificationResult(
                tool_name="spice_static_checker",
                stage="spice",
                mode="static_preflight",
                passed=False,
                return_code=1,
                diagnostics=[
                    Diagnostic(
                        severity="error",
                        stage="spice",
                        code="SPICE001",
                        file=str(spice_path),
                        message=f"SPICE netlist not found: {spice_path}",
                    )
                ],
            )
        lines = [
            ln.strip() for ln in spice_path.read_text(encoding="utf-8").splitlines() if ln.strip()
        ]
        diags: list[Diagnostic] = []
        if not any(ln.lower() == ".end" for ln in lines):
            diags.append(
                Diagnostic(
                    severity="error",
                    stage="spice",
                    code="SPICE002",
                    file=str(spice_path),
                    message="Missing '.end' directive in SPICE netlist.",
                )
            )
        has_ground = any(
            " 0 " in f" {ln} " or " gnd " in f" {ln.lower()} "
            for ln in lines
            if not ln.startswith("*")
        )
        if not has_ground:
            diags.append(
                Diagnostic(
                    severity="error",
                    stage="spice",
                    code="SPICE003",
                    file=str(spice_path),
                    message="No reference ground node ('0' or 'GND') found in SPICE netlist.",
                )
            )
        passed = not any(d.severity == "error" for d in diags)
        return VerificationResult(
            tool_name="spice_static_checker",
            stage="spice",
            mode="static_preflight",
            passed=passed,
            return_code=0 if passed else 1,
            diagnostics=diags,
        )


class NgspiceAdapter:
    """Adapter for `ngspice -b` batch analog simulation."""

    def verify(self, spice_path: Path) -> VerificationResult:
        spice_path = spice_path.resolve()
        exe = find_tool("ngspice")
        if exe is None:
            return VerificationResult(
                tool_name="ngspice",
                stage="spice",
                mode="eda_binary",
                passed=True,
                tool_available=False,
                raw_log="ngspice not installed on PATH; skipped.",
            )
        rc, out = run_tool_command([exe, "-b", str(spice_path)], cwd=spice_path.parent)
        diags: list[Diagnostic] = []
        if rc != 0 or "Error:" in out or "doAnalyses: Timestep too small" in out:
            diags.append(
                Diagnostic(
                    severity="error",
                    stage="spice",
                    code="NGSPICE_FAIL",
                    file=str(spice_path),
                    message="ngspice batch simulation failed or failed to converge.",
                )
            )
        passed = rc == 0 and not any(d.severity == "error" for d in diags)
        return VerificationResult(
            tool_name="ngspice",
            stage="spice",
            mode="eda_binary",
            passed=passed,
            tool_available=True,
            return_code=rc,
            diagnostics=diags,
            raw_log=out,
        )
