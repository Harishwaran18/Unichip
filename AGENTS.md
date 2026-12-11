# AGENTS.md — repository guide

UniChip is a Python 3.10+ package that generates and verifies hardware artifacts
(RTL, KiCad boards, 3D enclosures) from a YAML/JSON specification.

## Commands

```bash
python -m pip install -e ".[dev]"   # editable install with pytest/ruff/PyYAML
make lint                            # ruff check + ruff format --check
make test                            # pytest (90 tests)
make bench                           # benchmarks/results.md + results.json
make run                             # run every examples/*.yaml into build/
unichip doctor                       # show installed EDA/CAD tools
```

## Layout

- `unichip/spec/` — dataclasses + YAML/JSON loader + Co-Design Bus + physics.py
- `unichip/adapters/` — deterministic tool wrappers returning `VerificationResult`
- `unichip/generators/` — artifact writers (RTL/TB/SDC, KiCad/BOM, CadQuery/STL)
- `unichip/engine/` — generate → verify → repair loop and repair rules
- `unichip/providers/` — optional OpenAI/Anthropic providers, offline default
- `tests/` — pytest suite; EDA-dependent tests skip when binaries are absent
- `scripts/benchmark.py` — runs every example and writes `benchmarks/results.{md,json}`

## Conventions

- Adapters must report real exit codes and parsed diagnostics. Missing tools return
  `tool_available=False`, `passed=True`, and the report renders them as SKIPPED.
- Generation is deterministic. Do not add randomness; LLM output is optional and
  only used for `template: custom`.
- New templates require: an entry in `_TEMPLATE_PORTS`, port-only RTL, a
  self-checking stimulus block, a test, and an example spec.
- New diagnostics use stable codes (`RTL00x`, `ERC00x`, `DRC00x`, `CD00x`, `SPICE00x`,
  `CAD00x`) and, when possible, a `suggestion`. Every code is listed in
  `docs/verification.md`.
- Numeric rules live in `unichip/spec/physics.py` with a published source and a
  unit test against a reference point (e.g. IPC-2221: 1 A, 1 oz, 10 C -> 0.300 mm).
- `unichip run --strict` turns warnings into blocking findings; tests cover both modes.
- `build/` and all generated artifacts are git-ignored.

## Verification order

`RtlStaticAnalyzer` → Verilator → Icarus → Yosys → OpenSTA (only with a Liberty file)
→ PCB ERC/DRC → kicad-cli → STL manifold → CadQuery.
