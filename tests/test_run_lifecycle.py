from types import SimpleNamespace

import pytest
from celery.exceptions import Retry
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.routes import runs
from app.database import Base
from app.models.user import User
from app.repositories import run_repo
from app.schemas.run import RunCreate, RunUpdate
from app.services.run_queue_service import enqueue_evaluation, EvaluationQueueError
import app.tasks as tasks


@pytest.fixture
def record(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'lifecycle.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions() as db:
        owner = User(username="owner", hashed_password="hashed")
        db.add(owner)
        db.commit()
        run = run_repo.create_run(db, RunCreate(
            experiment_id=1, prompt="Prompt", model_output="Output", model_name="test",
        ), owner.id)
        yield db, run, owner, sessions
    engine.dispose()


def request():
    return SimpleNamespace(state=SimpleNamespace(request_id="test"))


class Cache:
    def __init__(self):
        self.deleted = []

    def delete(self, key):
        self.deleted.append(key)


def score_run(db, run):
    run.status = "completed"
    run.score = run.correctness = run.completeness = run.clarity = 0.9
    run.reasoning = "Old reasoning"
    db.commit()


def test_edit_invalidates_results_but_noop_preserves_them(record):
    db, run, owner, _ = record
    score_run(db, run)
    cache = Cache()
    run_repo.update_run(db, run.id, RunUpdate(prompt=run.prompt), cache, owner.id)
    assert run.score == 0.9
    assert cache.deleted == []
    run_repo.update_run(db, run.id, RunUpdate(model_output="Changed"), cache, owner.id)
    assert run.status == "pending"
    for field in ("score", "correctness", "completeness", "clarity", "reasoning", "failure_reason"):
        assert getattr(run, field) is None
    assert len(cache.deleted) == 1


@pytest.mark.parametrize("payload", [
    {"status": "completed"}, {"score": 1.0}, {"failure_reason": "fake"},
    {"prompt": None}, {"model_output": "  "}, {"model_name": ""},
])
def test_update_rejects_results_and_invalid_inputs(payload):
    with pytest.raises(ValidationError):
        RunUpdate.model_validate(payload)


@pytest.mark.parametrize("state", ["queued", "running"])
def test_active_runs_reject_edit_delete_and_duplicate_evaluation(record, monkeypatch, state):
    db, run, owner, _ = record
    run.status = state
    db.commit()
    published = []
    monkeypatch.setattr(runs.evaluate_run_task, "delay", published.append)
    calls = [
        lambda: runs.evaluate_run(request(), run.id, db=db, current_user=owner),
        lambda: runs.update_run(request(), run.id, RunUpdate(prompt="Changed"),
                                db=db, current_user=owner, redis_client=Cache()),
        lambda: runs.delete_run(request(), run.id, db=db, current_user=owner),
    ]
    for call in calls:
        with pytest.raises(HTTPException) as exc:
            call()
        assert exc.value.status_code == 409
    assert published == []
    assert run.prompt == "Prompt"


def test_queue_failure_is_visible_and_does_not_expose_exception(record, monkeypatch):
    db, run, owner, _ = record
    score_run(db, run)

    def fail_publish(_):
        raise RuntimeError("redis://private-user:private-password@internal")

    monkeypatch.setattr(runs.evaluate_run_task, "delay", fail_publish)
    with pytest.raises(HTTPException) as exc:
        runs.evaluate_run(request(), run.id, db=db, current_user=owner)
    assert exc.value.status_code == 503
    db.refresh(run)
    assert run.status == "failed"
    assert run.score is None
    assert "private-password" not in run.failure_reason
    # The failed record can be submitted again.
    published = []
    enqueue_evaluation(db, run.id, published.append, owner.id)
    assert run.status == "queued"
    assert run.failure_reason is None
    assert published == [run.id]


def test_publish_error_does_not_overwrite_started_worker(record):
    db, run, owner, sessions = record

    def ambiguous_publish(run_id):
        with sessions() as worker_db:
            worker_run = run_repo.get_run(worker_db, run_id)
            worker_run.status = "running"
            worker_db.commit()
        raise RuntimeError("Lost publish acknowledgement")

    with pytest.raises(EvaluationQueueError):
        enqueue_evaluation(db, run.id, ambiguous_publish, owner.id)
    db.refresh(run)
    assert run.status == "running"


def test_foreign_owner_cannot_queue_or_mutate(record, monkeypatch):
    db, run, _, _ = record
    other = User(username="other", hashed_password="hashed")
    db.add(other)
    db.commit()
    published = []
    monkeypatch.setattr(runs.evaluate_run_task, "delay", published.append)
    for call in [
        lambda: runs.evaluate_run(request(), run.id, db=db, current_user=other),
        lambda: runs.update_run(request(), run.id, RunUpdate(prompt="Changed"),
                                db=db, current_user=other, redis_client=Cache()),
        lambda: runs.delete_run(request(), run.id, db=db, current_user=other),
    ]:
        with pytest.raises(HTTPException) as exc:
            call()
        assert exc.value.status_code == 404
    assert published == []


@pytest.mark.parametrize("retries", [0, 3])
def test_worker_retry_and_terminal_failure(record, monkeypatch, retries):
    db, run, _, sessions = record
    run_id = run.id

    class BrokenEvaluator:
        def evaluate(self, *args, **kwargs):
            raise RuntimeError("private provider response")

    class RedisConnection:
        closed = False

        def close(self):
            self.closed = True

    connection = RedisConnection()
    task = tasks.evaluate_run_task
    monkeypatch.setattr(tasks, "SessionLocal", sessions)
    monkeypatch.setattr(tasks.redis.Redis, "from_url", lambda *a, **k: connection)
    monkeypatch.setattr(tasks, "EvalService", BrokenEvaluator)
    retry_calls = []

    def retry(**kwargs):
        retry_calls.append(kwargs)
        raise Retry()

    monkeypatch.setattr(task, "retry", retry)
    task.push_request(retries=retries)
    try:
        with pytest.raises(Retry if retries == 0 else RuntimeError):
            task.run(run_id)
    finally:
        task.pop_request()
    db.refresh(run)
    assert connection.closed
    if retries == 0:
        assert run.status == "running"
        assert len(retry_calls) == 1
    else:
        assert run.status == "failed"
        assert "private provider response" not in run.failure_reason
        assert retry_calls == []
