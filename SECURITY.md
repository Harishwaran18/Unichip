# Security Policy

## Supported versions

| Version | Supported |
| :--- | :--- |
| 0.2.x | yes |
| < 0.2 | no |

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting:

<https://github.com/Harishwaran18/Unichip/security/advisories/new>

Include the affected version (`unichip --version`), a minimal spec, and the
command that triggers the issue. You can expect an acknowledgement within
72 hours.

## Scope

UniChip runs local EDA binaries and generates files. The following are in scope:

- Command injection through a spec field reaching a subprocess.
- Path traversal when writing artifacts outside the output directory.
- A verifier reporting `passed=True` for a check that did not run, or fabricating
  a metric. This is treated as a correctness vulnerability, not just a bug.
- Unsafe deserialisation of a spec file.

## Out of scope

- The security of third-party EDA tools themselves (Verilator, Yosys, KiCad, …).
- Denial of service from deliberately huge specs on your own machine.
- Designs that are electrically unsafe despite passing the checks. UniChip
  verifies against published rules; it is not a substitute for a qualified
  engineer's review before fabrication.
