"""Adapter tests: RTL linting, PCB ERC/DRC, SPICE, and STL verification."""

from __future__ import annotations

import shutil

import pytest

from unichip.adapters.cad3d import Cad3DVerifier, verify_stl_watertight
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
from unichip.generators.cad3d import generate_enclosure_artifacts
from unichip.generators.silicon import generate_silicon_artifacts
from unichip.spec.schema import (
    MountingHole,
    PcbComponent,
    PcbNet,
    PcbSpec,
    PortSpec,
    SiliconSpec,
    load_spec,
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


def test_rtl_static_flags_multiple_drivers(tmp_path):
    rtl = tmp_path / "multi.sv"
    rtl.write_text(
        "module multi(input logic clk, input logic a, output logic q);\n"
        "  always_ff @(posedge clk) q <= a;\n"
        "  always_ff @(posedge clk) q <= ~a;\n"
        "endmodule\n",
        encoding="utf-8",
    )
    result = RtlStaticAnalyzer().verify(rtl)
    assert not result.passed
    assert "RTL008" in {d.code for d in result.diagnostics}


def test_rtl_static_warns_on_case_without_default(tmp_path):
    rtl = tmp_path / "latchy.sv"
    rtl.write_text(
        "module latchy(input logic [1:0] sel, output logic q);\n"
        "  always_comb begin\n"
        "    case (sel)\n"
        "      2'd0: q = 1'b0;\n"
        "      2'd1: q = 1'b1;\n"
        "    endcase\n"
        "  end\n"
        "endmodule\n",
        encoding="utf-8",
    )
    result = RtlStaticAnalyzer().verify(rtl)
    assert result.passed  # a warning must not block sign-off
    warnings = [d for d in result.diagnostics if d.severity == "warning"]
    assert [d.code for d in warnings] == ["RTL009"]


def test_rtl_static_flags_undriven_output(tmp_path):
    rtl = tmp_path / "undriven.sv"
    rtl.write_text(
        "module undriven(input logic a, output logic q);\n  logic unused;\nendmodule\n",
        encoding="utf-8",
    )
    result = RtlStaticAnalyzer().verify(rtl)
    assert not result.passed
    assert "RTL010" in {d.code for d in result.diagnostics}


def test_pcb_ipc_current_capacity(tmp_path):
    pcb = PcbSpec(
        board_width_mm=40,
        board_height_mm=30,
        components=[PcbComponent("U1", "IC", "QFN", 15, 15, width_mm=4, height_mm=4)],
        nets=[
            PcbNet(
                "PWR",
                ["U1.1", "U1.2"],
                is_power=True,
                trace_width_mm=0.25,
                current_a=2.0,
            )
        ],
    )
    result = PcbNetlistVerifier().verify(pcb)
    assert not result.passed
    diag = next(d for d in result.diagnostics if d.code == "DRC005")
    assert "IPC-2221" in diag.message
    assert result.metrics["max_required_trace_mm"] == pytest.approx(0.781, abs=0.01)


def test_pcb_duplicate_reference_and_hole_spacing():
    pcb = PcbSpec(
        board_width_mm=40,
        board_height_mm=30,
        components=[
            PcbComponent("U1", "IC", "QFN", 15, 15, width_mm=4, height_mm=4, pins=["1", "2"]),
            PcbComponent("U1", "IC", "QFN", 25, 15, width_mm=4, height_mm=4, pins=["1", "2"]),
        ],
        nets=[PcbNet("N1", ["U1.1", "U1.2"], trace_width_mm=0.25)],
        mounting_holes=[
            MountingHole(2, 2, 3.2),
            MountingHole(5.2, 2, 3.2),
        ],
    )
    codes = {d.code for d in PcbNetlistVerifier().verify(pcb).diagnostics}
    assert "ERC006" in codes
    assert "DRC006" in codes


def test_generated_enclosure_volume_matches_analytic(tmp_path, examples_dir):
    spec = load_spec(examples_dir / "pwm_led.yaml")
    artifacts = generate_enclosure_artifacts(spec.pcb, spec.enclosure, spec.name, tmp_path)
    ok, metrics, msg = verify_stl_watertight(artifacts["stl"])
    assert ok, msg
    assert metrics["volume_mm3"] == pytest.approx(7056.0, rel=0.01)

    result = Cad3DVerifier().verify(artifacts["stl"], spec.pcb, spec.enclosure)
    assert result.passed, [d.message for d in result.diagnostics]
    assert result.metrics["volume_error_pct"] < 2.0


def _write_cube_stl(path, size: float) -> None:
    v = [
        (0, 0, 0),
        (size, 0, 0),
        (size, size, 0),
        (0, size, 0),
        (0, 0, size),
        (size, 0, size),
        (size, size, size),
        (0, size, size),
    ]
    faces = [
        (0, 2, 1),
        (0, 3, 2),
        (4, 5, 6),
        (4, 6, 7),
        (0, 1, 5),
        (0, 5, 4),
        (1, 2, 6),
        (1, 6, 5),
        (2, 3, 7),
        (2, 7, 6),
        (3, 0, 4),
        (3, 4, 7),
    ]
    lines = ["solid cube"]
    for tri in faces:
        lines += ["  facet normal 0 0 0", "    outer loop"]
        lines += [f"      vertex {v[i][0]} {v[i][1]} {v[i][2]}" for i in tri]
        lines += ["    endloop", "  endfacet"]
    lines.append("endsolid cube")
    path.write_text("\n".join(lines), encoding="utf-8")


def test_cad3d_rejects_wrong_enclosure_volume(tmp_path, examples_dir):
    spec = load_spec(examples_dir / "pwm_led.yaml")
    stl = tmp_path / "wrong.stl"
    _write_cube_stl(stl, 10.0)
    result = Cad3DVerifier().verify(stl, spec.pcb, spec.enclosure)
    codes = {d.code for d in result.diagnostics}
    assert not result.passed
    assert "CAD003" in codes


def test_generic_template_synthesises_real_logic(tmp_path):
    spec = SiliconSpec(
        module_name="generic_top",
        clock_mhz=25.0,
        template="generic",
        ports=[
            PortSpec("enable", "input", 1),
            PortSpec("drive", "output", 1),
        ],
    )
    files = generate_silicon_artifacts(spec, tmp_path)
    source = files["rtl"].read_text()
    assert "drive <= enable;" in source

    if shutil.which("yosys") is None:
        pytest.skip("yosys not installed")
    synth = YosysAdapter().verify(files["rtl"], spec.module_name)
    assert synth.passed
    assert synth.metrics.get("cell_count", 0) > 0
