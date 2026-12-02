#app/repositories/run_repo.py

from sqlalchemy.orm import Session
from app.models.run import Run
from app.models.run_status import ACTIVE_STATUSES, FAILED, PENDING, QUEUED
from app.schemas.run import RunCreate, RunUpdate
from app.utils.cache_utils import make_cache_key


class RunBusyError(Exception):
    pass


def clear_evaluation(run):
    for field in ("score", "correctness", "completeness", "clarity", "reasoning", "failure_reason"):
        setattr(run, field, None)


def get_run_for_update(db, run_id, user_id=None):
    query = db.query(Run).filter(Run.id == run_id)
    if user_id is not None:
        query = query.filter(Run.user_id == user_id)
    return query.populate_existing().with_for_update().first()

def create_run(db: Session, run_data: RunCreate, user_id: int | None = None) -> Run:
    db_run=Run(
        user_id=user_id,
        experiment_id=run_data.experiment_id,
        prompt=run_data.prompt,
        model_output=run_data.model_output,
        model_name=run_data.model_name,
    )

    db.add(db_run)
    db.commit()
    db.refresh(db_run)
    return db_run

def get_run(db:Session,run_id:int)->Run|None:
    return db.query(Run).filter(Run.id==run_id).first()

def get_run_for_user(db: Session, run_id: int, user_id: int) -> Run | None:
    return db.query(Run).filter(Run.id == run_id, Run.user_id == user_id).first()

def get_runs(db: Session, skip: int = 0, limit: int = 10, user_id: int | None = None) -> list[Run]:
    query = db.query(Run)
    if user_id is not None:
        query = query.filter(Run.user_id == user_id)
    return query.order_by(Run.created_at.desc(), Run.id.desc()).offset(skip).limit(limit).all()

def update_run(db: Session, run_id: int, updates: RunUpdate, redis_client, user_id: int | None = None) -> Run | None:
    db_run = get_run_for_update(db, run_id, user_id)

    if db_run is None:
        return None
    if db_run.status in ACTIVE_STATUSES:
        db.rollback()
        raise RunBusyError("Wait for the evaluation to finish before editing this run")

    changes = updates.model_dump(exclude_unset=True)
    changed = any(getattr(db_run, key) != value for key, value in changes.items())
    if changed:
        redis_client.delete(make_cache_key(db_run.prompt, db_run.model_output))
        clear_evaluation(db_run)
        db_run.status = PENDING
    for key, value in changes.items():
        setattr(db_run,key,value)

    db.commit()
    db.refresh(db_run)
    return db_run

def queue_run_evaluation(db: Session, run_id: int, user_id: int | None = None) -> Run | None:
    db_run = get_run_for_update(db, run_id, user_id)
    if db_run is None:
        return None

    if db_run.status in ACTIVE_STATUSES:
        db.rollback()
        raise RunBusyError("This run already has an evaluation in progress")

    db_run.status = QUEUED
    clear_evaluation(db_run)
    db.add(db_run)
    db.commit()
    db.refresh(db_run)
    return db_run


def fail_queued_run(db, run_id):
    # A worker may have started even if the publish acknowledgement was lost.
    db.query(Run).filter(Run.id == run_id, Run.status == QUEUED).update({
        Run.status: FAILED,
        Run.failure_reason: "Unable to queue evaluation. Please retry.",
    })
    db.commit()


def delete_run(db: Session, run_id: int, user_id: int | None = None) -> bool:
    db_run = get_run_for_update(db, run_id, user_id)
    if db_run is None:
        return False
    if db_run.status in ACTIVE_STATUSES:
        db.rollback()
        raise RunBusyError("Wait for the evaluation to finish before deleting this run")

    db.delete(db_run)
    db.commit()
    return True


def get_golden_runs(db:Session)->list[Run]:
    return db.query(Run).filter(Run.is_golden==True).all()
