"""UniChip command-line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from unichip import __version__
from unichip.adapters.base import find_tool
from unichip.engine.loop import execute_design_loop
from unichip.generators.pcb import export_fabrication_outputs
from unichip.providers.base import ProviderError, select_provider
from unichip.spec.co_design import validate_co_design
from unichip.spec.schema import load_spec

_TOOLCHAIN = [
    ("verilator", "RTL lint (--lint-only -Wall)"),
    ("iverilog", "RTL + testbench simulation"),
    ("vvp", "Simulation runtime"),
    ("yosys", "Logic synthesis + cell/area metrics"),
    ("sta", "OpenSTA static timing analysis"),
    ("ngspice", "Analog SPICE simulation"),
    ("kicad-cli", "PCB DRC + Gerber/drill export"),
    ("python3-cadquery", "B-Rep enclosure STEP export"),
]

_EXAMPLE_SPEC = """name: pwm_led
version: 0.1.0
summary: 8-bit PWM LED controller with a 2-layer carrier board and PETG enclosure.

silicon:
  module_name: pwm_led
  clock_mhz: 50
  clock_port: clk
  reset_port: rst_n
  reset_active_low: true
  target_pdk: sky130
  template: pwm_ctrl
  description: 8-bit PWM generator with enable and duty-cycle inputs.
  ports:
    - name: enable
      direction: input
      width: 1
      voltage_v: 3.3
    - name: duty
      direction: input
      width: 8
      voltage_v: 3.3
    - name: pwm_out
      direction: output
      width: 1
      voltage_v: 3.3

pcb:
  board_width_mm: 40
  board_height_mm: 30
  thickness_mm: 1.6
  layers: 2
  min_trace_mm: 0.15
  min_clearance_mm: 0.2
  mounting_holes:
    - x_mm: 3.5
      y_mm: 3.5
      drill_mm: 3.2
    - x_mm: 36.5
      y_mm: 3.5
      drill_mm: 3.2
    - x_mm: 3.5
      y_mm: 26.5
      drill_mm: 3.2
    - x_mm: 36.5
      y_mm: 26.5
      drill_mm: 3.2
  components:
    - ref: U1
      value: PWM_CTRL
      footprint: QFN-8
      x_mm: 12
      y_mm: 15
      width_mm: 8
      height_mm: 8
      max_z_mm: 2.0
      pins: ["1", "2", "3", "4", "5", "6", "7", "8"]
      is_ic: true
      has_decoupling: true
    - ref: C1
      value: 100nF
      footprint: "0603"
      x_mm: 12
      y_mm: 22
      width_mm: 2
      height_mm: 1.2
      max_z_mm: 0.6
      pins: ["1", "2"]
    - ref: R1
      value: 330R
      footprint: "0603"
      x_mm: 26
      y_mm: 15
      width_mm: 2
      height_mm: 1.2
      max_z_mm: 0.6
      pins: ["1", "2"]
    - ref: D1
      value: LED_GREEN
      footprint: "0805"
      x_mm: 32
      y_mm: 15
      width_mm: 2.4
      height_mm: 1.6
      max_z_mm: 1.2
      pins: ["1", "2"]
    - ref: J1
      value: HEADER_1x6
      footprint: PinHeader_1x06
      x_mm: 33
      y_mm: 21
      width_mm: 5
      height_mm: 5
      max_z_mm: 2.5
      pins: ["1", "2", "3", "4", "5", "6"]
  nets:
    - name: VCC
      nodes: ["U1.1", "C1.1", "J1.1"]
      is_power: true
      voltage_v: 3.3
      trace_width_mm: 0.5
    - name: GND
      nodes: ["U1.2", "C1.2", "D1.2", "J1.2"]
      is_power: true
      voltage_v: 0.0
      trace_width_mm: 0.5
    - name: PWM
      nodes: ["U1.3", "R1.1"]
      voltage_v: 3.3
    - name: LED_A
      nodes: ["R1.2", "D1.1"]
      voltage_v: 3.3
    - name: EN
      nodes: ["U1.4", "J1.3"]
      voltage_v: 3.3
    - name: DUTY
      nodes: ["U1.5", "J1.4"]
      voltage_v: 3.3
    - name: CLK
      nodes: ["U1.6", "J1.5"]
      voltage_v: 3.3
    - name: RST
      nodes: ["U1.7", "J1.6"]
      voltage_v: 3.3
  pin_map:
    enable: EN
    duty: DUTY
    pwm_out: PWM
    clk: CLK
    rst_n: RST

enclosure:
  enabled: true
  wall_thickness_mm: 2.0
  clearance_mm: 1.0
  inner_height_mm: 12.0
  material: PETG
  ventilation_slots: true
  standoff_height_mm: 3.0
"""


def _color(text: str, code: str, enabled: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if enabled else text


def _status(passed: bool, use_color: bool) -> str:
    return _color("PASS", "32;1", use_color) if passed else _color("FAIL", "31;1", use_color)


def _display_path(path: str | Path) -> str:
    """Shorten a path to cwd-relative when it lives inside the working tree."""
    candidate = Path(path)
    try:
        return str(candidate.relative_to(Path.cwd()))
    except ValueError:
        return str(candidate)


def _print_report(report, use_color: bool, out_dir: Path) -> None:
    print(f"\nUniChip sign-off — {report.project_name}")
    print("=" * 60)
    for result in report.results:
        if not result.tool_available:
            mark = _color("SKIP", "33", use_color)
        else:
            mark = _status(result.passed, use_color)
        metrics = ", ".join(f"{k}={v}" for k, v in result.metrics.items())
        print(f"  [{mark}] {result.tool_name:<22} {result.stage:<7} {metrics}")
    print("-" * 60)
    print(
        f"  iterations={report.iterations}  provider={report.provider}  "
        f"checks={len(report.executed_checks)}  skipped={len(report.skipped_checks)}  "
        f"duration={report.duration_s:.2f}s"
    )
    print(f"  verdict: {_status(report.passed, use_color)}")
    for note in report.notes:
        print(f"  note: {note}")
    errors = [d for r in report.results for d in r.diagnostics if d.severity == "error"]
    if errors:
        print("\n  blocking diagnostics:")
        for d in errors[:20]:
            print(f"   - [{d.code}] {d.message}")
    print("\n  artifacts:")
    for key, path in report.artifacts.items():
        print(f"   - {key:<18} {_display_path(path)}")
    print(f"\n  full report: {_display_path(out_dir / 'REPORT.md')}")


def _cmd_run(args: argparse.Namespace) -> int:
    spec = load_spec(args.spec)
    try:
        provider = select_provider(args.provider)
    except ProviderError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    report = execute_design_loop(
        spec,
        Path(args.out),
        max_iterations=args.max_iterations,
        provider=provider,
        liberty_path=args.liberty,
        strict=args.strict,
    )
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        _print_report(report, sys.stdout.isatty(), Path(args.out))
    return 0 if report.passed else 1


def _cmd_validate(args: argparse.Namespace) -> int:
    spec = load_spec(args.spec)
    issues = validate_co_design(spec)
    errors = [i for i in issues if i.severity == "error"]
    if args.json:
        print(json.dumps([i.__dict__ for i in issues], indent=2))
    else:
        if not issues:
            print(f"{spec.name}: co-design validation clean.")
        for issue in issues:
            print(f"[{issue.severity.upper():<7}] {issue.code} ({issue.domain}): {issue.message}")
    return 0 if not errors else 1


def _cmd_doctor(args: argparse.Namespace) -> int:
    use_color = sys.stdout.isatty()
    print(f"UniChip {__version__} toolchain status\n")
    print(f"  {'TOOL':<20} {'STATUS':<10} PURPOSE")
    print(f"  {'-' * 20} {'-' * 10} {'-' * 44}")
    available = 0
    for name, purpose in _TOOLCHAIN:
        if name == "python3-cadquery":
            try:
                import cadquery  # noqa: F401

                found, label = True, "installed"
            except ImportError:
                found, label = False, "missing"
        else:
            found = find_tool(name) is not None
            label = "installed" if found else "missing"
        available += int(found)
        mark = _color(label, "32" if found else "33", use_color)
        print(f"  {name:<20} {mark:<19} {purpose}")
    print(
        f"\n  {available}/{len(_TOOLCHAIN)} tools available. "
        "Missing tools are skipped, not simulated — reports mark them SKIPPED."
    )
    print("  Static pre-flight checks (RTL, ERC/DRC, STL manifold) always run.")
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.directory)
    target.mkdir(parents=True, exist_ok=True)
    spec_path = target / "hardware.yaml"
    if spec_path.exists() and not args.force:
        print(f"error: {spec_path} already exists (use --force to overwrite)", file=sys.stderr)
        return 2
    spec_path.write_text(_EXAMPLE_SPEC, encoding="utf-8")
    (target / "README.md").write_text(
        "# Hardware project\n\n"
        "1. Edit `hardware.yaml` (silicon ports, PCB placement, enclosure).\n"
        "2. `unichip validate hardware.yaml`\n"
        "3. `unichip run hardware.yaml -o build`\n\n"
        "Generated artifacts land in `build/`, with `build/REPORT.md` as the sign-off record.\n",
        encoding="utf-8",
    )
    print(f"Created {spec_path} and {target / 'README.md'}")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    result = export_fabrication_outputs(Path(args.pcb), Path(args.out))
    if not result["available"]:
        print(f"error: {result['reason']}. Install KiCad 7+ to export Gerbers.", file=sys.stderr)
        return 2
    if not result["ok"]:
        print("kicad-cli export failed:", file=sys.stderr)
        print(result["log"], file=sys.stderr)
        return 1
    print(f"Exported {len(result['outputs'])} files to {args.out}:")
    for name in result["outputs"]:
        print(f"  - {name}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="unichip",
        description="Autonomous, physics-verified hardware engineering for VLSI, PCB, and 3D CAD.",
    )
    parser.add_argument("--version", action="version", version=f"unichip {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Generate, verify, and repair a hardware design.")
    run.add_argument("spec", help="Path to a YAML/JSON hardware specification.")
    run.add_argument("-o", "--out", default="build", help="Output directory (default: build).")
    run.add_argument("--max-iterations", type=int, default=4, help="Repair loop budget.")
    run.add_argument("--provider", default="auto", help="auto | offline | openai | anthropic.")
    run.add_argument("--liberty", default=None, help="Liberty file for OpenSTA sign-off.")
    run.add_argument("--json", action="store_true", help="Emit the machine-readable report.")
    run.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings as blocking so only a zero-warning run signs off.",
    )
    run.set_defaults(func=_cmd_run)

    validate = sub.add_parser("validate", help="Validate a spec against the Co-Design Bus.")
    validate.add_argument("spec")
    validate.add_argument("--json", action="store_true")
    validate.set_defaults(func=_cmd_validate)

    doctor = sub.add_parser("doctor", help="Show which EDA/CAD tools are available.")
    doctor.set_defaults(func=_cmd_doctor)

    init = sub.add_parser("init", help="Scaffold a new hardware project.")
    init.add_argument("directory", nargs="?", default=".")
    init.add_argument("--force", action="store_true")
    init.set_defaults(func=_cmd_init)

    export = sub.add_parser("export", help="Export Gerbers/drill/placement from a .kicad_pcb.")
    export.add_argument("pcb")
    export.add_argument("-o", "--out", default="fab")
    export.set_defaults(func=_cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"error: invalid specification: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
