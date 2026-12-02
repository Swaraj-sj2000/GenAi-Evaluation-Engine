"""Validate host/Docker database identity without disclosing connection secrets."""

import argparse
import os
from pathlib import Path
import sys

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


ROOT = Path(__file__).resolve().parents[1]


class DatabaseConfigError(ValueError):
    pass


def validate_urls(host_value, docker_value):
    try:
        host = make_url(host_value)
        docker = make_url(docker_value)
    except Exception:
        raise DatabaseConfigError("Missing or invalid DATABASE_URL; values are redacted.") from None

    if host.get_backend_name() != "postgresql" or docker.get_backend_name() != "postgresql":
        raise DatabaseConfigError("Both database URLs must use PostgreSQL.")
    if (host.host, host.port) != ("127.0.0.1", 5434):
        raise DatabaseConfigError("Host database endpoint must be 127.0.0.1:5434.")
    if (docker.host, docker.port) != ("db", 5432):
        raise DatabaseConfigError("Docker database endpoint must be db:5432.")

    fields = ("username", "password", "database")
    mismatches = [field for field in fields if getattr(host, field) != getattr(docker, field)]
    if mismatches:
        raise DatabaseConfigError("Host/container database settings differ for: " + ", ".join(mismatches) + ". Values are redacted.")
    if any(not getattr(host, field) for field in fields):
        raise DatabaseConfigError("Database username, password and database name must be nonempty.")
    return host


def probe_database(url):
    engine = None
    try:
        engine = create_engine(url, echo=False, hide_parameters=True, connect_args={
            "connect_timeout": 5, "options": "-c default_transaction_read_only=on",
        })
        with engine.connect() as connection:
            if connection.execute(text("SELECT 1")).scalar_one() != 1:
                raise DatabaseConfigError("Unexpected database probe result.")
    except ModuleNotFoundError:
        raise DatabaseConfigError("Configured PostgreSQL driver is not installed in this Python environment.") from None
    except Exception:
        raise DatabaseConfigError("Read-only database connection failed; details are redacted.") from None
    finally:
        if engine is not None:
            engine.dispose()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-env", type=Path, default=ROOT / ".env")
    parser.add_argument("--docker-env", type=Path, default=ROOT / ".env.docker")
    parser.add_argument("--probe", action="store_true", help="Also connect read-only and execute SELECT 1")
    args = parser.parse_args(argv)
    try:
        if not args.host_env.is_file() or not args.docker_env.is_file():
            raise DatabaseConfigError("Both host and Docker environment files must exist.")
        host = dotenv_values(args.host_env).get("DATABASE_URL")
        docker = dotenv_values(args.docker_env).get("DATABASE_URL")
        effective = validate_urls(host, docker)
        # BaseSettings gives shell variables precedence over .env.
        override = os.environ.get("DATABASE_URL") or os.environ.get("database_url")
        if override is not None:
            effective = validate_urls(override, docker)
        if args.probe:
            probe_database(effective)
    except (DatabaseConfigError, OSError) as exc:
        message = str(exc) if isinstance(exc, DatabaseConfigError) else "Cannot read database configuration files."
        print(message, file=sys.stderr)
        return 1
    print("Host/container database identity matches; host endpoint is 127.0.0.1:5434.")
    if args.probe:
        print("Read-only SELECT 1 succeeded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
