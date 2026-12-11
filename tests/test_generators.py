"""Artifact generator tests: RTL, SDC, KiCad PCB, BOM, STL, CadQuery."""

from __future__ import annotations

import ast
import subprocess
import sys

import pytest

from unichip.adapters.cad3d import verify_stl_watertight
from unichip.adapters.vlsi import RtlStaticAnalyzer
from unichip.generators.cad3d import (
    enclosure_dimensions,
    generate_cadquery_script,
    generate_enclosure_artifacts,
    generate_stl_box,
)
from unichip.generators.pcb import (
    generate_bom_csv,
    generate_kicad_pcb,
    generate_pcb_artifacts,
)
from unichip.generators.silicon import (
    generate_rtl_source,
    generate_sdc_source,
    generate_testbench_source,
)
from unichip.spec.schema import PcbSpec, PortSpec, SiliconSpec

_TEMPLATE_PORTS = {
    "pwm_ctrl": [("enable", "input", 1), ("duty", "input", 8), ("pwm_out", "output", 1)],
    "alu": [
        ("a", "input", 32),
        ("b", "input", 32),
        ("op", "input", 4),
        ("result", "output", 32),
        ("zero", "output", 1),
    ],
    "uart_tx": [
        ("tx_data", "input", 8),
        ("tx_start", "input", 1),
        ("tx_out", "output", 1),
        ("tx_busy", "output", 1),
    ],
    "spi_master": [
        ("spi_start", "input", 1),
        ("spi_data", "input", 8),
        ("spi_miso", "input", 1),
        ("spi_sck", "output", 1),
        ("spi_mosi", "output", 1),
        ("spi_cs_n", "output", 1),
        ("spi_done", "output", 1),
    ],
}


def _silicon(template: str) -> SiliconSpec:
    ports = [PortSpec(n, d, width=w) for n, d, w in _TEMPLATE_PORTS[template]]
    return SiliconSpec(
        module_name=f"{template}_dut",
        clock_mhz=50,
        template=template,
        ports=ports,
    )


@pytest.mark.parametrize("template", sorted(_TEMPLATE_PORTS))
def test_rtl_passes_static_analysis(tmp_path, template):
    spec = _silicon(template)
    rtl = tmp_path / f"{spec.module_name}.sv"
    rtl.write_text(generate_rtl_source(spec), encoding="utf-8")

    result = RtlStaticAnalyzer().verify(rtl, spec)
    assert result.passed, [d.message for d in result.diagnostics]
    source = rtl.read_text()
    assert f"module {spec.module_name}" in source
    assert "endmodule" in source
    for port in spec.ports:
        assert port.name in source


def test_template_falls_back_when_ports_missing():
    spec = SiliconSpec(module_name="generic", template="pwm_ctrl", ports=[])
    source = generate_rtl_source(spec)
    assert "pwm_out" not in source
    assert "module generic" in source


def test_testbench_and_sdc_contents():
    spec = _silicon("uart_tx")
    tb = generate_testbench_source(spec)
    assert "module tb_uart_tx_dut" in tb
    assert "PASS: uart_tx verified" in tb
    assert "always #10.0 clk" in tb

    sdc = generate_sdc_source(spec)
    assert "create_clock -name clk -period 20.0" in sdc
    assert "set_input_delay" in sdc


def test_kicad_pcb_is_balanced_and_has_footprints():
    spec = load_spec_from_example()
    text = generate_kicad_pcb(spec.pcb, spec.name)
    assert text.count("(") == text.count(")")
    assert text.startswith("(kicad_pcb")
    for comp in spec.pcb.components:
        assert f'"{comp.ref}"' in text
    for net in spec.pcb.nets:
        assert f'"{net.name}"' in text
    assert "Edge.Cuts" in text


def test_bom_groups_quantities():
    spec = load_spec_from_example()
    bom = generate_bom_csv(spec.pcb)
    lines = bom.strip().splitlines()
    assert lines[0] == "Value,Footprint,Quantity,References"
    total = sum(int(line.split(",")[2]) for line in lines[1:])
    assert total == len(spec.pcb.components)


def test_pcb_artifacts_written(tmp_path):
    spec = load_spec_from_example()
    artifacts = generate_pcb_artifacts(spec.pcb, spec.name, tmp_path)
    assert set(artifacts) == {"pcb", "netlist", "bom", "pick_and_place", "pinout"}
    for path in artifacts.values():
        assert path.exists() and path.stat().st_size > 0
    assert "Silicon Port" in artifacts["pinout"].read_text()


def test_stl_shell_is_watertight(tmp_path):
    stl = generate_stl_box(46.0, 36.0, 14.0, 2.0, 2.0)
    path = tmp_path / "shell.stl"
    path.write_text(stl, encoding="utf-8")
    ok, metrics, message = verify_stl_watertight(path)
    assert ok, message
    assert metrics["boundary_edges"] == 0
    assert metrics["size_x_mm"] == pytest.approx(46.0, abs=1e-3)
    assert metrics["size_z_mm"] == pytest.approx(14.0, abs=1e-3)


def test_enclosure_artifacts_and_script_parse(tmp_path):
    spec = load_spec_from_example()
    artifacts = generate_enclosure_artifacts(spec.pcb, spec.enclosure, spec.name, tmp_path)
    assert set(artifacts) == {"cadquery_script", "stl", "enclosure_notes"}
    ast.parse(artifacts["cadquery_script"].read_text())

    dims = enclosure_dimensions(spec.pcb, spec.enclosure)
    assert dims["outer_w"] == pytest.approx(46.0)
    assert dims["outer_d"] == pytest.approx(36.0)
    assert dims["inner_h"] > dims["required_stack"]


def test_cadquery_script_contains_mounting_holes():
    spec = load_spec_from_example()
    script = generate_cadquery_script(spec.pcb, spec.enclosure, spec.name)
    assert "MOUNTING_HOLES" in script
    assert "cq.exporters.export" in script
    assert script.count("(") == script.count(")")


def load_spec_from_example():
    from pathlib import Path

    from unichip.spec.schema import load_spec as _load

    return _load(Path(__file__).resolve().parents[1] / "examples" / "pwm_led.yaml")


def test_empty_pcb_spec_still_generates():
    text = generate_kicad_pcb(PcbSpec(), "empty")
    assert text.count("(") == text.count(")")


def test_cadquery_script_exports_step(tmp_path):
    pytest.importorskip("cadquery")
    spec = load_spec_from_example()
    script = tmp_path / "enclosure.py"
    script.write_text(
        generate_cadquery_script(spec.pcb, spec.enclosure, spec.name), encoding="utf-8"
    )
    subprocess.run(
        [sys.executable, str(script)], cwd=tmp_path, check=True, capture_output=True, timeout=240
    )
    step = tmp_path / "enclosure.step"
    assert step.exists() and step.stat().st_size > 1000
