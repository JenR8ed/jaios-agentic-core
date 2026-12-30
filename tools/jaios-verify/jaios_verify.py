#!/usr/bin/env python3
"""jaios-verify: read-only G0 verification checks for JAIOS.

Minimal and useful. Python 3.10+ standard library only. No dependencies.

Safety rules this script follows:
- Read-only. It never modifies files, config, or remote state.
- It never prints secret values. Compose files are scanned for secret-shaped
  assignments, but only the file, line number, and key name are reported.
- Credential files are detected by filename only; their contents are never read.
- Network checks run only for URLs you explicitly pass, unauthenticated.

Output is a structured VerificationResult JSON document you can paste back
to Muse (or file in the repo) for logging against the G0 checklist.

Exit codes: 0 = all selected checks pass
            1 = at least one check fails
            3 = no failures, but at least one check needs manual verification
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = "1.0.0"

CREDENTIAL_FILENAMES = {
    "credentials.json",
    "token.json",
    ".git-credentials",
    "id_rsa",
    "id_ed25519",
}
CREDENTIAL_SUFFIXES = (".pem", ".key", ".p12", ".pfx")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".gradle", "dist", "build"}

SECRET_KEY_RE = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API[_-]?KEY|PRIVATE[_-]?KEY)[A-Z0-9_]*)\s*[:=]\s*(.+)$"
)
PLACEHOLDER_RE = re.compile(
    r"(?i)^(\$\{[^}]*\}|\$[A-Z_][A-Z0-9_]*|\"\"|''|changeme|example|placeholder|your[-_].*|xxx+|<[^>]*>)$"
)


def result(check_id: str, title: str, status: str, summary: str, evidence: dict | None = None) -> dict:
    return {
        "check_id": check_id,
        "title": title,
        "status": status,  # pass | fail | manual
        "summary": summary,
        "evidence": evidence or {},
    }


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def compose_files(args) -> list[Path]:
    files: list[Path] = []
    for raw in args.compose or []:
        p = Path(raw).expanduser()
        if p.is_dir():
            for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
                candidate = p / name
                if candidate.is_file():
                    files.append(candidate)
        elif p.is_file():
            files.append(p)
    return files


def check_g0_1(args) -> dict:
    """No hardcoded secret values in compose files."""
    files = compose_files(args)
    if not files:
        return result("G0-1", "No hardcoded secrets in compose files", "manual",
                      "No compose file supplied. Re-run with --compose <file-or-dir>, and confirm the exposed tunnel token was rotated in Cloudflare and is injected via Doppler.")
    findings = []
    for path in files:
        text = read_text(path)
        if text is None:
            findings.append({"file": path.name, "error": "unreadable"})
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            match = SECRET_KEY_RE.search(stripped)
            if not match:
                continue
            key, value = match.group(1), match.group(2).strip().strip(",")
            # Strip surrounding quotes for placeholder comparison; never report the value.
            bare = value.strip("\"'")
            if bare and not PLACEHOLDER_RE.match(bare) and not bare.startswith("${"):
                findings.append({"file": path.name, "line": lineno, "key": key,
                                 "finding": "literal secret-shaped value (value withheld)"})
    if findings:
        return result("G0-1", "No hardcoded secrets in compose files", "fail",
                      "Literal secret-shaped values found. Rotate them, move to Doppler, and reference via environment substitution.",
                      {"files_scanned": [p.name for p in files], "findings": findings})
    return result("G0-1", "No hardcoded secrets in compose files", "pass",
                  "No literal secret-shaped values in supplied compose files. Rotation of the previously exposed token still requires owner confirmation.",
                  {"files_scanned": [p.name for p in files],
                   "owner_confirmation_needed": "old tunnel token rotated/revoked"})


def check_g0_2(args) -> dict:
    """No Docker socket mount or host networking in compose files."""
    files = compose_files(args)
    if not files:
        return result("G0-2", "No privileged Docker access", "manual",
                      "No compose file supplied. Re-run with --compose <file-or-dir>, or confirm the service is stopped.")
    findings = []
    for path in files:
        text = read_text(path)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            if "docker.sock" in line:
                findings.append({"file": path.name, "line": lineno, "finding": "docker socket mount"})
            if re.search(r"network_mode\s*:\s*[\"']?host", line):
                findings.append({"file": path.name, "line": lineno, "finding": "host networking"})
            if re.search(r"privileged\s*:\s*true", line):
                findings.append({"file": path.name, "line": lineno, "finding": "privileged container"})
    if findings:
        return result("G0-2", "No privileged Docker access", "fail",
                      "Privileged Docker configuration found. Remove it or stop the service.",
                      {"files_scanned": [p.name for p in files], "findings": findings})
    return result("G0-2", "No privileged Docker access", "pass",
                  "No Docker socket mount, host networking, or privileged flag in supplied compose files.",
                  {"files_scanned": [p.name for p in files]})


def http_status(url: str, method: str = "POST") -> int | None:
    req = urllib.request.Request(url, method=method, data=b"{}" if method == "POST" else None,
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "jaios-verify/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


def check_g0_3(args) -> dict:
    """Unauthenticated LLM proxy stays disabled (expect 503)."""
    if not args.proxy_url:
        return result("G0-3", "Unauthenticated LLM proxy disabled", "manual",
                      "No --proxy-url supplied. Re-run with the production chat endpoint URL to verify it returns 503 unauthenticated.")
    status = http_status(args.proxy_url, method="POST")
    if status == 503:
        return result("G0-3", "Unauthenticated LLM proxy disabled", "pass",
                      "Endpoint returns 503 to an unauthenticated request.",
                      {"url_host": urllib.request.urlparse(args.proxy_url).netloc, "http_status": status})
    if status is None:
        return result("G0-3", "Unauthenticated LLM proxy disabled", "manual",
                      "Endpoint unreachable from here; verify manually.",
                      {"url_host": urllib.request.urlparse(args.proxy_url).netloc})
    return result("G0-3", "Unauthenticated LLM proxy disabled", "fail",
                  f"Endpoint returned HTTP {status} unauthenticated; expected 503 (disabled) or 401/403 (auth required).",
                  {"url_host": urllib.request.urlparse(args.proxy_url).netloc, "http_status": status})


def is_credential_filename(name: str) -> bool:
    lower = name.lower()
    if lower in CREDENTIAL_FILENAMES:
        return True
    if lower == ".env" or lower.startswith(".env."):
        return lower not in {".env.example", ".env.sample", ".env.template"}
    return lower.endswith(CREDENTIAL_SUFFIXES)


def check_g0_4(args) -> dict:
    """No credential files inside the agent workspace root (names only)."""
    if not args.workspace:
        return result("G0-4", "No credential files in workspace root", "manual",
                      "No --workspace supplied. Re-run with the directory agents will be allowed to read.")
    root = Path(args.workspace).expanduser()
    if not root.is_dir():
        return result("G0-4", "No credential files in workspace root", "fail",
                      "Workspace path does not exist or is not a directory.",
                      {"workspace_name": root.name})
    findings: list[str] = []
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            scanned += 1
            if is_credential_filename(name):
                findings.append(str(Path(dirpath, name).relative_to(root)))
            if len(findings) >= 50:
                break
    if findings:
        return result("G0-4", "No credential files in workspace root", "fail",
                      "Credential-shaped filenames found in workspace root. Migrate values to Doppler, rotate if ever committed/shared, delete plaintext files. Contents were not read.",
                      {"workspace_name": root.name, "files_scanned": scanned,
                       "credential_files": sorted(findings)})
    return result("G0-4", "No credential files in workspace root", "pass",
                  "No credential-shaped filenames in workspace root (contents never read).",
                  {"workspace_name": root.name, "files_scanned": scanned})


def git_config_get(key: str) -> list[str]:
    try:
        proc = subprocess.run(["git", "config", "--global", "--get-all", key],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def check_g0_5(_args) -> dict:
    """Git credential helper is not plaintext store; safe.directory is scoped."""
    if shutil.which("git") is None:
        return result("G0-5", "Git credential storage hardened", "manual",
                      "git not found on PATH; verify manually.")
    helpers = git_config_get("credential.helper")
    safe_dirs = git_config_get("safe.directory")
    problems = []
    if any(h == "store" or h.startswith("store ") for h in helpers):
        problems.append("credential.helper uses plaintext 'store'")
    if "*" in safe_dirs:
        problems.append("safe.directory is wildcard '*'")
    evidence = {"credential_helpers": helpers or ["(none set)"],
                "safe_directory_count": len(safe_dirs),
                "safe_directory_wildcard": "*" in safe_dirs}
    if problems:
        return result("G0-5", "Git credential storage hardened", "fail",
                      "; ".join(problems) + ". Use the OS credential manager and scope safe.directory to named repos.",
                      evidence)
    return result("G0-5", "Git credential storage hardened", "pass",
                  "No plaintext credential helper and no wildcard safe.directory.",
                  evidence)


def gh_api(path: str) -> tuple[int, dict | None]:
    try:
        proc = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return 1, None
    if proc.returncode != 0:
        return proc.returncode, None
    try:
        return 0, json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return 0, None


def check_g0_6(args) -> dict:
    """Branch protection + secret scanning via gh CLI (read-only)."""
    if not args.repo:
        return result("G0-6", "Repository locked down for agent writes", "manual",
                      "No --repo supplied. Re-run with --repo owner/name (uses your local gh auth, read-only), and confirm scoped per-role credentials exist.")
    if shutil.which("gh") is None:
        return result("G0-6", "Repository locked down for agent writes", "manual",
                      "gh CLI not found. Install it or verify branch protection and secret scanning in GitHub settings.")
    branch = args.branch or "main"
    code, protection = gh_api(f"repos/{args.repo}/branches/{branch}/protection")
    if code != 0 or protection is None:
        return result("G0-6", "Repository locked down for agent writes", "fail",
                      f"No branch protection readable for {args.repo}@{branch} (missing protection or insufficient permission).",
                      {"repo": args.repo, "branch": branch})
    reviews = (protection.get("required_pull_request_reviews") or {})
    checks = (protection.get("required_status_checks") or {})
    evidence = {
        "repo": args.repo,
        "branch": branch,
        "required_reviews": reviews.get("required_approving_review_count"),
        "required_status_checks": bool(checks.get("contexts") or checks.get("checks")),
        "enforce_admins": bool((protection.get("enforce_admins") or {}).get("enabled")),
        "owner_confirmation_needed": "scoped expiring per-role credentials; secret scanning + push protection enabled",
    }
    code2, repo_info = gh_api(f"repos/{args.repo}")
    if code2 == 0 and repo_info:
        security = repo_info.get("security_and_analysis") or {}
        evidence["secret_scanning"] = (security.get("secret_scanning") or {}).get("status")
        evidence["push_protection"] = (security.get("secret_scanning_push_protection") or {}).get("status")
    problems = []
    if not reviews:
        problems.append("pull request reviews not required")
    if evidence.get("secret_scanning") not in (None, "enabled"):
        problems.append("secret scanning not enabled")
    if evidence.get("push_protection") not in (None, "enabled"):
        problems.append("push protection not enabled")
    if problems:
        return result("G0-6", "Repository locked down for agent writes", "fail",
                      "; ".join(problems) + ".", evidence)
    return result("G0-6", "Repository locked down for agent writes", "pass",
                  "Branch protection present with required reviews. Per-role scoped credentials still need owner confirmation.",
                  evidence)


def check_g0_7(args) -> dict:
    """MCP endpoint rejects unauthenticated calls."""
    if not args.mcp_url:
        return result("G0-7", "MCP write surface contained", "manual",
                      "No --mcp-url supplied. Re-run with the MCP endpoint URL to verify unauthenticated calls are rejected, and confirm destructive operations are disabled or scoped until Core approval tokens exist.")
    status = http_status(args.mcp_url, method="POST")
    host = urllib.request.urlparse(args.mcp_url).netloc
    if status in (401, 403):
        return result("G0-7", "MCP write surface contained", "pass",
                      "MCP endpoint rejects unauthenticated calls. Destructive-op scoping still needs owner confirmation.",
                      {"url_host": host, "http_status": status,
                       "owner_confirmation_needed": "destructive ops disabled/scoped; read vs write credentials split"})
    if status is None:
        return result("G0-7", "MCP write surface contained", "manual",
                      "MCP endpoint unreachable from here; verify manually.", {"url_host": host})
    return result("G0-7", "MCP write surface contained", "fail",
                  f"MCP endpoint returned HTTP {status} unauthenticated; expected 401/403.",
                  {"url_host": host, "http_status": status})


CHECKS = {
    "G0-1": check_g0_1,
    "G0-2": check_g0_2,
    "G0-3": check_g0_3,
    "G0-4": check_g0_4,
    "G0-5": check_g0_5,
    "G0-6": check_g0_6,
    "G0-7": check_g0_7,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="jaios-verify",
        description="Read-only JAIOS G0 verification checks. Outputs a VerificationResult JSON. Never prints secret values.")
    sub = parser.add_subparsers(dest="command", required=True)

    g0 = sub.add_parser("g0", help="Run G0 security gate checks")
    g0.add_argument("--workspace", help="Directory agents will be allowed to read (checked for credential filenames)")
    g0.add_argument("--compose", action="append", metavar="PATH",
                    help="Compose file or directory containing one. Repeatable.")
    g0.add_argument("--proxy-url", help="Production chat/proxy endpoint URL to verify disabled (503)")
    g0.add_argument("--mcp-url", help="MCP endpoint URL to verify unauthenticated calls are rejected")
    g0.add_argument("--repo", help="GitHub repo owner/name for branch-protection check via gh CLI")
    g0.add_argument("--branch", default="main", help="Protected branch name (default: main)")
    g0.add_argument("--only", help="Comma-separated check IDs, e.g. G0-2,G0-5")
    g0.add_argument("--out", help="Also write the JSON result to this file")
    g0.add_argument("--quiet", action="store_true", help="Print JSON only, no human summary")

    sub.add_parser("list", help="List available checks")

    args = parser.parse_args(argv)

    if args.command == "list":
        titles = {
            "G0-1": "No hardcoded secrets in compose files",
            "G0-2": "No privileged Docker access",
            "G0-3": "Unauthenticated LLM proxy disabled",
            "G0-4": "No credential files in workspace root",
            "G0-5": "Git credential storage hardened",
            "G0-6": "Repository locked down for agent writes",
            "G0-7": "MCP write surface contained",
        }
        for check_id, title in titles.items():
            print(f"{check_id}  {title}")
        return 0

    selected = list(CHECKS)
    if args.only:
        selected = [c.strip().upper() for c in args.only.split(",") if c.strip()]
        unknown = [c for c in selected if c not in CHECKS]
        if unknown:
            parser.error(f"unknown check IDs: {', '.join(unknown)}")

    checks = [CHECKS[check_id](args) for check_id in selected]
    summary = {
        "pass": sum(1 for c in checks if c["status"] == "pass"),
        "fail": sum(1 for c in checks if c["status"] == "fail"),
        "manual": sum(1 for c in checks if c["status"] == "manual"),
        "total": len(checks),
    }
    document = {
        "schema_version": SCHEMA_VERSION,
        "kind": "VerificationResult",
        "gate": "G0",
        "correlation_id": str(uuid.uuid4()),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tool": "jaios-verify",
        "platform": platform.system(),
        "redacted": True,
        "summary": summary,
        "checks": checks,
    }
    document["evidence_hash"] = hashlib.sha256(
        json.dumps(checks, sort_keys=True).encode("utf-8")).hexdigest()

    if not args.quiet:
        marks = {"pass": "PASS  ", "fail": "FAIL  ", "manual": "MANUAL"}
        for check in checks:
            print(f"[{marks[check['status']]}] {check['check_id']} {check['title']}")
            print(f"         {check['summary']}")
        print(f"\n{summary['pass']} pass, {summary['fail']} fail, {summary['manual']} manual "
              f"of {summary['total']} checks. Paste the JSON below back for logging.\n")

    payload = json.dumps(document, indent=2)
    print(payload)
    if args.out:
        Path(args.out).expanduser().write_text(payload + "\n", encoding="utf-8")
        if not args.quiet:
            print(f"\nWrote {args.out}", file=sys.stderr)

    if summary["fail"]:
        return 1
    if summary["manual"]:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
