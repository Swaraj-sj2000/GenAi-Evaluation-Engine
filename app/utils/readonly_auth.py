"""Authorization rules for the optional owner-scoped service credential."""

import hmac
import re

from fastapi import HTTPException

from app.config import setting


RUN_READ_PATH = re.compile(r"/api/v1/runs(?:/\d+)?/?")


def matches_readonly_token(token: str) -> bool:
    configured = setting.eval_readonly_token
    owner = setting.eval_readonly_owner
    if configured is None or not owner or not owner.strip():
        return False
    expected = configured.get_secret_value()
    if not expected.strip():
        return False
    return hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))


def require_readonly_endpoint(method: str, path: str) -> None:
    allowed = path in ("/health", "/ready") or RUN_READ_PATH.fullmatch(path) is not None
    if method != "GET" or not allowed:
        raise HTTPException(status_code=403, detail="Read-only credential is not permitted on this endpoint")
