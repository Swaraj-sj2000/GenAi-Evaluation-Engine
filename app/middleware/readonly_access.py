from fastapi import HTTPException, Request
from fastapi.security.utils import get_authorization_scheme_param
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.utils.readonly_auth import matches_readonly_token, require_readonly_endpoint


class ReadonlyAccessMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        scheme, token = get_authorization_scheme_param(request.headers.get("Authorization"))
        if scheme.lower() == "bearer" and matches_readonly_token(token):
            try:
                require_readonly_endpoint(request.method, request.scope["path"])
            except HTTPException as exc:
                return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        return await call_next(request)
