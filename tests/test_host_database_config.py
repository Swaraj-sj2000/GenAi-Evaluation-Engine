import importlib.util
from pathlib import Path

import pytest
from sqlalchemy.engine import URL


path = Path(__file__).resolve().parents[1] / "tools/check_host_database.py"
spec = importlib.util.spec_from_file_location("check_host_database", path)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def urls(**changes):
    docker = URL.create("postgresql", username="eval_user", password="test-secret:@/?", host="db", port=5432, database="eval_db")
    host = docker.set(drivername="postgresql+psycopg2", host="127.0.0.1", port=5434, **changes)
    return host.render_as_string(hide_password=False), docker.render_as_string(hide_password=False)


@pytest.mark.parametrize("field,value", [
    ("username", "evaluser"), ("database", "evaldb"), ("password", "different-private-secret"),
])
def test_host_container_credential_drift_is_refused_without_values(field, value):
    host, docker = urls(**{field: value})
    with pytest.raises(checker.DatabaseConfigError) as exc:
        checker.validate_urls(host, docker)
    assert field in str(exc.value)
    assert value not in str(exc.value)
    assert "test-secret" not in str(exc.value)


def test_equivalent_encoded_credentials_and_different_drivers_are_valid():
    host, docker = urls()
    result = checker.validate_urls(host, docker)
    assert result.drivername == "postgresql+psycopg2"
    assert result.password == "test-secret:@/?"


@pytest.mark.parametrize("host,docker", [
    (None, None),
    ("invalid-private-connection-string", "postgresql://db"),
    ("postgresql://u:p@localhost:5433/d", "postgresql://u:p@db:5432/d"),
    ("postgresql://u:p@127.0.0.1:5434/d", "postgresql://u:p@other:5432/d"),
    ("sqlite:////tmp/test.db", "postgresql://u:p@db:5432/d"),
])
def test_invalid_or_wrong_database_endpoints_are_refused(host, docker):
    with pytest.raises(checker.DatabaseConfigError) as exc:
        checker.validate_urls(host, docker)
    assert "private-connection-string" not in str(exc.value)


@pytest.fixture
def config_files(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("database_url", raising=False)
    host, docker = urls()
    host_file = tmp_path / ".env"
    docker_file = tmp_path / ".env.docker"
    host_file.write_text(f"DATABASE_URL='{host}'\n")
    docker_file.write_text(f"DATABASE_URL='{docker}'\n")
    return ["--host-env", str(host_file), "--docker-env", str(docker_file)]


def test_default_check_does_not_connect(config_files, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail("Offline configuration check must not connect")
    monkeypatch.setattr(checker, "create_engine", forbidden)
    assert checker.main(config_files) == 0
    output = capsys.readouterr()
    assert "identity matches" in output.out
    assert "test-secret" not in output.out + output.err


def test_environment_override_drift_blocks_probe(config_files, monkeypatch, capsys):
    host, _ = urls(password="private-shell-password")
    monkeypatch.setenv("DATABASE_URL", host)
    monkeypatch.setattr(checker, "probe_database", lambda *args: pytest.fail("Probe must not run on drift"))
    assert checker.main(config_files + ["--probe"]) == 1
    output = capsys.readouterr()
    assert "password" in output.err
    assert "private-shell-password" not in output.err + output.out


def test_probe_executes_only_select_one_with_readonly_transactions(monkeypatch):
    calls = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def execute(self, statement):
            calls.append(str(statement))
            return self

        def scalar_one(self):
            return 1

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            calls.append("disposed")

    def engine_factory(url, **options):
        assert options["echo"] is False
        assert options["hide_parameters"] is True
        assert options["connect_args"]["options"] == "-c default_transaction_read_only=on"
        return Engine()

    monkeypatch.setattr(checker, "create_engine", engine_factory)
    host, docker = urls()
    checker.probe_database(checker.validate_urls(host, docker))
    assert calls == ["SELECT 1", "disposed"]


@pytest.mark.parametrize("error", [RuntimeError("private-driver-connection-details"), ModuleNotFoundError("private-module-details")])
def test_probe_errors_are_redacted(error, monkeypatch):
    def fail(*args, **kwargs):
        raise error
    monkeypatch.setattr(checker, "create_engine", fail)
    with pytest.raises(checker.DatabaseConfigError) as exc:
        checker.probe_database(None)
    assert "private-" not in str(exc.value)
