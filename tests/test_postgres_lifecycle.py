import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.user import User
from app.repositories import run_repo
from app.schemas.run import RunCreate
from app.services.run_queue_service import enqueue_evaluation


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="Requires an isolated TEST_POSTGRES_URL")
def test_concurrent_queue_requests_publish_once():
    schema = "test_" + uuid4().hex
    admin = create_engine(os.environ["TEST_POSTGRES_URL"])
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(os.environ["TEST_POSTGRES_URL"], connect_args={"options": f"-csearch_path={schema}"})
    try:
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine)
        with sessions() as db:
            owner = User(username="owner", hashed_password="hashed")
            db.add(owner)
            db.commit()
            owner_id = owner.id
            run = run_repo.create_run(db, RunCreate(
                experiment_id=1, prompt="Prompt", model_output="Output", model_name="test",
            ), owner_id)
            run_id = run.id
        barrier = Barrier(2)
        published = []

        def queue():
            with sessions() as db:
                barrier.wait(timeout=10)
                try:
                    enqueue_evaluation(db, run_id, published.append, owner_id)
                    return "queued"
                except run_repo.RunBusyError:
                    return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(queue) for _ in range(2)]
            results = [future.result(timeout=20) for future in futures]
        assert sorted(results) == ["conflict", "queued"]
        assert published == [run_id]
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
