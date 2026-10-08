from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.routes import runs
from app.database import Base
from app.models.user import User
from app.schemas.run import RunCreate, RunUpdate


def make_session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'api_routes.db'}")
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSessionLocal()
    user = User(username="alice", hashed_password="hashed")
    db.add(user)
    db.commit()
    db.refresh(user)
    return db, engine, user


def make_request():
    return SimpleNamespace(state=SimpleNamespace(request_id="test-request"))


def make_run_payload(prompt="What is RAG?", model_output="Retrieval augmented generation."):
    return RunCreate(
        experiment_id=1,
        prompt=prompt,
        model_output=model_output,
        model_name="gpt-test",
    )


def test_runs_route_create_list_and_queue_evaluation(tmp_path, monkeypatch):
    db, engine, user = make_session(tmp_path)
    queued = []
    monkeypatch.setattr(runs.evaluate_run_task, "delay", lambda run_id: queued.append(run_id))
    try:
        run = runs.submit_run(make_run_payload(), db=db, current_user=user)
        listed = runs.list_runs(skip=0, limit=10, db=db, current_user=user)
        response = runs.evaluate_run(make_request(), run.id, db=db, current_user=user)

        assert run.status == "pending"
        assert [item.id for item in listed] == [run.id]
        assert response == {
            "message": "Evaluation started",
            "run_id": run.id,
            "status": "pending",
        }
        assert queued == [run.id]
    finally:
        db.close()
        engine.dispose()


def test_runs_route_rejects_invalid_status_schema():
    with pytest.raises(ValidationError):
        RunUpdate.model_validate({"status": "surprised"})


def test_runs_route_evaluate_missing_run_raises_404(tmp_path, monkeypatch):
    db, engine, user = make_session(tmp_path)
    monkeypatch.setattr(runs.evaluate_run_task, "delay", lambda run_id: None)
    try:
        with pytest.raises(Exception) as exc_info:
            runs.evaluate_run(make_request(), 999, db=db, current_user=user)

        assert getattr(exc_info.value, "status_code", None) == 404
    finally:
        db.close()
        engine.dispose()
