"""Validate smoke status handling and credential transport without live services."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
TOKEN = "test-only-smoke-credential-" + "a" * 40


@pytest.fixture
def smoke(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    script = tools / "smoke_readonly.sh"
    script.write_bytes((ROOT / "tools/smoke_readonly.sh").read_bytes())
    # Use the project virtualenv, including its dotenv dependency.
    (tmp_path / ".venv").symlink_to(Path(sys.prefix))
    binaries = tmp_path / "bin"
    binaries.mkdir()
    fake_curl = binaries / "curl"
    fake_curl.write_text(f"#!{sys.executable}\n" + """
import json
import os
from pathlib import Path
import sys

log = Path(os.environ['FAKE_CURL_LOG'])
entries = json.loads(log.read_text()) if log.exists() else []
index = len(entries)
entries.append({'argv': sys.argv[1:], 'headers': sys.stdin.read(),
                'environment_token': os.environ.get('EVAL_READONLY_TOKEN')})
log.write_text(json.dumps(entries))
if str(index) == os.environ.get('FAKE_CURL_FAIL_AT'):
    print(entries[-1]['headers'], file=sys.stderr)
    print('000', end='')
    sys.exit(7)
print(json.loads(os.environ['FAKE_CURL_CODES'])[index], end='')
""")
    fake_curl.chmod(0o700)
    log = tmp_path / "curl.json"
    environment = dict(os.environ)
    environment.update({
        "PATH": str(binaries) + os.pathsep + os.environ.get("PATH", ""),
        "EVAL_READONLY_TOKEN": TOKEN,
        "FAKE_CURL_LOG": str(log),
        "FAKE_CURL_CODES": json.dumps([401, 200, 404, 403, 403]),
    })

    def run(**overrides):
        values = environment | overrides
        values = {key: value for key, value in values.items() if value is not None}
        return subprocess.run(
            ["bash", "-x", str(script)], cwd=tmp_path, env=values, capture_output=True,
            text=True, timeout=20,
        )

    return run, log, tmp_path


@pytest.mark.parametrize("anonymous", [401, 403])
def test_success_codes_and_stdin_headers_only(smoke, anonymous):
    run, log, _ = smoke
    codes = [anonymous, 200, 404, 403, 403]
    result = run(FAKE_CURL_CODES=json.dumps(codes))
    assert result.returncode == 0
    assert result.stdout == "".join(f"{code}\n" for code in codes)
    assert TOKEN not in result.stdout + result.stderr
    assert result.stderr.strip() == "+ set +x"
    calls = json.loads(log.read_text())
    assert len(calls) == 5
    for index, call in enumerate(calls):
        args = call["argv"]
        assert TOKEN not in json.dumps(args)
        assert call["environment_token"] is None
        assert args[0] == "-q"
        assert args[args.index("--header") + 1] == "@-"
        assert args[args.index("--noproxy") + 1] == "*"
        assert args[-1].startswith("http://127.0.0.1:80/api/v1/")
        assert "--location" not in args
        if index == 0:
            assert call["headers"] == ""
        else:
            assert call["headers"].startswith("Authorization: Bearer " + TOKEN + "\n")
        if index >= 3:
            assert args[args.index("--request") + 1] == "POST"
            assert args[args.index("--data-raw") + 1] == "{}"
    assert calls[2]["argv"][-1].endswith("/runs/0")
    assert calls[4]["argv"][-1].endswith("/auth/login")


@pytest.mark.parametrize("index,bad_code", [(0, 200), (1, 401), (2, 200), (3, 422), (4, 200)])
def test_every_status_mismatch_fails(smoke, index, bad_code):
    run, _, _ = smoke
    codes = [401, 200, 404, 403, 403]
    codes[index] = bad_code
    result = run(FAKE_CURL_CODES=json.dumps(codes))
    assert result.returncode != 0
    assert result.stdout.splitlines() == list(map(str, codes))
    assert TOKEN not in result.stdout + result.stderr


def test_curl_failure_never_echoes_headers(smoke):
    run, _, _ = smoke
    result = run(FAKE_CURL_FAIL_AT="1")
    assert result.returncode != 0
    assert result.stdout.splitlines() == ["401", "000", "404", "403", "403"]
    assert TOKEN not in result.stdout + result.stderr


def test_unexpected_curl_output_is_redacted(smoke):
    run, _, _ = smoke
    result = run(FAKE_CURL_CODES=json.dumps([401, TOKEN, 404, 403, 403]))
    assert result.returncode != 0
    assert result.stdout.splitlines() == ["401", "000", "404", "403", "403"]
    assert TOKEN not in result.stdout + result.stderr


def test_dotenv_fallback_parses_without_sourcing(smoke):
    run, log, root = smoke
    (root / ".env.docker").write_text(f'EVAL_READONLY_TOKEN="{TOKEN}"\nUNUSED=$(touch must-not-exist)\n')
    result = run(EVAL_READONLY_TOKEN=None)
    assert result.returncode == 0
    assert TOKEN not in result.stdout + result.stderr
    assert TOKEN in json.loads(log.read_text())[1]["headers"]
    assert not (root / "must-not-exist").exists()


@pytest.mark.parametrize("value", ["", TOKEN + "\r\nX-Injected: yes"])
def test_missing_or_unsafe_token_fails_before_curl(smoke, value):
    run, log, _ = smoke
    result = run(EVAL_READONLY_TOKEN=value)
    assert result.returncode != 0
    assert result.stdout == "000\n"
    assert TOKEN not in result.stdout + result.stderr
    assert not log.exists()


def test_missing_environment_and_dotenv_token_fails_before_curl(smoke):
    run, log, _ = smoke
    result = run(EVAL_READONLY_TOKEN=None)
    assert result.returncode != 0
    assert result.stdout == "000\n"
    assert not log.exists()
