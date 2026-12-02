"""Exercise environment-loaded service auth in a fresh application process."""

import os
from pathlib import Path
import secrets
import subprocess
import sys
import textwrap


ROOT = Path(__file__).resolve().parents[1]


def test_environment_only_service_auth_in_fresh_process(tmp_path):
    token = secrets.token_hex(32)
    environment = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
        "DATABASE_URL": f"sqlite:///{tmp_path / 'environment-auth.db'}",
        "SECRET_KEY": "environment-test-only-secret",
        "DEBUG": "false",
        "GOOGLE_API_KEY": "unused",
        "HUGGINGFACEHUB_API_KEY": "unused",
        "LANGCHAIN_API_KEY": "unused",
        "LANGCHAIN_TRACING_V2": "false",
        "REDIS_URL": "redis://localhost:6379/0",
        "EVAL_READONLY_TOKEN": token,
        "EVAL_READONLY_OWNER": "alice",
    }
    # cwd has no .env, and the child never imports pytest/conftest or patches
    # settings/authentication. Only Redis and task publication are substituted.
    scenario = textwrap.dedent("""
        import asyncio
        import os
        from pathlib import Path
        from unittest.mock import patch

        import httpx

        assert not Path('.env').exists()
        from app.config import setting
        from app.database import Base, SessionLocal, engine
        from app.main import app
        from app.models.run import Run
        from app.models.user import User

        token = os.environ['EVAL_READONLY_TOKEN']
        assert setting.eval_readonly_token.get_secret_value() == token
        assert setting.eval_readonly_owner == 'alice'
        assert not app.dependency_overrides
        Base.metadata.create_all(engine)
        with SessionLocal() as db:
            owner = User(username='alice', hashed_password='unused', is_active=True)
            db.add(owner)
            db.flush()
            db.add(Run(user_id=owner.id, experiment_id=1, prompt='Environment read',
                       model_output='Saved output', model_name='test', status='completed'))
            db.commit()

        class MemoryRedis:
            def __init__(self):
                self.values = {}
            def get(self, key):
                return self.values.get(key)
            def set(self, key, value, ex=None):
                self.values[key] = value
            def incr(self, key):
                self.values[key] = int(self.values[key]) + 1

        async def check():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url='http://test',
            ) as client:
                headers = {'Authorization': 'Bearer ' + token}
                assert (await client.get('/api/v1/runs/')).status_code == 401
                listing = await client.get('/api/v1/runs/', headers=headers)
                assert listing.status_code == 200
                assert [run['prompt'] for run in listing.json()] == ['Environment read']
                run_id = listing.json()[0]['id']
                path = f'/api/v1/runs/{run_id}'
                assert (await client.get(path, headers=headers)).status_code == 200
                for method, url, body in [
                    ('POST', '/api/v1/runs/', {'experiment_id': 1, 'prompt': 'Blocked',
                        'model_output': 'Blocked', 'model_name': 'test'}),
                    ('PATCH', path, {'prompt': 'Blocked edit'}),
                    ('DELETE', path, {}),
                    ('PUT', path, {}),
                    ('POST', path + '/evaluate', {}),
                    ('POST', '/api/v1/auth/login', {'username': 'alice', 'password': 'unused'}),
                    ('POST', '/api/v1/auth/register', {'username': 'blocked', 'password': 'unused123'}),
                    ('POST', '/api/v1/auth/logout', {}),
                    ('GET', '/api/v1/auth/me', {}),
                ]:
                    response = await client.request(method, url, headers=headers, json=body)
                    assert response.status_code == 403, (method, url, response.status_code)

        try:
            with patch('redis.Redis.from_url', return_value=MemoryRedis()), patch(
                'app.tasks.evaluate_run_task.delay',
                side_effect=AssertionError('Read-only auth must not publish tasks'),
            ):
                asyncio.run(check())
            with SessionLocal() as db:
                assert db.query(Run).count() == 1
                assert db.query(Run).one().prompt == 'Environment read'
                assert db.query(User).count() == 1
        finally:
            engine.dispose()
    """)
    completed = subprocess.run(
        [sys.executable, "-B", "-c", scenario],
        cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=60,
    )
    assert completed.returncode == 0, completed.stderr.replace(token, "[redacted]")
