# jaios-verify

Read-only G0 verification checks for JAIOS. Minimal and useful: one Python file, standard library only, no dependencies, no modifications, no secret values in output.

This is a prototype of the M0.1 `VerificationResult` contract. Later it becomes a `jaios-core verify` command; the JSON shape stays.

## Run it

From your workstation (WSL2 or wherever the workspace lives):

```bash
python3 jaios_verify.py list

python3 jaios_verify.py g0 \
  --workspace ~/path/to/local-workspace \
  --compose ~/path/to/local-workspace \
  --proxy-url https://your-production-chat-endpoint \
  --mcp-url https://your-mcp-endpoint \
  --repo JenR8ed/jaios-agentic-core \
  --out g0-verification.json
```

Every flag is optional. A check without its input reports `MANUAL` with instructions instead of guessing. Run a subset with `--only G0-2,G0-5`.

## What each check does

| ID | Check | How |
|---|---|---|
| G0-1 | No hardcoded secrets in compose files | Scans for secret-shaped assignments; reports file, line, key name only, never the value |
| G0-2 | No privileged Docker access | Flags Docker socket mounts, host networking, `privileged: true` |
| G0-3 | Unauth LLM proxy disabled | Unauthenticated POST to `--proxy-url`, expects 503 |
| G0-4 | No credential files in workspace | Filename scan only, contents never read; `.env.example` etc. allowed |
| G0-5 | Git credential storage hardened | Fails on plaintext `credential.helper=store` or wildcard `safe.directory` |
| G0-6 | Repo locked down | Branch protection + secret scanning via your local `gh` auth, read-only |
| G0-7 | MCP write surface contained | Unauthenticated POST to `--mcp-url`, expects 401/403 |

Some things no script can verify: that previously exposed credentials were actually rotated, that per-role credentials are scoped, that destructive MCP ops are disabled. Those appear as `owner_confirmation_needed` in the evidence. Confirm them explicitly when you send the result back.

## Output and logging

The script prints a human summary, then a `VerificationResult` JSON document with `correlation_id`, timestamp, per-check status and evidence, `redacted: true`, and an `evidence_hash`. Paste the JSON back to Muse (Koda) and it gets logged against the G0 checklist and threat model status. Or commit `g0-verification.json` to the repo as the evidence artifact.

Exit codes: `0` all pass, `1` at least one fail, `3` no fails but manual verification remains. Useful in CI later.

## Safety

- Read-only: no file, config, or remote state is modified.
- Secret values are never printed, logged, or hashed into evidence.
- Credential files are detected by name; contents are never opened.
- Network requests go only to URLs you pass, unauthenticated, one POST each.
- The `gh` check uses your existing local GitHub auth read-only; the script never sees or prints the token.
