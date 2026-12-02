import asyncio

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.redis_client import get_redis
from app.api.routes.runs import evaluate_run_task


class MemoryRedis:
    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, ex=None):
        self.values[key] = value

    def incr(self, key):
        self.values[key] = int(self.values[key]) + 1

    def delete(self, key):
        self.values.pop(key, None)


@pytest.fixture
def http_app(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'http.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    cache = MemoryRedis()

    def database():
        with sessions() as db:
            yield db

    import redis
    monkeypatch.setattr(redis.Redis, "from_url", lambda *a, **k: cache)
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_redis] = lambda: cache
    app.middleware_stack = None
    published = []
    monkeypatch.setattr(evaluate_run_task, "delay", published.append)
    yield app, published
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)
    app.middleware_stack = None
    engine.dispose()


def test_auth_crud_ownership_and_job_conflicts_over_http(http_app):
    application, published = http_app

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test") as client:
            payload = {"experiment_id": 1, "prompt": "Prompt", "model_output": "Output", "model_name": "test"}
            assert (await client.get("/api/v1/runs/")).status_code == 401
            for username in ("alice", "bob"):
                response = await client.post("/api/v1/auth/register", json={"username": username, "password": "secret123"})
                assert response.status_code == 200
            bad_login = await client.post("/api/v1/auth/login", json={"username": "alice", "password": "wrong"})
            assert bad_login.status_code == 401
            login = await client.post("/api/v1/auth/login", json={"username": "alice", "password": "secret123"})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            response = await client.post("/api/v1/runs/", json=payload, headers=headers)
            assert response.status_code == 201
            assert response.headers.get("X-Request-ID")
            run_id = response.json()["id"]
            url = f"/api/v1/runs/{run_id}"
            assert (await client.patch(url, json={"status": "completed"}, headers=headers)).status_code == 422
            assert (await client.get("/api/v1/runs/?limit=101", headers=headers)).status_code == 422
            assert (await client.patch(url, json={"prompt": "Changed"}, headers=headers)).status_code == 200
            bob = await client.post("/api/v1/auth/login", json={"username": "bob", "password": "secret123"})
            bob_headers = {"Authorization": f"Bearer {bob.json()['token']}"}
            assert (await client.get("/api/v1/runs/", headers=bob_headers)).json() == []
            assert (await client.post(url + "/evaluate", headers=bob_headers)).status_code == 404
            assert (await client.delete(url, headers=bob_headers)).status_code == 404
            queued = await client.post(url + "/evaluate", headers=headers)
            assert queued.status_code == 202
            assert queued.json()["status"] == "queued"
            assert (await client.post(url + "/evaluate", headers=headers)).status_code == 409
            assert (await client.patch(url, json={"prompt": "Busy"}, headers=headers)).status_code == 409
            assert (await client.delete(url, headers=headers)).status_code == 409
            assert published == [run_id]
            assert (await client.post("/api/v1/auth/logout", headers=headers)).status_code == 200
            assert (await client.get("/api/v1/runs/", headers=headers)).status_code == 401

    asyncio.run(scenario())
