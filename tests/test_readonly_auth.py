import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from pydantic import SecretStr
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings, setting
from app.database import Base, get_db
from app.main import app
from app.models.run import Run
from app.models.user import User
from app.redis_client import get_redis
from app.tasks import evaluate_run_task
from app.utils.auth_utils import create_access_token
from app.utils import readonly_auth


TOKEN = "test-only-readonly-token-never-used-in-production"


class MemoryRedis:
    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, ex=None):
        self.values[key] = value

    def incr(self, key):
        self.values[key] = int(self.values[key]) + 1

    def ping(self):
        return True


@pytest.fixture
def service(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'readonly.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions() as db:
        alice = User(username="alice", hashed_password="unused", is_active=True)
        bob = User(username="bob", hashed_password="unused", is_active=True)
        inactive = User(username="inactive", hashed_password="unused", is_active=False)
        db.add_all([alice, bob, inactive])
        db.flush()
        db.add_all([Run(user_id=alice.id, experiment_id=1, prompt=f"Owned {index}",
                        model_output="Saved output", model_name="test", status="completed", score=0.8)
                    for index in range(105)])
        foreign = Run(user_id=bob.id, experiment_id=1, prompt="Private", model_output="Private output",
                      model_name="test", status="completed")
        db.add(foreign)
        db.commit()
        foreign_id = foreign.id
    cache = MemoryRedis()

    def database():
        with sessions() as db:
            yield db

    import redis
    monkeypatch.setattr(redis.Redis, "from_url", lambda *a, **k: cache)
    monkeypatch.setattr(setting, "eval_readonly_token", SecretStr(TOKEN))
    monkeypatch.setattr(setting, "eval_readonly_owner", "alice")

    def must_not_publish(*args, **kwargs):
        pytest.fail("Read-only request must never publish an evaluation")

    monkeypatch.setattr(evaluate_run_task, "delay", must_not_publish)
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_redis] = lambda: cache
    app.middleware_stack = None
    yield SimpleNamespace(app=app, foreign_id=foreign_id)
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)
    app.middleware_stack = None
    engine.dispose()


def request(service, method, path, token=TOKEN, **kwargs):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service.app), base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            return await client.request(method, path, headers=headers, **kwargs)
    return asyncio.run(send())


def test_owner_scoped_reads_and_pagination(service):
    listing = request(service, "GET", "/api/v1/runs/?limit=100&user_id=2&owner=bob")
    assert listing.status_code == 200
    data = listing.json()
    assert len(data) == 100
    assert all(item["prompt"].startswith("Owned") for item in data)
    second_page = request(service, "GET", "/api/v1/runs/?skip=100&limit=100")
    assert len(second_page.json()) == 5
    result = request(service, "GET", f"/api/v1/runs/{data[0]['id']}")
    assert result.status_code == 200
    assert result.json()["score"] == 0.8
    assert request(service, "GET", f"/api/v1/runs/{service.foreign_id}").status_code == 404


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_list_cap_is_enforced(service, limit):
    assert request(service, "GET", f"/api/v1/runs/?limit={limit}").status_code == 422


@pytest.mark.parametrize("method,path", [
    ("POST", "/api/v1/runs/"),
    ("PATCH", "/api/v1/runs/1"),
    ("DELETE", "/api/v1/runs/1"),
    ("POST", "/api/v1/runs/1/evaluate"),
    ("PUT", "/api/v1/runs/1"),
    ("HEAD", "/api/v1/runs/"),
    ("OPTIONS", "/api/v1/runs/"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/logout"),
    ("GET", "/api/v1/auth/me"),
    ("GET", "/api/v1/auth/login"),
    ("GET", "/api/v1/auth/"),
    ("GET", "/api/v1/runs/1/evaluate"),
    ("GET", "/docs"),
    ("GET", "/openapi.json"),
])
def test_write_auth_and_unlisted_routes_are_refused(service, method, path):
    response = request(service, method, path, json={})
    assert response.status_code == 403
    assert TOKEN not in response.text


@pytest.mark.parametrize("path", ["/health", "/ready"])
def test_public_probes_work_with_or_without_service_token(service, path):
    assert request(service, "GET", path).status_code == 200
    assert request(service, "GET", path, token=None).status_code == 200


@pytest.mark.parametrize("token,owner", [(None, None), (TOKEN, None), (None, "alice"), ("", "alice"), (TOKEN, " ")])
def test_disabled_default_and_partial_configuration(service, monkeypatch, token, owner):
    monkeypatch.setattr(setting, "eval_readonly_token", SecretStr(token) if token is not None else None)
    monkeypatch.setattr(setting, "eval_readonly_owner", owner)
    assert request(service, "GET", "/api/v1/runs/").status_code == 401


@pytest.mark.parametrize("owner", ["missing", "inactive"])
def test_owner_must_exist_and_be_active(service, monkeypatch, owner):
    monkeypatch.setattr(setting, "eval_readonly_owner", owner)
    assert request(service, "GET", "/api/v1/runs/").status_code == 403


def test_invalid_missing_and_query_credentials_are_refused(service):
    assert request(service, "GET", "/api/v1/runs/", token="invalid").status_code == 401
    assert request(service, "GET", "/api/v1/runs/", token=None).status_code == 401
    assert request(service, "GET", "/api/v1/runs/", token=None, params={"token": TOKEN}).status_code == 401


def test_valid_jwt_remains_usable_for_writes(service):
    jwt = create_access_token({"sub": "bob"})
    response = request(service, "POST", "/api/v1/runs/", token=jwt,
                       json={"experiment_id": 1, "prompt": "JWT write", "model_output": "Output", "model_name": "test"})
    assert response.status_code == 201
    assert request(service, "GET", "/api/v1/auth/me", token=jwt).json()["username"] == "bob"


def test_comparison_is_constant_time_and_secret_is_masked(service, caplog):
    compare = readonly_auth.hmac.compare_digest
    with patch.object(readonly_auth.hmac, "compare_digest", wraps=compare) as comparison:
        assert readonly_auth.matches_readonly_token(TOKEN)
        assert not readonly_auth.matches_readonly_token("wrong")
        assert comparison.call_count == 2
    assert TOKEN not in repr(setting)
    assert TOKEN not in setting.model_dump_json()
    caplog.set_level(logging.INFO)
    for method, path in [("GET", "/api/v1/runs/"), ("POST", "/api/v1/auth/login")]:
        response = request(service, method, path)
        assert TOKEN not in response.text
    assert TOKEN not in caplog.text


def test_settings_default_disables_service_auth(monkeypatch):
    monkeypatch.delenv("EVAL_READONLY_TOKEN", raising=False)
    monkeypatch.delenv("EVAL_READONLY_OWNER", raising=False)
    settings = Settings(_env_file=None)
    assert settings.eval_readonly_token is None
    assert settings.eval_readonly_owner is None
