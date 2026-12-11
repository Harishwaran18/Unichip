# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project adheres to [Semantic Versioning](https://semver.org/).

## [0.3.0] - 2026-12-11

### Added

- `unichip/spec/physics.py`: IPC-2221B trace width, DC trace resistance,
  enclosure thermal model, mesh volume, and analytic shell volume.
- `DRC005`: trace width checked against the current it carries (IPC-2221).
- `DRC006`: drill-to-drill web between mounting holes.
- `ERC006`: duplicate reference designators.
- `RTL008`: multiple procedural drivers for one signal.
- `RTL009`: combinational `case` without `default` (warning).
- `RTL010`: output port declared but never driven.
- `CD005` / `CD006`: enclosure thermal budget error and thin-margin warning.
- `CAD003`: STL volume compared with the analytic shell volume.
- `unichip run --strict` promotes warnings to blocking findings.
- `scripts/benchmark.py` and `make bench` produce a reproducible PPA table.
- `docs/verification.md`: every diagnostic code and its source.
- Dockerfile with the open EDA toolchain, pre-commit config, issue forms,
  PR template, release workflow, `SECURITY.md`, `ROADMAP.md`.

### Changed

- Repair engine widens current-carrying traces to the IPC-2221 minimum
  (rounding up, so the repaired net is never marginally undersized).
- The `generic` RTL template now passes through a width-matched input or counts,
  instead of driving constants that synthesised to zero cells.
- `--strict` also blocks co-design warnings, not only tool warnings.
- Reports now record why each repair iteration ran.

### Fixed

- Relative output directories broke every subprocess-based adapter; all paths
  are resolved before changing the working directory.

## [0.2.0]

### Added

- Installable `unichip` package with `run`, `validate`, `doctor`, `init`,
  `export` commands.
- Silicon generator: PWM, ALU, UART-TX, SPI-master templates with self-checking
  testbenches, SDC, and an OpenSTA script.
- PCB generator: KiCad 8 board, netlist, BOM, pick-and-place, chip-to-board
  pinout, fabrication export.
- 3D generator: parametric CadQuery enclosure plus a dependency-free
  watertight STL.
- Verification adapters for Verilator, Icarus, Yosys, OpenSTA, `kicad-cli`,
  ngspice, and CadQuery.
- Deterministic repair loop with JSON and Markdown sign-off reports.
- 68 tests, ruff-clean, GitHub Actions CI across Python 3.10–3.13.
