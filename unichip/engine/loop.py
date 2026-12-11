"""Closed-loop autonomous hardware engineering pipeline (Generate -> Verify -> Repair)."""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from unichip.adapters.base import Diagnostic, VerificationResult
from unichip.adapters.cad3d import Cad3DVerifier, CadQueryAdapter
from unichip.adapters.pcb import KiCadCliAdapter, PcbNetlistVerifier
from unichip.adapters.vlsi import (
    IcarusVerilogAdapter,
    OpenSTAAdapter,
    RtlStaticAnalyzer,
    VerilatorAdapter,
    YosysAdapter,
)
from unichip.engine.repair import _extract_code_fence, repair_pcb_spec, repair_rtl_file
from unichip.generators.cad3d import generate_enclosure_artifacts
from unichip.generators.pcb import generate_pcb_artifacts
from unichip.generators.silicon import generate_silicon_artifacts, generate_sta_script
from unichip.providers.base import (
    LLMProvider,
    OfflineTemplateProvider,
    ProviderError,
    select_provider,
)
from unichip.spec.co_design import CoDesignIssue, validate_co_design
from unichip.spec.schema import HardwareSpec

_RAW_LOG_LIMIT = 4000


def _result_dict(result: VerificationResult) -> dict[str, Any]:
    """Serialize a result while capping the raw tool log."""
    data = asdict(result)
    if len(data["raw_log"]) > _RAW_LOG_LIMIT:
        data["raw_log"] = "...\n" + data["raw_log"][-_RAW_LOG_LIMIT:]
    return data


@dataclass
class DesignRunReport:
    """Full auditable sign-off report for a UniChip design execution."""

    project_name: str
    passed: bool
    iterations: int
    provider: str
    co_design_issues: list[CoDesignIssue] = field(default_factory=list)
    results: list[VerificationResult] = field(default_factory=list)
    artifacts: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    duration_s: float = 0.0
    generated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_name": self.project_name,
            "passed": self.passed,
            "iterations": self.iterations,
            "provider": self.provider,
            "generated_at": self.generated_at,
            "duration_s": round(self.duration_s, 3),
            "notes": self.notes,
            "co_design_issues": [asdict(i) for i in self.co_design_issues],
            "results": [_result_dict(r) for r in self.results],
            "artifacts": self.artifacts,
        }

    @property
    def executed_checks(self) -> list[VerificationResult]:
        return [r for r in self.results if r.tool_available]

    @property
    def skipped_checks(self) -> list[VerificationResult]:
        return [r for r in self.results if not r.tool_available]

    def to_markdown(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        lines = [
            f"# UniChip Sign-Off Report — `{self.project_name}`",
            "",
            f"- **Status:** {status}",
            f"- **Iterations:** {self.iterations}",
            f"- **Provider:** `{self.provider}`",
            f"- **Generated:** {self.generated_at or 'n/a'}",
            f"- **Duration:** {self.duration_s:.2f}s",
            "",
            "## Verification Checks",
            "",
            "| Tool | Stage | Mode | Status | Errors | Metrics |",
            "| :--- | :--- | :--- | :--- | ---: | :--- |",
        ]
        for r in self.results:
            if not r.tool_available:
                st = "SKIPPED (not installed)"
            else:
                st = "PASS" if r.passed else "FAIL"
            metrics_str = ", ".join(f"{k}={v}" for k, v in r.metrics.items()) or "-"
            lines.append(
                f"| `{r.tool_name}` | {r.stage} | {r.mode} | {st} | {r.error_count} | {metrics_str} |"
            )

        errors = [d for r in self.results for d in r.diagnostics if d.severity == "error"]
        if errors:
            lines.extend(["", "## Blocking Diagnostics", ""])
            for d in errors:
                loc = (
                    f" ({d.file}:{d.line})"
                    if d.file and d.line
                    else (f" ({d.file})" if d.file else "")
                )
                lines.append(f"- **[{d.code}]** {d.message}{loc}")
                if d.suggestion:
                    lines.append(f"  - _Suggested fix:_ {d.suggestion}")

        if self.co_design_issues:
            lines.extend(["", "## Co-Design Issues", ""])
            for issue in self.co_design_issues:
                lines.append(
                    f"- **[{issue.severity.upper()} {issue.code}]** ({issue.domain}) {issue.message}"
                )

        if self.notes:
            lines.extend(["", "## Run Notes", ""])
            lines.extend(f"- {note}" for note in self.notes)

        if self.artifacts:
            lines.extend(["", "## Generated Artifacts", ""])
            for key, val in self.artifacts.items():
                lines.append(f"- **{key}:** `{val}`")
        return "\n".join(lines) + "\n"


def run_verification_suite(
    spec: HardwareSpec,
    artifacts: dict[str, Path],
    liberty_path: str | None = None,
) -> list[VerificationResult]:
    """Run all applicable deterministic static & binary EDA/CAD verifiers."""
    results: list[VerificationResult] = []

    if spec.silicon is not None and "rtl" in artifacts:
        rtl_path = artifacts["rtl"]
        results.append(RtlStaticAnalyzer().verify(rtl_path, spec.silicon))
        results.append(VerilatorAdapter().verify(rtl_path))
        if "testbench" in artifacts:
            results.append(IcarusVerilogAdapter().verify(rtl_path, artifacts["testbench"]))

        netlist_path = rtl_path.with_name(f"{spec.silicon.module_name}_synth.v")
        results.append(
            YosysAdapter().verify(rtl_path, spec.silicon.module_name, write_netlist=netlist_path)
        )

        liberty = liberty_path or os.environ.get("UNICHIP_LIBERTY")
        sta_script = artifacts.get("sta_script")
        if liberty and sta_script is not None and netlist_path.exists() and "sdc" in artifacts:
            sta_script.write_text(
                generate_sta_script(spec.silicon, netlist_path.name, liberty), encoding="utf-8"
            )
            results.append(OpenSTAAdapter().verify(artifacts["sdc"], sta_script))

    if spec.pcb is not None:
        results.append(PcbNetlistVerifier().verify(spec.pcb))
        if "pcb" in artifacts:
            results.append(KiCadCliAdapter().verify_pcb(artifacts["pcb"]))

    if spec.pcb is not None and spec.enclosure is not None and spec.enclosure.enabled:
        if "stl" in artifacts:
            results.append(Cad3DVerifier().verify(artifacts["stl"], spec.pcb, spec.enclosure))
        if "cadquery_script" in artifacts:
            results.append(CadQueryAdapter().run_script(artifacts["cadquery_script"]))

    return results


def _synthesize_with_provider(
    spec: HardwareSpec,
    out_dir: Path,
    provider: LLMProvider,
) -> tuple[dict[str, Path], list[str]]:
    """Generate all domain artifacts, using the LLM for custom RTL when available."""
    artifacts: dict[str, Path] = {}
    notes: list[str] = []

    if spec.silicon is not None:
        sil_files = generate_silicon_artifacts(spec.silicon, out_dir)
        if spec.silicon.template == "custom" and not isinstance(provider, OfflineTemplateProvider):
            ports_desc = ", ".join(
                f"{p.direction} {p.name} ({p.width}b)" for p in spec.silicon.ports
            )
            prompt = (
                f"Write synthesizable SystemVerilog module `{spec.silicon.module_name}`.\n"
                f"Clock: {spec.silicon.clock_port} ({spec.silicon.clock_mhz} MHz), "
                f"Reset: {spec.silicon.reset_port} (active_low={spec.silicon.reset_active_low}).\n"
                f"Ports: {ports_desc}\n"
                f"Specification: {spec.silicon.description}\n"
                "Return ONLY SystemVerilog inside ```systemverilog fences."
            )
            try:
                generated = provider.complete(
                    "You are UniChip, an expert VLSI RTL designer.", prompt
                )
                if "module " in generated:
                    sil_files["rtl"].write_text(_extract_code_fence(generated), encoding="utf-8")
                    notes.append(f"Custom RTL generated by provider '{provider.name}'.")
            except ProviderError as exc:
                notes.append(f"Provider '{provider.name}' unavailable ({exc}); kept template RTL.")
        artifacts.update(sil_files)

    if spec.pcb is not None:
        artifacts.update(generate_pcb_artifacts(spec.pcb, spec.name, out_dir))

    if spec.pcb is not None and spec.enclosure is not None and spec.enclosure.enabled:
        artifacts.update(generate_enclosure_artifacts(spec.pcb, spec.enclosure, spec.name, out_dir))

    return artifacts, notes


def execute_design_loop(
    spec: HardwareSpec,
    out_dir: Path,
    max_iterations: int = 4,
    provider_name: str = "auto",
    provider: LLMProvider | None = None,
    liberty_path: str | None = None,
    strict: bool = False,
) -> DesignRunReport:
    """Execute full Generate -> Verify -> Auto-Repair loop and write sign-off reports."""
    started = time.monotonic()
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    active_provider = provider or select_provider(provider_name)
    co_issues = validate_co_design(spec)

    blocking_issues = [
        i for i in co_issues if i.severity == "error" or (strict and i.severity == "warning")
    ]
    if blocking_issues:
        note = "Co-design validation failed; artifact generation skipped."
        if strict and not any(i.severity == "error" for i in co_issues):
            note = "Strict mode: co-design warning(s) block sign-off."
        report = DesignRunReport(
            project_name=spec.name,
            passed=False,
            iterations=0,
            provider=active_provider.name,
            co_design_issues=co_issues,
            notes=[note],
            duration_s=time.monotonic() - started,
            generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        _write_reports(report, out_dir)
        return report

    artifacts, notes = _synthesize_with_provider(spec, out_dir, active_provider)
    results: list[VerificationResult] = []
    passed = False
    iterations = 0

    for iteration in range(1, max_iterations + 1):
        iterations = iteration
        results = run_verification_suite(spec, artifacts, liberty_path)
        failed = [r for r in results if r.tool_available and not r.passed]
        if not failed:
            if strict:
                warnings = [d for r in results for d in r.diagnostics if d.severity == "warning"]
                if warnings:
                    notes.append(f"Strict mode: {len(warnings)} warning(s) block sign-off.")
                    break
            passed = True
            break

        diagnostics: list[Diagnostic] = [d for r in failed for d in r.diagnostics]
        repaired = False

        rtl_diags = [d for d in diagnostics if d.stage in {"lint", "sim", "synth", "sta"}]
        if rtl_diags and "rtl" in artifacts:
            repaired = (
                repair_rtl_file(artifacts["rtl"], rtl_diags, spec, active_provider) or repaired
            )

        pcb_diags = [d for d in diagnostics if d.stage in {"erc", "drc"}]
        if pcb_diags and spec.pcb is not None and repair_pcb_spec(spec, pcb_diags):
            artifacts.update(generate_pcb_artifacts(spec.pcb, spec.name, out_dir))
            repaired = True

        if repaired:
            notes.append(
                f"Iteration {iteration}: repaired {len(failed)} failing check(s) and re-verified."
            )
        else:
            notes.append(f"Iteration {iteration}: no applicable automatic repair; stopping.")
            break

    if not passed and results:
        notes.append("Design did not reach a clean sign-off within the iteration budget.")

    report = DesignRunReport(
        project_name=spec.name,
        passed=passed,
        iterations=iterations,
        provider=active_provider.name,
        co_design_issues=co_issues,
        results=results,
        artifacts={k: str(v) for k, v in artifacts.items()},
        notes=notes,
        duration_s=time.monotonic() - started,
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    _write_reports(report, out_dir)
    return report


def _write_reports(report: DesignRunReport, out_dir: Path) -> None:
    (out_dir / "report.json").write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    (out_dir / "REPORT.md").write_text(report.to_markdown(), encoding="utf-8")
