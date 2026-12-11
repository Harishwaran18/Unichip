"""Cross-domain Co-Design Bus validator linking Silicon, PCB, and 3D Enclosure."""

from __future__ import annotations

from dataclasses import dataclass

from unichip.spec.physics import enclosure_surface_area_mm2, thermal_rise_c
from unichip.spec.schema import HardwareSpec


@dataclass
class CoDesignIssue:
    """Single cross-domain or schema consistency issue."""

    severity: str  # "error" | "warning"
    domain: str  # "silicon" | "pcb" | "enclosure" | "co_design"
    code: str
    message: str


def validate_co_design(spec: HardwareSpec) -> list[CoDesignIssue]:
    """Validate single-domain constraints and cross-domain synchronization."""
    issues: list[CoDesignIssue] = []

    if spec.silicon is not None:
        s = spec.silicon
        if s.clock_mhz <= 0:
            issues.append(CoDesignIssue("error", "silicon", "SI001", "clock_mhz must be positive."))
        if s.target_pdk not in {"sky130", "gf180mcu", "ihp-sg13g2"}:
            issues.append(
                CoDesignIssue(
                    "warning",
                    "silicon",
                    "SI002",
                    f"Non-standard open PDK '{s.target_pdk}'. Supported defaults: sky130, gf180mcu, ihp-sg13g2.",
                )
            )
        seen_ports: set[str] = set()
        for port in s.ports:
            if port.name in seen_ports:
                issues.append(
                    CoDesignIssue("error", "silicon", "SI003", f"Duplicate port '{port.name}'.")
                )
            seen_ports.add(port.name)
            if port.direction not in {"input", "output", "inout"}:
                issues.append(
                    CoDesignIssue(
                        "error",
                        "silicon",
                        "SI004",
                        f"Port '{port.name}' has invalid direction '{port.direction}'.",
                    )
                )
            if port.width < 1:
                issues.append(
                    CoDesignIssue(
                        "error", "silicon", "SI005", f"Port '{port.name}' width must be >= 1."
                    )
                )

    if spec.pcb is not None:
        p = spec.pcb
        if p.board_width_mm <= 0 or p.board_height_mm <= 0 or p.thickness_mm <= 0:
            issues.append(
                CoDesignIssue("error", "pcb", "PCB001", "Board dimensions must be positive.")
            )
        if p.layers not in {1, 2, 4, 6, 8}:
            issues.append(
                CoDesignIssue("warning", "pcb", "PCB002", f"Unusual layer count: {p.layers}.")
            )
        for hole in p.mounting_holes:
            margin = hole.drill_mm / 2.0
            if (
                hole.x_mm - margin < 0
                or hole.y_mm - margin < 0
                or hole.x_mm + margin > p.board_width_mm
                or hole.y_mm + margin > p.board_height_mm
            ):
                issues.append(
                    CoDesignIssue(
                        "error",
                        "pcb",
                        "PCB003",
                        f"Mounting hole at ({hole.x_mm}, {hole.y_mm}) extends outside board bounds.",
                    )
                )

    # Cross-domain check 1: Silicon ports mapped to PCB nets
    if spec.silicon is not None and spec.pcb is not None:
        net_by_name = {n.name: n for n in spec.pcb.nets}
        for port_name, net_name in spec.pcb.pin_map.items():
            if net_name not in net_by_name:
                issues.append(
                    CoDesignIssue(
                        "error",
                        "co_design",
                        "CD001",
                        f"pin_map references unknown PCB net '{net_name}' for silicon port '{port_name}'.",
                    )
                )
        port_map = {p.name: p for p in spec.silicon.ports}
        for port_name, net_name in spec.pcb.pin_map.items():
            if port_name not in port_map and port_name not in {
                spec.silicon.clock_port,
                spec.silicon.reset_port,
            }:
                issues.append(
                    CoDesignIssue(
                        "error",
                        "co_design",
                        "CD002",
                        f"pin_map references unknown silicon port '{port_name}'.",
                    )
                )
            elif port_name in port_map and net_name in net_by_name:
                net = net_by_name[net_name]
                if (
                    net.voltage_v is not None
                    and abs(net.voltage_v - port_map[port_name].voltage_v) > 0.35
                ):
                    issues.append(
                        CoDesignIssue(
                            "error",
                            "co_design",
                            "CD003",
                            f"Voltage domain mismatch: port '{port_name}' is {port_map[port_name].voltage_v}V, net '{net_name}' is {net.voltage_v}V.",
                        )
                    )

    # Cross-domain check 2: PCB components fit inside 3D Enclosure height & clearance
    if spec.pcb is not None and spec.enclosure is not None and spec.enclosure.enabled:
        enc = spec.enclosure
        if enc.wall_thickness_mm <= 0 or enc.clearance_mm < 0:
            issues.append(
                CoDesignIssue(
                    "error",
                    "enclosure",
                    "MCAD001",
                    "Invalid enclosure wall thickness or clearance.",
                )
            )
        max_comp_z = max((c.max_z_mm for c in spec.pcb.components), default=0.0)
        required_height = enc.standoff_height_mm + spec.pcb.thickness_mm + max_comp_z + 0.5
        if enc.inner_height_mm < required_height:
            issues.append(
                CoDesignIssue(
                    "error",
                    "co_design",
                    "CD004",
                    f"Enclosure inner_height_mm ({enc.inner_height_mm}mm) is smaller than stacked PCB + components ({required_height:.2f}mm).",
                )
            )

        if enc.power_dissipation_w > 0:
            margin = enc.wall_thickness_mm + enc.clearance_mm
            outer_w = spec.pcb.board_width_mm + 2 * margin
            outer_d = spec.pcb.board_height_mm + 2 * margin
            outer_h = enc.inner_height_mm + enc.wall_thickness_mm
            area = enclosure_surface_area_mm2(outer_w, outer_d, outer_h)
            rise = thermal_rise_c(enc.power_dissipation_w, area)
            internal = enc.ambient_c + rise
            if internal > enc.max_internal_c:
                issues.append(
                    CoDesignIssue(
                        "error",
                        "co_design",
                        "CD005",
                        f"Thermal budget exceeded: {enc.power_dissipation_w}W in a {area / 100:.1f}cm2 enclosure "
                        f"gives ~{internal:.1f}C internal (limit {enc.max_internal_c:.0f}C).",
                    )
                )
            elif internal > enc.max_internal_c - 10:
                issues.append(
                    CoDesignIssue(
                        "warning",
                        "co_design",
                        "CD006",
                        f"Thermal margin is thin: ~{internal:.1f}C internal vs {enc.max_internal_c:.0f}C limit. "
                        "Add ventilation or a heatsink.",
                    )
                )

    return issues
