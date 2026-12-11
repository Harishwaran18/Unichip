"""Adapter tests: RTL linting, PCB ERC/DRC, SPICE, and STL verification."""

from __future__ import annotations

import shutil

import pytest

from unichip.adapters.cad3d import verify_stl_watertight
from unichip.adapters.ngspice import SpiceStaticChecker
from unichip.adapters.pcb import PcbNetlistVerifier
from unichip.adapters.vlsi import (
    IcarusVerilogAdapter,
    RtlStaticAnalyzer,
    VerilatorAdapter,
    YosysAdapter,
    parse_iverilog_output,
    parse_verilator_output,
)
from unichip.generators.silicon import generate_silicon_artifacts
from unichip.spec.schema import (
    MountingHole,
    PcbComponent,
    PcbNet,
    PcbSpec,
    PortSpec,
    SiliconSpec,
)


def test_rtl_static_flags_blocking_assignment(tmp_path):
    rtl = tmp_path / "bad.sv"
    rtl.write_text(
        "module bad(input logic clk, output logic q);\n"
        "  always_ff @(posedge clk) begin\n"
        "    q = 1'b1;\n"
        "  end\n"
        "endmodule\n",
        encoding="utf-8",
    )
    result = RtlStaticAnalyzer().verify(rtl)
    assert not result.passed
    assert "RTL005" in {d.code for d in result.diagnostics}
    assert result.diagnostics[0].line == 3


def test_rtl_static_flags_missing_endmodule(tmp_path):
    rtl = tmp_path / "trunc.sv"
    rtl.write_text("module trunc(input logic clk);\n", encoding="utf-8")
    result = RtlStaticAnalyzer().verify(rtl)
    assert not result.passed
    assert "RTL003" in {d.code for d in result.diagnostics}


def test_rtl_static_checks_spec_ports(tmp_path):
    rtl = tmp_path / "m.sv"
    rtl.write_text("module m(input logic clk, output logic q);\nendmodule\n", encoding="utf-8")
    spec = SiliconSpec(module_name="m", ports=[PortSpec("missing_out", "output")])
    result = RtlStaticAnalyzer().verify(rtl, spec)
    codes = {d.code for d in result.diagnostics}
    assert "RTL007" in codes


def test_missing_rtl_file_reports_error(tmp_path):
    result = RtlStaticAnalyzer().verify(tmp_path / "absent.sv")
    assert not result.passed
    assert result.diagnostics[0].code == "RTL001"


def test_parse_verilator_output():
    output = (
        "%Error: bad.sv:12:5: syntax error near 'end'\n"
        "%Warning-WIDTH: bad.sv:20:3: Operator expects 8 bits\n"
        "some unrelated log line\n"
    )
    diags = parse_verilator_output(output)
    assert [(d.severity, d.code, d.line) for d in diags] == [
        ("error", "VERILATOR", 12),
        ("warning", "WIDTH", 20),
    ]


def test_parse_iverilog_output():
    output = "tb.sv:9: error: Unable to bind wire\nFAIL: expected 42\nPASS: all good\n"
    diags = parse_iverilog_output(output)
    assert diags[0].severity == "error" and diags[0].line == 9
    assert any(d.code == "SIM_FAIL" for d in diags)
    assert len(diags) == 2


def _broken_pcb() -> PcbSpec:
    return PcbSpec(
        board_width_mm=20,
        board_height_mm=20,
        min_trace_mm=0.2,
        min_clearance_mm=0.5,
        mounting_holes=[MountingHole(5, 5, 3.2)],
        components=[
            PcbComponent(
                ref="U1",
                value="IC",
                footprint="QFN",
                x_mm=1,
                y_mm=1,
                width_mm=6,
                height_mm=6,
                pins=["1", "2"],
                is_ic=True,
                has_decoupling=False,
            ),
            PcbComponent("R1", "1k", "0603", 10, 10, width_mm=2, height_mm=1.2),
            PcbComponent("R2", "1k", "0603", 10.5, 10, width_mm=2, height_mm=1.2),
            PcbComponent("D1", "LED", "0805", 5, 5, width_mm=2, height_mm=1.6),
        ],
        nets=[
            PcbNet("N1", ["U1.1"], trace_width_mm=0.1),
            PcbNet("N2", ["U1.2", "X9.1"]),
            PcbNet("N3", ["R1.1", "R1.9"]),
            PcbNet("N4", ["R2.1", "bad"]),
        ],
    )


def test_pcb_verifier_detects_every_rule():
    result = PcbNetlistVerifier().verify(_broken_pcb())
    codes = {d.code for d in result.diagnostics}
    assert not result.passed
    assert {"ERC001", "ERC002", "ERC003", "ERC004", "ERC005"} <= codes
    assert {"DRC001", "DRC002", "DRC003", "DRC004"} <= codes
    assert result.metrics["components"] == 4


def test_pcb_verifier_accepts_clean_board(examples_dir):
    from unichip.spec.schema import load_spec

    spec = load_spec(examples_dir / "pwm_led.yaml")
    result = PcbNetlistVerifier().verify(spec.pcb)
    assert result.passed, [d.message for d in result.diagnostics]


def test_spice_checker_flags_structural_errors(tmp_path):
    netlist = tmp_path / "bad.cir"
    netlist.write_text("R1 in out 1k\n", encoding="utf-8")
    result = SpiceStaticChecker().verify(netlist)
    codes = {d.code for d in result.diagnostics}
    assert not result.passed
    assert {"SPICE002", "SPICE003"} <= codes


def test_spice_checker_accepts_valid_netlist(tmp_path):
    netlist = tmp_path / "ok.cir"
    netlist.write_text("R1 in 0 1k\nV1 in 0 3.3\n.end\n", encoding="utf-8")
    result = SpiceStaticChecker().verify(netlist)
    assert result.passed


def test_stl_open_mesh_is_rejected(tmp_path):
    stl = tmp_path / "open.stl"
    stl.write_text(
        "solid open\n"
        "  facet normal 0 0 1\n"
        "    outer loop\n"
        "      vertex 0 0 0\n"
        "      vertex 1 0 0\n"
        "      vertex 0 1 0\n"
        "    endloop\n"
        "  endfacet\n"
        "endsolid open\n",
        encoding="utf-8",
    )
    ok, metrics, _ = verify_stl_watertight(stl)
    assert not ok
    assert metrics["triangles"] == 1


def test_missing_stl_is_rejected(tmp_path):
    ok, _, message = verify_stl_watertight(tmp_path / "nope.stl")
    assert not ok and "not found" in message


_EDA_TOOLS = ("verilator", "iverilog", "vvp", "yosys")


@pytest.mark.skipif(
    not all(shutil.which(tool) for tool in _EDA_TOOLS),
    reason="real EDA toolchain not installed",
)
def test_generated_rtl_passes_real_eda_toolchain(tmp_path):
    spec = SiliconSpec(
        module_name="spi_master_dut",
        template="spi_master",
        ports=[
            PortSpec("spi_start", "input"),
            PortSpec("spi_data", "input", width=8),
            PortSpec("spi_miso", "input"),
            PortSpec("spi_sck", "output"),
            PortSpec("spi_mosi", "output"),
            PortSpec("spi_cs_n", "output"),
            PortSpec("spi_done", "output"),
        ],
    )
    files = generate_silicon_artifacts(spec, tmp_path)

    lint = VerilatorAdapter().verify(files["rtl"])
    assert lint.passed, [d.message for d in lint.diagnostics]

    sim = IcarusVerilogAdapter().verify(files["rtl"], files["testbench"])
    assert sim.passed, [d.message for d in sim.diagnostics]

    netlist = tmp_path / "silicon" / "spi_master_dut_synth.v"
    synth = YosysAdapter().verify(files["rtl"], spec.module_name, write_netlist=netlist)
    assert synth.passed
    assert synth.metrics.get("cell_count", 0) > 0
    assert netlist.exists()
