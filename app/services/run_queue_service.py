import logging

from app.repositories import run_repo


logger = logging.getLogger(__name__)


class EvaluationQueueError(Exception):
    pass


def enqueue_evaluation(db, run_id, publish, user_id=None):
    run = run_repo.queue_run_evaluation(db, run_id, user_id)
    if run is None:
        return None
    try:
        publish(run_id)
    except Exception as exc:
        logger.exception("Could not publish evaluation for run %s", run_id)
        run_repo.fail_queued_run(db, run_id)
        raise EvaluationQueueError("Unable to queue evaluation. Please retry.") from exc
    return run
