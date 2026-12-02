#app/tasks.py

from app.celery_app import celery_app
import redis
from app.config import setting
from app.database import SessionLocal
from app.models.run_status import FAILED, RUNNING
from app.repositories.run_repo import get_run
from app.services.eval_service import EvalService
from app.services.run_queue_service import enqueue_evaluation
from app.repositories.run_repo import RunBusyError
from app.repositories.run_repo import get_golden_runs

def record_run_failure(db, run_id: int, error: Exception) -> bool:
    run = get_run(db, run_id)
    if not run:
        return False

    run.status = FAILED
    run.failure_reason = "Evaluation failed after retries. Please retry or contact the operator."
    db.add(run)
    db.commit()
    return True

@celery_app.task(bind=True,max_retries=3)
def evaluate_run_task(self, run_id:int):
    db=SessionLocal()
    redis_client = redis.Redis.from_url(setting.redis_url, decode_responses=True)   
    try:
        run=get_run(db,run_id)
        if not run:
            print(f"Run {run_id} not found")
            return
        run.status = RUNNING
        run.failure_reason = None
        db.add(run)
        db.commit()
        evaluator=EvalService()
        run=evaluator.evaluate(db,run,redis_client)
        threshold = 0.1
        if run.expected_score is not None and run.score < run.expected_score - threshold:
            print(f"REGRESSION DETECTED: run {run.id} scored {run.score}, expected {run.expected_score}")
        return {"run_id": run.id, "status": "completed"}    
            
    except Exception as e:
        db.rollback()
        print(f"Task failed for run {run_id}: {e}")
        if self.request.retries >= self.max_retries:
            record_run_failure(db, run_id, e)
            raise
        raise self.retry(exc=e,countdown=2**self.request.retries)
    finally:
        db.close()
        redis_client.close()


@celery_app.task
def run_regression():
    db = SessionLocal()
    try:
        golden_runs = get_golden_runs(db)
        run_ids = [run.id for run in golden_runs]
        for run_id in run_ids:
            try:
                enqueue_evaluation(db, run_id, evaluate_run_task.delay)
            except RunBusyError:
                continue
    except Exception as e:
        print(f"Regression task failed: {e}")
        raise
    finally:
        db.close()
