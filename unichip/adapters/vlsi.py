"""VLSI / Silicon verification adapters (Verilator, Icarus Verilog, Yosys, OpenSTA) + RTL pre-flight."""

from __future__ import annotations

import re
from pathlib import Path

from unichip.adapters.base import Diagnostic, VerificationResult, find_tool, run_tool_command
from unichip.spec.schema import SiliconSpec

_VERILATOR_LINE_RE = re.compile(
    r"^%(Error|Warning)(?:-([A-Z0-9_]+))?:\s*([^:]+):(\d+)(?::\d+)?:\s*(.+)$"
)
_IVERILOG_LINE_RE = re.compile(r"^([^:]+):(\d+):\s*(error|warning|syntax error):\s*(.+)$", re.I)
_YOSYS_CELLS_RE = re.compile(r"Number of cells:\s+(\d+)")
_YOSYS_AREA_RE = re.compile(r"Chip area for module[^:]*:\s+([\d.]+)")
_OPENSTA_WNS_RE = re.compile(r"wns\s+(-?[\d.]+)", re.I)


def parse_verilator_output(output: str) -> list[Diagnostic]:
    """Parse Verilator lint stdout/stderr into structured Diagnostics."""
    diagnostics: list[Diagnostic] = []
    for line in output.splitlines():
        m = _VERILATOR_LINE_RE.match(line.strip())
        if m:
            sev, code, file_path, line_no, msg = m.groups()
            diagnostics.append(
                Diagnostic(
                    severity="error" if sev == "Error" else "warning",
                    stage="lint",
                    code=code or "VERILATOR",
                    file=file_path,
                    line=int(line_no),
                    message=msg.strip(),
                )
            )
    return diagnostics


def parse_iverilog_output(output: str) -> list[Diagnostic]:
    """Parse Icarus Verilog compiler/simulation output into Diagnostics."""
    diagnostics: list[Diagnostic] = []
    for line in output.splitlines():
        stripped = line.strip()
        m = _IVERILOG_LINE_RE.match(stripped)
        if m:
            file_path, line_no, sev, msg = m.groups()
            diagnostics.append(
                Diagnostic(
                    severity="warning" if "warning" in sev.lower() else "error",
                    stage="sim",
                    code="IVERILOG",
                    file=file_path,
                    line=int(line_no),
                    message=msg.strip(),
                )
            )
        elif "FAIL" in stripped or "ASSERTION" in stripped.upper() or "ERROR:" in stripped.upper():
            diagnostics.append(
                Diagnostic(
                    severity="error",
                    stage="sim",
                    code="SIM_FAIL",
                    message=stripped,
                )
            )
    return diagnostics


_ASSIGN_LHS_RE = re.compile(r"([A-Za-z_]\w*)\s*(?:<=|=(?!=))")
_NON_SIGNAL_WORDS = {
    "if",
    "else",
    "case",
    "casez",
    "casex",
    "endcase",
    "begin",
    "end",
    "for",
    "while",
    "repeat",
    "assign",
    "always",
    "always_ff",
    "always_comb",
    "always_latch",
    "localparam",
    "parameter",
    "return",
}


def _always_blocks(code_lines: list[str]) -> list[tuple[int, int]]:
    """Return (start_line, end_line) index pairs for each always block."""
    blocks: list[tuple[int, int]] = []
    index = 0
    while index < len(code_lines):
        if re.search(r"\balways(?:_ff|_comb|_latch)?\b", code_lines[index]):
            start = index
            depth = 0
            seen_begin = False
            cursor = index
            while cursor < len(code_lines):
                depth += len(re.findall(r"\bbegin\b", code_lines[cursor]))
                depth -= len(re.findall(r"\bend\b", code_lines[cursor]))
                if re.search(r"\bbegin\b", code_lines[cursor]):
                    seen_begin = True
                if seen_begin and depth <= 0:
                    break
                if not seen_begin and ";" in code_lines[cursor]:
                    break
                cursor += 1
            blocks.append((start, min(cursor, len(code_lines) - 1)))
            index = cursor + 1
        else:
            index += 1
    return blocks


def _block_assignments(block_lines: list[str]) -> set[str]:
    """Signals assigned inside one always block (conservative, statement-anchored)."""
    assigned: set[str] = set()
    for line in block_lines:
        code = re.sub(r"//.*$", "", line)
        if re.search(r"\b(?:for|while|repeat)\b", code):
            continue
        for match in _ASSIGN_LHS_RE.finditer(code):
            name = match.group(1)
            if name not in _NON_SIGNAL_WORDS:
                assigned.add(name)
    return assigned


def _declared_outputs(joined: str) -> set[str]:
    """Output port names from ANSI or non-ANSI declarations."""
    names: set[str] = set()
    for match in re.finditer(r"\boutput\b", joined):
        tail = joined[match.end() :]
        stop = re.search(r"[;)]|\b(?:input|output|inout)\b", tail)
        decl = tail[: stop.start()] if stop else tail
        decl = re.sub(r"\b(?:logic|wire|reg|signed|unsigned|var)\b", " ", decl)
        decl = re.sub(r"\[[^\]]*\]", " ", decl)
        for part in decl.split(","):
            token = part.strip().split()[-1] if part.strip() else ""
            if re.fullmatch(r"[A-Za-z_]\w*", token):
                names.add(token)
    return names


class RtlStaticAnalyzer:
    """Pure-Python deterministic RTL pre-flight checker against SiliconSpec."""

    def verify(self, rtl_path: Path, spec: SiliconSpec | None = None) -> VerificationResult:
        if not rtl_path.exists():
            return VerificationResult(
                tool_name="rtl_static_analyzer",
                stage="lint",
                mode="static_preflight",
                passed=False,
                return_code=1,
                diagnostics=[
                    Diagnostic(
                        severity="error",
                        stage="lint",
                        code="RTL001",
                        file=str(rtl_path),
                        message=f"RTL file not found: {rtl_path}",
                    )
                ],
            )

        source = rtl_path.read_text(encoding="utf-8")
        lines = source.splitlines()
        diagnostics: list[Diagnostic] = []

        # Strip single-line comments for structural checks
        code_lines = [re.sub(r"//.*$", "", ln) for ln in lines]
        joined = "\n".join(code_lines)

        module_matches = re.findall(r"\bmodule\s+([A-Za-z_][A-Za-z0-9_$]*)", joined)
        endmodule_count = len(re.findall(r"\bendmodule\b", joined))
        if not module_matches:
            diagnostics.append(
                Diagnostic(
                    severity="error",
                    stage="lint",
                    code="RTL002",
                    file=str(rtl_path),
                    line=1,
                    message="No Verilog/SystemVerilog module declaration found.",
                )
            )
        elif len(module_matches) != endmodule_count:
            diagnostics.append(
                Diagnostic(
                    severity="error",
                    stage="lint",
                    code="RTL003",
                    file=str(rtl_path),
                    message=f"Unbalanced module/endmodule count ({len(module_matches)} vs {endmodule_count}).",
                )
            )

        begin_count = len(re.findall(r"\bbegin\b", joined))
        end_count = len(re.findall(r"\bend\b", joined))
        if begin_count != end_count:
            diagnostics.append(
                Diagnostic(
                    severity="error",
                    stage="lint",
                    code="RTL004",
                    file=str(rtl_path),
                    message=f"Unbalanced begin/end blocks ({begin_count} begin vs {end_count} end).",
                    suggestion="Ensure every begin has a matching end.",
                )
            )

        # Check clocked always blocks for blocking assignments (=) instead of <=
        in_clocked = False
        block_depth = 0
        for idx, line in enumerate(code_lines, start=1):
            if re.search(r"\balways(?:_ff)?\s*@\s*\(\s*(?:posedge|negedge)", line):
                in_clocked = True
                block_depth = 0
            if in_clocked:
                block_depth += len(re.findall(r"\bbegin\b", line))
                block_depth -= len(re.findall(r"\bend\b", line))
                # Ignore <=, ==, !=, >=, localparam/for init
                if (
                    "=" in line
                    and not re.search(r"(<=|==|!=|>=|\bfor\b|\binteger\b|\bint\b)", line)
                    and re.search(r"[A-Za-z0-9_\]]\s*=\s*[^=]", line)
                ):
                    diagnostics.append(
                        Diagnostic(
                            severity="error",
                            stage="lint",
                            code="RTL005",
                            file=str(rtl_path),
                            line=idx,
                            message="Blocking assignment '=' inside clocked sequential always block.",
                            suggestion="Use non-blocking assignment '<=' in sequential clocked logic.",
                        )
                    )
                if block_depth <= 0 and re.search(r"\bend\b", line):
                    in_clocked = False

        # Verify SiliconSpec port presence and module name match
        if spec is not None:
            if spec.module_name not in module_matches:
                diagnostics.append(
                    Diagnostic(
                        severity="error",
                        stage="lint",
                        code="RTL006",
                        file=str(rtl_path),
                        message=f"Expected module '{spec.module_name}', found {module_matches}.",
                        suggestion=f"Rename module to '{spec.module_name}'.",
                    )
                )
            required_ports = [spec.clock_port, spec.reset_port] + [p.name for p in spec.ports]
            for port_name in required_ports:
                if not re.search(rf"\b{re.escape(port_name)}\b", joined):
                    diagnostics.append(
                        Diagnostic(
                            severity="error",
                            stage="lint",
                            code="RTL007",
                            file=str(rtl_path),
                            message=f"Spec port '{port_name}' missing from RTL module.",
                            suggestion=f"Add port '{port_name}' to module '{spec.module_name}'.",
                        )
                    )

        # Structural checks: multi-driver, latch-prone case, undriven outputs
        blocks = _always_blocks(code_lines)
        drivers: dict[str, list[int]] = {}
        for start, end in blocks:
            for signal in _block_assignments(code_lines[start : end + 1]):
                drivers.setdefault(signal, []).append(start + 1)
        for signal, driver_lines in drivers.items():
            if len(driver_lines) > 1:
                diagnostics.append(
                    Diagnostic(
                        severity="error",
                        stage="lint",
                        code="RTL008",
                        file=str(rtl_path),
                        line=driver_lines[1],
                        message=f"Signal '{signal}' is driven from {len(driver_lines)} always blocks (lines {driver_lines}).",
                        suggestion="Drive each signal from exactly one always block; merge the logic.",
                    )
                )

        for start, end in blocks:
            header = code_lines[start]
            if not re.search(r"\balways_comb\b|\balways\s*@\s*\*", header):
                continue
            block_text = "\n".join(code_lines[start : end + 1])
            if "endcase" in block_text and not re.search(r"\bdefault\b\s*:", block_text):
                diagnostics.append(
                    Diagnostic(
                        severity="warning",
                        stage="lint",
                        code="RTL009",
                        file=str(rtl_path),
                        line=start + 1,
                        message="Combinational 'case' has no 'default' branch; an uncovered value infers a latch.",
                        suggestion="Add a 'default' assignment to every combinational case statement.",
                    )
                )

        for output_name in sorted(_declared_outputs(joined)):
            driven = re.search(rf"\b{re.escape(output_name)}\s*(?:<=|=(?!=))", joined) or re.search(
                rf"\bassign\s+{re.escape(output_name)}\b", joined
            )
            if not driven:
                decl_line = next(
                    (
                        idx
                        for idx, line in enumerate(code_lines, 1)
                        if re.search(rf"\boutput\b[^;]*\b{re.escape(output_name)}\b", line)
                    ),
                    None,
                )
                diagnostics.append(
                    Diagnostic(
                        severity="error",
                        stage="lint",
                        code="RTL010",
                        file=str(rtl_path),
                        line=decl_line,
                        message=f"Output port '{output_name}' is declared but never driven.",
                        suggestion=f"Assign '{output_name}' in an always block or with a continuous assign.",
                    )
                )

        passed = not any(d.severity == "error" for d in diagnostics)
        return VerificationResult(
            tool_name="rtl_static_analyzer",
            stage="lint",
            mode="static_preflight",
            passed=passed,
            return_code=0 if passed else 1,
            diagnostics=diagnostics,
            metrics={
                "lines": len(lines),
                "modules": len(module_matches),
                "always_blocks": len(blocks),
            },
        )


class VerilatorAdapter:
    """Adapter for `verilator --lint-only -Wall`."""

    def verify(self, rtl_path: Path) -> VerificationResult:
        rtl_path = rtl_path.resolve()
        exe = find_tool("verilator")
        if exe is None:
            return VerificationResult(
                tool_name="verilator",
                stage="lint",
                mode="eda_binary",
                passed=True,
                tool_available=False,
                raw_log="verilator not installed on PATH; skipped.",
            )
        rc, out = run_tool_command(
            [exe, "--lint-only", "-Wall", "-Wno-fatal", str(rtl_path)], cwd=rtl_path.parent
        )
        diags = parse_verilator_output(out)
        if rc != 0 and not any(d.severity == "error" for d in diags):
            diags.append(
                Diagnostic(
                    severity="error",
                    stage="lint",
                    code="VERILATOR_EXIT",
                    file=str(rtl_path),
                    message=f"Verilator exited with code {rc}",
                )
            )
        return VerificationResult(
            tool_name="verilator",
            stage="lint",
            mode="eda_binary",
            passed=(rc == 0),
            tool_available=True,
            return_code=rc,
            diagnostics=diags,
            raw_log=out,
        )


class IcarusVerilogAdapter:
    """Adapter for `iverilog` + `vvp` simulation."""

    def verify(self, rtl_path: Path, tb_path: Path) -> VerificationResult:
        rtl_path, tb_path = rtl_path.resolve(), tb_path.resolve()
        iverilog = find_tool("iverilog")
        vvp = find_tool("vvp")
        if iverilog is None or vvp is None:
            return VerificationResult(
                tool_name="iverilog",
                stage="sim",
                mode="eda_binary",
                passed=True,
                tool_available=False,
                raw_log="iverilog/vvp not installed on PATH; skipped.",
            )
        sim_bin = rtl_path.parent / f"{rtl_path.stem}.vvp"
        rc_cmp, out_cmp = run_tool_command(
            [iverilog, "-g2012", "-o", str(sim_bin), str(rtl_path), str(tb_path)],
            cwd=rtl_path.parent,
        )
        diags = parse_iverilog_output(out_cmp)
        if rc_cmp != 0:
            return VerificationResult(
                tool_name="iverilog",
                stage="sim",
                mode="eda_binary",
                passed=False,
                tool_available=True,
                return_code=rc_cmp,
                diagnostics=diags,
                raw_log=out_cmp,
            )
        rc_run, out_run = run_tool_command([vvp, str(sim_bin)], cwd=rtl_path.parent)
        diags.extend(parse_iverilog_output(out_run))
        passed = rc_run == 0 and not any(d.severity == "error" for d in diags)
        return VerificationResult(
            tool_name="iverilog",
            stage="sim",
            mode="eda_binary",
            passed=passed,
            tool_available=True,
            return_code=rc_run,
            diagnostics=diags,
            raw_log=out_cmp + "\n" + out_run,
        )


class YosysAdapter:
    """Adapter for `yosys` synthesis and cell/area metrics extraction."""

    def verify(
        self, rtl_path: Path, top_module: str, write_netlist: Path | None = None
    ) -> VerificationResult:
        rtl_path = rtl_path.resolve()
        if write_netlist is not None:
            write_netlist = write_netlist.resolve()
        exe = find_tool("yosys")
        if exe is None:
            return VerificationResult(
                tool_name="yosys",
                stage="synth",
                mode="eda_binary",
                passed=True,
                tool_available=False,
                raw_log="yosys not installed on PATH; skipped.",
            )
        script = f"read_verilog -sv {rtl_path.name}; synth -top {top_module}; stat"
        if write_netlist is not None:
            script += f"; write_verilog -noattr {write_netlist.name}"
        rc, out = run_tool_command([exe, "-p", script], cwd=rtl_path.parent, timeout_s=180)
        metrics: dict[str, float | int] = {}
        if m_cells := _YOSYS_CELLS_RE.search(out):
            metrics["cell_count"] = int(m_cells.group(1))
        if m_area := _YOSYS_AREA_RE.search(out):
            metrics["chip_area"] = float(m_area.group(1))
        diags: list[Diagnostic] = []
        if rc != 0:
            diags.append(
                Diagnostic(
                    severity="error",
                    stage="synth",
                    code="YOSYS_FAIL",
                    file=str(rtl_path),
                    message=out.splitlines()[-1] if out.splitlines() else "Yosys synthesis failed",
                )
            )
        return VerificationResult(
            tool_name="yosys",
            stage="synth",
            mode="eda_binary",
            passed=(rc == 0),
            tool_available=True,
            return_code=rc,
            diagnostics=diags,
            metrics=metrics,
            raw_log=out,
        )


class OpenSTAAdapter:
    """Adapter for OpenSTA static timing analysis."""

    def verify(self, sdc_path: Path, tcl_path: Path) -> VerificationResult:
        sdc_path, tcl_path = sdc_path.resolve(), tcl_path.resolve()
        exe = find_tool("sta")
        if exe is None:
            return VerificationResult(
                tool_name="opensta",
                stage="sta",
                mode="eda_binary",
                passed=True,
                tool_available=False,
                raw_log="opensta ('sta') not installed on PATH; skipped.",
            )
        rc, out = run_tool_command([exe, "-exit", str(tcl_path)], cwd=sdc_path.parent)
        metrics: dict[str, float] = {}
        diags: list[Diagnostic] = []
        if m_wns := _OPENSTA_WNS_RE.search(out):
            wns = float(m_wns.group(1))
            metrics["wns_ns"] = wns
            if wns < 0:
                diags.append(
                    Diagnostic(
                        severity="error",
                        stage="sta",
                        code="STA_WNS",
                        message=f"Timing violation: WNS = {wns} ns",
                        suggestion="Pipeline combinational path or relax target clock frequency.",
                    )
                )
        passed = rc == 0 and not any(d.severity == "error" for d in diags)
        return VerificationResult(
            tool_name="opensta",
            stage="sta",
            mode="eda_binary",
            passed=passed,
            tool_available=True,
            return_code=rc,
            diagnostics=diags,
            metrics=metrics,
            raw_log=out,
        )
