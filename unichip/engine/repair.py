"""Structured diagnostic-to-patch autonomous repair engine."""

from __future__ import annotations

import math
import re
from pathlib import Path

from unichip.adapters.base import Diagnostic
from unichip.providers.base import LLMProvider, OfflineTemplateProvider, ProviderError
from unichip.spec.physics import ipc2221_width_mm
from unichip.spec.schema import HardwareSpec


def _extract_code_fence(text: str) -> str:
    match = re.search(r"```(?:systemverilog|verilog|sv)?\s*\n(.*?)```", text, re.DOTALL | re.I)
    return match.group(1).strip() + "\n" if match else text.strip() + "\n"


def _repair_rtl_deterministically(source: str, diagnostics: list[Diagnostic]) -> tuple[str, bool]:
    lines = source.splitlines()
    changed = False
    for diag in diagnostics:
        if diag.code == "RTL005" and diag.line is not None and 1 <= diag.line <= len(lines):
            fixed = re.sub(r"([A-Za-z0-9_\]\s])=([^=])", r"\1<=\2", lines[diag.line - 1], count=1)
            if fixed != lines[diag.line - 1]:
                lines[diag.line - 1] = fixed
                changed = True
        elif diag.code == "RTL004":
            begin_c = len(re.findall(r"\bbegin\b", "\n".join(lines)))
            end_c = len(re.findall(r"\bend\b", "\n".join(lines)))
            if begin_c > end_c:
                for idx in range(len(lines) - 1, -1, -1):
                    if "endmodule" in lines[idx]:
                        lines.insert(idx, "    end" * (begin_c - end_c))
                        changed = True
                        break
        elif diag.code == "RTL003" and "endmodule" not in "\n".join(lines):
            lines.append("endmodule")
            changed = True
    return "\n".join(lines) + "\n", changed


def repair_rtl_file(
    rtl_path: Path,
    diagnostics: list[Diagnostic],
    spec: HardwareSpec,
    provider: LLMProvider,
) -> bool:
    """Attempt deterministic or LLM-guided RTL repair from structured diagnostics."""
    if not rtl_path.exists() or not diagnostics:
        return False
    source = rtl_path.read_text(encoding="utf-8")

    repaired_source, changed = _repair_rtl_deterministically(source, diagnostics)
    if changed:
        rtl_path.write_text(repaired_source, encoding="utf-8")
        return True

    if isinstance(provider, OfflineTemplateProvider):
        return False

    diag_summary = "\n".join(
        f"- [{d.severity.upper()} {d.code}] line {d.line}: {d.message} ({d.suggestion})"
        for d in diagnostics
    )
    module_name = spec.silicon.module_name if spec.silicon else rtl_path.stem
    prompt = (
        f"Fix the following SystemVerilog module '{module_name}'.\n"
        f"Diagnostics:\n{diag_summary}\n\n"
        f"Current RTL:\n```systemverilog\n{source}\n```\n"
        "Return ONLY the complete corrected SystemVerilog file inside a ```systemverilog code block."
    )
    try:
        completion = provider.complete(
            "You are UniChip, an expert VLSI RTL verification engineer. "
            "Output valid synthesizable SystemVerilog only.",
            prompt,
        )
    except ProviderError:
        return False
    repaired = _extract_code_fence(completion)
    if repaired and repaired != source:
        rtl_path.write_text(repaired, encoding="utf-8")
        return True
    return False


def _clamp_to_board(spec: HardwareSpec) -> bool:
    """Pull any component violating the 0.5 mm board-edge rule back inside."""
    if spec.pcb is None:
        return False
    pcb = spec.pcb
    margin = 0.5
    changed = False
    for comp in pcb.components:
        half_w, half_h = comp.width_mm / 2.0, comp.height_mm / 2.0
        new_x = min(max(comp.x_mm, margin + half_w), pcb.board_width_mm - margin - half_w)
        new_y = min(max(comp.y_mm, margin + half_h), pcb.board_height_mm - margin - half_h)
        if (new_x, new_y) != (comp.x_mm, comp.y_mm):
            comp.x_mm, comp.y_mm = new_x, new_y
            changed = True
    return changed


def _separate_collisions(spec: HardwareSpec) -> bool:
    """Push colliding component pairs apart along the cheaper axis."""
    if spec.pcb is None:
        return False
    pcb = spec.pcb
    changed = False
    for _ in range(len(pcb.components) + 1):
        moved = False
        for i, a in enumerate(pcb.components):
            for b in pcb.components[i + 1 :]:
                dx, dy = abs(a.x_mm - b.x_mm), abs(a.y_mm - b.y_mm)
                req_x = (a.width_mm + b.width_mm) / 2.0 + pcb.min_clearance_mm
                req_y = (a.height_mm + b.height_mm) / 2.0 + pcb.min_clearance_mm
                if dx < req_x and dy < req_y:
                    shift_x = req_x - dx
                    shift_y = req_y - dy
                    if shift_x <= shift_y:
                        b.x_mm += shift_x if b.x_mm >= a.x_mm else -shift_x
                    else:
                        b.y_mm += shift_y if b.y_mm >= a.y_mm else -shift_y
                    moved = changed = True
        if not moved:
            break
    if changed:
        _clamp_to_board(spec)
    return changed


def _clear_mounting_holes(spec: HardwareSpec) -> bool:
    if spec.pcb is None:
        return False
    pcb = spec.pcb
    changed = False
    for hole in pcb.mounting_holes:
        for comp in pcb.components:
            min_dist = hole.drill_mm / 2.0 + max(comp.width_mm, comp.height_mm) / 2.0
            dx = comp.x_mm - hole.x_mm
            dy = comp.y_mm - hole.y_mm
            dist = (dx * dx + dy * dy) ** 0.5
            if dist < min_dist:
                if dist < 1e-6:
                    dx, dy, dist = 1.0, 0.0, 1.0
                push = min_dist - dist + 0.01
                comp.x_mm += dx / dist * push
                comp.y_mm += dy / dist * push
                changed = True
    if changed:
        _clamp_to_board(spec)
    return changed


def repair_pcb_spec(spec: HardwareSpec, diagnostics: list[Diagnostic]) -> bool:
    """Apply deterministic constraint repairs to a PcbSpec."""
    if spec.pcb is None or not diagnostics:
        return False
    pcb = spec.pcb
    codes = {d.code for d in diagnostics}
    changed = False

    if "DRC001" in codes:
        for net in pcb.nets:
            if net.trace_width_mm < pcb.min_trace_mm:
                net.trace_width_mm = pcb.min_trace_mm
                changed = True

    if "DRC005" in codes:
        for net in pcb.nets:
            if net.current_a > 0:
                required = max(
                    pcb.min_trace_mm,
                    ipc2221_width_mm(net.current_a, net.copper_oz, net.temp_rise_c),
                )
                if net.trace_width_mm < required:
                    # Round up: rounding down would leave the net marginally undersized.
                    net.trace_width_mm = math.ceil(required * 1000) / 1000
                    changed = True

    if "DRC002" in codes:
        changed = _clamp_to_board(spec) or changed

    if "DRC003" in codes:
        changed = _separate_collisions(spec) or changed

    if "DRC004" in codes:
        changed = _clear_mounting_holes(spec) or changed

    return changed
