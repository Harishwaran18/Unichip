# Verification Matrix

Every check UniChip runs, the code it emits, and the tool that produces it.

Two modes are reported:

- **`static_preflight`** — pure Python, always runs, no dependencies.
- **`eda_binary`** — wraps a real tool. If the binary is missing the check is
  reported as **SKIPPED** with `tool_available=false`. It is never reported as
  passing.

`unichip run --strict` promotes every warning to a blocking finding.

---

## 1. RTL structure — `rtl_static_analyzer`

| Code | Severity | Meaning |
| :--- | :--- | :--- |
| `RTL001` | error | RTL file not found |
| `RTL002` | error | No `module` declaration |
| `RTL003` | error | `module` / `endmodule` count mismatch |
| `RTL004` | error | `begin` / `end` count mismatch |
| `RTL005` | error | Blocking `=` inside a clocked `always` block |
| `RTL006` | error | Module name does not match the spec |
| `RTL007` | error | A spec port is missing from the module |
| `RTL008` | error | Signal driven from more than one `always` block |
| `RTL009` | warning | Combinational `case` without `default` (latch risk) |
| `RTL010` | error | Output port declared but never driven |

## 2. RTL tools

| Tool | Stage | Failure code | Notes |
| :--- | :--- | :--- | :--- |
| Verilator 5 | `lint` | `VERILATOR_EXIT` | `--lint-only -Wall -Wno-fatal`; warnings recorded, errors block |
| Icarus Verilog | `sim` | `IVERILOG`, `SIM_FAIL` | Compiles and runs the self-checking testbench |
| Yosys | `synth` | `YOSYS_FAIL` | Writes `*_synth.v`, parses `cell_count` and `chip_area` |
| OpenSTA | `sta` | `STA_WNS` | Requires `--liberty` or `UNICHIP_LIBERTY` |

## 3. PCB electrical rules — `pcb_netlist_verifier`

| Code | Stage | Meaning |
| :--- | :--- | :--- |
| `ERC001` | erc | Net has fewer than two nodes |
| `ERC002` | erc | Node is not `REF.PIN` |
| `ERC003` | erc | Net references an unknown component |
| `ERC004` | erc | Component does not declare that pin |
| `ERC005` | erc | IC without marked decoupling (warning) |
| `ERC006` | erc | Duplicate reference designator |

## 4. PCB layout rules

| Code | Stage | Meaning |
| :--- | :--- | :--- |
| `DRC001` | drc | Trace narrower than `min_trace_mm` |
| `DRC002` | drc | Courtyard violates the 0.5 mm board-edge clearance |
| `DRC003` | drc | Courtyard collision between two components |
| `DRC004` | drc | Component overlaps a mounting hole |
| `DRC005` | drc | Trace too narrow for its current, per IPC-2221 |
| `DRC006` | drc | Less than 0.5 mm of web between two mounting holes |

`DRC005` uses the IPC-2221B curve fit implemented in
`unichip/spec/physics.py`:

```text
A[mil²] = (I / (k · ΔT^0.44))^(1/0.725)      k = 0.048 external, 0.024 internal
width   = A / (copper_oz · 1.378 mil) · 0.0254 mm
```

Reference point: 1 A, 1 oz, 10 °C rise → 0.300 mm.

## 5. PCB tool

| Tool | Stage | Failure code |
| :--- | :--- | :--- |
| `kicad-cli` | `drc` | `KICAD_DRC` |

## 6. Co-Design Bus

| Code | Domain | Severity | Meaning |
| :--- | :--- | :--- | :--- |
| `SI001` | silicon | error | `clock_mhz` not positive |
| `SI002` | silicon | warning | PDK outside the open set |
| `SI003` | silicon | error | Duplicate port |
| `SI004` | silicon | error | Invalid port direction |
| `SI005` | silicon | error | Port width < 1 |
| `PCB001` | pcb | error | Non-positive board dimension |
| `PCB002` | pcb | warning | Unusual layer count |
| `PCB003` | pcb | error | Mounting hole outside the board |
| `MCAD001` | enclosure | error | Invalid wall thickness or clearance |
| `CD001` | co_design | error | `pin_map` targets an unknown net |
| `CD002` | co_design | error | `pin_map` targets an unknown port |
| `CD003` | co_design | error | Port/net voltage domains differ by > 0.35 V |
| `CD004` | co_design | error | Enclosure shorter than the PCB stack |
| `CD005` | co_design | error | Thermal budget exceeded |
| `CD006` | co_design | warning | Thermal margin under 10 °C |

Thermal model (`CD005` / `CD006`):

```text
A_surface = 2·(w·d + w·h + d·h)
ΔT        = P / (h · A)        h = 5 W/m²K natural convection
T_internal = T_ambient + ΔT
```

## 7. 3D geometry — `cad3d_verifier`

| Code | Meaning |
| :--- | :--- |
| `CAD001` | Mesh is not watertight (odd boundary edges) |
| `CAD002` | Outer footprint smaller than PCB + wall + clearance |
| `CAD003` | Mesh volume differs from the analytic shell by more than 2 % |

Volume is computed with the divergence theorem:

```text
V = Σ dot(a, cross(b, c)) / 6
```

and compared with `w·d·h − (w−2t)(d−2t)(h−t)`.

| Tool | Stage | Failure code |
| :--- | :--- | :--- |
| CadQuery | `cad3d` | `CADQUERY_FAIL` |

## 8. Analog — `spice_static_checker`

| Code | Meaning |
| :--- | :--- |
| `SPICE001` | SPICE file not found |
| `SPICE002` | Missing `.end` directive |
| `SPICE003` | No ground node (`0` or `GND`) |
| `NGSPICE_FAIL` | `ngspice` batch run failed |

---

## What a check may not do

- Report `passed=True` for a tool that never ran.
- Hard-code a metric. Every number is parsed from tool output or computed by an
  equation in `unichip/spec/physics.py`.
- Swallow a non-zero exit code without a diagnostic.
