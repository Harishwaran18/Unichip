"""Unified hardware specification dataclasses and zero-dependency YAML/JSON loader."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class PortSpec:
    """Silicon I/O port specification."""

    name: str
    direction: str  # "input" | "output" | "inout"
    width: int = 1
    voltage_v: float = 3.3
    description: str = ""


@dataclass
class SiliconSpec:
    """VLSI RTL-to-GDSII specification."""

    module_name: str
    clock_mhz: float = 50.0
    clock_port: str = "clk"
    reset_port: str = "rst_n"
    reset_active_low: bool = True
    target_pdk: str = "sky130"
    template: str = "pwm_ctrl"  # "pwm_ctrl" | "alu" | "uart_tx" | "spi_master" | "custom"
    description: str = ""
    ports: list[PortSpec] = field(default_factory=list)


@dataclass
class MountingHole:
    """Mechanical mounting hole shared between PCB and 3D enclosure."""

    x_mm: float
    y_mm: float
    drill_mm: float = 3.2


@dataclass
class PcbComponent:
    """PCB component placement & electrical metadata."""

    ref: str
    value: str
    footprint: str
    x_mm: float
    y_mm: float
    width_mm: float = 4.0
    height_mm: float = 4.0
    max_z_mm: float = 2.0
    pins: list[str] = field(default_factory=lambda: ["1", "2"])
    is_ic: bool = False
    has_decoupling: bool = True


@dataclass
class PcbNet:
    """PCB net connectivity."""

    name: str
    nodes: list[str]  # e.g. ["U1.1", "R1.1"]
    is_power: bool = False
    voltage_v: float | None = None
    trace_width_mm: float = 0.25
    current_a: float = 0.0
    copper_oz: float = 1.0
    temp_rise_c: float = 10.0


@dataclass
class PcbSpec:
    """PCB layout and manufacturing specification."""

    board_width_mm: float = 50.0
    board_height_mm: float = 35.0
    thickness_mm: float = 1.6
    layers: int = 2
    min_trace_mm: float = 0.15
    min_clearance_mm: float = 0.15
    mounting_holes: list[MountingHole] = field(default_factory=list)
    components: list[PcbComponent] = field(default_factory=list)
    nets: list[PcbNet] = field(default_factory=list)
    pin_map: dict[str, str] = field(default_factory=dict)  # silicon_port -> pcb_net


@dataclass
class EnclosureSpec:
    """3D mechanical enclosure specification co-designed with PCB."""

    enabled: bool = True
    wall_thickness_mm: float = 2.0
    clearance_mm: float = 1.0
    inner_height_mm: float = 12.0
    material: str = "PETG"
    ventilation_slots: bool = True
    standoff_height_mm: float = 3.0
    power_dissipation_w: float = 0.0
    ambient_c: float = 25.0
    max_internal_c: float = 70.0


@dataclass
class HardwareSpec:
    """Top-level unified specification spanning Silicon, PCB, and 3D CAD."""

    name: str
    version: str = "0.1.0"
    summary: str = ""
    silicon: SiliconSpec | None = None
    pcb: PcbSpec | None = None
    enclosure: EnclosureSpec | None = None


def _parse_scalar(raw: str) -> Any:
    text = raw.strip()
    if not text:
        return ""
    if (text.startswith('"') and text.endswith('"')) or (
        text.startswith("'") and text.endswith("'")
    ):
        return text[1:-1]
    lower = text.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in {"null", "none", "~"}:
        return None
    if text.isdigit() and len(text) > 1 and text[0] == "0":
        return text  # YAML 1.2: "0603" is a string, not an octal integer
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in inner.split(",")]
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif (
            ch == "#" and not in_single and not in_double and (idx == 0 or line[idx - 1].isspace())
        ):
            return line[:idx]
    return line


def _parse_minimal_yaml(text: str) -> dict[str, Any]:
    """Parse structured YAML specs without requiring third-party PyYAML."""
    tokens: list[tuple[int, str]] = []
    for raw_line in text.splitlines():
        cleaned = _strip_yaml_comment(raw_line).rstrip()
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        tokens.append((indent, cleaned.strip()))

    def parse_block(index: int, expected_indent: int) -> tuple[Any, int]:
        if index >= len(tokens):
            return {}, index
        _, first = tokens[index]
        if first.startswith("- "):
            return parse_list(index, expected_indent)
        return parse_dict(index, expected_indent)

    def parse_list(index: int, expected_indent: int) -> tuple[list[Any], int]:
        items: list[Any] = []
        while index < len(tokens):
            indent, content = tokens[index]
            if indent < expected_indent or not content.startswith("- "):
                break
            if indent > expected_indent:
                break
            rest = content[2:].strip()
            index += 1
            if not rest:
                if index < len(tokens) and tokens[index][0] > indent:
                    val, index = parse_block(index, tokens[index][0])
                    items.append(val)
                else:
                    items.append(None)
            elif ":" in rest and not rest.startswith('"') and not rest.startswith("'"):
                key, val_part = rest.split(":", 1)
                entry: dict[str, Any] = {}
                key = key.strip()
                val_part = val_part.strip()
                if val_part:
                    entry[key] = _parse_scalar(val_part)
                elif index < len(tokens) and tokens[index][0] > indent + 2:
                    entry[key], index = parse_block(index, tokens[index][0])
                else:
                    entry[key] = None
                if index < len(tokens) and tokens[index][0] >= indent + 2:
                    sub_dict, index = parse_dict(index, indent + 2)
                    entry.update(sub_dict)
                items.append(entry)
            else:
                items.append(_parse_scalar(rest))
        return items, index

    def parse_dict(index: int, expected_indent: int) -> tuple[dict[str, Any], int]:
        result: dict[str, Any] = {}
        while index < len(tokens):
            indent, content = tokens[index]
            if indent < expected_indent or content.startswith("- "):
                break
            if indent > expected_indent:
                break
            if ":" not in content:
                raise ValueError(f"Invalid YAML line: {content}")
            key, val_part = content.split(":", 1)
            key = key.strip()
            val_part = val_part.strip()
            index += 1
            if val_part:
                result[key] = _parse_scalar(val_part)
            elif index < len(tokens) and tokens[index][0] > indent:
                result[key], index = parse_block(index, tokens[index][0])
            else:
                result[key] = {}
        return result, index

    parsed, _ = parse_block(0, tokens[0][0] if tokens else 0)
    if not isinstance(parsed, dict):
        raise ValueError("Top-level hardware spec must be a mapping.")
    return parsed


def _load_raw_mapping(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("Top-level JSON hardware spec must be an object.")
        return data
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(text)
        if not isinstance(data, dict):
            raise ValueError("Top-level YAML hardware spec must be a mapping.")
        return data
    except ImportError:
        return _parse_minimal_yaml(text)


def spec_from_dict(data: dict[str, Any]) -> HardwareSpec:
    """Construct a typed HardwareSpec from a raw dictionary."""
    if "name" not in data or not str(data["name"]).strip():
        raise ValueError("Hardware spec requires a non-empty 'name' field.")

    silicon: SiliconSpec | None = None
    if isinstance(data.get("silicon"), dict):
        s_raw = data["silicon"]
        ports = [
            PortSpec(
                name=p["name"],
                direction=p.get("direction", "input"),
                width=int(p.get("width", 1)),
                voltage_v=float(p.get("voltage_v", 3.3)),
                description=str(p.get("description", "")),
            )
            for p in s_raw.get("ports", [])
        ]
        silicon = SiliconSpec(
            module_name=str(s_raw.get("module_name", data["name"])),
            clock_mhz=float(s_raw.get("clock_mhz", 50.0)),
            clock_port=str(s_raw.get("clock_port", "clk")),
            reset_port=str(s_raw.get("reset_port", "rst_n")),
            reset_active_low=bool(s_raw.get("reset_active_low", True)),
            target_pdk=str(s_raw.get("target_pdk", "sky130")),
            template=str(s_raw.get("template", "pwm_ctrl")),
            description=str(s_raw.get("description", "")),
            ports=ports,
        )

    pcb: PcbSpec | None = None
    if isinstance(data.get("pcb"), dict):
        p_raw = data["pcb"]
        holes = [
            MountingHole(
                x_mm=float(h["x_mm"]),
                y_mm=float(h["y_mm"]),
                drill_mm=float(h.get("drill_mm", 3.2)),
            )
            for h in p_raw.get("mounting_holes", [])
        ]
        components = [
            PcbComponent(
                ref=str(c["ref"]),
                value=str(c.get("value", "")),
                footprint=str(c.get("footprint", "0603")),
                x_mm=float(c.get("x_mm", 10.0)),
                y_mm=float(c.get("y_mm", 10.0)),
                width_mm=float(c.get("width_mm", 4.0)),
                height_mm=float(c.get("height_mm", 4.0)),
                max_z_mm=float(c.get("max_z_mm", 2.0)),
                pins=[str(pin) for pin in c.get("pins", ["1", "2"])],
                is_ic=bool(c.get("is_ic", False)),
                has_decoupling=bool(c.get("has_decoupling", True)),
            )
            for c in p_raw.get("components", [])
        ]
        nets = [
            PcbNet(
                name=str(n["name"]),
                nodes=[str(node) for node in n.get("nodes", [])],
                is_power=bool(n.get("is_power", False)),
                voltage_v=float(n["voltage_v"]) if n.get("voltage_v") is not None else None,
                trace_width_mm=float(n.get("trace_width_mm", 0.25)),
                current_a=float(n.get("current_a", 0.0)),
                copper_oz=float(n.get("copper_oz", 1.0)),
                temp_rise_c=float(n.get("temp_rise_c", 10.0)),
            )
            for n in p_raw.get("nets", [])
        ]
        pcb = PcbSpec(
            board_width_mm=float(p_raw.get("board_width_mm", 50.0)),
            board_height_mm=float(p_raw.get("board_height_mm", 35.0)),
            thickness_mm=float(p_raw.get("thickness_mm", 1.6)),
            layers=int(p_raw.get("layers", 2)),
            min_trace_mm=float(p_raw.get("min_trace_mm", 0.15)),
            min_clearance_mm=float(p_raw.get("min_clearance_mm", 0.15)),
            mounting_holes=holes,
            components=components,
            nets=nets,
            pin_map={str(k): str(v) for k, v in p_raw.get("pin_map", {}).items()},
        )

    enclosure: EnclosureSpec | None = None
    if isinstance(data.get("enclosure"), dict):
        e_raw = data["enclosure"]
        enclosure = EnclosureSpec(
            enabled=bool(e_raw.get("enabled", True)),
            wall_thickness_mm=float(e_raw.get("wall_thickness_mm", 2.0)),
            clearance_mm=float(e_raw.get("clearance_mm", 1.0)),
            inner_height_mm=float(e_raw.get("inner_height_mm", 12.0)),
            material=str(e_raw.get("material", "PETG")),
            ventilation_slots=bool(e_raw.get("ventilation_slots", True)),
            standoff_height_mm=float(e_raw.get("standoff_height_mm", 3.0)),
            power_dissipation_w=float(e_raw.get("power_dissipation_w", 0.0)),
            ambient_c=float(e_raw.get("ambient_c", 25.0)),
            max_internal_c=float(e_raw.get("max_internal_c", 70.0)),
        )

    return HardwareSpec(
        name=str(data["name"]),
        version=str(data.get("version", "0.1.0")),
        summary=str(data.get("summary", "")),
        silicon=silicon,
        pcb=pcb,
        enclosure=enclosure,
    )


def load_spec(path: str | Path) -> HardwareSpec:
    """Load and parse a YAML or JSON hardware specification file."""
    spec_path = Path(path)
    if not spec_path.exists():
        raise FileNotFoundError(f"Spec file not found: {spec_path}")
    raw = _load_raw_mapping(spec_path)
    return spec_from_dict(raw)
