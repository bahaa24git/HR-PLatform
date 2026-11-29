# Northstar custom Semgrep rules

These rules encode the project's binding security and correctness rules (spike rules R-1…R-6, the threat model and AI governance) as CI checks.

Run them from the repository root:

```bash
semgrep --test --metrics=off docs/security/semgrep            # rule self-tests (must be 14/14)
semgrep --metrics=off --config docs/security/semgrep/northstar-python.yaml \
        --config docs/security/semgrep/northstar-frontend.yaml backend frontend
```

Each `*.yaml` file has a fixture with the same name (`*.py`, `*.tsx`). Lines after `# ruleid: <id>` must match; lines after `# ok: <id>` must not.

**Adding a rule:**

- Add positive and negative fixture cases first.
- Use block-style YAML for regexes. Flow-style mappings broke parsing during development.
- Avoid regexes that can match the annotation comments themselves.

When the new repository is created (ADR-0022), these files move to `/.semgrep/` and run in CI as ST-SAST-01 and ST-SAST-02.
