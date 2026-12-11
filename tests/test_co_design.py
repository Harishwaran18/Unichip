"""Co-Design Bus validation rules (single-domain and cross-domain)."""

from __future__ import annotations

from unichip.spec.co_design import validate_co_design
from unichip.spec.schema import (
    EnclosureSpec,
    HardwareSpec,
    MountingHole,
    PcbComponent,
    PcbNet,
    PcbSpec,
    PortSpec,
    SiliconSpec,
    load_spec,
)


def _codes(spec: HardwareSpec) -> set[str]:
    return {issue.code for issue in validate_co_design(spec)}


def test_examples_are_clean(examples_dir):
    for path in sorted(examples_dir.glob("*.yaml")):
        issues = validate_co_design(load_spec(path))
        assert not [i for i in issues if i.severity == "error"], path.name


def test_duplicate_and_invalid_ports():
    spec = HardwareSpec(
        name="dup",
        silicon=SiliconSpec(
            module_name="dup",
            ports=[
                PortSpec("a", "input"),
                PortSpec("a", "input"),
                PortSpec("b", "sideways"),
                PortSpec("c", "output", width=0),
            ],
        ),
    )
    codes = _codes(spec)
    assert {"SI003", "SI004", "SI005"} <= codes


def test_bad_clock_and_pdk_warns():
    spec = HardwareSpec(
        name="bad",
        silicon=SiliconSpec(module_name="bad", clock_mhz=0, target_pdk="tsmc7nm"),
    )
    codes = _codes(spec)
    assert "SI001" in codes and "SI002" in codes


def test_mounting_hole_outside_board():
    spec = HardwareSpec(
        name="hole",
        pcb=PcbSpec(board_width_mm=10, board_height_mm=10, mounting_holes=[MountingHole(9.5, 5)]),
    )
    assert "PCB003" in _codes(spec)


def test_pin_map_references_unknown_net_and_port():
    spec = HardwareSpec(
        name="map",
        silicon=SiliconSpec(module_name="map", ports=[PortSpec("a", "input")]),
        pcb=PcbSpec(
            nets=[PcbNet("N1", ["U1.1", "U1.2"])],
            components=[
                PcbComponent("U1", "IC", "QFN", 5, 5, pins=["1", "2"]),
            ],
            pin_map={"a": "MISSING_NET", "ghost": "N1"},
        ),
    )
    codes = _codes(spec)
    assert "CD001" in codes and "CD002" in codes


def test_voltage_domain_mismatch():
    spec = HardwareSpec(
        name="volt",
        silicon=SiliconSpec(module_name="volt", ports=[PortSpec("a", "input", voltage_v=3.3)]),
        pcb=PcbSpec(
            nets=[PcbNet("N1", ["U1.1", "U1.2"], voltage_v=1.8)],
            components=[PcbComponent("U1", "IC", "QFN", 5, 5, pins=["1", "2"])],
            pin_map={"a": "N1"},
        ),
    )
    assert "CD003" in _codes(spec)


def test_enclosure_too_short_for_stack():
    spec = HardwareSpec(
        name="short",
        pcb=PcbSpec(
            components=[PcbComponent("U1", "IC", "QFN", 5, 5, max_z_mm=6.0)],
        ),
        enclosure=EnclosureSpec(inner_height_mm=4.0, standoff_height_mm=3.0),
    )
    assert "CD004" in _codes(spec)


def _thermal_spec(power_w: float, inner_h: float = 12.0) -> HardwareSpec:
    return HardwareSpec(
        name="thermal",
        pcb=PcbSpec(
            board_width_mm=40,
            board_height_mm=30,
            components=[PcbComponent("U1", "IC", "QFN", 20, 15, max_z_mm=1.5)],
        ),
        enclosure=EnclosureSpec(inner_height_mm=inner_h, power_dissipation_w=power_w),
    )


def test_thermal_budget_exceeded_is_an_error():
    codes = _codes(_thermal_spec(power_w=30.0))
    assert "CD005" in codes


def test_thin_thermal_margin_warns():
    # 40x30 board, 46x36x14 shell -> ~0.0056 m2 -> ~35.7 C/W.
    # 1.1 W gives ~64 C internal: inside the 60-70 C warning band.
    issues = validate_co_design(_thermal_spec(power_w=1.1))
    assert "CD005" not in {i.code for i in issues}
    assert "CD006" in {i.code for i in issues}
    assert all(i.severity == "warning" for i in issues if i.code == "CD006")


def test_thermal_ok_has_no_issue():
    codes = _codes(_thermal_spec(power_w=0.1))
    assert "CD005" not in codes and "CD006" not in codes
