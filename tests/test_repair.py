"""Deterministic repair engine tests."""

from __future__ import annotations

from unichip.adapters.base import Diagnostic
from unichip.adapters.pcb import PcbNetlistVerifier
from unichip.adapters.vlsi import RtlStaticAnalyzer
from unichip.engine.repair import repair_pcb_spec, repair_rtl_file
from unichip.providers.base import OfflineTemplateProvider, ProviderError
from unichip.spec.schema import HardwareSpec, load_spec


def _repair_rtl(tmp_path, source: str):
    rtl = tmp_path / "dut.sv"
    rtl.write_text(source, encoding="utf-8")
    diagnostics = RtlStaticAnalyzer().verify(rtl).diagnostics
    changed = repair_rtl_file(rtl, diagnostics, HardwareSpec(name="t"), OfflineTemplateProvider())
    return changed, rtl.read_text()


def test_blocking_assignment_is_converted(tmp_path):
    changed, source = _repair_rtl(
        tmp_path,
        "module dut(input logic clk, output logic q);\n"
        "  always_ff @(posedge clk) begin\n"
        "    q = 1'b1;\n"
        "  end\n"
        "endmodule\n",
    )
    assert changed
    assert "q <= 1'b1;" in source


def test_missing_endmodule_is_appended(tmp_path):
    changed, source = _repair_rtl(
        tmp_path, "module dut(input logic clk);\n  always_ff @(posedge clk) begin\n"
    )
    assert changed
    assert source.rstrip().endswith("endmodule")


def test_unbalanced_begin_end_is_closed(tmp_path):
    changed, source = _repair_rtl(
        tmp_path,
        "module dut(input logic clk);\n"
        "  always_ff @(posedge clk) begin\n"
        "    if (clk) begin\n"
        "      ;\n"
        "  end\n"
        "endmodule\n",
    )
    import re

    assert changed
    assert len(re.findall(r"\bbegin\b", source)) == len(re.findall(r"\bend\b", source))


def test_no_change_when_diagnostics_are_unactionable(tmp_path):
    rtl = tmp_path / "clean.sv"
    rtl.write_text("module clean(input logic clk);\nendmodule\n", encoding="utf-8")
    changed = repair_rtl_file(
        rtl,
        [Diagnostic("error", "lint", "RTL999", "mystery failure")],
        HardwareSpec(name="t"),
        OfflineTemplateProvider(),
    )
    assert not changed


class _FailingProvider(OfflineTemplateProvider):
    name = "failing"

    def complete(self, system: str, prompt: str, max_tokens: int = 4096) -> str:
        raise ProviderError("network down")


def test_provider_failure_does_not_crash_repair(tmp_path):
    rtl = tmp_path / "clean.sv"
    rtl.write_text("module clean(input logic clk);\nendmodule\n", encoding="utf-8")
    changed = repair_rtl_file(
        rtl,
        [Diagnostic("error", "lint", "RTL999", "mystery failure")],
        HardwareSpec(name="t"),
        _FailingProvider(),
    )
    assert not changed


def test_pcb_repair_fixes_all_violations(examples_dir):
    spec = load_spec(examples_dir / "pcb_repair_demo.yaml")
    before = PcbNetlistVerifier().verify(spec.pcb)
    assert not before.passed

    changed = repair_pcb_spec(spec, before.diagnostics)
    assert changed

    after = PcbNetlistVerifier().verify(spec.pcb)
    assert after.passed, [d.message for d in after.diagnostics]


def test_pcb_repair_without_pcb_is_noop():
    assert not repair_pcb_spec(HardwareSpec(name="empty"), [])


def test_pcb_repair_widens_undersized_current_trace():
    from unichip.spec.schema import PcbComponent, PcbNet, PcbSpec

    spec = HardwareSpec(
        name="current",
        pcb=PcbSpec(
            board_width_mm=40,
            board_height_mm=30,
            components=[PcbComponent("U1", "IC", "QFN", 20, 15, width_mm=4, height_mm=4)],
            nets=[PcbNet("PWR", ["U1.1", "U1.2"], trace_width_mm=0.25, current_a=2.0)],
        ),
    )
    diagnostics = PcbNetlistVerifier().verify(spec.pcb).diagnostics
    assert "DRC005" in {d.code for d in diagnostics}

    assert repair_pcb_spec(spec, diagnostics) is True
    assert spec.pcb.nets[0].trace_width_mm == 0.782
    assert PcbNetlistVerifier().verify(spec.pcb).passed
