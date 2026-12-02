# Product Gaps

Current gaps that keep this from feeling like a dependable day-to-day evaluation tool.

## Fixed In Progress

- Async evaluation failures need to become visible in the run record instead of leaving runs pending forever.
- Celery beat should schedule the golden-run sweep task, not the single-run task.
- Frontend API base URL should be environment-driven instead of hardcoded.
- Docker build context should exclude local dependencies, virtualenvs, journals, and secret env files.
- Safe Docker env template should exist without committing real secrets.
- Compose should avoid common local port collisions for internal-only services.
- Container dependencies should include the Postgres driver that SQLAlchemy uses.
- Nginx should wait for API health before starting.
- Dashboard should keep the user signed in across refreshes for local day-to-day use.
- Run history needs search and status filtering.
- Failed runs need to show `failure_reason`.
- Existing runs need a UI action to retry/re-run evaluation.
- Dashboard metrics need to understand the `running` state.
- Run status should use a constrained state vocabulary instead of arbitrary strings.
- Re-running an existing run immediately resets its visible state to queued.
- Runs API pagination params should be bounded.
- Runs route behavior should have focused tests for create/list/evaluate, invalid statuses, and 404 handling.

## Still Open

- Broader HTTP integration coverage for run deletion and recovery workflows beyond the current auth/create/update/evaluate coverage.
- Durable publication/recovery for crashes between the database commit and broker publish, and idempotent worker handling of duplicate deliveries.
- Real experiments/projects instead of bare `experiment_id`.
- Pagination controls and richer server-side filtering for larger run history.
- Scorer/rubric versioning so old scores remain comparable after prompt/model changes.
- Refresh-token support; expired-session return to sign-in is implemented.
- Broader frontend tests for successful creation, retry, delete and edit beyond the current draft preservation, polling, failure-display and expiration tests.
- Production deployment target, secrets manager, TLS, metrics, and alerts.
- Human review workflow and benchmark dataset management.
- Cost/latency/token tracking for evaluator calls.
