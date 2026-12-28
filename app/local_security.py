"""Explicit loopback-only boundary for the portfolio edition (no authentication)."""
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse,RedirectResponse
from app.automation_security import automation_authorized
from app.config import environment
import os
from ipaddress import ip_address,ip_network


async def local_only(request, call_next):
    host = request.url.hostname
    integration = request.url.path.startswith("/desk/api/automation/") and host in {"localhost", "127.0.0.1", "::1", "host.docker.internal"} and automation_authorized(request)
    allowed_hosts={"localhost", "127.0.0.1", "::1"}
    if environment()=='pilot':
        allowed_hosts.add(urlsplit(os.getenv('APP_BASE_URL','')).hostname)
    networks=[ip_network('127.0.0.1/32'),ip_network('::1/128')]
    if environment()=='pilot':
        try:
            networks=[ip_network(value.strip()) for value in os.getenv('APP_ALLOWED_NETWORKS','127.0.0.1/32,::1/128').split(',')]
            if not all(network.is_private and network.prefixlen>0 for network in networks):raise ValueError()
        except ValueError:return JSONResponse({'detail':'Nieprawidłowa konfiguracja dozwolonych sieci.'},status_code=503)
    try:client_allowed=request.client is not None and any(ip_address(request.client.host) in network for network in networks)
    except ValueError:client_allowed=False
    if not integration and (host not in allowed_hosts or not client_allowed):
        return JSONResponse({"detail": "This edition is available on loopback only."}, status_code=403)
    if environment()=='pilot' and not integration and request.url.path not in {'/health','/ready'}:
        canonical=urlsplit(os.getenv('APP_BASE_URL',''))
        if host!=canonical.hostname:
            if request.method=='GET' and request.url.path in {'/','/desk','/portal','/auth/login'}:
                return RedirectResponse(os.environ['APP_BASE_URL'].rstrip('/')+request.url.path,status_code=303)
            return JSONResponse({'detail':'Użyj skonfigurowanego adresu aplikacji.'},status_code=403)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        expected = urlsplit(str(request.base_url))
        supplied = urlsplit(origin) if origin else None
        foreign = request.headers.get("sec-fetch-site") == "cross-site" or (supplied and (supplied.scheme, supplied.netloc) != (expected.scheme, expected.netloc))
        if request.url.path.startswith(("/desk/api", "/portal/api", "/auth", "/tickets", "/playground")):
            # Read at most 256 KiB, including chunked bodies with no Content-Length.
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 262144:
                    return JSONResponse({"detail": "Request too large."}, status_code=413)
            request._body = bytes(body)
        # Refused only after the bounded read: closing with unread data resets the connection and hides this answer.
        if foreign:
            return JSONResponse({"detail": "Cross-origin writes are not allowed."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith(("/desk", "/portal", "/auth", "/tickets")):
        response.headers["Cache-Control"] = "no-store"
    response.headers['X-Frame-Options']='DENY'
    return response
