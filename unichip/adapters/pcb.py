"""PCB verification adapters: KiCad CLI wrapper + pure-Python ERC/DRC pre-flight."""

from __future__ import annotations

import math
from pathlib import Path

from unichip.adapters.base import Diagnostic, VerificationResult, find_tool, run_tool_command
from unichip.spec.physics import ipc2221_width_mm
from unichip.spec.schema import PcbSpec


class PcbNetlistVerifier:
    """Deterministic ERC & layout DRC pre-flight checker against PcbSpec."""

    def verify(self, pcb: PcbSpec) -> VerificationResult:
        diagnostics: list[Diagnostic] = []

        # 1. Check all net nodes reference valid component.pin
        comp_by_ref = {c.ref: c for c in pcb.components}
        seen_refs: set[str] = set()
        for comp in pcb.components:
            if comp.ref in seen_refs:
                diagnostics.append(
                    Diagnostic(
                        severity="error",
                        stage="erc",
                        code="ERC006",
                        message=f"Duplicate component reference designator '{comp.ref}'.",
                        suggestion="Every component must have a unique reference.",
                    )
                )
            seen_refs.add(comp.ref)

        required_widths: list[float] = []
        for net in pcb.nets:
            if len(net.nodes) < 2:
                diagnostics.append(
                    Diagnostic(
                        severity="error",
                        stage="erc",
                        code="ERC001",
                        message=f"Floating / single-node net '{net.name}' has {len(net.nodes)} connection(s).",
                        suggestion="Connect at least 2 component pins to every active net.",
                    )
                )
            if net.trace_width_mm < pcb.min_trace_mm:
                diagnostics.append(
                    Diagnostic(
                        severity="error",
                        stage="drc",
                        code="DRC001",
                        message=f"Net '{net.name}' trace width ({net.trace_width_mm}mm) is below board minimum ({pcb.min_trace_mm}mm).",
                        suggestion=f"Increase trace_width_mm on '{net.name}' to >= {pcb.min_trace_mm}mm.",
                    )
                )
            if net.current_a > 0:
                required = max(
                    pcb.min_trace_mm,
                    ipc2221_width_mm(net.current_a, net.copper_oz, net.temp_rise_c),
                )
                required_widths.append(required)
                if net.trace_width_mm + 1e-9 < required:
                    diagnostics.append(
                        Diagnostic(
                            severity="error",
                            stage="drc",
                            code="DRC005",
                            message=(
                                f"Net '{net.name}' carries {net.current_a}A but is {net.trace_width_mm:.2f}mm wide; "
                                f"IPC-2221 requires {required:.2f}mm at {net.temp_rise_c:.0f}C rise on {net.copper_oz}oz copper."
                            ),
                            suggestion=f"Increase trace_width_mm on '{net.name}' to at least {required:.2f}mm.",
                        )
                    )
            for node in net.nodes:
                if "." not in node:
                    diagnostics.append(
                        Diagnostic(
                            severity="error",
                            stage="erc",
                            code="ERC002",
                            message=f"Malformed node '{node}' in net '{net.name}' (expected REF.PIN).",
                        )
                    )
                    continue
                ref, pin = node.split(".", 1)
                if ref not in comp_by_ref:
                    diagnostics.append(
                        Diagnostic(
                            severity="error",
                            stage="erc",
                            code="ERC003",
                            message=f"Net '{net.name}' references unknown component '{ref}'.",
                        )
                    )
                elif pin not in comp_by_ref[ref].pins:
                    diagnostics.append(
                        Diagnostic(
                            severity="error",
                            stage="erc",
                            code="ERC004",
                            message=f"Component '{ref}' does not declare pin '{pin}' (referenced by net '{net.name}').",
                        )
                    )

        # 2. Check IC decoupling & component placement bounds / courtyard overlap
        for comp in pcb.components:
            if comp.is_ic and not comp.has_decoupling:
                diagnostics.append(
                    Diagnostic(
                        severity="warning",
                        stage="erc",
                        code="ERC005",
                        message=f"IC '{comp.ref}' has no local decoupling capacitor marked.",
                        suggestion="Place a 100nF ceramic capacitor near VCC/GND pins.",
                    )
                )
            half_w = comp.width_mm / 2.0
            half_h = comp.height_mm / 2.0
            if (
                comp.x_mm - half_w < 0.5
                or comp.y_mm - half_h < 0.5
                or comp.x_mm + half_w > pcb.board_width_mm - 0.5
                or comp.y_mm + half_h > pcb.board_height_mm - 0.5
            ):
                diagnostics.append(
                    Diagnostic(
                        severity="error",
                        stage="drc",
                        code="DRC002",
                        message=f"Component '{comp.ref}' courtyard at ({comp.x_mm}, {comp.y_mm}) violates 0.5mm board edge clearance.",
                        suggestion="Move component inward from the Edge.Cuts outline.",
                    )
                )

        for i in range(len(pcb.components)):
            for j in range(i + 1, len(pcb.components)):
                a = pcb.components[i]
                b = pcb.components[j]
                dx = abs(a.x_mm - b.x_mm)
                dy = abs(a.y_mm - b.y_mm)
                req_x = (a.width_mm + b.width_mm) / 2.0 + pcb.min_clearance_mm
                req_y = (a.height_mm + b.height_mm) / 2.0 + pcb.min_clearance_mm
                if dx < req_x and dy < req_y:
                    diagnostics.append(
                        Diagnostic(
                            severity="error",
                            stage="drc",
                            code="DRC003",
                            message=f"Courtyard collision between '{a.ref}' and '{b.ref}'.",
                            suggestion=f"Separate '{a.ref}' and '{b.ref}' by at least {pcb.min_clearance_mm}mm.",
                        )
                    )

        # 3. Check mounting holes against component courtyards
        for hole in pcb.mounting_holes:
            for comp in pcb.components:
                dist = math.hypot(comp.x_mm - hole.x_mm, comp.y_mm - hole.y_mm)
                min_dist = hole.drill_mm / 2.0 + max(comp.width_mm, comp.height_mm) / 2.0
                if dist < min_dist:
                    diagnostics.append(
                        Diagnostic(
                            severity="error",
                            stage="drc",
                            code="DRC004",
                            message=f"Component '{comp.ref}' overlaps mounting hole at ({hole.x_mm}, {hole.y_mm}).",
                        )
                    )

        # 4. Drill-to-drill clearance between mounting holes
        for i in range(len(pcb.mounting_holes)):
            for j in range(i + 1, len(pcb.mounting_holes)):
                a, b = pcb.mounting_holes[i], pcb.mounting_holes[j]
                gap = math.hypot(a.x_mm - b.x_mm, a.y_mm - b.y_mm) - (a.drill_mm + b.drill_mm) / 2.0
                if gap < 0.5:
                    diagnostics.append(
                        Diagnostic(
                            severity="error",
                            stage="drc",
                            code="DRC006",
                            message=(
                                f"Mounting holes at ({a.x_mm}, {a.y_mm}) and ({b.x_mm}, {b.y_mm}) "
                                f"leave only {gap:.2f}mm of web (0.5mm minimum)."
                            ),
                            suggestion="Separate the mounting holes or reduce the drill diameter.",
                        )
                    )

        passed = not any(d.severity == "error" for d in diagnostics)
        return VerificationResult(
            tool_name="pcb_netlist_verifier",
            stage="drc",
            mode="static_preflight",
            passed=passed,
            return_code=0 if passed else 1,
            diagnostics=diagnostics,
            metrics={
                "components": len(pcb.components),
                "nets": len(pcb.nets),
                "board_area_mm2": round(pcb.board_width_mm * pcb.board_height_mm, 2),
                "max_required_trace_mm": round(max(required_widths, default=0.0), 3),
            },
        )


class KiCadCliAdapter:
    """Adapter for `kicad-cli` ERC and DRC checks when KiCad >= 7 is installed."""

    def verify_pcb(self, kicad_pcb_path: Path) -> VerificationResult:
        kicad_pcb_path = kicad_pcb_path.resolve()
        exe = find_tool("kicad-cli")
        if exe is None:
            return VerificationResult(
                tool_name="kicad-cli",
                stage="drc",
                mode="eda_binary",
                passed=True,
                tool_available=False,
                raw_log="kicad-cli not installed on PATH; skipped.",
            )
        report_path = kicad_pcb_path.with_suffix(".drc.json")
        rc, out = run_tool_command(
            [
                exe,
                "pcb",
                "drc",
                "--format",
                "json",
                "--exit-code-violations",
                "-o",
                str(report_path),
                str(kicad_pcb_path),
            ],
            cwd=kicad_pcb_path.parent,
        )
        diags: list[Diagnostic] = []
        if rc != 0:
            diags.append(
                Diagnostic(
                    severity="error",
                    stage="drc",
                    code="KICAD_DRC",
                    file=str(kicad_pcb_path),
                    message=f"KiCad DRC reported violations (see {report_path.name}).",
                )
            )
        return VerificationResult(
            tool_name="kicad-cli",
            stage="drc",
            mode="eda_binary",
            passed=(rc == 0),
            tool_available=True,
            return_code=rc,
            diagnostics=diags,
            raw_log=out,
        )
