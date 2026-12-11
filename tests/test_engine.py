"""End-to-end closed-loop engine tests."""

from __future__ import annotations

import json
from pathlib import Path

from unichip.engine.loop import DesignRunReport, execute_design_loop
from unichip.providers.base import OfflineTemplateProvider
from unichip.spec.schema import HardwareSpec, PortSpec, SiliconSpec, load_spec


def test_full_stack_design_passes(tmp_path, pwm_spec_path):
    spec = load_spec(pwm_spec_path)
    report = execute_design_loop(spec, tmp_path, provider=OfflineTemplateProvider())

    assert report.passed, [d.message for r in report.results for d in r.diagnostics]
    assert report.iterations >= 1
    assert report.provider == "offline-template"
    assert {"rtl", "testbench", "sdc", "pcb", "netlist", "bom", "stl", "cadquery_script"} <= set(
        report.artifacts
    )
    assert (tmp_path / "REPORT.md").read_text().startswith("# UniChip Sign-Off Report")
    assert (tmp_path / "report.json").exists()


def test_silicon_only_design_passes(tmp_path, examples_dir):
    spec = load_spec(examples_dir / "uart_console.yaml")
    report = execute_design_loop(spec, tmp_path, provider=OfflineTemplateProvider())
    assert report.passed
    assert "pcb" not in report.artifacts
    stages = {r.stage for r in report.executed_checks}
    assert "lint" in stages and "sim" in stages and "synth" in stages


def test_co_design_error_short_circuits(tmp_path):
    spec = HardwareSpec(
        name="broken",
        silicon=SiliconSpec(
            module_name="broken",
            ports=[PortSpec("a", "input"), PortSpec("a", "output")],
        ),
    )
    report = execute_design_loop(spec, tmp_path, provider=OfflineTemplateProvider())
    assert not report.passed
    assert report.iterations == 0
    assert report.artifacts == {}
    assert any(i.code == "SI003" for i in report.co_design_issues)


def test_repair_loop_recovers_broken_pcb(tmp_path, examples_dir):
    spec = load_spec(examples_dir / "pcb_repair_demo.yaml")
    report = execute_design_loop(spec, tmp_path, provider=OfflineTemplateProvider())
    assert report.passed
    assert report.iterations >= 2


def test_report_serialization_is_json_safe(tmp_path, pwm_spec_path):
    report = execute_design_loop(
        load_spec(pwm_spec_path), tmp_path, provider=OfflineTemplateProvider()
    )
    payload = json.loads(json.dumps(report.to_dict()))
    assert payload["project_name"] == "pwm_led"
    assert len(payload["results"]) == len(report.results)
    for result in payload["results"]:
        assert len(result["raw_log"]) <= 4100


def test_report_markdown_lists_checks(tmp_path, pwm_spec_path):
    report = execute_design_loop(
        load_spec(pwm_spec_path), tmp_path, provider=OfflineTemplateProvider()
    )
    markdown = report.to_markdown()
    assert "| Tool | Stage | Mode | Status |" in markdown
    assert "PASS" in markdown
    assert "Generated Artifacts" in markdown


def test_verification_suite_runs_static_checks(tmp_path, pwm_spec_path):
    spec = load_spec(pwm_spec_path)
    report = execute_design_loop(spec, tmp_path, provider=OfflineTemplateProvider())
    tools = {r.tool_name for r in report.results}
    assert {"rtl_static_analyzer", "pcb_netlist_verifier", "cad3d_verifier"} <= tools


def test_design_run_report_defaults():
    report = DesignRunReport(project_name="x", passed=True, iterations=1, provider="offline")
    assert report.executed_checks == []
    assert "PASS" in report.to_markdown()


def test_relative_output_dir_is_safe(tmp_path, pwm_spec_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    report = execute_design_loop(
        load_spec(pwm_spec_path), Path("build/relative"), provider=OfflineTemplateProvider()
    )
    assert report.passed, [d.message for r in report.results for d in r.diagnostics]
    assert all(Path(path).is_absolute() for path in report.artifacts.values())
    assert (tmp_path / "build" / "relative" / "REPORT.md").exists()


def test_strict_mode_blocks_on_warnings(tmp_path):
    from unichip.spec.schema import PcbComponent, PcbNet, PcbSpec

    spec = HardwareSpec(
        name="warn_only",
        pcb=PcbSpec(
            board_width_mm=40,
            board_height_mm=30,
            components=[
                PcbComponent(
                    "U1",
                    "IC",
                    "QFN",
                    20,
                    15,
                    width_mm=4,
                    height_mm=4,
                    is_ic=True,
                    has_decoupling=False,
                )
            ],
            nets=[PcbNet("N1", ["U1.1", "U1.2"], trace_width_mm=0.25)],
        ),
    )
    relaxed = execute_design_loop(spec, tmp_path / "relaxed", provider=OfflineTemplateProvider())
    assert relaxed.passed

    strict = execute_design_loop(
        spec, tmp_path / "strict", provider=OfflineTemplateProvider(), strict=True
    )
    assert not strict.passed
    assert any("Strict mode" in note for note in strict.notes)


def test_strict_mode_blocks_co_design_warning(tmp_path):
    from unichip.spec.schema import EnclosureSpec, PcbComponent, PcbSpec

    spec = HardwareSpec(
        name="thermal_warn",
        pcb=PcbSpec(
            board_width_mm=40,
            board_height_mm=30,
            components=[PcbComponent("U1", "IC", "QFN", 20, 15, max_z_mm=1.5)],
        ),
        enclosure=EnclosureSpec(inner_height_mm=12.0, power_dissipation_w=1.1),
    )
    relaxed = execute_design_loop(spec, tmp_path / "relaxed", provider=OfflineTemplateProvider())
    assert relaxed.passed
    assert "CD006" in {i.code for i in relaxed.co_design_issues}

    strict = execute_design_loop(
        spec, tmp_path / "strict", provider=OfflineTemplateProvider(), strict=True
    )
    assert not strict.passed
    assert strict.iterations == 0
