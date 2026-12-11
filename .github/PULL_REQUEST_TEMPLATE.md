## What changed and why

<!-- One or two sentences. Link the issue this closes. -->

Closes #

## Evidence

<!-- Real output, not claims. Paste the command and the result. -->

```text
$ unichip run examples/<name>.yaml -o build/<name>
  verdict: PASS
```

## Checklist

- [ ] `make lint` passes
- [ ] `make test` passes
- [ ] New behaviour has a test that exercises real code paths
- [ ] New diagnostics have a stable code and, where possible, a `suggestion`
- [ ] No hard-coded metrics, mocked tools, or generated artifacts committed
- [ ] Docs updated when user-facing behaviour changed
