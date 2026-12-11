# Contributing to UniChip

Thanks for helping make **VLSI, PCB, and 3D mechanical design** autonomous, verifiable, and open.

---

## 🌟 Ways to contribute

1. **Silicon / VLSI adapters** — Verilator, Icarus, Yosys, OpenSTA, OpenROAD, OpenLane, Magic, KLayout, ngspice.
2. **PCB tooling** — netlist/schematic generation, `kicad-cli` ERC/DRC, SI/PI checks, Gerber validation.
3. **3D CAD co-design** — CadQuery/build123d scripts, thermal models, clearance and STEP validation.
4. **Repair strategies** — new deterministic fixes, better diagnostic parsing, multi-agent exploration.
5. **Examples, benchmarks, and docs** — reference designs, tutorials, reproducible PPA results.

---

## 🛠️ Development setup

```bash
git clone https://github.com/Harishwaran18/Unichip.git
cd Unichip
python -m pip install -e ".[dev]"

# optional: real EDA toolchain
sudo apt-get install -y iverilog verilator yosys
unichip doctor          # shows what is available

make lint               # ruff check + format check
make test               # pytest
make run                # run every example into build/
make bench              # refresh benchmarks/results.md
```

Optional pre-commit hooks (ruff, YAML/JSON validity, whitespace, large files):

```bash
pre-commit install
```

No local toolchain? Build the pinned container:

```bash
docker build -t unichip:dev .
docker run --rm -it -v "$PWD:/work" -w /work unichip:dev bash
```

Tests that need EDA binaries skip automatically when the binaries are absent, so a bare environment still runs the full static suite.

---

## 🧪 What a good change looks like

- **Focused**: one adapter, template, or rule per pull request.
- **Tested**: new behaviour comes with a test in `tests/`. Tests must exercise real code paths — no mocks of the tool under test.
- **Honest**: adapters report the real exit code and parsed diagnostics. Never hard-code a passing metric or swallow a tool failure.
- **Reproducible**: pin tool flags and versions when adding a benchmark or example.
- **Physics over heuristics**: a numeric rule needs a published source. Put the
  equation in `unichip/spec/physics.py`, unit-test it against a known reference
  point, and cite the standard in the docstring.

---

## 🧩 Adding an adapter

```python
from pathlib import Path

from unichip.adapters.base import Diagnostic, VerificationResult, find_tool, run_tool_command


class MyToolAdapter:
    def verify(self, artifact: Path) -> VerificationResult:
        exe = find_tool("mytool")
        if exe is None:
            return VerificationResult(
                tool_name="mytool",
                stage="lint",
                mode="eda_binary",
                passed=True,
                tool_available=False,
                raw_log="mytool not installed on PATH; skipped.",
            )
        rc, out = run_tool_command([exe, "--check", str(artifact)], cwd=artifact.parent)
        diagnostics = [] if rc == 0 else [
            Diagnostic("error", "lint", "MYTOOL_FAIL", out.strip().splitlines()[-1], file=str(artifact))
        ]
        return VerificationResult(
            tool_name="mytool",
            stage="lint",
            mode="eda_binary",
            passed=rc == 0,
            return_code=rc,
            diagnostics=diagnostics,
            raw_log=out,
        )
```

Then register it in `unichip/adapters/__init__.py` and call it from `run_verification_suite()` in `unichip/engine/loop.py`.

---

## 🔬 Adding a verification rule

1. Choose the next free code in its family (`RTL0xx`, `ERC0xx`, `DRC0xx`,
   `CD0xx`, `CAD00x`) and add it to `docs/verification.md`.
2. Emit a `Diagnostic` with `severity`, `stage`, `code`, `message`, and a
   `suggestion` that names the field to change.
3. If the rule is deterministic, add the matching repair in
   `unichip/engine/repair.py` and prove the loop converges in a test.
4. Add a positive and a negative test. Negative tests must assert the code,
   not just `passed is False`.

---

## 📐 Engineering standards

- **Zero unverified claims.** A check either ran and passed, ran and failed, or was skipped — never "assumed passing".
- **Structured diagnostics.** Every failure needs a stable code, a message, and ideally a suggestion.
- **Safe subprocesses.** Use `find_tool()` + `run_tool_command()`; never build shell strings from spec input.
- **Open PDKs only.** Target SKY130, GF180MCU, or IHP SG13G2. Do not submit NDA-restricted PDKs or unlicensed IP.
- **No generated binaries in git.** `*.gds`, `*.vcd`, `*.stl`, `*.step`, Gerbers, and KiCad backups belong in `build/` (already git-ignored).

---

## 🔁 Pull request checklist

- [ ] `make lint` passes
- [ ] `make test` passes (currently 90 tests)
- [ ] New behaviour is covered by a test
- [ ] `unichip run examples/<your>.yaml` produces a clean report (if you added a spec)
- [ ] Docs updated when user-facing behaviour changes
- [ ] No generated artifacts or secrets committed

---

## 📜 License

By contributing, you agree that your work is licensed under the **[Apache License 2.0](LICENSE)**.
