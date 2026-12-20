"""Explicit loopback-only boundary for the portfolio edition (no authentication)."""
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse
from app.automation_security import automation_authorized


async def local_only(request, call_next):
    host = request.url.hostname
    integration = request.url.path.startswith("/desk/api/automation/") and host in {"localhost", "127.0.0.1", "::1", "host.docker.internal"} and automation_authorized(request)
    if not integration and (host not in {"localhost", "127.0.0.1", "::1"} or request.client is None or request.client.host not in {"127.0.0.1", "::1"}):
        return JSONResponse({"detail": "This edition is available on loopback only."}, status_code=403)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        expected = urlsplit(str(request.base_url))
        supplied = urlsplit(origin) if origin else None
        if request.headers.get("sec-fetch-site") == "cross-site" or (supplied and (supplied.scheme, supplied.netloc) != (expected.scheme, expected.netloc)):
            return JSONResponse({"detail": "Cross-origin writes are not allowed."}, status_code=403)
        if request.url.path.startswith(("/desk/api", "/portal/api")):
            # Read at most 256 KiB, including chunked bodies with no Content-Length.
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 262144:
                    return JSONResponse({"detail": "Request too large."}, status_code=413)
            request._body = bytes(body)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith(("/desk", "/portal")):
        response.headers["Cache-Control"] = "no-store"
    return response
