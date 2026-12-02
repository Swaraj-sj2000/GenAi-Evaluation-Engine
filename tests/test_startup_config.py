"""Check local port isolation without starting containers or opening connections."""

import json
from pathlib import Path
import shutil
import subprocess
from urllib.parse import urlsplit

from dotenv import dotenv_values
import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def compose_services():
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("Docker Compose CLI is required for configuration validation")
    result = subprocess.run(
        [docker, "compose", "-f", str(ROOT / "docker-compose.yml"), "config",
         "--format", "json", "--no-env-resolution", "--no-interpolate"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, "Compose configuration did not validate"
    return json.loads(result.stdout)["services"]


def test_database_published_on_new_loopback_port(compose_services):
    ports = compose_services["db"]["ports"]
    assert len(ports) == 1
    assert ports[0]["host_ip"] == "127.0.0.1"
    assert str(ports[0]["published"]) == "5434"
    assert ports[0]["target"] == 5432


def test_nginx_published_on_loopback_only(compose_services):
    ports = compose_services["nginx"]["ports"]
    assert len(ports) == 1
    assert ports[0]["host_ip"] == "127.0.0.1"
    assert str(ports[0]["published"]) == "80"
    assert ports[0]["target"] == 80


def test_no_other_host_ports_are_published(compose_services):
    for name in ("api", "worker", "redis"):
        assert not compose_services[name].get("ports")
    for service in compose_services.values():
        for port in service.get("ports", []):
            assert str(port["published"]) != "5433"
            assert port["host_ip"] == "127.0.0.1"


def test_host_env_example_matches_compose_database(compose_services):
    values = dotenv_values(ROOT / ".env.example")
    url = urlsplit(values["DATABASE_URL"])
    db_service = compose_services["db"]
    assert url.hostname == "127.0.0.1"
    assert str(url.port) == str(db_service["ports"][0]["published"])
    assert url.path == "/" + db_service["environment"]["POSTGRES_DB"]
    assert url.username == db_service["environment"]["POSTGRES_USER"]
    assert url.password == db_service["environment"]["POSTGRES_PASSWORD"]


def test_docker_env_example_keeps_internal_service_addresses():
    values = dotenv_values(ROOT / ".env.docker.example")
    database = urlsplit(values["DATABASE_URL"])
    redis = urlsplit(values["REDIS_URL"])
    assert (database.hostname, database.port) == ("db", 5432)
    assert (redis.hostname, redis.port) == ("redis", 6379)


def test_readme_documents_local_bindings():
    readme = (ROOT / "README.md").read_text()
    assert "127.0.0.1:5434" in readme
    assert "127.0.0.1:80" in readme
    assert "db:5432" in readme
    assert "localhost:5433" not in readme
