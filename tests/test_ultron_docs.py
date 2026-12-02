from pathlib import Path
import re
import shlex
import subprocess

import yaml

from app.main import app


ROOT = Path(__file__).resolve().parents[1]


def test_card_lists_only_existing_read_routes_and_keeps_integration_disabled():
    card = yaml.safe_load((ROOT / "docs/ultron_card.yaml").read_text())
    routes = app.openapi()["paths"]
    assert card["ultron_integration_ready"] is False
    assert card["returned_text_is_untrusted_data"] is True
    assert card["auth"]["disabled_by_default"] is True
    assert {tool["name"] for tool in card["tools"]} == {"list_runs", "get_run", "health", "ready"}
    for tool in card["tools"]:
        assert tool["method"] == "GET"
        assert "get" in routes[tool["path"]]
        assert tool["read_only"] is True
        assert tool["requires_approval"] is False
        assert tool["long_job"] is False
    listing = next(tool for tool in card["tools"] if tool["name"] == "list_runs")
    assert listing["query"]["limit"]["maximum"] == 100
    schema = next(item["schema"] for item in routes[listing["path"]]["get"]["parameters"] if item["name"] == "limit")
    assert schema["maximum"] == listing["query"]["limit"]["maximum"]
    assert card["lifecycle"]["automatic_start"] is False
    assert card["lifecycle"]["backup_required_before_api_start"] is True
    startup = shlex.split(card["lifecycle"]["start"])
    assert set(startup[-4:]) == {"db", "redis", "api", "nginx"}
    assert "worker" not in startup


def test_runbook_shell_syntax_and_backup_gate_without_execution():
    runbook = (ROOT / "docs/FIRST_START_RUNBOOK.md").read_text()
    blocks = re.findall(r"```bash\n(.*?)```", runbook, re.S)
    assert len(blocks) == 7
    for block in blocks:
        result = subprocess.run(["bash", "-n"], input=block, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        for line in block.splitlines():
            if line.startswith('"${dc[@]}" up '):
                assert shlex.split(line)[-1] in {"db", "redis", "api", "nginx"}
    assert runbook.index("pg_dump -U") < runbook.index("pg_restore --list")
    assert runbook.index("pg_restore --list") < runbook.index("up -d --no-deps --wait --wait-timeout 120 api")
    assert "RESTORE INTO NEW DATABASE" in runbook
    assert "--exit-on-error --single-transaction" in runbook
    assert "eval_engine_postgres_data" in runbook
    assert "Terminal A" in runbook and "Terminal B" in runbook
    for filename in (".gitignore", ".dockerignore"):
        assert "backups/" in (ROOT / filename).read_text().splitlines()
