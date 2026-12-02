import base64
import importlib.util
import json
import fnmatch
from pathlib import Path


path = Path(__file__).resolve().parents[1] / "tools" / "inspect_eval_queue.py"
spec = importlib.util.spec_from_file_location("inspect_eval_queue", path)
inspector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inspector)


def envelope(task, args=None, kwargs=None):
    body = json.dumps([args or [], kwargs or {}, {}]).encode()
    return json.dumps({"headers": {"task": task, "private": "do-not-output"},
                       "body": base64.b64encode(body).decode(),
                       "properties": {"body_encoding": "base64"}})


def test_inspector_reads_priorities_and_unacked_without_consuming():
    message = envelope(inspector.EVALUATION_TASK, [12])

    class ReadOnlyRedis:
        def llen(self, key):
            return 1 if key == "celery\x06\x163" else 0

        def lrange(self, key, start, stop):
            assert start == 0 and stop == inspector.SAMPLE_LIMIT - 1
            return [message] if key == "celery\x06\x163" else []

        def hlen(self, key):
            assert key == "unacked"
            return 1

        def hscan_iter(self, key, count):
            assert key == "unacked"
            yield "delivery-tag", json.dumps([json.loads(message), "", "celery"])

    result = inspector.inspect_queue(ReadOnlyRedis())
    assert result["queued_total"] == 1
    assert result["unacked_count"] == 1
    assert result["queues"][1]["samples"] == [{"kind": "evaluation", "could_trigger_gemini": True, "run_id": 12}]
    assert result["unacked_samples"][0]["run_id"] == 12
    assert "do-not-output" not in json.dumps(result)


def test_inspector_reports_unknown_or_bad_messages_without_payloads():
    assert inspector.summarize_message(envelope("private-secret-task"))["kind"] == "unknown"
    assert inspector.summarize_message("malformed-secret-payload")["kind"] == "unreadable"
    summary = inspector.summarize_message(envelope(inspector.EVALUATION_TASK, ["private-secret"]))
    assert "run_id" not in summary
    assert "private-secret" not in json.dumps(summary)
    assert inspector.summarize_message(envelope(inspector.REGRESSION_TASK))["could_trigger_gemini"] is True


def test_image_recipe_copies_and_requires_the_inspector():
    root = Path(__file__).resolve().parents[1]
    dockerfile = (root / "Dockerfile").read_text()
    assert "COPY --chown=appuser:appgroup . ." in dockerfile
    assert "test -r /app/tools/inspect_eval_queue.py" in dockerfile
    relative = "tools/inspect_eval_queue.py"
    for rule in (root / ".dockerignore").read_text().splitlines():
        if not rule or rule.startswith(("!", "#")):
            continue
        pattern = rule.rstrip("/")
        assert not any(fnmatch.fnmatchcase(candidate, pattern)
                       for candidate in (relative, "tools", "inspect_eval_queue.py"))
