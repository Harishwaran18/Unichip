<div align="center">

# ⚡ UniChip

### Autonomous, verification-first hardware engineering for **VLSI Silicon, PCB Layout & 3D CAD**

*Turn a hardware specification into verified RTL, a routed board outline, and a watertight enclosure — with every claim checked by a real EDA/CAD tool.*

[![CI](https://github.com/Harishwaran18/Unichip/actions/workflows/ci.yml/badge.svg)](https://github.com/Harishwaran18/Unichip/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-3776AB.svg)](pyproject.toml)
[![Tests](https://img.shields.io/badge/tests-90%20passing-brightgreen.svg)](tests)
[![Domains](https://img.shields.io/badge/Domains-VLSI%20%7C%20PCB%20%7C%203D%20CAD-8A2BE2.svg)](#the-three-unified-engines)
[![PRs Welcome](https://img.shields.io/badge/PRs-Welcome-brightgreen.svg)](CONTRIBUTING.md)

[Quickstart](#-quickstart) • [How It Works](#-how-it-works) • [Engines](#-the-three-unified-engines) • [Verification](#-verification-matrix) • [Benchmarks](#-benchmarks) • [CLI](#-cli-reference) • [Architecture](docs/ARCHITECTURE.md) • [Verification Matrix](docs/verification.md) • [Roadmap](ROADMAP.md) • [Contributing](#-contributing)

</div>

---

## 🌍 Why UniChip?

Chip and board design is locked behind fragmented EDA tooling, cryptic Tcl scripts, fragile timing constraints, and a steep learning curve across **VLSI**, **PCB engineering**, and **3D mechanical design**. General-purpose coding agents generate plausible text and hope it compiles — but in hardware a single unverified pin, setup violation, or DRC error ruins real silicon.

**UniChip is a closed-loop, solver-in-the-loop engineering engine.** Every artifact is treated as an unverified hypothesis until a deterministic tool signs it off:

- RTL must pass lint, simulation, and synthesis.
- A netlist must pass ERC/DRC before copper exists.
- An enclosure must be a closed 2-manifold that actually fits the board.

When a check fails, the structured diagnostic is fed back into the repair engine — not a raw log dump.

---

## 🚀 Quickstart

```bash
git clone https://github.com/Harishwaran18/Unichip.git
cd Unichip
python -m pip install -e ".[dev]"

# 1. See which EDA/CAD tools this machine has
unichip doctor

# 2. Scaffold a new hardware project
unichip init my_chip
cd my_chip

# 3. Generate → verify → auto-repair
unichip run hardware.yaml -o build
```

Real output from `unichip run examples/pwm_led.yaml -o build/pwm_led` on a machine with Verilator, Icarus Verilog, Yosys, and CadQuery installed:

```text
UniChip sign-off — pwm_led
============================================================
  [PASS] rtl_static_analyzer    lint    lines=23, modules=1, always_blocks=1
  [PASS] verilator              lint
  [PASS] iverilog               sim
  [PASS] yosys                  synth   cell_count=66
  [PASS] pcb_netlist_verifier   drc     components=5, nets=8, board_area_mm2=1200.0, max_required_trace_mm=0.15
  [SKIP] kicad-cli              drc
  [PASS] cad3d_verifier         cad3d   triangles=68, boundary_edges=0, size_x_mm=46.0, size_y_mm=36.0,
                                        size_z_mm=14.0, volume_mm3=7056.0, expected_volume_mm3=7056.0, volume_error_pct=0.0
  [PASS] cadquery               cad3d
------------------------------------------------------------
  iterations=1  provider=offline-template  checks=7  skipped=1  duration=3.44s
  verdict: PASS

  artifacts:
   - rtl                build/pwm_led/silicon/pwm_led.sv
   - testbench          build/pwm_led/silicon/tb_pwm_led.sv
   - sdc                build/pwm_led/silicon/pwm_led.sdc
   - sta_script         build/pwm_led/silicon/pwm_led.sta.tcl
   - pcb                build/pwm_led/pcb/pwm_led.kicad_pcb
   - netlist            build/pwm_led/pcb/pwm_led.netlist.json
   - bom                build/pwm_led/pcb/pwm_led.bom.csv
   - pick_and_place     build/pwm_led/pcb/pwm_led.pos.csv
   - pinout             build/pwm_led/pcb/pwm_led.pinout.md
   - cadquery_script    build/pwm_led/cad/pwm_led_enclosure.py
   - stl                build/pwm_led/cad/pwm_led_enclosure.stl
   - enclosure_notes    build/pwm_led/cad/pwm_led_enclosure.md
  full report: build/pwm_led/REPORT.md
```

Missing tools are reported as **SKIPPED**, never faked. The pure-Python pre-flight checks (RTL structure, ERC/DRC, STL manifold) always run, so UniChip is useful on a bare laptop and strict on a full EDA workstation.

---

## 🧠 How It Works

```mermaid
flowchart TD
    A["hardware.yaml<br/>spec + constraints"] --> B["Co-Design Bus<br/>cross-domain validation"]
    B --> C{"Spec valid?"}
    C -- no --> X["Blocking report<br/>(no artifacts written)"]
    C -- yes --> D["Generators"]
    D --> E["Silicon<br/>SystemVerilog + TB + SDC"]
    D --> F["PCB<br/>KiCad board + netlist + BOM"]
    D --> G["3D CAD<br/>CadQuery script + STL"]

    E --> H["Verilator · Icarus · Yosys · OpenSTA"]
    F --> I["ERC/DRC · kicad-cli"]
    G --> J["STL manifold · envelope · CadQuery"]

    H --> K{"Clean?"}
    I --> K
    J --> K
    K -- "no: structured diagnostics" --> L["Repair engine<br/>deterministic rules → LLM fallback"]
    L --> D
    K -- yes --> M["REPORT.md + report.json<br/>+ manufacturing artifacts"]
```

The loop is bounded (`--max-iterations`, default 4) and every iteration is recorded in `report.json`.

---

## ⚙️ The Three Unified Engines

### 1. 🔬 Silicon & VLSI Engine — `Spec → RTL → verified netlist`
- Deterministic SystemVerilog templates: `pwm_ctrl`, `alu`, `uart_tx`, `spi_master`, plus a generic registered-output fallback and a `custom` LLM mode.
- Self-checking testbenches generated with real assertions (`$fatal` on mismatch).
- SDC constraints and an OpenSTA sign-off script (`--liberty` / `UNICHIP_LIBERTY`).
- Verification: `rtl_static_analyzer` (module/port conformance, blocking assignments in clocked logic, multiple drivers, latch-prone `case`, undriven outputs), `verilator --lint-only -Wall`, `iverilog` + `vvp`, `yosys` with cell/area metrics, `OpenSTA` when a Liberty file is supplied.

### 2. 🔌 PCB Engine — `Spec → netlist → KiCad board`
- Code-first s-expression `.kicad_pcb` generation: Edge.Cuts outline, placed footprints, pads with net assignments, mounting holes.
- Deterministic ERC/DRC pre-flight: floating nets, unknown components/pins, duplicate references, missing decoupling, board-edge violations, courtyard collisions, mounting-hole overlaps, drill-to-drill web, and **IPC-2221 trace sizing from the current each net carries**.
- Manufacturing data: `kicad-cli` Gerber/drill/placement export (`unichip export`), BOM, pick-and-place CSV, chip-to-board pinout map.

### 3. 🧊 3D Mechanical Engine — `Spec → enclosure`
- Parametric **CadQuery** script (open-top shell, wall/floor thickness, mounting holes, ventilation slots) exporting STEP/STL.
- Dependency-free **watertight STL** generator (68-triangle closed 2-manifold) so geometry can be verified without a CAD kernel.
- Checks: closed-manifold validation, outer footprint ≥ board + wall + clearance, vertical stack headroom, and **mesh volume against the analytic shell volume** (divergence theorem, 2% tolerance).

---

## ✅ Verification Matrix

| Check | Tool | What it proves | When the tool is missing |
| :--- | :--- | :--- | :--- |
| RTL structure & spec conformance | built-in analyzer | module/ports match spec, no blocking assignments in clocked logic, one driver per signal, no latch-prone `case`, every output driven | always runs |
| RTL lint | `verilator -Wall` | width, unused, style, syntax issues | SKIPPED |
| Functional simulation | `iverilog` + `vvp` | self-checking testbench passes | SKIPPED |
| Synthesis + PPA metrics | `yosys` | design synthesizes; cell count/area reported | SKIPPED |
| Static timing | `OpenSTA` | WNS/TNS on a gate-level netlist | SKIPPED unless `--liberty` |
| Electrical rule check | built-in ERC | every net has ≥2 valid pins; no floating nets | always runs |
| Layout rule check | built-in DRC | edge clearance, courtyard collisions, hole overlap, trace width, drill web | always runs |
| Current capacity | built-in DRC | trace width ≥ IPC-2221 minimum for its current, copper weight, and allowed rise | always runs |
| Thermal budget | Co-Design Bus | enclosure surface area vs dissipation, internal temperature estimate | always runs |
| PCB DRC | `kicad-cli` | KiCad's own rule deck | SKIPPED |
| Analog netlist sanity | built-in SPICE checker | `.end` present, ground reference exists | always runs |
| Enclosure manifold | built-in STL verifier | closed 2-manifold, correct envelope | always runs |
| Enclosure volume | built-in STL verifier | mesh volume equals the analytic shell volume | always runs |
| B-Rep export | `cadquery` | STEP/STL produced by a real CAD kernel | SKIPPED |

---

## 📊 Benchmarks

`make bench` runs every example through the full loop and writes
[`benchmarks/results.md`](benchmarks/results.md) and `results.json`. The table
below is the checked-in snapshot, produced with the offline provider:

| Design | Verdict | Iters | Seconds | Yosys cells | Parts | Nets | IPC width (mm) | STL volume (mm³) | Volume err (%) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| pcb_repair_demo | PASS | 2 | 0.00 | — | 5 | 5 | — | — | — |
| power_rail_2a | PASS | 2 | 0.19 | 1 | 2 | 2 | 0.781 | — | — |
| pwm_led | PASS | 1 | 3.59 | 66 | 5 | 8 | 0.15 | 7056.0 | 0.0 |
| spi_sensor_hub | PASS | 1 | 2.14 | 170 | 3 | 8 | 0.15 | 7702.0 | 0.0 |
| uart_console | PASS | 1 | 0.21 | 164 | — | — | — | — | — |

A dash means the check did not run for that design (no PCB, no enclosure, or no
current declared). Numbers are parsed from tool output or computed by
`unichip/spec/physics.py`; none are hard-coded.

---

## 🐳 Reproducible Environment

The container pins the open EDA toolchain (Verilator, Icarus, Yosys) so a
result reproduces on any machine:

```bash
docker build -t unichip:dev .
docker run --rm -v "$PWD:/work" -w /work unichip:dev run examples/pwm_led.yaml -o build/pwm_led
```

Add `--build-arg WITH_CADQUERY=1` for the STEP/STL kernel. `pre-commit install`
runs ruff plus YAML/JSON and whitespace checks before each commit.

---

## 🖥️ CLI Reference

```text
unichip run <spec.yaml> [-o DIR] [--max-iterations N] [--provider auto|offline|openai|anthropic]
                        [--liberty FILE] [--strict] [--json]
unichip validate <spec.yaml> [--json]
unichip doctor
unichip init [DIR] [--force]
unichip export <board.kicad_pcb> [-o DIR]
unichip --version
```

- `run` exits `0` only when every executed check passes.
- `--strict` promotes warnings to blocking findings, so only a zero-warning run signs off.
- `validate` performs Co-Design Bus checks without generating artifacts.
- `doctor` prints the toolchain status table.
- `export` wraps `kicad-cli` for Gerbers, drill files, and placement data.

LLM providers are optional and dependency-free. `auto` uses `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` when present and otherwise falls back to the deterministic offline template provider, so runs are reproducible without a key.

---

## 📦 Example Designs

| Spec | Shows |
| :--- | :--- |
| [`examples/pwm_led.yaml`](examples/pwm_led.yaml) | Full stack: PWM RTL + 2-layer board + vented enclosure |
| [`examples/uart_console.yaml`](examples/uart_console.yaml) | Silicon-only UART transmitter |
| [`examples/spi_sensor_hub.yaml`](examples/spi_sensor_hub.yaml) | SPI master + board + enclosure with pin-map sync |
| [`examples/pcb_repair_demo.yaml`](examples/pcb_repair_demo.yaml) | Intentionally broken board that the repair loop fixes in 2 iterations |
| [`examples/power_rail_2a.yaml`](examples/power_rail_2a.yaml) | 2 A rail declared at 0.25 mm; the loop widens it to 0.782 mm per IPC-2221 |

```bash
for spec in examples/*.yaml; do unichip run "$spec" -o "build/$(basename "$spec" .yaml)"; done
```

### Python API

```python
from pathlib import Path
from unichip.engine import execute_design_loop
from unichip.spec import load_spec

spec = load_spec("examples/pwm_led.yaml")
report = execute_design_loop(spec, Path("build"), max_iterations=4)
print(report.passed, report.iterations)
print(report.to_markdown())
```

---

## 🗂️ Repository Layout

```text
unichip/
├── spec/            # HardwareSpec schema, Co-Design Bus, physics.py
├── adapters/        # Verilator, Icarus, Yosys, OpenSTA, KiCad, ngspice, STL
├── generators/      # RTL/TB/SDC, KiCad PCB/BOM, CadQuery/STL
├── engine/          # Generate → Verify → Repair loop + repair rules
├── providers/       # OpenAI / Anthropic / offline template providers
└── cli.py           # `unichip` command line
examples/            # Runnable hardware specifications
tests/               # 90 unit + integration tests
scripts/benchmark.py # Reproducible PPA table
benchmarks/          # Checked-in results.md / results.json
docs/ARCHITECTURE.md # Technical blueprint
docs/verification.md # Every diagnostic code and its source
Dockerfile           # Pinned open EDA toolchain
```

---

## 🗺️ Roadmap

- [x] **Phase 0 — Vision, architecture, open-source foundation**
- [x] **Phase 1 — Autonomous silicon verification loop (MVP)**
  - Typed spec schema with YAML/JSON loading and a zero-dependency parser
  - Deterministic RTL + self-checking testbench + SDC generation
  - Verilator / Icarus / Yosys / OpenSTA adapters with structured diagnostics
  - Error-driven repair loop with bounded iterations
- [x] **Phase 2 — PCB engine and chip-to-board sync**
  - Code-first KiCad board, netlist, BOM, placement, and pinout generation
  - ERC/DRC pre-flight with deterministic auto-repair
  - `kicad-cli` fabrication export
- [x] **Phase 3 — 3D CAD co-design**
  - CadQuery enclosure script + watertight STL verification
  - Vertical-stack and envelope checks across PCB ↔ enclosure
- [ ] **Phase 4 — Full RTL-to-GDSII and analog**
  - OpenLane 2 / OpenROAD GDSII flow (SKY130 / GF180MCU / IHP SG13G2)
  - Closed-loop `ngspice` analog sizing (adapter already present)
  - Multi-agent Pareto exploration over PPA
- [ ] **Phase 5 — Visual hardware studio and open IP library**
  - Waveform / PCB / STEP viewers
  - Community-contributed verified hardware blocks

---

## 🤝 Contributing

Contributions are welcome across silicon, PCB, CAD, agents, and docs. Read [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), then:

```bash
make dev
pre-commit install   # optional, runs ruff + hygiene hooks
make lint
make test
make bench           # refresh benchmarks/results.md
```

Two project rules matter most:

1. **Never fake a pass.** Adapters must report real exit codes and parsed diagnostics.
2. **Pin your tools.** Benchmarks record tool versions and exact commands for reproducibility.

---

## 📄 License

Apache License 2.0 with explicit patent protection — see [LICENSE](LICENSE).

<div align="center">

**Chip design shouldn't belong to a closed club.**

</div>
