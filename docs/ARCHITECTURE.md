# UniChip Technical Architecture

This document describes how the implemented system works. It covers the specification model, the three generation pipelines, the verification contract, the repair loop, and how to extend the toolchain.

---

## 1. Design principles

1. **Deterministic sign-off over plausible generation.**
   Every generated artifact is an unverified hypothesis until a checker signs it off. No metric in a report is hard-coded; all values come from tool exit codes or parsed tool output.

2. **Structured feedback, not log dumps.**
   Adapters convert tool output into `Diagnostic` records (`severity`, `stage`, `code`, `message`, `file`, `line`, `suggestion`). The repair engine and reports consume those records.

3. **Graceful degradation with honest reporting.**
   If an EDA binary is missing, the result is `tool_available=False` and the report shows `SKIPPED`. Static pre-flight checks always run, so a bare machine still gets meaningful verification.

4. **One specification graph.**
   `HardwareSpec` holds silicon, PCB, and enclosure domains plus the `pin_map` that binds them. Cross-domain checks live in a single validator (`unichip/spec/co_design.py`).

5. **Reproducibility.**
   Generation is deterministic (no randomness), LLM use is optional, and the default provider is offline. The same spec yields byte-identical RTL, board, and STL.

---

## 2. Repository layout

```text
unichip/
├── __init__.py              # public spec exports + version
├── cli.py                   # argparse CLI: run/validate/doctor/init/export
├── spec/
│   ├── schema.py            # dataclasses + YAML/JSON loader (PyYAML optional)
│   ├── co_design.py         # single-domain + cross-domain validation
│   └── physics.py           # IPC-2221, thermal, mesh and shell volume
├── adapters/
│   ├── base.py              # Diagnostic, VerificationResult, find_tool, run_tool_command
│   ├── vlsi.py              # RtlStaticAnalyzer, Verilator, Icarus, Yosys, OpenSTA
│   ├── pcb.py               # PcbNetlistVerifier, KiCadCliAdapter
│   ├── ngspice.py           # SpiceStaticChecker, NgspiceAdapter
│   └── cad3d.py             # verify_stl_watertight, Cad3DVerifier, CadQueryAdapter
├── generators/
│   ├── silicon.py           # RTL, self-checking TB, SDC, STA Tcl
│   ├── pcb.py               # KiCad PCB, netlist, BOM, PnP, pinout, fab export
│   └── cad3d.py             # CadQuery script, watertight STL, notes
├── engine/
│   ├── loop.py              # execute_design_loop + DesignRunReport
│   └── repair.py            # deterministic repair rules + LLM fallback
└── providers/
    └── base.py              # LLMProvider, OpenAI, Anthropic, offline template
```

---

## 3. Specification model

`HardwareSpec` composes three optional domains:

| Type | Purpose | Key fields |
| :--- | :--- | :--- |
| `SiliconSpec` | RTL generation | `module_name`, `clock_mhz`, `clock_port`, `reset_port`, `target_pdk`, `template`, `ports` |
| `PcbSpec` | Board generation | `board_*_mm`, `layers`, `min_trace_mm`, `min_clearance_mm`, `mounting_holes`, `components`, `nets`, `pin_map` |
| `EnclosureSpec` | Enclosure generation | `wall_thickness_mm`, `clearance_mm`, `inner_height_mm`, `standoff_height_mm`, `ventilation_slots` |

Loading:

- `.json` → `json.loads`
- `.yaml` → `yaml.safe_load` when PyYAML is installed, otherwise `_parse_minimal_yaml` (a zero-dependency parser covering the block-style subset UniChip specs use).
- Scalars follow YAML 1.2 semantics where they matter: `0603` stays a string instead of becoming an octal integer.

### Co-Design Bus rules

| Code | Severity | Rule |
| :--- | :--- | :--- |
| `SI001` | error | clock frequency must be positive |
| `SI002` | warning | PDK is outside the open-PDK set |
| `SI003` | error | duplicate port name |
| `SI004` | error | invalid port direction |
| `SI005` | error | port width < 1 |
| `PCB001` | error | non-positive board dimension |
| `PCB002` | warning | unusual layer count |
| `PCB003` | error | mounting hole extends past the board edge |
| `CD001` | error | `pin_map` points at a non-existent net |
| `CD002` | error | `pin_map` references a non-existent silicon port |
| `CD003` | error | port/net voltage domains differ by > 0.35 V |
| `CD004` | error | enclosure inner height < standoff + board + tallest component |
| `CD005` | error | enclosure thermal budget exceeded |
| `CD006` | warning | thermal margin under 10 °C |

Thermal budget: `ΔT = P / (h·A)` with `h = 5 W/m²K` and `A` the outer surface
area of the enclosure. `T_internal = T_ambient + ΔT` is compared with
`max_internal_c`.

Any error short-circuits the run before artifacts are written.

---

## 4. Silicon pipeline

`generate_silicon_artifacts()` writes four files:

1. **RTL** (`<module>.sv`) — one of `pwm_ctrl`, `alu`, `uart_tx`, `spi_master`, `generic`, or LLM-generated `custom`. A template is used only if the spec declares all ports it needs; otherwise generation falls back to the generic registered-output form. This prevents undeclared-identifier bugs in generated RTL.
2. **Testbench** (`tb_<module>.sv`) — drives reset, applies template-specific stimulus, and fails with `$fatal` on a mismatch.
3. **SDC** (`<module>.sdc`) — clock period from `clock_mhz`, 20 % input/output delay.
4. **STA script** (`<module>.sta.tcl`) — OpenSTA Tcl that reads a Liberty file, the synthesized netlist, and the SDC.

Verification order: static analyzer → Verilator lint → Icarus simulation → Yosys synthesis (writes `<module>_synth.v`) → OpenSTA (only when `--liberty` or `UNICHIP_LIBERTY` is set and the netlist exists).

Notes:

- Verilator runs with `-Wall -Wno-fatal`: warnings are recorded but only errors block sign-off.
- The static analyzer additionally rejects multiple procedural drivers (`RTL008`)
  and undriven outputs (`RTL010`), and warns on combinational `case` without
  `default` (`RTL009`).
- `--strict` turns every warning from any check into a blocking finding.
- Yosys metrics (`cell_count`, `chip_area`) are parsed from `stat` output.

---

## 5. PCB pipeline

`generate_pcb_artifacts()` writes:

| Artifact | Content |
| :--- | :--- |
| `<project>.kicad_pcb` | KiCad 8 s-expression: layer stack, Edge.Cuts rectangle, footprints, pads with net IDs, NPTH mounting holes |
| `<project>.netlist.json` | machine-readable netlist, board metadata, and pin map |
| `<project>.bom.csv` | grouped BOM with references |
| `<project>.pos.csv` | pick-and-place coordinates |
| `<project>.pinout.md` | silicon port → PCB net table |

`PcbNetlistVerifier` implements the deterministic ERC/DRC pre-flight:

| Code | Stage | Meaning |
| :--- | :--- | :--- |
| `ERC001` | erc | net has fewer than two nodes |
| `ERC002` | erc | node is not `REF.PIN` |
| `ERC003` | erc | net references an unknown component |
| `ERC004` | erc | component does not declare that pin |
| `ERC005` | erc | IC without marked decoupling (warning) |
| `ERC006` | erc | duplicate reference designator |
| `DRC001` | drc | trace narrower than `min_trace_mm` |
| `DRC002` | drc | courtyard violates 0.5 mm board-edge clearance |
| `DRC003` | drc | courtyard collision between two components |
| `DRC004` | drc | component overlaps a mounting hole |
| `DRC005` | drc | trace narrower than the IPC-2221 requirement for its current |
| `DRC006` | drc | less than 0.5 mm of web between two mounting holes |

`DRC005` uses `ipc2221_width_mm(current_a, copper_oz, temp_rise_c)`:

```text
A[mil²] = (I / (k · ΔT^0.44))^(1/0.725)
width   = A / (copper_oz · 1.378 mil) · 0.0254 mm
```

The same function drives the repair rule, so the repaired trace is always at or
above the computed minimum.

`KiCadCliAdapter` runs `kicad-cli pcb drc --exit-code-violations` when available. `unichip export` wraps Gerber, drill, and placement export.

Routing is intentionally out of scope for this stage: UniChip verifies netlist integrity and placement legality before copper is committed.

---

## 6. 3D enclosure pipeline

`enclosure_dimensions()` derives:

```text
outer_w = board_w + 2 × (wall + clearance)
outer_d = board_h + 2 × (wall + clearance)
outer_h = inner_height + wall
required_stack = standoff_height + board_thickness + max_component_z
```

`generate_enclosure_artifacts()` writes:

1. **CadQuery script** — parametric open-top shell with cavity, mounting-hole bores, and optional ventilation slots; exports STEP/STL when `cadquery` is installed.
2. **ASCII STL** — a dependency-free closed hollow box. The generator subdivides outer walls at the cavity boundary so the top rim shares every edge with exactly two faces. This avoids T-junctions, which is what makes the mesh a true 2-manifold.
3. **Co-design notes** — dimensions, headroom, and the checks performed.

`verify_stl_watertight()` parses ASCII STL, builds an undirected edge histogram, and requires every edge to appear an even number of times. `Cad3DVerifier` additionally enforces the minimum outer footprint.

---

## 7. The repair loop

`execute_design_loop()`:

```text
validate co-design ──error──▶ report, stop
        │ok
        ▼
generate artifacts
        ▼
 ┌─▶ run verification suite
 │      │ all passed ──▶ report, stop
 │      ▼
 │   collect diagnostics
 │      ▼
 │   repair (RTL rules, PCB rules)
 │      │ nothing repaired ──▶ report, stop
 └──────┘ (bounded by max_iterations)
```

Deterministic repair rules:

| Trigger | Action |
| :--- | :--- |
| `RTL005` | convert blocking `=` to non-blocking `<=` on the reported line |
| `RTL008` | not auto-repaired; two drivers need a human decision about intent |
| `RTL004` | insert missing `end` tokens before `endmodule` |
| `RTL003` | append `endmodule` |
| `DRC001` | raise trace width to `min_trace_mm` |
| `DRC005` | raise trace width to the IPC-2221 minimum, rounded up to 1 µm |
| `DRC002` | clamp component centers inside the board-edge margin |
| `DRC003` | push colliding pairs apart along the cheaper axis, then re-clamp |
| `DRC004` | move components radially away from the mounting hole, then re-clamp |

If no deterministic rule applies and a real LLM provider is configured, the RTL repair falls back to a single-shot model call with the structured diagnostics. Provider failures are caught and reported, never raised.

---

## 8. Reporting contract

Every run writes `report.json` and `REPORT.md`:

- `passed`, `iterations`, `provider`, `generated_at`, `duration_s`
- per-check: tool, stage, mode (`static_preflight` or `eda_binary`), availability, return code, diagnostics, metrics, raw log (capped at 4 000 chars)
- co-design issues
- run notes (provider fallbacks, repair decisions, iteration stop reason)
- artifact paths

`report.json` is the machine-readable record; `REPORT.md` is the human sign-off document. Both are deterministic apart from timestamps and duration.

---

## 9. Extending UniChip

### Add a tool adapter

1. Implement a class with a `verify(...)` method returning `VerificationResult`.
2. Locate the binary with `find_tool()`; if absent, return `tool_available=False` and `passed=True`.
3. Parse output into `Diagnostic` records with stable codes.
4. Register the adapter in `unichip/adapters/__init__.py` and call it from `run_verification_suite()`.

### Add a template

1. Add the port contract to `_TEMPLATE_PORTS` in `generators/silicon.py`.
2. Emit synthesizable SystemVerilog that uses only the declared ports.
3. Add a self-checking stimulus block in `_check_block()`.
4. Add a test case in `tests/test_generators.py` and a spec under `examples/`.

### Add a spec field

1. Add the dataclass field with a safe default.
2. Parse it in `spec_from_dict()`.
3. Add a co-design rule if the field can be inconsistent across domains.
4. Add a schema test.

---

## 10. Benchmarking philosophy

To compare against general coding agents, UniChip records:

- **Functional pass rate** on the bundled example suite and, in future, VerilogEval/RTLLM.
- **Zero-ERC/zero-DRC rate** for board generation.
- **PPA metrics** from Yosys (`cell_count`, `chip_area`) and OpenSTA (`WNS`, `TNS`).
- **Iteration count** to reach clean sign-off.

Because the offline provider is deterministic, these numbers are reproducible on any machine with the same tool versions.
