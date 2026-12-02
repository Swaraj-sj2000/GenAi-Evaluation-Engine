from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.user import User
from app.repositories.run_repo import create_run
from app.schemas.run import RunCreate
from app.tasks import record_run_failure


def make_session(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'tasks.db'}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return TestingSessionLocal(), engine


def test_record_run_failure_marks_run_failed_with_reason(tmp_path):
    db, engine = make_session(tmp_path)
    try:
        user = User(username="alice", hashed_password="hashed")
        db.add(user)
        db.commit()
        db.refresh(user)

        run = create_run(
            db,
            RunCreate(
                experiment_id=1,
                prompt="Prompt",
                model_output="Output",
                model_name="gpt-test",
            ),
            user.id,
        )

        recorded = record_run_failure(db, run.id, RuntimeError("scorer unavailable"))

        db.refresh(run)
        assert recorded is True
        assert run.status == "failed"
        assert run.failure_reason == "Evaluation failed after retries. Please retry or contact the operator."
    finally:
        db.close()
        engine.dispose()


def test_record_run_failure_returns_false_for_missing_run(tmp_path):
    db, engine = make_session(tmp_path)
    try:
        assert record_run_failure(db, 999, RuntimeError("missing")) is False
    finally:
        db.close()
        engine.dispose()
