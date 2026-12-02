#!/usr/bin/env bash
# Run from the host: tools/smoke_readonly.sh
# Uses EVAL_READONLY_TOKEN from the environment, otherwise .env.docker.
# Output order: anonymous list, authenticated list, absent run, write, login.
# Expected: 401/403, 200, 404, 403, 403. 000 means setup/transport failure.
# Never source env files, trace credentials, follow redirects or start services.
set +x
set -euo pipefail

smoke_python="${BASH_SOURCE[0]%/*}/../.venv/bin/python"
if [[ ! -x "$smoke_python" ]]; then
    smoke_python=python3
fi
exec "$smoke_python" -B - "${BASH_SOURCE[0]}" 2>/dev/null <<'PY'
import os
from pathlib import Path
import re
import subprocess
import sys


def main():
    token = os.environ.get("EVAL_READONLY_TOKEN")
    if token is None:
        from dotenv import dotenv_values
        root = Path(sys.argv[1]).resolve().parents[1]
        token = dotenv_values(root / ".env.docker").get("EVAL_READONLY_TOKEN")
    if not token or any(character.isspace() for character in token) or "\x00" in token:
        print("000", flush=True)
        return 1

    # No credential in curl's argv, environment or a temporary file. -q must
    # be first to ignore .curlrc (which could enable tracing/header forwarding).
    child_env = dict(os.environ)
    child_env.pop("EVAL_READONLY_TOKEN", None)
    checks = [
        ("GET", "/api/v1/runs/?limit=1", False, {"401", "403"}),
        ("GET", "/api/v1/runs/?limit=1", True, {"200"}),
        # Positive generated IDs leave this sentinel absent in a normal DB.
        ("GET", "/api/v1/runs/0", True, {"404"}),
        ("POST", "/api/v1/runs/", True, {"403"}),
        ("POST", "/api/v1/auth/login", True, {"403"}),
    ]
    failed = False
    for method, path, authenticated, expected in checks:
        headers = "Authorization: Bearer " + token + "\n" if authenticated else ""
        command = [
            "curl", "-q", "--silent", "--noproxy", "*", "--proto", "=http",
            "--connect-timeout", "3", "--max-time", "10",
            "--output", "/dev/null", "--write-out", "%{http_code}",
            "--request", method, "--header", "@-",
        ]
        if method == "POST":
            # Invalid creation/login bodies remain harmless if the guard breaks.
            headers += "Content-Type: application/json\n"
            command += ["--data-raw", "{}"]
        command.append("http://127.0.0.1:80" + path)
        try:
            completed = subprocess.run(
                command, input=headers.encode("utf-8"), stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, env=child_env, timeout=15,
            )
            raw = completed.stdout.decode("ascii", errors="replace").strip()
            code = raw if re.fullmatch(r"[1-5][0-9]{2}", raw) else "000"
            failed |= completed.returncode != 0 or code not in expected
        except (OSError, subprocess.TimeoutExpired):
            code = "000"
            failed = True
        print(code, flush=True)
    return int(failed)


try:
    exit_code = main()
except Exception:
    print("000", flush=True)
    exit_code = 1
raise SystemExit(exit_code)
PY
