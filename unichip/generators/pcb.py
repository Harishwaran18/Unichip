"""Code-first PCB artifact generation: KiCad board, netlist, BOM, and placement data.

The generator emits real s-expression `.kicad_pcb` files (openable in KiCad 7/8)
with a board outline, placed footprints, pads, and net assignments. Routing is
intentionally left to the autorouter / interactive stage; UniChip verifies the
netlist, clearances, and placement before any copper is committed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from unichip.adapters.base import find_tool, run_tool_command
from unichip.spec.schema import PcbComponent, PcbSpec


def _sanitize(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.+\-]", "_", text.strip())
    return cleaned or "unnamed"


def _net_numbers(pcb: PcbSpec) -> dict[str, int]:
    return {net.name: idx for idx, net in enumerate(pcb.nets, start=1)}


def _pad_positions(comp: PcbComponent) -> list[tuple[float, float]]:
    """Spread pads around the component body in a deterministic pattern."""
    count = max(len(comp.pins), 1)
    if count <= 2:
        offset = max(comp.width_mm / 4.0, 0.8)
        return [(-offset, 0.0), (offset, 0.0)][:count]
    positions: list[tuple[float, float]] = []
    per_side = (count + 1) // 2
    pitch = comp.height_mm / (per_side + 1)
    for idx in range(count):
        side = -1 if idx % 2 == 0 else 1
        row = idx // 2 + 1
        positions.append((side * (comp.width_mm / 2.0), -comp.height_mm / 2.0 + row * pitch))
    return positions


def _footprint_block(
    comp: PcbComponent, net_numbers: dict[str, int], node_to_net: dict[str, str]
) -> str:
    x, y = comp.x_mm, comp.y_mm
    lines = [
        f'  (footprint "unichip:{_sanitize(comp.footprint)}"',
        '    (layer "F.Cu")',
        f"    (at {x:.3f} {y:.3f})",
        f'    (property "Reference" "{_sanitize(comp.ref)}" (at 0 {-comp.height_mm / 2.0 - 1.0:.3f} 0)',
        '      (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))',
        f'    (property "Value" "{_sanitize(comp.value)}" (at 0 {comp.height_mm / 2.0 + 1.0:.3f} 0)',
        '      (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))',
        f"    (fp_rect (start {-comp.width_mm / 2.0:.3f} {-comp.height_mm / 2.0:.3f})",
        f"      (end {comp.width_mm / 2.0:.3f} {comp.height_mm / 2.0:.3f})",
        '      (stroke (width 0.1) (type solid)) (fill none) (layer "F.CrtYd"))',
    ]
    for pin, (px, py) in zip(comp.pins, _pad_positions(comp), strict=False):
        net_name = node_to_net.get(f"{comp.ref}.{pin}")
        if net_name:
            net_id = net_numbers.get(net_name, 0)
            net_clause = f' (net {net_id} "{_sanitize(net_name)}")'
        else:
            net_clause = ""
        lines.append(
            f'    (pad "{_sanitize(pin)}" smd rect (at {px:.3f} {py:.3f}) '
            f'(size 1.0 0.9) (layers "F.Cu" "F.Paste" "F.Mask"){net_clause})'
        )
    lines.append("  )")
    return "\n".join(lines)


def generate_kicad_pcb(pcb: PcbSpec, project_name: str) -> str:
    """Render a KiCad 8 s-expression board file from a PcbSpec."""
    net_numbers = _net_numbers(pcb)
    node_to_net: dict[str, str] = {}
    for net in pcb.nets:
        for node in net.nodes:
            node_to_net[node] = net.name

    net_lines = ['  (net 0 "")']
    for name, idx in net_numbers.items():
        net_lines.append(f'  (net {idx} "{_sanitize(name)}")')

    footprints = [_footprint_block(comp, net_numbers, node_to_net) for comp in pcb.components]

    holes = []
    for idx, hole in enumerate(pcb.mounting_holes, start=1):
        holes.append(
            f'  (footprint "unichip:MountingHole_{hole.drill_mm:.2f}mm"\n'
            f'    (layer "F.Cu")\n'
            f"    (at {hole.x_mm:.3f} {hole.y_mm:.3f})\n"
            f'    (property "Reference" "H{idx}" (at 0 {hole.drill_mm:.3f} 0)\n'
            f'      (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))\n'
            f'    (pad "" np_thru_hole circle (at 0 0) '
            f"(size {hole.drill_mm + 0.6:.3f} {hole.drill_mm + 0.6:.3f}) "
            f'(drill {hole.drill_mm:.3f}) (layers "*.Cu" "*.Mask"))\n'
            f"  )"
        )

    header = [
        '(kicad_pcb (version 20240108) (generator "unichip")',
        f"  (general (thickness {pcb.thickness_mm:.3f}))",
        '  (paper "A4")',
        "  (layers",
        '    (0 "F.Cu" signal)',
        '    (31 "B.Cu" signal)',
        '    (36 "B.SilkS" user "B.Silkscreen")',
        '    (37 "F.SilkS" user "F.Silkscreen")',
        '    (44 "Edge.Cuts" user)',
        "  )",
        "  (setup (pad_to_mask_clearance 0) (grid_origin 0 0))",
    ]
    outline = (
        f"  (gr_rect (start 0 0) (end {pcb.board_width_mm:.3f} {pcb.board_height_mm:.3f})\n"
        f'    (stroke (width 0.1) (type solid)) (fill none) (layer "Edge.Cuts"))'
    )
    title = (
        f'  (gr_text "{_sanitize(project_name)}" (at {pcb.board_width_mm / 2.0:.3f} {pcb.board_height_mm - 2.0:.3f} 0)\n'
        '    (layer "F.SilkS") (effects (font (size 1.5 1.5) (thickness 0.3))))'
    )
    parts = header + net_lines + [outline, title] + footprints + holes + [")"]
    return "\n".join(parts) + "\n"


def generate_bom_csv(pcb: PcbSpec) -> str:
    rows: dict[tuple[str, str], int] = {}
    for comp in pcb.components:
        rows[(comp.value, comp.footprint)] = rows.get((comp.value, comp.footprint), 0) + 1
    lines = ["Value,Footprint,Quantity,References"]
    for (value, footprint), qty in sorted(rows.items()):
        refs = " ".join(
            sorted(c.ref for c in pcb.components if c.value == value and c.footprint == footprint)
        )
        lines.append(f'"{value}","{footprint}",{qty},"{refs}"')
    return "\n".join(lines) + "\n"


def generate_pick_and_place_csv(pcb: PcbSpec) -> str:
    lines = ["Ref,Value,Footprint,PosX_mm,PosY_mm,Rotation,Side"]
    for comp in pcb.components:
        lines.append(
            f"{comp.ref},{comp.value},{comp.footprint},{comp.x_mm:.3f},{comp.y_mm:.3f},0,top"
        )
    return "\n".join(lines) + "\n"


def generate_pinout_markdown(pcb: PcbSpec, project_name: str) -> str:
    lines = [
        f"# {project_name} — Chip-to-Board Pinout",
        "",
        "| Silicon Port | PCB Net | Voltage | Power Net | Nodes |",
        "| :--- | :--- | ---: | :--- | :--- |",
    ]
    net_by_name = {net.name: net for net in pcb.nets}
    for port, net_name in sorted(pcb.pin_map.items()):
        net = net_by_name.get(net_name)
        if net is None:
            lines.append(f"| `{port}` | `{net_name}` | — | — | *(unresolved)* |")
            continue
        voltage = f"{net.voltage_v}V" if net.voltage_v is not None else "—"
        nodes = ", ".join(f"`{n}`" for n in net.nodes)
        lines.append(
            f"| `{port}` | `{net_name}` | {voltage} | {'yes' if net.is_power else 'no'} | {nodes} |"
        )
    return "\n".join(lines) + "\n"


def generate_pcb_artifacts(pcb: PcbSpec, project_name: str, out_dir: Path) -> dict[str, Path]:
    """Write the KiCad board, netlist, BOM, placement, and pinout files."""
    pcb_dir = out_dir / "pcb"
    pcb_dir.mkdir(parents=True, exist_ok=True)
    stem = _sanitize(project_name)

    pcb_path = pcb_dir / f"{stem}.kicad_pcb"
    netlist_path = pcb_dir / f"{stem}.netlist.json"
    bom_path = pcb_dir / f"{stem}.bom.csv"
    pnp_path = pcb_dir / f"{stem}.pos.csv"
    pinout_path = pcb_dir / f"{stem}.pinout.md"

    pcb_path.write_text(generate_kicad_pcb(pcb, project_name), encoding="utf-8")
    netlist_path.write_text(
        json.dumps(
            {
                "project": project_name,
                "board": {
                    "width_mm": pcb.board_width_mm,
                    "height_mm": pcb.board_height_mm,
                    "thickness_mm": pcb.thickness_mm,
                    "layers": pcb.layers,
                },
                "components": [
                    {
                        "ref": c.ref,
                        "value": c.value,
                        "footprint": c.footprint,
                        "x_mm": c.x_mm,
                        "y_mm": c.y_mm,
                        "pins": c.pins,
                    }
                    for c in pcb.components
                ],
                "nets": [
                    {
                        "name": n.name,
                        "nodes": n.nodes,
                        "is_power": n.is_power,
                        "voltage_v": n.voltage_v,
                        "trace_width_mm": n.trace_width_mm,
                    }
                    for n in pcb.nets
                ],
                "pin_map": pcb.pin_map,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    bom_path.write_text(generate_bom_csv(pcb), encoding="utf-8")
    pnp_path.write_text(generate_pick_and_place_csv(pcb), encoding="utf-8")
    pinout_path.write_text(generate_pinout_markdown(pcb, project_name), encoding="utf-8")

    return {
        "pcb": pcb_path,
        "netlist": netlist_path,
        "bom": bom_path,
        "pick_and_place": pnp_path,
        "pinout": pinout_path,
    }


def export_fabrication_outputs(pcb_path: Path, out_dir: Path) -> dict[str, object]:
    """Run `kicad-cli` to produce Gerbers, drill files, and placement data."""
    pcb_path = Path(pcb_path).resolve()
    exe = find_tool("kicad-cli")
    if exe is None:
        return {"available": False, "reason": "kicad-cli not installed on PATH", "outputs": []}

    out_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[str] = []
    logs: list[str] = []
    commands = [
        [exe, "pcb", "export", "gerbers", "--output", str(out_dir) + "/", str(pcb_path)],
        [exe, "pcb", "export", "drill", "--output", str(out_dir) + "/", str(pcb_path)],
        [
            exe,
            "pcb",
            "export",
            "pos",
            "--format",
            "csv",
            "--output",
            str(out_dir / "placement.csv"),
            str(pcb_path),
        ],
    ]
    for cmd in commands:
        rc, out = run_tool_command(cmd, cwd=pcb_path.parent, timeout_s=180)
        logs.append(f"$ {' '.join(cmd)}\n{out}")
        if rc != 0:
            return {"available": True, "ok": False, "outputs": outputs, "log": "\n".join(logs)}
    outputs.extend(sorted(p.name for p in out_dir.iterdir() if p.is_file()))
    return {"available": True, "ok": True, "outputs": outputs, "log": "\n".join(logs)}
