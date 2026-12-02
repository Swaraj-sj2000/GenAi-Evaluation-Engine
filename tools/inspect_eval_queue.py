"""Print bounded, non-destructive Celery queue metadata, never task payloads."""

import base64
import json
import os
import sys


SAMPLE_LIMIT = 20
EVALUATION_TASK = "app.tasks.evaluate_run_task"
REGRESSION_TASK = "app.tasks.run_regression"


def summarize_message(raw):
    try:
        message = json.loads(raw)
        task = message.get("headers", {}).get("task")
        if task not in (EVALUATION_TASK, REGRESSION_TASK):
            return {"kind": "unknown", "could_trigger_gemini": "unknown"}
        summary = {"kind": "evaluation" if task == EVALUATION_TASK else "regression",
                   "could_trigger_gemini": True}
        if task == EVALUATION_TASK:
            body = message.get("body", "")
            if message.get("properties", {}).get("body_encoding") == "base64":
                body = base64.b64decode(body, validate=True)
            args, kwargs, *_ = json.loads(body)
            run_id = args[0] if args else kwargs.get("run_id")
            if type(run_id) is int and run_id > 0:
                summary["run_id"] = run_id
        return summary
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return {"kind": "unreadable", "could_trigger_gemini": "unknown"}


def inspect_queue(client):
    queues = []
    for priority in (0, 3, 6, 9):
        key = "celery" if priority == 0 else f"celery\x06\x16{priority}"
        count = client.llen(key)
        queues.append({"name": "celery", "priority": priority, "count": count,
                       "samples": [summarize_message(raw) for raw in client.lrange(key, 0, SAMPLE_LIMIT - 1)]})
    unacked_count = client.hlen("unacked")
    unacked_samples = []
    for _, raw in client.hscan_iter("unacked", count=SAMPLE_LIMIT):
        try:
            envelope, *_ = json.loads(raw)
            unacked_samples.append(summarize_message(json.dumps(envelope)))
        except (ValueError, TypeError):
            unacked_samples.append({"kind": "unreadable", "could_trigger_gemini": "unknown"})
        if len(unacked_samples) >= SAMPLE_LIMIT:
            break
    return {"queued_total": sum(queue["count"] for queue in queues), "queues": queues,
            "unacked_count": unacked_count, "unacked_samples": unacked_samples,
            "sample_limit_per_queue": SAMPLE_LIMIT,
            "note": "Snapshot only. Unacked tasks may be redelivered; producers can enqueue more work. Do not start the worker based only on a zero count."}


def main():
    client = None
    try:
        import redis
        client = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True,
                                      socket_connect_timeout=5, socket_timeout=5)
        result = inspect_queue(client)
    except Exception:
        print("Queue inspection failed. Check Redis configuration and availability.", file=sys.stderr)
        return 1
    finally:
        if client is not None:
            client.close()
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
